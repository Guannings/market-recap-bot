"""The crypto numbers, checked the way the index tables are: is a figure the
current one, and does the email say where it came from?

Added in December 2026 with the crypto block. Nothing here reaches a network.
"""
import datetime as dt

import pytest

import market_recap as m

UTC = dt.timezone.utc
TODAY = dt.date(2026, 12, 29)


def at(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def unix(day):
    """Midnight UTC of `day` as the API gives it: a string of seconds."""
    return str(int(dt.datetime(day.year, day.month, day.day, tzinfo=UTC).timestamp()))


def readings(*pairs):
    """[(days before TODAY, value)] as an alternative.me answer, newest first."""
    return {"data": [{"value": str(v), "value_classification": "Extreme Fear",
                      "timestamp": unix(TODAY - dt.timedelta(days=back))} for back, v in pairs]}


# ----------------------------- Fear & Greed --------------------------------


def test_a_reading_is_shown_only_when_its_own_date_says_it_is_current():
    week = readings((0, 12), (1, 13), (2, 11), (3, 10), (4, 14), (5, 15), (6, 16), (7, 17))
    assert m.parse_fng(week, TODAY) == {"value": 12, "label": "Extreme Fear", "week_ago": 17}
    # just after midnight UTC the day's reading may not be out yet: yesterday's is still the latest
    assert m.parse_fng(readings((1, 13), (8, 9)), TODAY)["value"] == 13
    # an index that stopped updating two days ago is not today's reading
    assert m.parse_fng(readings((2, 11), (9, 9)), TODAY) is None
    # an answer with no time on it cannot be judged
    undated = {"data": [{"value": "40", "value_classification": "Fear"}]}
    assert m.parse_fng(undated, TODAY) is None
    assert m.parse_fng(undated) == {"value": 40, "label": "Fear", "week_ago": None}       # the bare parse, as before
    assert m.parse_fng({"data": [{"value": "40", "timestamp": "soon"}]}, TODAY) is None


def test_a_week_ago_is_the_reading_dated_seven_days_earlier():
    """It was the eighth item of the answer, whatever its date."""
    gap = readings((0, 12), (1, 13), (2, 11), (4, 14), (5, 15), (6, 16), (7, 17), (8, 99))  # one day missing
    assert m.parse_fng(gap, TODAY)["week_ago"] == 17          # the eighth item is from eight days back
    no_week = readings((0, 12), (1, 13), (2, 11))
    assert m.parse_fng(no_week, TODAY)["week_ago"] is None
    broken = readings((0, 12), (7, 17))
    broken["data"][1]["value"] = "n/a"
    assert m.parse_fng(broken, TODAY) == {"value": 12, "label": "Extreme Fear", "week_ago": None}


def test_the_fetch_passes_the_day_on(monkeypatch):
    seen = {}

    def fake(url, params=None, **k):
        seen["url"], seen["params"] = url, params
        return readings((3, 50), (10, 60))

    monkeypatch.setattr(m, "_get_json", fake)
    assert m.fetch_fng(TODAY) is None                         # three days old
    assert seen == {"url": m.FNG_URL, "params": {"limit": 8}}
    assert m.fetch_fng()["value"] == 50                       # without a day there is nothing to judge by


# ----------------------------- crypto prices -------------------------------


def quotes(bar_day):
    closes = [(bar_day - dt.timedelta(days=8 - i), 100.0 + i) for i in range(9)]
    return [m.crypto_quote_row("Bitcoin", "BTC-USD", 2, closes)]


def test_a_crypto_price_is_marked_when_yahoos_newest_bar_is_not_todays(monkeypatch):
    assert m.crypto_bar_status(TODAY, TODAY) == "latest"
    assert m.crypto_bar_status(TODAY - dt.timedelta(days=1), TODAY) == "old"
    assert m.crypto_bar_status(None, TODAY) is None and m.crypto_bar_status(TODAY, None) is None

    monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: quotes(TODAY))
    cx = m.fetch_crypto_market("europe", TODAY)
    assert cx["quotes"][0]["status"] == "latest"
    assert m.crypto_market_text(cx, "europe") == ["  Bitcoin 108.00 (+0.93%)", ""]

    monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: quotes(TODAY - dt.timedelta(days=1)))
    cx = m.fetch_crypto_market("europe", TODAY)
    assert cx["quotes"][0]["status"] == "old"
    assert m.crypto_market_text(cx, "europe") == ["  Bitcoin (close of Mon 28 Dec) 108.00 (+0.93%)", ""]
    assert "<b>Bitcoin (close of Mon 28 Dec)</b> 108.00" in m.crypto_market_html(cx, "europe")
    us = m.crypto_market_text({"quotes": cx["quotes"]}, "us")
    assert "  Bitcoin (close of Mon 28 Dec): 108.00  (+0.93%, 7d +6.93%)" in us
    data = {"us": [{"name": "S&P 500", "ticker": "^GSPC", "last": 1.0, "prev": 1.0, "asof": TODAY, "status": "close"}],
            "cx": cx}
    assert ("Bitcoin (close of Mon 28 Dec)", "108.00") in [(g[0], g[1]) for g in m._snapshot_gauges(data, "us")]


