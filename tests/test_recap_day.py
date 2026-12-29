"""Every figure belongs to the day in the recap's date line, or says which day it is from.

A recap is about one day. The bot printed each market's newest daily bar, so a recap could show
another day's figures under its date, and rank them among "the day's" movers:

  - a US recap may go out up to ten hours late; one for Monday 28 December 2026, made on Tuesday
    at 07:50 UTC, listed TAIEX +2.39%, KOSPI +1.93% and Nikkei +1.35% as Monday's top gainers.
    Those were Tuesday's moves; all three had fallen on Monday;
  - the Europe recap on a US holiday showed the day before's US closes under "US (close)";
  - on a day Europe was shut the US subject still said "(EU + US sessions)", and a Europe run by
    hand in mid-session said "(UK & Europe close)".

`main()` is run here with the bars Yahoo held at those moments.
"""
import datetime as dt

import pytest

import market_recap as m
from world import ALL_TICKERS, ASIA, EUROPE, NEW_YORK, World, at, day, days, line_of, run, state, the_email

UTC = dt.timezone.utc


def place(ticker):
    return ALL_TICKERS.index(ticker)


# ----------------------------- a recap sent late -----------------------------


def tuesday_morning(ticker):
    """Bars as they stood on Tuesday 29 December 2026 at 07:50 UTC. Monday's US recap was still owed."""
    asia = {
        "^TWII": [(day("2026-12-25"), 38000.0), (day("2026-12-28"), 37829.0), (day("2026-12-29"), 38733.11)],
        "^KS11": [(day("2026-12-25"), 5000.0), (day("2026-12-28"), 4897.5), (day("2026-12-29"), 4992.02)],
        "^N225": [(day("2026-12-25"), 60000.0), (day("2026-12-28"), 59706.0), (day("2026-12-29"), 60512.03)],
        "^HSI": [(day("2026-12-24"), 22300.0), (day("2026-12-28"), 22383.55), (day("2026-12-29"), 22606.75)],
        "^AXJO": [(day("2026-12-23"), 8968.5), (day("2026-12-24"), 9026.9), (day("2026-12-29"), 9078.0)],   # Sydney shut on Monday
    }
    if ticker in asia:
        return asia[ticker]
    if ticker in NEW_YORK:
        return days("2026-12-23", "2026-12-24", "2026-12-28")
    if ticker == "^FTSE":
        return days("2026-12-23", "2026-12-24")                # London shut on Monday; Tuesday's session opens at 08:00
    if ticker in EUROPE:
        return days("2026-12-23", "2026-12-28")
    return days("2026-12-24", "2026-12-28", "2026-12-29")      # India, FX and the futures are already in Tuesday


def test_a_recap_sent_the_next_morning_shows_its_own_days_figures(monkeypatch, recorder):
    World(monkeypatch, at("2026-12-29 07:50"), tuesday_morning)
    assert m.due_sessions(at("2026-12-29 07:50"), {"sent": {"europe": at("2026-12-28 18:00")}, "attempts": {}}) == ["us"]
    run(monkeypatch, "--session", "us")
    subject, text, html = the_email(recorder)
    assert subject == "Market Recap — Mon, Dec 28, 2026 (EU + US sessions)"
    assert text.startswith("MARKET RECAP — Monday, December 28, 2026 (EU + US sessions)\n")
    # Asia: Monday's closes and Monday's moves, not Tuesday's
    assert line_of(text, "  TAIEX (Taiwan): ") == "  TAIEX (Taiwan): 37,829.00  (-0.45%)"
    assert line_of(text, "  KOSPI (Korea): ") == "  KOSPI (Korea): 4,897.50  (-2.05%)"
    assert line_of(text, "  Nikkei 225 (Japan): ") == "  Nikkei 225 (Japan): 59,706.00  (-0.49%)"
    assert line_of(text, "  Hang Seng (HK): ") == "  Hang Seng (HK): 22,383.55  (+0.37%)"     # not Tuesday's moving price
    assert "38,733" not in text and "22,606" not in text and "[still trading]" not in text
    # a market that had no session on Monday shows its last close, with its day
    assert line_of(text, "  ASX 200 (Australia): ") == "  ASX 200 (Australia): 9,026.90  (+0.65%)  [close of Thu 24 Dec]"
    assert line_of(text, "  FTSE 100 (UK): ").endswith("[close of Thu 24 Dec]")
    assert "\nASIA-PACIFIC\n" in text and "\nEUROPE\n" in text and "\nUS INDICES (CLOSE)\n" in text
    # the three that fell on Monday are Monday's losers, and no gainer
    assert line_of(text, "  Losers:") == "  Losers:  KOSPI -2.05%, Nikkei 225 -0.49%, TAIEX -0.45%"
    gainers = line_of(text, "  Gainers:")
    assert not any(name in gainers for name in ("TAIEX", "KOSPI", "Nikkei", "ASX", "FTSE"))
    # FX, futures and crypto already have a bar of Tuesday: the row is Monday's
    eur = place("EURUSD=X")
    assert line_of(text, "  EUR/USD: ") == f"  EUR/USD: {99.0 + eur:,.2f}  ({1 / (98.0 + eur):+.2%})"
    gold = place("GC=F")
    assert line_of(text, "  Gold: ") == f"  Gold: {99.0 + gold:,.2f}  ({1 / (98.0 + gold):+.2%})"
    assert line_of(text, "  Bitcoin: ") == "  Bitcoin: 107.00  (+0.94%, 7d +7.00%)"
    assert "Taiwan)</td>" in html and "· still trading" not in html
    assert state() == {"sent": {"us": "2026-12-28T23:30:00+00:00"}, "attempts": {}}


