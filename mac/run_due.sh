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
# The same note in the temporary folder, for when the bot's own folder cannot
# be written (a full disk there, changed permissions).
COOL_ALT="${TMPDIR:-/tmp}/market-recap-bot.retry_after"
COOLDOWN_SECONDS=1800
# After a run that could not write its record nothing more is tried for that
# slot: longer than the latest a recap may go out (MAX_LATE_HOURS, 10 hours).
LONG_COOLDOWN_SECONDS=43200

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
for NOTE in "$COOL" "$COOL_ALT"; do
  if [ -f "$NOTE" ]; then
    UNTIL="$(tr -cd '0-9' < "$NOTE")"
    if [ -n "$UNTIL" ] && [ "$(date +%s)" -lt "$UNTIL" ]; then exit 0; fi
    rm -f "$NOTE"
  fi
done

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
# "it failed and nobody knows". $1 is the session, $2 what went wrong:
# "send", "norecord" or "unrecorded".
alert() {
  "$PY" - "$1" "$2" <<'PYEOF' || say "could not send the failure alert either"
import os
import smtplib
import socket
import ssl
import sys
from email.mime.text import MIMEText

session, why = sys.argv[1], sys.argv[2]
sender = os.environ.get("GMAIL_ADDRESS")
password = os.environ.get("GMAIL_APP_PASSWORD")
# RECIPIENTS, or the sender alone when that is unset or empty
to = [x.strip() for x in (os.environ.get("RECIPIENTS") or sender or "").split(",") if x.strip()]
if not sender or not password or not to:
    sys.exit("no Gmail login in .env")

# The bot's own TLS settings and its record, when the bot can be loaded. The
# alert must still go out when it cannot (that may be what failed).
try:
    import market_recap as m
    tls = m.gmail_tls()
    used = m.load_last_sent()["attempts"].get(session, (None, 0))[1]
    last_try = used >= m.MAX_ATTEMPTS_PER_SLOT
except Exception:  # noqa: BLE001
    tls, last_try = ssl.create_default_context(), False

host = socket.gethostname()
if why == "norecord":
    body = (f"The {session} market recap was NOT sent from {host}: the bot cannot write its "
            "record of what it has sent (a full disk? the folder's permissions?), and a recap "
            "it cannot record would go out again on every check.\n\n"
            "Nothing will be sent from that Mac until this is fixed. It looks again in 12 hours.")
elif why == "unrecorded":
    body = (f"The {session} market recap WAS sent from {host}, but the bot could not record "
            "that (a full disk? the folder's permissions?).\n\n"
            "So that it is not sent twice, that Mac sends nothing for the next 12 hours.")
else:
    nxt = ("That was the last try for this recap; the next one is unaffected." if last_try
           else "It will be tried again in about 30 minutes.")
    body = f"The {session} market recap could not be sent from {host} after 3 attempts.\n\n{nxt}"
body += "\n\nDetails are in ~/Library/Logs/market-recap-bot.log on that Mac."
msg = MIMEText(body, "plain", "utf-8")
msg["Subject"] = "⚠️ Market Recap FAILED — check the Mac"
msg["From"] = sender
msg["To"] = ", ".join(to)
try:
    # The server's certificate is checked before the login.
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30, context=tls) as server:
        server.login(sender, password)
        server.sendmail(sender, to, msg.as_string())
except Exception as e:  # noqa: BLE001
    # The kind of error only: a mail server's refusal names the address it refused.
    sys.exit(f"the failure alert could not be sent: {type(e).__name__}")
PYEOF
}

FAILS=""                          # "session:why" for each recap that did not go out cleanly
WAIT="$COOLDOWN_SECONDS"
for SESSION in $DUE; do
  say "sending the $SESSION recap"
  TRY=0
  OK=0
  WHY="send"
  while [ "$TRY" -lt 3 ]; do
    CODE=0
    "$PY" market_recap.py --session "$SESSION" || CODE=$?
    if [ "$CODE" -eq 0 ]; then
      OK=1
      break
    fi
    # The bot's own way of saying that its record could not be written
    # (EXIT_* in market_recap.py). 3: nothing was sent, and another try cannot
    # help. 4: the recap went out; another try would send it a second time.
    if [ "$CODE" -eq 3 ]; then WHY="norecord"; break; fi
    if [ "$CODE" -eq 4 ]; then WHY="unrecorded"; break; fi
    TRY=$((TRY + 1))
    say "attempt $TRY for the $SESSION recap failed"
    if [ "$TRY" -lt 3 ]; then sleep 60; fi
  done
  if [ "$OK" -eq 1 ]; then
    say "$SESSION recap sent"
    continue
  fi
  case "$WHY" in
    norecord)   say "$SESSION recap NOT sent: the bot cannot write its record"
                WAIT="$LONG_COOLDOWN_SECONDS" ;;
    unrecorded) say "$SESSION recap sent, but that could not be recorded"
                WAIT="$LONG_COOLDOWN_SECONDS" ;;
    *)          say "$SESSION recap FAILED after 3 attempts" ;;
  esac
  FAILS="$FAILS $SESSION:$WHY"
done

if [ -z "$FAILS" ]; then
  exit 0                          # (a note whose time had passed was removed above, when it was read)
fi

# Write down when to look at this again BEFORE alerting. This job starts every
# minute: an alert it cannot remember sending would be sent every minute.
UNTIL=$(( $(date +%s) + WAIT ))
if { echo "$UNTIL" > "$COOL"; } 2>/dev/null || { echo "$UNTIL" > "$COOL_ALT"; } 2>/dev/null; then
  for FAIL in $FAILS; do
    alert "${FAIL%%:*}" "${FAIL##*:}"
  done
else
  say "cannot write $COOL or $COOL_ALT: no alert email is sent (it would repeat every minute)"
fi
exit 0
