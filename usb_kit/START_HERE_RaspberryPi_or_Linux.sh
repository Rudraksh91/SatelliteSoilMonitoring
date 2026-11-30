#!/usr/bin/env bash
# TERRA-CORE AgriSat pendrive launcher for Raspberry Pi / Linux.
# Run:   bash START_HERE_RaspberryPi_or_Linux.sh      (a pendrive is usually mounted without the "run" permission, so use bash)
# It opens the TERRA-CORE welcome page in the browser, where you choose: Run the demo / Install on this Raspberry Pi.
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  echo "python3 is needed (sudo apt install python3). Without it, open $DIR/demo/welcome.html in a browser for the demo."; exit 1
fi
if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  echo "No desktop was found, so no browser can open. Starting the server; open the address below from a computer on this network, or"
  echo "install without the page:  sudo bash \"$DIR/installer/install_agrisat_pi.sh\""
  exec python3 "$DIR/launcher/server.py" --no-browser "$@"
fi
exec python3 "$DIR/launcher/server.py" --kiosk "$@"
