"""The Pi's side of the long-range link (brain.py): remote zones are switched by authenticated frames through the ESP32 modem, with
keep-alive, retries, confirmation, interlock across local and remote zones, and fail-closed behaviour. Fake modem, fake clock.
Run: python3 tests/test_lora_link.py"""
import importlib.util, logging, pathlib, sys, time as _time

ROOT = pathlib.Path(__file__).resolve().parent.parent
pathlib.Path.mkdir = lambda self, *a, **k: None
logging.FileHandler = lambda *a, **k: logging.NullHandler(); logging.disable(logging.CRITICAL)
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
KEY = bytes(range(1, 33))

class FakeModem:
    def __init__(self): self.sent = []
    def send(self, frame): self.sent.append(frame)

def setup(remote=(2, 3), key=KEY, local_pins=(23, 24, 25)):
    b.LORA_KEY = key; b.LORA_ZONES = set(remote); b.VALVE_PINS = list(local_pins); b.HAS_GPIO = False
    b.FLOW_PIN = None; b.ESTOP_PIN = None
    b.valve_open_since.clear(); b.valve_planned_secs.clear(); b.run_queue.clear(); b.pending_confirm.clear(); b.confirmed_secs.clear()
    b.relay_state.clear(); b.zone_fault.clear(); b._open_tries.clear(); b._last_hb.clear(); b._open_secs_hint.clear(); b.lora_outbox.clear()
    b.executed.clear(); b.daily_run_secs.clear(); b.auto_mode = True
    for a in (0x11, 0x12, 0x13): b.node_data[a].update(valve=False, last_seen=0)
    b.lora_modem = FakeModem(); return b.lora_modem
def frames(m, cmd=None):
    out = [b.lora_parse(f) for f in m.sent]
    return [f for f in out if f and (cmd is None or f["cmd"] == cmd)]
def node_status(zone, state, left=0, dl=-1, flags=0, seq=None):
    seq = seq or (int(clk.t * 10) + 1000)
    return "RX -92 6.0 " + b.lora_frame("N", zone, seq, "S", state, left, dl, flags)

# ── fail closed ──
m = setup(key=b"")
check("remote zone without a LoRa key: OPEN is refused and nothing is left open", b.command_valve(2, True, "manual") is False and not b.valve_open_since and not m.sent)
m = setup()
check("a LoRa frame is well formed: TC1,P,<zone>,<seq>,O,<secs>,... with a 16-hex MAC", (lambda: (b._open_secs_hint.update({2: 900}), b.command_valve(2, True, "auto"))[1])() and
      frames(m, "O") and frames(m, "O")[0]["a"] == 900 and frames(m, "O")[0]["node"] == 2 and len(m.sent[0].split(",")[-1]) == 16)
check("the planned length (900 s) is what the node is told, not a default", frames(m, "O")[0]["a"] == 900)
check("a manual OPEN with no length is limited to the manual default (30 min)", (lambda: (b.command_valve(2, False, "manual"), m.sent.clear(), b.command_valve(2, True, "manual"))[2])() and frames(m, "O")[0]["a"] == b.MANUAL_OPEN_SECS)
b.command_valve(2, False, "manual")
check("CLOSE is sent twice (LoRa can drop a frame)", len(frames(m, "C")) >= 2)
seqs = [f["seq"] for f in frames(m)]
check("sequence numbers only ever go up", seqs == sorted(seqs) and len(set(seqs)) == len(seqs))
check("the sequence counter is kept in the persisted state", b.executed.get("lora_tx", 0) >= max(seqs))

# ── interlock across local and remote ──
m = setup(remote=(3,))
check("zone 1 (local relay) opens", b.command_valve(1, True, "manual") is True)
check("zone 3 (remote) cannot open while zone 1 runs: one valve at a time across both kinds", b.command_valve(3, True, "manual") is False and not frames(m, "O"))
b.command_valve(1, False, "manual")
check("a remote zone does not touch the local relay pins", b.command_valve(3, True, "manual") is True and not any(b.relay_state.get(z) for z in (1, 2, 3)))

