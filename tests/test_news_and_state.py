"""Smaller corrections of December 2026: where a story is filed, what the source
policy applies to, what reaches the email as markup, and the first-run window."""
import datetime as dt
import time
import types

import pytest

import market_recap as m

UTC = dt.timezone.utc
CNBC = "https://www.cnbc.com/id/20910258/device/rss/rss.html"
BBC = "https://feeds.bbci.co.uk/news/business/rss.xml"


def entry(title, link, source=None):
    e = types.SimpleNamespace(title=title, link=link, published_parsed=time.gmtime())
    if source:
        e.source = types.SimpleNamespace(title=source)
    return e


def feeds(monkeypatch, by_url):
    """Serve these entries for these feed addresses, and nothing for any other."""
    def parse(url):
        return types.SimpleNamespace(feed={"title": "Feed"}, entries=by_url.get(url, []))

    monkeypatch.setattr(m, "_parse_feed", parse)


# ----------------------------- the source policy ----------------------------


def test_a_headline_that_names_a_blocked_outlet_is_not_a_story_from_it(monkeypatch):
    """The source policy ran on headlines too. "Caixin" is a blocked outlet and the name of
    China's best-known private PMI; "Grok" is a blocked source and a product in the news."""
    feeds(monkeypatch, {CNBC: [
        entry("China's Caixin PMI beats forecasts as shares rise", "https://www.cnbc.com/2026/12/01/caixin-pmi.html"),
        entry("Stocks slide as regulators open probe into Grok chatbot", "https://www.cnbc.com/2026/12/01/probe.html"),
        entry("Fed holds rates steady as inflation cools", "https://www.scmp.com/economy/article/1"),     # blocked site
        entry("Stocks rally on earnings beat", "https://www.cnbc.com/2026/12/01/rally.html", source="Benzinga"),
        entry("Markets wrap: Wall Street ends higher", "https://twitter.com/someone/status/1"),
    ]})
    titles = [h["title"] for h in m.fetch_headlines(limit=20)]
    assert "China's Caixin PMI beats forecasts as shares rise" in titles
    assert "Stocks slide as regulators open probe into Grok chatbot" in titles
    assert len(titles) == 2                     # the blocked site, the blocked publisher and the tweet are gone
    assert m._blocked("https://www.scmp.com/x") and m._blocked("Benzinga") and not m._blocked("https://www.cnbc.com/x")


@pytest.mark.parametrize("link, blocked", [
    # a publisher is looked for in the site's name ...
    ("https://www.benzinga.com/markets/a-story", True),
    ("https://www.caixinglobal.com/2026-12-01/a-story.html", True),
    ("https://english.news.cn.xinhuanet.com/a", True),
    ("https://mobile.x.com/someone/status/1", True),
    # ... and not in the words that follow it, which are the headline's
    ("https://www.cnbc.com/2026/12/01/china-caixin-pmi-beats-forecasts.html", False),
    ("https://www.bbc.co.uk/news/articles/grok-probe-widens", False),
    ("https://www.cnbc.com/2026/12/01/x.com-adds-payments.html", False),
    ("https://www.theguardian.com/technology/x.com/2026/dec/01/a-story", False),
    ("https://www.cnbc.com/2026/12/01/a-story.html?utm_source=t.co", False),      # where a reader came from
    ("https://www.theguardian.com/business/2026/dec/01/benzinga-sold", False),
    # opinion sections are told by what follows the site's name
    ("https://www.theguardian.com/commentisfree/2026/dec/01/a-column", True),
    ("https://www.cnbc.com/opinion/2026/12/01/a-column.html", True),
    ("https://www.theguardian.com/business/2026/dec/01/markets-fall", False),
])
def test_a_link_is_judged_by_its_site_not_by_the_headline_inside_it(link, blocked):
    assert m._blocked(link) is blocked


def test_the_crypto_desks_get_the_same_reading(monkeypatch):
    feeds(monkeypatch, {m.CRYPTO_FEEDS[0]: [
        entry("SEC opens review of spot bitcoin ETF rule after X.com filing", "https://www.theblock.co/post/1"),
        entry("Bitcoin ETF inflows hit record as institutions buy", "https://cryptopotato.com/a-story"),
    ]})
    titles = [h["title"] for h in m.fetch_crypto_news()]
    assert titles == ["SEC opens review of spot bitcoin ETF rule after X.com filing"]


def test_the_encryption_watch_gets_the_same_reading(monkeypatch):
    ars = "https://arstechnica.com/security/feed/"
    assert ars in m.WATCH_EXPERT_FEEDS
    feeds(monkeypatch, {ars: [
        entry("Researchers say Grok helped find a flaw in ECDSA signatures", "https://arstechnica.com/security/2026/12/ecdsa/"),
        entry("New attack breaks RSA keys, cryptographers warn", "https://x.com/someone/status/1"),
    ]})
    found = m.fetch_encryption_watch()
    assert [(h["title"], h["kind"]) for h in found] == [
        ("Researchers say Grok helped find a flaw in ECDSA signatures", "expert")]


