#!/usr/bin/env python3
"""
══════════════════════════════════════════════════════════════════════
TERRA-CORE AgriSat — Raspberry Pi Brain
══════════════════════════════════════════════════════════════════════

This is the central intelligence of the irrigation system.

Responsibilities:
  1. Load satellite NDVI / soil data (from ndvi_harvester output files)
  2. Read local weather sensors (DHT22 or BME280)
  3. Run the irrigation decision engine (when/how long to irrigate)
  4. Send valve commands to the Main ESP32 Hub via LoRa (SX1276 / RA-02)
  5. Push all data to the TERRA-CORE dashboard via MQTT (cloud access)
  6. Log everything to disk for audit

Hardware needed on Pi:
  - SX1276 / RA-02 LoRa module on SPI0 (pins below)
  - DHT22 sensor on GPIO4 (optional — ESP32 nodes also have sensors)
  - MicroSD already on Pi (for logging)

LoRa wiring (Raspberry Pi 40-pin header):
  LoRa VCC  → Pin 17 (3.3V)
  LoRa GND  → Pin 20 (GND)
  LoRa SCK  → Pin 23 (GPIO11 / SPI0_SCLK)
  LoRa MISO → Pin 21 (GPIO9  / SPI0_MISO)
  LoRa MOSI → Pin 19 (GPIO10 / SPI0_MOSI)
  LoRa NSS  → Pin 24 (GPIO8  / SPI0_CE0)
  LoRa DIO0 → Pin 22 (GPIO25)
  LoRa RST  → Pin 11 (GPIO17)

pip install:
  pip3 install paho-mqtt RPi.GPIO spidev pyLoRa Adafruit-DHT

Run:
  python3 brain.py
  # Or as a service: sudo systemctl enable agrisat-brain
══════════════════════════════════════════════════════════════════════
"""

import collections
import csv
import urllib.parse
import urllib.request
import hashlib
import hmac
import json
import os
import signal
import socket
import sys
import threading
import time
import logging
from datetime import datetime, date, timedelta, timezone
from pathlib import Path

# ── Third-party (install with pip3) ──────────────────────────────────
try:
    import paho.mqtt.client as mqtt_client
    HAS_MQTT = True
except ImportError:
    HAS_MQTT = False
    print("[WARN] paho-mqtt not installed — cloud dashboard disabled")

try:
    import serial as pyserial          # the USB link to the ESP32 LoRa modem
    HAS_SERIAL = True
except ImportError:
    HAS_SERIAL = False

try:
    import Adafruit_DHT
    HAS_DHT = True
except ImportError:
    HAS_DHT = False
    print("[WARN] Adafruit_DHT not installed — using simulated weather")

try:
    from SX127x.LoRa import *
    from SX127x.board_config import BOARD
    HAS_LORA = True
except ImportError:
    HAS_LORA = False
    print("[WARN] SX127x not installed — LoRa disabled (install: pip3 install pyLoRa)")

# ── Physical test valve (direct Pi GPIO, no LoRa field node yet) ──────
# One relay+solenoid wired straight to this Pi for hardware bring-up —
# see hardware/raspberry_pi/test_valve.py for the standalone CLI, and
# app.py's matching set_physical_valve() for the same pin/polarity.
#
# NOTE: the actual GPIO.setup() claim happens in init_valve_gpio(), called
# from main() AFTER init_lora(). SX127x's BOARD.setup() calls
# GPIO.setmode(GPIO.BCM) again for its own pins — doing that a second time
# resets lgpio's internal chip handle and silently drops any claim made
# before it, which is exactly what happened when this pin was claimed here
# at import time (confirmed via /sys/kernel/debug/gpio: GPIO23 lost its
# claim the moment init_lora() ran, while LoRa's own pins stayed claimed).
def _env_pins(name, default):
    """"23,24,25" -> [23, 24, 25]; empty -> []"""
    out = []
    for x in os.environ.get(name, default).replace(" ", "").split(","):
        if x.isdigit():
            out.append(int(x))
    return out

def _env_pin(name):
    v = os.environ.get(name, "").strip()
    return int(v) if v.isdigit() else None

# ── Field hardware (design for a Raspberry Pi; see hardware/raspberry_pi/HARDWARE.md) ──────────────────
# One relay channel per zone, zone 1, 2, 3 in the order of ZONES below. BCM numbering. Defaults avoid the pins used by SPI/I2C/UART.
# Pins 9-27 are pulled DOWN by the Pi while it boots, so an ACTIVE-HIGH relay board (pin LOW = relay off = valve closed) stays off
# during boot, crash and reboot. Active-low boards need external pull-ups (see HARDWARE.md).
VALVE_PINS        = _env_pins("AGRISAT_VALVE_PINS", "23,24,25")
RELAY_ACTIVE_HIGH = os.environ.get("AGRISAT_RELAY_ACTIVE_HIGH", "1").strip() != "0"
VALVE_GPIO_PIN    = VALVE_PINS[0] if VALVE_PINS else 23     # legacy name (the single bring-up relay was GPIO23)
FLOW_PIN          = _env_pin("AGRISAT_FLOW_PIN")            # optional water-flow sensor (YF-S201 style, pulses); None = no sensor
FLOW_PULSES_PER_L = float(os.environ.get("AGRISAT_FLOW_PULSES_PER_L", "450"))   # calibrate with a bucket test
FLOW_MIN_LPM      = float(os.environ.get("AGRISAT_FLOW_MIN_LPM", "1.0"))        # below this the valve is NOT counted as flowing
FLOW_GRACE_S      = 20      # after opening, give the pipe this long to fill before judging flow
NOFLOW_CLOSE_S    = 60      # open this long past the grace time with no flow -> close it (protects the pump) and flag a fault
LEAK_LITRES       = 2.0     # water counted with every valve CLOSED within LEAK_WINDOW_S -> leak / stuck valve alert
LEAK_WINDOW_S     = 120
ESTOP_PIN         = _env_pin("AGRISAT_ESTOP_PIN")           # optional emergency-stop button, normally-closed contact to GND
LED_PIN           = _env_pin("AGRISAT_LED_PIN")             # optional status LED: on while any valve is open
ENABLE_LORA       = os.environ.get("AGRISAT_ENABLE_LORA", "0").strip() == "1"   # old LoRa field nodes; off: it also claims GPIO pins

try:
    import RPi.GPIO as GPIO
    HAS_GPIO = True
except ImportError:
    HAS_GPIO = False
    print("[WARN] RPi.GPIO not available — valve relays disabled")

def _lvl(on):
    """GPIO level for 'relay energised' (on=True) or 'relay off' (on=False)."""
    return GPIO.HIGH if (on == RELAY_ACTIVE_HIGH) else GPIO.LOW

relay_state         = {}     # zone_id -> True while its relay is energised
physical_valve_open = False  # any relay energised (kept for older code / dashboard compatibility)
physical_open_since = None   # epoch the first relay was energised (used by the independent failsafe thread)
flow_pulses         = 0
_flow_hist          = collections.deque(maxlen=900)      # (time, cumulative pulses) once per second, for flow rate
_flow_lock          = threading.Lock()
litres_today        = {}     # zone_id -> litres counted today (flow sensor only)
litres_unassigned   = collections.deque(maxlen=900)      # (time, litres) counted while every valve was closed
zone_fault          = {}     # zone_id -> date the zone was blocked after a no-flow fault (AUTO will not reopen it that day)
_estop_sim          = False  # tests / no-GPIO

def zone_pin(zid):
    """The relay pin of a zone, or None. One configured pin = legacy single relay shared by all zones."""
    idx = [z["id"] for z in ZONES].index(int(zid)) if int(zid) in [z["id"] for z in ZONES] else None
    if idx is None or not VALVE_PINS:
        return None
    return VALVE_PINS[idx] if len(VALVE_PINS) > 1 else VALVE_PINS[0]

def per_zone_relays():
    return len(VALVE_PINS) > 1

def multi_zone_hw():
    """More than one independently switched zone (local relays and/or remote nodes): then only ONE valve may be open at a time."""
    return per_zone_relays() or bool(LORA_ZONES)

def _flow_cb(channel):
    global flow_pulses
    with _flow_lock:
        flow_pulses += 1

def estop_active():
    """True while the emergency-stop is pressed OR its wire is broken (normally-closed contact to GND, internal pull-up)."""
    if ESTOP_PIN is None:
        return False
    if HAS_GPIO:
        try:
            return GPIO.input(ESTOP_PIN) == GPIO.HIGH
        except Exception:
            return True                                  # cannot read it: assume pressed (fail safe)
    return _estop_sim