def test_a_recap_sent_after_europe_has_reopened_still_shows_the_days_european_closes(monkeypatch, recorder):
    """Tuesday 09:00 UTC, inside the ten hours: London and Frankfurt are an hour into Tuesday's session."""
    def tuesday_nine(ticker):
        bars = tuesday_morning(ticker)
        if ticker in EUROPE:
            bars = list(bars) + [day("2026-12-29")]
        return bars

    World(monkeypatch, at("2026-12-29 09:00"), tuesday_nine)
    run(monkeypatch, "--session", "us")
    subject, text, _ = the_email(recorder)
    assert subject == "Market Recap — Mon, Dec 28, 2026 (EU + US sessions)"
    dax = place("^GDAXI")
    assert line_of(text, "  DAX (Germany): ") == f"  DAX (Germany): {99.0 + dax:,.2f}  ({1 / (98.0 + dax):+.2%})"     # Monday's bar
    assert line_of(text, "  FTSE 100 (UK): ").endswith("[close of Thu 24 Dec]")
    assert "[still trading]" not in text and "\nEUROPE\n" in text


def test_the_same_recap_on_time_gives_the_same_asian_rows(monkeypatch, recorder):
    """At 23:30 UTC on the Monday, Tuesday's bars did not exist yet (but for Sydney's, half an hour old)."""
    def monday_evening(ticker):
        bars = [b for b in tuesday_morning(ticker) if (b[0] if isinstance(b, tuple) else b) <= day("2026-12-28")]
        if ticker == "^AXJO":
            bars = bars + [(day("2026-12-29"), 9040.0)]       # 10:30 on Tuesday in Sydney
        return bars

    World(monkeypatch, at("2026-12-28 23:30"), monday_evening)
    run(monkeypatch, "--session", "us")
    _, text, _ = the_email(recorder)
    assert line_of(text, "  TAIEX (Taiwan): ") == "  TAIEX (Taiwan): 37,829.00  (-0.45%)"
    assert line_of(text, "  ASX 200 (Australia): ") == "  ASX 200 (Australia): 9,026.90  (+0.65%)  [close of Thu 24 Dec]"
    assert line_of(text, "  Losers:") == "  Losers:  KOSPI -2.05%, Nikkei 225 -0.49%, TAIEX -0.45%"
    assert line_of(text, "  Bitcoin: ") == "  Bitcoin: 108.00  (+0.93%, 7d +6.93%)"       # Monday's bar, still open


# ----------------------------- a holiday somewhere else ----------------------


