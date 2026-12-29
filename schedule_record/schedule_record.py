#!/usr/bin/env python3
"""How late GitHub started this repository's scheduled runs.

    python schedule_record/schedule_record.py                       # the saved list
    gh run list --workflow recap.yml --limit 400 \
        --json number,event,conclusion,createdAt > runs.json
    python schedule_record/schedule_record.py runs.json             # a fresh one

The input is the public list of runs of the "Market Recap Email" workflow. From
23 June to 4 December 2026 the workflow had two cron lines, 17:00 and 23:30 UTC
on weekdays. From 4 December it polled (every 30 minutes plus the two slot
times) until it was switched off on 7 December.

The list does not say which slot a run belongs to, and a run that starts after
the NEXT slot looks like that slot's. So each run is measured against the
latest slot at or before its start, which can only understate how late it was:
every lateness figure here is a lower bound.

A run's LOG says more. Until 4 December the workflow chose its session from the
cron line that started it, and the log shows that line. GitHub keeps logs for
90 days; on 29 December 2026 it still had them for runs 149 to 240, and the line
each one names is saved next to this script (cron-lines-2026-12-29.json; the
saved list is of all 253 runs). For those runs the bound is the latest slot OF
THAT TIME at or before the start: a run started by the 23:30 line at 22:10
belongs to an earlier day's slot. Still a lower bound.

How many slots got no run at all is not computed. There were fewer runs than
slots under the fixed times, but a run of one of those slots that started after
the switch to polling cannot be told from a poll.
"""
import datetime as dt
import json
import pathlib
import statistics
import sys

UTC = dt.timezone.utc
SLOTS = ((17, 0), (23, 30))                                     # UTC, Monday to Friday
FIRST_SLOT = dt.datetime(2026, 6, 23, 17, 0, tzinfo=UTC)        # both cron lines were in place by 08:40 UTC that day
POLLING_FROM = dt.datetime(2026, 12, 4, 6, 58, 11, tzinfo=UTC)  # pull request #5 merged
SWITCHED_OFF = dt.datetime(2026, 12, 7, 14, 28, 19, tzinfo=UTC)  # workflow disabled by hand
SAVED = pathlib.Path(__file__).with_name("runs-2026-12-29.json")
SAVED_LINES = pathlib.Path(__file__).with_name("cron-lines-2026-12-29.json")
LINE_SLOT = {"0 17 * * 1-5": (17, 0), "30 23 * * 1-5": (23, 30)}


def when(text):
    return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))


def slot_at_or_before(moment, times=SLOTS):
    """The latest weekday slot at or before `moment`, among these times of day."""
    for back in range(8):
        d = (moment - dt.timedelta(days=back)).date()
        for hh, mm in sorted(times, reverse=True):
            slot = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=UTC)
            if slot <= moment and slot.weekday() < 5:
                return slot
    raise ValueError(moment)


def slots_between(start, end):
    """The weekday slots from `start` (included) to `end` (excluded)."""
    out, d = [], start.date()
    while dt.datetime(d.year, d.month, d.day, tzinfo=UTC) < end:
        for hh, mm in SLOTS:
            slot = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=UTC)
            if slot.weekday() < 5 and start <= slot < end:
                out.append(slot)
        d += dt.timedelta(days=1)
    return out


def polls_asked_for(start, end):
    """Runs the polling cron lines ask for between two moments: minutes 7 and 37
    of every hour, plus the two slot times on weekdays."""
    n, t = 0, start.replace(second=0, microsecond=0)
    while t < end:
        if t > start and (t.minute in (7, 37) or ((t.hour, t.minute) in SLOTS and t.weekday() < 5)):
            n += 1
        t += dt.timedelta(minutes=1)
    return n


def named(fixed, lines):
    """The same bounds for the runs whose log names the cron line that started
    them: each against the latest slot of that line's own time."""
    rows = [(t, r["number"], (t - slot_at_or_before(t, [LINE_SLOT[lines[str(r["number"])]]])).total_seconds() / 60.0)
            for t, r in fixed if str(r["number"]) in lines]
    if not rows:
        return {"named_runs": 0}
    minutes = [x for _, _, x in rows]
    return {
        "named_runs": len(rows),
        "named_first_number": min(n for _, n, _ in rows),
        "named_last_number": max(n for _, n, _ in rows),
        "named_first": min(t for t, _, _ in rows),
        "named_last": max(t for t, _, _ in rows),
        "named_over_an_hour": sum(x > 60 for x in minutes),
        "named_median_minutes": statistics.median(minutes),
        "named_latest_hours": max(minutes) / 60.0,
    }


