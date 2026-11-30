"""The ESP32 LoRa field node's real C++ logic (hardware/esp32/terra_lora_node/node_core.h), compiled on this computer and driven from
Python. Checks the crypto against hashlib/hmac, the wire format against brain.py (both directions) and the safety rules of the node:
dead-man, own timer, absolute limit, emergency stop, no-flow, replay, tampering. Needs g++.   Run: python3 tests/test_esp32_node.py"""
import hashlib, hmac, importlib.util, logging, os, pathlib, random, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
if not shutil.which("g++"):
    print("g++ not found: skipped"); sys.exit(0)
pathlib.Path.mkdir = lambda self, *a, **k: None
logging.FileHandler = lambda *a, **k: logging.NullHandler(); logging.disable(logging.CRITICAL)
spec = importlib.util.spec_from_file_location("brain", ROOT / "hardware/raspberry_pi/brain.py")
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)
b.EVENT_LOG_FILE = pathlib.Path("/nonexistent/log.csv"); b.STATE_FILE = pathlib.Path("/nonexistent/s.json")

exe = pathlib.Path(tempfile.mkdtemp()) / "node_host"
r = subprocess.run(["g++", "-std=c++17", "-O1", "-Wall", "-Wextra", "-Werror", "-o", str(exe), str(ROOT / "tests/esp32/node_host.cpp")], capture_output=True, text=True)
if r.returncode:
    print(r.stderr); sys.exit(1)

n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

KEY = bytes(range(1, 33)); KEYHEX = KEY.hex()
class Host:
    def __init__(self): self.p = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1); self.t = 0
    def send(self, line): self.p.stdin.write(line + "\n"); self.p.stdin.flush()
    def talk(self, line, expect=1):                       # one command, read exactly `expect` answer lines
        self.send(line); return [self.p.stdout.readline().strip() for _ in range(expect)]
    def drain(self):                                      # everything the node printed so far (use after a marker command)
        self.send("STATE"); out = []
        while True:
            l = self.p.stdout.readline().strip()
            if l.startswith("LASTSEQ"): out.append(l); break
            out.append(l)
        return out
    def init(self, node=1, key=KEYHEX, flow=0, last=0, boot=1):
        self.send(f"INIT {node} {key} {flow} {last} {boot}"); self.t = 0; return self.drain()
    def time(self, ms): self.t = ms; self.send(f"TIME {ms}")
    def rx(self, frame): self.send(f"RX {frame}"); return self.drain()
    def tick(self): self.send("TICK"); return self.drain()
    def close(self): self.p.stdin.close(); self.p.wait(timeout=5)
def state(lines):
    d = {}
    for l in lines:
        if l.startswith(("OPEN", "FLAGS", "LASTSEQ", "ACCEPT")): k, v = l.split(); d[k] = int(v)
    d["tx"] = [l[3:].strip() for l in lines if l.startswith("TX ")]
    d["relay"] = [int(l.split()[1]) for l in lines if l.startswith("RELAY")]
    return d

# ── crypto: the C++ HMAC-SHA256 equals Python's for many keys and messages ──
h = Host()
rfc = h.talk("HMAC " + b"Jefe".hex() + " what do ya want for nothing?")[0].split()[1]
check("HMAC-SHA256 matches RFC 4231 test case 2", rfc == "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843")
rng = random.Random(3); bad = 0
for _ in range(300):
    key = bytes(rng.randrange(256) for _ in range(rng.choice([1, 8, 32, 63, 64, 65, 100]))); msg = "".join(rng.choice("abcXYZ0123,. ") for _ in range(rng.randrange(0, 200))).strip()
    if msg == "": msg = "x"
    got = h.talk("HMAC " + key.hex() + " " + msg)[0].split()[1]
    bad += got != hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()
check("300 random keys/messages (incl. keys longer than a block): C++ HMAC == Python hmac", bad == 0)
h.close()

