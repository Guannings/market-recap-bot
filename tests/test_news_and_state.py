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
    ("https://www.cnbc.com/2026/12/28/the-hidden-economic-cost-of-the-us-measles-resurgence-op-ed.html", True),
    ("https://www.cnbc.com/2026/12/28/co-op-edges-higher-after-results.html", False),
    ("https://www.theguardian.com/business/2026/dec/01/markets-fall", False),
])
def test_a_link_is_judged_by_its_site_not_by_the_headline_inside_it(link, blocked):
    assert m._blocked(link) is blocked


@pytest.mark.parametrize("link, blocked", [
    # a blocked site wrapped in another site's address: an AMP copy, an archived copy, a redirect
    ("https://www.google.com/amp/s/www.scmp.com/economy/article/1", True),
    ("https://www.google.com/amp/www.scmp.com/economy/article/1", True),
    ("https://web.archive.org/web/2026/https://www.globaltimes.cn/page/1.html", True),
    ("https://out.example.org/redirect?url=https://x.com/someone/status/1", True),
    ("https://out.example.org/r?u=https%3A%2F%2Fwww.scmp.com%2Fa", True),               # written as a parameter
    ("https://out.example.org/r?u=https%253A%252F%252Fx.com%252Fa", True),              # and written so twice
    ("https://news.google.com/rss/articles/abc?url=http://finance.sina.com.cn/x", True),
    # the same wrappers around an allowed site
    ("https://www.google.com/amp/s/www.cnbc.com/2026/12/01/a-story.html", False),
    ("https://web.archive.org/web/2026/https://www.cnbc.com/a-story.html", False),
    ("https://out.example.org/redirect?url=https://www.bbc.co.uk/news/a", False),
    ("https://www.theguardian.com/amp/business/2026/dec/01/x.com-row", False),          # no site follows "/amp/"
    ("https://amp.cnn.com/cnn/2026/12/01/business/a-story", False),
    # sites under .cn, whatever they are called
    ("https://english.news.cn/20261201/a/c.html", True),          # Xinhua's own address
    ("http://en.people.cn/n3/2026/1201/a.html", True),
    ("https://www.ecns.cn/news/a.shtml", True),
    ("http://www.china.org.cn/business/a.htm", True),
    ("https://www.shine.cn/biz/a/", True),
    ("https://english.news.cn:443/a", True),
    ("https://ENGLISH.NEWS.CN./a", True),
    ("https://www.cnn.com/2026/12/01/business/a-story", False),   # .cnn.com is not .cn
    ("https://example.cn.com/a", False),
    ("http://intranet-cn/a", False),                              # ".cn" is an ending with its dot
    ("https://www.bbc.co.uk/news/world-asia-china-123", False),
    # the other sites the list did not know
    ("https://english.cctv.com/a", True),
    ("https://www.sohu.com/a/1", True),
    ("https://www.huanqiu.com/a", True),
    ("https://www.thestandard.com.hk/a", True),
    ("https://www.fool.co.uk/2026/12/01/a/", True),
    # an address nobody could open
    ("http://[::1/a", True),
])
def test_a_blocked_site_is_found_wherever_it_stands_in_a_link(link, blocked):
    assert m._blocked(link) is blocked


@pytest.mark.parametrize("publisher, blocked", [
    ("South China Morning Post", True), ("Global Times", True), ("China Daily", True), ("People's Daily", True),
    ("People’s Daily Online", True), ("Xinhua News Agency", True), ("The Motley Fool", True), ("Motley Fool UK", True),
    ("MSN", True), ("MSN Money", True), ("X", True), ("Twitter", True), ("Sina Finance", True), ("Benzinga", True),
    ("SCMP", True), ("scmp.com", True), ("english.news.cn", True),
    ("MSNBC", False), ("CNBC", False), ("BBC News", False), ("Business | The Guardian", False), ("The Block", False),
    ("Deutsche Welle", False), ("Fox Business", False), ("Decrypt", False), ("Reuters", False),
    ("France 24 - International breaking news, top stories and headlines", False),
    ("CoinDesk: Bitcoin, Ethereum, Crypto News and Price Data", False), ("Cointelegraph.com News", False),
    ("Bitcoin Magazine: Bitcoin News, Articles and Expert Insights", False), ("Top News and Analysis (pro)", False),
    ("Euractiv", False), ("ECB - European Central Bank", False), ("", False),
])
def test_a_publisher_is_known_by_the_name_a_feed_gives_it(publisher, blocked):
    """The names were looked for as the sites are written ("globaltimes"), so "Global Times" passed."""
    assert m._blocked(publisher) is blocked


