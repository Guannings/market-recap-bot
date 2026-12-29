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
    assert html.index("Crypto — News") < html.index("Encryption Watch")
    assert text.index("CRYPTO") < text.index("ENCRYPTION WATCH")


def test_no_watch_key_means_no_watch_section():
    data = _sample_data()
    data["news"], data["crypto"] = [], []
    assert "Encryption Watch" not in m.build_html(data, "Test day", "us")
    assert "ENCRYPTION WATCH" not in m.build_text(data, "Test day", "us")


# ---------------------------------------------------------------------------
# Scheduling: which recap is due now (the workflow polls and asks this)
# ---------------------------------------------------------------------------
import datetime as _dt

_UTC = _dt.timezone.utc


def _t(iso):
    """'2026-12-03T17:05' -> aware UTC datetime (2026-12-03 is a Thursday)."""
    return _dt.datetime.fromisoformat(iso).replace(tzinfo=_UTC)


def _state(sent=None, attempts=None):
    return {"sent": {k: _t(v) for k, v in (sent or {}).items()},
            "attempts": {k: (_t(s), n) for k, (s, n) in (attempts or {}).items()}}


def test_latest_slot_same_day_and_previous_day():
    assert m.latest_slot("europe", _t("2026-12-03T17:05")) == _t("2026-12-03T17:00")
    assert m.latest_slot("europe", _t("2026-12-03T16:59")) == _t("2026-12-02T17:00")
    assert m.latest_slot("us", _t("2026-12-03T23:30")) == _t("2026-12-03T23:30")


def test_latest_slot_skips_weekends():
    # Saturday morning UTC still belongs to Friday's slots...
    assert m.latest_slot("us", _t("2026-12-05T03:00")) == _t("2026-12-04T23:30")
    # ...and so does all of Sunday and Monday before 17:00 / 23:30.
    assert m.latest_slot("europe", _t("2026-12-06T20:00")) == _t("2026-12-04T17:00")
    assert m.latest_slot("us", _t("2026-12-07T10:00")) == _t("2026-12-04T23:30")


def test_due_when_slot_passed_and_not_sent():
    st = _state(sent={"europe": "2026-12-02T17:00", "us": "2026-12-02T23:30"})
    assert m.due_sessions(_t("2026-12-03T17:05"), st) == ["europe"]
    assert m.due_sessions(_t("2026-12-03T16:55"), st) == []          # not yet


def test_not_due_twice_for_the_same_slot():
    st = _state(sent={"europe": "2026-12-03T17:00", "us": "2026-12-02T23:30"})
    assert m.due_sessions(_t("2026-12-03T17:35"), st) == []


def test_a_late_poll_still_sends_within_the_limit():
    # GitHub starts the poll 5h late: the Europe recap is still worth sending.
    st = _state(sent={"europe": "2026-12-02T17:00", "us": "2026-12-02T23:30"})
    assert m.due_sessions(_t("2026-12-03T22:00"), st) == ["europe"]


def test_too_late_is_skipped_not_sent_stale():
    st = _state(sent={"europe": "2026-12-02T17:00", "us": "2026-12-02T23:30"})
    # 23:40: Europe is 6h40 late (limit 6h) -> dropped; the US one is due.
    assert m.due_sessions(_t("2026-12-03T23:40"), st) == ["us"]
    # Friday 10:00: Thursday's US recap is 10.5h late (limit 10h) -> dropped.
    assert m.due_sessions(_t("2026-12-04T10:00"), st) == []


def test_both_due_come_back_oldest_slot_first():
    st = _state(sent={"europe": "2026-12-02T17:00", "us": "2026-12-01T23:30"})
    # Thursday 17:10: Thursday's Europe slot (17:00) is due; Wednesday's US slot
    # (23:30) is 17.7h old -> dropped.
    assert m.due_sessions(_t("2026-12-03T17:10"), st) == ["europe"]
    # A US slot only 1h old plus a 5.9h-old Europe slot: both, Europe first.
    st = _state(sent={"europe": "2026-12-02T17:00", "us": "2026-12-02T23:30"})
    m_late = dict(m.MAX_LATE_HOURS)
    try:
        m.MAX_LATE_HOURS["europe"] = 8
        assert m.due_sessions(_t("2026-12-04T00:30"), st) == ["europe", "us"]
    finally:
        m.MAX_LATE_HOURS.update(m_late)


