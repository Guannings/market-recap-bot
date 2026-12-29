"""The README's figures and wording, held against the code and the saved run list.

A number written into the README by hand goes stale without anyone noticing.
These tests fail when the page and the code stop saying the same thing.
"""
import datetime as dt
import importlib.util
import json
import pathlib
import shutil
import subprocess

import pytest

import market_recap as m

ROOT = pathlib.Path(__file__).resolve().parents[1]
README = (ROOT / "README.md").read_text(encoding="utf-8")
FLAT = " ".join(README.split())


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_schedule_record_is_what_the_saved_run_list_gives():
    sr = load(ROOT / "schedule_record" / "schedule_record.py", "schedule_record")
    rec = sr.record(json.loads(sr.SAVED.read_text()), json.loads(sr.SAVED_LINES.read_text()))
    assert f"{rec['runs']} runs from 23 June to 7 December 2026" in FLAT
    assert (rec["first"].date(), rec["last"].date()) == (dt.date(2026, 6, 23), dt.date(2026, 12, 7))
    assert f"GitHub started {rec['fixed_runs']} runs for the {rec['fixed_slots']} slots" in FLAT
    assert f"{rec['over_an_hour']} of the {rec['fixed_runs']} started more than an hour after their slot" in FLAT
    assert f"The median was at least {sr.hm(rec['median_minutes'])};" in FLAT
    months = rec["median_minutes_by_month"]
    full = {k: v for k, v in months.items() if rec["runs_by_month"][k] >= 10}       # December has four runs
    low, high = min(full, key=full.get), max(full, key=full.get)
    assert (low, high) == ("2026-08", "2026-11")
    assert (f"from {sr.hm(full[low]).replace('0 h ', '')} in August, the lowest, to "
            f"{sr.hm(full[high])} in November") in FLAT
    assert f"at least {rec['latest_hours']:.1f} hours late" in FLAT
    # how many slots got no run cannot be read from the list (see the script's own note): the page does not say
    assert "got no run" not in FLAT and "slots_without" not in (ROOT / "schedule_record" / "schedule_record.py").read_text()
    assert "Whether the two slots without a run were dropped" in FLAT and rec["fixed_slots"] - rec["fixed_runs"] == 2
    assert f"the cron lines asked for {rec['polling_asked_for']} runs in {rec['polling_hours']:.1f} hours" in FLAT
    assert f"GitHub started {rec['polling_runs']}." in FLAT
    first, second = rec["first_polls_after_last_slot_hours"]
    assert f"The first two of them started {first:.1f} and {second:.1f} hours after the last fixed slot" in FLAT
    # the runs whose log names the cron line
    assert (rec["named_runs"], rec["named_first_number"], rec["named_last_number"]) == (92, 149, 240)
    assert (rec["named_first"].date(), rec["named_last"].date()) == (dt.date(2026, 9, 30), dt.date(2026, 12, 3))
    assert f"{rec['named_runs']} of these runs (30 September to 3 December)" in FLAT
    assert rec["named_over_an_hour"] == rec["named_runs"]
    assert (f"each of the {rec['named_runs']} started more than an hour late, the median at least "
            f"{sr.hm(rec['named_median_minutes'])} and the latest at least {rec['named_latest_hours']:.1f} hours") in FLAT
    assert f"{rec['scheduled_ok']} of the {rec['scheduled']} scheduled runs succeeded once started" in FLAT
    assert rec["scheduled_failed"] == [71] and rec["by_hand"] == 6