def record(runs, lines=None):
    """The figures from the list of runs and, with `lines` ({run number: cron
    line}, from the logs), those for the runs whose slot time is known."""
    scheduled = sorted((when(r["createdAt"]), r) for r in runs if r["event"] == "schedule")
    fixed = [(t, r) for t, r in scheduled if t < POLLING_FROM]
    polling = [(t, r) for t, r in scheduled if t >= POLLING_FROM]
    late = [((t - slot_at_or_before(t)).total_seconds() / 60.0, slot_at_or_before(t)) for t, _ in fixed]
    minutes = sorted(x for x, _ in late)
    by_month = {}
    for x, slot in late:
        by_month.setdefault(slot.strftime("%Y-%m"), []).append(x)
    slots = slots_between(FIRST_SLOT, POLLING_FROM)
    return {
        "runs": len(runs),
        "scheduled": len(scheduled),
        "scheduled_ok": sum(r["conclusion"] == "success" for _, r in scheduled),
        "scheduled_failed": [r["number"] for _, r in scheduled if r["conclusion"] != "success"],
        "by_hand": sum(r["event"] != "schedule" for r in runs),
        "fixed_runs": len(fixed),
        "fixed_slots": len(slots),
        "over_an_hour": sum(x > 60 for x in minutes),
        "median_minutes": statistics.median(minutes),
        "median_minutes_by_month": {k: statistics.median(v) for k, v in sorted(by_month.items())},
        "runs_by_month": {k: len(v) for k, v in sorted(by_month.items())},
        "latest_hours": max(minutes) / 60.0,
        "polling_runs": len(polling),
        "polling_asked_for": polls_asked_for(POLLING_FROM, SWITCHED_OFF),
        "polling_hours": (SWITCHED_OFF - POLLING_FROM).total_seconds() / 3600.0,
        # hours from the last fixed slot to each of the first runs after the switch
        "first_polls_after_last_slot_hours": [(t - slots[-1]).total_seconds() / 3600.0 for t, _ in polling[:2]],
        "first": min(when(r["createdAt"]) for r in runs),
        "last": max(when(r["createdAt"]) for r in runs),
        **named(fixed, lines or {}),
    }


def hm(minutes):
    return f"{int(minutes // 60)} h {int(round(minutes % 60)):02d} min"


def main():
    path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else SAVED
    rec = record(json.loads(path.read_text()), json.loads(SAVED_LINES.read_text()))
    print(f"{rec['runs']} runs, {rec['first']:%d %b %Y} to {rec['last']:%d %b %Y}: {rec['scheduled']} scheduled "
          f"({rec['scheduled_ok']} succeeded), {rec['by_hand']} started by hand")
    print(f"\nTwo fixed times (to {POLLING_FROM:%d %b %Y}): {rec['fixed_runs']} runs were started for {rec['fixed_slots']} slots")
    print(f"  started more than an hour after the latest slot before them: {rec['over_an_hour']} of {rec['fixed_runs']}")
    print(f"  median: at least {hm(rec['median_minutes'])}; latest: at least {rec['latest_hours']:.1f} hours")
    for month, med in rec["median_minutes_by_month"].items():
        print(f"    {month}: {rec['runs_by_month'][month]:3d} runs, median at least {hm(med)}")
    if rec["named_runs"]:
        print(f"\nThe {rec['named_runs']} of them whose log names the slot time (runs {rec['named_first_number']} to "
              f"{rec['named_last_number']}, {rec['named_first']:%d %b} to {rec['named_last']:%d %b %Y}), against that time's latest slot:")
        print(f"  started more than an hour late: {rec['named_over_an_hour']} of {rec['named_runs']}")
        print(f"  median: at least {hm(rec['named_median_minutes'])}; latest: at least {rec['named_latest_hours']:.1f} hours")
    print(f"\nPolling ({POLLING_FROM:%d %b} to {SWITCHED_OFF:%d %b %Y}, {rec['polling_hours']:.1f} hours): GitHub started "
          f"{rec['polling_runs']} runs; the cron lines asked for {rec['polling_asked_for']}")
    after = " and ".join(f"{h:.1f}" for h in rec["first_polls_after_last_slot_hours"])
    print(f"  the first two started {after} hours after the last fixed slot: they may be late runs of the old lines")


if __name__ == "__main__":
    main()
