#!/usr/bin/env python3
"""
market_recap.py
----------------
Fetches real EU + US market data for the most recent completed session and
emails an HTML recap to you via Gmail (auto-send over SMTP).

Covers: major indices, FX, rates, commodities, top market-moving headlines,
and crypto (BTC and ETH): news by story type, prices, and daily on-chain
figures (exchange flows, exchange balances, MVRV, stablecoin supply).

Source policy (hard-coded): no China-based outlets, no Elon-Musk-firm services
(X/Twitter, etc.), no content-farm domains. Data comes from Yahoo Finance
(market data), reputable finance RSS feeds (headlines), the Coin Metrics
community API (on-chain) and alternative.me (Fear & Greed index).

Usage:
    python market_recap.py            # fetch + send email
    python market_recap.py --dry-run  # fetch + print, do NOT send
    python market_recap.py --save out.html   # also save the HTML body
    python market_recap.py --due      # print which session(s) are due now

Configuration is read from environment variables (see .env.example):
    GMAIL_ADDRESS         your gmail, e.g. you@gmail.com   (the sender)
    GMAIL_APP_PASSWORD    a 16-char Gmail App Password (NOT your login password)
    RECIPIENTS            comma-separated list; defaults to GMAIL_ADDRESS
    FRED_API_KEY          optional; adds a "Coming up" list of US data releases
    CRYPTO_MARKET         optional; 0 turns the crypto prices/on-chain block off
    MARKET_RECAP_STATE_DIR  optional; the folder of the two record files, when
                          they should not sit next to this script (the GitHub
                          workflow and the Mac scripts expect them there)
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import os
import re
import smtplib
import sys
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

# ----------------------------------------------------------------------------
# Source policy: who may not be the SOURCE of a story (China-based outlets,
# Musk-firm services, common content farms). It is applied to the site a
# story's link is on and to the publisher its feed names, never to the words of
# a headline: see _blocked().
# ----------------------------------------------------------------------------
# Domains are matched on a hostname boundary, NOT as raw substrings: "t.co" must
# block t.co links without also blocking decrypt.co, ft.com or microsoft.com,
# and "x.com" must not block netflix.com. Subdomains (mobile.x.com) still match.
BLOCKED_DOMAINS = [
    # X/Twitter + Elon's AI as a SOURCE (news ABOUT Tesla/SpaceX is fine).
    "x.com", "twitter.com", "t.co", "xai.com", "x.ai",
    # China-based outlets
    "people.com.cn", "scmp.com", "sina.com", "sina.com.cn", "sina.cn",
    "163.com", "qq.com", "cctv.com", "sohu.com", "huanqiu.com", "chinanews.com",
    "thestandard.com.hk",
    # content farms / low-quality aggregators
    "msn.com", "fool.com", "fool.co.uk", "u.today", "watcher.guru", "crypto.news",
]
# Whole country endings. A site under .cn is based in mainland China whatever
# it is called: Xinhua's own english.news.cn, en.people.cn, ecns.cn,
# china.org.cn and shine.cn all passed a list of names.
BLOCKED_HOST_ENDINGS = [".cn"]

# Publisher names as sites write them: plain substring match (they are
# distinctive enough not to collide with other hosts), looked for in the site
# name of a link and in the publisher a feed gives for a story. Not in
# headlines.
BLOCKED_SOURCE_SUBSTRINGS = [
    # Elon's AI
    "grok",
    # China-based outlets
    "xinhua", "globaltimes", "chinadaily", "cgtn", "caixin", "yicai",
    # common content farms / low-quality aggregators
    "benzinga", "zacks", "marketbeat",
    "investorplace", "tipranks", "simplywall", "247wallst", "gurufocus",
    "investorsobserver", "valuewalk", "stocknews", "wallstreetzen",
    "smartkarma", "insidermonkey", "stocktwits", "wallstreetsurvivor",
    # crypto content mills (reputable crypto = The Block, Decrypt, CoinDesk, BTC Mag)
    "finbold", "cryptopotato", "bitcoinist", "newsbtc",
    "coinspeaker", "ambcrypto", "beincrypto", "cryptoslate", "dailyhodl",
    "coingape", "cryptonews", "coinpedia",
]

# Publisher names as a feed writes them, in words ("Global Times", "MSN
# Money"), matched as whole words of the publisher's name: as a substring "msn"
# would also be MSNBC, and the names above, written without spaces, never
# matched a name written with them. (Running the words together to compare
# would be worse: "Crypto News" in CoinDesk's feed title becomes "cryptonews".)
BLOCKED_PUBLISHER_NAMES = [
    "x", "twitter", "xai",
    "south china morning post", "scmp", "global times", "china daily",
    "peoples daily", "sina", "sohu", "cctv",
    "msn", "motley fool", "24 7 wall st", "simply wall st", "insider monkey",
    "daily hodl", "u today", "watcher guru",
]

# Opinion and commentary sections (not market news reporting), by the part of
# the address after the site's name. ("-op-ed." is how CNBC ends the address
# of an op-ed, which sits in its news sections: one was in the news on 29
# December 2026. With its full stop, so that "co-op-edges-higher" is not one.)
BLOCKED_PATH_PARTS = ["commentisfree", "/opinion/", "/opinion-", "/columnists/", "-op-ed.", "-op-ed/"]

# ----------------------------------------------------------------------------
# What to pull. Yahoo Finance tickers.
# ----------------------------------------------------------------------------
US_INDICES = [
    ("S&P 500", "^GSPC"),
    ("Nasdaq Composite", "^IXIC"),
    ("Dow Jones", "^DJI"),
    ("Russell 2000", "^RUT"),
]
EU_INDICES = [
    ("STOXX Europe 600", "^STOXX"),
    ("Euro STOXX 50", "^STOXX50E"),
    ("DAX (Germany)", "^GDAXI"),
    ("FTSE 100 (UK)", "^FTSE"),
    ("CAC 40 (France)", "^FCHI"),
]
FX = [
    ("EUR/USD", "EURUSD=X"),
    ("GBP/USD", "GBPUSD=X"),
    ("US Dollar Index (DXY)", "DX-Y.NYB"),
]
RATES = [  # Yahoo reports these as percentage yields
    ("US 10Y Treasury", "^TNX"),
    ("US 5Y Treasury", "^FVX"),
    ("US 30Y Treasury", "^TYX"),
]
COMMODITIES = [
    ("Gold", "GC=F"),
    ("Brent Crude", "BZ=F"),
    ("WTI Crude", "CL=F"),
]
# Asia-Pacific closes hours before Europe/US, so these are the freshest "what
# happened overnight" numbers in the morning US recap. (Index data only — the
# no-China-outlets policy is about news SOURCES, not market data.)
ASIA_INDICES = [
    ("Nikkei 225 (Japan)", "^N225"),
    ("Hang Seng (HK)", "^HSI"),
    ("KOSPI (Korea)", "^KS11"),
    ("TAIEX (Taiwan)", "^TWII"),
    ("ASX 200 (Australia)", "^AXJO"),
    ("Nifty 50 (India)", "^NSEI"),
]

NEWS_FEEDS = [
    # Major-media + finance feeds (reputable, non-blocked). Failures degrade gracefully.
    # Note: CNN's public RSS feeds are defunct (they serve years-old content), so
    # BBC and The Guardian are used as the major-media sources instead.
    "https://www.cnbc.com/id/20910258/device/rss/rss.html",    # CNBC Markets
    "https://www.cnbc.com/id/100003114/device/rss/rss.html",   # CNBC Top News
    "https://www.cnbc.com/id/10000664/device/rss/rss.html",    # CNBC Economy
    "https://www.cnbc.com/id/15839069/device/rss/rss.html",    # CNBC Investing
    # (Yahoo Finance's /news/rssindex feed was removed: it now returns 404. Its
    # per-ticker replacement syndicates Motley Fool / 24/7 Wall St. / Trefis, so
    # it cannot meet the no-content-farms policy.)
    "https://feeds.bbci.co.uk/news/business/rss.xml",          # BBC Business
    "https://feeds.bbci.co.uk/news/business/economy/rss.xml",  # BBC Economy
    "https://feeds.bbci.co.uk/news/business/companies/rss.xml",# BBC Companies
    "https://www.theguardian.com/uk/business/rss",             # Guardian Business
    "https://www.theguardian.com/business/economics/rss",      # Guardian Economics
    "https://rss.dw.com/rdf/rss-en-bus",                       # Deutsche Welle Business (Germany)
    "https://www.france24.com/en/business/rss",               # France24 Business (France)
    "https://www.cnbc.com/id/19794221/device/rss/rss.html",    # CNBC Europe
    "https://www.theguardian.com/business/eurozone/rss",       # Guardian Eurozone (ECB/euro)
    "https://www.euractiv.com/feed/",                          # Euractiv, now Rapporteur (EU policy; whole site)
    "https://www.ecb.europa.eu/rss/press.html",                # ECB official press (EU macro)
]

# A feed's home region — used to place a story that has no geographic keyword of
# its own (e.g. a BBC business story with no country named is almost always UK).
FEED_REGION = {
    "https://www.cnbc.com/id/20910258/device/rss/rss.html": "United States",
    "https://www.cnbc.com/id/100003114/device/rss/rss.html": "United States",
    "https://www.cnbc.com/id/10000664/device/rss/rss.html": "United States",
    "https://www.cnbc.com/id/15839069/device/rss/rss.html": "United States",
    "https://feeds.bbci.co.uk/news/business/rss.xml": "United Kingdom",
    "https://feeds.bbci.co.uk/news/business/economy/rss.xml": "United Kingdom",
    "https://feeds.bbci.co.uk/news/business/companies/rss.xml": "United Kingdom",
    "https://www.theguardian.com/uk/business/rss": "United Kingdom",
    "https://www.theguardian.com/business/economics/rss": "United Kingdom",
    "https://rss.dw.com/rdf/rss-en-bus": "Europe",
    "https://www.france24.com/en/business/rss": "Europe",
    "https://www.cnbc.com/id/19794221/device/rss/rss.html": "Europe",
    "https://www.theguardian.com/business/eurozone/rss": "Europe",
    "https://www.euractiv.com/feed/": "Europe",
    "https://www.ecb.europa.eu/rss/press.html": "Europe",
}

# Whole-site feeds: politics, health and defence are mixed in with the economy,
# so their stories must still carry a market keyword like any other feed.
# (The Euractiv feed now redirects to Rapporteur's all-topic feed; as a trusted
# desk it let ~80 of 100 items through, most of them EU politics.)
GENERAL_INTEREST_FEEDS = {
    "https://www.euractiv.com/feed/",
}

# EU business desks we trust enough to keep even without an explicit market
# keyword (they're business sections, so most content is relevant). Crime,
# lifestyle, promo and crypto are still filtered out.
TRUSTED_FEEDS = ({u for u, r in FEED_REGION.items() if r == "Europe"}
                 - GENERAL_INTEREST_FEEDS)

# Reputable crypto desks for the crypto news section.
CRYPTO_FEEDS = [
    "https://www.theblock.co/rss.xml",          # The Block
    "https://decrypt.co/feed",                  # Decrypt
    "https://bitcoinmagazine.com/feed",         # Bitcoin Magazine
    "https://www.coindesk.com/arc/outboundfeeds/rss/",  # CoinDesk
    "https://cointelegraph.com/rss",            # Cointelegraph
]

# A crypto headline is kept only if it is about crypto at all AND falls in one
# of the story types below (on-chain moves, institutional flows, regulation,
# protocol upgrades, security incidents). Price action is left to the numbers
# table; unrelated VC rounds, listicles and courtroom drama are dropped.
#
# CRYPTO_ASSET_TERMS also keeps crypto OUT of the general news (see
# _is_market_news), so it must stay narrow. CRYPTO_DESK_TERMS is the wider
# "is this crypto?" test used only on the crypto desks' own feeds, which also
# carry AI and general tech stories.
CRYPTO_ASSET_TERMS = [
    "bitcoin", "btc", "ether", "ethereum", "crypto", "solana", "stablecoin",
    "digital asset", "ibit", "gbtc", "fbtc",
]
CRYPTO_DESK_TERMS = CRYPTO_ASSET_TERMS + [
    "bitcoins", "eth", "stablecoins", "cryptocurrency", "cryptocurrencies",
    "digital assets", "defi", "token", "tokens", "tokenized", "tokenization",
    "blockchain", "onchain", "on-chain", "xrp", "ripple", "zcash", "cardano",
    "dogecoin", "coinbase", "binance", "kraken", "tether", "usdt", "usdc",
    "miner", "miners", "mining", "wallet", "wallets", "satoshi", "altcoin",
    "altcoins", "staking",
]
CRYPTO_FLOW_TERMS = [
    "etf", "etfs", "inflow", "inflows", "outflow", "outflows", "institution",
    "institutional", "treasury", "accumulate", "accumulated", "accumulation",
    "holdings", "buys", "bought", "purchase", "purchased", "acquire", "acquired",
    "adds", "added", "aum", "reserve", "reserves", "stake", "allocation",
    "net flows", "spot etf", "fund", "blackrock", "fidelity", "grayscale",
    "franklin templeton", "saylor", "microstrategy",
]
# Individual large moves and holder behaviour, as reported by the desks.
CRYPTO_ONCHAIN_TERMS = [
    "whale", "whales", "dormant", "dormancy", "satoshi-era", "onchain",
    "on-chain", "exchange reserves", "exchange balances", "exchange inflows",
    "exchange outflows", "long-term holders", "short-term holders", "mvrv",
    "sopr",
]
# Regulators, lawmakers and tax. ("sec"/"cftc" alone are enough on a crypto
# desk: see CRYPTO_REGULATORS.)
CRYPTO_REG_TERMS = [
    "sec", "cftc", "occ", "irs", "fca", "esma", "mica", "regulator",
    "regulators", "regulation", "regulations", "regulatory", "regulating",
    "regulate", "regulates", "rule", "rules", "rulemaking", "bill", "law",
    "laws", "lawmakers", "legislation", "senate", "congress", "parliament",
    "us treasury", "treasury department", "oversight", "license", "licence",
    "licensing", "framework", "ban", "bans", "banned", "tax", "taxes",
    "taxing", "taxation", "sanctions", "genius act",
    "clarity act", "executive order", "central bank", "cbdc",
]
CRYPTO_REGULATORS = ["sec", "cftc"]
# Changes to the chains themselves.
CRYPTO_PROTOCOL_TERMS = [
    "upgrade", "upgrades", "hard fork", "soft fork", "fork", "mainnet",
    "testnet", "proposal", "proposals", "eip", "bip", "roadmap", "consensus",
    "validator", "validators", "developers", "devs", "ethereum foundation",
    "rollup", "rollups", "halving", "hashrate", "difficulty",
]
# Hacks, exploits and thefts.
CRYPTO_SECURITY_TERMS = [
    "hack", "hacks", "hacked", "hacker", "hackers", "exploit", "exploits",
    "exploited", "breach", "breached", "stolen", "theft", "thefts", "heist",
    "drain", "drains", "drained", "attacker", "attackers", "phishing",
    "vulnerability", "vulnerabilities",
]
# Courtroom and enforcement drama — dropped. (Hacks and breaches used to be
# dropped here too; they now have their own story type.)
CRYPTO_EXCLUDE = [
    "sue", "sues", "sued", "lawsuit", "lawsuits", "charged", "charges", "fraud",
    "indict", "indicted", "settlement", "court", "judge", "scam", "ponzi",
    "probe", "investigation", "sentenced",
]
# Recurring formats that carry no single story (substring match).
CRYPTO_JUNK_PATTERNS = [
    "live updates", "morning minute", "here’s what happened",
    "here's what happened", "the year in", "top 10", "best-performing",
    "price prediction", "price analysis", "how to ", "podcast",
]
# Interview and show pages on the desks' sites (matched in the link).
CRYPTO_JUNK_LINK_PARTS = ["/videos/", "/video/", "/podcasts/", "/podcast/"]
# Story types in the order the email shows them, with a cap each so one busy
# type cannot crowd out the rest. A headline that fits several types is filed
# under the first match in CRYPTO_KIND_TEST_ORDER.
CRYPTO_KINDS = ["On-chain moves", "Institutional flows", "Regulation & policy",
                "Protocol & upgrades", "Security"]
CRYPTO_KIND_CAPS = {"On-chain moves": 3, "Institutional flows": 4,
                    "Regulation & policy": 4, "Protocol & upgrades": 3,
                    "Security": 3}
CRYPTO_KIND_TEST_ORDER = ["Security", "Regulation & policy", "On-chain moves",
                          "Institutional flows", "Protocol & upgrades"]

# ----------------------------------------------------------------------------
# Crypto prices and on-chain data (BTC and ETH). Everything here is optional:
# a source that fails is left out and the recap is sent without it. Turn the
# whole block off with CRYPTO_MARKET=0.
# ----------------------------------------------------------------------------
CRYPTO_MARKET = os.environ.get("CRYPTO_MARKET", "1").strip() != "0"
# (display name, Yahoo ticker, decimals shown)
CRYPTO_QUOTES = [
    ("Bitcoin", "BTC-USD", 2),
    ("Ether", "ETH-USD", 2),
    ("ETH/BTC", "ETH-BTC", 4),
]
# Coin Metrics community API (no key): daily exchange flows, exchange balance,
# MVRV, and stablecoin supply. A day's figures appear a couple of hours after
# 00:00 UTC and are marked preliminary.
COINMETRICS_URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
ONCHAIN_ASSETS = [("btc", "BTC"), ("eth", "ETH")]
ONCHAIN_METRICS = ["FlowInExNtv", "FlowOutExNtv", "SplyExNtv", "CapMVRVCur"]
STABLECOIN_ASSETS = ["usdt", "usdc"]
# On-chain figures older than this many days are not shown as current.
ONCHAIN_MAX_AGE_DAYS = 4
# Crypto Fear & Greed index (alternative.me, no key). One reading a day; one
# older than this many days is not shown as current.
FNG_URL = "https://api.alternative.me/fng/"
FNG_MAX_AGE_DAYS = 1
# US data-release calendar (St. Louis Fed). Needs FRED_API_KEY in the
# environment / .env; without it the "Coming up" list is simply left out.
FRED_DATES_URL = "https://api.stlouisfed.org/fred/releases/dates"
CALENDAR_DAYS = 7
# (the FRED release's name in lower case, label shown). The name has to match
# whole. As a part of the name, "gross domestic product" also took "Debt to
# Gross Domestic Product Ratios" for GDP, and "consumer price index" took
# "Consumer Price Index Excluding Energy Commodities" for CPI. The names are
# those of releases 10, 50, 53, 54, 46, 9 and 101 on
# fred.stlouisfed.org/releases, read on 29 December 2026.
CALENDAR_RELEASES = [
    ("consumer price index", "CPI"),
    ("employment situation", "Jobs report"),
    ("gross domestic product", "GDP"),
    ("personal income and outlays", "PCE inflation"),
    ("producer price index", "PPI"),
    ("advance monthly sales for retail and food services", "Retail sales"),
    ("fomc press release", "FOMC"),
]

# ----------------------------------------------------------------------------
# Encryption watch. A short section that answers one question each day: has an
# agency said WHICH algorithms are affected, or has anyone published an actual
# attack on the public-key cryptography in everyday use (the elliptic curves
# behind TLS and Bitcoin/Ethereum signatures, RSA, or the lattice schemes meant
# to replace them)? Price action and commentary about the scare are left out.
# Turn it off with ENCRYPTION_WATCH=0 (env / Actions variable) once it is moot.
# ----------------------------------------------------------------------------
ENCRYPTION_WATCH = os.environ.get("ENCRYPTION_WATCH", "1").strip() != "0"
WATCH_MAX_AGE_HOURS = 72

# Primary sources: the agencies whose statements are the thing being waited for.
WATCH_OFFICIAL_FEEDS = {
    # ContentType=2 is "Press Releases & Statements" (ContentType=1 is the
    # stale "News & Highlights" feed, which does not carry advisories).
    "https://www.nsa.gov/DesktopModules/ArticleCS/RSS.ashx?ContentType=2&Site=1282&max=20": "NSA",
    "https://www.cisa.gov/news.xml": "CISA",
    "https://www.nist.gov/news-events/news/rss.xml": "NIST",
    "https://www.ncsc.gov.uk/api/1/services/v1/all-rss-feed.xml": "NCSC (UK)",
}
# Specialist security desks and working cryptographers (reporting/analysis, not
# market commentary). Same source policy as everywhere else.
WATCH_EXPERT_FEEDS = {
    "https://therecord.media/feed": "The Record",
    "https://arstechnica.com/security/feed/": "Ars Technica",
    "https://cyberscoop.com/feed/": "CyberScoop",
    "https://www.nextgov.com/rss/cybersecurity/": "Nextgov/FCW",
    "https://www.securityweek.com/feed/": "SecurityWeek",
    "https://www.schneier.com/feed/atom/": "Schneier on Security",
    "https://words.filippo.io/rss/": "Filippo Valsorda",
    "https://blog.cryptographyengineering.com/feed/": "Matthew Green",
    "https://blog.cloudflare.com/rss/": "Cloudflare",
}

# Unambiguous on their own (substring match, so "cryptograph" covers
# cryptography / cryptographic / cryptographer).
WATCH_CORE_SUBSTRINGS = [
    "post-quantum", "post quantum", "postquantum", "quantum-resistant",
    "quantum resistant", "quantum-safe", "quantum safe", "quantum-proof",
    "cryptograph", "cryptanaly",
]
WATCH_CORE_WORDS = ["pqc", "cnsa", "nsa advisory"]
# The public-key primitives in question (whole-word match).
WATCH_PRIMITIVE_TERMS = [
    "elliptic curve", "elliptic curves", "elliptic-curve", "ecdsa", "ecdh",
    "secp256k1", "p-256", "p256", "p-384", "x25519", "curve25519", "ed25519",
    "rsa", "diffie-hellman", "ml-kem", "ml-dsa", "kyber", "dilithium",
    "lattice", "lattices", "lattice-based",
]
# "encryption" and "quantum" are too broad alone ("encrypted vaults hacked",
# "quantum sensor"): each needs one of these beside it.
WATCH_ENCRYPTION_CONTEXT = [
    "threat", "threats", "warning", "warnings", "warn", "warns", "attack",
    "attacks", "break", "breaks", "broken", "breaking", "crack", "cracks",
    "cracked", "weakness", "weaknesses", "flaw", "flaws", "risk", "upgrade",
    "upgrades", "standard", "standards", "algorithm", "algorithms", "quantum",
    "nsa", "research", "paper", "breakthrough", "discovery", "discoveries",
    "findings",
]
WATCH_QUANTUM_CONTEXT = [
    "bitcoin", "btc", "ethereum", "crypto", "encryption", "signature",
    "signatures", "wallet", "wallets", "keys", "nsa",
]

# Trigger A: an agency NAMES / confirms something (as opposed to "urges").
WATCH_AGENCY_TERMS = [
    "nsa", "national security agency", "cisa", "nist", "ncsc", "gchq",
    "cyber agency", "cyber agencies", "security agency", "security agencies",
    "spy agency", "white house", "us government", "u.s. government",
    "uk government",
]
WATCH_NAMING_TERMS = [
    "names", "named", "naming", "identifies", "identified", "confirms",
    "confirmed", "discloses", "disclosed", "reveals", "revealed", "details",
    "detailed", "publishes", "published", "declassifies", "declassified",
    "specifies", "lists", "deprecates", "deprecated", "withdraws",
    "withdrawn", "disallows", "retires", "bans",
]
# Trigger B: an attack on a named primitive.
WATCH_ATTACK_TERMS = [
    "attack", "attacks", "break", "breaks", "broke", "broken", "breaking",
    "crack", "cracks", "cracked", "cracking", "cryptanalysis", "vulnerable",
    "vulnerability", "weakness", "weaknesses", "flaw", "flaws", "exploit",
    "factors", "factored", "defeats", "defeated",
]

# Crypto desks: keep only stories about the FIX (protocol upgrades, new
# signature schemes, migration proposals), never the price reaction.
WATCH_FIX_TERMS = [
    "signature", "signatures", "upgrade", "upgrades", "soft fork", "hard fork",
    "fork", "migration", "migrate", "migrates", "proposal", "proposals",
    "propose", "proposes", "proposed", "bip", "bip-360", "bip-361", "fix",
    "roadmap",
]
WATCH_PRICE_TERMS = [
    "plunge", "plunges", "plummets", "sinks", "sink", "falls", "fall",
    "drops", "drop", "crash", "crashes", "tumbles", "slumps", "slides",
    "dives", "rallies", "rally", "jumps", "jump", "surges", "soars", "price",
    "prices", "liquidations", "lowest", "stocks", "etf", "etfs",
]
# Per-kind caps so a noisy day cannot bury the two or three lines that matter.
WATCH_CAPS = {"official": 5, "expert": 5, "fix": 3, "news": 3}
WATCH_KIND_ORDER = ["official", "expert", "fix", "news"]

# A headline is kept only if it mentions one of these (filters out lifestyle/junk).
MARKET_KEYWORDS = [
    "stock", "stocks", "share", "shares", "market", "markets", "wall street",
    "dow", "nasdaq", "s&p", "ftse", "dax", "cac", "nikkei", "index", "indexes",
    "equity", "equities", "bond", "bonds", "yield", "yields", "treasury",
    "treasuries", "rate", "rates", "fed", "federal reserve", "ecb", "boe",
    "central bank", "interest", "inflation", "cpi", "ppi", "gdp", "jobs",
    "payrolls", "unemployment", "earnings", "profit", "profits", "revenue",
    "guidance", "ipo", "merger", "buyout", "takeover", "oil", "crude", "brent",
    "opec", "gold", "commodity", "commodities", "dollar", "euro", "currency",
    "forex", "recession", "tariff", "tariffs", "trade war", "sanctions",
    "economy", "economic", "growth", "debt", "deficit", "bank", "banks",
    "banking", "investor", "investors", "selloff", "rally", "rout", "surge",
    "slump", "plunge", "soar", "soars", "dividend",
    # broader business/econ/policy terms (helps catch EU + macro coverage)
    "eurozone", "euro area", "antitrust", "regulator", "regulators",
    "regulation", "exports", "imports", "trade deal", "trade pact", "subsidy",
    "state aid", "bailout", "borrowing", "fiscal", "budget", "stimulus",
    "layoffs", "job cuts", "factory", "manufacturing", "output", "demand",
]

# Story types that are NOT market news even if a market word appears (crime,
# accidents, disasters, lifestyle). Dropped before the keyword check.
NOISE_PATTERNS = [
    "killed", "death", "dead", "dies in", "car crash", "plane crash", "fatal",
    "injured", "murder", "manslaughter", "shooting", "stabbing", "arrested",
    "assault", "rape", "abuse", "missing", "rescue", "wildfire", "earthquake",
    "flood", "hurricane", "heatwave", "weather", "football", "soccer", "match",
    "celebrity", "royal family", "wedding", "recipe", "holiday tips",
    "tennis", "golf", "olympic", "nadal", "prize money", "pope", "migrants",
    # pure military/geopolitics (not markets)
    "airspace", "scrambles", "missile", "troops", "invasion", "shelling",
    "massive strike", "warplane", "air strike", "airstrike", "media in turmoil",
]

# Promotional / listicle / SEO patterns to drop (not real market news).
JUNK_PATTERNS = [
    "stocks to buy", "stock to buy", "to buy now", "to buy for", "should you buy",
    "ultra-high dividend", "high dividend", "dividend stocks", "income investors",
    "best stock", "top stock", "is it too late", "here's why you should",
    "motley", "could make you", "millionaire", "price target", "analysts say",
    "reasons to", "things to know", "stocks to watch", "is a buy", "buy rating",
    "advocacy lab", "sponsored", "advertorial", "[promoted", "[partner",
    # Yahoo/aggregator auto-generated "Is X Stock Underperforming the S&P 500?"
    # SEO templates — technically name an index but carry no market news.
    "underperforming the", "outperforming the", "a good stock to own",
    "worth buying", "worth watching", "what to know before",
]

# Market-wrap / live-blog patterns to surface FIRST (these explain the day).
WRAP_PATTERNS = [
    "stock market today", "stocks close", "stocks end", "markets close",
    "market wrap", "wall street", "as it happened", "markets live", "live:",
    "dow closes", "s&p closes", "nasdaq closes", "closing bell", "market recap",
    "stocks rise", "stocks fall", "stocks slip", "stocks jump",
]

# ----------------------------------------------------------------------------
# Headline ranking. Instead of "market-wrap first, then newest", each kept
# headline gets an importance score so the stories that actually move markets
# (central-bank decisions, macro data, mega-cap news) rise to the top and the
# generic filler sinks — regardless of which feed it came from.
# ----------------------------------------------------------------------------
# Highest-impact: monetary policy, macro data releases, big directional moves.
HIGH_IMPACT_TERMS = [
    "federal reserve", "fed", "fomc", "powell", "ecb", "lagarde", "boj",
    "bank of england", "boe", "central bank", "rate cut", "rate hike",
    "rate decision", "rate rise", "interest rate", "interest rates", "basis points",
    "cpi", "inflation", "deflation", "ppi", "jobs report", "payrolls", "nonfarm",
    "unemployment", "gdp", "recession", "tariff", "tariffs", "trade war",
    "sanctions", "downgrade", "default", "debt ceiling", "crisis", "selloff",
    "sell-off", "plunge", "crash", "rout", "slump", "record high", "all-time high",
    "record low", "surge", "soar", "soars", "rally", "yields",
]
# Company- / sector-level news that's usually material.
MED_IMPACT_TERMS = [
    "earnings", "profit warning", "profit", "revenue", "guidance", "forecast",
    "merger", "acquisition", "takeover", "buyout", "ipo", "layoffs", "job cuts",
    "antitrust", "regulator", "lawsuit", "results", "buyback", "outlook",
    "upgrade", "downgrades", "bankruptcy", "restructuring", "stake",
]
# Market-moving heavyweights: a headline naming one is likely to matter.
BIGCAP_TERMS = [
    "nvidia", "apple", "microsoft", "amazon", "alphabet", "google", "meta",
    "tesla", "broadcom", "jpmorgan", "goldman", "berkshire", "asml", "tsmc",
    "samsung", "aramco", "novo nordisk", "lvmh",
]

# How far back a headline can be (hours) to count as "overnight / recent".
NEWS_MAX_AGE_HOURS = 60


def _domain_pattern(domains):
    """One regex matching any of `domains` on a hostname boundary: the domain
    may be preceded by start/'/'/'.'/space (so subdomains match) but not by a
    letter, digit or hyphen, and must not continue into a longer hostname."""
    alts = "|".join(re.escape(d) for d in sorted(domains, key=len, reverse=True))
    return re.compile(r"(?<![a-z0-9-])(?:" + alts + r")(?![a-z0-9-])(?!\.[a-z0-9])")


_BLOCKED_DOMAIN_RE = _domain_pattern(BLOCKED_DOMAINS)


def _blocked_host(host: str) -> bool:
    """A site's name (lower case) is a blocked source's."""
    host = host.strip(".")
    return (any(b in host for b in BLOCKED_SOURCE_SUBSTRINGS)
            or bool(_BLOCKED_DOMAIN_RE.search(host))
            or any(host.endswith(end) for end in BLOCKED_HOST_ENDINGS))


def _hosts_in_link(link: str):
    """The site a link is on, and any site it only wraps: the target of a
    redirect ("...?url=https://x.com/..."), an archived copy
    ("web.archive.org/web/2026/https://www.globaltimes.cn/...") or an AMP copy
    ("google.com/amp/s/www.scmp.com/..."). Reading the first name alone let a
    blocked site through inside the rest of the link. Raises ValueError for an
    address that cannot be read."""
    from urllib.parse import unquote, urlsplit
    parts = urlsplit(link)
    hosts = [parts.hostname or ""]
    rest = unquote(unquote(link[len(parts.scheme) + 3 + len(parts.netloc):]))
    # a whole address inside the address ...
    hosts += re.findall(r"https?://([a-z0-9.-]+)", rest)
    # ... and Google's AMP form, which leaves the "https://" out
    hosts += re.findall(r"/amp/(?:s/)?([a-z0-9-]+(?:\.[a-z0-9-]+)+)(?=/|$)", parts.path)
    return hosts


def _blocked(text: str) -> bool:
    """True when `text`, a story's link or its publisher's name, is a blocked source.

    In a link the publishers are looked for in the names of the sites it leads
    to, and the opinion sections in what follows the first. The words of a
    headline end up in a link ("cnbc.com/2026/12/01/china-caixin-pmi-beats-
    forecasts.html"), and a story that names a blocked outlet is not a story
    from it."""
    t = (text or "").lower()
    if "://" in t:
        from urllib.parse import urlsplit
        try:
            hosts, path = _hosts_in_link(t), urlsplit(t).path
        except ValueError:                  # not an address anyone could open
            return True
        return any(_blocked_host(h) for h in hosts) or any(b in path for b in BLOCKED_PATH_PARTS)
    # A publisher's name as a feed gives it: "South China Morning Post",
    # "The Motley Fool", "People's Daily", "MSN".
    words = " " + " ".join(re.findall(r"[a-z0-9]+", t.replace("'", "").replace("’", ""))) + " "
    if any(f" {name} " in words for name in BLOCKED_PUBLISHER_NAMES):
        return True
    if any(b in t for b in BLOCKED_SOURCE_SUBSTRINGS + BLOCKED_PATH_PARTS):
        return True
    return bool(_BLOCKED_DOMAIN_RE.search(t)) or any(
        word.strip(".,;:()").endswith(end) for word in t.split() for end in BLOCKED_HOST_ENDINGS)


# ----------------------------------------------------------------------------
# Market data
# ----------------------------------------------------------------------------
def _daily_closes(series):
    """[(date, close), ...] oldest first from a column of daily closes, rows
    without a figure dropped. The date is the bar's own, in its market's zone."""
    return [(idx.date(), float(v)) for idx, v in series.dropna().items()]


def fetch_bars(ticker: str, retries: int = 3):
    """One ticker's daily closes of the last week, [(date, close), ...] oldest
    first, or [] when nothing came back. Retries a few times because Yahoo
    occasionally returns empty/ratelimited."""
    import time as _time
    try:
        import yfinance as yf
    except Exception as e:  # noqa: BLE001
        print(f"  ! yfinance import failed: {e}", file=sys.stderr)
        return []
    for attempt in range(1, retries + 1):
        try:
            hist = yf.Ticker(ticker).history(period="7d", interval="1d")
            bars = _daily_closes(hist["Close"])
            if bars:
                return bars
            # empty result -> retry
        except Exception as e:  # noqa: BLE001
            if attempt == retries:
                print(f"  ! {ticker}: {e}", file=sys.stderr)
        _time.sleep(1.5 * attempt)
    return []


def fetch_bars_batch(tickers):
    """Fetch every ticker in ONE Yahoo request (fast, fewer rate-limit hits).
    Returns {ticker: [(date, close), ...]}, oldest first, for those that came
    back; anything missing is left out so the caller can ask for it alone."""
    out = {}
    tickers = list(dict.fromkeys(tickers))  # de-dup, keep order
    if not tickers:
        return out
    try:
        import yfinance as yf
    except Exception as e:  # noqa: BLE001
        print(f"  ! yfinance import failed: {e}", file=sys.stderr)
        return out
    try:
        df = yf.download(tickers, period="7d", interval="1d", group_by="ticker",
                         progress=False, threads=True, auto_adjust=False)
    except Exception as e:  # noqa: BLE001
        print(f"  ! batch download failed: {e}", file=sys.stderr)
        return out
    for tk in tickers:
        try:
            # Multi-ticker download is column-multiindexed by ticker; a single
            # ticker comes back flat.
            bars = _daily_closes(df[tk]["Close"] if len(tickers) > 1 else df["Close"])
            if bars:
                out[tk] = bars
        except Exception:  # noqa: BLE001
            pass  # missing -> the caller asks for this ticker alone
    return out


def fetch_all_bars(tickers):
    """Daily closes for every ticker: the one batch request, then a slower
    request of its own for each ticker the batch missed ([] if that fails too)."""
    cache = fetch_bars_batch(tickers)
    for tk in dict.fromkeys(tickers):
        if not cache.get(tk):
            cache[tk] = fetch_bars(tk)
    return cache


def pick_bar(bars, day=None):
    """(last, prev, asof) from daily closes [(date, close), ...] oldest first:
    the newest bar, or with `day` the newest one dated on or before that day,
    and the close before it. (None, None, None) when there is none."""
    bars = [(d, c) for d, c in bars or [] if c is not None and (day is None or d <= day)]
    if not bars:
        return None, None, None
    asof, last = bars[-1]
    return last, (bars[-2][1] if len(bars) >= 2 else None), asof


# ----------------------------------------------------------------------------
# What a price is: today's close, a price still moving, or an older close
# ----------------------------------------------------------------------------
# Yahoo's newest daily bar is the latest PRICE. It is a close only once the
# market has shut: while the market trades the bar keeps moving, and on a market
# holiday the newest bar is an earlier day's. Up to December 2026 both were
# printed under headings that said "close" (two runs a minute apart gave two
# Hang Seng "closes", and a Monday recap showed the FTSE of the Thursday before
# as that day's). So each row is checked against its own market's clock, and the
# email marks the cases that are not a close of the market's latest session. No
# holiday calendar is needed for this: the date on the bar says it.
#
# (time zone, end of the session in local time). Checked on 29 December 2026
# against the session Yahoo reports for each ticker and against its 5-minute
# bars of the week before:
#   - Hong Kong and Sydney end with a closing auction (16:10, 16:12), which is
#     where Yahoo's own session ends;
#   - Yahoo's bars for the KOSPI stop at 15:00 although Seoul trades to 15:30;
#     the later time is used;
#   - the two STOXX indices are computed until 18:00 in Frankfurt, but Yahoo's
#     session for them ends at 17:30, like the DAX's, and that is the time
#     here (the allowance below covers what follows).
# A ticker that is not listed is treated as having no close to wait for (FX
# and futures trade around the clock on weekdays). Early closes (half-days)
# are not known here.
#
# CLOSE_GRACE_MINUTES is how long after that time a row still reads "just
# closed, may not be final". At the bell the daily bar holds the last traded
# value; the official close replaces it later, and Yahoo shows most indices 15
# to 20 minutes late. What was seen (the first allowance here was 30 minutes,
# which an independent review showed to be too short):
#   - 3 December 2026, 15 minutes after the European bells: the figures a run
#     of this bot printed for the DAX, the CAC 40, the FTSE 100 and both STOXX
#     indices all differ from that day's closes;
#   - 28 December: Yahoo's own time on the final figure was 30 minutes after
#     the bell for the DAX and the STOXX 600, 35 for the CAC 40, 37 for the
#     S&P 500 and 76 for the Nasdaq Composite;
#   - 29 December, Hong Kong: the final figure reached the daily bar 15 to 17
#     minutes after the end of the auction.
# 90 minutes is longer than each of these. It is an allowance: the script
# cannot see the moment a figure becomes final.
MARKET_CLOSE = {
    "^GSPC": ("America/New_York", (16, 0)), "^IXIC": ("America/New_York", (16, 0)),
    "^DJI": ("America/New_York", (16, 0)), "^RUT": ("America/New_York", (16, 0)),
    # Cboe's Treasury-yield indices stop at 3 p.m. New York time.
    "^TNX": ("America/New_York", (15, 0)), "^FVX": ("America/New_York", (15, 0)),
    "^TYX": ("America/New_York", (15, 0)),
    "^STOXX": ("Europe/Berlin", (17, 30)), "^STOXX50E": ("Europe/Berlin", (17, 30)),
    "^GDAXI": ("Europe/Berlin", (17, 30)), "^FCHI": ("Europe/Paris", (17, 30)),
    "^FTSE": ("Europe/London", (16, 30)),
    "^N225": ("Asia/Tokyo", (15, 30)), "^HSI": ("Asia/Hong_Kong", (16, 10)),
    "^KS11": ("Asia/Seoul", (15, 30)), "^TWII": ("Asia/Taipei", (13, 30)),
    "^AXJO": ("Australia/Sydney", (16, 12)), "^NSEI": ("Asia/Kolkata", (15, 30)),
}
CLOSE_GRACE_MINUTES = 90


def bar_status(ticker, asof, now):
    """What the newest daily bar of `ticker`, dated `asof`, is at the moment
    `now` (timezone-aware):

      "close"   the session it belongs to has ended, and the market has not had
                a later one: a close
      "live"    the market is in today's session: the price is still moving
      "settling" today's session ended less than CLOSE_GRACE_MINUTES ago: the
                bar may not hold the final figure yet ("just closed")
      "old"     the market has had a later weekday session than this bar (a
                holiday there, or data that did not arrive): an earlier close
      "latest"  an instrument with no daily close to wait for
      None      there is no bar, or this machine has no time-zone data
    """
    if asof is None:
        return None
    hours = MARKET_CLOSE.get(ticker)
    if hours is None:
        return "latest"
    zone, (hh, mm) = hours
    try:
        from zoneinfo import ZoneInfo
        local = now.astimezone(ZoneInfo(zone))
    except Exception:  # noqa: BLE001 — no tz database (bare Windows): say nothing rather than guess
        return None
    bell = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
    ended_today = local >= bell + dt.timedelta(minutes=CLOSE_GRACE_MINUTES)
    if asof == local.date() and not ended_today:
        return "live" if local < bell else "settling"
    # the last weekday on which this market can have finished a session by now
    expected = local.date() if ended_today else local.date() - dt.timedelta(days=1)
    while expected.weekday() >= 5:
        expected -= dt.timedelta(days=1)
    return "close" if asof >= expected else "old"


# ----------------------------------------------------------------------------
# The recap's day
# ----------------------------------------------------------------------------
# A recap is about one day: the day in its date line. bar_status() says whether
# a bar is a close; it does not say of WHICH day. Printing every market's
# newest bar put other days' figures under that date: a US recap sent the next
# morning (it may go out up to 10 hours late) listed Tuesday's Asian closes as
# Monday's top gainers, the Europe recap on a US holiday showed the previous
# day's US closes under "US (close)", and in summer the newest FX bar at
# 23:30 UTC is already the next day's, half an hour old (Yahoo dates FX bars by
# London's calendar day).
#
# So each row takes the newest bar dated ON OR BEFORE the recap's day. A bar of
# that day is a close, or a price still moving, by its market's clock. A bar of
# an earlier day means the market had no session on the recap's day (a holiday
# there) or its figure did not arrive: the row is marked with its own day and
# is left out of the day's movers.
def recap_day(session, cache, now):
    """The day a recap made at `now` is about: the day of the slot it belongs
    to, or a later day when the session's home markets already have a bar of
    one (a run by hand while the next session is under way)."""
    home = EU_INDICES if session == "europe" else US_INDICES
    days = [cache[t][-1][0] for _, t in home if cache.get(t)]
    return max([slot_of_a_send(session, now).date()] + days)


def row_status(ticker, asof, now, day):
    """What the bar dated `asof`, chosen for a recap about `day`, is:

      "old"      a bar of an earlier day than the recap's, for any instrument
      "close", "live", "settling", "latest", None
                 a bar of the recap's day, as bar_status() reads it; a market
                 that has traded since (a recap sent late) has a close of
                 that day all the same
    """
    if asof is None:
        return None
    if asof < day:
        return "old"
    status = bar_status(ticker, asof, now)
    return "close" if status == "old" else status


def row_mark(r):
    """The words that go next to a row that is not a close of the recap's day:
    "still trading", "just closed" (its figure may not be final yet), or the
    day its close is from. "" otherwise. Short, because in winter every
    European row of an on-time Europe recap carries one; the line under the
    tables says what they mean."""
    status = r.get("status")
    if status == "live":
        return "still trading"
    if status == "settling":
        return "just closed"
    if status == "old" and r.get("asof"):
        return f"close of {r['asof'].strftime('%a %d %b')}"
    return ""


def heading_for(base, rows):
    """`base (close)` when every row is a close of the recap's day, which is
    the usual case; plain `base` when a row is marked, so that the heading does
    not say what a row beside it takes back."""
    statuses = {r.get("status") for r in rows if r.get("last") is not None}
    return f"{base} (close)" if statuses == {"close"} else base


def collect(group, cache, now=None, day=None):
    """Rows for a group from `cache`, {ticker: [(date, close), ...]} as
    fetch_all_bars() returns it. With `day`, the recap's day, each row is the
    newest bar on or before that day and says what it is for that day (see
    row_status); without it, the newest bar read against its market's clock."""
    now = now or _utcnow()
    rows = []
    for name, ticker in group:
        last, prev, asof = pick_bar((cache or {}).get(ticker), day)
        if last is None:
            status = None
        elif day is None:
            status = bar_status(ticker, asof, now)
        else:
            status = row_status(ticker, asof, now, day)
        rows.append({"name": name, "ticker": ticker, "last": last, "prev": prev,
                     "asof": asof, "status": status})
    return rows


def pct_change(last, prev):
    if last is None or prev in (None, 0):
        return None
    return (last - prev) / prev * 100.0


def bps_change(last, prev):
    if last is None or prev is None:
        return None
    return (last - prev) * 100.0  # yields are in percentage points


# ----------------------------------------------------------------------------
# Headlines
# ----------------------------------------------------------------------------
# Stories matching these are GLOBAL (cross-border drivers) regardless of nation.
# All region / company keywords below are matched as WHOLE WORDS (see
# _word_hit), so list plurals and adjectives explicitly. Substring matching
# misfiled a lot: "us " hit "serious ", " us" hit " users", "dow" hit "down",
# "uk" hit "Ukraine", "gold" hit "Goldman", "oil" hit "turmoil", "intel" hit
# "intelligence", "kia" hit "Nokia".
GLOBAL_KEYWORDS = [
    "oil", "oilfield", "oilfields", "crude", "brent", "wti", "opec", "gold",
    "commodity", "commodities", "global", "globally", "worldwide",
    # "world" alone is too loose ("a disappearing world", "the world's greatest
    # investor"); only the cross-border phrases count.
    "world economy", "world trade", "world bank", "world markets",
    "world stocks", "world shares", "bitcoin", "crypto",
    "bond market", "bond markets", "supply chain", "supply chains",
]

# Per-region keyword sets. A story is filed under a region if it matches that
# region's words and isn't global / multi-region. ("US" itself is matched
# case-sensitively by _US_RE, so the pronoun "us" does not count.)
REGION_KEYWORDS = {
    "United States": ["wall street", "america", "american", "americans",
                       "fed", "federal reserve", "dow", "nasdaq", "s&p",
                       "treasury", "treasuries", "washington", "new york",
                       "trump", "powell", "white house", "sec"],
    "United Kingdom": ["uk", "u.k.", "britain", "british", "briton", "britons",
                        "ftse", "bank of england",
                        "boe", "sterling", "pound", "pounds", "brexit", "starmer",
                        "miliband", "london", "gilt", "gilts"],
    "Europe": ["eu", "euro", "euros", "europe", "european", "europeans",
               "eurozone", "ecb", "dax",
               "cac", "stoxx", "germany", "german", "germans", "france", "french",
               "spain", "spanish", "italy", "italian", "brussels", "bund", "bunds"],
    "Japan & Korea": ["japan", "japanese", "tokyo", "nikkei", "yen", "boj",
                       "korea", "korean", "south korea", "seoul", "kospi"],
    "Australia": ["australia", "australian", "asx", "sydney"],
    # These three had no bucket, so a story about them was filed under the home
    # region of whichever feed carried it (a BBC story on China's exports came
    # out under "United Kingdom"). Words of theirs that are also ordinary words
    # or other names are in REGION_PATTERNS below, not here.
    "China, Taiwan & India": ["chinese", "beijing", "shanghai", "shenzhen",
                              "hong kong", "renminbi", "pboc", "hang seng",
                              "taiwan", "taiwanese", "taipei", "taiex",
                              "india", "mumbai", "new delhi", "nifty 50",
                              "nse nifty", "sensex", "reserve bank of india"],
    "Middle East": ["iran", "iranian", "israel", "israeli", "saudi", "gulf",
                    "hormuz", "tehran", "opec+"],
}

# "US" / "U.S." / "USA" as written in headlines — uppercase only.
_US_RE = re.compile(r"(?<![A-Za-z])(?:USA|U\.S\.A\.|U\.S\.|US)(?![A-Za-z])")

# Region words that are also ordinary words or other names, matched on the
# headline AS WRITTEN, each in the one reading that is meant. As plain lower-
# case keywords they filed "Royal Stafford china firm collapses", "Zoom boss
# Eric Yuan ...", "Indian tribes win Supreme Court ruling", "Pakistani rupee
# hits record low", "A nifty trick to cut your tax bill" and "Burger King owner
# RBI ..." (Restaurant Brands; "rbi" and a bare "nifty" are no longer keywords)
# under China, Taiwan & India.
REGION_PATTERNS = {
    "China, Taiwan & India": [
        # the country, written with a capital: not a china shop or a china firm
        re.compile(r"\bChina\b"),
        # the currency, in lower case or as the headline's first word: not a surname
        re.compile(r"\byuan\b|^Yuan\b"),
        # of India: not Indian tribes, the Indian Ocean, Indian Wells ("American
        # Indian" needs no rule: "American" already files the story under United States)
        re.compile(r"\bIndians?\b"
                   r"(?! (?i:tribes?|tribal|reservations?|country|nations?|ocean|wells|casinos?)\b)"),
        # India's rupee: not Pakistan's, Sri Lanka's, Nepal's or Mauritius's
        re.compile(r"(?<!Pakistani )(?<!Pakistan's )(?<!Lankan )(?<!Nepalese )(?<!Nepali )(?<!Mauritian )"
                   r"\b[Rr]upees?\b"),
    ],
}

REGION_ORDER = ["Global", "United States", "United Kingdom", "Europe",
                "Japan & Korea", "China, Taiwan & India", "Middle East",
                "Australia", "Other"]

# Which regions each email shows AND in what order (top = highest priority), so
# the EU email leads with Europe and the US email leads with the US. "Global" +
# "Middle East" (macro/oil) appear in both, but below the home regions.
SESSION_REGIONS = {
    "europe": ["Europe", "United Kingdom", "Global", "Middle East",
               "China, Taiwan & India"],
    "us": ["United States", "Global", "Japan & Korea", "China, Taiwan & India",
           "Australia", "Middle East", "Other"],
}

# Per-region caps so no bucket runs away. Home regions get generous caps; shared
# macro and the catch-all "Other" are kept short.
REGION_CAPS = {
    "United States": 12, "United Kingdom": 10, "Europe": 12,
    "Global": 5, "Middle East": 3, "Japan & Korea": 4, "Australia": 3, "Other": 4,
    "China, Taiwan & India": 4,
}

# Major companies -> home region, used when a headline names a firm but no
# country. Keep names distinctive to avoid false matches.
COMPANY_REGION = {
    "United States": ["oracle", "intel", "nvidia", "apple", "microsoft", "amazon",
                       "spacex", "target", "zuckerberg", "kalshi",
                       "google", "alphabet", "meta", "tesla", "jpmorgan", "goldman",
                       "morgan stanley", "boeing", "walmart", "exxon", "chevron",
                       "pfizer", "disney", "netflix", "broadcom", "micron",
                       "wells fargo", "bank of america", "citigroup", "kayne anderson",
                       "mach natural", "general motors"],
    "United Kingdom": ["barclays", "hsbc", "lloyds", "natwest", "bp", "shell",
                        "glencore", "rolls-royce", "vodafone", "astrazeneca",
                        "unilever", "tesco", "easyjet", "rio tinto", "diageo"],
    "Europe": ["asml", "sap", "siemens", "volkswagen", "bmw", "mercedes", "lvmh",
               "hermes", "ferrari", "totalenergies", "nestle", "novartis", "prosus",
               "airbus", "stellantis", "adidas", "santander"],
    "Japan & Korea": ["sony", "toyota", "honda", "nintendo", "softbank", "nissan",
                       "panasonic", "samsung", "hyundai", "kia", "sk hynix", "lg"],
    "Australia": ["bhp", "fortescue", "qantas", "commonwealth bank", "woolworths",
                  "westpac"],
    # ("Reliance" alone is also the first word of "Reliance on imported gas ...")
    "China, Taiwan & India": ["tsmc", "foxconn", "mediatek", "alibaba", "tencent",
                              "byd", "huawei", "xiaomi", "reliance industries",
                              "reliance jio", "reliance retail", "infosys", "adani"],
    "Middle East": ["aramco"],
}


# Real equity markets. Middle East is a secondary (oil/geopolitics) tag: a story
# about the ECB that also mentions Iran should stay European, not become "Global".
PRIMARY_REGIONS = {"United States", "United Kingdom", "Europe",
                   "Japan & Korea", "Australia"}

# A region that takes only the stories nothing else placed. China, Taiwan and
# India had no bucket, so a story about them alone was filed under the home
# region of whichever feed carried it. Every other story stays where it was:
# "US and China agree a tariff truce" under United States, "Apple shifts
# iPhone production to India" under United States (the company's home), "EU
# imposes tariffs on Chinese cars" under Europe. Counted like the markets
# above, this region turned such stories into "Global" or took them itself;
# both emails show those, the Europe one first, so the US email lost its own
# stories on a US-China day (ten headlines: none left under United States,
# where all ten had been).
LAST_RESORT_REGION = "China, Taiwan & India"


def _region_words_hit(region, title, t):
    return (_word_hit(t, REGION_KEYWORDS[region])
            or (region == "United States" and bool(_US_RE.search(title)))
            or any(p.search(title) for p in REGION_PATTERNS.get(region, ())))


def classify_region(title: str) -> str:
    t = title.lower()
    if _word_hit(t, GLOBAL_KEYWORDS):
        return "Global"
    matched = [region for region in REGION_KEYWORDS
               if region != LAST_RESORT_REGION and _region_words_hit(region, title, t)]
    primary = [r for r in matched if r in PRIMARY_REGIONS]
    if len(primary) == 1:         # one real market (+ maybe Middle East context)
        return primary[0]
    if len(primary) > 1:          # spans several real markets -> global
        return "Global"
    if matched:                   # only a secondary region (Middle East) matched
        return matched[0]
    # No country named: fall back to the home region of any company mentioned.
    for region, firms in COMPANY_REGION.items():
        if region != LAST_RESORT_REGION and _name_hit(title, firms):
            return region
    # Nothing placed it. China, Taiwan or India, by name or by one of their firms?
    if (_region_words_hit(LAST_RESORT_REGION, title, t)
            or _name_hit(title, COMPANY_REGION.get(LAST_RESORT_REGION, ()))):
        return LAST_RESORT_REGION
    return "Other"


def _name_hit(title: str, names) -> bool:
    """True if a company name appears as a whole word AND is capitalised in the
    original headline — so 'Target', 'Apple' and 'Shell' match the firms while
    'inflation target' and 'shell company' do not."""
    for kw in names:
        pat = r"(?<![a-z0-9])" + re.escape(kw.strip()) + r"(?![a-z0-9])"
        for hit in re.finditer(pat, title, re.IGNORECASE):
            if hit.group(0) != hit.group(0).lower():
                return True
    return False


def region_of(h):
    """The story's region, preferring the value computed at fetch time (which
    includes the source-feed fallback) over re-classifying the title."""
    return h.get("region") or classify_region(h["title"])


def group_news(items, order=None):
    """Return [(region, [items])] in the given order, only non-empty groups."""
    order = order or REGION_ORDER
    buckets = {}
    for h in items:
        buckets.setdefault(region_of(h), []).append(h)
    # listed regions first (in order), then any leftover regions
    seen = list(order) + [r for r in REGION_ORDER if r not in order]
    return [(r, buckets[r]) for r in seen if r in buckets]


def _word_hit(text: str, terms) -> bool:
    """True if any term appears as a whole word/phrase (not inside another word).
    e.g. 'fed' matches 'fed' but NOT 'federal'; 'rate' won't match 'corporate'."""
    for kw in terms:
        if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text):
            return True
    return False