# ── confirmation, keep-alive, retries ──
m = setup(remote=(2,)); b._open_secs_hint[2] = 1200; b.command_valve(2, True, "auto"); b.valve_planned_secs[2] = 1200
check("before the node answers, the zone is NOT confirmed", b.valve_confirmed(2) is False)
clk.sleep(12); b.lora_housekeeping()
check("no answer after 10 s: the OPEN is sent again (retry 2)", len(frames(m, "O")) == 2)
check("   ... with the remaining time, not a fresh full run", 1100 <= frames(m, "O")[1]["a"] <= 1200)
clk.sleep(1); check("a signed status 'open' from the node confirms it", b.lora_modem_line(node_status(2, 1, 1190)) is not None and b.valve_confirmed(2) is True)
m.sent.clear(); clk.sleep(31); b.lora_housekeeping()
check("while a remote valve is open the Pi sends a keep-alive every 30 s", len(frames(m, "H")) == 1)
m.sent.clear(); clk.sleep(31); b.lora_housekeeping(); check("   ... and again 30 s later", len(frames(m, "H")) == 1)
b.stop_all_valves()
check("emergency stop tells every node X (twice) and the Pi forgets the open zone", len(frames(m, "X")) >= 2 and not b.valve_open_since)

m = setup(remote=(2,)); b.command_valve(2, True, "manual")
for _ in range(5): clk.sleep(11); b.lora_housekeeping()
check("node never answers after 3 tries -> the Pi gives up, sends CLOSE and does not leave it 'open'", not b.valve_open_since and len(frames(m, "O")) == 3 and frames(m, "C"))

# ── what the node reports ──
m = setup(remote=(2,)); b.command_valve(2, True, "manual"); clk.sleep(30)
b.lora_modem_line(node_status(2, 1, 600)); clk.sleep(1)
check("node says CLOSED (its own timer ran out, flag 8) while the Pi thought it open -> the Pi records the close", b.lora_modem_line(node_status(2, 0, 0, -1, 8)) is not None and not b.valve_open_since)
m = setup(remote=(2,)); b.lora_modem_line(node_status(2, 0, 0, -1, 1))
check("a node reporting NO FLOW blocks that zone for AUTO today", b.zone_fault.get(2) == b._today_ist())

# ── forged and replayed frames are ignored ──
m = setup(remote=(2,)); good = node_status(2, 1, 100, seq=5_000_000)
check("a signed frame from a configured node is used", b.lora_modem_line(good) is not None)
check("the same frame again (replay) is ignored", b.lora_modem_line(good) is None)
check("a frame signed with another key is ignored", b.lora_modem_line("RX -90 5 " + b.lora_frame("N", 2, 9_000_000, "S", 1, 5, 0, 0, key=b"z" * 32)) is None)
check("a status frame for a node that is not remote is ignored", b.lora_modem_line("RX -90 5 " + b.lora_frame("N", 1, 9_000_001, "S", 1, 5, 0, 0)) is None)
check("a frame that claims to come from the Pi (reflection) is ignored", b.lora_modem_line("RX -90 5 " + b.lora_frame("P", 2, 9_000_002, "O", 600)) is None)
check("garbage lines from the modem never raise", all(b.lora_modem_line(j) is None for j in ("", "RX", "RX 1 2", "RX a b c", "READY 1", "\x00\xff", "RX -1 1 " + "A" * 400)))
check("the last accepted sequence per node is persisted (survives a Pi restart)", b.executed["lora_rx"]["2"] == 5_000_000)
# ── the whole installation remote: Pi at home, every valve at a field node ──
m = setup(remote=(1, 2, 3), local_pins=())
check("all three zones remote and no local relay pins: a normal OPEN goes out as a LoRa frame", b.command_valve(1, True, "manual") is True and frames(m, "O") and not b.relay_state)
b.command_valve(1, False, "manual")
b.init_lora_modem = lambda: None                       # the fake modem is already installed
def answering_sleep(s):
    clk.t += s
    for f in list(frames(m, "O")):                       # the field node answers every OPEN with a signed status frame
        b.lora_modem_line(node_status(f["node"], 1, 30, 5, 0, seq=int(clk.t * 10) + 7000 + len(m.sent)))
m = setup(remote=(1, 2, 3), local_pins=())
b.lora_modem = m
ok = b.test_zones(6, sleep=answering_sleep)
check("self-test with answering nodes: all three remote zones CONFIRMED and every valve is told to close at the end", ok is True and len(frames(m, "O")) >= 3 and len(frames(m, "C")) >= 6 and not b.valve_open_since)
m = setup(remote=(1, 2, 3), local_pins=())
ok = b.test_zones(6, sleep=lambda s: setattr(clk, "t", clk.t + s))
check("self-test with silent nodes FAILS (no answer) and the valves are told to close", ok is False and not b.valve_open_since and len(frames(m, "C")) >= 3)
b.lora_modem = None; m = setup(remote=(1, 2, 3), local_pins=()); b.lora_modem = None
check("self-test with no modem connected says so and fails instead of pretending", b.test_zones(6, sleep=lambda s: None) is False)
print(f"\n{n} checks passed (lora link, Pi side)")
