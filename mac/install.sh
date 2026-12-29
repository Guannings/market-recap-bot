#!/bin/bash
# Market recap — set up (or update) the Mac that sends the recaps.
#
#     bash install.sh
#
# Run it on the Mac that should do the sending, from wherever this folder is
# (an iCloud Desktop is fine). Run it again after changing the bot: it re-copies.
#
# What it does — everything inside your home folder, no admin password:
#   1. copies the bot to  ~/Library/Application Support/market-recap-bot
#      (macOS privacy rules can block background jobs from Desktop and iCloud
#      folders, and iCloud may offload files, so the jobs run from a local copy)
#   2. builds a private Python environment there and installs the two libraries
#   3. test-runs the bot once without sending a recap, then sends ONE short
#      delivery-test email to the recipients in .env, so a wrong address shows
#      up now and not at 2 a.m.
#   4. installs two background jobs for your user account:
#        com.guannings.market-recap-bot        every minute: is a recap due? send it
#        com.guannings.market-recap-bot.awake  keeps the Mac awake while on power
#
# Check it with:  bash status.sh        Undo it with:  bash uninstall.sh

set -eu

LABEL="com.guannings.market-recap-bot"
SRC="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$HOME/Library/Application Support/market-recap-bot"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs"
STATE_URL="https://raw.githubusercontent.com/Guannings/market-recap-bot/main"

step() { printf '\n== %s\n' "$*"; }
die()  { printf '\nSTOPPED: %s\n' "$*" >&2; exit 1; }

[ "$(uname -s)" = "Darwin" ] || die "This installer is for macOS."

# ---------------------------------------------------------------------------
step "1/5  Checking the bot's files in $SRC"
NEEDED="market_recap.py requirements.txt .env mac/run_due.sh"
for f in $NEEDED; do                 # ask iCloud for anything not downloaded yet
  if [ ! -s "$SRC/$f" ] && command -v brctl >/dev/null 2>&1; then
    brctl download "$SRC/$f" >/dev/null 2>&1 || true
  fi
done
WAITED=0
while :; do
  MISSING=""
  for f in $NEEDED; do [ -s "$SRC/$f" ] || MISSING="$MISSING $f"; done
  [ -z "$MISSING" ] && break
  [ "$WAITED" -ge 60 ] && break
  sleep 2
  WAITED=$((WAITED + 2))
done
[ -z "$MISSING" ] || die "not found:$MISSING
If this folder is in iCloud, open it in Finder, right-click it and choose
Download Now (Télécharger maintenant), wait for the cloud icons to go, and run
this again. .env holds the Gmail login: if iCloud never brings it over, copy it
from the other Mac yourself."
echo "all there"

# Who gets the recaps? The address left over from .env.example does not exist,
# so every recap sent to it bounces. Refuse it, and show the real list.
TO="$( set -a
       # shellcheck disable=SC1091
       . "$SRC/.env" >/dev/null 2>&1 || true
       printf '%s' "${RECIPIENTS:-${GMAIL_ADDRESS:-}}" )"
case "$TO" in
  "") die ".env has no RECIPIENTS (and no GMAIL_ADDRESS to fall back on)." ;;
  *you@gmail.com*) die "RECIPIENTS in .env is still the placeholder ($TO).
Put the address that should receive the recaps on the RECIPIENTS line of
$SRC/.env
and run this again. (If you already changed it on another Mac, iCloud has not
brought the change here yet: wait a minute and run this again.)" ;;
esac
echo "recaps will go to: $TO"

# ---------------------------------------------------------------------------
step "2/5  Finding Python 3.10 or newer"
PY=""
for c in python3.13 python3.12 python3.11 python3.14 python3.10 python3 \
         /opt/homebrew/bin/python3 /usr/local/bin/python3 \
         /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
         "$HOME/miniconda3/bin/python3" "$HOME/miniforge3/bin/python3" \
         "$HOME/anaconda3/bin/python3" \
         /opt/miniconda3/bin/python3 /opt/anaconda3/bin/python3; do
  p="$(command -v "$c" 2>/dev/null || true)"
  [ -n "$p" ] || continue
  # /usr/bin/python3 is only a placeholder until Apple's developer tools are installed.
  if [ "$p" = "/usr/bin/python3" ] && ! xcode-select -p >/dev/null 2>&1; then continue; fi
  if "$p" -c 'import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    PY="$p"
    break
  fi