def _is_market_news(title: str, trusted: bool = False) -> bool:
    t = title.lower()
    if _word_hit(t, NOISE_PATTERNS):           # crime / accident / lifestyle
        return False
    if _word_hit(t, CRYPTO_ASSET_TERMS):       # crypto belongs ONLY in the crypto section
        return False
    if any(j in t for j in JUNK_PATTERNS):     # promotional / listicle
        return False
    if trusted:                                # trusted EU desk — keep w/o keyword
        return True
    return _word_hit(t, MARKET_KEYWORDS)


def _is_wrap(title: str) -> bool:
    t = title.lower()
    return any(w in t for w in WRAP_PATTERNS)


def _count_hits(text: str, terms) -> int:
    """How many of `terms` appear as whole words/phrases in `text`."""
    return sum(1 for kw in terms
               if re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text))


def score_headline(h) -> float:
    """Importance score for ranking. Higher = more market-moving. Combines the
    story type (a market-wrap explains the whole day), how many high/med-impact
    and mega-cap terms it names, and a mild freshness bonus so ties break toward
    the newer story."""
    t = h["title"].lower()
    score = 0.0
    if h.get("wrap"):
        score += 6.0                                  # market-wrap: explains the day
    score += 3.0 * _count_hits(t, HIGH_IMPACT_TERMS)  # policy / macro / big moves
    score += 1.5 * _count_hits(t, MED_IMPACT_TERMS)   # company-level material news
    score += 1.0 * _count_hits(t, BIGCAP_TERMS)       # names a heavyweight
    age = h.get("age", 9e9)
    if age < 9e9:                                      # 0..2 bonus, fresher = higher
        score += max(0.0, 2.0 * (1.0 - min(age, 48.0) / 48.0))
    return score


