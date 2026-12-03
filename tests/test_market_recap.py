"""Unit tests for the pure logic in market_recap.py.

These cover the parts that decide *what* ends up in the recap and *how it's
ranked* — region classification, the news admit/reject gate, importance
scoring, near-duplicate collapsing, the crypto-flow filter, and the number
formatting/movers helpers. Everything here is offline: no network, no Yahoo,
no RSS, no email. (yfinance/feedparser are imported lazily inside the fetch
functions, so importing the module for these tests needs neither installed.)

Run:  pytest -q
"""
import market_recap as m


# ---------------------------------------------------------------------------
# Number helpers
# ---------------------------------------------------------------------------
def test_pct_change_basic():
    assert m.pct_change(110, 100) == 10.0
    assert m.pct_change(90, 100) == -10.0


def test_pct_change_guards_none_and_zero():
    assert m.pct_change(None, 100) is None
    assert m.pct_change(100, None) is None
    assert m.pct_change(100, 0) is None      # no divide-by-zero


def test_bps_change_is_hundredths_of_a_point():
    # yields are percentage points; a 0.03pp move is 3.0 bps
    assert round(m.bps_change(4.20, 4.17), 4) == 3.0
    assert m.bps_change(None, 4.17) is None


def test_fmt_and_sign_formatting():
    assert m.fmt(None) == "n/a"
    assert m.fmt(1234.5) == "1,234.50"
    assert m.sign(1.234) == "+1.23%"
    assert m.sign(-1.2) == "-1.20%"
    assert m.sign(None) == "n/a"
    assert m.sign(3.0, " bps", 1) == "+3.0 bps"


def test_color_sign():
    assert m.color(1) == "#1e8449"      # green for >= 0
    assert m.color(-1) == "#c0392b"     # red for < 0
    assert m.color(None) == "#666"      # grey for missing


# ---------------------------------------------------------------------------
# Whole-word matching
# ---------------------------------------------------------------------------
def test_word_hit_respects_word_boundaries():
    assert m._word_hit("the fed met today", ["fed"]) is True
    assert m._word_hit("a federal holiday", ["fed"]) is False    # not inside 'federal'
    assert m._word_hit("corporate bonds", ["rate"]) is False     # not inside 'corporate'


def test_count_hits_counts_distinct_terms():
    t = "fed hikes rates as inflation surges"
    assert m._count_hits(t, ["fed", "inflation"]) == 2
    assert m._count_hits(t, ["fed", "nvidia"]) == 1             # missing term not counted
    assert m._count_hits(t, ["nvidia", "apple"]) == 0


# ---------------------------------------------------------------------------
# Region classification
# ---------------------------------------------------------------------------
def test_classify_single_market():
    assert m.classify_region("Fed cuts rates, Wall Street rallies") == "United States"
    assert m.classify_region("FTSE 100 climbs as the pound weakens") == "United Kingdom"
    assert m.classify_region("ECB signals a pause; DAX gains") == "Europe"


def test_classify_global_for_cross_border_drivers():
    assert m.classify_region("Oil surges on OPEC supply cut") == "Global"
    assert m.classify_region("Bitcoin jumps to record") == "Global"


def test_classify_multi_market_is_global():
    # names both a US and a UK market -> spans several real markets -> Global
    assert m.classify_region("Wall Street and the FTSE both rally") == "Global"


def test_classify_company_fallback_when_no_country():
    # no country word, but a mega-cap name maps to its home region
    assert m.classify_region("Nvidia earnings beat expectations") == "United States"
    assert m.classify_region("ASML books record orders") == "Europe"


def test_classify_other_when_no_signal():
    assert m.classify_region("A quiet day for local shops") == "Other"


def test_region_of_prefers_precomputed_region():
    h = {"title": "Totally ambiguous", "region": "Europe"}
    assert m.region_of(h) == "Europe"       # trusts the fetch-time region
    assert m.region_of({"title": "Fed hikes rates"}) == "United States"  # falls back


# ---------------------------------------------------------------------------
# News admit / reject gate
# ---------------------------------------------------------------------------
def test_market_news_admits_real_market_story():
    assert m._is_market_news("Dow closes higher as Treasury yields fall") is True


def test_market_news_rejects_noise_crime_lifestyle():
    assert m._is_market_news("Three killed in a car crash on the motorway") is False
    assert m._is_market_news("Nadal wins his match in straight sets") is False


def test_market_news_rejects_crypto_here():
    # crypto belongs ONLY in the crypto-flows section, never general news
    assert m._is_market_news("Bitcoin rallies as ETF inflows surge") is False


def test_market_news_rejects_promo_listicles():
    assert m._is_market_news("3 dividend stocks to buy now") is False


