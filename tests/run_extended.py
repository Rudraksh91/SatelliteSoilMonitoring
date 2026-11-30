"""Extended checks that run inside the daily job's existing 'Model tests' step (the push token cannot add a new workflow file).
ADVISORY: a failure here prints a GitHub ::warning:: annotation but never stops the daily decision; only the model tests do that.
Covers: Pi gateway, signed-update logic, brain.py signature, and every JavaScript test (farmer app, autopilot, radar, proxy...)."""
import shutil, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
failed = []

def run(label, cmd):
    try:
        r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=180)
        ok = r.returncode == 0
        tail = (r.stdout + r.stderr).strip().splitlines()[-1:] or [""]
    except Exception as e:                                   # missing tool, timeout...
        ok, tail = False, [str(e)[:120]]
    print(("ok   " if ok else "FAIL ") + label + ("" if ok else "  -> " + tail[0]))
    if not ok:
        failed.append(label)
        print(f"::warning title=Extended check failed::{label}: {tail[0]}")

print("\n── extended (advisory) checks ──")
run("brain.py is signed (Pi updates)", [sys.executable, "scripts/sign_brain.py", "--check"])
for t in ("test_gateway", "test_update_signing", "test_whatsapp", "test_indices", "test_proxy_setup", "test_usb_kit", "test_pi_hardware", "test_lora_link", "test_esp32_node", "test_esp32_sketches"):
    run(t, [sys.executable, f"tests/{t}.py"])
if shutil.which("node"):
    for f in sorted((ROOT / "tests").glob("test_*.js")):
        run(f.name, ["node", str(f)])
else:
    print("::warning title=Extended check skipped::node is not installed, JavaScript tests were not run")
print(f"\nextended checks: {'all passed' if not failed else str(len(failed)) + ' failed (advisory): ' + ', '.join(failed)}")
