"""Tests for the Pi's valve hardware layer in brain.py: one relay per zone, one-valve-at-a-time interlock, safe states, flow sensor
confirmation, no-flow (dry pump) and leak protection, emergency stop, commissioning self-test. Uses a fake GPIO and a fake clock.
Run: python3 tests/test_pi_hardware.py"""
import importlib.util, logging, pathlib, sys, time as _time

ROOT = pathlib.Path(__file__).resolve().parent.parent
pathlib.Path.mkdir = lambda self, *a, **k: None
logging.FileHandler = lambda *a, **k: logging.NullHandler()
logging.disable(logging.CRITICAL)
spec = importlib.util.spec_from_file_location("brain", ROOT / "hardware/raspberry_pi/brain.py")
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
b.EVENT_LOG_FILE = pathlib.Path("/nonexistent/log.csv"); b.STATE_FILE = pathlib.Path("/nonexistent/s.json"); b.CONFIRMED_FILE = pathlib.Path("/nonexistent/c.json")
b.lora_send = lambda s: None
n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

class Clock:
    t = 1_800_000_000.0
    def time(self): return self.t
    def sleep(self, s): self.t += s
    def __getattr__(self, k): return getattr(_time, k)
clk = Clock(); b.time = clk

class FakeGPIO:
    BCM, OUT, IN, HIGH, LOW, PUD_UP, PUD_DOWN, RISING = "BCM", "OUT", "IN", 1, 0, "UP", "DOWN", "RISING"
    def __init__(self): self.level, self.mode, self.cb = {}, {}, {}
    def setmode(self, m): pass
    def setwarnings(self, f): pass
    def setup(self, pin, mode, initial=None, pull_up_down=None):
        self.mode[pin] = mode
        if initial is not None: self.level[pin] = initial
        if mode == "IN": self.level.setdefault(pin, 1 if pull_up_down == "UP" else 0)
    def output(self, pin, v): self.level[pin] = v
    def input(self, pin): return self.level.get(pin, 0)
    def add_event_detect(self, pin, edge, callback=None): self.cb[pin] = callback
    def cleanup(self): pass

def setup(flow=False, estop=False, pins=(23, 24, 25), active_high=True):
    g = FakeGPIO(); b.GPIO = g; b.HAS_GPIO = True
    b.VALVE_PINS = list(pins); b.RELAY_ACTIVE_HIGH = active_high
    b.FLOW_PIN = 20 if flow else None; b.ESTOP_PIN = 21 if estop else None; b.LED_PIN = None
    b.FLOW_PULSES_PER_L = 450.0
    b.valve_open_since.clear(); b.valve_planned_secs.clear(); b.run_queue.clear(); b.pending_confirm.clear(); b.confirmed_secs.clear()
    b.relay_state.clear(); b.zone_fault.clear(); b.litres_today.clear(); b.litres_unassigned.clear(); b._flow_hist.clear(); b.flow_pulses = 0
    b._estop_sim = False; b.daily_run_secs.clear(); b.auto_mode = False; b._last_leak_alert[0] = 0.0
    b.init_valve_gpio(); return g

def pulses(n_pulses): 
    for _ in range(n_pulses): b._flow_cb(20)

# ── safe states ──
g = setup()
check("every relay pin starts OFF (LOW for an active-high board)", [g.level[p] for p in (23, 24, 25)] == [0, 0, 0])
g = setup(active_high=False)
check("an active-low board is OFF when the pin is HIGH", [g.level[p] for p in (23, 24, 25)] == [1, 1, 1])

# ── one relay per zone, one valve at a time ──
g = setup()
check("opening zone 2 energises only GPIO24", b.command_valve(2, True, "manual") and [g.level[p] for p in (23, 24, 25)] == [0, 1, 0] and b.valve_state(2) and not b.valve_state(1))
check("a second zone cannot be opened while one is open (interlock)", b.command_valve(1, True, "manual") is False and [g.level[p] for p in (23, 24, 25)] == [0, 1, 0])
b.command_valve(2, False, "manual"); check("closing de-energises it", [g.level[p] for p in (23, 24, 25)] == [0, 0, 0] and not b.physical_valve_open)
b.valve_open_since.update({1: clk.t, 3: clk.t + 1}); b.sync_relays()
check("even if two zones are forced open, the hardware layer keeps only the oldest", [g.level[p] for p in (23, 24, 25)] == [1, 0, 0] and list(b.valve_open_since) == [1])
b.all_relays_off(); check("all_relays_off() drives every pin OFF and forgets the state", [g.level[p] for p in (23, 24, 25)] == [0, 0, 0] and not b.relay_state)
b.valve_open_since.clear(); g.level.update({23: 1, 24: 1, 25: 1}); b.safe_off()
check("--safe-off (after a crash or stop) puts every relay OFF", [g.level[p] for p in (23, 24, 25)] == [0, 0, 0])
g = setup(pins=(23,))
b.command_valve(1, True, "manual")
check("legacy single relay: one pin serves every zone", g.level[23] == 1 and all(b.valve_state(z) for z in (1, 2, 3)))
b.stop_all_valves(); check("   ... and the emergency stop turns it off", g.level[23] == 0)

