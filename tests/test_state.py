"""The two record files, and what a run does when it cannot write them.

`.last_sent.json` says which slot went out; `.sent_news.json` which stories. Both saves used to
catch every error, print a line and carry on, and `main()` then ended as a success. A recap that
went out but was not recorded stayed "due": the Mac job asks every minute, so it would have gone
out every minute, for up to ten hours (found by the independent review; five checks one minute
apart gave five emails).
"""
import datetime as dt
import json
import os
import pathlib

import pytest

import market_recap as m
from world import CNBC, World, at, day, entry, run, state, the_email

ROOT = pathlib.Path(__file__).resolve().parents[1]


def one_day(text):
    return lambda ticker: [day(text) - dt.timedelta(days=1), day(text)]


def unwritable(monkeypatch, name="LAST_SENT_PATH"):
    """Point a record file at a folder that does not exist: every write to it fails."""
    monkeypatch.setattr(m, name, os.path.join(os.path.dirname(getattr(m, name)), "no-such-folder", "record.json"))


# ----------------------------- written whole or not at all -------------------


def test_a_record_is_replaced_whole_or_left_as_it_was(tmp_path, monkeypatch):
    """`open(path, "w")` emptied the file before writing: a save cut short left an empty record,
    which reads as "no history" (every story forgotten, the slot due again)."""
    path = tmp_path / "record.json"
    m._write_json(str(path), {"a": 1}, 1, newline=True)
    assert path.read_text() == '{\n "a": 1\n}\n'
    with pytest.raises(TypeError):
        m._write_json(str(path), {"a": object()}, 1)           # cannot be written: fails part-way through
    assert path.read_text() == '{\n "a": 1\n}\n'                # the old record is still there, whole
    assert sorted(f.name for f in tmp_path.iterdir()) == ["record.json"]     # and no half-written file beside it
    assert oct(path.stat().st_mode & 0o777) == "0o644"


def test_the_two_records_keep_their_format():
    m.save_sent({"https://example.test/a": 1.5})
    assert open(m.STATE_PATH).read() == '{\n"https://example.test/a": 1.5\n}'
    m.save_last_sent({"sent": {"us": at("2026-12-02 23:30")}, "attempts": {"europe": (at("2026-12-03 18:00"), 2)}})
    assert open(m.LAST_SENT_PATH).read() == (
        '{\n "sent": {\n  "us": "2026-12-02T23:30:00+00:00"\n },\n "attempts": {\n  "europe": {\n'
        '   "slot": "2026-12-03T18:00:00+00:00",\n   "n": 2\n  }\n }\n}\n')
    assert m.load_last_sent() == {"sent": {"us": at("2026-12-02 23:30")}, "attempts": {"europe": (at("2026-12-03 18:00"), 2)}}


def test_a_save_that_fails_says_so(monkeypatch):
    unwritable(monkeypatch)
    unwritable(monkeypatch, "STATE_PATH")
    with pytest.raises(OSError):
        m.save_last_sent({"sent": {}, "attempts": {}})
    with pytest.raises(OSError):
        m.save_sent({})
    with pytest.raises(OSError):
        m.note_attempt("us", at("2026-12-02 23:30"))
    with pytest.raises(OSError):
        m.mark_sent("us", at("2026-12-02 23:30"))


# ----------------------------- a run that cannot record ----------------------


def test_when_the_record_cannot_be_written_nothing_is_sent(monkeypatch, recorder, capsys):
    """The reviewer's case: five checks one minute apart."""
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    for name in ("fetch_bars_batch", "send_email"):
        monkeypatch.setattr(m, name, lambda *a, **k: pytest.fail("nothing is fetched or sent without a record"))
    unwritable(monkeypatch)
    codes = []
    for minute in range(5):
        world.now = at("2026-12-02 23:30") + dt.timedelta(minutes=minute)
        assert m.due_sessions(world.now, m.load_last_sent()) == ["us"]          # nothing on record: still owed
        with pytest.raises(SystemExit) as stop:
            run(monkeypatch, "--session", "us")
        codes.append(stop.value.code)
    assert codes == [m.EXIT_NOT_SENT_NO_RECORD] * 5 == [3] * 5
    assert recorder.calls == []
    err = capsys.readouterr().err
    assert "cannot be written" in err and "Nothing is sent" in err


def test_a_recap_that_went_out_and_could_not_be_recorded_ends_with_its_own_code(monkeypatch, recorder, capsys):
    """The record can be written when the run starts and not when the recap has gone."""
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    real, tries = m.mark_sent, []

    def fails(session, now):
        tries.append(session)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(m, "mark_sent", fails)
    with pytest.raises(SystemExit) as stop:
        run(monkeypatch, "--session", "us")
    assert stop.value.code == m.EXIT_SENT_NOT_RECORDED == 4
    assert len([c for c in recorder.calls if c[0] == "sendmail"]) == 1 and tries == ["us"] * 3
    assert "WAS SENT" in capsys.readouterr().err
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}
    assert real is not fails