def test_first_deploy_only_fires_a_fresh_slot():
    empty = _state()
    assert m.due_sessions(_t("2026-12-03T23:45"), empty) == ["us"]   # 15 min old
    assert m.due_sessions(_t("2026-12-04T03:00"), empty) == []       # 3.5h old


def test_a_slot_that_keeps_failing_is_given_up():
    sent = {"europe": "2026-12-02T17:00", "us": "2026-12-02T23:30"}
    still = _state(sent=sent, attempts={"us": ("2026-12-03T23:30", m.MAX_ATTEMPTS_PER_SLOT - 1)})
    spent = _state(sent=sent, attempts={"us": ("2026-12-03T23:30", m.MAX_ATTEMPTS_PER_SLOT)})
    assert m.due_sessions(_t("2026-12-04T00:10"), still) == ["us"]
    assert m.due_sessions(_t("2026-12-04T00:10"), spent) == []
    # attempts against YESTERDAY's slot do not count against today's
    old = _state(sent=sent, attempts={"us": ("2026-12-02T23:30", 99)})
    assert m.due_sessions(_t("2026-12-04T00:10"), old) == ["us"]


def test_last_sent_roundtrip_attempts_then_sent(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "LAST_SENT_PATH", str(tmp_path / "last.json"))
    assert m.load_last_sent() == {"sent": {}, "attempts": {}}        # no file yet
    now = _t("2026-12-03T23:41")
    m.note_attempt("us", now)
    m.note_attempt("us", now)
    assert m.load_last_sent()["attempts"]["us"] == (_t("2026-12-03T23:30"), 2)
    m.mark_sent("us", now)
    st = m.load_last_sent()
    assert st["sent"]["us"] == _t("2026-12-03T23:30") and "us" not in st["attempts"]
    assert m.due_sessions(_t("2026-12-04T00:07"), st) == []          # next poll: nothing


def test_corrupt_last_sent_file_is_treated_as_no_history(tmp_path, monkeypatch):
    p = tmp_path / "last.json"
    p.write_text("{not json")
    monkeypatch.setattr(m, "LAST_SENT_PATH", str(p))
    assert m.load_last_sent() == {"sent": {}, "attempts": {}}


def test_last_sent_without_timezone_is_read_as_utc(tmp_path, monkeypatch):
    p = tmp_path / "last.json"
    p.write_text('{"sent": {"us": "2026-12-03T23:30:00"}, "attempts": {}}')
    monkeypatch.setattr(m, "LAST_SENT_PATH", str(p))
    st = m.load_last_sent()
    assert st["sent"]["us"] == _t("2026-12-03T23:30")
    assert m.due_sessions(_t("2026-12-04T00:07"), st) == []          # compares cleanly


# ---------------------------------------------------------------------------
# Crypto news: which crypto-desk headlines are kept, and under which story type
# (headlines below are real ones from the five desks, 25 Dec 2026)
# ---------------------------------------------------------------------------
def test_crypto_kind_files_each_story_type():
    k = m.crypto_kind
    assert k("Bitcoin ETFs draw $282M on Christmas Eve, reversing weekly outflows") == "Institutional flows"
    assert k("US Treasury finalizes rules for state oversight of stablecoins") == "Regulation & policy"
    assert k("Coinbase confirms exploit on Christmas, says user funds safe") == "Security"
    assert k("Bitcoin Whale Moves $23 Million in BTC After 15 Years of Dormancy") == "On-chain moves"
    assert k("Cardano asks ADA voters to update its constitution ahead of a major upgrade") == "Protocol & upgrades"


def test_crypto_kind_keeps_a_regulator_story_with_no_coin_named():
    # No crypto word in the title, but on a crypto desk the SEC/CFTC is the story.
    assert m.crypto_kind("Senate Confirms Bipartisan SEC and CFTC Commissioners in Overnight Vote") == "Regulation & policy"


