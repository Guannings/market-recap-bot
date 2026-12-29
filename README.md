# Market Recap Bot

![Python](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/status-active-brightgreen)

A standalone Python script that pulls **real** market data, then **auto-sends** an
HTML recap to your inbox via Gmail — no manual steps, runs free on GitHub Actions.

Each email opens with a **TL;DR snapshot** — headline gauges (S&P/Nasdaq/10Y/Brent/…)
and the day's **biggest movers** — then **leads with the market news that moved
things**, grouped by region (Global, United States, United Kingdom, Europe, Japan &
Korea, etc.), followed by the numbers: major indices, **Asia-Pacific**, FX, rates,
and commodities. Promotional listicles, crime/accident stories, and other non-market
noise are filtered out.

Each email carries a **crypto section** for BTC and ETH. The headlines come
from five English crypto desks (The Block, Decrypt, Bitcoin Magazine, CoinDesk,
Cointelegraph) and are kept only when they fit a story type: on-chain moves,
institutional flows, regulation & policy, protocol & upgrades, security. Price
action, courtroom drama and listicles are dropped. The US email then adds a
**Prices & On-chain** table: BTC, ETH and ETH/BTC with 1-day and 7-day change,
the Fear & Greed index, and for each coin the daily exchange net flow (coins
sent to exchanges minus coins withdrawn), the balance held on exchanges, and
MVRV, plus combined USDT + USDC supply. The Europe email shows one price line
instead, because the on-chain figures only update once a day. BTC, ETH/BTC and
Fear & Greed also join the US snapshot. With a `FRED_API_KEY` in `.env`, the US
email lists the US data releases due in the next 7 days ("Coming up").

Each email also carries an **Encryption Watch**: a short list answering one
question — has an agency (NSA, CISA, NIST, UK NCSC) said *which* cryptographic
algorithms are affected by the AI-driven discoveries, or has anyone published an
actual attack on the elliptic curves / RSA / lattice schemes in everyday use?
It reads the agencies' own feeds plus specialist security desks and working
cryptographers, keeps crypto-desk stories only when they are about the *fix*
(protocol upgrades, new signature schemes), and drops the price reaction. A
possible trigger is marked ⚠, moves the section to the top of the email and tags
the subject line; a quiet day says "Nothing new" in one line. The flag is a
keyword match, so it nominates candidates — it does not judge them.

**News selection is importance-ranked, not just chronological.** Every admitted
headline is scored — central-bank decisions, macro data (CPI/jobs/GDP), and
mega-cap news rank above generic filler — and near-duplicate stories (the same
event carried by several outlets) are collapsed to a single, strongest headline.

Two scheduled runs:

- **US session** — full recap after the US close (default).
- **Europe / UK session** — a UK & Europe-led recap after the European close
  (`--session europe`).

Source policy is hard-coded: **no China-based outlets, no X/Twitter as a source,
no Grok/xAI-generated content, no content farms.** (News *about* companies such as
Tesla or SpaceX is allowed.)

> [!IMPORTANT]
> **Not financial advice.** Informational/educational use only — see the full
> **Disclaimer and Terms of Use** at the bottom of this README.

---

## 1. Install

```bash
cd market-recap-bot
pip install -r requirements.txt
```

## 2. Configure Gmail auto-send

Gmail blocks plain password login, so you need a **16-character App Password**
(this is the supported way to auto-send — no drafts involved):

1. Enable 2-Step Verification: https://myaccount.google.com/security
2. Create an App Password: https://myaccount.google.com/apppasswords
3. Copy `.env.example` to `.env`, paste in your address + app password, then:

```bash
cp .env.example .env      # edit .env with your values
source .env
```

Or set `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, and `RECIPIENTS` as real
environment variables / secrets.

## 3. Run

```bash
python market_recap.py --dry-run                  # preview the US recap, nothing sent
python market_recap.py --session europe --dry-run # preview the UK/Europe recap
python market_recap.py --save out.html            # also save the HTML body
python market_recap.py                            # fetch + SEND the US recap
python market_recap.py --session europe           # fetch + SEND the UK/Europe recap
python market_recap.py --due                      # which session(s) are due now? (no network)
```

---

## 4. Schedule it (pick one)

The US market closes at **4:00pm ET**. In **GMT+8** that's roughly **4–5am**, so a
good slot is a **weekday morning, e.g. 7:30am GMT+8 (Tue–Sat)** — each run recaps
the US session that just closed.

### Option A — cron (Linux/macOS)
```cron
# 7:30am Tue–Sat, GMT+8 machine
30 7 * * 2-6 cd /path/to/market-recap-bot && source .env && /usr/bin/python3 market_recap.py >> recap.log 2>&1
```

### Option B — Windows Task Scheduler
Create a Basic Task → Daily 7:30am → Action: `python.exe` with argument
`C:\path\to\market_recap.py`. Set the env vars in the task or a wrapper `.bat`.

### Option C — GitHub Actions (free, runs in the cloud, no PC needed) — recommended
A ready workflow is included at `.github/workflows/recap.yml`. Push this folder to
a GitHub repo, then add three **repository secrets** (Settings → Secrets and
variables → Actions): `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `RECIPIENTS`.

