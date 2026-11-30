#!/usr/bin/env bash
# ============================================================================
#  AgriSat Pi gateway — ONE-FILE INSTALLER (self-extracting)
#
#  Copy this single file to the Raspberry Pi and run:
#       sudo bash install_agrisat_pi.sh
#
#  It installs everything: system packages, a Python environment, the gateway program,
#  a systemd service that starts at boot and restarts on failure, a daily self-update,
#  a random command key, and the `agrisat` helper command. Safe to run again (upgrade).
#  Nothing is irrigated automatically until you enable auto mode (see the summary at the end).
# ============================================================================
set -euo pipefail

# ---- test hooks (not needed on a real Pi) ----
PREFIX="${AGRISAT_PREFIX:-}"            # install under this root directory
SKIP_SYSTEM="${AGRISAT_SKIP_SYSTEM:-0}" # 1 = no apt / useradd / chown / systemctl

APP_DIR="$PREFIX/opt/agrisat"
ETC_DIR="$PREFIX/etc/agrisat"
LOG_DIR="$PREFIX/var/log/agrisat"
STATE_DIR="$PREFIX/var/lib/agrisat"
BIN_DIR="$PREFIX/usr/local/bin"
UNIT_DIR="$PREFIX/etc/systemd/system"
ENV_FILE="$ETC_DIR/agrisat.env"
SERVICE_USER="agrisat"

# ---- options ----
FORCE_AUTO=0
for arg in "$@"; do
  case "$arg" in
    --auto) FORCE_AUTO=1 ;;   # fully automatic: start in AUTO and run on the automatic estimates (see summary)
    -h|--help) sed -n '2,12p' "$0"; echo "Option:  --auto   start in AUTO mode and do not require calibrated soil/crop values"; exit 0 ;;
    *) echo "unknown option: $arg (try --help)"; exit 1 ;;
  esac
done

