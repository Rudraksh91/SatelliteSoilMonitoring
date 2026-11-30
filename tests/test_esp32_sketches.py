"""Syntax-checks the two ESP32 sketches against minimal stand-ins for the Arduino API (tests/esp32/stubs). This catches typos and wrong
function signatures in OUR code. It is NOT a build with the real Arduino-ESP32 core and the real LoRa library: compile once in the
Arduino IDE on your own computer. Needs g++.   Run: python3 tests/test_esp32_sketches.py"""
import pathlib, shutil, subprocess, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
if not shutil.which("g++"):
    print("g++ not found: skipped"); sys.exit(0)
n = 0
def check(name, cond, detail=""):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name + (("\n" + detail) if (detail and not cond) else ""))
    if not cond: sys.exit(1)
for sk, folder in (("terra_lora_node", "terra_lora_node"), ("terra_lora_modem", "terra_lora_modem")):
    d = ROOT / "hardware/esp32" / folder
    inc = ["-I", str(ROOT / "tests/esp32/stubs"), "-I", str(d)] + (["-I", str(ROOT / "hardware/esp32/terra_lora_modem")] if folder == "terra_lora_node" else [])
    r = subprocess.run(["g++", "-std=c++17", "-fsyntax-only", "-Wall", "-Wextra", "-Wno-unused-function", "-x", "c++"] + inc + [str(d / f"{sk}.ino")], capture_output=True, text=True)
    check(f"{sk}.ino compiles against the API stand-ins", r.returncode == 0, r.stderr[:1500])
print(f"\n{n} checks passed (sketch syntax)")