# Common filler words ignored when comparing two titles for near-duplication.
_DUPE_STOPWORDS = {
    "the", "a", "an", "of", "to", "in", "on", "for", "and", "as", "at", "is",
    "its", "after", "over", "amid", "says", "say", "said", "with", "from", "by",
    "up", "down", "new", "why", "how", "will", "could", "may", "his", "her",
}


def _title_tokens(title: str):
    """Significant lowercase word tokens of a title (drops stopwords + short
    words), used to detect the same story reported by different outlets."""
    words = re.findall(r"[a-z0-9]+", title.lower())
    return {w for w in words if len(w) > 2 and w not in _DUPE_STOPWORDS}


def _near_dupe(a: set, b: set, thresh: float = 0.6, contain: float = 0.8) -> bool:
    """True if two token sets are the same story. Two tests: high Jaccard overlap
    (near-identical wording), OR near-containment — one headline's words almost
    all appear in the other. Containment catches the common syndication case
    'Wall Street closes higher' vs 'Wall Street closes higher after Fed decision'
    that an exact-title match misses."""
    if not a or not b:
        return False
    inter = len(a & b)
    if inter / len(a | b) >= thresh:              # near-identical
        return True
    return inter / min(len(a), len(b)) >= contain  # one nearly contains the other


def _entry_age_hours(entry):
    """Hours since publication, or None if no date is available."""
    import calendar
    import time as _time
    tm = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not tm:
        return None
    return (_time.time() - calendar.timegm(tm)) / 3600.0