def test_the_note_under_the_tables_covers_crypto_and_both_marks():
    for words in ("the close of the day in the date line", "still trading", "just closed", "close of that earlier day",
                  "its figure had not arrived", "crypto", "00:00 UTC"):
        assert words in m.TABLES_NOTE


# ----------------------------- "Coming up" ---------------------------------


@pytest.mark.parametrize("now, first", [
    ("2026-12-29 23:30", "2026-12-30"),     # the US slot: 18:30 in New York, today's releases came out this morning
    ("2026-12-30 03:00", "2026-12-30"),     # 22:00 in New York on the 29th
    ("2026-12-30 06:38", "2026-12-30"),     # a recap sent late: 01:38 on the 30th, whose releases are still to come
    ("2026-12-29 14:00", "2026-12-29"),     # 09:00 in New York, a run by hand: today still counts
    ("2026-07-01 23:30", "2026-07-02"),     # summer time: 19:30 in New York
    ("2026-07-01 19:59", "2026-07-01"),     # 15:59 in New York
    ("2026-07-01 20:00", "2026-07-02"),     # 16:00
])
def test_coming_up_does_not_start_with_a_release_that_is_already_out(now, first):
    assert m.calendar_first_day(at(now)) == dt.date.fromisoformat(first)


def test_the_us_recap_asks_for_the_calendar_from_the_right_day(monkeypatch):
    asked = {}
    monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: [])
    for name in ("fetch_fng", "fetch_onchain", "fetch_stable"):
        monkeypatch.setattr(m, name, lambda *a: None)
    monkeypatch.setattr(m, "fetch_calendar", lambda day: asked.setdefault("day", day))
    m.fetch_crypto_market("us", dt.date(2026, 12, 29), at("2026-12-29 23:30"))
    assert asked == {"day": dt.date(2026, 12, 30)}
    payload = {"release_dates": [{"release_name": "Consumer Price Index", "date": "2026-12-29"},
                                 {"release_name": "Employment Situation", "date": "2026-12-30"}]}
    assert m.parse_calendar(payload, asked["day"]) == [(dt.date(2026, 12, 30), "Jobs report")]


# ----------------------------- on-chain rows -------------------------------


def onchain(day):
    return {"asof": day, "assets": [{"asset": "btc", "label": "BTC", "net_1d": -5138.0, "net_7d": None,
                                     "exch": 2383240.0, "exch_7d_pct": -1.77, "mvrv": 0.992}]}


