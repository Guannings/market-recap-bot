"""The whole run, from the command line to the email and the two state files.

Yahoo, the feeds, the crypto sources, the clock and Gmail are replaced; the
rest is the bot's own code, `main()` included. Until December 2026 no test ran
`main()`.
"""
import datetime as dt
import email
import json
import socket
import sys
import time
import types

import pytest

import market_recap as m

UTC = dt.timezone.utc
CNBC = "https://www.cnbc.com/id/20910258/device/rss/rss.html"
NEW_YORK = {"^GSPC", "^IXIC", "^DJI", "^RUT", "^TNX", "^FVX", "^TYX"}


def at(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def day(text):
    return dt.date.fromisoformat(text)


def entry(title, link):
    return types.SimpleNamespace(title=title, link=link, published_parsed=time.gmtime())


class World:
    """What the bot would find outside: prices by ticker, feeds by address, the crypto sources."""

    def __init__(self, monkeypatch, now, bar_day, feeds=None, calendar=None):
        self.now, self.bar_day, self.asked = now, bar_day, {}
        monkeypatch.setattr(m, "_utcnow", lambda: self.now)
        monkeypatch.setattr(m, "CRYPTO_MARKET", True)          # whatever the shell running the tests has set
        monkeypatch.setattr(m, "ENCRYPTION_WATCH", True)
        monkeypatch.setattr(m, "fetch_quotes_batch", self.batch)
        monkeypatch.setattr(m, "fetch_quote", lambda ticker: (None, None, None))
        monkeypatch.setattr(m, "_parse_feed", lambda url: types.SimpleNamespace(
            feed={"title": "Feed"}, entries=(feeds or {}).get(url, [])))
        monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: [m.crypto_quote_row(
            "Bitcoin", "BTC-USD", 2, [(now.date() - dt.timedelta(days=8 - i), 100.0 + i) for i in range(9)])])
        monkeypatch.setattr(m, "fetch_fng", lambda today=None: None)
        monkeypatch.setattr(m, "fetch_onchain", lambda today: None)
        monkeypatch.setattr(m, "fetch_stable", lambda today: None)
        monkeypatch.setattr(m, "fetch_calendar", lambda first: self.asked.setdefault("calendar from", first) and calendar)
        monkeypatch.setattr(socket, "setdefaulttimeout", lambda seconds: None)
        monkeypatch.setattr(time, "sleep", lambda seconds: None)

    def batch(self, tickers):
        self.asked["tickers"] = list(tickers)
        out = {}
        for i, ticker in enumerate(tickers):
            bar = self.bar_day(ticker)
            if bar is not None:
                out[ticker] = (100.0 + i, 99.0 + i, bar)
        return out


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["market_recap.py", *args])
    m.main()


def the_email(recorder):
    """(subject, plain text, html) of the one message that was sent."""
    sent = [c for c in recorder.calls if c[0] == "sendmail"]
    assert len(sent) == 1
    msg = email.message_from_string(sent[0][3])
    parts = {p.get_content_type(): p.get_payload(decode=True).decode("utf-8") for p in msg.walk() if not p.is_multipart()}
    subject = str(email.header.make_header(email.header.decode_header(msg["Subject"])))
    return subject, parts["text/plain"], parts["text/html"]


def state():
    with open(m.LAST_SENT_PATH) as f:
        return json.load(f)