_FEED_CACHE = {}


def _parse_feed(url):
    """feedparser.parse with a per-run memo: the encryption watch re-reads the
    news and crypto feeds, and each should be downloaded only once per run."""
    if url not in _FEED_CACHE:
        import feedparser
        _FEED_CACHE[url] = feedparser.parse(url, handlers=_https_handlers())
    return _FEED_CACHE[url]


def fetch_headlines(limit=8):
    out = []
    try:
        import feedparser  # noqa: F401  (availability check; _parse_feed uses it)
    except Exception:
        return out
    for url in NEWS_FEEDS:
        try:
            feed = _parse_feed(url)
            feed_src = feed.feed.get("title", "")
            for entry in feed.entries:
                link = getattr(entry, "link", "")
                title = getattr(entry, "title", "").strip()
                src = getattr(getattr(entry, "source", None), "title", "") or feed_src
                # The source policy is about who published a story: its link and
                # its publisher. It also ran on the headline, which dropped any
                # story that merely named a blocked outlet ("China's Caixin PMI
                # beats forecasts", from CNBC). Every feed here is a publisher's
                # own, so no headline carries another outlet's name as its source.
                if not title or _blocked(link) or _blocked(src):
                    continue
                if not _is_market_news(title, url in TRUSTED_FEEDS):  # relax gate for EU desks
                    continue
                age = _entry_age_hours(entry)
                if age is not None and age > NEWS_MAX_AGE_HOURS:  # drop stale items
                    continue
                reg = classify_region(title)
                if reg == "Other":            # no geo signal -> use the feed's home region
                    reg = FEED_REGION.get(url, "Other")
                out.append({"title": title, "link": link, "source": src,
                            "age": age if age is not None else 9e9,
                            "wrap": _is_wrap(title), "region": reg})
        except Exception as e:  # noqa: BLE001
            print(f"  ! feed {url}: {e}", file=sys.stderr)
    # Rank by importance (most market-moving first), then collapse near-duplicate
    # stories keeping the highest-scored copy — so the same event reported by
    # three outlets appears once, as its strongest headline.
    for h in out:
        h["score"] = score_headline(h)
    out.sort(key=lambda h: (-h["score"], h["age"]))
    kept, kept_tokens = [], []
    for h in out:
        toks = _title_tokens(h["title"])
        if any(_near_dupe(toks, kt) for kt in kept_tokens):
            continue
        kept.append(h)
        kept_tokens.append(toks)
    return kept[:limit]


# ----------------------------------------------------------------------------
# Cross-run de-dup: remember recently-sent headlines so the EU and US emails
# (and day-to-day runs) don't repeat the same stories. State lives in a small
# committed JSON file; the workflow commits it after each send.
# ----------------------------------------------------------------------------
# Both record files sit next to this script unless MARKET_RECAP_STATE_DIR names
# another folder. (The tests name one: a module that is loaded again then still
# points away from the real files.)
STATE_DIR = os.environ.get("MARKET_RECAP_STATE_DIR") or os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(STATE_DIR, ".sent_news.json")
# How long a sent headline is remembered. This MUST be longer than the oldest
# headline any section admits (NEWS_MAX_AGE_HOURS, CRYPTO_MAX_AGE_HOURS,
# WATCH_MAX_AGE_HOURS): at the old value of 36h a story that stayed in its feed
# was forgotten while still young enough to be admitted, and was sent twice.
SENT_WINDOW_HOURS = 7 * 24
CRYPTO_MAX_AGE_HOURS = 72


def _key(h):
    # Global de-dup key (not session-qualified): a story shown in the EU email is
    # suppressed in the US email so the two don't repeat. Region scoping (in
    # main) is what keeps the US email from being starved: a story filed under
    # United States is never in the EU email to begin with. What both emails
    # may show (Global, Middle East, China, Taiwan & India) the EU email, sent
    # first, does take; see LAST_RESORT_REGION for why a US-China story is
    # not one of those.
    return h.get("link") or h.get("title", "")


def load_sent(window_hours=SENT_WINDOW_HOURS):
    import json
    import time as _time
    try:
        with open(STATE_PATH) as f:
            data = json.load(f)
    except Exception:
        return {}
    cutoff = _time.time() - window_hours * 3600
    return {k: v for k, v in data.items() if isinstance(v, (int, float)) and v >= cutoff}


def _write_json(path, obj, indent, newline=False):
    """Write a state file whole or not at all: into a temporary file beside it,
    which then takes its place. Writing in place emptied the file first, so a
    save cut short left an empty record, and an empty record reads as "no
    history". Raises OSError when the file cannot be written; what that means
    is the caller's to decide (see main)."""
    import json
    import tempfile
    folder = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(obj, f, indent=indent)
            if newline:
                f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)              # mkstemp makes it private; these files hold no secret
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_sent(sent):
    """Raises OSError when the file cannot be written."""
    _write_json(STATE_PATH, sent, 0)


def drop_seen(items, sent):
    return [h for h in items if _key(h) not in sent]


# ----------------------------------------------------------------------------
# Scheduling: which recap is due NOW.
#
# GitHub's `schedule` trigger is best-effort. This repository's two fixed cron
# times started a median of two hours late from their first weeks (June 2026),
# and more than half a day late in the last one (the measured record is in the
# README and in schedule_record/). So the workflow does not trust WHEN it was
# started. It polls every 30 minutes and
# asks this script which recap is due at that moment; whichever poll arrives
# first after a slot sends that slot's recap, exactly once.
#
# Slots are UTC and belong to the weekday they fall on (Mon-Fri).
# ----------------------------------------------------------------------------
# The Europe slot was 17:00 UTC until December 2026. In winter that is half an
# hour after the European bells, before Yahoo holds the final figures (see
# CLOSE_GRACE_MINUTES). 18:00 UTC is an hour and a half after them in winter
# and two and a half hours in summer: the recap's own rows are closes all year.
SESSION_SLOTS_UTC = {"europe": (18, 0), "us": (23, 30)}
# Past this many hours a recap is not worth sending: Europe's is overtaken by
# the US one 5.5h later, and a US recap that late is yesterday's news.
MAX_LATE_HOURS = {"europe": 5, "us": 10}
# A bot that is being switched on only sends a slot this fresh, so that turning
# it on mid-day does not fire an old recap. "Being switched on" is: no send on
# record, or none in the last FRESH_START_DAYS. (A record always exists in a
# clone of this repository, and a first install on a Mac downloads it, so "no
# record at all" alone never applied to either. Four days is longer than the
# gap a running bot ever has: Friday's US slot to Monday's Europe slot is 65.5
# hours.)
BOOTSTRAP_LATE_HOURS = 2
FRESH_START_DAYS = 4
# A send up to this many minutes before a slot counts as that slot's own: an
# outside scheduler firing a few seconds early, or a run by hand just before
# the time, was recorded against the slot before and followed by a second send.
EARLY_SEND_MINUTES = 10
# How a run that was meant to send ends, for the job that started it (the
# workflow, mac/run_due.sh). 0 is "sent and recorded"; 1 is any other failure,
# worth another try. After these two another try is wrong:
EXIT_NOT_SENT_NO_RECORD = 3     # the record cannot be written, so nothing was sent
EXIT_SENT_NOT_RECORDED = 4      # the recap went out and could not be recorded
# A slot that keeps failing is abandoned after this many script attempts (the
# workflow tries 3 times per run, so 6 = two runs), instead of re-failing and
# re-alerting on every poll until the slot expires.
MAX_ATTEMPTS_PER_SLOT = 6
LAST_SENT_PATH = os.path.join(STATE_DIR, ".last_sent.json")