say()  { printf '\n\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

if [ "$SKIP_SYSTEM" != "1" ]; then
  [ "$(id -u)" -eq 0 ] || die "Please run with sudo:  sudo bash $0"
  command -v systemctl >/dev/null || die "systemd not found — this installer targets Raspberry Pi OS / Debian."
fi

# ---- 1. system packages ----
if [ "$SKIP_SYSTEM" != "1" ] && command -v apt-get >/dev/null; then
  say "Installing system packages (needs internet)"
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -y || warn "apt-get update failed — continuing with what is installed"
  apt-get install -y python3 python3-venv python3-pip ca-certificates curl openssl || die "could not install base packages"
  # GPIO / SPI bindings: from apt on Raspberry Pi OS (build-free); harmless to skip on other boards
  apt-get install -y python3-rpi.gpio python3-spidev 2>/dev/null || warn "python3-rpi.gpio / python3-spidev not available here (fine if this is not a Pi)"
fi

# ---- 2. service user + folders ----
if [ "$SKIP_SYSTEM" != "1" ]; then
  if ! id "$SERVICE_USER" >/dev/null 2>&1; then
    say "Creating service user '$SERVICE_USER'"
    useradd --system --home-dir /var/lib/agrisat --shell /usr/sbin/nologin "$SERVICE_USER"
  fi
  for g in gpio spi i2c dialout; do
    getent group "$g" >/dev/null 2>&1 && usermod -aG "$g" "$SERVICE_USER" || true
  done
fi
mkdir -p "$APP_DIR" "$ETC_DIR" "$LOG_DIR" "$STATE_DIR" "$BIN_DIR" "$UNIT_DIR"

# ---- 3. unpack the gateway program (embedded at the end of this file) ----
say "Installing the gateway program"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
sed '1,/^__PAYLOAD__$/d' "$0" | base64 -d | tar -xz -C "$TMP"
[ -f "$TMP/brain.py" ] || die "installer payload is damaged (brain.py missing)"
install -m 0644 "$TMP/brain.py" "$APP_DIR/brain.py"
install -m 0644 "$TMP/VERSION"  "$APP_DIR/VERSION"
# public key that signed updates must verify against (the private key never leaves the owner's computer)
[ -f "$TMP/update_pubkey.pem" ] || die "installer payload is damaged (update_pubkey.pem missing)"
install -m 0644 "$TMP/update_pubkey.pem" "$APP_DIR/update_pubkey.pem"

# ---- 4. python environment ----
say "Setting up the Python environment"
python3 -m venv --system-site-packages "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip || warn "pip upgrade skipped"
"$APP_DIR/venv/bin/pip" install --quiet paho-mqtt || warn "paho-mqtt not installed (dashboard link will be disabled until it is)"
# optional hardware libraries — the gateway runs without them (simulation / disabled features)
"$APP_DIR/venv/bin/pip" install --quiet pyserial   >"$LOG_DIR/pip-optional.log" 2>&1 || warn "pyserial not installed (the ESP32 LoRa modem cannot be used) - see $LOG_DIR/pip-optional.log"
"$APP_DIR/venv/bin/pip" install --quiet Adafruit_DHT >>"$LOG_DIR/pip-optional.log" 2>&1 || warn "Adafruit_DHT not installed (no local temperature sensor; normal on newest Pi OS) — see $LOG_DIR/pip-optional.log"

# ---- 5. settings + command key (kept on upgrade) ----
NEW_KEY=""
PRESET_KEY=""; PRESET_AUTO=0
if [ -f "$TMP/preset.env" ]; then
  PRESET_KEY="$(grep '^AGRISAT_CMD_KEY=' "$TMP/preset.env" | cut -d= -f2- || true)"
  grep -q '^AGRISAT_AUTO_START=1' "$TMP/preset.env" && PRESET_AUTO=1
fi
[ "$PRESET_AUTO" = 1 ] && FORCE_AUTO=1
if [ ! -f "$ENV_FILE" ]; then
  say "Creating settings with a command key"
  NEW_KEY="${PRESET_KEY:-$(openssl rand -hex 32 2>/dev/null || head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')}"
  cat > "$ENV_FILE" <<EOF
# AgriSat gateway settings — edit, then:  sudo agrisat restart
# Secret that authenticates dashboard commands. Type the same value into the dashboard's CMD KEY button.
AGRISAT_CMD_KEY=$NEW_KEY
# 0 = start in MANUAL mode after every reboot (recommended). 1 = start in AUTO.
AGRISAT_AUTO_START=0
# Earliest hour (IST) the day's irrigation may start; the daily decision is published ~07:00 IST.
AGRISAT_START_HOUR=8
# Minutes per zone per day if the decision file is older than 48 h (0 = no irrigation).
AGRISAT_STALE_DEFAULT_MIN=0
# 1 = refuse to run valves while soil/crop values in config/farm_config.json are still estimates.
AGRISAT_REQUIRE_CALIBRATED=1
# When AUTO is allowed on uncalibrated estimates, no zone gets more than this many minutes per day (0 = no extra cap).
AGRISAT_UNCALIBRATED_MAX_MIN=30
# Optional: GitHub token (contents:write on the repo only) so the Pi can send confirmed runs back.
#AGRISAT_GITHUB_TOKEN=
# 1 = download the newest gateway program from GitHub each night (with rollback). 0 = never.
AGRISAT_AUTO_UPDATE=1
# ---- Valve hardware (see hardware/raspberry_pi/HARDWARE.md). BCM pin numbers, zone 1,2,3 in this order. ----
AGRISAT_VALVE_PINS=23,24,25
# 1 = relay board is ACTIVE-HIGH (pin LOW = valve closed; stays closed while the Pi boots). 0 = active-low (needs pull-up resistors).
AGRISAT_RELAY_ACTIVE_HIGH=1
# Optional water-flow sensor (confirms real flow, protects the pump, finds leaks). Empty = none. Calibrate pulses per litre with a bucket test.
#AGRISAT_FLOW_PIN=16
#AGRISAT_FLOW_PULSES_PER_L=450
# Optional emergency-stop button: normally-closed contact between this pin and GND (pressed or wire cut = stop). Empty = none.
#AGRISAT_ESTOP_PIN=21
#AGRISAT_LED_PIN=26
# ---- Long range: zones switched by ESP32 LoRa field nodes through an ESP32 LoRa modem on USB (see hardware/esp32/README.md) ----
# Zones that are remote, for example 2,3 (empty = every zone is wired to this Pi). The key must also be set on every node:  openssl rand -hex 32
#AGRISAT_LORA_ZONES=2,3
#AGRISAT_LORA_KEY=
#AGRISAT_LORA_PORT=/dev/ttyUSB0
EOF
else
  say "Keeping your existing settings and command key"
fi
if [ "$FORCE_AUTO" = 1 ]; then
  say "FULLY AUTOMATIC mode requested"
  sed -i.bak 's/^AGRISAT_AUTO_START=.*/AGRISAT_AUTO_START=1/; s/^AGRISAT_REQUIRE_CALIBRATED=.*/AGRISAT_REQUIRE_CALIBRATED=0/' "$ENV_FILE" && rm -f "$ENV_FILE.bak"
fi
if [ "$SKIP_SYSTEM" != "1" ]; then
  chown -R "$SERVICE_USER:$SERVICE_USER" "$LOG_DIR" "$STATE_DIR"
  chown root:"$SERVICE_USER" "$ETC_DIR" "$ENV_FILE"; chmod 750 "$ETC_DIR"; chmod 640 "$ENV_FILE"
fi

# ---- 6. self-update script (verifies, replaces, restarts, rolls back on failure) ----
cat > "$APP_DIR/update.sh" <<'EOF'
#!/usr/bin/env bash
# Fetch the newest gateway program; keep it only if it compiles AND the service starts with it.
set -uo pipefail
APP=/opt/agrisat
[ -n "${AGRISAT_PREFIX:-}" ] && APP="$AGRISAT_PREFIX/opt/agrisat"
ENVF="${AGRISAT_PREFIX:-}/etc/agrisat/agrisat.env"
[ -f "$ENVF" ] && { set -a; . "$ENVF"; set +a; }
[ "${AGRISAT_AUTO_UPDATE:-1}" = "1" ] || { echo "auto-update disabled"; exit 0; }
URL="${AGRISAT_UPDATE_URL:-https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/hardware/raspberry_pi/brain.py}"
PUB="$APP/update_pubkey.pem"
[ -f "$PUB" ] || { echo "no update public key installed - refusing to update"; exit 0; }
NEW="$(mktemp)"; SIGB64="$(mktemp)"; SIGBIN="$(mktemp)"; trap 'rm -f "$NEW" "$SIGB64" "$SIGBIN"' EXIT
curl -fsSL --max-time 60 "$URL" -o "$NEW" || { echo "download failed - keeping current version"; exit 0; }
curl -fsSL --max-time 60 "$URL.sig" -o "$SIGB64" || { echo "signature download failed - keeping current version"; exit 0; }
base64 -d < "$SIGB64" > "$SIGBIN" 2>/dev/null || { echo "signature is not valid base64 - keeping current version"; exit 0; }
# Only code signed with the owner's private key is ever installed (a stolen GitHub login cannot forge this).
openssl dgst -sha256 -verify "$PUB" -signature "$SIGBIN" "$NEW" >/dev/null 2>&1 || { echo "SIGNATURE CHECK FAILED - refusing this update, keeping current version"; exit 0; }
"$APP/venv/bin/python" -m py_compile "$NEW" || { echo "downloaded file does not compile - keeping current version"; exit 0; }
grep -q "TERRA-CORE" "$NEW" || { echo "downloaded file is not the gateway - keeping current version"; exit 0; }
if cmp -s "$NEW" "$APP/brain.py"; then echo "already up to date"; exit 0; fi
cp "$APP/brain.py" "$APP/brain.py.previous"
install -m 0644 "$NEW" "$APP/brain.py"
date -u +"updated %Y-%m-%dT%H:%M:%SZ" > "$APP/VERSION"
[ "${AGRISAT_NO_SYSTEMCTL:-0}" = "1" ] && { echo "updated (service restart skipped)"; exit 0; }
systemctl restart agrisat
sleep 25
if systemctl is-active --quiet agrisat; then echo "updated and running"; else
  echo "new version failed to start — rolling back"
  install -m 0644 "$APP/brain.py.previous" "$APP/brain.py"
  systemctl restart agrisat
fi
EOF
chmod 0755 "$APP_DIR/update.sh"

# ---- 7. helper command ----
cat > "$BIN_DIR/agrisat" <<'EOF'
#!/usr/bin/env bash
ENVF=/etc/agrisat/agrisat.env
case "${1:-help}" in
  status)  systemctl status agrisat --no-pager; echo; cat /opt/agrisat/VERSION ;;
  logs)    journalctl -u agrisat -n "${2:-80}" --no-pager; echo; tail -n 20 /var/log/agrisat/brain.log 2>/dev/null ;;
  follow)  journalctl -u agrisat -f ;;
  restart) systemctl restart agrisat && echo restarted ;;
  key)     grep '^AGRISAT_CMD_KEY=' "$ENVF" | cut -d= -f2- ;;
  auto)    case "${2:-}" in
             on)  sed -i 's/^AGRISAT_AUTO_START=.*/AGRISAT_AUTO_START=1/' "$ENVF"; systemctl restart agrisat; echo "auto mode ON at start-up" ;;
             off) sed -i 's/^AGRISAT_AUTO_START=.*/AGRISAT_AUTO_START=0/' "$ENVF"; systemctl restart agrisat; echo "starts in MANUAL (recommended)" ;;
             *)   echo "usage: sudo agrisat auto on|off" ;;
           esac ;;
  update)  /opt/agrisat/update.sh ;;
  test)    echo "Stopping the service, opening each zone for a few seconds, then restarting it..."
           systemctl stop agrisat
           ( set -a; . "$ENVF"; set +a; cd /opt/agrisat && /opt/agrisat/venv/bin/python brain.py --test-zones "${2:-8}" ); rc=$?
           systemctl start agrisat; exit $rc ;;
  lora-key) if grep -q '^AGRISAT_LORA_KEY=.\+' "$ENVF"; then grep '^AGRISAT_LORA_KEY=' "$ENVF" | cut -d= -f2-
            else k="$(openssl rand -hex 32)"; sed -i "s/^#\?AGRISAT_LORA_KEY=.*/AGRISAT_LORA_KEY=$k/" "$ENVF"; echo "$k"; echo "(new key saved; put the same key in every field node: set key <this>)" >&2; fi ;;
  edit)    "${EDITOR:-nano}" "$ENVF"; echo "now run: sudo agrisat restart" ;;
  uninstall)
    systemctl disable --now agrisat agrisat-update.timer 2>/dev/null
    rm -f /etc/systemd/system/agrisat.service /etc/systemd/system/agrisat-update.service /etc/systemd/system/agrisat-update.timer /usr/local/bin/agrisat
    systemctl daemon-reload; rm -rf /opt/agrisat
    echo "removed program + services. Settings kept in /etc/agrisat, data in /var/lib/agrisat (delete them by hand if you want)." ;;
  *) cat <<'USAGE'
