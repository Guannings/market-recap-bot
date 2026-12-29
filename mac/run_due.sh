#!/bin/bash
# Market recap — the job macOS starts every minute on the sending Mac.
#
# It asks the bot which recap is due right now (SESSION_SLOTS_UTC in
# market_recap.py) and sends it, once. Almost every run finds nothing due and
# ends in a fraction of a second.
#
# install.sh copies this file next to the bot in
#   ~/Library/Application Support/market-recap-bot
# and that copy is the one that runs. Change it here, then run install.sh again.

RUN="$(cd "$(dirname "$0")" && pwd)"
PY="$RUN/.venv/bin/python"
LOG="$HOME/Library/Logs/market-recap-bot.log"
COOL="$RUN/.retry_after"          # holds a time before which a failed slot is left alone
COOLDOWN_SECONDS=1800

cd "$RUN" || exit 0
mkdir -p "$HOME/Library/Logs"

# Keep the log small: past about 1 MB, keep only the last 2,000 lines.
if [ -f "$LOG" ]; then
  SIZE="$(wc -c < "$LOG" | tr -d ' ')"
  if [ "${SIZE:-0}" -gt 1000000 ]; then
    tail -n 2000 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"
  fi
fi
exec >> "$LOG" 2>&1

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

export PYTHONIOENCODING=utf-8 PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1

# Heartbeat: status.sh shows this, so "is it still checking?" has an answer.
date '+%Y-%m-%d %H:%M:%S' > "$RUN/.last_check"

DUE="$("$PY" market_recap.py --due)" || { say "could not ask the bot what is due"; exit 0; }
[ -n "$DUE" ] || exit 0

# After a failed round, leave the slot alone for 30 minutes so the two rounds a
# slot gets (MAX_ATTEMPTS_PER_SLOT) are not both spent on one short outage.
if [ -f "$COOL" ]; then
  UNTIL="$(tr -cd '0-9' < "$COOL")"
  if [ -n "$UNTIL" ] && [ "$(date +%s)" -lt "$UNTIL" ]; then exit 0; fi
  rm -f "$COOL"
fi

# The Gmail login (the copy of .env that install.sh made).
if [ -f "$RUN/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$RUN/.env"
  set +a
fi

# No network yet (Wi-Fi still waking, router down): try again next minute
# without using up one of the slot's attempts.
if ! "$PY" -c 'import socket; socket.create_connection(("smtp.gmail.com", 465), 10).close()' 2>/dev/null; then
  say "due: $DUE, but Gmail cannot be reached; trying again next minute"
  exit 0
fi

# Email a short alert when a recap could not be sent, so silence never means
# "it failed and nobody knows".
alert() {
  "$PY" - "$1" <<'PYEOF' || say "could not send the failure alert either"
import os
import smtplib
import socket
import sys
from email.mime.text import MIMEText

import market_recap as m

session = sys.argv[1]
sender = os.environ.get("GMAIL_ADDRESS")
password = os.environ.get("GMAIL_APP_PASSWORD")
to = [x.strip() for x in os.environ.get("RECIPIENTS", sender or "").split(",") if x.strip()]
if not sender or not password or not to:
    sys.exit("no Gmail login in .env")

used = m.load_last_sent()["attempts"].get(session, (None, 0))[1]
if used >= m.MAX_ATTEMPTS_PER_SLOT:
    nxt = "That was the last try for this recap; the next one is unaffected."
else:
    nxt = "It will be tried again in about 30 minutes."
body = (f"The {session} market recap could not be sent from {socket.gethostname()} "
        f"after 3 attempts.\n\n{nxt}\n\n"
        "Details are in ~/Library/Logs/market-recap-bot.log on that Mac.")
msg = MIMEText(body, "plain", "utf-8")
msg["Subject"] = "⚠️ Market Recap FAILED — check the Mac"
msg["From"] = sender
msg["To"] = ", ".join(to)
# The bot's own TLS settings: the server's certificate is checked before the login.
with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=m.gmail_tls()) as server:
    server.login(sender, password)
    server.sendmail(sender, to, msg.as_string())
PYEOF
}

FAILED=0
for SESSION in $DUE; do
  say "sending the $SESSION recap"
  TRY=0
  OK=0
  while [ "$TRY" -lt 3 ]; do
    if "$PY" market_recap.py --session "$SESSION"; then
      OK=1
      break
    fi
    TRY=$((TRY + 1))
    say "attempt $TRY for the $SESSION recap failed"
    if [ "$TRY" -lt 3 ]; then sleep 60; fi
  done
  if [ "$OK" -eq 1 ]; then
    say "$SESSION recap sent"
  else
    say "$SESSION recap FAILED after 3 attempts"
    FAILED=1
    alert "$SESSION"
  fi
done

if [ "$FAILED" -eq 1 ]; then
  echo $(( $(date +%s) + COOLDOWN_SECONDS )) > "$COOL"
else
  rm -f "$COOL"
fi
exit 0