def test_market_news_rejects_yahoo_seo_templates():
    # names an index but is auto-generated filler, not news
    assert m._is_market_news("Is Tyson Foods Stock Underperforming the Nasdaq?") is False
    assert m._is_market_news("Is Marsh & McLennan Stock Outperforming the S&P 500?") is False


def test_market_news_requires_a_keyword_unless_trusted():
    assert m._is_market_news("Council debates a new bin collection schedule") is False
    # a trusted EU desk is kept even without an explicit market keyword...
    assert m._is_market_news("Council debates a new bin collection schedule", trusted=True) is True
    # ...but noise/crypto/junk are still dropped even when trusted
    assert m._is_market_news("Bitcoin ETF inflows surge", trusted=True) is False


def test_blocked_sources():
    assert m._blocked("https://www.benzinga.com/story") is True
    assert m._blocked("https://x.com/someone/status/1") is True
    assert m._blocked("https://www.reuters.com/markets") is False


# ---------------------------------------------------------------------------
# Importance scoring
# ---------------------------------------------------------------------------
def test_wrap_outranks_generic():
    wrap = {"title": "Stock market today: Wall Street closes higher", "wrap": True, "age": 3}
    generic = {"title": "A company opens a new regional office", "wrap": False, "age": 3}
    assert m.score_headline(wrap) > m.score_headline(generic)


def test_macro_outranks_generic():
    macro = {"title": "US inflation cools as CPI comes in below forecast", "wrap": False, "age": 5}
    generic = {"title": "A company opens a new regional office", "wrap": False, "age": 5}
    assert m.score_headline(macro) > m.score_headline(generic)


def test_fresher_breaks_ties():
    older = {"title": "Fed holds rates steady", "wrap": False, "age": 40}
    newer = {"title": "Fed holds rates steady", "wrap": False, "age": 1}
    assert m.score_headline(newer) > m.score_headline(older)


# ---------------------------------------------------------------------------
# Near-duplicate detection
# ---------------------------------------------------------------------------
def _nd(a, b):
    return m._near_dupe(m._title_tokens(a), m._title_tokens(b))


def test_near_dupe_catches_syndicated_suffix():
    assert _nd("Wall Street closes higher",
               "Wall Street closes higher after the Fed decision") is True


def test_near_dupe_catches_minor_rewording():
    assert _nd("Oil prices jump on OPEC supply cut",
               "Oil prices jump after OPEC supply cut") is True


def test_near_dupe_keeps_distinct_stories_apart():
    assert _nd("Apple unveils a new iPhone",
               "Tesla recalls thousands of cars") is False


def test_title_tokens_drop_stopwords_and_short_words():
    toks = m._title_tokens("The Fed is to hold on rates")
    assert "fed" in toks and "rates" in toks
    assert "the" not in toks and "is" not in toks and "to" not in toks


# ---------------------------------------------------------------------------
# Movers / snapshot
# ---------------------------------------------------------------------------
def _sample_data():
    return {
        "us": [{"name": "S&P 500", "last": 101, "prev": 100},
               {"name": "Nasdaq Composite", "last": 195, "prev": 200}],
        "eu": [{"name": "DAX (Germany)", "last": 150, "prev": 148}],
        "asia": [{"name": "Nikkei 225 (Japan)", "last": 310, "prev": 300}],
        "commodities": [{"name": "Brent Crude", "last": 77, "prev": 80},
                        {"name": "Gold", "last": 2010, "prev": 2000}],
        "fx": [{"name": "EUR/USD", "last": 1.10, "prev": 1.09}],
        "rates": [{"name": "US 10Y Treasury", "last": 4.20, "prev": 4.17}],
    }


def test_top_movers_orders_and_excludes_fx_rates():
    gainers, losers = m.top_movers(_sample_data(), n=2)
    assert gainers[0][0] == "Nikkei 225"      # +3.33% is the biggest gain
    assert losers[0][0] == "Brent Crude"      # -2.5% is the biggest drop
    names = {n for n, _ in gainers + losers}
    assert "EUR/USD" not in names and "US 10Y Treasury" not in names


def test_snapshot_text_has_tldr_and_movers():
    lines = m.snapshot_text(_sample_data(), "us")
    joined = "\n".join(lines)
    assert "TL;DR" in joined
    assert "Gainers:" in joined and "Losers:" in joined
    assert "S&P 500" in joined


def test_snapshot_empty_when_no_data():
    assert m.snapshot_text({"us": [], "rates": [], "commodities": []}, "us") == []
    assert m.snapshot_html({"us": [], "rates": [], "commodities": []}, "us") == ""


