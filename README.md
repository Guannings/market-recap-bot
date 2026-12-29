# Market Recap Bot

![Python](https://img.shields.io/badge/python-3.12-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/status-active-brightgreen)

A standalone Python script that pulls **real** market data, then **auto-sends** an
HTML recap to your inbox via Gmail, twice each weekday, with no manual steps. A Mac
that stays on does the sending for this copy; cron or GitHub Actions work too (see
[Schedule it](#4-schedule-it-pick-one)).

Each email opens with a **TL;DR snapshot** — headline gauges (S&P/Nasdaq/10Y/Brent/…)
and the day's **biggest movers** — then **leads with the market news**, grouped by
region (Global, United States, United Kingdom, Europe, Japan & Korea, China, Taiwan
& India, Middle East, Australia, Other), followed by the numbers: major indices,
**Asia-Pacific**, FX, rates, and commodities. Promotional listicles, crime/accident
stories, and other non-market noise are filtered out.

**Every figure belongs to the day in the date line, or says which day it is from.**
A row is the close of that day only once its own market's session has ended.
Otherwise the row is marked: *still trading*, *just closed* (the figure may not be
final yet), or, when that market had no session that day (a holiday there), the
day of its last close, as in *close of Thu 24 Dec*. See [What each figure is](#what-each-figure-is).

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

A coin's "1-day" change is the change since 00:00 UTC, its last daily close. Each
of these figures is shown only while it is current: the on-chain rows carry their
date and are dropped when more than 4 days old, a Fear & Greed reading is shown
only if it is today's or yesterday's, and a price whose newest daily bar is not
today's is marked with that day. "Coming up" starts tomorrow once New York has
closed, so it does not list a release that is already out.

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

**News selection is ranked, not just chronological.** Every admitted headline gets
a keyword score: 6 points for a market-wrap title, 3 for each central-bank,
macro-data or big-move term (CPI, payrolls, GDP, "rate cut", "selloff"), 1.5 for
each company-news term (earnings, merger), 1 for each very large company's name in
it (a list of 18 names; Alphabet and Google are both on it), and up to 2 for
freshness. Near-duplicate stories (the same event carried by
several outlets) are collapsed to the highest-scored headline. The score counts
words; it does not measure what moved a market.

Two scheduled runs:

- **US session** — full recap after the US close (default).
- **Europe / UK session** — a UK & Europe-led recap after the European close
  (`--session europe`).

Source policy is hard-coded: **no China-based outlets, no X/Twitter as a source,
no Grok/xAI-generated content, no content farms.** (News *about* companies such as
Tesla or SpaceX is allowed.) The policy looks at who published a story (the site in
its link and the publisher its feed names), not at its headline: a story from an
allowed outlet that mentions a blocked one is kept. A link that only wraps a
blocked site (a redirect, an AMP or archived copy) is read through to that site,
and any site under `.cn` counts as China-based.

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

A `--dry-run` sends nothing and writes nothing: the two state files are left as
they are.

---

## 4. Schedule it (pick one)

The US market closes at **4:00pm ET**. In **GMT+8** that's roughly **4–5am**, so a
good slot is a **weekday morning, e.g. 7:30am GMT+8 (Tue–Sat)** — each run recaps
the US session that just closed.

### Option A — cron (Linux/macOS)
```cron
# 7:30am Tue–Sat, GMT+8 machine
30 7 * * 2-6 cd /path/to/market-recap-bot && . ./.env && /usr/bin/python3 market_recap.py >> recap.log 2>&1
```
(`. ./.env` and not `source .env`: cron runs `/bin/sh`, which on Debian and Ubuntu
has no `source`.)

### Option B — Windows Task Scheduler
Create a Basic Task → Daily 7:30am → Action: `python.exe` with argument
`C:\path\to\market_recap.py`. Set the env vars in the task or a wrapper `.bat`.

### Option C — GitHub Actions (free, runs in the cloud, no PC needed)
A ready workflow is included at `.github/workflows/recap.yml`. Push this folder to
a GitHub repo, then add three **repository secrets** (Settings → Secrets and
variables → Actions): `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `RECIPIENTS`.

It sends two recaps each weekday:

- after `23:30 UTC` Mon–Fri → the **US** recap (7:30am GMT+8, Tue–Sat).
- after `17:00 UTC` Mon–Fri → the **UK/Europe** recap (1:00am GMT+8 next day).

**It polls instead of scheduling those two times directly.** GitHub's `schedule`
trigger is best-effort (the measured record is
[below](#how-late-githubs-scheduler-ran)). So the workflow runs every 30 minutes
(`7,37 * * * *`, plus one poll at each slot time), and each run asks the script
which recap is due *right now* (`python market_recap.py --due`). The first poll to
arrive after a slot sends that recap, once — the slot is recorded in
`.last_sent.json` — and every other poll exits in a few seconds without installing
anything.

- A recap is still sent if the poll is late, up to `MAX_LATE_HOURS` (Europe 6h,
  US 10h); past that it is skipped rather than sent stale. A bot that is being
  switched on (no send on record, or none in the last 4 days) only sends a slot
  less than 2 hours old, so turning it on mid-day does not fire an old recap.
- A slot whose send keeps failing is retried on the next poll, then given up
  (`MAX_ATTEMPTS_PER_SLOT`), so a bad day produces two alerts, not twenty.
- Change the times in `SESSION_SLOTS_UTC` (UTC) in `market_recap.py`; the cron
  line does not need to change.
- Polling cannot beat GitHub entirely: if GitHub starts *no* run for an hour,
  the recap is an hour late. For exact timing, trigger the workflow from outside
  (`workflow_dispatch` with `session=us|europe`, e.g. `gh workflow run recap.yml
  -f session=us` from any real scheduler); a run from 10 minutes before a slot
  onwards counts as that slot's send, so the polls will not repeat it.
- The record of what was sent lives in the repository (`.last_sent.json`,
  `.sent_news.json`), and the workflow pushes it to `main`. Each attempt is
  counted and pushed *before* anything is sent. If the repository refuses that
  push (a branch protected against it), nothing is sent and every poll fails
  with an alert while a slot is due: allow the push, or leave the workflow off.

A keepalive step makes a tiny commit if the repo goes ~45 days without activity,
which stops GitHub from auto-disabling scheduled workflows after 60 days idle.

The failure alert is a step of the same job. A run that GitHub never starts, or
starts without giving it a machine, runs no step and so sends no alert.

#### How late GitHub's scheduler ran

Measured on this repository's public run list, 253 runs from 23 June to
7 December 2026:

- **Two fixed times** (17:00 and 23:30 UTC, to 3 December): GitHub started 234
  runs for the 236 slots. 200 of the 234 started more than an hour after their
  slot. The median was at least 2 h 04 min; by month it went from 47 min in
  August, the lowest, to 4 h 52 min in November. The latest run started at least
  14.8 hours late.
- **Polling** (4 to 7 December): the cron lines asked for 161 runs in 79.5
  hours. GitHub started 13. The first two of them started 12.1 and 16.4 hours
  after the last fixed slot, so they may be late runs of the old lines.
- 246 of the 247 scheduled runs succeeded once started. The other one, on
  6 August, was never given a machine.

The list does not say which slot a run belongs to, so each run is measured
against the latest slot before it, which can only understate the delay: these are
lower bounds. A run's log says more: it shows which of the two cron lines started
the run. GitHub keeps logs for 90 days, and on 29 December it still had them for
92 of these runs (30 September to 3 December). Measured against the latest slot
of its own time, each of the 92 started more than an hour late, the median at
least 4 h 27 min and the latest at least 22.7 hours. Whether the two slots without
a run were dropped, or their runs started after the switch to polling, the record
cannot say. Recompute all of it with `python schedule_record/schedule_record.py`
(the list and the cron lines as saved on 29 December 2026 are next to the script).

#### The repair loop

When the scheduled workflow fails, `autofix.yml` opens an issue for GitHub's
Copilot agent, and `validate.yml` checks the pull request the agent opens: the
offline tests, then both recaps in `--dry-run`. A person merges it. Nothing is
merged by itself.

- One issue is open at a time: while it is, a further failed run is a comment on
  it. (Under polling a fault outside the send would fail at every poll.)
- `validate.yml` runs for every pull request, with a read-only token and no
  secret. It runs from the pull request itself, so a pull request can change its
  own checks: the person who merges reads the diff as well as the result.
- The issue is opened with the secret `AUTOFIX_PAT` when there is one, otherwise
  with the workflow's own token (the workflow's note says the agent may then not
  start). The merge step that was removed used the same secret; opening an issue
  is all this workflow does with it.

The loop has run once, in a trial on 23 June 2026 with a failure put in on
purpose. The issue was opened, the agent's pull request followed within a minute
and its checks passed at 09:21 UTC; the automatic merge step that existed then
failed, and the pull request was merged by hand at 09:27. The scheduled failure
of 6 August ran no step, so it started neither the alert nor the loop. The
automatic merge was taken out in December 2026: a pull request could change the
tests and the checks it had to pass, on a branch whose scheduled job holds a mail
login.

### Option D — a Mac that stays on (what this copy uses)
GitHub started the scheduled runs hours late and skipped most of the polls (the
record is [above](#how-late-githubs-scheduler-ran)), so a spare Mac now does the
sending and the GitHub schedule has been switched off since 7 December 2026 (repo →
Actions → *Market Recap Email* → ⋯ → *Disable workflow*; leave it on and every
recap arrives twice). On the Mac that should send:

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
  sends it once (same slots and limits as in Option C). Offline at that moment: it
  waits without using up an attempt. Three failed attempts: you get an alert
  email, one more round 30 minutes later, then that slot is dropped.
- The Mac must stay on, plugged in, logged in, lid open. Asleep or closed, the
  recap goes out on wake if it is still inside `MAX_LATE_HOURS`.
- If the bot cannot write its record of what it has sent (a full disk, changed
  permissions on its folder), it sends nothing: a recap it cannot record would
  stay due and go out again every minute. You get one alert, and the Mac looks
  again 12 hours later.
- Log: `~/Library/Logs/market-recap-bot.log` on that Mac.
- Nothing watches the Mac itself. If it is switched off, or asleep past the
  limit, no recap is sent and no alert either: the alert email comes from the
  same Mac. `bash mac/status.sh` shows when it last checked.
- The job's name (`com.guannings.market-recap-bot`) and the address a first
  install reads the already-sent record from are this repository's. In a fork,
  change `LABEL` and `STATE_URL` at the top of the `mac/` scripts.

---

## What each figure is

A recap is about one day, the one in its date line: the day of the slot it was sent
for. Yahoo's newest daily bar is the latest *price*, of whatever day that market is
in by then. So each row takes the newest bar dated on or before the recap's day,
and an index row is then checked against its own market's clock (`MARKET_CLOSE`:
time zone and end of the regular session).

| The row says | It means |
|---|---|
| nothing | the close of the recap's day |
| *still trading* | the session is under way: the price when the email was sent |
| *just closed* | the session ended less than 90 minutes ago, and the figure may not be final yet: at the bell it is the last traded value, the official close replaces it later, and Yahoo shows most indices 15 to 20 minutes late |
| *close of Thu 24 Dec* | an earlier close: the market had no session on the recap's day (a holiday there), or its figure for that day did not arrive |

A table's heading says "(close)" only when every row under it is one. FX,
commodities and crypto trade around the clock: their row is the last price of the
recap's day so far, and it is dated like the others when they have no bar of that
day (futures on 25 December).

The movers line lists rows of the recap's day only: a rise as a gainer, a fall as a
loser, so a list can be shorter than three or missing, and a mover that is still
trading says so.

A recap that goes out late (up to `MAX_LATE_HOURS`) shows the same day's figures as
one sent on time. It does not pick up the next morning's Asian closes, and in summer
the FX rows of the US recap are the recap's day, not the new London day that began
half an hour earlier.

The date line and the subject say what the session's own markets did that day. On
a holiday there they say the markets were shut, and the tables show the last close
with its day; there is no holiday calendar, the date on the bar says it. For a run
by hand in mid-session they say *still trading*. The US recap names a European
session only when a European index has a bar of that day.

Two limits. The closing times are a table in the script, checked against Yahoo's
own session times and 5-minute bars on 29 December 2026. The bot cannot see the
moment Yahoo replaces the last traded value with the official close, so the 90
minutes are an allowance. They are longer than what was seen: on 3 December 2026
the five European figures a run printed 15 minutes after the bells all differ
from that day's closes; on 28 December Yahoo's own time on the final figure was
30 minutes after the bell for the DAX, 35 for the CAC 40 and 76 for the Nasdaq
Composite. And early closes (half-days) are not known to the bot: on such a day a
row can say *still trading* until the usual closing time.

**The Europe recap in winter.** Its slot, 17:00 UTC, is half an hour after the
European bells in winter and an hour and a half after them in summer. So from
late October to late March the European rows of an on-time Europe recap read
*just closed*: they are the figures Yahoo holds at that minute, and those were not
the final ones on the days checked. For final closes in winter,
set the Europe slot in `SESSION_SLOTS_UTC` to 18:00 UTC.

Percent change for indices, FX, and commodities, where $P$ is the row's figure and
$P_{\text{prev}}$ the daily close before it:

$$\Delta\% = \frac{P - P_{\text{prev}}}{P_{\text{prev}}} \times 100$$

Yield moves (rates) are shown in basis points:

$$\Delta_{\text{bps}} = \left(y - y_{\text{prev}}\right) \times 100$$

## Customizing

- Edit the `US_INDICES`, `EU_INDICES`, `ASIA_INDICES`, `FX`, `RATES`,
  `COMMODITIES` lists in `market_recap.py` to add/remove tickers (Yahoo symbols).
  An index or yield also needs its market's time zone and closing time in
  `MARKET_CLOSE` (a test fails without it).
- Add or remove news feeds in `NEWS_FEEDS`.
- Block more sources: put a **domain** in `BLOCKED_DOMAINS` (matched on the
  hostname boundary, so `t.co` does not also block `decrypt.co` or `ft.com`), a
  whole country ending in `BLOCKED_HOST_ENDINGS`, a publisher's name **as its
  site writes it** in `BLOCKED_SOURCE_SUBSTRINGS` (`globaltimes`), its name **in
  words** in `BLOCKED_PUBLISHER_NAMES` (`global times`, matched as whole words in
  the publisher a feed gives) and a **section of a site** in
  `BLOCKED_PATH_PARTS`.
  Extend `JUNK_PATTERNS` / `NOISE_PATTERNS` to drop more low-value headline
  templates.
- Region and company keywords (`GLOBAL_KEYWORDS`, `REGION_KEYWORDS`,
  `COMPANY_REGION`) match **whole words**, so add plurals and adjectives
  explicitly (`"pound", "pounds"`). A word that is also an ordinary word or
  another name goes in `REGION_PATTERNS`, in the one reading that is meant
  ("China" with a capital, not a china shop; "yuan" the currency, not a
  surname). China, Taiwan & India takes only the stories nothing else placed:
  one that also names the US, Europe or a company from there stays under that
  region, as it did before.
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
  whole numbers block off with `CRYPTO_MARKET=0`. For the scheduled runs on
  GitHub, `CRYPTO_MARKET` is a repository **variable** like `ENCRYPTION_WATCH`,
  and `FRED_API_KEY` a repository **secret**.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

The suite is offline. Before every test a guard (`tests/conftest.py`) refuses the
ways out of the machine: Python's sockets, the price library (which fetches with
libcurl and never touches those sockets), urllib's opener and the mail classes. It
points the two record files at a temporary folder and takes the mail settings out
of the environment, so a test cannot send an email or change what the next recap
skips. The guard has tests of its own, which try each way out. The suite covers:

- the pure logic: regions, the news admit/reject gate, the source policy, scoring,
  near-duplicates, the encryption-watch gates and ranking, which recap is due;
- what each figure is called, with the clock held still: an ordinary day,
  mid-session, the minutes after a bell, a weekend, summer time;
- the recap's day: a recap sent the next morning, a holiday at home and one
  elsewhere, a run by hand in mid-session, the movers by sign;
- the Gmail login: a recording stand-in checks that the connection verifies the
  server, and that no address is printed;
- the records: nothing is sent when the record cannot be written, and a file is
  replaced whole or left as it was;
- the two jobs as they are in this repository: `mac/run_due.sh` and the
  workflow's steps are run with stand-ins for Python, `sleep`, `gh` and GitHub
  (a local repository), so that no mail and no network are involved;
- the workflows as text: what may start them, what they may run, that nothing
  merges, that every login to Gmail checks the server;
- the crypto figures' dates and the notices the data sources ask for;
- the whole run, from the command line to the email and the record files, with
  Yahoo, the feeds and Gmail replaced;
- this page: its figures are held against the code and the saved run list.

They run in the `validate` workflow on every pull request, before the live
`--dry-run` smoke tests. `mac/install.sh` is not run by any test (it installs
background jobs and sends a delivery test): it is read, parsed and its Python
compiled.

## Notes

- Market data: Yahoo Finance (via `yfinance`). Headlines: reputable finance RSS.
- On-chain data: Coin Metrics community API (no key; a day's figures appear a
  couple of hours after 00:00 UTC and are preliminary). Coin Metrics' public data
  repository gives the licence of its community data as CC BY-NC 4.0: credit
  them, and no commercial use.
- Fear & Greed index: alternative.me (no key). Its terms ask for the source to be
  named with the figure, which the email does.
- US release dates: FRED, St. Louis Fed (needs `FRED_API_KEY`; without it the
  list is left out). With it, the email carries the sentence FRED's API terms
  require: "This product uses the FRED® API but is not endorsed or certified by
  the Federal Reserve Bank of St. Louis."
- The script never sends if `GMAIL_ADDRESS` / `GMAIL_APP_PASSWORD` are missing.
  With `RECIPIENTS` unset or empty the recap goes to `GMAIL_ADDRESS` alone.
- The two record files are replaced whole (written beside the old one, then
  renamed), so a run that is cut short cannot leave an empty record.
- The Gmail login is made over a connection that checks the server's certificate
  (Python's `smtplib.SMTP_SSL` checks nothing unless it is given a context). The
  check needs a list of certificate authorities. A Python that has none (the
  python.org installer for macOS, until its "Install Certificates" step is run)
  gets the list that comes with `certifi`; the feeds and the crypto sources are
  read with the same settings.
- A run prints how many recipients a recap went to, never an address: on GitHub
  the log of a run is public.
- Keep your `.env` private — never commit it. (`.gitignore` already excludes it;
  use GitHub secrets for Option C.)

====================================================================================

# **🛠️ Development Methodology**

**The system design — regional news classification, the source-integrity policy, the two-session (US / UK-Europe) scheduling model, and the CI repair loop — was conceptualized and architected by the author.**

This project was built using an AI-Accelerated Workflow.

Large Language Models were used to accelerate syntax generation and boilerplate implementation, keeping the focus on the engineering decisions that define the project: operational reliability (retries, graceful degradation, and failure alerting over silent breakage), the safety boundaries of the automated repair loop (a suggested fix that is checked and then merged by a person, rather than self-modification of a credential-holding service), and the editorial rules governing which sources and stories are admitted into the recap.

====================================================================================

# **⚠️ Disclaimer and Terms of Use**

**1. Educational Purpose Only**

This software is for educational and research purposes only and was built as a personal project by a student, PARVAUX, studying at National Chengchi University (NCCU). It is not intended to be a source of financial advice, and the author is not a registered financial advisor. The data aggregation, regional classification, and headline-filtering techniques implemented herein are demonstrations of practical concepts and should not be construed as a recommendation to buy, sell, or hold any specific security or asset class.

**2. No Financial Advice**

Nothing in this repository or in the emails it generates constitutes professional financial, legal, or tax advice. Investment decisions should be made based on your own research and consultation with a qualified financial professional.

**3. Data Accuracy and Limitations**

a. Third-Party Sources: Market data is fetched from public APIs (e.g., Yahoo Finance) and headlines from third-party RSS feeds. This data may be delayed, inaccurate, or incomplete.

b. Automated Selection: Headlines are filtered and grouped by region algorithmically using keyword matching. This process is imperfect and may misclassify, omit, or surface irrelevant stories. The recap is not an exhaustive account of market events.

c. Timing: Figures are the data source's latest daily bars at run time. A row is presented as a close only once its market's session has ended, and it may still differ from the official end-of-day value.

**4. Risk of Loss**

All investments involve risk, including the possible loss of principal. Past performance and historical data referenced in any headline are not indicative of future results. You are solely responsible for any actions you take based on this information.

**5. "AS-IS" SOFTWARE WARRANTY**

**THIS SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE, AND NON-INFRINGEMENT. IN NO EVENT SHALL THE AUTHOR OR COPYRIGHT HOLDER BE LIABLE FOR ANY CLAIM, DAMAGES, OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT, OR OTHERWISE, ARISING FROM, OUT OF, OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.**

**BY USING THIS SOFTWARE, YOU AGREE TO ASSUME ALL RISKS ASSOCIATED WITH YOUR INVESTMENT DECISIONS, RELEASING THE AUTHOR (PARVAUX) FROM ANY LIABILITY REGARDING YOUR FINANCIAL OUTCOMES.**

====================================================================================

# **License**

Released under the [MIT License](LICENSE).