def test_the_europe_recap_on_a_us_holiday_dates_the_us_rows(monkeypatch, recorder):
    """Thanksgiving 2026, 18:00 UTC. It is one in the afternoon in New York, mid-session on any other day,
    so nothing on the clock says the market is shut; the bar does: it is Wednesday's."""
    def bars(ticker):
        return days("2026-11-24", "2026-11-25") if ticker in NEW_YORK else days("2026-11-25", "2026-11-26")

    World(monkeypatch, at("2026-11-26 18:00"), bars)
    run(monkeypatch, "--session", "europe")
    subject, text, html = the_email(recorder)
    assert subject == "Europe & UK Market Recap — Thu, Nov 26, 2026"
    assert text.startswith("EUROPE & UK MARKET RECAP — Thursday, November 26, 2026 (UK & Europe close)\n")
    assert "\nUS\n" in text and "US (CLOSE)" not in text
    for name in ("S&P 500", "Nasdaq Composite", "Dow Jones", "Russell 2000"):
        assert line_of(text, f"  {name}: ").endswith("[close of Wed 25 Nov]")
    assert line_of(text, "  US 10Y Treasury: ").endswith("[close of Wed 25 Nov]")
    snapshot = text.split("SNAPSHOT — TL;DR\n")[1].split("\n")[0]
    assert "US 10Y Treasury (close of Wed 25 Nov) " in snapshot
    movers = line_of(text, "  Gainers:")
    assert not any(name in movers for name in ("S&P", "Nasdaq", "Dow", "Russell"))
    assert ">US</h3>" in html and ">US (close)</h3>" not in html


def test_the_us_subject_names_a_european_session_only_when_there_was_one(monkeypatch, recorder):
    """Easter Monday, 29 March 2027: Europe and London shut, New York open."""
    def bars(ticker):
        if ticker in EUROPE:
            return days("2027-03-24", "2027-03-25")
        if ticker in NEW_YORK:
            return days("2027-03-25", "2027-03-29")           # New York was shut on Good Friday
        return days("2027-03-26", "2027-03-29")

    World(monkeypatch, at("2027-03-29 23:30"), bars)
    run(monkeypatch, "--session", "us")
    subject, text, _ = the_email(recorder)
    assert subject == "Market Recap — Mon, Mar 29, 2027 (US session)"
    assert text.startswith("MARKET RECAP — Monday, March 29, 2027 (US session)\n")
    assert "EU + US" not in text
    assert line_of(text, "  DAX (Germany): ").endswith("[close of Thu 25 Mar]")
    assert "\nEUROPE\n" in text and "\nUS INDICES (CLOSE)\n" in text


def test_christmas_day_dates_every_row_that_did_not_trade(monkeypatch, recorder):
    """Friday 25 December 2026: futures and FX have no bar of the day; Tokyo traded."""
    def bars(ticker):
        if ticker == "^N225":
            return days("2026-12-24", "2026-12-25")
        if ticker == "GC=F":
            return [(day("2026-12-23"), 3500.0), (day("2026-12-24"), 3600.0)]        # +2.86% on Thursday
        if ticker == "BZ=F":
            return [(day("2026-12-23"), 93.0), (day("2026-12-24"), 90.0)]            # -3.23% on Thursday
        return days("2026-12-23", "2026-12-24")

    World(monkeypatch, at("2026-12-25 23:30"), bars)
    run(monkeypatch, "--session", "us")
    subject, text, html = the_email(recorder)
    assert subject == "Market Recap — Fri, Dec 25, 2026 (US markets shut)"
    assert line_of(text, "  Gold: ") == "  Gold: 3,600.00  (+2.86%)  [close of Thu 24 Dec]"
    assert line_of(text, "  Brent Crude: ") == "  Brent Crude: 90.00  (-3.23%)  [close of Thu 24 Dec]"
    assert line_of(text, "  EUR/USD: ").endswith("[close of Thu 24 Dec]")
    snapshot = text.split("SNAPSHOT — TL;DR\n")[1].split("\n")[0]
    assert "Gold (close of Thu 24 Dec) 3,600.00 (+2.86%)" in snapshot
    # one market traded on the day: it is the only mover, and nothing fell
    assert line_of(text, "  Gainers:").startswith("  Gainers: Nikkei 225 +")
    assert "Gold" not in line_of(text, "  Gainers:") and "  Losers:" not in text
    assert "▲ Nikkei 225" in html and "▼" not in html
    assert line_of(text, "  Bitcoin: ") == "  Bitcoin: 108.00  (+0.93%, 7d +6.93%)"       # crypto trades every day