b.LORA_KEY = KEY
def P(seq, cmd, a=0, node=1, key=KEY): return b.lora_frame("P", node, seq, cmd, a, key=key)

# ── boot state and a normal run ──
h = Host(); out = state(h.init())
check("boot: the relay is driven OFF", out["relay"] == [0] and out["OPEN"] == 0)
h.time(1000); out = state(h.rx(P(100, "O", 600)))
check("a correctly signed OPEN is accepted: relay ON and a status frame goes out", out["ACCEPT"] == 1 and out["OPEN"] == 1 and out["relay"] == [1] and len(out["tx"]) == 1)
st = b.lora_parse(out["tx"][0])
check("the node's status frame passes Python's authentication and says: open, 600 s left", st and st["dir"] == "N" and st["cmd"] == "S" and st["a"] == 1 and 598 <= st["b"] <= 600)
b.LORA_ZONES = {1}; b.executed.clear(); b.node_data[0x11].update(valve=False, last_seen=0)
check("   (Pi: first copy applied)", b.lora_modem_line("RX -88 7.5 " + out["tx"][0]) is not None and b.node_data[0x11]["valve"] is True)
check("   (Pi: the same frame again is a replay and is ignored)", b.lora_modem_line("RX -88 7.5 " + out["tx"][0]) is None)
h.time(5000); out = state(h.rx(P(101, "C")))
check("CLOSE: relay OFF, status says closed", out["OPEN"] == 0 and out["relay"] == [0] and b.lora_parse(out["tx"][0])["a"] == 0)

# ── no key provisioned: fail closed ──
h = Host(); h.init(key="-"); h.time(1000)
check("a node with NO key refuses even a perfectly formed frame signed with the empty key", state(h.rx(P(1, "O", 60, key=b"")))["OPEN"] == 0)
h.close()

# ── authentication and replay ──
h = Host(); h.init(); h.time(1000)
f = P(200, "O", 300)
tampered = f[:-1] + ("0" if f[-1] != "0" else "1")
check("a frame with one wrong MAC character is refused (relay stays OFF)", state(h.rx(tampered))["OPEN"] == 0)
check("a frame signed with another key is refused", state(h.rx(P(201, "O", 300, key=b"x" * 32)))["OPEN"] == 0)
check("a frame for another node is refused", state(h.rx(P(202, "O", 300, node=2)))["OPEN"] == 0)
check("changing the run time inside a signed frame breaks the signature", state(h.rx(f.replace(",300,", ",3000,")))["OPEN"] == 0)
check("a status-direction frame (reflection) is refused", state(h.rx(b.lora_frame("N", 1, 203, "S", 1, 5, 0, 0)))["OPEN"] == 0)
check("junk, empty and over-long lines never open the valve", all(state(h.rx(j))["OPEN"] == 0 for j in ("", ",,,,,,,,,", "TC1", "TC1,P,1,1,O,1,0,0,0," + "0" * 16, "A" * 500, "TC1,P,1,-5,O,60,0,0,0,0000000000000000")))
check("a good frame still works after all that", state(h.rx(f))["OPEN"] == 1)
check("the same good frame again is a replay: refused", state(h.rx(f))["ACCEPT"] == 0)
check("an older sequence number is refused", state(h.rx(P(150, "C")))["OPEN"] == 1)
h.close()
h = Host(); h.init(last=500); h.time(1)
check("after a reboot the saved last sequence still blocks old captured frames", state(h.rx(P(499, "O", 60)))["OPEN"] == 0 and state(h.rx(P(501, "O", 60)))["OPEN"] == 1)
h.close()
rng = random.Random(9); h = Host(); h.init(); h.time(10); acc = 0
for _ in range(1500):
    s = "".join(rng.choice("TC1,PNO0123456789abcdef") for _ in range(rng.randrange(1, 90))); acc += state(h.rx(s))["ACCEPT"]
check("1500 random garbage lines: none accepted, the program never crashes", acc == 0)
h.close()

