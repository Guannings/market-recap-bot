"""The whole run, from the command line to the email and the two state files.

Yahoo, the feeds, the crypto sources, the clock and Gmail are replaced; the
rest is the bot's own code, `main()` included. Until December 2026 no test ran
`main()`.
"""
import datetime as dt

import pytest

import market_recap as m
from world import ALL_TICKERS, CNBC, NEW_YORK, World, at, day, days, entry, line_of, run, state, the_email


def thanksgiving(ticker):
    """Bars as they stood at 23:30 UTC on Thursday 26 November 2026: New York had not traded."""
    if ticker in NEW_YORK:
        return days("2026-11-24", "2026-11-25")
    if ticker == "^AXJO":
        return days("2026-11-25", "2026-11-26", "2026-11-27")      # 10:30 on Friday in Sydney
    return days("2026-11-25", "2026-11-26")


def one_day(text):
    """Every ticker has a bar of this day and of the day before."""
    return lambda ticker: [day(text) - dt.timedelta(days=1), day(text)]


def test_a_us_recap_on_a_us_holiday_says_so_from_subject_to_state(monkeypatch, recorder, capsys):
    story = entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/2026/11/26/fed.html")
    world = World(monkeypatch, at("2026-11-26 23:30"), thanksgiving, feeds={CNBC: [story]},
                  calendar=[(day("2026-11-27"), "PCE inflation")])
    run(monkeypatch, "--session", "us")

    subject, text, html = the_email(recorder)
    assert subject == "Market Recap — Thu, Nov 26, 2026 (US markets shut)"
    assert text.startswith("MARKET RECAP — Thursday, November 26, 2026 "
                           "(US markets were shut; figures are the close of Wed, Nov 25)\n")
    assert "\nUS INDICES\n" in text and "US INDICES (CLOSE)" not in text
    assert "  S&P 500: 100.00  (+1.01%)  [close of Wed 25 Nov]" in text
    assert "\nEUROPE (CLOSE)\n" in text
    # Sydney is already in Friday: the row is Thursday's close, the recap's day, not Friday's first half hour
    asx = ALL_TICKERS.index("^AXJO")
    assert line_of(text, "  ASX 200 (Australia): ") == f"  ASX 200 (Australia): {99.0 + asx:,.2f}  ({1 / (98.0 + asx):+.2%})"
    assert "\nASIA-PACIFIC (CLOSE)\n" in text and "[still trading]" not in text
    assert "US 10Y Treasury: " in text and "[close of Wed 25 Nov]" in text.split("US 10Y Treasury: ")[1].split("\n")[0]
    assert "S&P 500" not in text.split("Gainers:")[1].split("\n\n")[0]          # no mover from an earlier day
    assert "    - Fed holds rates steady as inflation cools (https://www.cnbc.com/2026/11/26/fed.html)" in text
    assert ">US Indices</h3>" in html and "· close of Wed 25 Nov</span>" in html
    # the calendar starts on the 27th: it is 18:30 in New York on the 26th
    assert world.asked["calendar from"] == day("2026-11-27")
    assert "COMING UP — US DATA\n  Fri Nov 27: PCE inflation" in text and text.endswith(m.FRED_NOTICE)
    # every ticker of the tables was asked for in the one request
    assert world.asked["tickers"] == ALL_TICKERS
    connect, login, sendmail = recorder.calls
    assert connect[4].check_hostname is True
    assert sendmail[2] == ("one@example.test", "two@example.test")
    assert capsys.readouterr().out == "Sent to 2 recipients.\n"

    assert state() == {"sent": {"us": "2026-11-26T23:30:00+00:00"}, "attempts": {}}
    assert m.due_sessions(world.now + dt.timedelta(minutes=30), m.load_last_sent()) == []     # no later poll repeats it

    # the next recap does not repeat the story
    recorder.calls.clear()
    world.now = at("2026-11-27 23:30")
    world.bars = one_day("2026-11-27")
    run(monkeypatch, "--session", "us")
    subject, text, _ = the_email(recorder)
    assert subject == "Market Recap — Fri, Nov 27, 2026 (EU + US sessions)"
    assert "Fed holds rates steady" not in text and "No new market headlines since the last recap." in text
    assert "\nUS INDICES (CLOSE)\n" in text and "[close of" not in text


def test_a_dry_run_prints_the_recap_and_leaves_no_trace(monkeypatch, recorder, capsys):
    import os
    World(monkeypatch, at("2026-12-02 18:00"), one_day("2026-12-02"))
    run(monkeypatch, "--session", "europe", "--dry-run")
    out = capsys.readouterr().out
    assert "EUROPE & UK MARKET RECAP — Wednesday, December 02, 2026 (UK & Europe close)" in out
    assert "  S&P 500: " in out and "[still trading]" in out.split("  S&P 500: ")[1].split("\n")[0]     # noon in New York
    assert "  Bitcoin 108.00 (+0.93%)" in out
    assert out.rstrip().endswith("[dry-run] Email not sent. (state file unchanged)")
    assert recorder.calls == []
    assert not os.path.exists(m.LAST_SENT_PATH) and not os.path.exists(m.STATE_PATH)


def test_due_asks_nothing_of_the_network(monkeypatch, capsys):
    def no(*a, **k):
        raise AssertionError("--due must not fetch anything")

    monkeypatch.setattr(m, "_utcnow", lambda: at("2026-12-02 18:30"))
    for name in ("fetch_bars_batch", "fetch_bars", "fetch_all_bars", "_parse_feed", "fetch_crypto_market", "send_email"):
        monkeypatch.setattr(m, name, no)
    run(monkeypatch, "--due")
    assert capsys.readouterr().out == "europe\n"
    monkeypatch.setattr(m, "_utcnow", lambda: at("2026-12-05 12:00"))          # a Saturday
    run(monkeypatch, "--due")
    assert capsys.readouterr().out == "\n"


def test_when_no_price_comes_back_nothing_is_sent_and_the_attempt_is_counted(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-02 23:30"), lambda ticker: [])
    with pytest.raises(SystemExit, match="All market data came back empty"):
        run(monkeypatch, "--session", "us")
    assert recorder.calls == []
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}


def test_a_send_that_fails_is_not_recorded_as_sent(monkeypatch, recorder):
    recorder.fail_first = 99
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"),
          feeds={CNBC: [entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/a.html")]})
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        run(monkeypatch, "--session", "us")
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}
    import os
    assert not os.path.exists(m.STATE_PATH)                    # the story was not sent, so it is not marked as sent
    assert m.due_sessions(at("2026-12-02 23:40"), m.load_last_sent()) == ["us"]         # still owed: the next poll retries


def test_a_slot_is_given_up_after_its_attempts(monkeypatch, recorder):
    recorder.fail_first = 10 ** 6
    World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    m.save_last_sent({"sent": {"europe": at("2026-12-02 18:00")}, "attempts": {}})
    for n in range(1, m.MAX_ATTEMPTS_PER_SLOT + 1):
        assert m.due_sessions(at("2026-12-02 23:35"), m.load_last_sent()) == ["us"]
        with pytest.raises(SystemExit):
            run(monkeypatch, "--session", "us")
        assert state()["attempts"]["us"]["n"] == n
    assert m.due_sessions(at("2026-12-02 23:35"), m.load_last_sent()) == []