def init_valve_gpio():
    if not HAS_GPIO:
        return
    try:
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in dict.fromkeys(VALVE_PINS):
            GPIO.setup(pin, GPIO.OUT, initial=_lvl(False))      # relay off = valve closed
        if FLOW_PIN is not None:
            GPIO.setup(FLOW_PIN, GPIO.IN, pull_up_down=GPIO.PUD_DOWN)
            GPIO.add_event_detect(FLOW_PIN, GPIO.RISING, callback=_flow_cb)
        if ESTOP_PIN is not None:
            GPIO.setup(ESTOP_PIN, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        if LED_PIN is not None:
            GPIO.setup(LED_PIN, GPIO.OUT, initial=GPIO.LOW)
        log.info(f"[Valve] relays on GPIO {VALVE_PINS} ({'active-high' if RELAY_ACTIVE_HIGH else 'active-low'}), "
                 f"flow sensor {'GPIO' + str(FLOW_PIN) if FLOW_PIN is not None else 'none'}, "
                 f"E-stop {'GPIO' + str(ESTOP_PIN) if ESTOP_PIN is not None else 'none'}")
    except Exception as e:
        log.error(f"[Valve] GPIO init failed: {e}")

def _write_relay(pin, on):
    if HAS_GPIO:
        GPIO.output(pin, _lvl(on))

def _update_aggregates():
    global physical_valve_open, physical_open_since
    anyopen = any(relay_state.values())
    if anyopen and not physical_valve_open:
        physical_open_since = time.time()
    if not anyopen:
        physical_open_since = None
    physical_valve_open = anyopen
    if HAS_GPIO and LED_PIN is not None:
        try: GPIO.output(LED_PIN, GPIO.HIGH if anyopen else GPIO.LOW)
        except Exception: pass

def sync_relays():
    """Drive every relay from valve_open_since. Hardware interlock: with one relay per zone, at most ONE relay is ever energised
    (one pump / one pipe), whatever the callers ask for; the oldest open zone wins."""
    wanted = list(valve_open_since)
    if multi_zone_hw() and len(wanted) > 1:
        log.error(f"[Safety] zones {wanted} all wanted open: interlock keeps only zone {wanted[0]}")
        for zid in wanted[1:]:
            valve_open_since.pop(zid, None)
        wanted = wanted[:1]
    for z in ZONES:
        zid = z["id"]; pin = zone_pin(zid)
        if pin is None or zid in LORA_ZONES:
            continue
        on = zid in valve_open_since
        if per_zone_relays():
            _write_relay(pin, on); relay_state[zid] = on
    if not per_zone_relays():                                    # legacy: one relay stands in for every zone
        pin = zone_pin(ZONES[0]["id"])
        on = bool(valve_open_since)
        if pin is not None:
            _write_relay(pin, on)
            for z in ZONES:
                if z["id"] not in LORA_ZONES:
                    relay_state[z["id"]] = on
    _update_aggregates()

def all_relays_off():
    """Unconditionally de-energise every relay (emergency stop, failsafe, shutdown, crash)."""
    for pin in dict.fromkeys(VALVE_PINS):
        try: _write_relay(pin, False)
        except Exception: pass
    relay_state.clear()
    _update_aggregates()

def set_physical_valve(open_: bool):
    """Older single-valve entry point, kept for tools/tests: False = everything off; True = energise the first zone's relay."""
    if not open_:
        all_relays_off()
        return
    pin = zone_pin(ZONES[0]["id"])
    if pin is not None:
        _write_relay(pin, True)
    relay_state[ZONES[0]["id"]] = True
    _update_aggregates()

def valve_state(zid):
    if int(zid) in LORA_ZONES:
        return bool((node_data.get(_node_for_zone(int(zid))) or {}).get("valve"))     # what the remote node itself reported
    return bool(relay_state.get(int(zid), False)) if per_zone_relays() else bool(physical_valve_open)

def flow_sample():
    """Once a second: store the pulse counter (for the flow rate) and attribute new litres to the open zone, or to 'leak' if none is open."""
    if FLOW_PIN is None:
        return
    now = time.time()
    with _flow_lock:
        total = flow_pulses
    prev = _flow_hist[-1][1] if _flow_hist else total
    _flow_hist.append((now, total))
    litres = (total - prev) / FLOW_PULSES_PER_L
    if litres > 0:
        if valve_open_since:
            zid = next(iter(valve_open_since)); litres_today[zid] = litres_today.get(zid, 0.0) + litres
        else:
            litres_unassigned.append((now, litres))

def flow_lpm(window=10.0):
    """Litres per minute over the last `window` seconds, or None without a sensor / without enough history."""
    if FLOW_PIN is None or len(_flow_hist) < 2:
        return None
    now, cur = _flow_hist[-1]
    old = None
    for t, c in _flow_hist:
        if t >= now - window:
            old = (t, c); break
    if old is None or now - old[0] < min(window, 3.0):
        return None
    return ((cur - old[1]) / FLOW_PULSES_PER_L) / ((now - old[0]) / 60.0)

# ══════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ══════════════════════════════════════════════════════════════════════

# ── Farm identity (must match dashboard + ESP32 cloud firmware) ──────
FARM_ID   = "dediapada-farm-01"

# ── MQTT broker ──────────────────────────────────────────────────────
MQTT_HOST  = "broker.hivemq.com"
MQTT_PORT  = 1883
TOPIC_DATA = f"agrisat/{FARM_ID}/data"
TOPIC_CMD  = f"agrisat/{FARM_ID}/cmd"     # listen for manual dashboard overrides
TOPIC_NDVI = f"agrisat/{FARM_ID}/ndvi"   # push NDVI analysis
TOPIC_CONFIRMED = f"agrisat/{FARM_ID}/confirmed"   # signed, RETAINED: verified run minutes for the daily job

# ── Command authentication ───────────────────────────────────────────
# The broker is public (broker.hivemq.com), so anyone could publish to TOPIC_CMD. Every command
# must therefore carry an HMAC-SHA256 signature made with a shared secret that lives ONLY on this
# Pi (env var AGRISAT_CMD_KEY) and in the farmer's browser. No key configured = ALL commands refused.
#   generate one with:  openssl rand -hex 32
CMD_KEY         = os.environ.get("AGRISAT_CMD_KEY", "").strip().encode()
CMD_MAX_SKEW_S  = 120                 # reject commands whose timestamp is further than this from now
_seen_nonces    = collections.OrderedDict()   # replay protection (last 500 nonces)

# ── DHT22 sensor pin ─────────────────────────────────────────────────
DHT_PIN  = 4   # GPIO4 on Pi
DHT_TYPE = Adafruit_DHT.DHT22 if HAS_DHT else None

# ── Irrigation decision thresholds ───────────────────────────────────
# The Pi is a GATEWAY: it executes the daily decision computed centrally by the GitHub Actions job
# (scripts/run_daily.py -> data/decision.json). It makes no hydrological decisions of its own.
IST = timezone(timedelta(hours=5, minutes=30))
FARM_LAT, FARM_LNG = 21.62707, 73.5854
DECISION_URL        = "https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/data/decision.json"
DECISION_REFRESH_S  = 1800            # pull the decision file every 30 min
# While soil/crop values are still estimates (calibrated:false) and the owner allowed AUTO anyway, no zone gets more
# than this many minutes per day, so a wrong guess wastes little water. 0 = no extra cap.
UNCALIBRATED_MAX_MIN = float(os.environ.get("AGRISAT_UNCALIBRATED_MAX_MIN", "30"))
DECISION_MAX_AGE_H  = 48              # H2: older than this -> stop model-based decisions, use the default below
START_HOUR_IST      = int(os.environ.get("AGRISAT_START_HOUR", "8"))   # earliest hour the day's run may start
STALE_DEFAULT_MIN   = float(os.environ.get("AGRISAT_STALE_DEFAULT_MIN", "0"))  # minutes/zone/day when the decision is stale (0 = no irrigation)
REQUIRE_CALIBRATED  = os.environ.get("AGRISAT_REQUIRE_CALIBRATED", "1").strip() != "0"  # refuse runs while soil/crop values are estimates
RAIN_ACTIVE_MIN_MM  = 1.0             # real-time hold: raining now (mm/h)
RAIN_HOLD_HOURS     = 48              # real-time hold: this long after >= 4 mm/h
RAIN_FORECAST_24H_MM = 10.0
STATE_FILE          = Path.home() / ".agrisat_gateway.json"          # executed decision date etc. (survives restarts)
CONFIRMED_FILE      = Path.home() / ".agrisat_confirmed_runs.json"   # verified run durations (H3) -> data/confirmed_runs.json
SCHEDULE_FILE       = Path.home() / ".agrisat_schedule.json"         # the farmer app's signed multi-day plan (survives restarts)
SCHEDULE_MAX_DAYS   = 8               # a pushed plan never reaches further ahead than this
SCHEDULE_MAX_RUNS   = 24              # runs per day in one plan
SCHEDULE_LATE_MIN   = 180             # a run whose start time is more than this far in the past (Pi was off) is skipped, not run late
MIN_IRRIGATE_SECS = 600     # minimum run time: 10 minutes (blueprint t_min; avoids cavitation on short pulses)
MAX_IRRIGATE_SECS = 7200    # safety cap per run: 120 min (enforced by enforce_valve_limits watchdog; rejects any command above it)
MAX_DAILY_SECS    = 14400   # safety cap per zone per day: 240 min (blocks further AUTO opens)
NODE_STALE_SECS   = 120     # fail-safe: close a zone whose field node has been silent this long (H2)
CONFIRM_WAIT_SECS = 60      # a valve command must be confirmed by the node's status within this (H3)

# ── Zone definitions (3 fields, 3 gravity tanks) ─────────────────────
# node_id maps to the LoRa node address in esp32_field_node.ino
ZONES = [
    {"id": 1, "node_id": 0x11, "name": "FIELD-A", "area_ha": 0.5},
    {"id": 2, "node_id": 0x12, "name": "FIELD-B", "area_ha": 0.8},
    {"id": 3, "node_id": 0x13, "name": "FIELD-C", "area_ha": 0.6},
]

# ── NDVI data source (from ndvi_harvester.py output) ─────────────────
NDVI_DATA_DIR  = Path.home() / "agrisat_ndvi_data"
NDVI_THRESHOLD = 0.4   # below this NDVI = stressed crop = irrigate sooner

# ── Logging ──────────────────────────────────────────────────────────
LOG_DIR = Path("/var/log/agrisat")
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_DIR / "brain.log"),
        logging.StreamHandler()
    ]
)
log = logging.getLogger("brain")

# ══════════════════════════════════════════════════════════════════════
# GLOBAL STATE
# ══════════════════════════════════════════════════════════════════════