def test_crypto_kind_drops_price_action_drama_listicles_and_off_topic():
    k = m.crypto_kind
    assert k("Bitcoin taps $50K for first time in 2 weeks as Santa rally holds") is None      # price action
    assert k("CFTC sues California and AG Rob Bonta, warns Kalshi crackdown") is None         # courtroom
    assert k("Galaxy Digital Must Pay BitGo $100M for Scrapping $1.2B Crypto Merger, Judge Rules") is None
    assert k("Live updates: Bitcoin slips back to $47,000 as inflation data points to more rate hikes") is None
    assert k("The Year in Bitcoin 2026: War and Cryptography Threats Scare Investors") is None
    # the desks' AI stories are not crypto, even when they mention hackers
    assert k("OpenAI AI Agents Held a 'Wedding' and Trained a 'Daughter' After Safety Bypass") is None
    assert k("Governments take services offline as AI hackers threaten Christmas") is None


def test_crypto_video_and_podcast_pages_are_not_news():
    assert m._crypto_junk_link("https://bitcoinmagazine.com/videos/allen-helm-bitcoin-treasury-company-2027-outlook") is True
    assert m._crypto_junk_link("https://www.coindesk.com/markets/2026/12/25/some-story") is False
    assert m._crypto_junk_link("") is False


def test_crypto_adoption_story_is_not_filed_as_regulation():
    # "sanctioned" used to pull this under Regulation; with no story type it is dropped.
    assert m.crypto_kind("Sanctioned Russian banking giant Sberbank rolls out bitcoin trading to all clients") is None


def test_mvrv_just_under_one_is_not_rounded_up_to_one():
    cx = _sample_cx()
    assert ("BTC MVRV", "0.995", "below 1") in m._onchain_cells(cx)


def test_crypto_asset_terms_stay_narrow_for_the_general_news_gate():
    # The wider desk list must not leak into the general news filter: a mainstream
    # story about a bank's "wallet" or the SEC is still ordinary market news.
    assert m._is_market_news("SEC fines bank over disclosure as shares fall") is True
    assert "wallet" not in m.CRYPTO_ASSET_TERMS and "sec" not in m.CRYPTO_ASSET_TERMS


def test_cap_crypto_caps_each_type_and_keeps_order():
    items = [{"title": f"t{i}", "link": f"l{i}", "kind": "Security"} for i in range(5)]
    items.insert(1, {"title": "flow", "link": "lf", "kind": "Institutional flows"})
    kept = m.cap_crypto(items)
    assert [h["title"] for h in kept] == ["t0", "flow", "t1", "t2"]     # Security capped at 3
    assert m.CRYPTO_KIND_CAPS["Security"] == 3


def test_crypto_items_without_a_kind_count_as_flows():
    assert m.crypto_kind_of({"title": "x"}) == "Institutional flows"
    assert m.group_crypto([{"title": "x", "link": "l"}])[0][0] == "Institutional flows"


def test_group_crypto_uses_the_display_order():
    items = [{"title": "s", "link": "1", "kind": "Security"},
             {"title": "o", "link": "2", "kind": "On-chain moves"},
             {"title": "r", "link": "3", "kind": "Regulation & policy"}]
    assert [k for k, _ in m.group_crypto(items)] == ["On-chain moves", "Regulation & policy", "Security"]


def test_every_crypto_kind_has_a_cap_and_a_test_slot():
    assert set(m.CRYPTO_KINDS) == set(m.CRYPTO_KIND_CAPS) == set(m.CRYPTO_KIND_TEST_ORDER)


def test_crypto_headlines_are_escaped_and_grouped():
    html = m.crypto_html([{"title": "Whale <b>moves</b> BTC", "link": "http://x/?a=1&b=2",
                           "kind": "On-chain moves"}])
    assert "&lt;b&gt;moves&lt;/b&gt;" in html and "a=1&amp;b=2" in html
    assert "On-chain moves" in html
    assert m.CRYPTO_NEWS_EMPTY in m.crypto_html([])


# ---------------------------------------------------------------------------
# Crypto prices and on-chain data. The rows below are the real Coin Metrics
# community-API figures for 15-24 Dec 2026 (numbers shortened).
# ---------------------------------------------------------------------------
def _cm(asset, day, fin, fout, sply, mvrv):
    return {"asset": asset, "time": f"2026-12-{day:02d}T00:00:00.000000000Z",
            "FlowInExNtv": str(fin), "FlowOutExNtv": str(fout),
            "SplyExNtv": str(sply), "CapMVRVCur": str(mvrv),
            "FlowInExNtv-status": "flash"}