agrisat status | logs [n] | follow | restart | key | lora-key | test [secs] | auto on|off | update | edit | uninstall
(run with sudo)
USAGE
  ;;
esac
EOF
chmod 0755 "$BIN_DIR/agrisat"

# ---- 8. systemd units ----
cat > "$UNIT_DIR/agrisat.service" <<'EOF'
[Unit]
Description=AgriSat Pi irrigation gateway
After=network-online.target time-sync.target
Wants=network-online.target time-sync.target

[Service]
User=agrisat
Group=agrisat
EnvironmentFile=/etc/agrisat/agrisat.env
WorkingDirectory=/opt/agrisat
ExecStart=/opt/agrisat/venv/bin/python /opt/agrisat/brain.py
Restart=always
RestartSec=10
# Safety: a hung program is killed and restarted by systemd, and the relay pin is driven LOW after every stop/crash.
WatchdogSec=120
NotifyAccess=main
ExecStopPost=/opt/agrisat/venv/bin/python /opt/agrisat/brain.py --safe-off
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
cat > "$UNIT_DIR/agrisat-update.service" <<'EOF'
[Unit]
Description=AgriSat gateway self-update
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/opt/agrisat/update.sh
EOF
cat > "$UNIT_DIR/agrisat-update.timer" <<'EOF'
[Unit]
Description=Nightly AgriSat gateway self-update

