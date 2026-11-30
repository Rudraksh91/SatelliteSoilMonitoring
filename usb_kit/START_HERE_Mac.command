#!/usr/bin/env bash
# TERRA-CORE AgriSat pendrive launcher for macOS. Double-click, or run:  bash START_HERE_Mac.command
# It opens the TERRA-CORE welcome page in your browser, where you choose: Run the demo / Install (Raspberry Pi only).
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DIR/launcher/server.py" "$@"
fi
echo "python3 was not found, so the demo opens without the launcher (install is not available on a Mac anyway)."
open "$DIR/demo/welcome.html"