It sends two recaps each weekday:

- after `23:30 UTC` Mon–Fri → the **US** recap (7:30am GMT+8, Tue–Sat).
- after `17:00 UTC` Mon–Fri → the **UK/Europe** recap (1:00am GMT+8 next day).

**Sending from a Mac instead (what this copy uses).** GitHub's scheduler kept
dropping the polls, so a spare Mac now does the sending and the GitHub schedule
is switched off (repo → Actions → *Market Recap Email* → ⋯ → *Disable workflow*;
leave it on and every recap arrives twice). On the Mac that should send:

```bash
bash mac/install.sh      # set up, or update after changing the bot
bash mac/status.sh       # jobs running? last check, last recap, what is due
bash mac/uninstall.sh    # stop sending from this Mac
```

- `install.sh` copies the bot to `~/Library/Application Support/market-recap-bot`,
  builds a private Python environment there (needs Python 3.10+), test-runs it
  without sending a recap, emails one short delivery test to `RECIPIENTS`
  (it refuses the `you@gmail.com` placeholder), and installs two per-user background
  jobs: one runs `mac/run_due.sh` every minute, one keeps the Mac awake on power.
  No admin password; nothing outside the home folder.
- The jobs run from that local copy, not from this folder, because macOS can
  block background jobs from Desktop/iCloud folders. **After editing the bot,
  run `install.sh` again** to push the change to the copy.
- Every minute `run_due.sh` asks `market_recap.py --due` which recap is due and
  sends it once (same slots and limits as below). Offline at that moment: it
  waits without using up an attempt. Three failed attempts: you get an alert
  email, one more round 30 minutes later, then that slot is dropped.
- The Mac must stay on, plugged in, logged in, lid open. Asleep or closed, the
  recap goes out on wake if it is still inside `MAX_LATE_HOURS`.
- Log: `~/Library/Logs/market-recap-bot.log` on that Mac.

**It polls instead of scheduling those two times directly.** GitHub's `schedule`
trigger is best-effort, and since late August 2026 it has been starting runs
hours late (this repo saw 5–21 hours) and dropping some. So the workflow runs
every 30 minutes (`7,37 * * * *`, plus one poll at each slot time), and each run asks the script which recap is
due *right now* (`python market_recap.py --due`). The first poll to arrive after
a slot sends that recap, once — the slot is recorded in `.last_sent.json` — and
every other poll exits in a few seconds without installing anything.

- A recap is still sent if the poll is late, up to `MAX_LATE_HOURS` (Europe 6h,
  US 10h); past that it is skipped rather than sent stale.
- A slot whose send keeps failing is retried on the next poll, then given up
  (`MAX_ATTEMPTS_PER_SLOT`), so a bad day produces two alerts, not twenty.
- Change the times in `SESSION_SLOTS_UTC` (UTC) in `market_recap.py`; the cron
  line does not need to change.
- Polling cannot beat GitHub entirely: if GitHub starts *no* run for an hour,
  the recap is an hour late. For exact timing, trigger the workflow from outside
  (`workflow_dispatch` with `session=us|europe`, e.g. `gh workflow run recap.yml
  -f session=us` from any real scheduler); a manual run marks its slot as sent,
  so the polls will not repeat it.

A keepalive step makes a tiny commit if the repo goes ~45 days without activity,
which stops GitHub from auto-disabling scheduled workflows after 60 days idle.

---

## How the numbers are computed

Percent change for indices, FX, and commodities:

$$\Delta\% = \frac{P_{\text{close}} - P_{\text{prev}}}{P_{\text{prev}}} \times 100$$

Yield moves (rates) are shown in basis points:

$$\Delta_{\text{bps}} = \left(y_{\text{close}} - y_{\text{prev}}\right) \times 100$$

## Customizing

- Edit the `US_INDICES`, `EU_INDICES`, `ASIA_INDICES`, `FX`, `RATES`,
  `COMMODITIES` lists in `market_recap.py` to add/remove tickers (Yahoo symbols).
- Add or remove news feeds in `NEWS_FEEDS`.
- Block more sources: put a **domain** in `BLOCKED_DOMAINS` (matched on the
  hostname boundary, so `t.co` does not also block `decrypt.co` or `ft.com`) and
  a publisher **name or URL-path fragment** in `BLOCKED_SOURCE_SUBSTRINGS`.
  Extend `JUNK_PATTERNS` / `NOISE_PATTERNS` to drop more low-value headline
  templates.
- Region and company keywords (`GLOBAL_KEYWORDS`, `REGION_KEYWORDS`,
  `COMPANY_REGION`) match **whole words**, so add plurals and adjectives
  explicitly (`"pound", "pounds"`).