def test_in_summer_the_fx_row_is_the_recaps_day_not_the_next_ones(monkeypatch, recorder):
    """Yahoo dates FX bars by London's calendar day. At 23:30 UTC in summer it is 00:30 in London: the
    newest bar is the next day's, half an hour old, and its change is that half hour's."""
    def bars(ticker):
        if ticker == "EURUSD=X":
            return [(day("2026-06-30"), 1.0650), (day("2026-07-01"), 1.0700), (day("2026-07-02"), 1.0701)]
        return days("2026-06-30", "2026-07-01")

    World(monkeypatch, at("2026-07-01 23:30"), bars)
    run(monkeypatch, "--session", "us")
    _, text, _ = the_email(recorder)
    assert line_of(text, "  EUR/USD: ") == "  EUR/USD: 1.07  (+0.47%)"


# ----------------------------- a run by hand in mid-session ------------------


def test_a_europe_run_in_mid_session_says_still_trading(monkeypatch, recorder, capsys):
    """Tuesday 29 December 2026, 08:17 UTC, as the reviewer ran it. The date line said "(UK & Europe
    close)" over rows that all read "still trading", and "US (close)" stood over Monday's closes."""
    def bars(ticker):
        if ticker == "^FTSE":
            return days("2026-12-24", "2026-12-29")
        if ticker in NEW_YORK:
            return days("2026-12-24", "2026-12-28")
        return days("2026-12-28", "2026-12-29")

    World(monkeypatch, at("2026-12-29 08:17"), bars)
    run(monkeypatch, "--session", "europe", "--dry-run")
    text = capsys.readouterr().out
    assert "EUROPE & UK MARKET RECAP — Tuesday, December 29, 2026 (UK & Europe markets still trading)\n" in text
    assert "(UK & Europe close)" not in text
    for name in ("FTSE 100 (UK)", "DAX (Germany)", "CAC 40 (France)"):
        assert line_of(text, f"  {name}: ").endswith("[still trading]")
    assert line_of(text, "  S&P 500: ").endswith("[close of Mon 28 Dec]")
    assert "\nUS\n" in text and "US (CLOSE)" not in text
    assert recorder.calls == []


@pytest.mark.parametrize("session, now, home, europe, label, subject", [
    ("us", "2026-12-02 23:30", [("2026-12-02", "close")], [("2026-12-02", "close")],
     "Wednesday, December 02, 2026 (EU + US sessions)", "Market Recap — Wed, Dec 02, 2026 (EU + US sessions)"),
    ("europe", "2026-12-02 18:00", [("2026-12-02", "close")], None,
     "Wednesday, December 02, 2026 (UK & Europe close)", "Europe & UK Market Recap — Wed, Dec 02, 2026"),
    # the minutes after the bell are still "close" in the date line: the rows carry the caution
    ("europe", "2026-12-02 18:00", [("2026-12-02", "settling"), ("2026-12-02", "close")], None,
     "Wednesday, December 02, 2026 (UK & Europe close)", "Europe & UK Market Recap — Wed, Dec 02, 2026"),
    # Thanksgiving 2026: the slot is Thursday's, the newest US bar is Wednesday's
    ("us", "2026-11-26 23:30", [("2026-11-25", "old")], [("2026-11-26", "close")],
     "Thursday, November 26, 2026 (US markets were shut; figures are the close of Wed, Nov 25)",
     "Market Recap — Thu, Nov 26, 2026 (US markets shut)"),
    ("europe", "2026-12-25 18:00", [("2026-12-24", "old"), ("2026-12-23", "old")], None,
     "Friday, December 25, 2026 (UK & Europe markets were shut; figures are the close of Thu, Dec 24)",
     "Europe & UK Market Recap — Fri, Dec 25, 2026 (UK & Europe markets shut)"),
    # one market shut and the others open is an ordinary day with one marked row
    ("europe", "2026-12-28 18:00", [("2026-12-28", "close"), ("2026-12-24", "old")], None,
     "Monday, December 28, 2026 (UK & Europe close)", "Europe & UK Market Recap — Mon, Dec 28, 2026"),
    # a recap sent the morning after still belongs to the evening's slot
    ("us", "2026-12-29 06:38", [("2026-12-28", "close")], [("2026-12-28", "close")],
     "Monday, December 28, 2026 (EU + US sessions)", "Market Recap — Mon, Dec 28, 2026 (EU + US sessions)"),
    # Europe had no session that day
    ("us", "2027-03-29 23:30", [("2027-03-29", "close")], [("2027-03-25", "old")],
     "Monday, March 29, 2027 (US session)", "Market Recap — Mon, Mar 29, 2027 (US session)"),
    # by hand while the home market trades
    ("us", "2026-12-02 15:00", [("2026-12-02", "live")], [("2026-12-02", "live")],
     "Wednesday, December 02, 2026 (US markets still trading)", "Market Recap — Wed, Dec 02, 2026 (US still trading)"),
    ("europe", "2026-12-02 10:00", [("2026-12-02", "live"), ("2026-12-02", "live")], None,
     "Wednesday, December 02, 2026 (UK & Europe markets still trading)",
     "Europe & UK Market Recap — Wed, Dec 02, 2026 (UK & Europe still trading)"),
    # no home figure at all: the slot's day, and no word about a session
    ("us", "2026-12-02 23:30", [], [("2026-12-02", "close")],
     "Wednesday, December 02, 2026 (no US index figure came back)", "Market Recap — Wed, Dec 02, 2026"),
])
def test_the_date_line_says_what_the_home_rows_are(session, now, home, europe, label, subject):
    def rows(bars):
        return [{"name": f"i{k}", "ticker": "^GSPC", "last": 1.0, "prev": 1.0, "asof": day(b), "status": status}
                for k, (b, status) in enumerate(bars or [])]

    data = {"us": rows(home), "eu": rows(europe)} if session == "us" else {"eu": rows(home), "us": []}
    assert m.date_line(session, data, at(now)) == (label, subject)