# Live sensor data from field nodes (received via LoRa)
node_data = {
    0x11: {"moisture": 0, "valve": False, "temp": 0, "humidity": 0, "last_seen": 0},
    0x12: {"moisture": 0, "valve": False, "temp": 0, "humidity": 0, "last_seen": 0},
    0x13: {"moisture": 0, "valve": False, "temp": 0, "humidity": 0, "last_seen": 0},
}

# Local weather from Pi DHT22
weather = {"temp": None, "humidity": None}   # None = no sensor reading yet

# NDVI state
ndvi_state = {"ndvi_avg": 0.5, "date": "", "stressed": False, "zones": [], "age_days": None}

# Auto mode flag. SAFE DEFAULT = MANUAL: after every start/reboot the Pi does NOT irrigate on its own
# until someone enables it (signed "auto_mode: true" from the dashboard) or AGRISAT_AUTO_START=1 is set.
# The water balance starts from an assumption (soil full 30 days ago) and can read far too dry on day one.
auto_mode = os.environ.get("AGRISAT_AUTO_START", "0").strip() == "1"

# MQTT client
mqtt_conn = None

# LoRa instance
lora_radio = None

# ══════════════════════════════════════════════════════════════════════
# LoRa COMMUNICATION
# ══════════════════════════════════════════════════════════════════════

HUB_ADDR = 0x01   # Main ESP32 Hub address

def lora_send(payload_str: str):
    """Send a LoRa message to the hub. Hub relays to field nodes."""
    if not HAS_LORA or lora_radio is None:
        log.debug(f"[LoRa SIM] → {payload_str}")
        return
    try:
        data = [ord(c) for c in payload_str]
        lora_radio.write_payload(data)
        lora_radio.set_mode(MODE.TX)
        time.sleep(0.1)
        log.info(f"[LoRa] SENT: {payload_str}")
    except Exception as e:
        log.error(f"[LoRa] Send error: {e}")

def build_valve_cmd(zone_id: int, state: bool) -> str:
    """
    LoRa command format sent to hub:
      CMD:Z{zone_id}:{OPEN|CLOSE}
    Hub then relays to the correct field node by zone.
    """
    return f"CMD:Z{zone_id}:{'OPEN' if state else 'CLOSE'}"

def build_stop_cmd() -> str:
    return "CMD:ALL:STOP"


# ══════════════════════════════════════════════════════════════════════
# LONG-RANGE LINK — ESP32 LoRa modem (USB) <-> ESP32 LoRa field nodes (see hardware/esp32/README.md)
# ══════════════════════════════════════════════════════════════════════
# The Pi stays the brain. Zones listed in AGRISAT_LORA_ZONES are switched by an ESP32 field node far away; the Pi talks to them through
# an ESP32 LoRa modem plugged into USB. Every frame is authenticated (HMAC-SHA256, truncated to 64 bits) with AGRISAT_LORA_KEY, carries
# an ever-increasing sequence number (no replay) and a direction letter (no reflection). The NODE enforces the safety rules itself:
# its own maximum run time, a dead-man timer (closes if the Pi goes silent), no-flow and E-stop. LoRa being lossy, the Pi retries.
#   frame:  TC1,<P|N>,<node>,<seq>,<cmd>,<a>,<b>,<c>,<d>,<mac16>
#   Pi->node  O a=run seconds | C | H (keep-alive) | Q (status please) | X (close everything; node 0 = all)
#   node->Pi  S a=1 open/0 closed, b=seconds left, c=decilitres this run (-1 = no sensor), d=flags (1 no-flow, 2 E-stop, 4 dead-man, 8 timer)
def _env_hex(name):
    try:
        return bytes.fromhex(os.environ.get(name, "").strip())
    except ValueError:
        return b""

LORA_KEY          = _env_hex("AGRISAT_LORA_KEY")                      # 32 bytes (openssl rand -hex 32); empty = LoRa zones refused (fail closed)
LORA_PORT         = os.environ.get("AGRISAT_LORA_PORT", "/dev/ttyUSB0")
LORA_ZONES        = {int(x) for x in os.environ.get("AGRISAT_LORA_ZONES", "").replace(" ", "").split(",") if x.isdigit()}
MANUAL_OPEN_SECS  = 1800        # a dashboard OPEN with no length is limited to this on a remote node
NODE_HEARTBEAT_S  = 30          # keep-alive while a remote valve is open (the node closes itself after ~180 s of silence)
LORA_OPEN_RETRY_S = 10
LORA_OPEN_TRIES   = 3
LORA_CMDS_PI, LORA_CMDS_NODE = {"O", "C", "H", "Q", "X"}, {"S"}
lora_modem        = None
lora_outbox       = collections.deque(maxlen=300)   # every frame sent (for the log and the tests)
_open_secs_hint   = {}          # zone -> seconds for the next OPEN (set by the sequencer)
_open_tries       = {}          # zone -> [attempts, last_try_time]
_last_hb          = {}

def lora_mac(key, text):
    return hmac.new(key, text.encode(), hashlib.sha256).hexdigest()[:16]

def lora_frame(direction, node, seq, cmd, a=0, b=0, c=0, d=0, key=None):
    text = f"TC1,{direction},{int(node)},{int(seq)},{cmd},{int(a)},{int(b)},{int(c)},{int(d)}"
    return text + "," + lora_mac(LORA_KEY if key is None else key, text)

def lora_parse(line, key=None):
    """Return the frame as a dict if it is well formed and its MAC is right, else None (never raises)."""
    key = LORA_KEY if key is None else key
    try:
        line = line.strip()
        if not key or len(line) > 140:
            return None
        parts = line.split(",")
        if len(parts) != 10 or parts[0] != "TC1" or parts[1] not in ("P", "N"):
            return None
        text, mac = ",".join(parts[:9]), parts[9]
        if not hmac.compare_digest(lora_mac(key, text), mac):
            return None
        node, seq = int(parts[2]), int(parts[3])
        a, b, c, d = (int(x) for x in parts[5:9])
        cmd = parts[4]
        if seq < 0 or node < 0 or cmd not in (LORA_CMDS_PI if parts[1] == "P" else LORA_CMDS_NODE):
            return None
        return {"dir": parts[1], "node": node, "seq": seq, "cmd": cmd, "a": a, "b": b, "c": c, "d": d}
    except Exception:
        return None

def _next_lora_seq():
    seq = max(int(executed.get("lora_tx", 0)) + 1, int(time.time() * 10))
    executed["lora_tx"] = seq
    return seq

def node_send(zid, cmd, a=0):
    """Send one authenticated frame to the field node of zone `zid` (node id = zone id; 0 = all). False if it cannot be sent."""
    if not LORA_KEY:
        log.error("[LoRa] AGRISAT_LORA_KEY is not set — remote zone command refused (fail closed)")
        return False
    frame = lora_frame("P", zid, _next_lora_seq(), cmd, a)
    lora_outbox.append(frame)
    if cmd in ("O", "C", "X"):
        save_state()                                              # the sequence number survives a restart
    if lora_modem is not None:
        try:
            lora_modem.send(frame)
        except Exception as e:
            log.error(f"[LoRa] modem write failed: {e}")
            return False
    else:
        log.debug(f"[LoRa SIM] -> {frame}")
    return True

class LoRaModem:
    """The ESP32 LoRa modem on USB: lines 'TX <frame>' go out; 'RX <rssi> <snr> <frame>' come in."""
    def __init__(self, port):
        self.ser = pyserial.Serial(port, 115200, timeout=1)
        self._lock = threading.Lock()
        threading.Thread(target=self._reader, daemon=True, name="lora-rx").start()
    def send(self, frame):
        with self._lock:
            self.ser.write(("TX " + frame + "\n").encode())
    def _reader(self):
        while True:
            try:
                line = self.ser.readline().decode(errors="ignore")
                if line:
                    lora_modem_line(line)
            except Exception as e:
                log.error(f"[LoRa] modem read error: {e}")
                time.sleep(2)

def lora_modem_line(line):
    """One line from the modem. Only a correctly signed, newer status frame from a configured remote zone is used."""
    parts = line.strip().split(" ", 3)
    if len(parts) != 4 or parts[0] != "RX":
        return None
    d = lora_parse(parts[3])
    if d is None or d["dir"] != "N" or d["cmd"] != "S" or d["node"] not in LORA_ZONES:
        return None
    last = executed.setdefault("lora_rx", {})
    if d["seq"] <= int(last.get(str(d["node"]), -1)):
        return None                                               # replay or duplicate
    last[str(d["node"])] = d["seq"]
    try:
        rssi, snr = float(parts[1]), float(parts[2])
    except ValueError:
        rssi = snr = None
    apply_node_status(d, rssi, snr)
    return d

def apply_node_status(d, rssi=None, snr=None):
    zid = d["node"]; addr = _node_for_zone(zid)
    if addr is None or addr not in node_data:
        return
    node_data[addr].update(valve=bool(d["a"]), last_seen=time.time(), remaining=d["b"], rssi=rssi, snr=snr,
                           litres=None if d["c"] < 0 else d["c"] / 10.0, flags=d["d"])
    if d["d"] & 1:
        zone_fault[zid] = _today_ist()
        log_event("NODE_NO_FLOW", zid, "node")
    if d["d"] & 2:
        log_event("NODE_ESTOP", zid, "node")
    if not d["a"] and zid in valve_open_since and time.time() - valve_open_since[zid] > 15:
        log.warning(f"[LoRa] Zone {zid}: the node reports CLOSED (flags {d['d']}) while the Pi thought it open — recording the close")
        command_valve(zid, False, "watchdog")