def test_one_failed_write_of_the_slot_is_tried_again(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    real, calls = m.mark_sent, []

    def once(session, now):
        calls.append(session)
        if len(calls) == 1:
            raise OSError("busy")
        real(session, now)

    monkeypatch.setattr(m, "mark_sent", once)
    run(monkeypatch, "--session", "us")
    assert len(calls) == 2 and state()["sent"] == {"us": "2026-12-02T23:30:00+00:00"}


def test_a_lost_list_of_stories_is_a_warning_and_the_slot_is_still_recorded(monkeypatch, recorder, capsys):
    """The slot is written first: it is what keeps the recap from going out again."""
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"),
          feeds={CNBC: [entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/a.html")]})
    unwritable(monkeypatch, "STATE_PATH")
    run(monkeypatch, "--session", "us")                         # ends normally
    the_email(recorder)
    assert state() == {"sent": {"us": "2026-12-02T23:30:00+00:00"}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 23:31"), m.load_last_sent()) == []
    assert "the next recap may repeat some" in capsys.readouterr().err


def test_the_slot_is_recorded_before_the_stories(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    order = []
    real_mark, real_save = m.mark_sent, m.save_sent
    monkeypatch.setattr(m, "mark_sent", lambda *a: order.append("slot") or real_mark(*a))
    monkeypatch.setattr(m, "save_sent", lambda *a: order.append("stories") or real_save(*a))
    run(monkeypatch, "--session", "us")
    assert order == ["slot", "stories"]


# ----------------------------- the workflow's two steps ----------------------


def test_the_attempt_can_be_counted_on_its_own_and_then_not_counted_again(monkeypatch, recorder):
    """The workflow counts the attempt, pushes the record, and only then sends."""
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    for name in ("fetch_bars_batch", "send_email"):
        monkeypatch.setattr(m, name, lambda *a, **k: pytest.fail("--count-attempt fetches and sends nothing"))
    run(monkeypatch, "--session", "us", "--count-attempt")
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}
    assert recorder.calls == []
    monkeypatch.undo()


def test_a_send_after_the_count_does_not_count_twice(monkeypatch, recorder):
    recorder.fail_first = 99
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    run(monkeypatch, "--session", "us", "--count-attempt")
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        run(monkeypatch, "--session", "us", "--attempt-counted")
    assert state()["attempts"]["us"]["n"] == 1
    with pytest.raises(SystemExit):
        run(monkeypatch, "--session", "us")                     # the plain run counts for itself
    assert state()["attempts"]["us"]["n"] == 2


def test_counting_the_attempt_fails_loudly_without_a_record(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    unwritable(monkeypatch)
    with pytest.raises(SystemExit) as stop:
        run(monkeypatch, "--session", "us", "--count-attempt")
    assert stop.value.code == 3


# ----------------------------- which slot a send belongs to ------------------


def test_a_send_just_before_a_slot_is_that_slots_send(monkeypatch, recorder):
    """By hand at 23:25 UTC the record got the previous day's slot, and the slot's own poll five
    minutes later sent the recap again."""
    World(monkeypatch, at("2026-12-02 23:25"), one_day("2026-12-02"))
    run(monkeypatch, "--session", "us")
    subject, _, _ = the_email(recorder)
    assert subject == "Market Recap — Wed, Dec 02, 2026 (EU + US sessions)"
    assert state() == {"sent": {"us": "2026-12-02T23:30:00+00:00"}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 23:30"), m.load_last_sent()) == []
    assert m.due_sessions(at("2026-12-03 23:30"), m.load_last_sent()) == ["us"]         # the next day's is owed as usual


@pytest.mark.parametrize("now, slot", [
    ("2026-12-02 23:30", "2026-12-02 23:30"),
    ("2026-12-02 23:20", "2026-12-02 23:30"),       # ten minutes early
    ("2026-12-02 23:19", "2026-12-01 23:30"),       # earlier than that it is a run of its own
    ("2026-12-03 09:00", "2026-12-02 23:30"),       # late
    ("2026-12-04 23:25", "2026-12-04 23:30"),       # a Friday
    ("2026-12-05 23:25", "2026-12-04 23:30"),       # a Saturday has no slot to be early for
])
def test_the_slot_of_a_send(now, slot):
    assert m.EARLY_SEND_MINUTES == 10
    assert m.slot_of_a_send("us", at(now)) == at(slot)


def test_being_early_does_not_make_a_slot_due():
    nothing_sent_today = {"sent": {"us": at("2026-12-01 23:30"), "europe": at("2026-12-02 18:00")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 23:25"), nothing_sent_today) == []
    assert m.due_sessions(at("2026-12-02 23:30"), nothing_sent_today) == ["us"]


def test_on_a_holiday_an_early_send_is_still_about_the_slots_day(monkeypatch, recorder):
    def bars(ticker):
        us = ticker in {"^GSPC", "^IXIC", "^DJI", "^RUT", "^TNX", "^FVX", "^TYX"}
        return [day("2026-11-24"), day("2026-11-25")] if us else [day("2026-11-25"), day("2026-11-26")]

    World(monkeypatch, at("2026-11-26 23:25"), bars)            # Thanksgiving, five minutes early
    run(monkeypatch, "--session", "us")
    subject, _, _ = the_email(recorder)
    assert subject == "Market Recap — Thu, Nov 26, 2026 (US markets shut)"


# ----------------------------- a bot that is being switched on ---------------


def test_an_old_record_is_a_fresh_start():
    """A record always exists in a clone of this repository, and a first install on a Mac downloads
    it, so "no record of any earlier send" never applied to either. With the record this repository
    ships (one US send, 4 December), switching the bot on at 22:30 UTC sent a Europe recap that was
    five and a half hours old."""
    shipped = json.loads((ROOT / ".last_sent.json").read_text())
    assert shipped == {"sent": {"us": "2026-12-04T23:30:00+00:00"}, "attempts": {}}
    record = {"sent": {"us": at("2026-12-04 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-29 22:30"), record) == []          # Europe's slot is 4.5 h old
    assert m.due_sessions(at("2026-12-30 03:00"), record) == []          # the US slot is 3.5 h old
    assert m.due_sessions(at("2026-12-29 19:30"), record) == ["europe"]  # 1.5 h old: fresh enough
    assert m.due_sessions(at("2026-12-29 23:40"), record) == ["us"]
    assert m.FRESH_START_DAYS == 4 and m.BOOTSTRAP_LATE_HOURS == 2


def test_the_newest_send_of_any_session_says_whether_the_bot_is_running():
    """A bot that sent the US recap last night is running, however old its last Europe send is."""
    record = {"sent": {"europe": at("2026-11-02 18:00"), "us": at("2026-12-01 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 21:00"), record) == ["europe"]          # three hours late: the long window
    record = {"sent": {"europe": at("2026-12-01 18:00"), "us": at("2026-11-02 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-03 03:00"), record) == ["us"]              # the same, the other way round
    both_old = {"sent": {"europe": at("2026-11-02 18:00"), "us": at("2026-11-02 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 21:00"), both_old) == []


def test_a_bot_that_is_running_keeps_the_long_window_over_a_weekend():
    friday = {"sent": {"europe": at("2026-12-04 18:00"), "us": at("2026-12-04 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-07 22:30"), friday) == ["europe"]       # Monday, 4.5 h late, 71 h after Friday's
    assert m.due_sessions(at("2026-12-08 09:00"), friday) == ["us"]           # Tuesday morning, 9.5 h late
    # a Mac that was off from Friday night to Wednesday is being switched on again
    assert m.due_sessions(at("2026-12-09 22:30"), friday) == []
    assert m.due_sessions(at("2026-12-09 19:00"), friday) == ["europe"]       # an hour old: fresh enough


# ----------------------------- who it goes to --------------------------------


@pytest.mark.parametrize("value, expected", [
    (None, ["bot@example.test"]),
    ("", ["bot@example.test"]),                     # a GitHub secret that is not set arrives empty
    (" , ", ["bot@example.test"]),
    ("one@example.test", ["one@example.test"]),
    (" one@example.test ,two@example.test,", ["one@example.test", "two@example.test"]),
])
def test_without_recipients_the_recap_goes_to_the_sender(value, expected, monkeypatch, recorder):
    if value is None:
        monkeypatch.delenv("RECIPIENTS")
    else:
        monkeypatch.setenv("RECIPIENTS", value)
    assert m.recipient_list("bot@example.test") == expected
    m.send_email("s", "t", "<p>h</p>")
    sendmail = [c for c in recorder.calls if c[0] == "sendmail"][0]
    assert list(sendmail[2]) == expected and f"To: {', '.join(expected)}" in sendmail[3]


def test_every_place_that_reads_recipients_treats_empty_as_unset():
    files = {name: (ROOT / name).read_text(encoding="utf-8")
             for name in ("market_recap.py", ".github/workflows/recap.yml", "mac/run_due.sh", "mac/install.sh")}
    for name, text in files.items():
        assert 'os.environ.get("RECIPIENTS",' not in text, name      # a default is not used for an EMPTY value
    assert 'os.environ.get("RECIPIENTS") or ""' in files["market_recap.py"]
    assert '(os.environ.get("RECIPIENTS") or s).split(",")' in files[".github/workflows/recap.yml"]
    assert '(os.environ.get("RECIPIENTS") or sender or "").split(",")' in files["mac/run_due.sh"]
    assert "to = m.recipient_list(sender)" in files["mac/install.sh"]
    assert 'printf \'%s\' "${RECIPIENTS:-${GMAIL_ADDRESS:-}}"' in files["mac/install.sh"]      # the shell's own reading