def test_the_stablecoin_row_carries_its_own_day_when_it_is_not_the_headings():
    same = {"onchain": onchain(dt.date(2026, 12, 28)),
            "stable": {"asof": dt.date(2026, 12, 28), "total": 238.8e9, "week_pct": 0.07}}
    assert m._onchain_cells(same)[-1] == ("Stablecoins (USDT + USDC)", "$238.8bn", "7d +0.07%")
    other = dict(same, stable={"asof": dt.date(2026, 12, 27), "total": 238.8e9, "week_pct": 0.07})
    assert m._onchain_cells(other)[-1] == ("Stablecoins (USDT + USDC)", "$238.8bn", "7d +0.07%, as of Sun Dec 27")
    text = "\n".join(m.crypto_market_text(other, "us"))
    assert "  On-chain — Mon Dec 28 (UTC)" in text
    assert "    Stablecoins (USDT + USDC): $238.8bn  (7d +0.07%, as of Sun Dec 27)" in text
    alone = {"stable": other["stable"]}                         # no flows that day: the heading is the supply's own
    assert m._onchain_cells(alone) == [("Stablecoins (USDT + USDC)", "$238.8bn", "7d +0.07%")]
    assert "  On-chain — Sun Dec 27 (UTC)" in "\n".join(m.crypto_market_text(alone, "us"))


# ----------------------------- what the sources ask for --------------------


def recap(cx):
    row = {"name": "S&P 500", "ticker": "^GSPC", "last": 7418.97, "prev": 7430.9, "asof": TODAY, "status": "close"}
    return {"us": [row], "eu": [], "asia": [], "fx": [], "rates": [], "commodities": [],
            "news": [], "crypto": [], "cx": cx}


def test_the_fred_notice_is_in_the_email_whenever_the_calendar_is():
    """FRED's API terms require this sentence, word for word, of an application that uses the API."""
    assert m.FRED_NOTICE == ("This product uses the FRED® API but is not endorsed or certified "
                             "by the Federal Reserve Bank of St. Louis.")
    with_calendar = recap({"quotes": [], "calendar": [(dt.date(2026, 12, 30), "Jobs report")]})
    assert "Coming up" in m.build_html(with_calendar, "d", "us") and m.FRED_NOTICE in m.build_html(with_calendar, "d", "us")
    assert m.build_text(with_calendar, "d", "us").endswith(m.FRED_NOTICE)
    for cx in ({"quotes": [], "calendar": None}, {"quotes": [], "calendar": []}, None):
        assert "FRED" not in m.build_html(recap(cx), "d", "us") and "FRED" not in m.build_text(recap(cx), "d", "us")


def test_the_other_sources_are_named_with_their_terms():
    cx = {"quotes": [], "fng": {"value": 12, "label": "Extreme Fear", "week_ago": 17}}
    html, text = m.build_html(recap(cx), "d", "us"), m.build_text(recap(cx), "d", "us")
    # alternative.me asks for the reference next to the figure
    assert "Fear &amp; Greed (0–100, alternative.me)</td>" in html
    assert "  Fear & Greed (0-100, alternative.me): 12 — Extreme Fear, 7d ago 17" in text
    for body in (html, text):
        assert "Coin Metrics community data (CC BY-NC 4.0)" in body


# ----------------------------- links ---------------------------------------


def test_only_an_http_address_becomes_a_link_in_every_list():
    bad = {"title": "Exchange <hacked>", "link": "javascript:alert(1)", "kind": "Security",
           "source": "Desk", "age": 2.0}
    good = dict(bad, link='https://www.theblock.co/post/1?a=1&b="2"')
    for html in (m.crypto_html([bad]), m.watch_html([bad]), m.headlines_html([dict(bad, region="Global")])):
        assert "Exchange &lt;hacked&gt;" in html and "<a " not in html and "javascript" not in html
    for html in (m.crypto_html([good]), m.watch_html([good])):
        assert 'href="https://www.theblock.co/post/1?a=1&amp;b=&quot;2&quot;"' in html
        assert ">Exchange &lt;hacked&gt;</a>" in html
    flagged = m.watch_html([dict(good, flag=True)])
    assert 'style="color:#2c5fb3;text-decoration:none;font-weight:600;"' in flagged