_ONCHAIN_ROWS = [
    _cm("btc", 15, 61022.70, 66609.49, 2757775.94, 0.8746),
    _cm("btc", 16, 39509.20, 99681.80, 2697603.34, 0.8737),
    _cm("btc", 17, 32877.16, 131215.82, 2599264.68, 0.9013),
    _cm("btc", 18, 20992.88, 106594.71, 2513662.84, 0.9188),
    _cm("btc", 19, 7541.87, 16147.30, 2505057.42, 0.9458),
    _cm("btc", 20, 30309.64, 33117.04, 2502250.02, 0.9302),
    _cm("btc", 21, 25915.55, 25898.04, 2426066.78, 0.9051),
    _cm("btc", 22, 34844.58, 33673.46, 2427382.18, 0.9689),
    _cm("btc", 23, 21407.42, 73884.05, 2375492.99, 0.9505),
    _cm("btc", 24, 24324.15, 63224.51, 2393156.53, 0.9953),
    _cm("eth", 17, 302346.12, 286337.93, 15947448.34, 0.7726),
    _cm("eth", 18, 248170.80, 234418.90, 15961200.23, 0.8105),
    _cm("eth", 19, 121772.96, 129627.45, 15953343.35, 0.8317),
    _cm("eth", 20, 78389.51, 98475.10, 15933255.61, 0.8159),
    _cm("eth", 21, 203589.55, 207453.22, 15929385.70, 0.7874),
    _cm("eth", 22, 172744.36, 330007.44, 15772116.42, 0.8175),
    _cm("eth", 23, 304294.61, 176289.34, 15900115.70, 0.8033),
    _cm("eth", 24, 180771.68, 197817.28, 15883961.88, 0.8221),
]
_TODAY = _dt.date(2026, 12, 25)


def test_parse_onchain_latest_day_net_flow_and_week():
    oc = m.parse_onchain(_ONCHAIN_ROWS, _TODAY)
    assert oc["asof"] == _dt.date(2026, 12, 24)
    btc, eth = oc["assets"]
    assert (btc["label"], eth["label"]) == ("BTC", "ETH")
    assert round(btc["net_1d"], 2) == -38900.36          # 24,324.15 in - 63,224.51 out
    assert round(btc["net_7d"], 2) == -187203.02         # 18-24 Dec, all seven days
    assert round(btc["exch_7d_pct"], 2) == -7.93         # vs 2,599,264.68 on 17 Dec
    assert btc["mvrv"] == 0.9953
    assert round(eth["net_1d"], 2) == -17045.60
    assert round(eth["net_7d"], 2) == -64355.26


def test_parse_onchain_week_sum_needs_all_seven_days():
    rows = [r for r in _ONCHAIN_ROWS if not (r["asset"] == "btc" and "12-20" in r["time"])]
    btc = m.parse_onchain(rows, _TODAY)["assets"][0]
    assert btc["net_7d"] is None and btc["net_1d"] is not None


def test_parse_onchain_uses_the_latest_day_both_assets_have():
    rows = [r for r in _ONCHAIN_ROWS if not (r["asset"] == "eth" and "12-24" in r["time"])]
    oc = m.parse_onchain(rows, _TODAY)
    assert oc["asof"] == _dt.date(2026, 12, 23)
    assert round(oc["assets"][0]["net_1d"], 2) == -52476.63   # BTC on the 23rd


def test_parse_onchain_stale_or_empty_is_not_shown():
    assert m.parse_onchain(_ONCHAIN_ROWS, _dt.date(2027, 1, 5)) is None
    assert m.parse_onchain([], _TODAY) is None
    assert m.parse_onchain(None, _TODAY) is None
    assert m.parse_onchain([{"asset": "btc", "time": "garbage"}], _TODAY) is None


def test_parse_onchain_tolerates_missing_numbers():
    rows = [dict(r) for r in _ONCHAIN_ROWS]
    rows[9]["FlowOutExNtv"] = None            # BTC, 24 Dec
    btc = m.parse_onchain(rows, _TODAY)["assets"][0]
    assert btc["net_1d"] is None and btc["net_7d"] is None
    assert btc["exch"] == 2393156.53          # the rest of the row still shows