- Encryption Watch: feeds are in `WATCH_OFFICIAL_FEEDS` / `WATCH_EXPERT_FEEDS`,
  the gates in the `WATCH_*` term lists, the per-kind caps in `WATCH_CAPS`.
  Switch the whole section off with `ENCRYPTION_WATCH=0` — as an environment
  variable locally, or as a repository **variable** (Settings → Secrets and
  variables → Actions → Variables) for the scheduled runs.
- Tune the ranking: `HIGH_IMPACT_TERMS`, `MED_IMPACT_TERMS`, and `BIGCAP_TERMS`
  feed `score_headline()`; `_near_dupe()` controls how aggressively duplicate
  stories are merged.
- Pick which gauges lead the TL;DR in `SNAPSHOT_GAUGES` (crypto ones in
  `SNAPSHOT_CRYPTO`).
- Crypto news: desks are in `CRYPTO_FEEDS`; a headline's story type is decided
  by `crypto_kind()` from the `CRYPTO_*_TERMS` lists, and each type has a cap
  in `CRYPTO_KIND_CAPS`. `CRYPTO_ASSET_TERMS` also keeps crypto out of the
  general news, so widen `CRYPTO_DESK_TERMS` instead when a crypto story is
  being missed.
- Crypto numbers: tickers in `CRYPTO_QUOTES`, on-chain metrics in
  `ONCHAIN_METRICS`, calendar releases in `CALENDAR_RELEASES`. Every source is
  optional: one that fails is left out and the recap is still sent. Switch the
  whole numbers block off with `CRYPTO_MARKET=0`.

## Tests

Pure logic (region classification, the news admit/reject gate, the source
blocklist, importance scoring, near-duplicate detection, the encryption-watch
gates and ranking, the which-recap-is-due scheduling, movers/formatting) is
covered by an offline
test suite — no network, no email:

```bash
pip install -r requirements-dev.txt
pytest -q
```

These run automatically in the `validate` workflow on every PR, before the live
`--dry-run` smoke tests.

## Notes

- Market data: Yahoo Finance (via `yfinance`). Headlines: reputable finance RSS.
- On-chain data: Coin Metrics community API (no key; a day's figures appear a
  couple of hours after 00:00 UTC and are preliminary). Fear & Greed index:
  alternative.me (no key). US release dates: FRED, St. Louis Fed (needs
  `FRED_API_KEY`; without it the list is left out).
- The script never sends if `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` are missing.
- Keep your `.env` private — never commit it. (`.gitignore` already excludes it;
  use GitHub secrets for Option C.)

====================================================================================

# **🛠️ Development Methodology**

**The system design — regional news classification, the source-integrity policy, the two-session (US / UK-Europe) scheduling model, and the self-healing CI repair loop — was conceptualized and architected by the author.**

This project was built using an AI-Accelerated Workflow.

Large Language Models were used to accelerate syntax generation and boilerplate implementation, keeping the focus on the engineering decisions that define the project: operational reliability (retries, graceful degradation, and failure alerting over silent breakage), the safety boundaries of the automated repair loop (a validated, gated auto-merge rather than blind self-modification of a credential-holding service), and the editorial rules governing which sources and stories are admitted into the recap.

====================================================================================

# **⚠️ Disclaimer and Terms of Use**

**1. Educational Purpose Only**

This software is for educational and research purposes only and was built as a personal project by a student, PARVAUX, studying at National Chengchi University (NCCU). It is not intended to be a source of financial advice, and the author is not a registered financial advisor. The data aggregation, regional classification, and headline-filtering techniques implemented herein are demonstrations of practical concepts and should not be construed as a recommendation to buy, sell, or hold any specific security or asset class.

**2. No Financial Advice**

Nothing in this repository or in the emails it generates constitutes professional financial, legal, or tax advice. Investment decisions should be made based on your own research and consultation with a qualified financial professional.

**3. Data Accuracy and Limitations**

a. Third-Party Sources: Market data is fetched from public APIs (e.g., Yahoo Finance) and headlines from third-party RSS feeds. This data may be delayed, inaccurate, or incomplete.

b. Automated Selection: Headlines are filtered and grouped by region algorithmically using keyword matching. This process is imperfect and may misclassify, omit, or surface irrelevant stories. The recap is not an exhaustive account of market events.

c. Timing: "Close" figures reflect the most recent completed session available from the data source at runtime and may differ from official end-of-day values.

**4. Risk of Loss**

All investments involve risk, including the possible loss of principal. Past performance and historical data referenced in any headline are not indicative of future results. You are solely responsible for any actions you take based on this information.

**5. "AS-IS" SOFTWARE WARRANTY**

**THIS SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NON-INFRINGEMENT. IN NO EVENT SHALL THE AUTHOR OR COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES, OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT, OR OTHERWISE, ARISING FROM, OUT OF, OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.**

**BY USING THIS SOFTWARE, YOU AGREE TO ASSUME ALL RISKS ASSOCIATED WITH YOUR INVESTMENT DECISIONS, RELEASING THE AUTHOR (PARVAUX) FROM ANY LIABILITY REGARDING YOUR FINANCIAL OUTCOMES.**

====================================================================================

# **License**

Released under the [MIT License](LICENSE).