# ── safety rules that live ON the node ──
h = Host(); h.init(); h.time(0); h.rx(P(1, "O", 3600))
h.time(100_000); h.rx(P(2, "H")); out = state(h.tick())
check("a keep-alive frame resets the dead-man timer: still open after 100 s", out["OPEN"] == 1)
h.time(100_000 + 181_000); out = state(h.tick())
check("DEAD-MAN: 181 s with no valid frame from the Pi -> the node closes by itself (flag 4)", out["OPEN"] == 0 and out["FLAGS"] == 4 and out["relay"] == [0])
check("   ... and reports it with a signed status frame", b.lora_parse(out["tx"][-1])["d"] == 4)
h.close()
h = Host(); h.init(); h.time(0); h.rx(P(1, "O", 90))
for t in range(10_000, 100_000, 10_000): h.time(t); h.rx(P(1 + t // 10_000, "H"))
h.time(91_000); out = state(h.tick())
check("OWN TIMER: the run is 90 s as commanded and the node closes at 90 s even if the Pi never says CLOSE (flag 8)", out["OPEN"] == 0 and out["FLAGS"] == 8)
h.close()
h = Host(); h.init(); h.time(0); out = state(h.rx(P(1, "O", 99999)))
check("ABSOLUTE LIMIT: a request for 99999 s is cut to 120 min by the node (7200 s left at most)", b.lora_parse(out["tx"][0])["b"] <= 7200)
h.close()
h = Host(); h.init(); h.time(0); h.send("ESTOP 1"); out = state(h.rx(P(1, "O", 600)))
check("E-STOP pressed: an OPEN is refused and says so (flag 2)", out["OPEN"] == 0 and b.lora_parse(out["tx"][0])["d"] == 2)
h.send("ESTOP 0"); h.time(10); h.rx(P(2, "O", 600)); h.send("ESTOP 1"); h.time(20); out = state(h.tick())
check("E-stop pressed while open closes the valve at once", out["OPEN"] == 0 and out["FLAGS"] == 2)
h.close()
h = Host(); h.init(flow=1); h.time(0); h.rx(P(1, "O", 3600)); closed_at = None; seq = 2
for t in range(1000, 200_000, 1000):
    h.time(t); h.send("FLOW 0"); out = state(h.tick())
    if t % 20_000 == 0: h.rx(P(seq, "H")); seq += 1
    if out["OPEN"] == 0: closed_at = t; break
check("NO FLOW: the node closes by itself about 80 s after opening when no water moves (flag 1)", closed_at is not None and 79_000 <= closed_at <= 90_000)
h.close()
h = Host(); h.init(flow=1); h.time(0); h.rx(P(1, "O", 3600)); pulses = 0; seq = 2; still_open = True
for t in range(1000, 150_000, 1000):
    h.time(t); pulses += 60; h.send(f"FLOW {pulses}"); out = state(h.tick())
    if t % 20_000 == 0: h.rx(P(seq, "H")); seq += 1
    still_open = out["OPEN"] == 1
check("with real flow (about 8 L/min) the node keeps the valve open", still_open)
st = b.lora_parse(state(h.rx(P(seq, "Q")))["tx"][-1])
check("the status frame reports litres of this run (decilitres)", st["c"] > 100)
h.close()

# ── the Pi side talks to the same node ──
b.executed.clear(); b.lora_outbox.clear(); b.LORA_ZONES = {1}; b.LORA_KEY = KEY
h = Host(); h.init(); h.time(1000)
b.node_send(1, "O", 120); frame = b.lora_outbox[-1]
check("a frame built by brain.node_send() is accepted by the C++ node", state(h.rx(frame))["OPEN"] == 1)
b.node_send(1, "C"); check("... and so is the next CLOSE (sequence numbers keep rising)", state(h.rx(b.lora_outbox[-1]))["OPEN"] == 0)
h.close()
print(f"\n{n} checks passed (esp32 node, real C++ vs Python)")