def test_the_day_with_no_home_figure_is_the_slots_not_this_machines(monkeypatch):
    """It was `date.today()`: on a machine eight hours ahead of UTC, tomorrow's date at 23:30 UTC."""
    label, subject = m.date_line("us", {"us": [], "eu": []}, at("2026-12-02 23:30"))
    assert label.startswith("Wednesday, December 02, 2026 ") and "Wed, Dec 02, 2026" in subject
    label, _ = m.date_line("us", {"us": [], "eu": []}, at("2026-12-05 03:00"))        # a Saturday: Friday's slot
    assert label.startswith("Friday, December 04, 2026 ")


# ----------------------------- the pieces ------------------------------------


def test_the_bar_of_the_day_is_the_newest_one_on_or_before_it():
    bars = [(day("2026-12-24"), 10.0), (day("2026-12-28"), 11.0), (day("2026-12-29"), 12.0)]
    assert m.pick_bar(bars) == (12.0, 11.0, day("2026-12-29"))
    assert m.pick_bar(bars, day("2026-12-29")) == (12.0, 11.0, day("2026-12-29"))
    assert m.pick_bar(bars, day("2026-12-28")) == (11.0, 10.0, day("2026-12-28"))
    assert m.pick_bar(bars, day("2026-12-27")) == (10.0, None, day("2026-12-24"))      # a weekend or a holiday
    assert m.pick_bar(bars, day("2026-12-23")) == (None, None, None)
    assert m.pick_bar([], day("2026-12-28")) == (None, None, None) and m.pick_bar(None) == (None, None, None)
    assert m.pick_bar([(day("2026-12-28"), 11.0), (day("2026-12-29"), None)]) == (11.0, None, day("2026-12-28"))