def test_the_schedule_record_measures_what_it_says():
    """Two made-up runs, so that the arithmetic is checked on something small."""
    sr = load(ROOT / "schedule_record" / "schedule_record.py", "schedule_record_small")
    runs = [{"number": 1, "event": "schedule", "conclusion": "success", "createdAt": "2026-06-23T17:30:00Z"},
            {"number": 2, "event": "schedule", "conclusion": "success", "createdAt": "2026-06-24T01:30:00Z"},  # 2 h after 23:30
            {"number": 3, "event": "workflow_dispatch", "conclusion": "failure", "createdAt": "2026-06-23T09:00:00Z"}]
    rec = sr.record(runs)
    assert (rec["scheduled"], rec["by_hand"], rec["fixed_runs"], rec["polling_runs"]) == (2, 1, 2, 0)
    assert rec["median_minutes"] == 75.0 and rec["latest_hours"] == 2.0 and rec["over_an_hour"] == 1
    assert rec["named_runs"] == 0
    # with the cron line from the log, a run is held against the latest slot of ITS time: run 1, started at 17:30
    # by the 23:30 line, belongs to the evening before at the latest
    rec = sr.record(runs, {"1": "30 23 * * 1-5", "2": "30 23 * * 1-5"})
    assert rec["named_runs"] == 2 and rec["named_latest_hours"] == 18.0 and rec["named_median_minutes"] == 600.0
    assert rec["named_over_an_hour"] == 2 and (rec["named_first_number"], rec["named_last_number"]) == (1, 2)
    assert rec["median_minutes"] == 75.0                                         # the list-only figures do not move
    assert sr.slot_at_or_before(sr.when("2026-06-23T17:30:00Z"), [(23, 30)]) == sr.when("2026-06-22T23:30:00Z")
    assert sr.slot_at_or_before(sr.when("2026-06-27T10:00:00Z")) == sr.when("2026-06-26T23:30:00Z")      # a Saturday
    assert len(sr.slots_between(sr.when("2026-06-22T00:00:00Z"), sr.when("2026-06-29T00:00:00Z"))) == 10
    # one hour of polling: minutes 7 and 37, and the 17:00 slot on a weekday
    assert sr.polls_asked_for(sr.when("2026-12-04T16:30:00Z"), sr.when("2026-12-04T17:30:00Z")) == 3
    assert sr.polls_asked_for(sr.when("2026-12-05T16:30:00Z"), sr.when("2026-12-05T17:30:00Z")) == 2      # a Saturday
    assert sr.hm(292.4) == "4 h 52 min" and sr.hm(47) == "0 h 47 min"


