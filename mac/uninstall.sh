#!/bin/bash
# Market recap — stop the background jobs on this Mac.
#
#     bash uninstall.sh
#
# Removes the two jobs install.sh added. The local copy of the bot, with its
# record of what was already sent, is left where it is.

LABEL="com.guannings.market-recap-bot"
DOMAIN="gui/$(id -u)"

for L in "$LABEL" "$LABEL.awake"; do
  P="$HOME/Library/LaunchAgents/$L.plist"
  launchctl bootout "$DOMAIN/$L" >/dev/null 2>&1 || launchctl unload "$P" >/dev/null 2>&1 || true
  rm -f "$P"
  echo "stopped: $L"
done

echo
echo "No recap will be sent from this Mac any more."
echo "Local copy left in place: $HOME/Library/Application Support/market-recap-bot"