def _utcnow():
    return dt.datetime.now(dt.timezone.utc)


def latest_slot(session, now):
    """The most recent scheduled slot for `session` at or before `now`
    (timezone-aware UTC). Weekend days have no slots."""
    hh, mm = SESSION_SLOTS_UTC[session]
    for back in range(8):
        d = (now - dt.timedelta(days=back)).date()
        slot = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=dt.timezone.utc)
        if slot <= now and slot.weekday() < 5:
            return slot
    raise ValueError("no slot in the last week")  # unreachable: 5 weekdays in 8 days


def slot_of_a_send(session, now):
    """The slot a recap made at `now` belongs to: the latest one at or before
    `now`, or the coming one when it is at most EARLY_SEND_MINUTES away."""
    return latest_slot(session, now + dt.timedelta(minutes=EARLY_SEND_MINUTES))


def load_last_sent():
    """{'sent': {session: slot datetime}, 'attempts': {session: (slot, n)}}.
    A missing or unreadable file is the same as no history."""
    import json

    def when(iso):                       # always timezone-aware UTC
        t = dt.datetime.fromisoformat(iso)
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)

    state = {"sent": {}, "attempts": {}}
    try:
        with open(LAST_SENT_PATH) as f:
            raw = json.load(f)
        for s, iso in (raw.get("sent") or {}).items():
            state["sent"][s] = when(iso)
        for s, a in (raw.get("attempts") or {}).items():
            state["attempts"][s] = (when(a["slot"]), int(a["n"]))
    except Exception:
        return {"sent": {}, "attempts": {}}
    return state


def save_last_sent(state):
    """Raises OSError when the file cannot be written."""
    raw = {"sent": {s: t.isoformat() for s, t in sorted(state["sent"].items())},
           "attempts": {s: {"slot": t.isoformat(), "n": n}
                        for s, (t, n) in sorted(state["attempts"].items())}}
    _write_json(LAST_SENT_PATH, raw, 1, newline=True)


def due_sessions(now, state):
    """Sessions to send right now, oldest slot first: the latest slot has
    passed, was not sent, is not too old, and has not used up its attempts."""
    due = []
    for session in SESSION_SLOTS_UTC:
        slot = latest_slot(session, now)
        late_h = (now - slot).total_seconds() / 3600.0
        prev = state["sent"].get(session)
        # Already sent for that day. By the slot's DAY, not its time: a session
        # has one slot a day, and when the time of a slot is changed, the recap
        # that went out at the old time must not go out again at the new one.
        if prev is not None and prev.date() >= slot.date():
            continue
        # The short window is for a bot that is being switched on, whatever the
        # session. It was applied per session: a record holding only a US send
        # left the Europe recap 2 hours where it should have had 6.
        newest = max(state["sent"].values(), default=None)
        fresh_start = newest is None or now - newest > dt.timedelta(days=FRESH_START_DAYS)
        limit = BOOTSTRAP_LATE_HOURS if fresh_start else MAX_LATE_HOURS[session]
        if late_h > limit:
            continue                                  # too old to be worth sending
        a_slot, a_n = state["attempts"].get(session, (None, 0))
        if a_slot == slot and a_n >= MAX_ATTEMPTS_PER_SLOT:
            continue                                  # kept failing: give this slot up
        due.append((slot, session))
    return [s for _, s in sorted(due)]


def note_attempt(session, now):
    """Count one real (non-dry-run) attempt against the session's current slot.
    Raises OSError when the record cannot be written."""
    state = load_last_sent()
    slot = slot_of_a_send(session, now)
    a_slot, a_n = state["attempts"].get(session, (None, 0))
    state["attempts"][session] = (slot, a_n + 1 if a_slot == slot else 1)
    save_last_sent(state)


def mark_sent(session, now):
    """Record that the session's current slot went out, so no later poll (or a
    late-arriving one) sends it again. Raises OSError when the record cannot
    be written."""
    state = load_last_sent()
    state["sent"][session] = slot_of_a_send(session, now)
    state["attempts"].pop(session, None)
    save_last_sent(state)


_CRYPTO_KIND_TERMS = {
    "Security": CRYPTO_SECURITY_TERMS,
    "Regulation & policy": CRYPTO_REG_TERMS,
    "On-chain moves": CRYPTO_ONCHAIN_TERMS,
    "Institutional flows": CRYPTO_FLOW_TERMS,
    "Protocol & upgrades": CRYPTO_PROTOCOL_TERMS,
}


def crypto_kind(title: str):
    """The story type a crypto-desk headline belongs to, or None to drop it.
    Kept: on-chain moves, institutional flows, regulation, protocol upgrades,
    security incidents. Dropped: price action (the numbers table covers it),
    courtroom drama, listicles, and the desks' non-crypto stories."""
    t = title.lower()
    if _word_hit(t, NOISE_PATTERNS) or _word_hit(t, CRYPTO_EXCLUDE):
        return None
    if any(j in t for j in CRYPTO_JUNK_PATTERNS):
        return None
    if not _word_hit(t, CRYPTO_DESK_TERMS):
        # Not visibly about crypto. A regulator named on a crypto desk still is.
        return "Regulation & policy" if _word_hit(t, CRYPTO_REGULATORS) else None
    for kind in CRYPTO_KIND_TEST_ORDER:
        if _word_hit(t, _CRYPTO_KIND_TERMS[kind]):
            return kind
    return None


def _crypto_junk_link(link: str) -> bool:
    """A video / podcast page rather than a news story."""
    low = (link or "").lower()
    return any(part in low for part in CRYPTO_JUNK_LINK_PARTS)


def fetch_crypto_news(max_age_hours=CRYPTO_MAX_AGE_HOURS):
    """Candidates for the crypto news section, freshest first, near-duplicates
    collapsed, each tagged with its story type in `kind`. Cap with
    cap_crypto() AFTER dropping already-sent items, so caps never starve new
    stories."""
    out = []
    try:
        import feedparser  # noqa: F401  (availability check; _parse_feed uses it)
    except Exception:
        return out
    for url in CRYPTO_FEEDS:
        try:
            feed = _parse_feed(url)
            feed_src = feed.feed.get("title", "")
            for entry in feed.entries:
                link = getattr(entry, "link", "")
                title = getattr(entry, "title", "").strip()
                src = getattr(getattr(entry, "source", None), "title", "") or feed_src
                if not title or _blocked(link) or _blocked(src):    # sources, not headlines: see fetch_headlines
                    continue
                if _crypto_junk_link(link):
                    continue
                kind = crypto_kind(title)
                if not kind:
                    continue
                age = _entry_age_hours(entry)
                if age is not None and age > max_age_hours:
                    continue
                out.append({"title": title, "link": link, "source": src,
                            "age": age if age is not None else 9e9,
                            "kind": kind})
        except Exception as e:  # noqa: BLE001
            print(f"  ! crypto feed {url}: {e}", file=sys.stderr)
    out.sort(key=lambda h: h["age"])  # freshest first, then drop near-duplicates
    deduped, kept_tokens = [], []
    for h in out:
        toks = _title_tokens(h["title"])
        if any(_near_dupe(toks, kt) for kt in kept_tokens):
            continue
        deduped.append(h)
        kept_tokens.append(toks)
    return deduped


def crypto_kind_of(h):
    """A crypto item's story type; items without one (older callers) count as
    institutional flows, which is all this section used to carry."""
    kind = h.get("kind")
    return kind if kind in CRYPTO_KIND_CAPS else "Institutional flows"


def cap_crypto(items):
    """Apply the per-type caps, keeping the input order (freshest first)."""
    counts, kept = {}, []
    for h in items:
        kind = crypto_kind_of(h)
        counts[kind] = counts.get(kind, 0) + 1
        if counts[kind] <= CRYPTO_KIND_CAPS[kind]:
            kept.append(h)
    return kept


def group_crypto(items):
    """[(story type, [items])] in display order, non-empty groups only."""
    buckets = {}
    for h in items:
        buckets.setdefault(crypto_kind_of(h), []).append(h)
    return [(k, buckets[k]) for k in CRYPTO_KINDS if k in buckets]


# ----------------------------------------------------------------------------
# Crypto prices and on-chain data (see the CRYPTO_MARKET config near the top).
# The parse_* functions are pure so they can be tested offline; the fetch_*
# functions are thin network wrappers around them.
# ----------------------------------------------------------------------------
def _get_json(url, params=None, timeout=12, tries=2):
    """GET a JSON document with the standard library (no new dependency).
    Raises on failure; callers decide what a failure means."""
    import json
    import time as _time
    import urllib.parse
    import urllib.request
    if params:
        url = url + "?" + urllib.parse.urlencode(params, safe=",")
    req = urllib.request.Request(url, headers={
        "User-Agent": "market-recap-bot/1.0", "Accept": "application/json"})
    last_err = None
    opener = urllib.request.build_opener(*_https_handlers())
    for attempt in range(1, tries + 1):
        try:
            with opener.open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            last_err = e
            if attempt < tries:
                _time.sleep(1.5 * attempt)
    raise last_err


def _num(v):
    """A finite float from the API's string numbers, or None. ("NaN" and "inf"
    are floats to Python and came out as figures: "nan BTC out", "$infbn".)"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _day(iso):
    """The date of an API timestamp like '2026-12-24T00:00:00.000000000Z'."""
    return dt.date.fromisoformat(str(iso)[:10])


def crypto_quote_row(name, ticker, nd, closes, day=None):
    """A quote row from daily closes [(date, close), ...] oldest first. `last`
    is the newest bar (today so far, UTC), or with `day` the newest one dated
    on or before that day; `prev` is the close before it and `week` the close
    seven bars back."""
    closes = [(d, c) for d, c in closes if c is not None and (day is None or d <= day)]
    row = {"name": name, "ticker": ticker, "nd": nd,
           "last": None, "prev": None, "week": None, "asof": None}
    if closes:
        row["asof"], row["last"] = closes[-1]
    if len(closes) >= 2:
        row["prev"] = closes[-2][1]
    if len(closes) >= 8:
        row["week"] = closes[-8][1]
    return row


def crypto_bar_status(asof, day):
    """Crypto trades every day, so it has a daily bar (UTC) for the recap's
    day: "latest" when the row's bar is that one, "old" when the newest bar
    Yahoo has is an earlier day's, in which case the row is marked with that
    day like an index row."""
    if asof is None or day is None:
        return None
    return "latest" if asof >= day else "old"


def fetch_crypto_quotes():
    """BTC, ETH and ETH/BTC from Yahoo, as rows shaped like the index rows."""
    tickers = [t for _, t, _ in CRYPTO_QUOTES]
    series = {}
    try:
        import yfinance as yf
        df = yf.download(tickers, period="10d", interval="1d", group_by="ticker",
                         progress=False, threads=True, auto_adjust=False)
        for tk in tickers:
            try:
                closes = df[tk]["Close"].dropna()
                series[tk] = [(idx.date(), float(v)) for idx, v in closes.items()]
            except Exception:  # noqa: BLE001
                pass  # this ticker is shown as n/a
    except Exception as e:  # noqa: BLE001
        print(f"  ! crypto prices: {e}", file=sys.stderr)
    rows = []
    for name, tk, nd in CRYPTO_QUOTES:
        row = crypto_quote_row(name, tk, nd, series.get(tk, []))
        row["closes"] = series.get(tk, [])      # kept so the row can be re-read for the recap's day
        rows.append(row)
    return rows


def _series_by_asset(rows, metrics):
    """{asset: {date: {metric: float}}} from Coin Metrics rows."""
    out = {}
    for r in rows or []:
        try:
            day = _day(r["time"])
        except Exception:  # noqa: BLE001
            continue
        out.setdefault(r.get("asset"), {})[day] = {m: _num(r.get(m)) for m in metrics}
    return out


def parse_onchain(rows, today):
    """Exchange flows, exchange balance and MVRV per asset, for the latest day
    every asset has. Returns {"asof": date, "assets": [{...}, ...]} or None
    when there is nothing current to show.

    net_1d / net_7d are coins sent TO exchanges minus coins withdrawn (so a
    negative number is a net outflow); the 7-day sum needs all seven days."""
    series = _series_by_asset(rows, ONCHAIN_METRICS)
    have = [a for a, _ in ONCHAIN_ASSETS if series.get(a)]
    if not have:
        return None
    asof = min(max(series[a]) for a in have)
    if (today - asof).days > ONCHAIN_MAX_AGE_DAYS:
        return None
    assets = []
    for a, label in ONCHAIN_ASSETS:
        days = series.get(a) or {}
        cur = days.get(asof)
        if not cur:
            continue

        def net(d):
            v = days.get(d)
            if not v or v["FlowInExNtv"] is None or v["FlowOutExNtv"] is None:
                return None
            return v["FlowInExNtv"] - v["FlowOutExNtv"]

        week = [net(asof - dt.timedelta(days=i)) for i in range(7)]
        before = days.get(asof - dt.timedelta(days=7)) or {}
        assets.append({
            "asset": a, "label": label,
            "net_1d": week[0],
            "net_7d": sum(week) if all(w is not None for w in week) else None,
            "exch": cur["SplyExNtv"],
            "exch_7d_pct": pct_change(cur["SplyExNtv"], before.get("SplyExNtv")),
            "mvrv": cur["CapMVRVCur"],
        })
    return {"asof": asof, "assets": assets} if assets else None


def parse_stable(rows, today):
    """Combined USDT + USDC supply on the latest day both have, and its change
    over seven days. Returns {"asof", "total", "week_pct"} or None."""
    series = _series_by_asset(rows, ["SplyCur"])
    if any(not series.get(a) for a in STABLECOIN_ASSETS):
        return None
    asof = min(max(series[a]) for a in STABLECOIN_ASSETS)
    if (today - asof).days > ONCHAIN_MAX_AGE_DAYS:
        return None

    def total(d):
        vals = [(series[a].get(d) or {}).get("SplyCur") for a in STABLECOIN_ASSETS]
        return sum(vals) if all(v is not None for v in vals) else None

    cur = total(asof)
    if cur is None:
        return None
    return {"asof": asof, "total": cur,
            "week_pct": pct_change(cur, total(asof - dt.timedelta(days=7)))}


def _unix_day(v):
    """The UTC date of a Unix time given as a number or a string, or None."""
    try:
        return dt.datetime.fromtimestamp(int(v), dt.timezone.utc).date()
    except Exception:  # noqa: BLE001
        return None


def parse_fng(payload, today=None):
    """Latest Fear & Greed reading and the one seven days before it. Returns
    {"value": int, "label": str, "week_ago": int | None} or None.

    The index is published once a day and each reading carries its time. With
    `today` (UTC), a reading is returned only when that time says it is the
    current one, today's or yesterday's: an index that has stopped updating
    would otherwise be shown as today's. "A week ago" is the reading dated
    seven days earlier, not whichever one is eighth in the list."""
    items = (payload or {}).get("data") or []
    try:
        first = items[0]
        value = int(first["value"])
        # The label is text from someone else's server and goes into the email:
        # letters and spaces only ("Extreme Fear"), and no longer than that.
        label = re.sub(r"[^A-Za-z ]", "", str(first.get("value_classification", "")))[:20].strip()
        asof = _unix_day(first.get("timestamp"))
    except Exception:  # noqa: BLE001
        return None
    if not 0 <= value <= 100:           # the index runs from 0 to 100; anything else is not a reading
        return None
    if today is not None and (asof is None or (today - asof).days > FNG_MAX_AGE_DAYS):
        return None
    week_ago = None
    try:
        if asof is not None:
            target = asof - dt.timedelta(days=7)
            week_ago = next((int(it["value"]) for it in items[1:]
                             if _unix_day(it.get("timestamp")) == target), None)
        elif len(items) >= 8:           # an answer without times: the eighth reading, as before
            week_ago = int(items[7]["value"])
    except Exception:  # noqa: BLE001
        week_ago = None
    if week_ago is not None and not 0 <= week_ago <= 100:
        week_ago = None
    return {"value": value, "label": label, "week_ago": week_ago}


def parse_calendar(payload, today, days=CALENDAR_DAYS):
    """[(date, label)] for the watched US releases due from today through
    `days` days ahead, soonest first, one line per release per day."""
    out = set()
    for r in (payload or {}).get("release_dates") or []:
        try:
            day = dt.date.fromisoformat(str(r["date"])[:10])
        except Exception:  # noqa: BLE001
            continue
        if not (today <= day <= today + dt.timedelta(days=days)):
            continue
        name = " ".join(str(r.get("release_name", "")).lower().split())
        for release, label in CALENDAR_RELEASES:
            if name == release:
                out.add((day, label))
                break
    return sorted(out)


def fetch_onchain(today):
    start = (today - dt.timedelta(days=10)).isoformat()
    payload = _get_json(COINMETRICS_URL, {
        "assets": ",".join(a for a, _ in ONCHAIN_ASSETS),
        "metrics": ",".join(ONCHAIN_METRICS),
        "frequency": "1d", "start_time": start, "page_size": 100})
    return parse_onchain(payload.get("data"), today)


def fetch_stable(today):
    start = (today - dt.timedelta(days=10)).isoformat()
    payload = _get_json(COINMETRICS_URL, {
        "assets": ",".join(STABLECOIN_ASSETS), "metrics": "SplyCur",
        "frequency": "1d", "start_time": start, "page_size": 100})
    return parse_stable(payload.get("data"), today)


def fetch_fng(today=None):
    return parse_fng(_get_json(FNG_URL, {"limit": 8}), today)


def fetch_calendar(today):
    """The "Coming up" list, or None when there is no FRED_API_KEY."""
    key = os.environ.get("FRED_API_KEY", "").strip()
    if not key:
        return None
    payload = _get_json(FRED_DATES_URL, {
        "api_key": key, "file_type": "json",
        "include_release_dates_with_no_data": "true",
        "realtime_start": today.isoformat(),
        "realtime_end": (today + dt.timedelta(days=CALENDAR_DAYS)).isoformat(),
        "order_by": "release_date", "sort_order": "asc", "limit": 1000})
    return parse_calendar(payload, today)


def _crypto_part(label, fn, *args):
    """Run one optional fetch; a failure is logged and becomes None. The
    message never includes the request URL (the FRED one carries the key)."""
    try:
        return fn(*args)
    except Exception as e:  # noqa: BLE001
        print(f"  ! crypto {label} unavailable: {type(e).__name__}", file=sys.stderr)
        return None


def calendar_first_day(now):
    """The first day the "Coming up" list may name. The dates are New York's.
    Once the market there has closed, a release dated today came out hours ago
    (they are published between 8:30 a.m. and 2 p.m.), so the list starts
    tomorrow; a recap sent after midnight there starts with the new day."""
    try:
        from zoneinfo import ZoneInfo
        local = now.astimezone(ZoneInfo("America/New_York"))
    except Exception:  # noqa: BLE001 — no tz database: the UTC date, as before
        return now.date()
    return local.date() + dt.timedelta(days=1) if local.hour >= 16 else local.date()


def fetch_crypto_market(session, today=None, now=None, day=None):
    """Everything the crypto numbers need, each part independent of the rest.
    The Europe email only carries the price line, so it fetches prices only:
    the on-chain figures update once a day and belong in the US email.
    `today` is the UTC date the daily figures are judged against; `now` (the
    moment of the run) decides where the "Coming up" list starts; `day` is the
    recap's day, whose bar the prices are taken from (`today` when not given:
    a recap sent after midnight UTC still shows the prices of its own day)."""
    today = today or _utcnow().date()
    day = day or today
    cx = {"quotes": _crypto_part("prices", fetch_crypto_quotes) or [],
          "fng": None, "onchain": None, "stable": None, "calendar": None}
    for r in cx["quotes"]:
        closes = r.pop("closes", None)
        if closes:
            r.update(crypto_quote_row(r["name"], r["ticker"], r.get("nd", 2), closes, day))
        r["status"] = crypto_bar_status(r.get("asof"), day)
    if session == "us":
        cx["fng"] = _crypto_part("fear & greed", fetch_fng, today)
        cx["onchain"] = _crypto_part("on-chain", fetch_onchain, today)
        cx["stable"] = _crypto_part("stablecoins", fetch_stable, today)
        cx["calendar"] = _crypto_part("calendar", fetch_calendar,
                                      calendar_first_day(now) if now else today)
    return cx


# ----------------------------------------------------------------------------
# Encryption watch (see the WATCH_* config near the top for what it looks for)
# ----------------------------------------------------------------------------
def _primitive_hit(t: str) -> bool:
    """A named public-key primitive appears in lowercase text `t`. 'RSA
    Conference' is the trade show, not the algorithm."""
    return _word_hit(t.replace("rsa conference", " ").replace("rsac", " "),
                     WATCH_PRIMITIVE_TERMS)