def init_lora_modem():
    global lora_modem
    if not LORA_ZONES:
        return
    if not LORA_KEY:
        log.error("[LoRa] zones %s are remote but AGRISAT_LORA_KEY is empty — they cannot be opened" % sorted(LORA_ZONES))
        return
    if not HAS_SERIAL:
        log.error("[LoRa] pyserial is not installed (pip install pyserial) — remote zones cannot be reached")
        return
    try:
        lora_modem = LoRaModem(LORA_PORT)
        log.info(f"[LoRa] modem on {LORA_PORT}, remote zones {sorted(LORA_ZONES)}")
    except Exception as e:
        log.error(f"[LoRa] cannot open the modem on {LORA_PORT}: {e}")

def lora_housekeeping():
    """Every tick: keep-alive for open remote valves, retry an OPEN the node has not confirmed yet."""
    now = time.time()
    for zid in list(valve_open_since):
        if zid not in LORA_ZONES:
            continue
        nd = node_data.get(_node_for_zone(zid)) or {}
        confirmed = bool(nd.get("valve")) and nd.get("last_seen", 0) > valve_open_since[zid]
        if not confirmed:
            tries = _open_tries.setdefault(zid, [1, valve_open_since[zid]])
            if now - tries[1] >= LORA_OPEN_RETRY_S:
                if tries[0] >= LORA_OPEN_TRIES:
                    log.error(f"[LoRa] Zone {zid}: the node never confirmed OPEN after {tries[0]} tries — closing and flagging it")
                    log_event("UNCONFIRMED", zid, "watchdog", "remote OPEN not confirmed")
                    _open_tries.pop(zid, None)
                    command_valve(zid, False, "watchdog")
                    continue
                left = max(60, int(valve_planned_secs.get(zid, MANUAL_OPEN_SECS) - (now - valve_open_since[zid])))
                node_send(zid, "O", min(left, MAX_IRRIGATE_SECS)); tries[0] += 1; tries[1] = now
        else:
            _open_tries.pop(zid, None)
        if now - _last_hb.get(zid, 0) >= NODE_HEARTBEAT_S:
            node_send(zid, "H"); _last_hb[zid] = now

# ══════════════════════════════════════════════════════════════════════
# VALVE SAFETY LAYER — every open/close goes through command_valve()
#   • MAX_IRRIGATE_SECS : watchdog force-closes any run longer than this
#   • MIN_IRRIGATE_SECS : AUTO logic may not close a valve before this
#   • MAX_DAILY_SECS    : AUTO logic may not open a zone past its daily total
#   • Manual close / emergency stop are ALWAYS allowed (farmer has priority)
# ══════════════════════════════════════════════════════════════════════

valve_open_since = {}   # zone_id -> epoch when it was opened
daily_run_secs   = {}   # zone_id -> seconds run today
_daily_date      = datetime.now().date()

def _roll_daily_counters():
    global _daily_date
    today = datetime.now().date()
    if today != _daily_date:
        daily_run_secs.clear()
        _daily_date = today

def _record_close(zone_id):
    t0 = valve_open_since.pop(zone_id, None)
    if t0 is not None:
        daily_run_secs[zone_id] = daily_run_secs.get(zone_id, 0) + (time.time() - t0)

pending_confirm  = {}   # zone_id -> (expected_state, sent_at) until the node reports it (H3)
EVENT_LOG_FILE   = LOG_DIR / "irrigation_log.csv"   # V2: one row per valve event / watchdog action

def log_event(event: str, zone_id=None, source: str = "", detail: str = ""):
    """Append one row to irrigation_log.csv (never raises — logging must not stop irrigation)."""
    try:
        new_file = not EVENT_LOG_FILE.exists()
        with open(EVENT_LOG_FILE, "a", newline="") as fh:
            w = csv.writer(fh)
            if new_file:
                w.writerow(["timestamp", "event", "zone", "source", "zone_secs_today",
                            "ndvi_avg", "temp_c", "auto_mode", "detail"])
            w.writerow([datetime.now().isoformat(timespec="seconds"), event, zone_id, source,
                        round(daily_run_secs.get(zone_id, 0)) if zone_id is not None else "",
                        ndvi_state.get("ndvi_avg"), weather.get("temp"), auto_mode, detail])
    except Exception as e:
        log.debug(f"[Log] event log write failed: {e}")

def _node_for_zone(zone_id):
    for z in ZONES:
        if z["id"] == zone_id:
            return z["node_id"]
    return None

def command_valve(zone_id, state: bool, source: str = "auto") -> bool:
    """Single entry point for valve commands. source: auto | manual | watchdog.
    Returns True if the command was sent, False if blocked by a safety rule."""
    _roll_daily_counters()
    try:
        zone_id = int(zone_id)   # dashboard may send "1" or 1 — keep dict keys consistent
    except (TypeError, ValueError):
        log.error(f"[Safety] Invalid zone id {zone_id!r} — command ignored")
        return False
    now = time.time()
    if state:
        if estop_active():
            log.warning(f"[Safety] Zone {zone_id}: EMERGENCY STOP is pressed — open refused")
            log_event("BLOCKED_ESTOP", zone_id, source)
            return False
        if source == "auto" and zone_fault.get(zone_id) == _today_ist():
            log.warning(f"[Safety] Zone {zone_id}: blocked today after a no-flow fault — AUTO open refused")
            log_event("BLOCKED_FAULT", zone_id, source)
            return False
        others = [z for z in valve_open_since if z != zone_id]
        if multi_zone_hw() and others:
            log.warning(f"[Safety] Zone {zone_id}: zone {others[0]} is open — one valve at a time, open refused")
            log_event("BLOCKED_INTERLOCK", zone_id, source)
            return False
        if source == "auto" and daily_run_secs.get(zone_id, 0) >= MAX_DAILY_SECS:
            log.warning(f"[Safety] Zone {zone_id}: daily cap {MAX_DAILY_SECS}s reached — AUTO open blocked")
            log_event("BLOCKED_DAILY_CAP", zone_id, source)
            return False
        valve_open_since.setdefault(zone_id, now)
    else:
        t0 = valve_open_since.get(zone_id)
        if source == "auto" and t0 is not None and now - t0 < MIN_IRRIGATE_SECS:
            log.info(f"[Safety] Zone {zone_id}: min run {MIN_IRRIGATE_SECS}s not reached — AUTO close deferred")
            return False
        _record_close(zone_id)
        valve_planned_secs.pop(zone_id, None)
        record_confirmed_run(zone_id)
    lora_send(build_valve_cmd(zone_id, state))
    pending_confirm[zone_id] = (state, now)
    log_event("OPEN" if state else "CLOSE", zone_id, source)
    sync_relays()
    if zone_id in LORA_ZONES:
        if state:
            secs = int(min(_open_secs_hint.pop(zone_id, MANUAL_OPEN_SECS), MAX_IRRIGATE_SECS))
            _open_tries[zone_id] = [1, now]; _last_hb[zone_id] = now
            if not node_send(zone_id, "O", secs):
                valve_open_since.pop(zone_id, None); sync_relays()
                log.error(f"[LoRa] Zone {zone_id}: OPEN could not be sent — not opened")
                return False
        else:
            _open_tries.pop(zone_id, None)
            node_send(zone_id, "C"); node_send(zone_id, "C")      # sent twice: LoRa can drop a frame
    return True

def stop_all_valves():
    for zid in list(valve_open_since):
        _record_close(zid)
        record_confirmed_run(zid)
    run_queue.clear()
    lora_send(build_stop_cmd())
    if LORA_ZONES:
        for _ in range(2):
            node_send(0, "X")
    all_relays_off()
    valve_planned_secs.clear()
    pending_confirm.clear()
    log_event("EMERGENCY_STOP", None, "manual")

_last_leak_alert = [0.0]