def test_the_times_and_limits_are_the_codes():
    assert m.SESSION_SLOTS_UTC == {"europe": (18, 0), "us": (23, 30)}
    assert "after `23:30 UTC` Mon–Fri" in FLAT and "after `18:00 UTC` Mon–Fri" in FLAT
    # the workflow's two polls at the slot times are those times
    workflow_text = (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")
    for hh, mm in m.SESSION_SLOTS_UTC.values():
        assert f'- cron: "{mm} {hh} * * 1-5"' in workflow_text
    # Europe's limit ends before the US slot: its recap is not sent after the US one
    europe, us = m.SESSION_SLOTS_UTC["europe"], m.SESSION_SLOTS_UTC["us"]
    assert europe[0] * 60 + europe[1] + m.MAX_LATE_HOURS["europe"] * 60 <= us[0] * 60 + us[1]
    assert f"(Europe {m.MAX_LATE_HOURS['europe']}h, US {m.MAX_LATE_HOURS['us']}h)" in FLAT
    assert (f"(no send on record, or none in the last {m.FRESH_START_DAYS} days) only sends a slot less than "
            f"{m.BOOTSTRAP_LATE_HOURS} hours old") in FLAT
    assert f"a run from {m.EARLY_SEND_MINUTES} minutes before a slot onwards counts as that slot's send" in FLAT
    assert f"the session ended less than {m.CLOSE_GRACE_MINUTES} minutes ago" in FLAT
    assert f"so the {m.CLOSE_GRACE_MINUTES} minutes are an allowance" in FLAT
    # what the page says of the Europe recap's own rows, summer and winter
    europe = dt.timezone.utc
    hh, mm = m.SESSION_SLOTS_UTC["europe"]
    winter = dt.datetime(2026, 12, 2, hh, mm, tzinfo=europe)
    summer = dt.datetime(2026, 7, 1, hh, mm, tzinfo=europe)
    home = [t for _, t in m.EU_INDICES]
    assert {m.bar_status(t, winter.date(), winter) for t in home} == {"close"}           # "closes all year"
    assert {m.bar_status(t, summer.date(), summer) for t in home} == {"close"}
    assert (hh, mm) == (18, 0) and "**The Europe recap's slot.** It is 18:00 UTC" in FLAT
    # "Until December 2026 the slot was 17:00 UTC, which in winter is half an hour after the bells"
    assert {m.bar_status(t, winter.date(), winter.replace(hour=17, minute=0)) for t in home} == {"settling"}
    assert "Until December 2026 the slot was 17:00 UTC" in FLAT
    assert f"dropped when more than {m.ONCHAIN_MAX_AGE_DAYS} days old" in FLAT
    assert m.FNG_MAX_AGE_DAYS == 1 and "only if it is today's or yesterday's" in FLAT
    assert f"due in the next {m.CALENDAR_DAYS} days" in FLAT
    # the Mac job: two rounds of three attempts, half an hour apart
    run_due = (ROOT / "mac" / "run_due.sh").read_text(encoding="utf-8")
    assert m.MAX_ATTEMPTS_PER_SLOT == 6 and "\nCOOLDOWN_SECONDS=1800\n" in run_due and 'while [ "$TRY" -lt 3 ]' in run_due
    # and after a run that could not write its record, one alert and twelve hours
    assert "\nLONG_COOLDOWN_SECONDS=43200\n" in run_due and "the Mac looks again 12 hours later" in FLAT
    assert 43200 > max(m.MAX_LATE_HOURS.values()) * 3600
    assert "Three failed attempts: you get an alert email, one more round 30 minutes later, then that slot is dropped." in FLAT
    # the workflow's polling lines
    workflow = (ROOT / ".github" / "workflows" / "recap.yml").read_text(encoding="utf-8")
    assert '- cron: "7,37 * * * *"' in workflow and "(`7,37 * * * *`, plus one poll at each slot time)" in FLAT


def test_the_words_on_a_row_are_the_codes():
    now = dt.datetime(2026, 12, 29, 6, 38, tzinfo=dt.timezone.utc)
    marks = {status: m.row_mark({"status": status, "asof": dt.date(2026, 12, 24)})
             for status in ("close", "live", "settling", "old", "latest", None)}
    assert marks == {"close": "", "live": "still trading", "settling": "just closed",
                     "old": "close of Thu 24 Dec", "latest": "", None: ""}
    for words in ("*still trading*", "*just closed*", "*close of Thu 24 Dec*"):
        assert f"| {words} |" in README
    assert m.bar_status("^FTSE", dt.date(2026, 12, 24), now) == "old"          # the README's example is this week's


def test_every_region_is_named():
    listed = FLAT.split("grouped by region (")[1].split(")")[0]
    assert [r.strip() for r in listed.replace("China, Taiwan & India", "CTI").split(",")] == [
        r.replace("China, Taiwan & India", "CTI") for r in
        ["Global", "United States", "United Kingdom", "Europe", "Japan & Korea", "China, Taiwan & India",
         "Middle East", "Australia", "Other"]]
    assert set(m.REGION_ORDER) == {"Global", "United States", "United Kingdom", "Europe", "Japan & Korea",
                                   "China, Taiwan & India", "Middle East", "Australia", "Other"}


def test_the_ranking_is_the_one_described():
    def score(title, **extra):
        return m.score_headline({"title": title, **extra})

    assert score("a quiet day", wrap=True) == 6.0
    assert score("cpi") == 3.0 and score("payrolls and gdp") == 6.0 and score("rate cut after selloff") == 6.0
    assert score("earnings") == 1.5 and score("merger") == 1.5
    assert score("nvidia") == 1.0 and len(m.BIGCAP_TERMS) == 18
    assert {"alphabet", "google"} <= set(m.BIGCAP_TERMS) and score("alphabet's google") == 2.0
    assert score("a quiet day", age=0.0) == 2.0 and score("a quiet day", age=48.0) == 0.0
    assert ("6 points for a market-wrap title, 3 for each central-bank, macro-data or big-move term "
            '(CPI, payrolls, GDP, "rate cut", "selloff"), 1.5 for each company-news term (earnings, merger), '
            "1 for each very large company's name in it (a list of 18 names; Alphabet and Google are both on it), "
            "and up to 2 for freshness") in FLAT


def test_the_notices_and_the_files_named_exist():
    assert m.FRED_NOTICE in FLAT
    assert "CC BY-NC 4.0" in FLAT and "alternative.me" in FLAT
    for path in ("mac/install.sh", "mac/status.sh", "mac/uninstall.sh", "mac/run_due.sh",
                 "schedule_record/schedule_record.py", ".github/workflows/recap.yml",
                 ".github/workflows/validate.yml", ".github/workflows/autofix.yml", ".env.example"):
        assert (ROOT / path).exists(), path
    for name in ("install.sh", "status.sh", "uninstall.sh"):
        assert f"bash mac/{name}" in README
    assert "python schedule_record/schedule_record.py" in README
    for name in ("MARKET_CLOSE", "BLOCKED_DOMAINS", "BLOCKED_SOURCE_SUBSTRINGS", "BLOCKED_PATH_PARTS", "MAX_LATE_HOURS",
                 "BLOCKED_HOST_ENDINGS", "BLOCKED_PUBLISHER_NAMES", "REGION_PATTERNS", "REGION_KEYWORDS", "COMPANY_REGION",
                 "MAX_ATTEMPTS_PER_SLOT", "SESSION_SLOTS_UTC", "SNAPSHOT_GAUGES", "CRYPTO_KIND_CAPS", "ONCHAIN_METRICS"):
        assert f"`{name}`" in README and hasattr(m, name), name
    # the Mac scripts' own name for the job and for the state address, as the README gives them
    install = (ROOT / "mac" / "install.sh").read_text(encoding="utf-8")
    assert 'LABEL="com.guannings.market-recap-bot"' in install and "STATE_URL=" in install
    assert "`com.guannings.market-recap-bot`" in README


def test_what_the_page_says_of_the_workflows():
    workflows = {p.name: "\n".join(line for line in p.read_text(encoding="utf-8").splitlines()
                                   if not line.lstrip().startswith("#"))
                 for p in (ROOT / ".github" / "workflows").glob("*.yml")}
    # "A person merges it. Nothing is merged by itself."
    assert "A person merges it. Nothing is merged by itself." in FLAT
    assert all("gh pr merge" not in body for body in workflows.values())
    assert "`validate.yml` runs for every pull request, with a read-only token and no secret" in FLAT
    assert "paths:" not in workflows["validate.yml"] and "secrets." not in workflows["validate.yml"]
    assert "One issue is open at a time" in FLAT and "gh issue comment" in workflows["autofix.yml"]
    assert "GH_TOKEN: ${{ secrets.AUTOFIX_PAT || secrets.GITHUB_TOKEN }}" in workflows["autofix.yml"]
    assert workflows["autofix.yml"].count("secrets.") == 2 and "AUTOFIX_PAT" not in workflows["recap.yml"]
    # the optional settings reach the sending workflow as the page says they can
    for line in ("ENCRYPTION_WATCH: ${{ vars.ENCRYPTION_WATCH }}", "CRYPTO_MARKET: ${{ vars.CRYPTO_MARKET }}",
                 "FRED_API_KEY: ${{ secrets.FRED_API_KEY }}"):
        assert line in workflows["recap.yml"]
    # the mail login goes to the two steps that send, and to no other
    assert workflows["recap.yml"].count("GMAIL_APP_PASSWORD: ${{ secrets.GMAIL_APP_PASSWORD }}") == 2
    assert "GMAIL" not in workflows["validate.yml"] and "GMAIL" not in workflows["autofix.yml"]


def test_the_licence_file_is_the_standard_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License\n") and text.rstrip().endswith("OTHER DEALINGS IN THE\nSOFTWARE.")
    assert "Released under the [MIT License](LICENSE)." in README


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
@pytest.mark.parametrize("name", ["install.sh", "run_due.sh", "status.sh", "uninstall.sh"])
def test_the_mac_scripts_parse(name):
    """`bash -n` reads a script without running any of it."""
    done = subprocess.run(["bash", "-n", str(ROOT / "mac" / name)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