done
[ -n "$PY" ] || die "no Python 3.10 or newer on this Mac.
Install the macOS installer from https://www.python.org/downloads/ (3.12 or
3.13), then run this again."
echo "using $PY ($("$PY" -V 2>&1))"

# ---------------------------------------------------------------------------
step "3/5  Copying the bot to $RUN"
mkdir -p "$RUN" "$AGENTS" "$LOGS"
cp "$SRC/market_recap.py" "$SRC/requirements.txt" "$RUN/"
cp "$SRC/mac/run_due.sh" "$RUN/run_due.sh"
cp "$SRC/.env" "$RUN/.env"
chmod 600 "$RUN/.env"
if [ ! -f "$RUN/.last_sent.json" ]; then
  # First install: take the record this repository holds, so a headline GitHub
  # already sent is not sent again. (A last-send record more than four days old
  # counts as a fresh start: only a slot under two hours old is then sent.)
  for f in .sent_news.json .last_sent.json; do
    if curl -fsSL --max-time 20 "$STATE_URL/$f" -o "$RUN/$f.new" 2>/dev/null \
       && "$PY" -c 'import json, sys; json.load(open(sys.argv[1]))' "$RUN/$f.new" 2>/dev/null; then
      mv "$RUN/$f.new" "$RUN/$f"
      echo "$f: latest copy from GitHub"
    else
      rm -f "$RUN/$f.new"
      if [ -s "$SRC/$f" ]; then
        cp "$SRC/$f" "$RUN/$f"
        echo "$f: copy from this folder"
      else
        echo "$f: starting empty"
      fi
    fi
  done
else
  echo "keeping this Mac's own record of what was already sent"
fi

# ---------------------------------------------------------------------------
step "4/5  Building the Python environment (a few minutes the first time)"
VPY="$RUN/.venv/bin/python"
if [ ! -x "$VPY" ] || ! "$VPY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
  rm -rf "$RUN/.venv"
  "$PY" -m venv "$RUN/.venv"
fi
"$VPY" -m pip install --quiet --disable-pip-version-check --upgrade pip >/dev/null 2>&1 || true
"$VPY" -m pip install --quiet --disable-pip-version-check -r "$RUN/requirements.txt" \
  || die "installing the libraries failed (pip's message is above). No background job was installed."
echo "libraries installed"

cd "$RUN"
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1
"$VPY" market_recap.py --due >/dev/null || die "the bot does not start with this Python."
# The Gmail login checks the server's certificate, which takes a list of
# certificate authorities. The python.org Python has none until its "Install
# Certificates" step is run; the bot then uses the list that came with the
# libraries. With neither, no recap and no alert could be sent.
"$VPY" -c 'import sys, market_recap as m; sys.exit(0 if m.gmail_tls().cert_store_stats().get("x509_ca") else 1)' \
  || die "this Python knows no certificate authorities, so Gmail's certificate cannot be checked and nothing could be sent.
If it is the python.org Python, open /Applications/Python 3.x and run \"Install Certificates.command\", then run this again."
echo "test run without sending (about a minute)..."
if "$VPY" market_recap.py --dry-run > "$RUN/.install_test.txt" 2>&1; then
  rm -f "$RUN/.install_test.txt"
  echo "test run: OK"
else
  tail -n 15 "$RUN/.install_test.txt"
  die "the test run failed (its last lines are above). No background job was installed."
fi

set -a
# shellcheck disable=SC1091
. "$RUN/.env"
set +a
if [ -z "${GMAIL_ADDRESS:-}" ] || [ -z "${GMAIL_APP_PASSWORD:-}" ]; then
  die ".env has no GMAIL_ADDRESS / GMAIL_APP_PASSWORD."
fi
GMAIL_OK=1
"$VPY" - <<'PYEOF' || GMAIL_OK=0
import os
import smtplib
import socket
import ssl
import sys
from email.mime.text import MIMEText

import market_recap as m

sender = os.environ["GMAIL_ADDRESS"]
to = m.recipient_list(sender)          # the bot's own reading: RECIPIENTS, or the sender when that is empty
host = socket.gethostname()
msg = MIMEText(
    f"This is the delivery test the installer sends from {host}.\n\n"
    "If you are reading it in the inbox that should get the market recaps, "
    "delivery works: the recaps will arrive here.\n\n"
    "If the installer said it sent this and it never arrived, the RECIPIENTS "
    "line in .env is wrong.",
    "plain", "utf-8")