def enforce_valve_limits():
    """Watchdog (runs every loop tick):
       • force-close any run past MAX_IRRIGATE_SECS
       • fail-safe: close a zone whose field node went silent for NODE_STALE_SECS (H2)
       • flag valve commands the node never confirmed within CONFIRM_WAIT_SECS (H3)"""
    global auto_mode
    now = time.time()
    flow_sample()
    lora_housekeeping()
    if estop_active() and (valve_open_since or auto_mode):
        log.warning("[Safety] EMERGENCY STOP pressed — everything closed, AUTO off until the dashboard turns it on again")
        stop_all_valves(); auto_mode = False
    if FLOW_PIN is not None:
        for zid, t0 in list(valve_open_since.items()):
            lpm = flow_lpm(NOFLOW_CLOSE_S)
            if now - t0 > FLOW_GRACE_S + NOFLOW_CLOSE_S and lpm is not None and lpm < FLOW_MIN_LPM:
                log.error(f"[Safety] Zone {zid}: open {now - t0:.0f}s but flow only {lpm:.2f} L/min — NO FLOW, closing (pump protection)")
                zone_fault[zid] = _today_ist()
                command_valve(zid, False, "watchdog")
                log_event("NO_FLOW", zid, "watchdog", f"{lpm:.2f} L/min")
                if mqtt_conn:
                    mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": f"ZONE_{zid}_NO_FLOW",
                                                               "reason": f"no water flow ({lpm:.2f} L/min) — closed to protect the pump; check pump, filter and pipe"}))
        if not valve_open_since:
            while litres_unassigned and now - litres_unassigned[0][0] > LEAK_WINDOW_S:
                litres_unassigned.popleft()
            if sum(l for _, l in litres_unassigned) >= LEAK_LITRES and now - _last_leak_alert[0] > 900:
                _last_leak_alert[0] = now
                log.error("[Safety] water flowing while every valve is CLOSED — leak or stuck valve")
                log_event("LEAK", None, "watchdog", f"{sum(l for _, l in litres_unassigned):.1f} L")
                if mqtt_conn:
                    mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": "LEAK_ALERT",
                                                               "reason": "water is flowing while every valve is closed — leak or stuck valve"}))
    for zid, t0 in list(valve_open_since.items()):
        addr = _node_for_zone(zid)
        nd = node_data.get(addr)
        # last_seen == 0 means no field node has ever reported (bring-up with the single Pi relay)
        if nd and nd["last_seen"] > 0 and now - nd["last_seen"] > NODE_STALE_SECS:
            log.warning(f"[Safety] Zone {zid} node silent {now - nd['last_seen']:.0f}s — FAIL-SAFE CLOSE")
            command_valve(zid, False, "watchdog")
            log_event("FAILSAFE_STALE_NODE", zid, "watchdog")
    for zid, planned in list(valve_planned_secs.items()):
        t0 = valve_open_since.get(zid)
        if t0 is not None and now - t0 >= planned:
            log.info(f"[AI] Zone {zid}: planned {planned/60:.0f} min complete → CLOSE")
            if command_valve(zid, False, "auto"):
                if mqtt_conn:
                    mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": f"ZONE_{zid}_CLOSE",
                                                              "reason": "planned run complete"}))
    for zid, (want, sent) in list(pending_confirm.items()):
        nd = node_data.get(_node_for_zone(zid))
        if not nd or nd["last_seen"] == 0:
            pending_confirm.pop(zid, None)          # no node to confirm with (single-relay bring-up)
        elif nd["last_seen"] > sent and nd["valve"] == want:
            pending_confirm.pop(zid, None)          # confirmed
        elif now - sent > CONFIRM_WAIT_SECS:
            log.error(f"[Safety] Zone {zid}: {'OPEN' if want else 'CLOSE'} NOT CONFIRMED by node after {CONFIRM_WAIT_SECS}s")
            log_event("UNCONFIRMED", zid, "watchdog", f"wanted {'OPEN' if want else 'CLOSE'}")
            if mqtt_conn:
                mqtt_conn.publish(TOPIC_DATA, json.dumps({
                    "ai_action": f"ZONE_{zid}_UNCONFIRMED",
                    "reason": f"node did not confirm {'OPEN' if want else 'CLOSE'} within {CONFIRM_WAIT_SECS}s",
                }))
            pending_confirm.pop(zid, None)
    for zid, t0 in list(valve_open_since.items()):
        if now - t0 > MAX_IRRIGATE_SECS:
            log.warning(f"[Safety] Zone {zid} open {now - t0:.0f}s > {MAX_IRRIGATE_SECS}s — FORCE CLOSE")
            command_valve(zid, False, "watchdog")
            if mqtt_conn:
                mqtt_conn.publish(TOPIC_DATA, json.dumps({
                    "ai_action": f"ZONE_{zid}_CLOSE",
                    "reason": f"max run time {MAX_IRRIGATE_SECS}s exceeded (watchdog)",
                }))

def parse_lora_status(msg: str):
    """
    Parse status message from field node (relayed through hub):
      STS:Z{id}:M:{moisture}:V:{0|1}:T:{temp}:H:{hum}
    Example: STS:Z1:M:45.2:V:0:T:28.4:H:63.1
    """
    try:
        parts = msg.split(":")
        if parts[0] != "STS":
            return
        zone_id = int(parts[1][1:])   # Z1 → 1
        node_addr = 0x10 + zone_id    # 1 → 0x11
        if node_addr not in node_data:
            return
        d = {}
        for i in range(2, len(parts) - 1, 2):
            key, val = parts[i], parts[i+1]
            if key == "M":   d["moisture"] = float(val)
            elif key == "V": d["valve"]    = val == "1"
            elif key == "T": d["temp"]     = float(val)
            elif key == "H": d["humidity"] = float(val)
        d["last_seen"] = time.time()
        node_data[node_addr].update(d)
        log.debug(f"[LoRa] Node Z{zone_id}: {d}")
    except Exception as e:
        log.error(f"[LoRa] Parse error '{msg}': {e}")

class LoRaReceiver(LoRa if HAS_LORA else object):
    def __init__(self):
        if HAS_LORA:
            super().__init__(verbose=False)
        self.set_mode(MODE.RXCONT if HAS_LORA else None)

    def on_rx_done(self):
        if not HAS_LORA:
            return
        payload = self.read_payload(nocheck=True)
        msg = "".join([chr(b) for b in payload])
        log.info(f"[LoRa] RECV: {msg}")
        parse_lora_status(msg)

def init_lora():
    global lora_radio
    if not ENABLE_LORA:
        log.info("[LoRa] disabled (AGRISAT_ENABLE_LORA=0): valves are driven directly by this Pi's GPIO")
        return
    if not HAS_LORA:
        log.warning("[LoRa] Library not available — running in simulation mode")
        return
    try:
        BOARD.setup()
        lora_radio = LoRaReceiver()
        lora_radio.set_freq(433.0)       # 433 MHz (change to 868.0 for Europe)
        lora_radio.set_spreading_factor(7)
        lora_radio.set_bw(Bw.BW_125KHZ)
        lora_radio.set_coding_rate(CodingRate.CR4_5)
        lora_radio.set_pa_config(pa_select=1)
        lora_radio.set_rx_crc(True)
        log.info("[LoRa] Initialised on 433 MHz SF7 BW125")
    except Exception as e:
        log.error(f"[LoRa] Init failed: {e}")
        lora_radio = None

# ══════════════════════════════════════════════════════════════════════
# WEATHER SENSOR (DHT22 on Pi GPIO4)
# ══════════════════════════════════════════════════════════════════════

def read_weather():
    global weather
    if not HAS_DHT:
        # No DHT22 present: report "no reading" instead of inventing one. A simulated value
        # here used to be published as if it were the real sensor and overrode the live
        # Open-Meteo temperature on the dashboard.
        weather = {"temp": None, "humidity": None}
        return
    try:
        h, t = Adafruit_DHT.read_retry(DHT_TYPE, DHT_PIN)
        if t is not None and h is not None:
            weather = {"temp": round(t, 1), "humidity": round(h, 1)}
    except Exception as e:
        log.warning(f"[DHT22] Read error: {e}")

# ══════════════════════════════════════════════════════════════════════
# NDVI DATA LOADER (reads output from ndvi_harvester.py)
# ══════════════════════════════════════════════════════════════════════

decision = {"doc": None, "fetched": 0.0, "status": "NONE"}   # status: OK | STALE | NONE | UNCALIBRATED
executed = {"date": None}                                       # decision date already executed (persisted)
run_queue = []                                                   # [(zone_id, secs)] — zones run ONE AT A TIME
confirmed_secs = {}                                              # zone_id -> seconds the hardware confirmed flowing
_confirmed_runs = []                                             # verified runs not yet published
_confirmed_dirty = False
rain_guard_state = {"now": 0.0, "prob": 0.0, "next24": 0.0, "hours_since": float("inf"), "updated": 0.0}
valve_planned_secs = {}                                          # zone_id -> run length for the current cycle

def _today_ist():
    return datetime.now(IST).strftime("%Y-%m-%d")

def load_state():
    global _confirmed_runs
    try:
        executed.update(json.loads(STATE_FILE.read_text()))
    except Exception:
        pass
    try:
        _confirmed_runs = json.loads(CONFIRMED_FILE.read_text())
    except Exception:
        _confirmed_runs = []

def save_state():
    try:
        STATE_FILE.write_text(json.dumps(executed))
        CONFIRMED_FILE.write_text(json.dumps(_confirmed_runs[-400:]))
    except Exception as e:
        log.warning(f"[Gateway] state save failed: {e}")

def valve_confirmed(zid):
    """True only when the hardware itself shows water flowing: the field node reports the valve open
    (fresh), or — in single-relay bring-up with no node — the relay GPIO is energised."""
    nd = node_data.get(_node_for_zone(zid))
    if nd and nd["last_seen"] > 0:
        return bool(nd["valve"]) and time.time() - nd["last_seen"] <= NODE_STALE_SECS
    if FLOW_PIN is not None:                      # a flow sensor: confirmed = water is really moving
        t0 = valve_open_since.get(zid)
        if t0 is None or time.time() - t0 < FLOW_GRACE_S:
            return False
        lpm = flow_lpm(10.0)
        return lpm is not None and lpm >= FLOW_MIN_LPM
    return valve_state(zid)                       # no sensor: relay energised (commanded), the best the hardware can say

_last_track = time.time()
def track_confirmed_runs():
    """Every loop tick: add the seconds each valve was CONFIRMED flowing. Only these verified
    durations are reported back to the water balance (H3)."""
    global _last_track
    now = time.time(); dt = now - _last_track; _last_track = now
    if 0 < dt <= 30:
        for zid in list(valve_open_since):
            if valve_confirmed(zid):
                confirmed_secs[zid] = confirmed_secs.get(zid, 0.0) + dt

def record_confirmed_run(zid):
    """Called when a valve closes: store the verified minutes for the daily job."""
    global _confirmed_dirty
    secs = confirmed_secs.pop(zid, 0.0)
    if secs >= 30:
        _confirmed_runs.append({"date": _today_ist(), "zone": int(zid), "minutes": round(secs / 60.0, 1),
                                "source": "gateway"})
        _confirmed_dirty = True
        log_event("CONFIRMED_RUN", zid, "gateway", f"{secs/60:.1f} min")
        save_state()

def _merge_confirmed_for_publish():
    """Daily totals per (date, zone) — the format scripts/run_daily.py reads."""
    tot = {}
    for e in _confirmed_runs:
        k = (e["date"], e["zone"]); tot[k] = tot.get(k, 0.0) + e["minutes"]
    return [{"date": d, "zone": z, "minutes": round(m, 1), "source": "gateway"} for (d, z), m in sorted(tot.items())]