def _watch_relevant(title: str) -> bool:
    """Is this headline about the cryptography question at all?"""
    t = title.lower()
    if any(s in t for s in WATCH_CORE_SUBSTRINGS):
        return True
    if _word_hit(t, WATCH_CORE_WORDS) or _primitive_hit(t):
        return True
    if _word_hit(t, ["encryption"]) and _word_hit(t, WATCH_ENCRYPTION_CONTEXT):
        return True
    return _word_hit(t, ["quantum"]) and _word_hit(t, WATCH_QUANTUM_CONTEXT)


def _watch_trigger(title: str) -> bool:
    """Candidate for one of the two events being waited for: an agency naming /
    confirming what is affected, or an attack on a named primitive. Keyword
    logic can only nominate candidates — the source still has to be read."""
    t = title.lower()
    if (_word_hit(t, WATCH_AGENCY_TERMS) and _word_hit(t, WATCH_NAMING_TERMS)
            and _watch_relevant(title)):
        return True
    return _word_hit(t, WATCH_ATTACK_TERMS) and _primitive_hit(t)


def _watch_fix(title: str) -> bool:
    """A crypto-desk story about the remedy (upgrade / new signatures /
    migration proposal), not about the price reaction."""
    t = title.lower()
    return (_watch_relevant(title) and _word_hit(t, WATCH_FIX_TERMS)
            and not _word_hit(t, WATCH_PRICE_TERMS))


def fetch_encryption_watch(max_age_hours=WATCH_MAX_AGE_HOURS):
    """Raw candidates for the encryption-watch section, as dicts of
    {title, link, source, age, kind, flag}. `kind` is official / expert / fix /
    news; `flag` marks a possible trigger. Rank and cap with rank_watch()
    AFTER dropping already-sent items, so caps never starve new stories."""
    out = []
    try:
        import feedparser  # noqa: F401  (availability check; _parse_feed uses it)
    except Exception:
        return out

    def scan(url, classify, label=None):
        try:
            feed = _parse_feed(url)
            feed_src = label or feed.feed.get("title", "")
            for entry in feed.entries:
                link = getattr(entry, "link", "")
                title = getattr(entry, "title", "").strip()
                if not title or _blocked(link) or _blocked(feed_src):   # sources, not headlines
                    continue
                # Undated items are skipped: without a date there is no telling
                # a new statement from one that has sat in the feed for a year.
                age = _entry_age_hours(entry)
                if age is None or age > max_age_hours:
                    continue
                kind = classify(title)
                if not kind:
                    continue
                # Every NSA release that passes the gate is flagged: a further
                # NSA statement is itself the event being waited for.
                flag = _watch_trigger(title) or (kind == "official" and label == "NSA")
                out.append({"title": title, "link": link, "source": feed_src,
                            "age": age, "kind": kind, "flag": flag})
        except Exception as e:  # noqa: BLE001
            print(f"  ! watch feed {url}: {e}", file=sys.stderr)

    for url, label in WATCH_OFFICIAL_FEEDS.items():
        scan(url, lambda t: "official" if _watch_relevant(t) else None, label)
    for url, label in WATCH_EXPERT_FEEDS.items():
        scan(url, lambda t: "expert" if _watch_relevant(t) else None, label)
    for url in CRYPTO_FEEDS:      # the fix, or a trigger; never price action
        scan(url, lambda t: "fix" if _watch_fix(t) else ("news" if _watch_trigger(t) else None))
    for url in NEWS_FEEDS:        # mainstream desks: triggers only
        scan(url, lambda t: "news" if _watch_trigger(t) else None)
    return out


def rank_watch(items):
    """Flagged first, then official > expert > fix > news, freshest first within
    each. Near-duplicate headlines collapse onto the higher-ranked copy, and
    per-kind caps apply to unflagged items only (a flagged item is never cut)."""
    order = {k: i for i, k in enumerate(WATCH_KIND_ORDER)}
    ranked = sorted(items, key=lambda h: (not h.get("flag"),
                                          order.get(h.get("kind"), 99),
                                          h.get("age", 9e9)))
    kept, kept_tokens, seen, counts = [], [], set(), {}
    for h in ranked:
        key = _key(h)
        toks = _title_tokens(h["title"])
        if key in seen or any(_near_dupe(toks, kt) for kt in kept_tokens):
            continue
        if not h.get("flag"):
            kind = h.get("kind")
            counts[kind] = counts.get(kind, 0) + 1
            if counts[kind] > WATCH_CAPS.get(kind, 3):
                continue
        seen.add(key)
        kept.append(h)
        kept_tokens.append(toks)
    return kept


def watch_flagged(items):
    return [h for h in (items or []) if h.get("flag")]


# ----------------------------------------------------------------------------
# Rendering
# ----------------------------------------------------------------------------
def fmt(v, nd=2):
    return "n/a" if v is None else f"{v:,.{nd}f}"


def color(v):
    if v is None:
        return "#666"
    return "#1e8449" if v >= 0 else "#c0392b"


def sign(v, suffix="%", nd=2):
    if v is None:
        return "n/a"
    return f"{'+' if v >= 0 else ''}{v:.{nd}f}{suffix}"


# ----------------------------------------------------------------------------
# TL;DR snapshot: a scannable one-liner of headline gauges + the day's biggest
# movers, so the recap can be read at a glance before the detail below.
# ----------------------------------------------------------------------------
# (group, row-name, is-rate) for the handful of gauges each session leads with.
SNAPSHOT_GAUGES = {
    "us": [("us", "S&P 500", False), ("us", "Nasdaq Composite", False),
           ("us", "Dow Jones", False), ("rates", "US 10Y Treasury", True),
           ("commodities", "Brent Crude", False), ("commodities", "Gold", False)],
    "europe": [("eu", "STOXX Europe 600", False), ("eu", "DAX (Germany)", False),
               ("eu", "FTSE 100 (UK)", False), ("fx", "EUR/USD", False),
               ("rates", "US 10Y Treasury", True), ("commodities", "Brent Crude", False)],
}


def _find_row(rows, name):
    return next((r for r in rows if r["name"] == name), None)


def _gauge_move(r, rate=False):
    """(short_name, value_str, change_str, change_value) or None if no data."""
    if not r or r["last"] is None:
        return None
    short = r["name"].split(" (")[0]
    mark = row_mark(r)
    if mark:                    # "FTSE 100 (close of Thu 24 Dec)", "S&P 500 (still trading)"
        short = f"{short} ({mark})"
    if rate:
        ch = bps_change(r["last"], r["prev"])
        return (short, f'{fmt(r["last"])}%', sign(ch, " bps", 1), ch)
    ch = pct_change(r["last"], r["prev"])
    return (short, fmt(r["last"], r.get("nd", 2)), sign(ch), ch)


# Crypto gauges that join the US snapshot (the Europe email shows prices on
# one line under its crypto news instead).
SNAPSHOT_CRYPTO = ["Bitcoin", "ETH/BTC"]


def _snapshot_gauges(data, session):
    out = []
    for grp, name, rate in SNAPSHOT_GAUGES.get(session, SNAPSHOT_GAUGES["us"]):
        g = _gauge_move(_find_row(data.get(grp, []), name), rate)
        if g:
            out.append(g)
    cx = data.get("cx") or {}
    if out and session == "us":
        for name in SNAPSHOT_CRYPTO:
            g = _gauge_move(_find_row(cx.get("quotes") or [], name))
            if g:
                out.append(g)
        fng = cx.get("fng")
        if fng:                 # no % move: the label takes the change slot, in grey
            out.append(("Fear & Greed", str(fng["value"]), fng["label"], None))
    return out


def top_movers(data, n=3):
    """The day's biggest risers and fallers among the equity indices and the
    commodities (FX and rates excluded — their moves aren't comparable in %).

    Only a rise is a gainer and only a fall a loser, so a list can be shorter
    than `n` or empty: the three smallest changes were listed as "losers"
    whatever their sign, and on a day with few rows the same names stood in
    both lists. A row whose figure is from an earlier day is not one of the
    day's movers; one that is still trading is, and its name says so."""
    rows = []
    for grp in ("us", "eu", "asia", "commodities"):
        for r in data.get(grp, []):
            if r.get("status") == "old":
                continue                    # an earlier day's move is not one of the day's movers
            ch = pct_change(r["last"], r["prev"])
            if ch is None:
                continue
            name, mark = r["name"].split(" (")[0], row_mark(r)
            rows.append((f"{name} ({mark})" if mark else name, ch))
    gainers = sorted((x for x in rows if x[1] > 0), key=lambda x: -x[1])[:n]
    losers = sorted((x for x in rows if x[1] < 0), key=lambda x: x[1])[:n]
    return gainers, losers


def snapshot_html(data, session):
    import html as _html
    gauges = _snapshot_gauges(data, session)
    if not gauges:
        return ""
    # Escaped: a name holds an ampersand ("S&P 500"), and the Fear & Greed
    # label is text from someone else's server.
    chips = ' &nbsp;·&nbsp; '.join(
        f'<b>{_html.escape(name)}</b> {_html.escape(val)} '
        f'<span style="color:{color(ch)}">{_html.escape(chs)}</span>'
        for name, val, chs, ch in gauges
    )
    gainers, losers = top_movers(data)

    def mv(items, arrow, colour):
        listed = ", ".join(f'{arrow} {_html.escape(n)} {sign(c)}' for n, c in items)
        return f'<span style="color:{colour}">{listed}</span>' if items else ""

    sides = [side for side in (mv(gainers, "▲", "#1e8449"), mv(losers, "▼", "#c0392b")) if side]
    movers = ""
    if sides:
        movers = ('<div style="font-size:13px;margin-top:6px">'
                  + ' &nbsp;·&nbsp; '.join(sides) + '</div>')
    return (f'<div style="background:#f7f8fa;border:1px solid #eee;border-radius:6px;'
            f'padding:10px 12px;margin:0 0 18px;line-height:1.8">'
            f'<div style="font-weight:600;text-transform:uppercase;letter-spacing:.04em;'
            f'font-size:11px;color:#888;margin-bottom:4px">Snapshot — TL;DR</div>'
            f'<div style="font-size:13px">{chips}</div>{movers}</div>')


def snapshot_text(data, session):
    gauges = _snapshot_gauges(data, session)
    if not gauges:
        return []
    lines = ["SNAPSHOT — TL;DR",
             "  " + "  |  ".join(f"{n} {v} ({c})" for n, v, c, _ in gauges)]
    gainers, losers = top_movers(data)
    if gainers:
        lines.append("  Gainers: " + ", ".join(f"{n} {sign(c)}" for n, c in gainers))
    if losers:
        lines.append("  Losers:  " + ", ".join(f"{n} {sign(c)}" for n, c in losers))
    lines.append("")
    return lines


def _mark_html(r):
    mark = row_mark(r)
    return f' <span style="color:#999;font-size:12px">· {mark}</span>' if mark else ""


def _name_html(r):
    """A row's name for the HTML, with its mark: "S&P 500" holds an ampersand."""
    import html as _html
    return _html.escape(str(r["name"])) + _mark_html(r)


def index_table(rows):
    body = ""
    for r in rows:
        ch = pct_change(r["last"], r["prev"])
        body += (
            f'<tr><td style="padding:5px 0">{_name_html(r)}</td>'
            f'<td style="text-align:right">{fmt(r["last"])}</td>'
            f'<td style="text-align:right;color:{color(ch)}">{sign(ch)}</td></tr>'
        )
    return (
        '<table style="width:100%;border-collapse:collapse;font-size:14px;margin:0 0 18px">'
        + body + "</table>"
    )


def rates_table(rows):
    body = ""
    for r in rows:
        ch = bps_change(r["last"], r["prev"])
        body += (
            f'<tr><td style="padding:5px 0">{_name_html(r)}</td>'
            f'<td style="text-align:right">{fmt(r["last"])}%</td>'
            f'<td style="text-align:right;color:{color(ch)}">{sign(ch, " bps", 1)}</td></tr>'
        )
    return (
        '<table style="width:100%;border-collapse:collapse;font-size:14px;margin:0 0 18px">'
        + body + "</table>"
    )