msg["Subject"] = f"Delivery test from the recap bot ({host})"
msg["From"] = sender
msg["To"] = ", ".join(to)
try:
    # The bot's own TLS settings: the server's certificate is checked before the login.
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=m.gmail_tls()) as server:
        server.login(sender, os.environ["GMAIL_APP_PASSWORD"])
        server.sendmail(sender, to, msg.as_string())
except ssl.SSLCertVerificationError as e:
    print("This Mac could not check Gmail's certificate (nothing was sent to it):", e.verify_message)
    sys.exit(1)
except smtplib.SMTPAuthenticationError:
    print("Gmail refused the login: check GMAIL_ADDRESS and GMAIL_APP_PASSWORD in .env")
    sys.exit(1)
except Exception as e:  # noqa: BLE001
    print("The delivery test failed:", type(e).__name__, m._no_addresses(e))
    sys.exit(1)
print("Gmail login: OK")
print("delivery test sent to:", ", ".join(to), "(check that inbox)")
PYEOF

# ---------------------------------------------------------------------------
step "5/5  Installing the background jobs"
"$VPY" - "$AGENTS" "$LABEL" "$RUN" "$LOGS" <<'PYEOF'
import os
import plistlib
import sys

agents, label, run, logs = sys.argv[1:5]
launchd_log = os.path.join(logs, "market-recap-bot.launchd.log")
jobs = {
    label: {
        "Label": label,
        "ProgramArguments": ["/bin/bash", os.path.join(run, "run_due.sh")],
        "WorkingDirectory": run,
        "StartInterval": 60,
        "RunAtLoad": True,
        "StandardOutPath": launchd_log,
        "StandardErrorPath": launchd_log,
    },
    label + ".awake": {
        "Label": label + ".awake",
        "ProgramArguments": ["/usr/bin/caffeinate", "-s"],
        "KeepAlive": True,
        "RunAtLoad": True,
    },
}
for name, body in jobs.items():
    with open(os.path.join(agents, name + ".plist"), "wb") as f:
        plistlib.dump(body, f)
PYEOF

DOMAIN="gui/$(id -u)"
for L in "$LABEL" "$LABEL.awake"; do
  P="$AGENTS/$L.plist"
  launchctl bootout "$DOMAIN/$L" >/dev/null 2>&1 || true
  TRY=0
  until launchctl bootstrap "$DOMAIN" "$P" >/dev/null 2>&1; do
    TRY=$((TRY + 1))
    if [ "$TRY" -ge 5 ]; then
      launchctl load -w "$P" >/dev/null 2>&1 || true    # older macOS
      break
    fi
    sleep 1
  done
  if launchctl list 2>/dev/null | grep -q "[[:space:]]$L\$"; then
    echo "running: $L"
  else
    die "macOS did not start $L."
  fi
done

# ---------------------------------------------------------------------------
step "Done"
"$VPY" - <<'PYEOF'
import datetime as dt

import market_recap as m

now = m._utcnow()
for session, (hh, mm) in m.SESSION_SLOTS_UTC.items():
    for ahead in range(8):
        d = (now + dt.timedelta(days=ahead)).date()
        slot = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=dt.timezone.utc)
        if slot > now and slot.weekday() < 5:
            print(f"next {session:6} recap: {slot.astimezone():%a %d %b, %H:%M} (this Mac's clock)")
            break
due = m.due_sessions(now, m.load_last_sent())
if due:
    print("due right now, being sent as this finishes:", " ".join(due))
PYEOF
cat <<EOF

For on-time recaps this Mac has to stay ON, plugged in and logged in, with the
lid OPEN (the screen may go dark). Asleep or lid closed: the recap goes out when
it wakes, unless it is hours late by then, in which case it is skipped.

Sent to: $TO
Log:     $LOGS/market-recap-bot.log
Check:   bash "$SRC/mac/status.sh"
Remove:  bash "$SRC/mac/uninstall.sh"

If the GitHub schedule is still on, turn it off or every recap arrives twice:
github.com/Guannings/market-recap-bot > Actions > Market Recap Email > ... > Disable workflow
EOF
if [ "$GMAIL_OK" -ne 1 ]; then
  printf '\nWARNING: the delivery test from this Mac failed (its message is above).\nThe jobs are installed, but no recap can be sent until that is fixed. A login\nthat Gmail refuses is fixed in .env; then run this again.\n'
fi
