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
"$APP_DIR/venv/bin/pip" install --quiet pyLoRa      >"$LOG_DIR/pip-optional.log" 2>&1 || warn "pyLoRa not installed (LoRa radio disabled) — see $LOG_DIR/pip-optional.log"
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
  edit)    "${EDITOR:-nano}" "$ENVF"; echo "now run: sudo agrisat restart" ;;
  uninstall)
    systemctl disable --now agrisat agrisat-update.timer 2>/dev/null
    rm -f /etc/systemd/system/agrisat.service /etc/systemd/system/agrisat-update.service /etc/systemd/system/agrisat-update.timer /usr/local/bin/agrisat
    systemctl daemon-reload; rm -rf /opt/agrisat
    echo "removed program + services. Settings kept in /etc/agrisat, data in /var/lib/agrisat (delete them by hand if you want)." ;;
  *) cat <<'USAGE'
agrisat status | logs [n] | follow | restart | key | auto on|off | update | edit | uninstall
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

 Useful commands (use sudo):  agrisat status | logs | key | auto on|off | update | edit | uninstall
 Valve relay: wired to GPIO23 (active-HIGH); LoRa module on SPI0 — see hardware/WIRING_GUIDE.txt
============================================================
NEXT
exit 0
__PAYLOAD__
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
