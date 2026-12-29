"""What a price in the recap is: a close, a price still moving, or an older close.

Yahoo's newest daily bar was printed under headings that said "close" whatever
it was. On 29 December 2026 two dry runs a minute apart gave two Hang Seng
"closes", and the recap for Monday the 28th showed the FTSE 100 of Thursday the
24th (London was shut on the Monday) as that day's close. These tests hold the
clock still and check what each row is called.
"""
import datetime as dt

import pytest

import market_recap as m

UTC = dt.timezone.utc


def at(text: str) -> dt.datetime:
    """'2026-12-02 23:30' as a moment in UTC."""
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def day(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


@pytest.mark.parametrize("ticker, bar, now, expected", [
    # an ordinary Wednesday in New York
    ("^GSPC", "2026-12-02", "2026-12-02 23:30", "close"),      # the US recap's own slot: after the close
    ("^GSPC", "2026-12-02", "2026-12-02 17:00", "live"),       # noon in New York
    ("^GSPC", "2026-12-02", "2026-12-02 18:00", "live"),       # the Europe recap's slot: one in the afternoon there
    ("^GSPC", "2026-12-01", "2026-12-02 12:00", "close"),      # before the open: yesterday's close is the latest
    ("^GSPC", "2026-12-02", "2026-12-02 20:59", "live"),       # one minute before the bell
    ("^GSPC", "2026-12-02", "2026-12-02 21:00", "settling"),   # the bell: not yet taken as final
    ("^GSPC", "2026-12-02", "2026-12-02 21:30", "settling"),   # half an hour after it: still not (the first allowance)
    ("^GSPC", "2026-12-02", "2026-12-02 22:29", "settling"),
    ("^GSPC", "2026-12-02", "2026-12-02 22:30", "close"),      # an hour and a half after the bell
    # a weekend
    ("^GSPC", "2026-12-04", "2026-12-05 12:00", "close"),
    ("^GSPC", "2026-12-04", "2026-12-07 13:00", "close"),      # Monday before the open
    # holidays, with no calendar: the bar is older than the market's last possible session
    ("^GSPC", "2026-11-25", "2026-11-26 23:30", "old"),        # Thanksgiving 2026
    ("^GSPC", "2026-12-24", "2026-12-25 23:30", "old"),        # 25 December
    ("^FTSE", "2026-12-24", "2026-12-29 06:38", "old"),        # London shut on Monday the 28th
    ("^GDAXI", "2026-12-28", "2026-12-29 06:38", "close"),     # Frankfurt was open
    # Asia at 06:38 UTC on a Tuesday
    ("^HSI", "2026-12-29", "2026-12-29 06:38", "live"),        # 14:38 in Hong Kong
    ("^HSI", "2026-12-29", "2026-12-29 08:05", "live"),        # 16:05: the closing auction runs to 16:10
    ("^HSI", "2026-12-29", "2026-12-29 08:10", "settling"),
    ("^HSI", "2026-12-29", "2026-12-29 09:39", "settling"),
    ("^HSI", "2026-12-29", "2026-12-29 09:40", "close"),
    ("^TWII", "2026-12-29", "2026-12-29 06:38", "settling"),   # Taipei shut at 13:30, 68 minutes ago
    ("^TWII", "2026-12-29", "2026-12-29 07:00", "close"),
    ("^N225", "2026-12-29", "2026-12-29 06:38", "settling"),   # 15:38 in Tokyo: eight minutes after the bell
    ("^N225", "2026-12-29", "2026-12-29 07:59", "settling"),
    ("^N225", "2026-12-29", "2026-12-29 08:00", "close"),
    ("^AXJO", "2026-12-29", "2026-12-29 05:11", "live"),       # 16:11 in Sydney: the auction ends at 16:12
    ("^AXJO", "2026-12-29", "2026-12-29 05:42", "settling"),
    ("^AXJO", "2026-12-29", "2026-12-29 06:42", "close"),
    # Sydney is already in tomorrow when the US recap goes out
    ("^AXJO", "2026-12-29", "2026-12-28 23:30", "live"),
    ("^AXJO", "2026-12-28", "2026-12-28 23:30", "close"),
    # summer time: 16:30 in London is 15:30 UTC
    ("^FTSE", "2026-07-01", "2026-07-01 15:25", "live"),
    ("^FTSE", "2026-07-01", "2026-07-01 15:45", "settling"),
    ("^FTSE", "2026-07-01", "2026-07-01 16:59", "settling"),
    ("^FTSE", "2026-07-01", "2026-07-01 17:00", "close"),
    ("^FTSE", "2026-12-02", "2026-12-02 16:25", "live"),       # winter: London is on UTC
    ("^FTSE", "2026-12-02", "2026-12-02 16:45", "settling"),
    ("^FTSE", "2026-12-02", "2026-12-02 17:00", "settling"),   # the Europe recap's slot until December 2026: half an hour after the bell
    ("^FTSE", "2026-12-02", "2026-12-02 18:00", "close"),      # the slot since: an hour and a half after it
    # Yahoo's session for the STOXX indices ends at 17:30 in Frankfurt, like the DAX's
    ("^STOXX", "2026-12-02", "2026-12-02 16:29", "live"),
    ("^STOXX", "2026-12-02", "2026-12-02 16:30", "settling"),
    ("^STOXX", "2026-12-02", "2026-12-02 17:00", "settling"),
    ("^STOXX", "2026-12-02", "2026-12-02 17:59", "settling"),
    ("^STOXX", "2026-12-02", "2026-12-02 18:00", "close"),
    ("^STOXX", "2026-07-01", "2026-07-01 17:00", "close"),     # summer: 19:00 in Frankfurt
    ("^GDAXI", "2026-12-02", "2026-12-02 16:59", "settling"),
    ("^GDAXI", "2026-12-02", "2026-12-02 17:00", "settling"),  # Xetra shut at 17:30: half an hour ago
    ("^GDAXI", "2026-12-02", "2026-12-02 18:00", "close"),
    ("^FCHI", "2026-12-02", "2026-12-02 17:00", "settling"),
    ("^FCHI", "2026-07-01", "2026-07-01 17:00", "close"),
    # the yield indices stop an hour before the stock market
    ("^TNX", "2026-12-02", "2026-12-02 21:29", "settling"),
    ("^TNX", "2026-12-02", "2026-12-02 21:30", "close"),
    # no close to wait for
    ("EURUSD=X", "2026-12-02", "2026-12-02 17:00", "latest"),
    ("GC=F", "2026-12-02", "2026-12-02 17:00", "latest"),
    ("SOMETHING-NEW", "2026-12-02", "2026-12-02 17:00", "latest"),
])
def test_what_the_newest_bar_is(ticker, bar, now, expected):
    assert m.bar_status(ticker, day(bar), at(now)) == expected


def test_no_bar_is_nothing_to_judge():
    assert m.bar_status("^GSPC", None, at("2026-12-02 23:30")) is None


def test_every_index_in_the_tables_has_a_clock():
    indices = m.US_INDICES + m.EU_INDICES + m.ASIA_INDICES + m.RATES
    assert {t for _, t in indices} == set(m.MARKET_CLOSE)
    assert not {t for _, t in m.FX + m.COMMODITIES} & set(m.MARKET_CLOSE)


def row(name, ticker, last, prev, bar, now):
    return {"name": name, "ticker": ticker, "last": last, "prev": prev, "asof": day(bar),
            "status": m.bar_status(ticker, day(bar), at(now))}


def test_collect_says_what_each_row_is():
    cache = {"^FTSE": [(day("2026-12-23"), 10907.5), (day("2026-12-24"), 10938.0)],
             "^GDAXI": [(day("2026-12-23"), 26304.6), (day("2026-12-28"), 26454.58)]}
    group = [("FTSE 100 (UK)", "^FTSE"), ("DAX (Germany)", "^GDAXI")]
    for recap_day in (None, day("2026-12-28")):            # read against the market's clock, or for Monday's recap
        rows = m.collect(group, cache, at("2026-12-29 06:38"), recap_day)
        assert [(r["last"], r["prev"], r["asof"]) for r in rows] == [
            (10938.0, 10907.5, day("2026-12-24")), (26454.58, 26304.6, day("2026-12-28"))]
        assert [r["status"] for r in rows] == ["old", "close"]
        assert m.row_mark(rows[0]) == "close of Thu 24 Dec" and m.row_mark(rows[1]) == ""
    missing = m.collect([("FTSE 100 (UK)", "^FTSE")], {"^FTSE": []}, at("2026-12-29 06:38"))
    assert missing[0]["status"] is None and missing[0]["last"] is None and m.row_mark(missing[0]) == ""
    assert m.collect(group, None, at("2026-12-29 06:38"))[1]["last"] is None      # nothing fetched: nothing shown


def test_the_heading_says_close_only_when_every_row_is_one():
    now = "2026-12-29 06:38"
    dax = row("DAX (Germany)", "^GDAXI", 26454.58, 26304.6, "2026-12-28", now)
    ftse = row("FTSE 100 (UK)", "^FTSE", 10938.0, 10907.5, "2026-12-24", now)
    hsi = row("Hang Seng (HK)", "^HSI", 22606.75, 22383.0, "2026-12-29", now)
    assert m.heading_for("Europe", [dax]) == "Europe (close)"
    assert m.heading_for("Europe", [dax, ftse]) == "Europe"
    assert m.heading_for("Asia-Pacific", [hsi]) == "Asia-Pacific"
    assert m.row_mark(hsi) == "still trading"
    nikkei = row("Nikkei 225 (Japan)", "^N225", 60707.72, 59946.0, "2026-12-29", now)     # 15:38 in Tokyo
    assert m.row_mark(nikkei) == "just closed"
    assert m.heading_for("Asia-Pacific", [nikkei]) == "Asia-Pacific"
    nothing = {"name": "x", "ticker": "^GDAXI", "last": None, "prev": None, "asof": None, "status": None}
    assert m.heading_for("Europe", [dax, nothing]) == "Europe (close)"      # a row without a figure claims nothing


def monday_28_december():
    """The figures of the dry run of 29 December 2026, 06:38 UTC, for the recap of Monday the 28th."""
    now = "2026-12-29 06:38"
    return {
        "us": [row("S&P 500", "^GSPC", 7418.97, 7430.9, "2026-12-28", now)],
        "eu": [row("DAX (Germany)", "^GDAXI", 26454.58, 26304.6, "2026-12-28", now),
               row("FTSE 100 (UK)", "^FTSE", 10938.0, 10907.5, "2026-12-24", now)],
        "asia": [row("Hang Seng (HK)", "^HSI", 22606.75, 22383.0, "2026-12-29", now),
                 row("TAIEX (Taiwan)", "^TWII", 38774.44, 37869.4, "2026-12-29", now)],
        "fx": [row("EUR/USD", "EURUSD=X", 1.07, 1.073, "2026-12-29", now)],
        "rates": [row("US 10Y Treasury", "^TNX", 5.04, 5.032, "2026-12-28", now)],
        "commodities": [row("Brent Crude", "BZ=F", 88.55, 90.15, "2026-12-29", now)],
        "news": [], "crypto": [],
    }


def test_the_email_marks_the_rows_that_are_not_a_close():
    data = monday_28_december()
    text = m.build_text(data, "Monday, December 28, 2026 (EU + US sessions)", "us")
    assert "US INDICES (CLOSE)" in text
    assert "\nEUROPE\n" in text and "EUROPE (CLOSE)" not in text
    assert "  FTSE 100 (UK): 10,938.00  (+0.28%)  [close of Thu 24 Dec]" in text
    assert "  DAX (Germany): 26,454.58  (+0.57%)\n" in text
    assert "\nASIA-PACIFIC\n" in text and "LAST CLOSE" not in text
    assert "  Hang Seng (HK): 22,606.75  (+1.00%)  [still trading]" in text
    assert "  TAIEX (Taiwan): 38,774.44  (+2.39%)  [just closed]" in text     # 68 minutes after its bell
    assert m.TABLES_NOTE in text
    html = m.build_html(data, "Monday, December 28, 2026 (EU + US sessions)", "us")
    assert "FTSE 100 (UK) <span" in html and "· close of Thu 24 Dec</span>" in html
    assert "Hang Seng (HK) <span" in html and "· still trading</span>" in html
    assert ">Europe</h3>" in html and ">US Indices (close)</h3>" in html and ">Asia-Pacific</h3>" in html
    assert "DAX (Germany)</td>" in html


def europe_email(now):
    data = monday_28_december()
    data["us"] = [row("S&P 500", "^GSPC", 7400.0, 7380.0, "2026-12-02", now)]
    data["eu"] = [row("DAX (Germany)", "^GDAXI", 26454.58, 26304.6, "2026-12-02", now),
                  row("STOXX Europe 600", "^STOXX", 661.52, 657.05, "2026-12-02", now)]
    label = "Wednesday, December 02, 2026 (UK & Europe close)"
    return m.build_text(data, label, "europe"), m.build_html(data, label, "europe")


def test_the_europe_email_does_not_call_a_moving_us_price_a_prior_close():
    hh, mm = m.SESSION_SLOTS_UTC["europe"]
    text, html = europe_email(f"2026-12-02 {hh:02d}:{mm:02d}")           # the Europe slot: New York is in mid-session
    assert "PRIOR CLOSE" not in text
    assert "  S&P 500: 7,400.00  (+0.27%)  [still trading]" in text
    # 18:00 UTC is 19:00 in Frankfurt: the session ended at 17:30, an hour and a half ago
    assert "  DAX (Germany): 26,454.58  (+0.57%)\n" in text
    assert "  STOXX Europe 600: 661.52  (+0.68%)\n" in text
    assert "STOXX Europe 600 661.52 (+0.68%)" in text                    # the snapshot line
    assert "\nEUROPE & UK (CLOSE)\n" in text
    assert "STOXX Europe 600</td>" in html and ">Europe &amp; UK (close)</h3>" in html


def test_half_an_hour_after_the_european_bells_the_rows_say_just_closed():
    """17:00 UTC in winter, the Europe slot until December 2026: the figures were not the final ones yet."""
    text, html = europe_email("2026-12-02 17:00")
    assert "  DAX (Germany): 26,454.58  (+0.57%)  [just closed]" in text
    assert "  STOXX Europe 600: 661.52  (+0.68%)  [just closed]" in text
    assert "STOXX Europe 600 (just closed) 661.52 (+0.68%)" in text       # the snapshot line
    assert "\nEUROPE & UK\n" in text                          # no row is a close yet: no "(close)"
    assert "STOXX Europe 600 <span" in html and "· just closed</span>" in html


def test_an_older_close_is_not_one_of_todays_movers_and_is_dated_in_the_snapshot():
    data = monday_28_december()
    data["eu"][1]["prev"] = 9000.0                              # the stale FTSE would be the top gainer by far
    gainers, losers = m.top_movers(data)
    assert "FTSE 100" not in [name for name, _ in gainers + losers]
    assert [name for name, _ in gainers][0] == "TAIEX (just closed)"
    europe = m._snapshot_gauges(data, "europe")
    assert ("FTSE 100 (close of Thu 24 Dec)", "10,938.00") in [(g[0], g[1]) for g in europe]
    assert "DAX" in [g[0] for g in europe]


def test_without_time_zone_data_nothing_is_marked(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_zoneinfo(name, *args, **kwargs):
        if name == "zoneinfo":
            raise ImportError("no tz data on this machine")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_zoneinfo)
    assert m.bar_status("^GSPC", day("2026-12-02"), at("2026-12-02 17:00")) is None
    assert m.bar_status("EURUSD=X", day("2026-12-02"), at("2026-12-02 17:00")) == "latest"


def test_the_table_of_closing_times():
    """The values, so that a change to one is a decision. Checked on 29 December 2026 against the
    session Yahoo reports for each ticker and its 5-minute bars; the later of the two where they differ."""
    assert m.MARKET_CLOSE == {
        "^GSPC": ("America/New_York", (16, 0)), "^IXIC": ("America/New_York", (16, 0)),
        "^DJI": ("America/New_York", (16, 0)), "^RUT": ("America/New_York", (16, 0)),
        "^TNX": ("America/New_York", (15, 0)), "^FVX": ("America/New_York", (15, 0)), "^TYX": ("America/New_York", (15, 0)),
        "^STOXX": ("Europe/Berlin", (17, 30)), "^STOXX50E": ("Europe/Berlin", (17, 30)),
        "^GDAXI": ("Europe/Berlin", (17, 30)), "^FCHI": ("Europe/Paris", (17, 30)), "^FTSE": ("Europe/London", (16, 30)),
        "^N225": ("Asia/Tokyo", (15, 30)), "^HSI": ("Asia/Hong_Kong", (16, 10)), "^KS11": ("Asia/Seoul", (15, 30)),
        "^TWII": ("Asia/Taipei", (13, 30)), "^AXJO": ("Australia/Sydney", (16, 12)), "^NSEI": ("Asia/Kolkata", (15, 30)),
    }
    assert m.CLOSE_GRACE_MINUTES == 90


def test_the_on_time_europe_recap_in_winter_and_in_summer():
    """What the Europe recap calls its own rows when it goes out on the minute."""
    def statuses(now, bar):
        return {name.split(" (")[0]: m.bar_status(ticker, day(bar), at(now)) for name, ticker in m.EU_INDICES}

    assert m.SESSION_SLOTS_UTC["europe"] == (18, 0)
    # in winter the slot is an hour and a half after the bells: every home row is a close
    assert set(statuses("2026-12-02 18:00", "2026-12-02").values()) == {"close"}
    assert set(statuses("2026-12-02 17:59", "2026-12-02").values()) == {"settling"}
    # at 17:00, the slot until December 2026, none was taken as final yet
    assert set(statuses("2026-12-02 17:00", "2026-12-02").values()) == {"settling"}
    # in summer the bells are an hour earlier in UTC
    assert set(statuses("2026-07-01 18:00", "2026-07-01").values()) == {"close"}
    assert set(statuses("2026-07-01 17:00", "2026-07-01").values()) == {"close"}
    assert set(statuses("2026-07-01 16:59", "2026-07-01").values()) == {"settling"}
    # and the US recap, at 23:30 UTC, of the US rows
    for now, bar in (("2026-12-02 23:30", "2026-12-02"), ("2026-07-01 23:30", "2026-07-01")):
        assert {m.bar_status(t, day(bar), at(now)) for _, t in m.US_INDICES + m.RATES} == {"close"}


def test_without_a_clock_the_note_does_not_say_it_can_tell():
    data = monday_28_december()
    assert m.tables_note(data) == m.TABLES_NOTE
    for r in data["eu"]:
        r["status"] = None                                     # what bar_status gives without time-zone data
    assert m.tables_note(data) == m.TABLES_NOTE_NO_CLOCK
    text = m.build_text(data, "d", "us")
    assert m.TABLES_NOTE_NO_CLOCK in text and m.TABLES_NOTE not in text
    assert m.TABLES_NOTE_NO_CLOCK in m.build_html(data, "d", "us")
    assert "\nEUROPE\n" in text and "EUROPE (CLOSE)" not in text
    # a row with no price, or an instrument with no close to wait for, does not change the note
    data = monday_28_december()
    data["eu"].append({"name": "x", "ticker": "^GDAXI", "last": None, "prev": None, "asof": None, "status": None})
    data["us"].append({"name": "a hand-made row", "last": 1.0, "prev": 1.0})
    assert m.tables_note(data) == m.TABLES_NOTE
