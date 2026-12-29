"""What `main()` does with the pieces: which stories reach which email, once, and what is recorded.

The helpers (regions, caps, the already-sent filter, near-duplicates) each had tests. That `main()`
and the fetchers USE them had none: an independent review changed one line at a time (the Europe
send recorded under "us", the regions of a session not applied, a cap ignored, an old story kept)
and the suite stayed green for twenty-three of sixty-eight such changes. These run `main()`.
"""
import datetime as dt
import email
import types

import pytest

import market_recap as m
from world import BBC, CNBC, World, at, day, entry, run, state, the_email

CRYPTO_DESK = m.CRYPTO_FEEDS[0]
NSA = next(url for url, name in m.WATCH_OFFICIAL_FEEDS.items() if name == "NSA")

US_STORY = entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/2026/12/02/fed.html")
UK_STORY = entry("FTSE 100 climbs as the pound weakens", "https://www.bbc.co.uk/news/articles/ftse")
CRYPTO_STORY = entry("Bitcoin ETF inflows hit record as institutions buy", "https://www.theblock.co/post/1")


def one_day(text):
    return lambda ticker: [day(text) - dt.timedelta(days=1), day(text)]


def news_of(text):
    return text.split("MARKET NEWS — what moved things\n")[1].split("\n\n")[0]


def crypto_of(text):
    return text.split("CRYPTO — NEWS\n")[1].split("\n\n")[0]


def send(monkeypatch, recorder, world, session, now):
    recorder.calls.clear()
    world.now = at(now)
    run(monkeypatch, "--session", session)
    return the_email(recorder)


# ----------------------------- the record -----------------------------------


