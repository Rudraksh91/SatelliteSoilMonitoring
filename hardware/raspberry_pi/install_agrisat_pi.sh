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
dWf/9fOvn3/9/OvnXz//+vm9P/8/hu60ngBAAQA=