def _signed_envelope(payload):
    """Same wire format as dashboard commands: {"m": "<inner JSON>", "sig": "<hex HMAC-SHA256 of m>"}."""
    inner = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return json.dumps({"m": inner, "sig": hmac.new(CMD_KEY, inner.encode(), hashlib.sha256).hexdigest()})

_last_confirmed_publish = 0.0
def publish_confirmed_runs():
    """Feed verified run minutes back to the daily job — no GitHub token needed: the last 14 days of daily totals
    go out as a signed RETAINED MQTT message that scripts/run_daily.py reads at 07:00 IST. Re-sent every 6 h
    so the broker keeps it fresh."""
    global _confirmed_dirty, _last_confirmed_publish
    now = time.time()
    if not (_confirmed_dirty or now - _last_confirmed_publish > 6 * 3600):
        return
    if not mqtt_conn:
        return                        # retry next tick; nothing is lost — _confirmed_runs persists on disk
    if not CMD_KEY:
        log.warning("[Gateway] AGRISAT_CMD_KEY not set — confirmed runs cannot be signed, not published")
        return
    cutoff = (datetime.now(IST) - timedelta(days=14)).strftime("%Y-%m-%d")
    runs = [r for r in _merge_confirmed_for_publish() if r["date"] >= cutoff]
    try:
        info = mqtt_conn.publish(TOPIC_CONFIRMED, _signed_envelope({"farm": FARM_ID, "ts": int(now * 1000), "runs": runs}),
                                 qos=1, retain=True)
        _confirmed_dirty = False
        _last_confirmed_publish = now
        log.info(f"[Gateway] confirmed runs published ({len(runs)} day/zone totals)")
    except Exception as e:
        log.warning(f"[Gateway] could not publish confirmed runs: {e} — will retry")

def _open_meteo(params):
    url = "https://api.open-meteo.com/v1/forecast?" + urllib.parse.urlencode(params, safe=",")
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)

def refresh_rain_guard():
    """Real-time hold on top of the central forecast rule: raining now, high probability, or just after heavy rain."""
    try:
        d = _open_meteo({"latitude": FARM_LAT, "longitude": FARM_LNG,
                         "hourly": "precipitation,precipitation_probability",
                         "current": "precipitation", "past_days": 2, "forecast_days": 2,
                         "timezone": "Asia/Kolkata"})
        times = d["hourly"]["time"]; prec = d["hourly"]["precipitation"]; prob = d["hourly"]["precipitation_probability"]
        now_s = datetime.now(IST).strftime("%Y-%m-%dT%H:00")
        idx = times.index(now_s) if now_s in times else max(0, len(times) // 2)
        hours_since = float("inf")
        for i in range(idx, max(-1, idx - 49), -1):
            if (prec[i] or 0) >= 4.0:
                hours_since = idx - i
                break
        rain_guard_state.update(now=(d.get("current", {}).get("precipitation") or prec[idx] or 0.0),
                                prob=prob[idx] or 0.0,
                                next24=sum((prec[i] or 0.0) for i in range(idx, min(idx + 24, len(prec)))),
                                hours_since=hours_since, updated=time.time())
    except Exception as e:
        log.warning(f"[RainGuard] refresh failed: {e}")

def rain_guard_active():
    g = rain_guard_state
    if time.time() - g["updated"] > 3 * 3600:
        return True          # no recent forecast -> be conservative and hold automatic irrigation
    return (g["now"] >= RAIN_ACTIVE_MIN_MM or g["prob"] > 60 or
            g["next24"] >= RAIN_FORECAST_24H_MM or g["hours_since"] < RAIN_HOLD_HOURS)

def _parse_ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))

def refresh_decision():
    """Pull data/decision.json and classify it. H2: a file older than 48 h (or unreadable for that long)
    stops all model-based decisions; the farmer-chosen default (STALE_DEFAULT_MIN) applies instead."""
    try:
        with urllib.request.urlopen(DECISION_URL + f"?_={int(time.time())}", timeout=20) as r:
            doc = json.load(r)
        decision.update(doc=doc, fetched=time.time())
        ndvi_state.update(ndvi_avg=(doc.get("farm") or {}).get("ndvi"), date=doc.get("date", ""),
                          stressed=bool((doc.get("farm") or {}).get("stress_flag")))
    except Exception as e:
        log.warning(f"[Decision] fetch failed: {e}")
    doc = decision["doc"]
    if not doc:
        decision["status"] = "NONE"
        return
    age_h = (datetime.now(timezone.utc) - _parse_ts(doc["generated_at"])).total_seconds() / 3600.0
    if age_h > DECISION_MAX_AGE_H:
        if decision["status"] != "STALE":
            log.error(f"[Decision] file is {age_h:.0f} h old (> {DECISION_MAX_AGE_H} h) — model decisions STOPPED, "
                      f"default {STALE_DEFAULT_MIN:g} min/zone/day applies")
            log_event("DECISION_STALE", None, "gateway", f"{age_h:.0f} h old")
            if mqtt_conn:
                mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": "DECISION_STALE",
                                                           "reason": f"decision file {age_h:.0f} h old"}))
        decision["status"] = "STALE"
    elif REQUIRE_CALIBRATED and not doc.get("calibrated", False):
        decision["status"] = "UNCALIBRATED"
    else:
        decision["status"] = "OK"

def plan_today_runs():
    """Zones to run today as [(zone_id, seconds)], limits re-applied here (H1): the gateway rejects anything
    above the caps no matter what the JSON says."""
    st, doc = decision["status"], decision["doc"]
    today = _today_ist()
    if st == "STALE":
        mins = {z["id"]: STALE_DEFAULT_MIN for z in ZONES} if STALE_DEFAULT_MIN > 0 else {}
    elif st == "OK" and doc and doc.get("date") == today:
        mins = {int(z["id"]): z.get("run_minutes") for z in doc.get("zones", []) if z.get("decision") == "IRRIGATE"}
        order = [int(i) for i in doc.get("sequence", [])]
        mins = {i: mins[i] for i in order if i in mins}
        if doc and not doc.get("calibrated", False) and UNCALIBRATED_MAX_MIN > 0:
            for i, m in list(mins.items()):
                if m and float(m) > UNCALIBRATED_MAX_MIN:
                    log.warning(f"[Safety] Zone {i}: model asks {float(m):g} min but values are uncalibrated estimates "
                                f"— capped at {UNCALIBRATED_MAX_MIN:g} min")
                    mins[i] = UNCALIBRATED_MAX_MIN
    else:
        return []
    out = []
    for zid, m in mins.items():
        if not m or zid not in {z["id"] for z in ZONES}:
            continue
        secs = float(m) * 60.0
        if secs > MAX_IRRIGATE_SECS:
            log.warning(f"[Safety] Zone {zid}: commanded {m:g} min exceeds the {MAX_IRRIGATE_SECS/60:.0f} min cap — clamped")
            secs = MAX_IRRIGATE_SECS
        secs = min(secs, MAX_DAILY_SECS - daily_run_secs.get(zid, 0.0))
        if secs < MIN_IRRIGATE_SECS:
            log.info(f"[Safety] Zone {zid}: {secs/60:.1f} min is under the {MIN_IRRIGATE_SECS/60:.0f} min minimum — skipped")
            continue
        out.append((zid, secs))
    return out

def start_todays_runs():
    """Queue the day's runs once (after START_HOUR_IST, auto mode on, no rain hold)."""
    if not auto_mode:
        return
    today = _today_ist()
    if executed.get("date") == today or datetime.now(IST).hour < START_HOUR_IST:
        return
    if decision["status"] not in ("OK", "STALE"):
        return
    if decision["status"] == "OK" and (decision["doc"] or {}).get("date") != today:
        return                      # today's file is not published yet (job runs 07:00 IST) — keep waiting, don't burn the day
    if rain_guard_active():
        log.info("[AI] Real-time rain hold — today's run not started yet")
        return
    runs = plan_today_runs()
    executed["date"] = today          # one attempt per day, also after a restart
    save_state()
    if not runs:
        log.info(f"[AI] Decision status {decision['status']}: nothing to run today")
        return
    run_queue.extend(runs)
    log.info("[AI] Today's sequence: " + ", ".join(f"Z{z} {s/60:.0f} min" for z, s in runs))

def run_sequencer():
    """Sequential zone execution: open the next queued zone only when nothing else is running."""
    if not auto_mode:
        run_queue.clear()
        return
    if run_queue and not valve_open_since and not rain_guard_active():
        zid, secs = run_queue.pop(0)
        _open_secs_hint[zid] = secs
        if command_valve(zid, True, "auto"):
            valve_planned_secs[zid] = secs
            log.info(f"[AI] Zone {zid}: OPEN for {secs/60:.0f} min (decision {decision['doc'].get('date') if decision['doc'] else 'default'})")
            if mqtt_conn:
                mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": f"ZONE_{zid}_OPEN",
                                                           "reason": f"central decision — {secs/60:.0f} min"}))

# ══════════════════════════════════════════════════════════════════════
# FARMER SCHEDULE — the app's autopilot (NDVI + weather) sends a signed multi-day plan; the Pi runs it by itself
# ══════════════════════════════════════════════════════════════════════
# Wire format (inside the signed command): {"schedule": {"days": {"YYYY-MM-DD": [{"zone": 1, "start": "06:00", "minutes": 30}, ...]}}}
# Every limit above is re-applied here, so a plan can never exceed the safety caps. The Pi's own real-time rain
# hold (run_sequencer) still blocks every run. A day that is present but empty means "do NOT irrigate that day".
farmer_schedule = {"issued": 0.0, "days": {}}     # days: date -> [{"zone": int, "start": minutes since midnight IST, "minutes": float}]
schedule_done   = {}                              # "date|zone|start" -> True, so one entry runs once (persisted)