def thanksgiving(ticker):
    """Bars as they stood at 23:30 UTC on Thursday 26 November 2026: New York had not traded."""
    if ticker in NEW_YORK:
        return day("2026-11-25")
    if ticker == "^AXJO":
        return day("2026-11-27")            # 10:30 on Friday in Sydney
    return day("2026-11-26")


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
    assert "ASX 200 (Australia): " in text and "[still trading]" in text.split("ASX 200 (Australia): ")[1].split("\n")[0]
    assert "US 10Y Treasury: " in text and "[close of Wed 25 Nov]" in text.split("US 10Y Treasury: ")[1].split("\n")[0]
    assert "S&P 500" not in text.split("Gainers:")[1].split("\n\n")[0]          # no mover from an earlier day
    assert "    - Fed holds rates steady as inflation cools (https://www.cnbc.com/2026/11/26/fed.html)" in text
    assert ">US Indices</h3>" in html and "· close of Wed 25 Nov</span>" in html
    # the calendar starts on the 27th: it is 18:30 in New York on the 26th
    assert world.asked["calendar from"] == day("2026-11-27")
    assert "COMING UP — US DATA\n  Fri Nov 27: PCE inflation" in text and text.endswith(m.FRED_NOTICE)
    # every ticker of the tables was asked for in the one request
    assert set(world.asked["tickers"]) == {t for g in (m.US_INDICES, m.EU_INDICES, m.ASIA_INDICES, m.FX, m.RATES,
                                                       m.COMMODITIES) for _, t in g}
    connect, login, sendmail = recorder.calls
    assert connect[4].check_hostname is True
    assert sendmail[2] == ("one@example.test", "two@example.test")
    assert capsys.readouterr().out == "Sent to 2 recipients.\n"

    assert state() == {"sent": {"us": "2026-11-26T23:30:00+00:00"}, "attempts": {}}
    assert m.due_sessions(world.now + dt.timedelta(minutes=30), m.load_last_sent()) == []     # no later poll repeats it

    # the next recap does not repeat the story
    recorder.calls.clear()
    world.now = at("2026-11-27 23:30")
    world.bar_day = lambda ticker: day("2026-11-27")
    run(monkeypatch, "--session", "us")
    subject, text, _ = the_email(recorder)
    assert subject == "Market Recap — Fri, Nov 27, 2026 (EU + US sessions)"
    assert "Fed holds rates steady" not in text and "No new market headlines since the last recap." in text
    assert "\nUS INDICES (CLOSE)\n" in text and "[close of" not in text


def test_a_dry_run_prints_the_recap_and_leaves_no_trace(monkeypatch, recorder, capsys):
    import os
    World(monkeypatch, at("2026-12-02 17:00"), lambda ticker: day("2026-12-02"))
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

    monkeypatch.setattr(m, "_utcnow", lambda: at("2026-12-02 17:30"))
    for name in ("fetch_quotes_batch", "fetch_quote", "_parse_feed", "fetch_crypto_market", "send_email"):
        monkeypatch.setattr(m, name, no)
    run(monkeypatch, "--due")
    assert capsys.readouterr().out == "europe\n"
    monkeypatch.setattr(m, "_utcnow", lambda: at("2026-12-05 12:00"))          # a Saturday
    run(monkeypatch, "--due")
    assert capsys.readouterr().out == "\n"


def test_when_no_price_comes_back_nothing_is_sent_and_the_attempt_is_counted(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-02 23:30"), lambda ticker: None)
    with pytest.raises(SystemExit, match="All market data came back empty"):
        run(monkeypatch, "--session", "us")
    assert recorder.calls == []
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}


def test_a_send_that_fails_is_not_recorded_as_sent(monkeypatch, recorder):
    recorder.fail_first = 99
    World(monkeypatch, at("2026-12-02 23:30"), lambda ticker: day("2026-12-02"),
          feeds={CNBC: [entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/a.html")]})
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        run(monkeypatch, "--session", "us")
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}
    import os
    assert not os.path.exists(m.STATE_PATH)                    # the story was not sent, so it is not marked as sent
    assert m.due_sessions(at("2026-12-02 23:40"), m.load_last_sent()) == ["us"]         # still owed: the next poll retries


def test_a_slot_is_given_up_after_its_attempts(monkeypatch, recorder):
    recorder.fail_first = 10 ** 6
    World(monkeypatch, at("2026-12-02 23:30"), lambda ticker: day("2026-12-02"))
    m.save_last_sent({"sent": {"europe": at("2026-12-02 17:00")}, "attempts": {}})
    for n in range(1, m.MAX_ATTEMPTS_PER_SLOT + 1):
        assert m.due_sessions(at("2026-12-02 23:35"), m.load_last_sent()) == ["us"]
        with pytest.raises(SystemExit):
            run(monkeypatch, "--session", "us")
        assert state()["attempts"]["us"]["n"] == n
    assert m.due_sessions(at("2026-12-02 23:35"), m.load_last_sent()) == []
