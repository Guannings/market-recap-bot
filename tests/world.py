"""A stand-in for everything outside the bot, for the tests that run `main()`.

Yahoo, the feeds, the crypto sources and the clock are replaced here; Gmail is
replaced by the `recorder` fixture of the conftest. The rest is the bot's own
code.
"""
import datetime as dt
import email
import email.header
import json
import socket
import sys
import time
import types

import market_recap as m

UTC = dt.timezone.utc
CNBC = "https://www.cnbc.com/id/20910258/device/rss/rss.html"
BBC = "https://feeds.bbci.co.uk/news/business/rss.xml"
NEW_YORK = {"^GSPC", "^IXIC", "^DJI", "^RUT", "^TNX", "^FVX", "^TYX"}
EUROPE = {t for _, t in m.EU_INDICES}
ASIA = {t for _, t in m.ASIA_INDICES}
ALL_TICKERS = [t for g in (m.US_INDICES, m.EU_INDICES, m.ASIA_INDICES, m.FX, m.RATES, m.COMMODITIES) for _, t in g]


def at(text):
    """'2026-12-02 23:30' as a moment in UTC."""
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def day(text):
    return dt.date.fromisoformat(text)


def days(*texts):
    return [day(t) for t in texts]


def entry(title, link, source=None, hours_old=0.0):
    e = types.SimpleNamespace(title=title, link=link, published_parsed=time.gmtime(time.time() - hours_old * 3600))
    if source:
        e.source = types.SimpleNamespace(title=source)
    return e


class World:
    """What the bot would find outside.

    `bars(ticker)` gives the daily bars Yahoo holds for a ticker at that moment, oldest first:
    either dates, in which case the newest closes at 100 + the ticker's place in the request and
    each earlier bar one lower, or (date, close) pairs.
    """

    def __init__(self, monkeypatch, now, bars, feeds=None, calendar=None, crypto_days=9):
        self.now, self.bars, self.feeds, self.asked = now, bars, feeds or {}, {}
        monkeypatch.setattr(m, "_utcnow", lambda: self.now)
        monkeypatch.setattr(m, "CRYPTO_MARKET", True)          # whatever the shell running the tests has set
        monkeypatch.setattr(m, "ENCRYPTION_WATCH", True)
        monkeypatch.setattr(m, "fetch_bars_batch", self.batch)
        monkeypatch.setattr(m, "fetch_bars", lambda ticker, retries=3: [])
        monkeypatch.setattr(m, "_parse_feed", lambda url: types.SimpleNamespace(
            feed={"title": "Feed"}, entries=self.feeds.get(url, [])))
        monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: self.crypto(crypto_days))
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
            got = list(self.bars(ticker) or [])
            if not got:
                continue
            if not isinstance(got[0], tuple):
                got = [(d, 100.0 + i - (len(got) - 1 - k)) for k, d in enumerate(got)]
            out[ticker] = got
        return out

    def crypto(self, n):
        """Bitcoin with a bar for each of the last `n` days up to the day of the run (UTC): the bar
        of the day of the run closes at 100 + n - 1, each earlier one a point lower."""
        closes = [(self.now.date() - dt.timedelta(days=n - 1 - i), 100.0 + i) for i in range(n)]
        row = m.crypto_quote_row("Bitcoin", "BTC-USD", 2, closes)
        row["closes"] = closes
        return [row]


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


def line_of(text, start):
    """The one line of `text` that begins with `start`."""
    found = [line for line in text.splitlines() if line.startswith(start)]
    assert len(found) == 1, (start, found)
    return found[0]