[Timer]
OnBootSec=10min
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=20min
Persistent=true

[Install]
WantedBy=timers.target
EOF

# ---- 9. start ----
if [ "$SKIP_SYSTEM" != "1" ]; then
  systemctl daemon-reload
  systemctl enable agrisat.service agrisat-update.timer >/dev/null
  systemctl restart agrisat.service
  systemctl start agrisat-update.timer
  sleep 3
  systemctl is-active --quiet agrisat && STATE="RUNNING" || STATE="NOT RUNNING — check: sudo agrisat logs"
else
  STATE="(system steps skipped)"
fi

VER="$(cat "$APP_DIR/VERSION")"
cat <<SUMMARY

============================================================
 AgriSat Pi gateway installed — $VER
 Service: $STATE
============================================================
 What happens now, with no further action:
   • starts at every boot and restarts itself if it crashes
   • pulls the daily irrigation decision from GitHub (decision file > 48 h old = it stops)
   • updates its own program each night (rolls back if the new one will not start)
SUMMARY
if [ "$FORCE_AUTO" = 1 ]; then
cat <<AUTOBOX
   • FULLY AUTOMATIC: starts in AUTO and follows the daily decision, using the automatic soil estimate
     (not lab-calibrated) until you set real values. Limits still apply: 10 min minimum, 120 min per run,
     240 min per zone per day, rain hold, stale-file stop, E-stop, and valves close on any stop/restart.
AUTOBOX
else
cat <<MANBOX
   • starts in MANUAL mode: it will NOT irrigate until you enable auto mode  (sudo agrisat auto on)
MANBOX
fi
if [ -n "$NEW_KEY" ]; then
cat <<KEYBOX

 YOUR COMMAND KEY (shown once — type it into the dashboard's CMD KEY button):
   $NEW_KEY
 You can show it again any time with:  sudo agrisat key
KEYBOX
fi
cat <<NEXT

 Useful commands (use sudo):  agrisat status | logs | key | lora-key | test | auto on|off | update | edit | uninstall
 Valve relays: GPIO 23, 24, 25 (active-HIGH), one per zone. Wiring: hardware/raspberry_pi/HARDWARE.md.  Far zones over LoRa: hardware/esp32/README.md
 Commissioning (pump disconnected):  sudo agrisat test
============================================================
NEXT
exit 0
__PAYLOAD__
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
