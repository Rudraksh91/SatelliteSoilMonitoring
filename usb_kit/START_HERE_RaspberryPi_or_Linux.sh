#!/usr/bin/env bash
# TERRA-CORE AgriSat pendrive launcher for Raspberry Pi / Linux.
# Run:   bash START_HERE_RaspberryPi_or_Linux.sh        (a pendrive is usually mounted without the "run" permission, so use bash)
# Options for scripts/tests:  --demo  --install  --force (install even if this is not a Raspberry Pi)
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CHOICE=""; FORCE=0
for a in "$@"; do case "$a" in --demo) CHOICE=demo;; --install) CHOICE=install;; --force) FORCE=1;; esac; done

is_pi() { grep -qi "raspberry pi" /proc/device-tree/model 2>/dev/null; }

say() {  # say "title" "text"   (window if possible, else terminal)
  if command -v zenity >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then zenity --info --title "$1" --text "$2" --width 420 2>/dev/null || true
  else printf '\n== %s ==\n%b\n\n' "$1" "$2"; fi
}

ask() {  # popup with the two choices; prints "install" or "demo"
  if command -v zenity >/dev/null 2>&1 && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    local r; r="$(zenity --list --title "TERRA-CORE AgriSat" --width 460 --height 280 \
      --text "What do you want to do?" --column "Choose" \
      "Install TERRA-CORE AgriSat on this Raspberry Pi" "Run the demo (show the app)" 2>/dev/null)" || { echo quit; return; }
    case "$r" in Install*) echo install;; Run*) echo demo;; *) echo quit;; esac
  else
    echo "" >&2; echo "  TERRA-CORE AgriSat" >&2; echo "  1) Install on this Raspberry Pi" >&2; echo "  2) Run the demo (show the app)" >&2; echo "  3) Quit" >&2
    local n; read -r -p "  Choose 1, 2 or 3: " n
    case "$n" in 1) echo install;; 2) echo demo;; *) echo quit;; esac
  fi
}

run_demo() {
  local port=7440
  while (echo >"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do port=$((port+1)); done      # first free port
  cd "$DIR/demo" || { say "AgriSat" "The demo folder is missing."; exit 1; }
  python3 -m http.server "$port" --bind 127.0.0.1 >/dev/null 2>&1 &
  local pid=$!; trap 'kill $pid 2>/dev/null' EXIT INT TERM
  sleep 1
  local url="http://127.0.0.1:$port/index.html?campus=1"
  echo "Demo is running at $url   (close this window or press Ctrl+C to stop)"
  if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1 || true
  elif command -v chromium-browser >/dev/null 2>&1; then chromium-browser "$url" >/dev/null 2>&1 &
  else echo "Open this address in a browser: $url"; fi
  wait "$pid"
}

run_install() {
  if ! is_pi && [ "$FORCE" != 1 ]; then
    say "AgriSat" "This computer is not a Raspberry Pi, so nothing was installed.\n\nPlug this pendrive into the Raspberry Pi and run this again there."
    exit 1
  fi
  if [ ! -t 0 ] && [ -z "${AGRISAT_IN_TERMINAL:-}" ]; then      # started from a window: the installer needs a terminal (password, progress)
    for term in x-terminal-emulator lxterminal xterm; do
      command -v "$term" >/dev/null 2>&1 && exec env AGRISAT_IN_TERMINAL=1 "$term" -e bash "$DIR/START_HERE_RaspberryPi_or_Linux.sh" --install $([ "$FORCE" = 1 ] && echo --force)
    done
  fi
  echo "Installing TERRA-CORE AgriSat (needs internet and your password)..."
  if [ "$(id -u)" = 0 ]; then bash "$DIR/installer/install_agrisat_pi.sh"; else sudo bash "$DIR/installer/install_agrisat_pi.sh"; fi
  rc=$?
  echo; [ $rc = 0 ] && echo "Done. Press Enter to close." || echo "The installer reported a problem (code $rc). Press Enter to close."
  read -r _ ; exit $rc
}

[ -n "$CHOICE" ] || CHOICE="$(ask)"
case "$CHOICE" in install) run_install;; demo) run_demo;; *) exit 0;; esac
