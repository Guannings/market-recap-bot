#!/bin/bash
# Market recap — is this Mac doing its job?
#
#     bash status.sh

LABEL="com.guannings.market-recap-bot"
RUN="$HOME/Library/Application Support/market-recap-bot"
LOG="$HOME/Library/Logs/market-recap-bot.log"

echo "Background jobs:"
for L in "$LABEL" "$LABEL.awake"; do
  if launchctl list 2>/dev/null | grep -q "[[:space:]]$L\$"; then
    echo "  running      $L"
  else
    echo "  NOT running  $L   (run install.sh)"
  fi
done

echo
echo "Now:         $(date '+%Y-%m-%d %H:%M:%S')"
echo "Last check:  $(cat "$RUN/.last_check" 2>/dev/null || echo never)   (should be under two minutes old)"
echo "Recaps go to: $( set -a
  # shellcheck disable=SC1091
  . "$RUN/.env" >/dev/null 2>&1
  printf '%s' "${RECIPIENTS:-${GMAIL_ADDRESS:-not set}}" )"

if [ -x "$RUN/.venv/bin/python" ]; then
  cd "$RUN" && PYTHONDONTWRITEBYTECODE=1 "$RUN/.venv/bin/python" - <<'PYEOF'
import datetime as dt

import market_recap as m

now = m._utcnow()
state = m.load_last_sent()
print()
for session, (hh, mm) in m.SESSION_SLOTS_UTC.items():
    last = state["sent"].get(session)
    last_txt = f"{last.astimezone():%a %d %b %H:%M}" if last else "none yet"
    nxt = "?"
    for ahead in range(8):
        d = (now + dt.timedelta(days=ahead)).date()
        slot = dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=dt.timezone.utc)
        if slot > now and slot.weekday() < 5:
            nxt = f"{slot.astimezone():%a %d %b %H:%M}"
            break
    print(f"{session:6}  last slot sent: {last_txt:16}  next slot: {nxt}")
    tried = state["attempts"].get(session)
    if tried:
        print(f"        {tried[1]} failed attempt(s) on the {tried[0].astimezone():%a %d %b %H:%M} slot")
print("Due right now:", " ".join(m.due_sessions(now, state)) or "nothing")
PYEOF
else
  echo
  echo "The bot is not installed on this Mac (run install.sh)."
fi

echo
echo "Last lines of $LOG:"
if [ -s "$LOG" ]; then tail -n 15 "$LOG"; else echo "  (nothing logged yet: nothing has been due)"; fi
