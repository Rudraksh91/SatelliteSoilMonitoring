#!/usr/bin/env bash
# TERRA-CORE AgriSat pendrive launcher for macOS. Double-click, or run:  bash START_HERE_Mac.command
# Option for tests:  --demo
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHOICE=""; [ "${1:-}" = "--demo" ] && CHOICE=demo
if [ -z "$CHOICE" ]; then
  R="$(osascript -e 'button returned of (display dialog "What do you want to do?" with title "TERRA-CORE AgriSat" buttons {"Install (Raspberry Pi only)", "Run the demo"} default button "Run the demo")' 2>/dev/null)"
  case "$R" in Run*) CHOICE=demo;; Install*) CHOICE=install;; *) exit 0;; esac
fi
if [ "$CHOICE" = install ]; then
  osascript -e 'display dialog "This is a Mac, not a Raspberry Pi, so nothing was installed.\n\nPlug this pendrive into the Raspberry Pi and run START_HERE_RaspberryPi_or_Linux.sh there." with title "TERRA-CORE AgriSat" buttons {"OK"} default button "OK"' >/dev/null 2>&1
  exit 1
fi
port=7440; while (echo >"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do port=$((port+1)); done
cd "$DIR/demo" || exit 1
python3 -m http.server "$port" --bind 127.0.0.1 >/dev/null 2>&1 &
pid=$!; trap 'kill $pid 2>/dev/null' EXIT INT TERM
sleep 1
url="http://127.0.0.1:$port/index.html?campus=1"
echo "Demo is running at $url   (close this window to stop it)"
open "$url"
wait "$pid"