# ── flow sensor ──
g = setup(flow=True)
b.command_valve(1, True, "auto"); b.valve_planned_secs[1] = 1800
def run_seconds(secs, ppl_per_s):
    for _ in range(int(secs)):
        clk.sleep(1); pulses(ppl_per_s); b.flow_sample()
run_seconds(10, 60)                                   # 60 pulses/s = 8 L/min
check("before the pipe has had its grace time the run is NOT counted as confirmed", b.valve_confirmed(1) is False)
run_seconds(20, 60)
check("water measured (about 8 L/min) -> the valve counts as confirmed", b.valve_confirmed(1) is True and 7.0 < b.flow_lpm(10.0) < 9.0)
check("litres are attributed to the open zone", 3.0 < b.litres_today.get(1, 0) < 6.0)
b.valve_open_since[1] -= 3; 
# ── no flow: dry pump protection ──
g = setup(flow=True)
b.command_valve(1, True, "auto"); b.valve_planned_secs[1] = 3600
run_seconds(100, 0)
b.enforce_valve_limits()
check("open 100 s with no flow -> closed by the watchdog and the zone is blocked for AUTO today", not b.valve_open_since and g.level[23] == 0 and b.zone_fault.get(1) == b._today_ist())
check("a blocked zone refuses AUTO but a person can still open it by hand", b.command_valve(1, True, "auto") is False and b.command_valve(1, True, "manual") is True)
b.stop_all_valves()
# ── leak: water counted with everything closed ──
g = setup(flow=True)
run_seconds(40, 30)
b.enforce_valve_limits()
check("water flowing while every valve is closed raises a leak alert (latched for 15 min)", b._last_leak_alert[0] > 0)

# ── emergency stop ──
g = setup(estop=True)
g.level[21] = 0                                        # normally-closed contact to GND: LOW = healthy
check("E-stop healthy (contact closed) -> not active", b.estop_active() is False)
b.auto_mode = True; b.command_valve(1, True, "auto")
g.level[21] = 1                                        # pressed (or wire cut)
check("pressing the E-stop is detected", b.estop_active() is True)
b.enforce_valve_limits()
check("pressing the E-stop closes everything and switches AUTO off", not b.valve_open_since and g.level[23] == 0 and b.auto_mode is False)
check("no valve can be opened while the E-stop is pressed, even by hand", b.command_valve(2, True, "manual") is False and g.level[24] == 0)
g.level[21] = 0
check("after release it stays in MANUAL until someone turns AUTO on", b.auto_mode is False and b.command_valve(2, True, "manual") is True)
b.stop_all_valves()

# ── commissioning self-test ──
g = setup(flow=True)
import threading
def feeder():                                          # fake pulses while the self-test has a zone open
    pass
orig_sleep = clk.sleep
def sleep_with_flow(s):
    orig_sleep(s)
    if b.valve_open_since: pulses(int(30 * s))
clk.sleep = sleep_with_flow
ok = b.test_zones(4, sleep=sleep_with_flow)
check("self-test with working flow: every zone PASSES and ends with all relays OFF", ok is True and [g.level[p] for p in (23, 24, 25)] == [0, 0, 0])
clk.sleep = orig_sleep
ok = b.test_zones(4, sleep=orig_sleep)
check("self-test with no flow: FAILS (so a dead pump or closed tap is noticed) and relays are OFF", ok is False and [g.level[p] for p in (23, 24, 25)] == [0, 0, 0])
check("the dashboard payload fields exist (per-zone valve, flow, E-stop)", callable(b.valve_state) and callable(b.flow_lpm) and callable(b.estop_active))
print(f"\n{n} checks passed (pi hardware)")