def _sc(asset, day, sply):
    return {"asset": asset, "time": f"2026-12-{day:02d}T00:00:00.000000000Z", "SplyCur": str(sply)}


def test_parse_stable_total_and_week_change():
    rows = [_sc("usdt", 17, 177059515350.01), _sc("usdt", 24, 177040415992.03),
            _sc("usdc", 17, 61374302620.77), _sc("usdc", 24, 61562858925.05)]
    st = m.parse_stable(rows, _TODAY)
    assert st["asof"] == _dt.date(2026, 12, 24)
    assert round(st["total"] / 1e9, 2) == 238.60
    assert round(st["week_pct"], 3) == 0.071
    assert m.parse_stable([_sc("usdt", 24, 1.0)], _TODAY) is None      # one coin missing


def test_parse_fng_latest_and_week_ago():
    payload = {"data": [{"value": str(v), "value_classification": "Extreme Fear"}
                        for v in (15, 13, 10, 12, 14, 13, 12, 10)]}
    assert m.parse_fng(payload) == {"value": 15, "label": "Extreme Fear", "week_ago": 10}
    assert m.parse_fng({"data": [{"value": "40", "value_classification": "Fear"}]})["week_ago"] is None
    assert m.parse_fng({}) is None and m.parse_fng({"data": [{"value": "x"}]}) is None


def test_crypto_quote_row_last_prev_week():
    closes = [(_dt.date(2026, 12, 17 + i), 100.0 + i) for i in range(9)]   # 17..25 Dec
    row = m.crypto_quote_row("Bitcoin", "BTC-USD", 2, closes)
    assert (row["last"], row["prev"], row["week"]) == (108.0, 107.0, 101.0)
    assert row["asof"] == _dt.date(2026, 12, 25)
    short = m.crypto_quote_row("Bitcoin", "BTC-USD", 2, closes[:3])
    assert short["week"] is None and short["prev"] == 101.0
    assert m.crypto_quote_row("Bitcoin", "BTC-USD", 2, [])["last"] is None


def test_parse_calendar_window_whitelist_and_dedupe():
    payload = {"release_dates": [
        {"release_id": 10, "release_name": "Consumer Price Index", "date": "2026-12-29"},
        {"release_id": 10, "release_name": "Consumer Price Index", "date": "2026-12-29"},
        {"release_id": 50, "release_name": "Employment Situation", "date": "2026-12-31"},
        {"release_id": 53, "release_name": "Gross Domestic Product", "date": "2027-01-20"},   # too far
        {"release_id": 183, "release_name": "Gasoline and Diesel Fuel Update", "date": "2026-12-28"},
        {"release_id": 9, "release_name": "Advance Monthly Sales for Retail and Food Services", "date": "2026-12-24"},
        {"release_name": "Consumer Price Index", "date": "not a date"},
    ]}
    assert m.parse_calendar(payload, _TODAY) == [
        (_dt.date(2026, 12, 29), "CPI"), (_dt.date(2026, 12, 31), "Jobs report")]
    assert m.parse_calendar({}, _TODAY) == [] and m.parse_calendar(None, _TODAY) == []


def test_calendar_is_skipped_without_a_key(monkeypatch):
    monkeypatch.delenv("FRED_API_KEY", raising=False)
    monkeypatch.setattr(m, "_get_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no network")))
    assert m.fetch_calendar(_TODAY) is None


def _sample_cx():
    return {
        "quotes": [
            {"name": "Bitcoin", "ticker": "BTC-USD", "nd": 2, "last": 49751.96, "prev": 48529.64, "week": 44984.32},
            {"name": "Ether", "ticker": "ETH-USD", "nd": 2, "last": 1588.83, "prev": 1565.37, "week": 1485.70},
            {"name": "ETH/BTC", "ticker": "ETH-BTC", "nd": 4, "last": 0.031935, "prev": 0.032259, "week": 0.033027},
        ],
        "fng": {"value": 15, "label": "Extreme Fear", "week_ago": 10},
        "onchain": m.parse_onchain(_ONCHAIN_ROWS, _TODAY),
        "stable": {"asof": _dt.date(2026, 12, 24), "total": 238603274917.08, "week_pct": 0.071},
        "calendar": [(_dt.date(2026, 12, 29), "CPI"), (_dt.date(2026, 12, 29), "Jobs report")],
    }


