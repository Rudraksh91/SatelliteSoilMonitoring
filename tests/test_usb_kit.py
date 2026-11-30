"""Offline checks for the pendrive kit (no network): the launchers parse, the demo patches still match index.html,
every library URL the builder vendors is really used by the pages, and the Pi installer is current and key-free.
Run: python3 tests/test_usb_kit.py"""
import re, subprocess, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_usb_kit as B

n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

for sh in ("START_HERE_RaspberryPi_or_Linux.sh", "START_HERE_Mac.command"):
    check(f"{sh} has valid shell syntax", subprocess.run(["bash", "-n", str(ROOT / "usb_kit" / sh)]).returncode == 0)
check("Windows launcher has both buttons and the demo server", all(s in (ROOT / "usb_kit/launcher/windows.ps1").read_text() for s in ("Install on a Raspberry Pi", "Run the demo", "HttpListener")))
page = (ROOT / "index.html").read_text() + (ROOT / "farmer.html").read_text()
check("every library the builder vendors is still used by the pages", all(u in page for u in B.LIBS))
index = (ROOT / "index.html").read_text()
for old in ("https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/data/decision.json", "c._ageH<=48&&", "if(d._ageH>48){",
            "if ('serviceWorker' in navigator) {\n  window.addEventListener('load', () => {\n    navigator.serviceWorker.register('sw.js')"):
    check(f"demo patch target still exists: {old[:45]}...", old in index)
check("the pages load fonts from Google (the builder replaces them with local files)", "fonts.googleapis.com" in index)
check("the Pi installer in the repo is current, signed and has no personal key", B.check_installer().name == "install_agrisat_pi.sh")
check("the kit never ships a PERSONAL installer", "PERSONAL" not in " ".join(p.name for p in (ROOT / "usb_kit").rglob("*")))
print(f"\n{n} checks passed (usb kit)")