def _hhmm_to_min(s):
    h, m = str(s).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("bad time")
    return h * 60 + m

def sanitize_schedule(raw):
    """Return {date: [entries]} from an untrusted (but correctly signed) payload; drop anything outside the limits."""
    out = {}
    today = datetime.now(IST).date()
    days = (raw or {}).get("days") or {}
    for date_s, runs in sorted(days.items())[:SCHEDULE_MAX_DAYS + 2]:
        try:
            d = datetime.strptime(date_s, "%Y-%m-%d").date()
        except Exception:
            continue
        if d < today or (d - today).days >= SCHEDULE_MAX_DAYS:
            continue
        entries = []
        for r in (runs or [])[:SCHEDULE_MAX_RUNS]:
            try:
                zid, start, mins = int(r["zone"]), _hhmm_to_min(r["start"]), float(r["minutes"])
            except Exception:
                continue
            if zid not in {z["id"] for z in ZONES} or mins * 60.0 < MIN_IRRIGATE_SECS:
                continue
            if mins * 60.0 > MAX_IRRIGATE_SECS:
                log.warning(f"[Schedule] Zone {zid}: {mins:g} min exceeds the {MAX_IRRIGATE_SECS/60:.0f} min cap — clamped")
                mins = MAX_IRRIGATE_SECS / 60.0
            entries.append({"zone": zid, "start": start, "minutes": mins})
        entries.sort(key=lambda e: e["start"])
        out[date_s] = entries
    return out

def save_schedule():
    try:
        SCHEDULE_FILE.write_text(json.dumps({"issued": farmer_schedule["issued"], "days": farmer_schedule["days"],
                                             "done": sorted(schedule_done)[-500:]}))
    except Exception as e:
        log.warning(f"[Schedule] save failed: {e}")

def load_schedule():
    try:
        d = json.loads(SCHEDULE_FILE.read_text())
        farmer_schedule.update(issued=float(d.get("issued", 0.0)), days=d.get("days", {}))
        schedule_done.update({k: True for k in d.get("done", [])})
    except Exception:
        pass

def set_schedule(raw):
    """Install a verified plan (replaces the previous one). Entries already executed today stay marked as done."""
    days = sanitize_schedule(raw)
    farmer_schedule.update(issued=time.time(), days=days)
    for k in list(schedule_done):
        if k.split("|")[0] < _today_ist():
            del schedule_done[k]
    save_schedule()
    n = sum(len(v) for v in days.values())
    log.info(f"[Schedule] New plan installed: {len(days)} day(s), {n} run(s)")
    log_event("SCHEDULE_SET", None, "farmer", f"{len(days)} days, {n} runs")
    return days

def schedule_covers_today():
    return _today_ist() in farmer_schedule["days"]

def run_farmer_schedule():
    """Queue today's planned runs when their start time arrives (auto mode on). One attempt per entry."""
    if not auto_mode:
        return
    today = _today_ist()
    entries = farmer_schedule["days"].get(today)
    if not entries:
        return
    now_dt = datetime.now(IST)
    now_min = now_dt.hour * 60 + now_dt.minute
    for e in entries:
        key = f"{today}|{e['zone']}|{e['start']}"
        if schedule_done.get(key) or now_min < e["start"]:
            continue
        schedule_done[key] = True            # decided now: run it or skip it, never twice
        save_schedule()
        if now_min - e["start"] > SCHEDULE_LATE_MIN:
            log.warning(f"[Schedule] Zone {e['zone']}: planned {e['start']//60:02d}:{e['start']%60:02d} is over {SCHEDULE_LATE_MIN} min ago — skipped")
            log_event("SCHEDULE_MISSED", e["zone"], "farmer")
            continue
        secs = min(e["minutes"] * 60.0, MAX_DAILY_SECS - daily_run_secs.get(e["zone"], 0.0)
                   - sum(s for z, s in run_queue if z == e["zone"]))
        if secs < MIN_IRRIGATE_SECS:
            log.info(f"[Schedule] Zone {e['zone']}: only {secs/60:.1f} min left under the daily cap — skipped")
            log_event("SCHEDULE_CAPPED", e["zone"], "farmer")
            continue
        run_queue.append((e["zone"], secs))
        log.info(f"[Schedule] Zone {e['zone']}: queued {secs/60:.0f} min (plan {e['start']//60:02d}:{e['start']%60:02d})")

def schedule_summary():
    """Small status block for the dashboard/app so the farmer can SEE that the Pi holds the plan."""
    today = _today_ist()
    return {"issued": int(farmer_schedule["issued"] * 1000) or None, "days": len(farmer_schedule["days"]),
            "today": [{"zone": e["zone"], "start": f"{e['start']//60:02d}:{e['start']%60:02d}", "minutes": round(e["minutes"], 1),
                       "done": bool(schedule_done.get(f"{today}|{e['zone']}|{e['start']}"))}
                      for e in farmer_schedule["days"].get(today, [])]}

def decide_irrigation():
    """Kept for the main loop: a farmer plan for today wins; otherwise pick up the central decision. Then run the queue."""
    if schedule_covers_today():
        run_farmer_schedule()
    else:
        start_todays_runs()
    run_sequencer()

# ══════════════════════════════════════════════════════════════════════
# MQTT — Dashboard cloud bridge
# ══════════════════════════════════════════════════════════════════════

def verify_command(raw):
    """Return the command dict if the MQTT payload is authentic and fresh, else None.
    Wire format: {"m": "<inner JSON string>", "sig": "<hex HMAC-SHA256 of m>"};
    inner JSON carries the command plus "ts" (ms since epoch) and a random "nonce"."""
    if not CMD_KEY:
        log.warning("[MQTT] AGRISAT_CMD_KEY is not set — command refused (fail closed)")
        return None
    try:
        env = json.loads(raw)
        inner, sig = env["m"], env["sig"]
        expect = hmac.new(CMD_KEY, inner.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expect, str(sig)):
            log.warning("[MQTT] Command REJECTED: bad signature")
            return None
        d = json.loads(inner)
        if abs(time.time() - float(d["ts"]) / 1000.0) > CMD_MAX_SKEW_S:
            log.warning("[MQTT] Command REJECTED: stale or future timestamp (replay?)")
            return None
        nonce = str(d["nonce"])
        if nonce in _seen_nonces:
            log.warning("[MQTT] Command REJECTED: replayed nonce")
            return None
        _seen_nonces[nonce] = True
        while len(_seen_nonces) > 500:
            _seen_nonces.popitem(last=False)
        return d
    except Exception as e:
        log.warning(f"[MQTT] Command REJECTED: malformed ({e})")
        return None

def mqtt_on_connect(client, userdata, flags, rc):
    if rc == 0:
        log.info(f"[MQTT] Connected to {MQTT_HOST}")
        client.subscribe(TOPIC_CMD)
    else:
        log.warning(f"[MQTT] Connect failed rc={rc}")

def mqtt_on_message(client, userdata, msg):
    """
    Handle manual valve commands from the dashboard.
    When user taps a valve on the dashboard, we receive it here
    and forward to the hub via LoRa.
    """
    global auto_mode
    try:
        d = verify_command(msg.payload)
        if d is None:
            return
        if d.get("emergency_stop"):
            log.info("[MQTT] Dashboard: EMERGENCY STOP")
            stop_all_valves()
            return
        if "auto_mode" in d:
            auto_mode = d["auto_mode"]
            log.info(f"[MQTT] Dashboard: auto_mode = {auto_mode}")
            return
        if "schedule" in d:
            days = set_schedule(d["schedule"])
            if mqtt_conn:
                mqtt_conn.publish(TOPIC_DATA, json.dumps({"ai_action": "SCHEDULE_SET",
                                                           "reason": f"{len(days)} day plan from the farmer app"}))
            return
        zone = d.get("zone")
        state = d.get("state")
        if zone and state is not None:
            log.info(f"[MQTT] Dashboard: Zone {zone} → {'OPEN' if state else 'CLOSE'}")
            # Manual commands always win over auto logic (no min-run / daily-cap
            # blocking), but opens are still bounded by the MAX_IRRIGATE_SECS
            # watchdog. Only one physical relay exists right now, so
            # command_valve() drives it for whichever zone was commanded.
            command_valve(zone, bool(state), "manual")
    except Exception as e:
        log.error(f"[MQTT] Message error: {e}")

def init_mqtt():
    global mqtt_conn
    if not HAS_MQTT:
        return
    try:
        cid = f"pi-brain-{FARM_ID}"
        mqtt_conn = mqtt_client.Client(client_id=cid)
        mqtt_conn.on_connect = mqtt_on_connect
        mqtt_conn.on_message = mqtt_on_message
        mqtt_conn.reconnect_delay_set(5, 60)
        mqtt_conn.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
        mqtt_conn.loop_start()
        log.info(f"[MQTT] Connecting to {MQTT_HOST}…")
    except Exception as e:
        log.error(f"[MQTT] Init failed: {e}")
        mqtt_conn = None

