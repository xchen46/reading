#!/usr/bin/env bash
# Reading Log launcher.
# Double-click this file in Finder. It starts the server and opens the log
# in your default browser. Close the Terminal window (or press Ctrl-C in it)
# to stop the server.
#
# Sharing this with someone? Have them open "READ ME FIRST.html" first.

set -e

# cd into the folder this script lives in (works no matter where you put it).
cd "$(dirname "$0")"

# Remove the macOS "downloaded from internet" quarantine flag from ourself,
# so future double-clicks don't show the warning even if you re-download.
# (Harmless if the flag isn't set or the command isn't available.)
xattr -d com.apple.quarantine "$0" >/dev/null 2>&1 || true

# Make the Terminal window title obvious.
printf '\033]0;Reading Log\007'

# Find python3 — macOS ships with it on every recent version.
PYTHON_CMD="python3"
if ! command -v "$PYTHON_CMD" >/dev/null 2>&1; then
  cat <<'EOF'

  ❌  Python 3 is not installed.

  The reading log needs Python 3.8 or newer.

  Install it from:    https://www.python.org/downloads/
  After installing, double-click this file again.

EOF
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi

# Sanity check the server file is next to us.
if [ ! -f "server.py" ]; then
  cat <<'EOF'

  ❌  Couldn't find server.py in this folder.

  Make sure start.command lives in the same folder as server.py
  and the papers/ directory.

EOF
  read -n 1 -s -r -p "Press any key to close..."
  exit 1
fi

echo "Starting Reading Log..."
echo "Folder: $(pwd)"
echo
echo "Your browser will open automatically in a moment."
echo "To stop the server later, just close this Terminal window."
echo

exec "$PYTHON_CMD" server.py --open --lan