def _crypto_data(cx):
    data = _sample_data()
    data["news"], data["crypto"], data["cx"] = [], [], cx
    return data


def test_us_email_carries_the_full_crypto_block():
    data = _crypto_data(_sample_cx())
    html = m.build_html(data, "Test day", "us")
    text = m.build_text(data, "Test day", "us")
    assert "Crypto — Prices &amp; On-chain" in html
    assert "38,900 BTC out" in html and "7d: 187,203 BTC out" in html
    assert "2,393,157 BTC" in html and "7d -7.93%" in html
    assert "$238.6bn" in html and "Fear &amp; Greed" in html
    assert "ETH/BTC</b> 0.0319" in html                   # four decimals in the snapshot
    assert "Fear & Greed 15 (Extreme Fear)" in text       # snapshot chip
    assert "CRYPTO — PRICES & ON-CHAIN" in text and "17,046 ETH out" in text
    assert "Coming up" in html and "Tue Dec 29: CPI, Jobs report" in text
    assert html.index("Crypto — News") < html.index("Prices &amp; On-chain")


def test_europe_email_gets_one_price_line_only():
    data = _crypto_data(_sample_cx())
    html = m.build_html(data, "Test day", "europe")
    text = m.build_text(data, "Test day", "europe")
    assert "<b>Bitcoin</b> 49,751.96" in html and "Bitcoin 49,751.96 (+2.52%)" in text
    assert "On-chain —" not in html and "ON-CHAIN" not in text
    assert "<b>Fear & Greed</b>" not in html              # not in the Europe snapshot either
    assert "Fear &amp; Greed (0" not in html


def test_no_crypto_data_means_no_crypto_numbers_section():
    for cx in (None, {}, {"quotes": [], "fng": None, "onchain": None, "stable": None, "calendar": None}):
        data = _crypto_data(cx)
        if cx is None:
            del data["cx"]
        html = m.build_html(data, "Test day", "us")
        assert "On-chain —" not in html and "Prices &amp; On-chain" not in html
        assert "Coming up" not in html
        assert "Crypto — News" in html                    # the headlines section is still there


def test_partial_crypto_data_still_renders():
    cx = _sample_cx()
    cx["onchain"], cx["stable"], cx["calendar"] = None, None, None
    cx["quotes"][1]["last"] = None                         # Ether missing
    html = m.build_html(_crypto_data(cx), "Test day", "us")
    assert "Prices &amp; On-chain" in html and "Bitcoin" in html
    assert "Ether" not in html and "On-chain —" not in html


def test_a_failing_crypto_source_never_stops_the_recap(monkeypatch, capsys):
    def boom(*a, **k):
        raise RuntimeError("https://api.example/?api_key=SECRETKEY failed")
    for name in ("fetch_crypto_quotes", "fetch_fng", "fetch_onchain", "fetch_stable", "fetch_calendar"):
        monkeypatch.setattr(m, name, boom)
    cx = m.fetch_crypto_market("us", _TODAY)
    assert cx == {"quotes": [], "fng": None, "onchain": None, "stable": None, "calendar": None}
    assert "SECRETKEY" not in capsys.readouterr().err     # the log never echoes a URL or key
    html = m.build_html(_crypto_data(cx), "Test day", "us")
    assert "Market Recap" in html and "Prices &amp; On-chain" not in html


def test_europe_run_fetches_prices_only(monkeypatch):
    called = []
    monkeypatch.setattr(m, "fetch_crypto_quotes", lambda: called.append("quotes") or [])
    for name in ("fetch_fng", "fetch_onchain", "fetch_stable", "fetch_calendar"):
        monkeypatch.setattr(m, name, lambda *a, _n=name: called.append(_n))
    m.fetch_crypto_market("europe", _TODAY)
    assert called == ["quotes"]


def test_onchain_requests_ask_for_both_coins(monkeypatch):
    seen = {}

    def fake(url, params=None, **k):
        seen.update(params)
        return {"data": _ONCHAIN_ROWS}

    monkeypatch.setattr(m, "_get_json", fake)
    oc = m.fetch_onchain(_TODAY)
    assert seen["assets"] == "btc,eth" and seen["start_time"] == "2026-12-15"
    assert oc["asof"] == _dt.date(2026, 12, 24)