@pytest.mark.parametrize("session, now, home_bars, expected", [
    ("us", "2026-12-02 23:30", ["2026-12-02"], "2026-12-02"),          # on time
    ("us", "2026-12-03 09:00", ["2026-12-02"], "2026-12-02"),          # late: still Wednesday's recap
    ("us", "2026-11-26 23:30", ["2026-11-25"], "2026-11-26"),          # a holiday: the slot's day
    ("us", "2026-12-03 15:00", ["2026-12-03"], "2026-12-03"),          # by hand, the next session under way
    ("us", "2026-12-05 12:00", ["2026-12-04"], "2026-12-04"),          # a Saturday
    ("europe", "2026-12-29 08:17", ["2026-12-29"], "2026-12-29"),
    ("europe", "2026-12-29 07:00", ["2026-12-28"], "2026-12-28"),      # before the open: Monday's recap
    ("europe", "2026-12-02 18:00", [], "2026-12-02"),                  # nothing came back
    ("europe", "2026-12-02 17:49", [], "2026-12-01"),                  # before the slot (and more than ten minutes): yesterday's
    ("europe", "2026-12-02 17:50", [], "2026-12-02"),                  # ten minutes early counts as the slot's
])
def test_the_day_a_recap_is_about(session, now, home_bars, expected):
    home = m.EU_INDICES if session == "europe" else m.US_INDICES
    cache = {t: [(day(b), 1.0) for b in home_bars] for _, t in home}
    cache["^N225"] = [(day("2026-12-31"), 1.0)]                         # another market's bars do not decide it
    assert m.recap_day(session, cache, at(now)) == day(expected)


@pytest.mark.parametrize("ticker, bar, now, recap, expected", [
    ("^TWII", "2026-12-28", "2026-12-29 07:50", "2026-12-28", "close"),     # Taipei has traded since: still Monday's close
    ("^TWII", "2026-12-25", "2026-12-29 07:50", "2026-12-28", "old"),       # no bar of Monday
    ("^GSPC", "2026-11-25", "2026-11-26 17:00", "2026-11-26", "old"),       # noon on Thanksgiving
    ("^GSPC", "2026-12-02", "2026-12-02 17:00", "2026-12-02", "live"),
    ("^GSPC", "2026-12-02", "2026-12-02 21:05", "2026-12-02", "settling"),
    ("^GSPC", "2026-12-02", "2026-12-02 23:30", "2026-12-02", "close"),
    ("GC=F", "2026-12-24", "2026-12-25 23:30", "2026-12-25", "old"),        # futures did not trade on the 25th
    ("GC=F", "2026-12-28", "2026-12-29 07:50", "2026-12-28", "latest"),
    ("EURUSD=X", "2026-07-01", "2026-07-01 23:30", "2026-07-01", "latest"),
])
def test_what_a_bar_is_for_the_recaps_day(ticker, bar, now, recap, expected):
    assert m.row_status(ticker, day(bar), at(now), day(recap)) == expected


def test_a_row_without_a_bar_has_no_status():
    assert m.row_status("^GSPC", None, at("2026-12-02 23:30"), day("2026-12-02")) is None
    rows = m.collect([("S&P 500", "^GSPC"), ("Dow Jones", "^DJI")], {"^GSPC": []}, at("2026-12-02 23:30"), day("2026-12-02"))
    assert [(r["last"], r["asof"], r["status"]) for r in rows] == [(None, None, None)] * 2


def test_every_ticker_the_batch_missed_is_asked_for_alone(monkeypatch):
    asked = []
    monkeypatch.setattr(m, "fetch_bars_batch", lambda tickers: {"^GSPC": [(day("2026-12-02"), 1.0)], "^DJI": []})
    monkeypatch.setattr(m, "fetch_bars", lambda ticker: asked.append(ticker) or [(day("2026-12-02"), 2.0)])
    cache = m.fetch_all_bars(["^GSPC", "^DJI", "^RUT", "^GSPC"])
    assert asked == ["^DJI", "^RUT"]
    assert cache == {"^GSPC": [(day("2026-12-02"), 1.0)], "^DJI": [(day("2026-12-02"), 2.0)], "^RUT": [(day("2026-12-02"), 2.0)]}


# ----------------------------- the movers ------------------------------------


def row(name, last, prev, status="close"):
    return {"name": name, "ticker": "x", "last": last, "prev": prev, "asof": day("2026-12-02"), "status": status}


