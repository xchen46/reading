#!/usr/bin/env bash
# One-time setup: register a macOS LaunchAgent so the reading log server
# starts automatically every time you log in. After this runs, you can
# stop using start.command — just click your "Reading Log" bookmark
# whenever you want the log.
#
# To undo this, double-click uninstall-autostart.command in the same folder.

set -e

cd "$(dirname "$0")"
xattr -d com.apple.quarantine "$0" >/dev/null 2>&1 || true

LABEL="com.local.reading-log"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
SERVER_DIR="$(pwd)"
SERVER_PY="$SERVER_DIR/server.py"
LOG_DIR="$HOME/Library/Logs/reading-log"
mkdir -p "$LOG_DIR"

# Find Python
PYTHON_PATH=$(command -v python3 || true)
if [ -z "$PYTHON_PATH" ]; then
  cat <<'EOF'

  ❌  Python 3 is not installed.

  The reading log needs Python 3.8 or newer.
  Install it from https://www.python.org/downloads/ then run this again.

EOF
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi

if [ ! -f "$SERVER_PY" ]; then
  echo "❌  Couldn't find server.py in this folder ($SERVER_DIR)."
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi

echo "Setting up auto-start for Reading Log..."
echo
echo "  Server folder: $SERVER_DIR"
echo "  Python:        $PYTHON_PATH"
echo "  Plist:         $PLIST"
echo "  Logs:          $LOG_DIR/{out,err}.log"
echo

# If a previous version is loaded, unload it first so we get a clean replace.
launchctl unload "$PLIST" 2>/dev/null || true

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_PATH}</string>
    <string>${SERVER_PY}</string>
    <string>--lan</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${SERVER_DIR}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/out.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/err.log</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
</dict>
</plist>
PLIST

echo "Wrote plist."

# Load it (this also starts the server immediately).
launchctl load "$PLIST"
echo "Loaded. The server should be running now."
echo

# Give it a moment, then print the URLs.
sleep 1
echo "──────────────────────────────────────────────"
echo "  On this Mac:   http://127.0.0.1:8000"
LAN_IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)
if [ -n "$LAN_IP" ]; then
  echo "  On your phone: http://${LAN_IP}:8000"
  echo "  (phone must be on the same Wi-Fi)"
fi
echo "──────────────────────────────────────────────"
echo
echo "✓ Auto-start is set up."
echo "  The server will start automatically every time you log in."
echo "  Logs:    $LOG_DIR/"
echo "  Uninstall: double-click uninstall-autostart.command"
echo
read -n 1 -s -r -p "Press any key to close..."