def _story_link(h, style="color:#2c5fb3;text-decoration:none"):
    """A story's headline as HTML. A feed's title and link are text from
    someone else's server: they are escaped, and only an http(s) address
    becomes a link (anything else is shown as the headline alone)."""
    import html as _html
    title = _html.escape(str(h.get("title") or ""))
    link = str(h.get("link") or "").strip()
    if not link.lower().startswith(("http://", "https://")):
        return title
    return f'<a href="{_html.escape(link, quote=True)}" style="{style}">{title}</a>'


def _headline_li(h):
    return f'<li style="margin-bottom:5px">{_story_link(h)}</li>'


def headlines_html(items, order=None):
    import html as _html
    if not items:
        return '<div style="font-size:13px;color:#777">No new market headlines since the last recap.</div>'
    out = ""
    for region, group in group_news(items, order):
        li = "".join(_headline_li(h) for h in group)
        out += (
            f'<div style="font-weight:600;font-size:13px;color:#444;'
            f'text-transform:uppercase;letter-spacing:.04em;margin:12px 0 4px">{_html.escape(region)}</div>'
            f'<ul style="font-size:14px;margin:0;padding-left:18px">{li}</ul>'
        )
    return out + '<div style="margin-bottom:14px"></div>'


CRYPTO_NEWS_TITLE = "Crypto — News"
CRYPTO_NEWS_EMPTY = "No new crypto headlines since the last recap."
CRYPTO_MARKET_TITLE = "Crypto — Prices & On-chain"
CRYPTO_NOTE = ("1d = against the previous daily close (00:00 UTC); 7d = against "
               "seven closes back. Exchange net flow = coins sent to exchanges "
               "minus coins withdrawn. MVRV = market value / realized value; "
               "below 1 means the average coin is held at a loss. On-chain "
               "figures are daily and preliminary.")


def crypto_html(items):
    import html as _html
    if not items:
        return f'<div style="font-size:13px;color:#777;margin-bottom:18px">{CRYPTO_NEWS_EMPTY}</div>'
    out = ""
    for kind, group in group_crypto(items):
        li = "".join(_headline_li(h) for h in group)
        out += (
            f'<div style="font-weight:600;font-size:13px;color:#444;'
            f'text-transform:uppercase;letter-spacing:.04em;margin:12px 0 4px">{_html.escape(kind)}</div>'
            f'<ul style="font-size:14px;margin:0;padding-left:18px">{li}</ul>'
        )
    return out + '<div style="margin-bottom:18px"></div>'


def crypto_text(items):
    lines = [CRYPTO_NEWS_TITLE.upper()]
    if not items:
        return lines + ["  " + CRYPTO_NEWS_EMPTY, ""]
    for kind, group in group_crypto(items):
        lines.append(f"  [{kind}]")
        for h in group:
            lines.append(f"    - {h['title']} ({h['link']})")
    lines.append("")
    return lines


def _coins(v, unit):
    """'38,900 BTC out' / '12,300 ETH in' for a net exchange flow."""
    if v is None:
        return "n/a"
    return f"{abs(v):,.0f} {unit} {'in' if v >= 0 else 'out'}"


def _usd_bn(v):
    return "n/a" if v is None else f"${v / 1e9:,.1f}bn"


def _crypto_price_cells(cx):
    """[(name, price, 1d %, 7d %)] for the quotes that came back."""
    cells = []
    for r in (cx or {}).get("quotes") or []:
        if r.get("last") is None:
            continue
        mark = row_mark(r)              # "close of Mon 28 Dec" when the newest bar is not today's
        cells.append((f'{r["name"]} ({mark})' if mark else r["name"],
                      fmt(r["last"], r.get("nd", 2)),
                      pct_change(r["last"], r.get("prev")),
                      pct_change(r["last"], r.get("week"))))
    return cells


def _onchain_cells(cx):
    """[(label, value, detail)] rows for the on-chain table."""
    rows = []
    oc = (cx or {}).get("onchain")
    for a in (oc or {}).get("assets") or []:
        u = a["label"]
        rows.append((f"{u} exchange net flow (1d)", _coins(a["net_1d"], u),
                     "7d: " + _coins(a["net_7d"], u)))
        if a["exch"] is not None:
            rows.append((f"{u} held on exchanges", f'{a["exch"]:,.0f} {u}',
                         "7d " + sign(a["exch_7d_pct"])))
        if a["mvrv"] is not None:
            rows.append((f"{u} MVRV", f'{a["mvrv"]:.3f}',
                         "below 1" if a["mvrv"] < 1 else "above 1"))
    st = (cx or {}).get("stable")
    if st:
        detail = "7d " + sign(st["week_pct"])
        if oc and st["asof"] != oc["asof"]:     # the heading above carries the other figures' day
            detail += f', as of {st["asof"].strftime("%a %b %d")}'
        rows.append(("Stablecoins (USDT + USDC)", _usd_bn(st["total"]), detail))
    return rows


def _onchain_asof(cx):
    oc = (cx or {}).get("onchain") or (cx or {}).get("stable")
    return oc["asof"].strftime("%a %b %d") if oc else ""


def crypto_market_html(cx, session, h3=""):
    """The crypto numbers. US email: a price table plus the on-chain rows.
    Europe email: one price line. Empty string when nothing came back."""
    import html as _html
    prices = _crypto_price_cells(cx)
    if session == "europe":
        if not prices:
            return ""
        chips = ' &nbsp;·&nbsp; '.join(
            f'<b>{_html.escape(n)}</b> {v} <span style="color:{color(d1)}">{sign(d1)}</span>'
            for n, v, d1, _ in prices)
        return f'<div style="font-size:13px;margin:0 0 18px">{chips}</div>'
    onchain = _onchain_cells(cx)
    fng = (cx or {}).get("fng")
    if not prices and not onchain and not fng:
        return ""
    td = 'style="text-align:right"'
    body = ""
    for n, v, d1, d7 in prices:
        body += (f'<tr><td style="padding:5px 0">{_html.escape(n)}</td><td {td}>{v}</td>'
                 f'<td style="text-align:right;color:{color(d1)}">{sign(d1)}</td>'
                 f'<td style="text-align:right;color:{color(d7)}">7d {sign(d7)}</td></tr>')
    if fng:
        ago = f'7d ago {fng["week_ago"]}' if fng.get("week_ago") is not None else ""
        body += (f'<tr><td style="padding:5px 0">Fear &amp; Greed (0–100, alternative.me)</td>'
                 f'<td {td}>{fng["value"]}</td>'
                 f'<td style="text-align:right;color:#666">{_html.escape(fng["label"])}</td>'
                 f'<td style="text-align:right;color:#666">{ago}</td></tr>')
    table = ('<table style="width:100%;border-collapse:collapse;font-size:14px;'
             f'margin:0 0 10px">{body}</table>') if body else ""
    chain = ""
    if onchain:
        rows = "".join(
            f'<tr><td style="padding:5px 0">{_html.escape(a)}</td><td {td}>{_html.escape(b)}</td>'
            f'<td style="text-align:right;color:#666">{_html.escape(c)}</td></tr>'
            for a, b, c in onchain)
        chain = (f'<div style="font-weight:600;font-size:13px;color:#444;text-transform:uppercase;'
                 f'letter-spacing:.04em;margin:8px 0 2px">On-chain — {_onchain_asof(cx)} (UTC)</div>'
                 '<table style="width:100%;border-collapse:collapse;font-size:14px;'
                 f'margin:0 0 8px">{rows}</table>')
    note = f'<div style="font-size:12px;color:#888;margin:0 0 18px">{_html.escape(CRYPTO_NOTE)}</div>'
    return (f'<h3 style="{h3}">{_html.escape(CRYPTO_MARKET_TITLE)}</h3>'
            f'{table}{chain}{note}')


def crypto_market_text(cx, session):
    prices = _crypto_price_cells(cx)
    if session == "europe":
        if not prices:
            return []
        return ["  " + "  |  ".join(f"{n} {v} ({sign(d1)})" for n, v, d1, _ in prices), ""]
    onchain = _onchain_cells(cx)
    fng = (cx or {}).get("fng")
    if not prices and not onchain and not fng:
        return []
    lines = [CRYPTO_MARKET_TITLE.upper()]
    for n, v, d1, d7 in prices:
        lines.append(f"  {n}: {v}  ({sign(d1)}, 7d {sign(d7)})")
    if fng:
        ago = f", 7d ago {fng['week_ago']}" if fng.get("week_ago") is not None else ""
        lines.append(f"  Fear & Greed (0-100, alternative.me): {fng['value']} — {fng['label']}{ago}")
    if onchain:
        lines.append(f"  On-chain — {_onchain_asof(cx)} (UTC)")
        for a, b, c in onchain:
            lines.append(f"    {a}: {b}  ({c})")
    lines += ["  " + CRYPTO_NOTE, ""]
    return lines


def _calendar_items(cal):
    """'Tue Dec 29: CPI, Jobs report' strings, one per day."""
    days = {}
    for day, label in cal or []:
        days.setdefault(day, []).append(label)
    return [f'{d.strftime("%a %b %d")}: {", ".join(labels)}' for d, labels in sorted(days.items())]


def calendar_html(cal):
    import html as _html
    items = _calendar_items(cal)
    if not items:
        return ""
    return ('<div style="font-size:13px;margin:-8px 0 18px;color:#444">'
            '<span style="font-weight:600;text-transform:uppercase;letter-spacing:.04em;'
            'font-size:11px;color:#888">Coming up — US data</span><br>'
            + " &nbsp;·&nbsp; ".join(_html.escape(i) for i in items) + "</div>")


def calendar_text(cal):
    items = _calendar_items(cal)
    return ["COMING UP — US DATA", "  " + "  |  ".join(items), ""] if items else []


WATCH_TITLE = "Encryption Watch — official statements & attack reports"
WATCH_EMPTY = ("Nothing new: no agency statement, attack report or chain-upgrade "
               "news in the watched feeds since the last recap.")
# Crypto-desk feed titles are long ("CoinDesk: Bitcoin, Ethereum, Crypto News
# and Price Data"); show a short name instead.
WATCH_SHORT_SOURCE = {"theblock.co": "The Block", "decrypt.co": "Decrypt",
                      "bitcoinmagazine.com": "Bitcoin Magazine",
                      "coindesk.com": "CoinDesk",
                      "cointelegraph.com": "Cointelegraph"}


def _age_label(age):
    if age is None or age >= 9e8:
        return ""
    if age < 1:
        return "<1h ago"
    if age < 48:
        return f"{age:.0f}h ago"
    return f"{age / 24:.0f}d ago"


def _watch_tag(h):
    """The source name ('NSA', 'Schneier on Security'); a story about the
    remedy is marked as such ('Chain fix · CoinDesk')."""
    src = h.get("source", "")
    link = h.get("link", "").lower()
    for host, short in WATCH_SHORT_SOURCE.items():
        if host in link:
            src = short
            break
    if h.get("kind") == "fix":
        return f"Chain fix · {src}" if src else "Chain fix"
    return src or "Report"


def _watch_alert(n):
    return (f"{n} item{'s' if n != 1 else ''} below may be what you are waiting "
            "for: an agency naming what is affected, or an attack on a named "
            "algorithm. Keyword match only — read the source.")


def watch_html(items):
    import html as _html
    if not items:
        return f'<div style="font-size:13px;color:#777;margin-bottom:18px">{WATCH_EMPTY}</div>'
    flagged = watch_flagged(items)
    banner = ""
    if flagged:
        banner = ('<div style="background:#fff4e5;border:1px solid #f0c36d;border-radius:6px;'
                  'padding:8px 12px;margin:6px 0 8px;font-size:13px">'
                  f'&#9888; {_html.escape(_watch_alert(len(flagged)))}</div>')
    li = ""
    for h in items:
        mark = '<b style="color:#b9770e">&#9888;</b> ' if h.get("flag") else ""
        weight = "font-weight:600;" if h.get("flag") else ""
        age = _age_label(h.get("age"))
        age_html = f' <span style="color:#999;font-size:12px">{age}</span>' if age else ""
        li += (f'<li style="margin-bottom:6px">{mark}'
               f'<span style="font-size:11px;color:#666;text-transform:uppercase;'
               f'letter-spacing:.03em">{_html.escape(_watch_tag(h))}</span><br>'
               f'{_story_link(h, "color:#2c5fb3;text-decoration:none;" + weight)}{age_html}</li>')
    return f'{banner}<ul style="font-size:14px;margin:0 0 18px;padding-left:18px">{li}</ul>'


def watch_text(items):
    lines = [WATCH_TITLE.upper()]
    if not items:
        return lines + ["  " + WATCH_EMPTY, ""]
    flagged = watch_flagged(items)
    if flagged:
        lines.append("  !! " + _watch_alert(len(flagged)))
    for h in items:
        mark = "!!" if h.get("flag") else " -"
        age = _age_label(h.get("age"))
        lines.append(f"  {mark} [{_watch_tag(h)}] {h['title']}"
                     f"{' — ' + age if age else ''} ({h['link']})")
    lines.append("")
    return lines


# One line under the tables on what the figures are.
TABLES_NOTE = ("An index figure is the close of the day in the date line unless its row says "
               "otherwise: \"still trading\" and \"just closed\" are the price when this was sent "
               "(just after a close it may not be the final figure yet), and a date is the close of "
               "that earlier day (the market had no session since, or its figure had not arrived). "
               "FX, commodities and crypto trade around the clock: "
               "their figure is the last price of that day so far, with the change since the "
               "previous daily bar (for crypto, since 00:00 UTC).")


TABLES_NOTE_NO_CLOCK = ("This machine has no time-zone data, so the bot could not tell a close from "
                        "a price that was still moving: every figure is the latest daily bar when "
                        "this was sent.")


def tables_note(data):
    """The line under the tables. It may only say "a close unless marked" when
    every index row could be checked against its market's clock."""
    rows = [r for g in ("us", "eu", "asia", "rates") for r in data.get(g) or [] if r.get("last") is not None]
    if any(r.get("ticker") in MARKET_CLOSE and r.get("status") is None for r in rows):
        return TABLES_NOTE_NO_CLOCK
    return TABLES_NOTE


def _eu_uk_first(rows):
    """Put FTSE 100 (UK) at the top of the European table for the Europe run."""
    return sorted(rows, key=lambda r: 0 if "FTSE" in r["name"] else 1)


# The sentence FRED's API terms of use require an application to carry
# (https://fred.stlouisfed.org/docs/api/terms_of_use.html, read 29 Dec 2026).
# Shown whenever the "Coming up" list, which comes from that API, is shown.
FRED_NOTICE = ("This product uses the FRED® API but is not endorsed or certified "
               "by the Federal Reserve Bank of St. Louis.")

DISCLAIMER = ("For informational/educational purposes only — NOT financial advice. "
              "Data from public sources may be delayed or inaccurate; verify before "
              "acting. No warranty. See repository disclaimer.")


def build_html(data, asof_label, session="us"):
    import html as _html
    h3 = 'margin:0 0 6px;border-bottom:2px solid #eee;padding-bottom:4px'

    def sec(title, html):
        return f'<h3 style="{h3}">{title}</h3>{html}'

    order = SESSION_REGIONS.get(session, REGION_ORDER)
    cx = data.get("cx")
    snap = snapshot_html(data, session) + calendar_html((cx or {}).get("calendar"))
    news = sec("Market News — what moved things", headlines_html(data["news"], order))
    # Crypto: the headlines, then the numbers (a price table and the on-chain
    # rows in the US email, one price line in the Europe email).
    crypto = (sec(CRYPTO_NEWS_TITLE, crypto_html(data["crypto"]))
              + crypto_market_html(cx, session, h3))
    asia = data.get("asia")
    asia_sec = sec(heading_for("Asia-Pacific", asia), index_table(asia)) if asia else ""
    # Encryption watch: rendered whenever the key is present (even if empty, so
    # "nothing new" is stated, not implied). It leads the email only when it
    # holds a possible trigger; otherwise it sits below the crypto section.
    watch = data.get("watch")
    if watch is not None:
        watch_sec = sec(WATCH_TITLE.replace("&", "&amp;"), watch_html(watch))
        if watch_flagged(watch):
            snap = snap + watch_sec
        else:
            crypto = crypto + watch_sec
    if session == "europe":
        title = "Europe &amp; UK Market Recap"
        body = (snap + news + crypto
                + sec(heading_for("Europe &amp; UK", data["eu"]), index_table(_eu_uk_first(data["eu"])))
                + sec("FX (EUR, GBP)", index_table(data["fx"]))
                + sec("Rates", rates_table(data["rates"]))
                + sec("Commodities", index_table(data["commodities"]))
                + asia_sec
                + sec(heading_for("US", data["us"]), index_table(data["us"])))
    else:
        title = "Market Recap"
        body = (snap + news + crypto
                + sec(heading_for("US Indices", data["us"]), index_table(data["us"]))
                + sec(heading_for("Europe", data["eu"]), index_table(data["eu"]))
                + asia_sec
                + sec("FX", index_table(data["fx"]))
                + sec("Rates", rates_table(data["rates"]))
                + sec("Commodities", index_table(data["commodities"])))
    body += f'<div style="font-size:12px;color:#888;margin:-8px 0 14px">{tables_note(data)}</div>'
    fred = f"<br>{FRED_NOTICE}" if (cx or {}).get("calendar") else ""

    return f"""<div style="font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;max-width:640px;color:#1a1a1a;line-height:1.5">
<h2 style="margin:0 0 2px">{title}</h2>
<div style="color:#666;font-size:13px;margin-bottom:18px">{_html.escape(asof_label)}</div>
{body}
<div style="font-size:12px;color:#888;border-top:1px solid #eee;padding-top:10px">
{DISCLAIMER}<br>Auto-generated by market_recap.py. Market data: Yahoo Finance. Headlines: reputable finance RSS
(China outlets, X/Twitter as a source, Grok/xAI content, and content farms excluded).
On-chain data: Coin Metrics community data (CC BY-NC 4.0). Fear &amp; Greed index: alternative.me.{fred}
</div></div>"""