def publish_dashboard():
    """Push full system state to MQTT → dashboard updates in real time."""
    if not mqtt_conn:
        return
    try:
        payload = {
            "source":      "pi_brain",
            "farm":        FARM_ID,
            "timestamp":   datetime.now().isoformat(),
            "weather":     weather,
            "ndvi":        ndvi_state,
            "auto_mode":   auto_mode,
            "schedule":    schedule_summary(),
            "zones": [
                {
                    "id":       z["id"],
                    "name":     z["name"],
                    "moisture": node_data[z["node_id"]]["moisture"],
                    # No real per-zone LoRa field nodes yet — the one physical
                    # relay wired to this Pi stands in for whichever zone is
                    # commanded, so report its real state here rather than
                    # node_data's (always-False, no hardware) value. Otherwise
                    # the dashboard's state-sync logic force-closes the valve
                    # again a few seconds after every real OPEN command.
                    "valve":    valve_state(z["id"]),
                    "temp":     node_data[z["node_id"]]["temp"],
                    "online":   (time.time() - node_data[z["node_id"]]["last_seen"]) < (150 if LORA_ZONES else 30),
                    "rssi":     node_data[z["node_id"]].get("rssi"),
                }
                for z in ZONES
            ],
            # Flat fields for dashboard compatibility
            "moisture":    [node_data[z["node_id"]]["moisture"] for z in ZONES],
            "temperature": weather["temp"],
            "humidity":    weather["humidity"],
            "valve":       [valve_state(z["id"]) for z in ZONES],
            "flow_lpm":    flow_lpm(10.0), "litres_today": {str(k): round(v, 1) for k, v in litres_today.items()},
            "estop":       estop_active(), "zone_fault": {str(k): v for k, v in zone_fault.items()},
            "pico_online": all(
                (time.time() - node_data[z["node_id"]]["last_seen"]) < 30
                for z in ZONES
            ),
        }
        mqtt_conn.publish(TOPIC_DATA, json.dumps(payload))
    except Exception as e:
        log.error(f"[MQTT] Publish error: {e}")

# ══════════════════════════════════════════════════════════════════════
# MAIN LOOP
# ══════════════════════════════════════════════════════════════════════

FAILSAFE_HARD_CUTOFF_S = MAX_IRRIGATE_SECS + 120   # the relay is never energised longer than this, whatever else happens

def sd_notify(msg):
    """Tell systemd we are alive (WatchdogSec in agrisat.service). No-op outside systemd."""
    addr = os.environ.get("NOTIFY_SOCKET")
    if not addr:
        return
    try:
        if addr.startswith("@"):
            addr = "\0" + addr[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.connect(addr)
            s.sendall(msg.encode())
    except Exception:
        pass

def _failsafe_thread():
    """Independent of the main loop: if the relay has been energised past the hard cutoff (main loop hung,
    watchdog bug, stuck network call) drive the pin LOW directly. Systemd then restarts a hung process."""
    while True:
        time.sleep(5)
        try:
            t0 = physical_open_since
            if physical_valve_open and t0 and time.time() - t0 > FAILSAFE_HARD_CUTOFF_S:
                log.error(f"[Failsafe] relay energised {time.time() - t0:.0f}s > {FAILSAFE_HARD_CUTOFF_S}s — forcing CLOSED")
                all_relays_off()
                valve_open_since.clear()
        except Exception as e:
            log.error(f"[Failsafe] {e}")

def safe_off():
    """`brain.py --safe-off` (run by systemd after the service stops or crashes): drive the relay pin LOW."""
    if HAS_GPIO:
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in dict.fromkeys(VALVE_PINS):
            GPIO.setup(pin, GPIO.OUT, initial=_lvl(False))
            GPIO.output(pin, _lvl(False))
    print(f"valve relays {VALVE_PINS} driven to OFF (closed)")

def test_zones(secs=8, sleep=time.sleep):
    """`brain.py --test-zones [secs]`: commissioning check. Opens each zone in turn for `secs`, reports the relay and (with a flow
    sensor) the measured flow, and ALWAYS ends with every relay off. Run it with the service stopped (`sudo agrisat test`)."""
    init_valve_gpio()
    init_lora_modem()
    ok = True
    try:
        for z in ZONES:
            zid = z["id"]; pin = zone_pin(zid)
            if zid in LORA_ZONES:                                   # a faraway zone: ask its field node and wait for its signed answer
                print(f"Zone {zid} (remote LoRa node {zid}): ", end="", flush=True)
                if lora_modem is None:
                    print("cannot reach it: no LoRa modem connected, no key, or pyserial missing (see the log)"); ok = False; continue
                _open_secs_hint[zid] = int(secs) + 10
                if not command_valve(zid, True, "manual"):
                    print("the open command was refused (E-stop pressed or another valve open)"); ok = False; continue
                t0 = time.time(); confirmed = False
                while time.time() - t0 < secs:
                    sleep(0.5); lora_housekeeping()
                    nd = node_data.get(_node_for_zone(zid)) or {}
                    if nd.get("valve") and nd.get("last_seen", 0) > t0:
                        confirmed = True
                nd = node_data.get(_node_for_zone(zid)) or {}
                command_valve(zid, False, "manual"); sleep(1.0)
                lit = nd.get("litres"); rssi = nd.get("rssi")
                print(("the node CONFIRMED it opened" if confirmed else "NO ANSWER from the node (check its power, antenna, key and the distance)")
                      + (f"; signal {rssi:.0f} dBm" if rssi is not None else "") + (f"; {lit:.1f} L measured at the node" if lit is not None else ""))
                ok = ok and confirmed
                continue
            print(f"Zone {zid} (GPIO{pin}): ", end="", flush=True)
            if estop_active():
                print("EMERGENCY STOP is pressed: aborted"); ok = False; break
            valve_open_since.clear(); valve_open_since[zid] = time.time(); sync_relays()
            with _flow_lock:
                p0 = flow_pulses
            t0 = time.time(); stopped = False
            while time.time() - t0 < secs:
                sleep(0.5)
                if estop_active():
                    stopped = True; break
            with _flow_lock:
                pulses = flow_pulses - p0
            valve_open_since.clear(); all_relays_off()
            if stopped:
                print("EMERGENCY STOP pressed during the test: aborted"); ok = False; break
            if FLOW_PIN is None:
                print(f"relay switched for {secs}s (no flow sensor configured: listen for the valve click and check water by eye)")
            else:
                lpm = (pulses / FLOW_PULSES_PER_L) / (secs / 60.0)
                good = lpm >= FLOW_MIN_LPM
                ok = ok and good
                print(f"{pulses} pulses = {pulses / FLOW_PULSES_PER_L:.2f} L, {lpm:.1f} L/min -> {'PASS' if good else 'FAIL (no / too little flow)'}")
    finally:
        valve_open_since.clear(); all_relays_off()
    print("all relays are OFF." + ("" if ok else "  THE TEST DID NOT PASS."))
    return ok

def _shutdown(signum, frame):
    """systemd stop/restart (SIGTERM) or Ctrl-C: close every valve and release the relay pin LOW before exiting,
    otherwise an energised relay would stay latched open after the program is gone."""
    log.warning(f"[Brain] signal {signum} received — closing all valves and exiting")
    try:
        stop_all_valves()
    except Exception as e:
        log.error(f"[Brain] stop_all_valves failed: {e}")
    try:
        if LORA_ZONES:
            node_send(0, "X")
        all_relays_off()
        if HAS_GPIO:
            GPIO.cleanup()
    except Exception:
        pass
    raise SystemExit(0)

def main():
    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)
    log.info("══════════════════════════════════════════")
    log.info("  TERRA-CORE Pi Brain starting…")
    log.info(f"  Farm ID: {FARM_ID}")
    log.info("══════════════════════════════════════════")

    init_lora()
    init_valve_gpio()
    init_lora_modem()
    threading.Thread(target=_failsafe_thread, daemon=True, name="failsafe").start()
    sd_notify("READY=1")
    init_mqtt()
    load_state()
    load_schedule()
    if auto_mode:
        log.warning("[Safety] AGRISAT_AUTO_START=1 — starting in AUTO mode")
    else:
        log.info("[Safety] Starting in MANUAL mode — no automatic irrigation until auto mode is enabled "
                 "from the dashboard (or AGRISAT_AUTO_START=1). Runs follow data/decision.json from the daily job.")

    last_decision_fetch = 0
    last_publish_runs   = 0
    last_weather_read = 0
    last_decision     = 0
    last_publish      = 0

    while True:
        now = time.time()

        # Read weather every 30s
        if now - last_weather_read > 30:
            read_weather()
            last_weather_read = now

        # Pull the central decision every 30 min (real-time rain hold refreshed with it)
        if now - last_decision_fetch > DECISION_REFRESH_S:
            refresh_decision()
            refresh_rain_guard()
            last_decision_fetch = now

        # Verified run durations (only confirmed flow counts); publish when new ones exist
        track_confirmed_runs()
        if now - last_publish_runs > 300:
            publish_confirmed_runs()
            last_publish_runs = now

        # Run irrigation decisions every 60s
        if now - last_decision > 60:
            decide_irrigation()
            last_decision = now

        # Safety watchdog — force-close runs past MAX_IRRIGATE_SECS
        enforce_valve_limits()

        # Push to dashboard every 3s
        if now - last_publish > 3:
            publish_dashboard()
            last_publish = now

        sd_notify("WATCHDOG=1")
        time.sleep(1)

if __name__ == "__main__":
    if "--safe-off" in sys.argv:
        safe_off()
        sys.exit(0)
    if "--test-zones" in sys.argv:
        nums = [a for a in sys.argv[1:] if a.replace(".", "", 1).isdigit()]
        sys.exit(0 if test_zones(float(nums[0]) if nums else 8) else 1)
    try:
        main()
    except KeyboardInterrupt:
        log.info("[Brain] Stopped by user")
        if HAS_LORA and lora_radio:
            BOARD.teardown()
    except Exception:
        # crash: close the valves before dying (systemd restarts us and also runs --safe-off)
        log.exception("[Brain] CRASH — closing all valves")
        try:
            stop_all_valves()
        except Exception:
            pass
        try:
            all_relays_off()
        except Exception:
            pass
        raise
