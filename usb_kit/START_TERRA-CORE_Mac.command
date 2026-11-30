#!/usr/bin/env bash
# TERRA-CORE AgriSat pendrive launcher for macOS. Double-click, or run:  bash START_TERRA-CORE_Mac.command
# Opens the TERRA-CORE animation full screen (Chrome/Edge/Brave in kiosk mode; Cmd+Q closes it).
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DIR/launcher/server.py" --kiosk "$@"
fi
echo "python3 was not found, so the page opens without the launcher (install is not available on a Mac anyway)."
open "$DIR/demo/welcome.html"