def build_text(data, asof_label, session="us"):
    title = "EUROPE & UK MARKET RECAP" if session == "europe" else "MARKET RECAP"
    lines = [f"{title} — {asof_label}", ""]
    order = SESSION_REGIONS.get(session, REGION_ORDER)
    cx = data.get("cx")
    lines += snapshot_text(data, session)
    lines += calendar_text((cx or {}).get("calendar"))
    watch = data.get("watch")
    lead_watch = watch is not None and bool(watch_flagged(watch))
    if lead_watch:                      # a possible trigger leads the email
        lines += watch_text(watch)
    lines.append("MARKET NEWS — what moved things")
    if data["news"]:
        for region, group in group_news(data["news"], order):
            lines.append(f"  [{region}]")
            for h in group:
                lines.append(f"    - {h['title']} ({h['link']})")
    else:
        lines.append("  No new market headlines since the last recap.")
    lines.append("")

    lines += crypto_text(data["crypto"])
    lines += crypto_market_text(cx, session)
    if watch is not None and not lead_watch:
        lines += watch_text(watch)

    def block(heading, rows, rate=False):
        lines.append(heading.upper())
        for r in rows:
            mark = row_mark(r)
            mark = f"  [{mark}]" if mark else ""
            if rate:
                ch = bps_change(r["last"], r["prev"])
                lines.append(f"  {r['name']}: {fmt(r['last'])}%  ({sign(ch, ' bps', 1)}){mark}")
            else:
                ch = pct_change(r["last"], r["prev"])
                lines.append(f"  {r['name']}: {fmt(r['last'])}  ({sign(ch)}){mark}")
        lines.append("")

    if session == "europe":
        block(heading_for("Europe & UK", data["eu"]), _eu_uk_first(data["eu"]))
        block("FX (EUR, GBP)", data["fx"])
        block("Rates", data["rates"], rate=True)
        block("Commodities", data["commodities"])
        if data.get("asia"):
            block(heading_for("Asia-Pacific", data["asia"]), data["asia"])
        block(heading_for("US", data["us"]), data["us"])
    else:
        block(heading_for("US Indices", data["us"]), data["us"])
        block(heading_for("Europe", data["eu"]), data["eu"])
        if data.get("asia"):
            block(heading_for("Asia-Pacific", data["asia"]), data["asia"])
        block("FX", data["fx"])
        block("Rates", data["rates"], rate=True)
        block("Commodities", data["commodities"])
    lines += [tables_note(data), ""]

    lines += [DISCLAIMER, "Data: Yahoo Finance + reputable finance RSS. On-chain: "
              "Coin Metrics community data (CC BY-NC 4.0). Fear & Greed: alternative.me."]
    if (cx or {}).get("calendar"):
        lines.append(FRED_NOTICE)
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Email
# ----------------------------------------------------------------------------
def gmail_tls():
    """The TLS settings for the Gmail login: check the server's certificate and
    its name. Without a `context`, smtplib.SMTP_SSL checks neither (Python uses
    an unverified one for it), and the address and app password would go to
    whoever answers on that port.

    A checking context is only as good as the list of certificate authorities
    this Python knows. The python.org build for macOS knows none until its
    "Install Certificates" command has been run: with it every login would be
    refused, the failure alert's included, and nothing would arrive. When the
    list is empty, the one that comes with `certifi` (a requirement) is used.
    Without certifi the context stays empty and the login fails: it is never
    made unchecked."""
    import ssl
    context = ssl.create_default_context()
    if not context.cert_store_stats().get("x509_ca"):
        try:
            import certifi
            context.load_verify_locations(cafile=certifi.where())
        except Exception:  # noqa: BLE001
            pass
    return context


def _https_handlers():
    """What the bot's own HTTPS requests are made with: the same checking
    context. On a Python with no certificate authorities the feeds and the
    crypto sources failed their handshake too, and no line said so: the recap
    simply came without headlines."""
    import urllib.request
    return [urllib.request.HTTPSHandler(context=gmail_tls())]


def _no_addresses(text):
    """`text` with anything shaped like an email address taken out: every run
    of characters around an "@", whatever its form (a quoted name, an address
    in brackets, one without a dot). A mail server's refusal names the address
    it refused."""
    return re.sub(r"\S*@\S*", "<address>", str(text))


def recipient_list(sender):
    """Who a recap goes to: RECIPIENTS, a comma-separated list, or the sender
    alone when that is unset or empty. (A GitHub secret that is not set arrives
    as an EMPTY variable, and the recap then went to nobody.)"""
    listed = [r.strip() for r in (os.environ.get("RECIPIENTS") or "").split(",") if r.strip()]
    return listed or [sender]


def send_email(subject, text_body, html_body):
    sender = os.environ.get("GMAIL_ADDRESS")
    app_pw = os.environ.get("GMAIL_APP_PASSWORD")
    if not sender or not app_pw:
        raise SystemExit("Set GMAIL_ADDRESS and GMAIL_APP_PASSWORD env vars (see .env.example).")
    to_list = recipient_list(sender)

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(to_list)
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    import time as _time
    last_err = None
    for attempt in range(1, 4):  # retry transient SMTP/network failures
        try:
            server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=gmail_tls())
            try:
                server.login(sender, app_pw)
                refused = server.sendmail(sender, to_list, msg.as_string())
            finally:
                # Once Gmail has taken the message it is sent, whatever the
                # goodbye brings. Leaving a `with` block raises on a bad reply
                # to QUIT, which counted as a failed send and sent it again.
                try:
                    server.quit()
                except Exception:  # noqa: BLE001
                    pass
        except Exception as e:  # noqa: BLE001
            last_err = _no_addresses(e)
            print(f"  ! send attempt {attempt} failed: {last_err}", file=sys.stderr)
            _time.sleep(5 * attempt)
            continue
        # The count, not the addresses: on GitHub this line is in a public
        # log, where only a text equal to a whole secret is hidden.
        print(f"Sent to {len(to_list) - len(refused or {})} recipient"
              f"{'s' if len(to_list) - len(refused or {}) != 1 else ''}.")
        if refused:                     # Gmail took the message for some and refused the others
            print(f"  ! {len(refused)} of {len(to_list)} recipients were refused", file=sys.stderr)
        return
    raise SystemExit(f"Email send failed after retries: {last_err}")


def date_line(session, data, now, day=None):
    """(the line under the title, the email subject) for a recap about `day`
    (worked out from the rows and the slot when not given).

    Both say what the session's home rows are for that day, and no more:

      - no home row has a bar of that day: the home markets were shut (a US
        recap went out on Thanksgiving 2026 as if it were a trading day); the
        tables then show the last close with its date;
      - a home row is still trading (a run by hand in mid-session): that,
        where "(UK & Europe close)" used to be printed whatever the hour;
      - the US recap names a European session only when a European row has a
        bar of that day (on Easter Monday 2027 it would have said "EU + US
        sessions" with Europe shut).
    """
    europe = session == "europe"
    who = "UK & Europe" if europe else "US"
    name = "Europe & UK Market Recap" if europe else "Market Recap"

    def priced(rows):
        return [r for r in rows or [] if r.get("last") is not None and r.get("asof")]

    home = priced(data.get("eu") if europe else data.get("us"))
    if day is None:
        day = max([slot_of_a_send(session, now).date()] + [r["asof"] for r in home])
    long, short = day.strftime("%A, %B %d, %Y"), day.strftime("%a, %b %d, %Y")
    of_day = [r for r in home if r["asof"] == day]
    if not home:
        return f"{long} (no {who} index figure came back)", f"{name} — {short}"
    if not of_day:
        last = max(r["asof"] for r in home).strftime("%a, %b %d")
        return (f"{long} ({who} markets were shut; figures are the close of {last})",
                f"{name} — {short} ({who} markets shut)")
    if any(r.get("status") == "live" for r in of_day):
        return f"{long} ({who} markets still trading)", f"{name} — {short} ({who} still trading)"
    if europe:
        return f"{long} (UK & Europe close)", f"{name} — {short}"
    europe_too = any(r["asof"] == day for r in priced(data.get("eu")))
    what = "EU + US sessions" if europe_too else "US session"
    return f"{long} ({what})", f"{name} — {short} ({what})"


# ----------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Email a EU+US market recap.")
    ap.add_argument("--dry-run", action="store_true", help="print instead of sending")
    ap.add_argument("--save", metavar="PATH", help="also write the HTML body to PATH")
    ap.add_argument("--session", choices=["us", "europe"], default="us",
                    help="us = full recap after the US close (default); "
                         "europe = UK/Europe-led recap after the European close")
    ap.add_argument("--due", action="store_true",
                    help="print the sessions that are due right now (space-"
                         "separated, possibly empty) and exit; no network, no email")
    ap.add_argument("--count-attempt", action="store_true",
                    help="count one attempt against the session's slot in the record and "
                         "exit; no network, no email (the workflow pushes the record "
                         "before it sends)")
    ap.add_argument("--attempt-counted", action="store_true",
                    help="send without counting the attempt again: --count-attempt "
                         "has just done it")
    args = ap.parse_args()

    started = _utcnow()
    if args.due:
        # Used by the workflow's polling runs: stdlib only, so it can run
        # before any dependency is installed.
        print(" ".join(due_sessions(started, load_last_sent())))
        return

    # Count this attempt against the slot before anything can fail, so a slot
    # that keeps failing is eventually given up (see MAX_ATTEMPTS_PER_SLOT).
    #
    # This is also the test of whether the record can be written at all. If it
    # cannot, NOTHING is sent: a recap that cannot be recorded stays "due", and
    # the job that starts this script every minute would send it every minute.
    # (Both saves used to print a line and carry on, and the run ended as a
    # success.)
    if args.count_attempt or (not args.dry_run and not args.attempt_counted):
        try:
            note_attempt(args.session, started)
        except OSError as e:
            print(f"The record of what has been sent cannot be written ({type(e).__name__}: "
                  f"{LAST_SENT_PATH}). Nothing is sent: a recap that cannot be recorded "
                  "would go out again on every check.", file=sys.stderr)
            sys.exit(EXIT_NOT_SENT_NO_RECORD)
        if args.count_attempt:
            return

    # feedparser fetches with no timeout of its own, so one hung feed could eat
    # the whole 10-minute job. Cap every plain socket read instead.
    import socket
    socket.setdefaulttimeout(25)

    print("Fetching market data...", file=sys.stderr)
    groups = [US_INDICES, EU_INDICES, ASIA_INDICES, FX, RATES, COMMODITIES]
    cache = fetch_all_bars([t for g in groups for _, t in g])
    # The day this recap is about; every row is then read for that day.
    day = recap_day(args.session, cache, started)
    data = {
        "us": collect(US_INDICES, cache, started, day),
        "eu": collect(EU_INDICES, cache, started, day),
        "asia": collect(ASIA_INDICES, cache, started, day),
        "fx": collect(FX, cache, started, day),
        "rates": collect(RATES, cache, started, day),
        "commodities": collect(COMMODITIES, cache, started, day),
        "news": fetch_headlines(limit=90),
        "crypto": fetch_crypto_news(),
    }
    watch_raw = fetch_encryption_watch() if ENCRYPTION_WATCH else None
    # Crypto prices and on-chain data: optional, and never able to stop the
    # recap. Anything that fails is simply missing from the email.
    if CRYPTO_MARKET:
        try:
            data["cx"] = fetch_crypto_market(args.session, started.date(), started, day)
        except Exception as e:  # noqa: BLE001
            print(f"  ! crypto block skipped: {type(e).__name__}", file=sys.stderr)

    # Sanity guard: if the data source is fully down (every quote n/a), fail the
    # run so the workflow's failure alert fires instead of sending an empty email.
    quote_groups = ("us", "eu", "asia", "fx", "rates", "commodities")
    got = sum(1 for g in quote_groups for r in data[g] if r["last"] is not None)
    if got == 0:
        raise SystemExit("All market data came back empty — aborting so the alert fires.")

    # Scope the news to this email's regions (EU email = UK/Europe/Global, etc.)
    # so the EU email isn't full of US stories and the US email keeps its US news.
    allowed = SESSION_REGIONS[args.session]
    data["news"] = [h for h in data["news"] if region_of(h) in allowed]

    # Drop anything already sent in a recent recap (incl. the earlier EU email),
    # so the EU and US emails never repeat the same story.
    sent = load_sent()
    data["news"] = drop_seen(data["news"], sent)
    data["crypto"] = drop_seen(data["crypto"], sent)

    # Encryption watch: drop what was already sent FIRST, then rank and cap, and
    # keep a story it carries from also appearing in the news / crypto lists.
    if watch_raw is not None:
        data["watch"] = rank_watch(drop_seen(watch_raw, sent))
        watch_keys = {_key(h) for h in data["watch"]}
        data["news"] = [h for h in data["news"] if _key(h) not in watch_keys]
        data["crypto"] = [h for h in data["crypto"] if _key(h) not in watch_keys]
    # Crypto caps come last, after already-sent and watch stories are gone, so
    # a cap is never spent on a headline that will not be shown.
    data["crypto"] = cap_crypto(data["crypto"])

    # Cap low-priority buckets (macro, Other) so home-region news dominates.
    counts, kept = {}, []
    for h in data["news"]:
        r = region_of(h)
        cap = REGION_CAPS.get(r)
        if cap is not None:
            counts[r] = counts.get(r, 0) + 1
            if counts[r] > cap:
                continue
        kept.append(h)
    data["news"] = kept

    asof_label, subject = date_line(args.session, data, started, day)

    # A possible trigger is worth seeing from the inbox list, before opening.
    if watch_flagged(data.get("watch")):
        subject += " · ⚠ encryption watch"

    html = build_html(data, asof_label, args.session)
    text = build_text(data, asof_label, args.session)

    if args.save:
        with open(args.save, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"Saved HTML to {args.save}", file=sys.stderr)

    if args.dry_run:
        print("\n" + text)
        print("\n[dry-run] Email not sent. (state file unchanged)")
        return

    send_email(subject, text, html)

    # The slot first: this record is what keeps a later check from sending the
    # recap again. A few quick tries, then a way out that says so (the caller
    # must not run this script again for the slot).
    import time as _time
    for attempt in range(1, 4):
        try:
            mark_sent(args.session, started)   # this slot is done: later polls skip it
            break
        except OSError as e:
            failed = e
            _time.sleep(2)
    else:
        print(f"The recap WAS SENT, but that could not be recorded ({type(failed).__name__}: "
              f"{LAST_SENT_PATH}). Do not run it again for this slot.", file=sys.stderr)
        sys.exit(EXIT_SENT_NOT_RECORDED)

    # Then what was in it, so the next recap can skip those stories. Losing
    # this costs a repeated headline, not a repeated email.
    now = _time.time()
    for h in data["news"] + data["crypto"] + (data.get("watch") or []):
        sent[_key(h)] = now
    try:
        save_sent(sent)
    except OSError as e:
        print(f"  ! the recap went out and its slot is recorded, but the list of stories in it "
              f"could not be saved ({type(e).__name__}): the next recap may repeat some",
              file=sys.stderr)


if __name__ == "__main__":
    main()