# ----------------------------- where a story is filed ------------------------


@pytest.mark.parametrize("title, region", [
    ("China's exports surge as factories reopen", "China, Taiwan & India"),
    ("Taiwan's export orders jump on AI demand", "China, Taiwan & India"),
    ("India's central bank holds rates as the rupee steadies", "China, Taiwan & India"),
    ("TSMC lifts its forecast", "China, Taiwan & India"),
    ("Hong Kong shares fall for a third day", "China, Taiwan & India"),
    ("US and China agree to extend their tariff truce", "Global"),          # two real markets
    ("Japan's exports rise", "Japan & Korea"),
    ("Indiana lawmakers back new tax plan", "Other"),                       # whole words only
])
def test_china_taiwan_and_india_have_a_place_of_their_own(title, region):
    assert m.classify_region(title) == region


def test_a_story_about_china_is_not_filed_under_the_feed_that_carried_it(monkeypatch):
    feeds(monkeypatch, {BBC: [entry("China's exports surge as factories reopen", "https://www.bbc.co.uk/news/a"),
                              entry("Shares slip as high street sales fall", "https://www.bbc.co.uk/news/b")]})
    regions = {h["title"]: h["region"] for h in m.fetch_headlines(limit=20)}
    assert regions == {"China's exports surge as factories reopen": "China, Taiwan & India",
                       "Shares slip as high street sales fall": "United Kingdom"}       # no place named: the feed's


def test_the_new_region_is_shown_capped_and_ordered_in_both_emails():
    name = "China, Taiwan & India"
    assert name in m.REGION_ORDER and name in m.PRIMARY_REGIONS and m.REGION_CAPS[name] == 4
    assert name in m.SESSION_REGIONS["us"] and name in m.SESSION_REGIONS["europe"]
    assert set(m.REGION_KEYWORDS) | {"Global", "Other"} == set(m.REGION_ORDER)
    assert set(m.REGION_CAPS) == set(m.REGION_ORDER)


# ----------------------------- feed text is text -----------------------------


def test_feed_text_reaches_the_email_as_text():
    """Headlines went into the HTML as they came. A title with an ampersand broke the markup,
    and a feed could have put markup of its own into the email."""
    items = [{"title": 'S&P 500 hits record <b>high</b> as "soft landing" hopes grow',
              "link": 'https://www.cnbc.com/a?x=1&y="2"', "region": "United States"},
             {"title": "Stocks fall", "link": "javascript:alert(1)", "region": "United States"}]
    html = m.headlines_html(items)
    assert "S&amp;P 500 hits record &lt;b&gt;high&lt;/b&gt; as &quot;soft landing&quot; hopes grow" in html
    assert 'href="https://www.cnbc.com/a?x=1&amp;y=&quot;2&quot;"' in html
    assert "<b>high</b>" not in html and "javascript:" not in html
    assert "<li style=\"margin-bottom:5px\">Stocks fall</li>" in html       # no link: only http(s) is one
    assert m.headlines_html([]) == ('<div style="font-size:13px;color:#777">No new market headlines since '
                                    'the last recap.</div>')


# ----------------------------- the first-run window --------------------------


def at(text):
    return dt.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def test_the_short_first_run_window_is_for_a_bot_with_no_history_only():
    """A record that held only a US send gave the Europe recap the 2-hour first-run window
    in place of its 6 hours, and a Europe recap that was 3 hours late was dropped."""
    three_hours_late = at("2026-12-02 20:00")           # the Europe slot is 17:00 UTC
    only_us = {"sent": {"us": at("2026-12-01 23:30")}, "attempts": {}}
    assert m.due_sessions(three_hours_late, only_us) == ["europe"]
    nothing = {"sent": {}, "attempts": {}}
    assert m.due_sessions(three_hours_late, nothing) == []          # first run ever: too old to fire
    assert m.due_sessions(at("2026-12-02 18:30"), nothing) == ["europe"]
    # past its own limit it is dropped whatever the history
    assert m.due_sessions(at("2026-12-02 23:20"), only_us) == []
    assert m.MAX_LATE_HOURS["europe"] == 6 and m.BOOTSTRAP_LATE_HOURS == 2


def test_the_dependency_ranges_have_a_ceiling():
    import pathlib
    lines = [line.strip() for line in (pathlib.Path(m.__file__).parent / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert lines == ["yfinance>=0.2.40,<2", "feedparser>=6.0.11,<7", "pandas<4"]