def test_a_story_whose_publisher_is_named_in_words_is_dropped(monkeypatch):
    feeds(monkeypatch, {CNBC: [
        entry("Stocks rally on earnings beat", "https://news.example.org/articles/1", source="South China Morning Post"),
        entry("Bond yields fall as inflation cools", "https://news.example.org/articles/2", source="MSN"),
        entry("Markets wrap: Wall Street ends higher", "https://news.example.org/articles/3", source="MSNBC"),
    ]})
    assert [h["title"] for h in m.fetch_headlines(limit=20)] == ["Markets wrap: Wall Street ends higher"]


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
    ("Japan's exports rise", "Japan & Korea"),
    ("Indiana lawmakers back new tax plan", "Other"),                       # whole words only
    ("Foxconn and Infosys agree a chip venture", "China, Taiwan & India"),
    # a story that already had a place keeps it: the new region takes only what nothing else placed
    ("US and China agree to extend their tariff truce", "United States"),
    ("EU imposes tariffs on Chinese electric cars", "Europe"),
    ("UK and India sign free trade deal", "United Kingdom"),
    ("Japan's exports to China slump", "Japan & Korea"),
    ("China and Iran sign a 25-year cooperation pact", "Middle East"),
    ("Apple shifts more iPhone production to India", "United States"),       # the company's home
    ("HSBC profits jump on Hong Kong wealth boom", "United Kingdom"),
    ("Tesla's China sales fall for a third month", "United States"),
    ("Wall Street and the FTSE both rally as China cuts rates", "Global"),   # two markets, as before
    ("China's oil imports hit a record", "Global"),                          # oil is a global word, as before
])
def test_china_taiwan_and_india_have_a_place_of_their_own(title, region):
    assert m.classify_region(title) == region


def test_the_new_region_only_takes_what_nothing_else_placed(monkeypatch):
    """With the region's own words and firms taken away, every headline it now gets is one the
    classifier could not place at all (it then went to the feed's home region), and every other
    headline is filed exactly as before."""
    titles = [t for t in US_CHINA_DAY] + [
        "China's exports surge as factories reopen", "Taiwan's export orders jump on AI demand", "TSMC lifts its forecast",
        "Apple shifts more iPhone production to India", "HSBC profits jump on Hong Kong wealth boom",
        "EU imposes tariffs on Chinese electric cars", "UK and India sign free trade deal", "Japan's exports to China slump",
        "China and Iran sign a 25-year cooperation pact", "Hong Kong shares fall for a third day", "Yuan slides to a 15-year low",
        "Rupee slides to record low", "Fed holds rates steady", "A quiet day for local shops", "Oil surges on OPEC supply cut"]
    with_region = {t: m.classify_region(t) for t in titles}
    monkeypatch.setitem(m.REGION_KEYWORDS, m.LAST_RESORT_REGION, [])
    monkeypatch.setitem(m.REGION_PATTERNS, m.LAST_RESORT_REGION, [])
    monkeypatch.setitem(m.COMPANY_REGION, m.LAST_RESORT_REGION, [])
    for title in titles:
        before = m.classify_region(title)
        assert with_region[title] == (before if before != "Other" else with_region[title]), title
        assert with_region[title] in (before, m.LAST_RESORT_REGION), title
        if with_region[title] == m.LAST_RESORT_REGION:
            assert before == "Other", title
    assert sum(r == m.LAST_RESORT_REGION for r in with_region.values()) == 6