# ---------------------------------------------------------------------------
# End-to-end render (offline): build from canned data, assert structure
# ---------------------------------------------------------------------------
def test_build_html_and_text_render_without_network():
    data = _sample_data()
    data["news"] = [{"title": "Fed holds rates steady", "link": "http://x",
                     "source": "Test", "region": "United States", "wrap": False, "age": 2}]
    data["crypto"] = []
    html = m.build_html(data, "Test day", "us")
    text = m.build_text(data, "Test day", "us")
    assert "Market Recap" in html and "Snapshot" in html
    assert "Asia-Pacific" in html          # new section renders when asia present
    assert "TL;DR" in text and "ASIA-PACIFIC" in text.upper()


# ---------------------------------------------------------------------------
# Source blocklist: domains match on a hostname boundary, not as substrings
# ---------------------------------------------------------------------------
def test_blocked_domains_do_not_block_lookalike_hosts():
    # "t.co" used to block every host ending in ...t.co / ...t.com, which
    # silently removed Decrypt (a listed crypto desk) from every recap.
    assert m._blocked("https://decrypt.co/384288/some-story") is False
    assert m._blocked("https://www.ft.com/content/abc") is False
    assert m._blocked("https://news.microsoft.com/story") is False
    assert m._blocked("https://www.washingtonpost.com/business/") is False
    assert m._blocked("https://www.netflix.com/title") is False     # not x.com


def test_blocked_domains_still_block_the_real_thing():
    assert m._blocked("https://t.co/abc123") is True
    assert m._blocked("https://x.com/someone/status/1") is True
    assert m._blocked("https://mobile.twitter.com/someone") is True  # subdomain
    assert m._blocked("https://www.fool.com/investing/x") is True
    assert m._blocked("https://finance.sina.com.cn/x") is True
    assert m._blocked("https://www.msn.com/en-us/money/x") is True
    assert m._blocked("https://www.zacks.com/stock/news/1") is True  # name substring


# ---------------------------------------------------------------------------
# Region classification: whole words, not substrings
# ---------------------------------------------------------------------------
def test_classify_uses_whole_words_not_substrings():
    c = m.classify_region
    assert c("Thames Water reports rise in serious pollution") == "Other"  # 'us ' in 'serious '
    assert c("Shares down as slowdown fears grow") == "Other"              # 'dow' in 'down'
    assert c("Ukraine insists on right to strike back") == "Other"         # 'uk' in 'ukraine'
    assert c("Goldman Sachs profit jumps") == "United States"              # 'gold' in 'goldman'
    assert c("Markets in turmoil as yields spike") == "Other"              # 'oil' in 'turmoil'
    assert c("Von der Leyen builds spy watchtower") == "Other"             # 'yen' in 'leyen'
    assert c("Nokia wins 5G contract") == "Other"                          # 'kia' in 'nokia'


def test_classify_us_is_case_sensitive():
    assert m.classify_region("US stocks slip") == "United States"
    assert m.classify_region("U.S. stocks slip") == "United States"
    assert m.classify_region("Tell us what you think of the Budget") == "Other"


def test_company_names_must_be_capitalised():
    assert m.classify_region("Target cuts forecast as shoppers pull back") == "United States"
    assert m.classify_region("Bank misses its profit target") == "Other"


# ---------------------------------------------------------------------------
# Feed configuration invariants
# ---------------------------------------------------------------------------
def test_every_news_feed_has_a_home_region():
    assert set(m.FEED_REGION) == set(m.NEWS_FEEDS)


def test_whole_site_feed_needs_a_market_keyword():
    # Euractiv/Rapporteur's feed is the whole site (politics, health...), so it
    # must not ride the "trusted business desk" exemption.
    assert "https://www.euractiv.com/feed/" in m.NEWS_FEEDS
    assert "https://www.euractiv.com/feed/" not in m.TRUSTED_FEEDS
    assert "https://rss.dw.com/rdf/rss-en-bus" in m.TRUSTED_FEEDS


def test_sent_memory_outlasts_every_admitted_headline():
    # Otherwise a story still in its feed is forgotten, then sent a second time.
    assert m.SENT_WINDOW_HOURS > max(m.NEWS_MAX_AGE_HOURS, m.CRYPTO_MAX_AGE_HOURS,
                                     m.WATCH_MAX_AGE_HOURS)


# ---------------------------------------------------------------------------
# Encryption watch
# ---------------------------------------------------------------------------
def test_watch_relevance_gate():
    for t in ["NSA Advises Immediate Transition to Post-Quantum Cryptography to Protect National Security Systems",
              "Joint Statement on Recent Advances in Cryptographic and Cybersecurity Capabilities",
              "What to Make of the NSA Advisory",
              "UK cyber agency confirms new encryption threat, separate from Anthropic research",
              "Researchers publish attack on P-256"]:
        assert m._watch_relevant(t), t
    for t in ["pCloud confirms hackers accessed encrypted password vaults",
              "UK Forced to Admit it Served Apple with a Secret Decryption Order",
              "Location Detection Using Quantum Mechanics",
              "RSA Conference names new keynote speakers",
              "CISA Announces Enhanced Reporting Form for Cyber Incidents"]:
        assert not m._watch_relevant(t), t