def test_each_session_is_recorded_under_its_own_name_and_slot(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 18:00"), one_day("2026-12-02"))
    send(monkeypatch, recorder, world, "europe", "2026-12-02 18:00")
    assert state() == {"sent": {"europe": "2026-12-02T18:00:00+00:00"}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 18:05"), m.load_last_sent()) == []
    assert m.due_sessions(at("2026-12-02 23:30"), m.load_last_sent()) == ["us"]         # the US one is still owed
    send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert state() == {"sent": {"europe": "2026-12-02T18:00:00+00:00", "us": "2026-12-02T23:30:00+00:00"}, "attempts": {}}


def test_failed_attempts_belong_to_their_slot_and_to_their_session():
    m.note_attempt("us", at("2026-12-02 23:31"))
    m.note_attempt("us", at("2026-12-02 23:40"))
    m.note_attempt("europe", at("2026-12-02 18:10"))
    assert m.load_last_sent()["attempts"] == {"us": (at("2026-12-02 23:30"), 2), "europe": (at("2026-12-02 18:00"), 1)}
    m.note_attempt("us", at("2026-12-03 23:31"))                # the next day's slot starts again from one
    assert m.load_last_sent()["attempts"]["us"] == (at("2026-12-03 23:30"), 1)
    m.mark_sent("us", at("2026-12-03 23:32"))                   # a send clears its own session's count only
    assert m.load_last_sent()["attempts"] == {"europe": (at("2026-12-02 18:00"), 1)}


# ----------------------------- which stories reach which email --------------


def test_each_email_carries_the_news_of_its_own_regions(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 18:00"), one_day("2026-12-02"), feeds={CNBC: [US_STORY], BBC: [UK_STORY]})
    _, europe, _ = send(monkeypatch, recorder, world, "europe", "2026-12-02 18:00")
    assert "FTSE 100 climbs" in news_of(europe) and "Fed holds rates" not in europe
    assert news_of(europe).startswith("  [United Kingdom]\n")
    _, us, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert "Fed holds rates" in news_of(us) and "FTSE 100 climbs" not in us
    assert "United Kingdom" not in m.SESSION_REGIONS["us"] and "United States" not in m.SESSION_REGIONS["europe"]


GLOBAL_DAY = ["Oil jumps as OPEC cuts output", "Gold hits a record as the dollar slips", "Global bond rout deepens",
              "Brent crude slides on demand fears", "Commodity prices tumble as growth slows",
              "World Bank cuts its growth forecast", "Supply chain snarls lift freight rates"]


def test_a_region_is_cut_at_its_cap_and_the_best_scored_stories_stay(monkeypatch, recorder):
    assert all(m.classify_region(t) == "Global" and m._is_market_news(t) for t in GLOBAL_DAY)
    stories = [entry(t, f"https://www.cnbc.com/2026/12/02/g{i}.html") for i, t in enumerate(GLOBAL_DAY)]
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"), feeds={CNBC: stories})
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    shown = [line[6:].split(" (https")[0] for line in news_of(text).splitlines() if line.startswith("    - ")]
    assert len(shown) == m.REGION_CAPS["Global"] == 5 and set(shown) < set(GLOBAL_DAY)
    ranked = sorted(GLOBAL_DAY, key=lambda t: -m.score_headline({"title": t, "age": 0.0}))
    assert set(shown) == set(ranked[:5]) or len({m.score_headline({"title": t, "age": 0.0}) for t in ranked[4:6]}) == 1
    # the two that were cut were not sent, so the next recap may still show them
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-03 23:30")
    again = [line[6:].split(" (https")[0] for line in news_of(text).splitlines() if line.startswith("    - ")]
    assert len(again) == 2 and not set(again) & set(shown)


def test_a_story_is_sent_once_whatever_list_it_is_in(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"),
                  feeds={CNBC: [US_STORY], CRYPTO_DESK: [CRYPTO_STORY]})
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert "Fed holds rates" in news_of(text) and "Bitcoin ETF inflows" in crypto_of(text)
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-03 23:30")
    assert "Fed holds rates" not in text and "Bitcoin ETF inflows" not in text
    assert "No new market headlines since the last recap." in text and m.CRYPTO_NEWS_EMPTY in text


def test_a_story_the_encryption_watch_carries_is_not_also_in_the_news(monkeypatch, recorder):
    both = entry("Stocks slide as researchers break RSA encryption", "https://www.cnbc.com/2026/12/02/rsa.html")
    assert m._is_market_news(both.title) and m._watch_trigger(both.title)
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"), feeds={CNBC: [both, US_STORY]})
    subject, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert text.count("Stocks slide as researchers break RSA encryption") == 1
    assert "Stocks slide" not in news_of(text) and "Fed holds rates" in news_of(text)
    watch = text.split(m.WATCH_TITLE.upper() + "\n")[1].split("\n\n")[0]
    assert "Stocks slide as researchers break RSA encryption" in watch
    # a possible trigger tags the subject and leads the email
    assert subject == "Market Recap — Wed, Dec 02, 2026 (EU + US sessions) · ⚠ encryption watch"
    assert text.index(m.WATCH_TITLE.upper()) < text.index("MARKET NEWS")


def test_a_quiet_watch_does_not_tag_the_subject(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"), feeds={CNBC: [US_STORY]})
    subject, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert subject == "Market Recap — Wed, Dec 02, 2026 (EU + US sessions)" and m.WATCH_EMPTY in text
    assert text.index("MARKET NEWS") < text.index(m.WATCH_TITLE.upper())


# ----------------------------- what a fetcher lets in ------------------------


def feeds(monkeypatch, by_url):
    monkeypatch.setattr(m, "_parse_feed", lambda url: types.SimpleNamespace(feed={"title": "Feed"}, entries=by_url.get(url, [])))


def test_an_old_story_is_not_news(monkeypatch):
    assert (m.NEWS_MAX_AGE_HOURS, m.CRYPTO_MAX_AGE_HOURS, m.WATCH_MAX_AGE_HOURS) == (60, 72, 72)
    feeds(monkeypatch, {
        CNBC: [entry("Fed holds rates steady as inflation cools", "https://www.cnbc.com/a.html", hours_old=59),
               entry("Wall Street ends higher after jobs report", "https://www.cnbc.com/b.html", hours_old=61)],
        CRYPTO_DESK: [entry("Bitcoin ETF inflows hit record as institutions buy", "https://www.theblock.co/a", hours_old=71),
                      entry("SEC opens review of spot ether ETF rule", "https://www.theblock.co/b", hours_old=73)],
        NSA: [entry("NSA names the elliptic curves affected by a new attack", "https://www.nsa.gov/a", hours_old=71),
              entry("NSA publishes post-quantum cryptography guidance", "https://www.nsa.gov/b", hours_old=73)],
    })
    assert [h["title"] for h in m.fetch_headlines(limit=20)] == ["Fed holds rates steady as inflation cools"]
    assert [h["title"] for h in m.fetch_crypto_news()] == ["Bitcoin ETF inflows hit record as institutions buy"]
    assert [h["title"] for h in m.fetch_encryption_watch()] == ["NSA names the elliptic curves affected by a new attack"]


def test_an_undated_item_is_news_but_not_a_watch_item(monkeypatch):
    """Without a date there is no telling a new agency statement from one that has sat in the feed for a year."""
    undated = types.SimpleNamespace(title="NSA names the elliptic curves affected by a new attack", link="https://www.nsa.gov/a")
    news = types.SimpleNamespace(title="Fed holds rates steady as inflation cools", link="https://www.cnbc.com/a.html")
    feeds(monkeypatch, {NSA: [undated], CNBC: [news]})
    assert m.fetch_encryption_watch() == []
    assert [h["title"] for h in m.fetch_headlines(limit=20)] == ["Fed holds rates steady as inflation cools"]


def test_the_same_story_from_two_desks_is_one_story(monkeypatch):
    feeds(monkeypatch, {
        CNBC: [entry("Wall Street closes higher after Fed decision", "https://www.cnbc.com/a.html", hours_old=2)],
        BBC: [entry("Wall Street closes higher", "https://www.bbc.co.uk/news/a", hours_old=1)],
        CRYPTO_DESK: [entry("Bitcoin ETF inflows hit record as institutions buy", "https://www.theblock.co/a", hours_old=2),
                      entry("Bitcoin ETF inflows hit a record as institutions buy more", "https://www.theblock.co/b", hours_old=1)],
    })
    news = m.fetch_headlines(limit=20)
    assert len(news) == 1 and news[0]["title"] == "Wall Street closes higher after Fed decision"      # the higher score
    crypto = m.fetch_crypto_news()
    assert [h["link"] for h in crypto] == ["https://www.theblock.co/b"]                                 # the fresher one


def test_the_limit_of_a_fetch_is_applied_after_ranking(monkeypatch):
    stories = [entry(t, f"https://www.cnbc.com/g{i}.html") for i, t in enumerate(GLOBAL_DAY)]
    feeds(monkeypatch, {CNBC: stories})
    assert len(m.fetch_headlines(limit=3)) == 3 and len(m.fetch_headlines(limit=90)) == len(GLOBAL_DAY)
    everything = m.fetch_headlines(limit=90)
    assert [round(h["score"], 3) for h in everything] == sorted((round(h["score"], 3) for h in everything), reverse=True)
    assert [h["title"] for h in m.fetch_headlines(limit=3)] == [h["title"] for h in everything][:3]


# ----------------------------- the message itself ----------------------------


def test_the_message_has_its_sender_and_shows_the_html_part(monkeypatch, recorder):
    """Mail programs show the LAST part of a multipart/alternative message they can display."""
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    raw = [c for c in recorder.calls if c[0] == "sendmail"][0]
    msg = email.message_from_string(raw[3])
    assert raw[1] == "bot@example.test" and msg["From"] == "bot@example.test"
    assert msg["To"] == "one@example.test, two@example.test"
    assert msg.get_content_type() == "multipart/alternative"
    assert [part.get_content_type() for part in msg.get_payload()] == ["text/plain", "text/html"]
    assert [part.get_content_charset() for part in msg.get_payload()] == ["utf-8", "utf-8"]


# ----------------------------- a part that fails -----------------------------


def test_a_crypto_block_that_fails_does_not_stop_the_recap(monkeypatch, recorder, capsys):
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"), feeds={CNBC: [US_STORY]})

    def broken(*args, **kwargs):
        raise RuntimeError("https://api.example.test/?api_key=SECRETKEY failed")

    monkeypatch.setattr(m, "fetch_crypto_market", broken)
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert "Fed holds rates" in text and m.CRYPTO_MARKET_TITLE.upper() not in text
    err = capsys.readouterr().err
    assert "crypto block skipped: RuntimeError" in err and "SECRETKEY" not in err
    assert state()["sent"] == {"us": "2026-12-02T23:30:00+00:00"}


def test_with_the_two_switches_off_those_blocks_are_not_fetched(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 23:30"), one_day("2026-12-02"))
    monkeypatch.setattr(m, "CRYPTO_MARKET", False)
    monkeypatch.setattr(m, "ENCRYPTION_WATCH", False)
    for name in ("fetch_crypto_market", "fetch_encryption_watch"):
        monkeypatch.setattr(m, name, lambda *a, **k: pytest.fail("switched off"))
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    assert m.WATCH_TITLE.upper() not in text and m.CRYPTO_MARKET_TITLE.upper() not in text
    assert "CRYPTO — NEWS" in text                              # the crypto headlines are not behind that switch


# ----------------------------- figures that are too old ----------------------


def test_a_stablecoin_supply_that_is_too_old_is_not_shown():
    def rows(last_day):
        return [{"asset": a, "time": f"{(last_day - dt.timedelta(days=back)).isoformat()}T00:00:00.000000000Z",
                 "SplyCur": str(1e11 + back)} for a in m.STABLECOIN_ASSETS for back in (0, 7)]

    today = dt.date(2026, 12, 29)
    assert m.parse_stable(rows(today - dt.timedelta(days=m.ONCHAIN_MAX_AGE_DAYS)), today)["asof"] == dt.date(2026, 12, 25)
    assert m.parse_stable(rows(today - dt.timedelta(days=m.ONCHAIN_MAX_AGE_DAYS + 1)), today) is None


# ----------------------------- edges the first tests left open ---------------


def test_a_slot_exactly_at_its_limit_is_still_sent():
    record = {"sent": {"europe": at("2026-12-01 18:00"), "us": at("2026-12-01 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 23:00"), record) == ["europe"]                 # five hours to the minute
    assert m.due_sessions(at("2026-12-02 23:01"), record) == []
    assert m.due_sessions(at("2026-12-03 09:30"), record) == ["us"]                     # ten hours to the minute
    assert m.due_sessions(at("2026-12-03 09:31"), record) == []
    fresh = {"sent": {}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 20:00"), fresh) == ["europe"]                  # two hours to the minute
    assert m.due_sessions(at("2026-12-02 20:01"), fresh) == []
    assert m.MAX_LATE_HOURS == {"europe": 5, "us": 10}


def test_a_recap_already_sent_that_day_is_not_sent_again_when_the_slots_time_has_changed():
    """The Europe slot moved from 17:00 to 18:00 UTC. On the day a Mac is updated its record holds
    that day's send at the old time; compared by time, the 18:00 slot looked unsent."""
    sent_at_the_old_time = {"sent": {"europe": at("2026-12-02 17:00"), "us": at("2026-12-01 23:30")}, "attempts": {}}
    assert m.due_sessions(at("2026-12-02 18:05"), sent_at_the_old_time) == []
    assert m.due_sessions(at("2026-12-02 23:30"), sent_at_the_old_time) == ["us"]
    assert m.due_sessions(at("2026-12-03 18:00"), sent_at_the_old_time) == ["europe"]   # the next day's is owed as usual


def test_a_sent_story_is_forgotten_after_a_week_and_not_before(monkeypatch):
    import time

    now = time.time()
    m.save_sent({"fresh": now - 3600, "six days": now - 6 * 86400, "eight days": now - 8 * 86400, "not a time": "x"})
    assert set(m.load_sent()) == {"fresh", "six days"} and m.SENT_WINDOW_HOURS == 7 * 24
    assert set(m.load_sent(window_hours=2)) == {"fresh"}
    # the window is longer than the oldest story any section admits, or a story still in its feed would be sent twice
    assert m.SENT_WINDOW_HOURS > max(m.NEWS_MAX_AGE_HOURS, m.CRYPTO_MAX_AGE_HOURS, m.WATCH_MAX_AGE_HOURS)


def test_fx_and_rates_are_never_movers_however_far_they_moved():
    def row(name, last, prev):
        return {"name": name, "ticker": "x", "last": last, "prev": prev, "asof": day("2026-12-02"), "status": "close"}

    data = {"us": [row("S&P 500", 101.0, 100.0)], "eu": [], "asia": [], "commodities": [row("Gold", 99.0, 100.0)],
            "fx": [row("EUR/USD", 1.2, 1.0), row("GBP/USD", 0.8, 1.0)], "rates": [row("US 10Y Treasury", 6.0, 4.0)]}
    assert m.top_movers(data) == ([("S&P 500", 1.0)], [("Gold", -1.0)])


def test_the_europe_email_lists_the_ftse_first_and_the_us_email_keeps_the_order(monkeypatch, recorder):
    world = World(monkeypatch, at("2026-12-02 18:00"), one_day("2026-12-02"))
    _, text, html = send(monkeypatch, recorder, world, "europe", "2026-12-02 18:00")
    block = text.split("\nEUROPE & UK")[1].split("\n\n")[0].splitlines()[1:]
    assert [line.split(":")[0].strip() for line in block] == [
        "FTSE 100 (UK)", "STOXX Europe 600", "Euro STOXX 50", "DAX (Germany)", "CAC 40 (France)"]
    assert html.index("FTSE 100 (UK)") < html.index("DAX (Germany)") < html.index("CAC 40 (France)")      # the table rows
    _, text, _ = send(monkeypatch, recorder, world, "us", "2026-12-02 23:30")
    block = text.split("\nEUROPE")[1].split("\n\n")[0].splitlines()[1:]
    assert [line.split(":")[0].strip() for line in block] == [name for name, _ in m.EU_INDICES]


def test_the_fear_and_greed_reading_is_in_the_us_snapshot_only():
    row = {"name": "S&P 500", "ticker": "^GSPC", "last": 1.0, "prev": 1.0, "asof": day("2026-12-02"), "status": "close"}
    eu = {"name": "DAX (Germany)", "ticker": "^GDAXI", "last": 1.0, "prev": 1.0, "asof": day("2026-12-02"), "status": "close"}
    data = {"us": [row], "eu": [eu], "asia": [], "fx": [], "rates": [], "commodities": [], "news": [], "crypto": [],
            "cx": {"quotes": [], "fng": {"value": 12, "label": "Extreme Fear", "week_ago": 17}}}
    assert "<b>Fear &amp; Greed</b> 12" in m.build_html(data, "d", "us")
    assert "Fear & Greed 12 (Extreme Fear)" in m.build_text(data, "d", "us")
    assert "Fear &amp; Greed</b>" not in m.build_html(data, "d", "europe")
    assert "Fear & Greed" not in "\n".join(m.snapshot_text(data, "europe"))


def test_the_calendar_is_asked_for_with_the_key_from_fred_api_key(monkeypatch):
    asked = {}

    def fake(url, params=None, **k):
        asked["url"], asked["params"] = url, dict(params)
        return {"release_dates": [{"release_name": "Employment Situation", "date": "2026-12-30"}]}

    monkeypatch.setattr(m, "_get_json", fake)
    monkeypatch.setenv("FRED_API_KEY", " example-key-not-a-real-one ")
    today = dt.date(2026, 12, 29)
    assert m.fetch_calendar(today) == [(dt.date(2026, 12, 30), "Jobs report")]
    assert asked["url"] == m.FRED_DATES_URL and asked["params"]["api_key"] == "example-key-not-a-real-one"
    assert (asked["params"]["realtime_start"], asked["params"]["realtime_end"]) == ("2026-12-29", "2027-01-05")
    monkeypatch.setenv("FRED_KEY", "another")                   # no other name is read
    monkeypatch.delenv("FRED_API_KEY")
    assert m.fetch_calendar(today) is None


def test_an_early_attempt_that_fails_counts_against_the_coming_slot(monkeypatch, recorder):
    recorder.fail_first = 99
    World(monkeypatch, at("2026-12-02 23:25"), one_day("2026-12-02"))
    with pytest.raises(SystemExit, match="Email send failed after retries"):
        run(monkeypatch, "--session", "us")
    assert state() == {"sent": {}, "attempts": {"us": {"slot": "2026-12-02T23:30:00+00:00", "n": 1}}}