def test_only_a_rise_is_a_gainer_and_only_a_fall_a_loser():
    """The three smallest changes were the "losers" whatever their sign: on a day everything rose, the
    email listed "Losers: FTSE 100 +0.10%, Dow Jones +0.20%, Gold +0.30%" under red arrows."""
    up = {"us": [row("Dow Jones", 100.2, 100.0)], "eu": [row("FTSE 100 (UK)", 100.1, 100.0), row("DAX (Germany)", 101.0, 100.0)],
          "commodities": [row("Gold", 100.3, 100.0)]}
    gainers, losers = m.top_movers(up)
    assert [n for n, _ in gainers] == ["DAX", "Gold", "Dow Jones"] and losers == []
    text = "\n".join(m.snapshot_text(dict(up, rates=[]), "us"))
    assert "  Gainers: DAX +1.00%, Gold +0.30%, Dow Jones +0.20%" in text and "Losers" not in text
    html = m.snapshot_html(dict(up, rates=[]), "us")
    assert "▲ DAX +1.00%" in html and "▼" not in html and "#c0392b" not in html.split("margin-top:6px")[1]
    down = {"us": [row("Dow Jones", 99.0, 100.0)], "eu": [], "commodities": []}
    assert m.top_movers(down) == ([], [("Dow Jones", -1.0)])
    html = m.snapshot_html(dict(down, rates=[]), "us")
    assert "▼ Dow Jones -1.00%" in html and "▲" not in html and "&nbsp;·&nbsp; <span" not in html.split("margin-top:6px")[1]
    flat = {"us": [row("Dow Jones", 100.0, 100.0)], "eu": [], "commodities": []}
    assert m.top_movers(flat) == ([], [])
    assert "margin-top:6px" not in m.snapshot_html(dict(flat, rates=[]), "us")       # no movers line at all


def test_with_few_rows_no_name_stands_in_both_lists():
    """1 January: most markets shut. With three rows left the lists read "Gainers: Gold +0.30%, Brent Crude
    -2.00%, WTI Crude -2.50%" and "Losers: WTI Crude -2.50%, Brent Crude -2.00%, Gold +0.30%"."""
    data = {"us": [row("S&P 500", 7400.0, 7300.0, "old")], "eu": [], "asia": [],
            "commodities": [row("Gold", 100.3, 100.0, "latest"), row("Brent Crude", 98.0, 100.0, "latest"),
                            row("WTI Crude", 97.5, 100.0, "latest")]}
    gainers, losers = m.top_movers(data)
    assert [n for n, _ in gainers] == ["Gold"] and [n for n, _ in losers] == ["WTI Crude", "Brent Crude"]
    assert not {n for n, _ in gainers} & {n for n, _ in losers}


def test_a_mover_that_is_still_trading_says_so():
    data = {"us": [row("S&P 500", 102.78, 100.0, "live"), row("Dow Jones", 99.0, 100.0, "settling")],
            "eu": [row("DAX (Germany)", 100.38, 100.0)], "commodities": []}
    gainers, losers = m.top_movers(data)
    assert [n for n, _ in gainers] == ["S&P 500 (still trading)", "DAX"]
    assert [n for n, _ in losers] == ["Dow Jones (just closed)"]
    html = m.snapshot_html(dict(data, rates=[]), "us")
    assert "▲ S&amp;P 500 (still trading) +2.78%" in html


def test_the_biggest_moves_come_first_and_the_lists_stop_at_three():
    data = {"us": [row(f"U{i}", 100.0 + i, 100.0) for i in range(1, 6)],
            "eu": [row(f"D{i}", 100.0 - i, 100.0) for i in range(1, 6)], "commodities": []}
    gainers, losers = m.top_movers(data)
    assert [n for n, _ in gainers] == ["U5", "U4", "U3"] and [n for n, _ in losers] == ["D5", "D4", "D3"]
    assert [n for n, _ in m.top_movers(data, n=1)[0]] == ["U5"]


# ----------------------------- names in the HTML -----------------------------


def test_names_and_the_date_line_are_escaped_in_the_html():
    data = {"us": [row("S&P 500", 101.0, 100.0)], "eu": [row("DAX (Germany)", 101.0, 100.0)], "asia": [], "fx": [],
            "rates": [row("US 10Y Treasury", 5.0, 4.9)], "commodities": [], "news": [], "crypto": []}
    html = m.build_html(data, "Wednesday, December 02, 2026 (UK & Europe close)", "europe")
    assert "(UK &amp; Europe close)</div>" in html and "S&amp;P 500</td>" in html and "<b>DAX</b>" in html
    import re
    assert not re.search(r"&(?!amp;|nbsp;|lt;|gt;|quot;|#\d+;|#x[0-9a-fA-F]+;)", html)
