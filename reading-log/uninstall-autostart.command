#!/usr/bin/env bash
# Disable auto-start. Removes the LaunchAgent installed by install-autostart.command.
# Your reading log markdown files are NOT touched — only the auto-start mechanism.

set -e

cd "$(dirname "$0")"
xattr -d com.apple.quarantine "$0" >/dev/null 2>&1 || true

LABEL="com.local.reading-log"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"

echo "Removing reading log auto-start..."
echo

if [ -f "$PLIST" ]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "✓ Removed $PLIST"
  echo "  Auto-start is now disabled. The server has stopped."
else
  echo "  (No auto-start was set up — nothing to remove.)"
fi
echo
echo "  You can still launch the log manually with start.command."
echo
read -n 1 -s -r -p "Press any key to close..."