@pytest.mark.parametrize("title, region", [
    # the reviewer's ten: words of this region that are also ordinary words or other names
    ("Burger King owner RBI beats profit forecasts", "Other"),               # Restaurant Brands International
    ("Austria's RBI scraps Strabag deal", "Other"),                          # Raiffeisen Bank International
    ("A nifty trick to cut your tax bill before April", "Other"),
    ("Is this the new Nifty Fifty?", "Other"),
    ("Royal Stafford china firm collapses with loss of 70 jobs", "Other"),
    ("Fed like a bull in a china shop, says former governor", "United States"),
    ("Zoom boss Eric Yuan to hand day-to-day control to AI agents", "Other"),
    ("Indian tribes win Supreme Court ruling on casino revenue", "Other"),
    ("Pakistani rupee hits record low as IMF talks stall", "Other"),
    ("Reliance on imported gas leaves households exposed, MPs warn", "Other"),
    ("American Indian communities sue over water rights", "United States"),
    ("Indian Ocean shipping lanes reopen", "Other"),
    ("Sri Lankan rupee steadies after IMF deal", "Other"),
    # and the same words in the reading that is meant
    ("China's exports surge as factories reopen", "China, Taiwan & India"),
    ("Yuan slides to a 15-year low", "China, Taiwan & India"),
    ("Offshore yuan weakens past 7.3", "China, Taiwan & India"),
    ("Indian shares hit a record as the Sensex tops 90,000", "China, Taiwan & India"),
    ("Indians are spending more on travel", "China, Taiwan & India"),
    ("Rupee slides to record low", "China, Taiwan & India"),
    ("India's rupee steadies", "China, Taiwan & India"),
    ("Nifty 50 closes at a record", "China, Taiwan & India"),
    ("Reserve Bank of India holds rates", "China, Taiwan & India"),
    ("Reliance Industries posts record profit", "China, Taiwan & India"),
])
def test_words_that_are_also_other_things_are_read_in_one_sense(title, region):
    assert m.classify_region(title) == region


def test_a_story_about_china_is_not_filed_under_the_feed_that_carried_it(monkeypatch):
    feeds(monkeypatch, {BBC: [entry("China's exports surge as factories reopen", "https://www.bbc.co.uk/news/a"),
                              entry("Shares slip as high street sales fall", "https://www.bbc.co.uk/news/b")]})
    regions = {h["title"]: h["region"] for h in m.fetch_headlines(limit=20)}
    assert regions == {"China's exports surge as factories reopen": "China, Taiwan & India",
                       "Shares slip as high street sales fall": "United Kingdom"}       # no place named: the feed's


def test_the_new_region_is_shown_capped_and_ordered_in_both_emails():
    name = "China, Taiwan & India"
    assert name in m.REGION_ORDER and m.REGION_CAPS[name] == 4
    assert m.PRIMARY_REGIONS == {"United States", "United Kingdom", "Europe", "Japan & Korea", "Australia"}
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
    assert lines == ["yfinance>=0.2.40,<2", "feedparser>=6.0.11,<7", "pandas<4", "certifi>=2024.2.2"]


# ----------------------------- which email a story is in ----------------------


US_CHINA_DAY = [
    "Trump raises tariffs on China to 60% as trade talks collapse",
    "China hits back with tariffs on US farm goods",
    "Nvidia warns US curbs on China chip sales will cost it $5bn",
    "Apple shares slide as China bans iPhones for US-sanctioned agencies",
    "US Treasury weighs sanctions on Chinese banks",
    "Beijing halts rare earth exports to US defense firms",
    "Wall Street falls as China retaliation rattles investors",
    "Fed's Powell says China tariffs could lift US inflation",
    "Boeing deliveries to China suspended as US trade war widens",
    "Washington adds 30 Chinese firms to export blacklist",
]


def test_on_a_us_china_day_the_us_email_keeps_its_stories(monkeypatch, recorder):
    """The reviewer's ten headlines. With China, Taiwan & India as a region that pairs into "Global",
    the Europe email (sent first, Global capped at 5) took five of them and the US email got the
    rest, none under United States. Before that region existed they were all the US email's."""
    from world import World, day, run, the_email

    assert all(m.classify_region(t) == "United States" for t in US_CHINA_DAY)
    admitted = [t for t in US_CHINA_DAY if m._is_market_news(t)]      # two of the ten carry no market word
    assert len(admitted) == 8
    stories = [entry(t, f"https://www.cnbc.com/2026/12/02/{i}.html") for i, t in enumerate(US_CHINA_DAY)]
    bars = lambda ticker: [day("2026-12-01"), day("2026-12-02")]       # noqa: E731
    world = World(monkeypatch, at("2026-12-02 17:00"), bars, feeds={CNBC: stories})
    run(monkeypatch, "--session", "europe")
    _, europe, _ = the_email(recorder)
    assert not any(t in europe for t in US_CHINA_DAY)
    assert "No new market headlines since the last recap." in europe

    recorder.calls.clear()
    world.now = at("2026-12-02 23:30")
    run(monkeypatch, "--session", "us")
    _, us, _ = the_email(recorder)
    news = us.split("MARKET NEWS — what moved things\n")[1].split("\n\n")[0]
    assert news.startswith("  [United States]\n") and "[Global]" not in news and news.count("\n    - ") == 8
    assert all(t in news for t in admitted)