def test_watch_trigger_agency_naming():
    assert m._watch_trigger("UK cyber agency confirms new encryption threat, separate from Anthropic research")
    assert m._watch_trigger("NSA names elliptic curves affected by AI discovery")
    assert not m._watch_trigger("NSA urges faster move to quantum-resistant encryption")
    assert not m._watch_trigger("CISA confirms ransomware attack on water utility")  # wrong topic


def test_watch_trigger_attack_on_named_primitive():
    assert m._watch_trigger("Researchers break secp256k1 signatures on a laptop")
    assert m._watch_trigger("New attack on elliptic curves needs no quantum computer")
    assert not m._watch_trigger("Anthropic Found a Way to Break Cryptography. Here's Why Nobody's Panicking")
    assert not m._watch_trigger("Ransomware attack hits RSA Conference vendor")


def test_watch_fix_keeps_remedies_drops_price_action():
    assert m._watch_fix("Bitcoin Researchers Propose Quantum-Resistant Signatures That Preserve Wallet Features")
    assert m._watch_fix("Zcash moves closer to quantum-safe transactions with new upgrade targeted in weeks")
    assert not m._watch_fix("Bitcoin Plunges Double Digits as Big Tech Urges Switch to Post-Quantum Cryptography")
    assert not m._watch_fix("NSA Urges Immediate Switch to Post-Quantum Cryptography After AI Discoveries")
    assert not m._watch_fix("Sequoia backs new crypto trading tech platform Twilight")


_WORDS = ("amber birch cedar delta ember fjord grove harbor island jasper kestrel "
          "lagoon meadow nectar orchid pebble quarry ridge summit tundra umber "
          "valley willow yarrow zephyr anchor beacon canyon dune estuary falcon "
          "glacier heron inlet juniper knoll").split()


def _w(title, kind, age, flag=False):
    return {"title": title, "link": "http://example.test/" + title.replace(" ", "-"),
            "source": "Src", "kind": kind, "age": age, "flag": flag}


def test_rank_watch_orders_flagged_then_official_then_expert_then_fix():
    items = [_w("Zcash schedules shielded upgrade", "fix", 1),
             _w("Schneier comments on the advisory", "expert", 2),
             _w("NCSC statement regarding lattice research", "official", 30),
             _w("Agency names affected curves", "news", 50, flag=True)]
    assert [h["kind"] for h in m.rank_watch(items)] == ["news", "official", "expert", "fix"]


def test_rank_watch_collapses_near_duplicates():
    dupes = [_w("NSA urges faster move to quantum-resistant encryption", "expert", 5),
             _w("NSA urges faster move to quantum-resistant encryption today", "expert", 6)]
    out = m.rank_watch(dupes)
    assert len(out) == 1 and out[0]["age"] == 5      # the fresher copy survives


def test_rank_watch_caps_unflagged_but_never_flagged():
    many = [_w(" ".join(_WORDS[3 * i:3 * i + 3]), "expert", i) for i in range(12)]
    assert len(m.rank_watch(many)) == m.WATCH_CAPS["expert"]
    flagged = [dict(h, flag=True) for h in many]
    assert len(m.rank_watch(flagged)) == len(flagged)


def _watch_data(watch):
    data = _sample_data()
    data["news"], data["crypto"], data["watch"] = [], [], watch
    return data


def test_watch_leads_the_email_when_flagged_and_is_escaped():
    data = _watch_data([_w("Agency names affected curves <b>now</b>", "news", 3, flag=True)])
    html = m.build_html(data, "Test day", "us")
    text = m.build_text(data, "Test day", "europe")
    assert "&lt;b&gt;now&lt;/b&gt;" in html                       # title is escaped
    assert html.index("Encryption Watch") < html.index("Market News")
    assert text.index("ENCRYPTION WATCH") < text.index("MARKET NEWS")
    assert "!!" in text


def test_watch_sits_below_crypto_when_quiet_and_says_nothing_new():
    data = _watch_data([])
    html = m.build_html(data, "Test day", "us")
    text = m.build_text(data, "Test day", "us")
    assert "Nothing new" in html and "Nothing new" in text
    assert html.index("Institutional Flows") < html.index("Encryption Watch")
    assert text.index("CRYPTO") < text.index("ENCRYPTION WATCH")


def test_no_watch_key_means_no_watch_section():
    data = _sample_data()
    data["news"], data["crypto"] = [], []
    assert "Encryption Watch" not in m.build_html(data, "Test day", "us")
    assert "ENCRYPTION WATCH" not in m.build_text(data, "Test day", "us")
