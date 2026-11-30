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

for sh in ("START_HERE_RaspberryPi_or_Linux.sh", "START_TERRA-CORE_Mac.command"):
    check(f"{sh} has valid shell syntax", subprocess.run(["bash", "-n", str(ROOT / "usb_kit" / sh)]).returncode == 0)
bat = (ROOT / "usb_kit/START_TERRA-CORE_Windows.bat").read_text()
check("Windows launcher starts Edge or Chrome in full-screen kiosk mode, with a plain-browser fallback",
      "--kiosk" in bat and "--edge-kiosk-type=fullscreen" in bat and "msedge.exe" in bat and "chrome.exe" in bat and 'start "" "%URL%"' in bat)
check("Windows launcher needs no Python or server; PowerShell is used only for the optional auto-start question", "python" not in bat.lower() and "powershell" not in bat.lower().split(":offer")[0])
page = (ROOT / "index.html").read_text() + (ROOT / "farmer.html").read_text()
check("every library the builder vendors is still used by the pages", all(u in page for u in B.LIBS))
index = (ROOT / "index.html").read_text()
for old in ("https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/data/decision.json", "c._ageH<=48&&", "if(d._ageH>48){",
            "if ('serviceWorker' in navigator) {\n  window.addEventListener('load', () => {\n    navigator.serviceWorker.register('sw.js')"):
    check(f"demo patch target still exists: {old[:45]}...", old in index)
check("index.html has a <head> for the file:// data shim, and the kit has the no-launcher entry page", "<head>" in index and (ROOT / "usb_kit/OPEN_TERRA-CORE.html").read_text().count("demo/welcome.html") >= 2)
check("the pages load fonts from Google (the builder replaces them with local files)", "fonts.googleapis.com" in index)
check("the Pi installer in the repo is current, signed and has no personal key", B.check_installer().name == "install_agrisat_pi.sh")
check("the kit never ships a PERSONAL installer", "PERSONAL" not in " ".join(p.name for p in (ROOT / "usb_kit").rglob("*")))

# ── the local launcher server (security rules + install path) on a throw-away copy of the kit ──
import json, os, shutil, socket, stat, tempfile, time, urllib.error, urllib.request
tmp = Path(tempfile.mkdtemp())
(tmp / "launcher").mkdir(); (tmp / "demo").mkdir(); (tmp / "installer").mkdir(); (tmp / "fakebin").mkdir()
shutil.copy2(ROOT / "usb_kit/launcher/server.py", tmp / "launcher/server.py")
shutil.copy2(ROOT / "usb_kit/welcome.html", tmp / "demo/welcome.html")
(tmp / "demo/index.html").write_text("<html>demo</html>"); (tmp / "installer/install_agrisat_pi.sh").write_text("#!/bin/sh\n")
term = tmp / "fakebin/x-terminal-emulator"; term.write_text("#!/bin/sh\n"); term.chmod(term.stat().st_mode | stat.S_IEXEC)

def start(port, extra_env):
    env = dict(os.environ, **extra_env); env["PATH"] = f"{tmp / 'fakebin'}:{env['PATH']}"
    pr = subprocess.Popen([sys.executable, str(tmp / "launcher/server.py"), "--no-browser", "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0: return pr
        time.sleep(0.1)
    raise SystemExit("server did not start")

def call(port, path, method="GET", headers=None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, headers=headers or {}, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=5) as r: return r.status, r.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()

s1 = start(7471, {})
try:
    st, body = call(7471, "/api/info"); info = json.loads(body); tok = info["token"]
    check("info: not a Pi on this computer, install file found, a long random token", st == 200 and info["isPi"] is False and info["installer"] and len(tok) >= 24)
    check("a request with a foreign Host header is refused (DNS rebinding)", call(7471, "/api/info", headers={"Host": "evil.example"})[0] == 403)
    check("install without the token is refused", call(7471, "/api/install", "POST")[0] == 403)
    check("install with a wrong token is refused", call(7471, "/api/install", "POST", {"X-Token": "x"})[0] == 403)
    check("install from a foreign web page (Origin) is refused even with the token", call(7471, "/api/install", "POST", {"X-Token": tok, "Origin": "https://evil.example"})[0] == 403)
    st, body = call(7471, "/api/install", "POST", {"X-Token": tok})
    check("install on a computer that is not a Raspberry Pi is refused", st == 403 and "not a Raspberry Pi" in body)
    check("path traversal outside the demo folder is not served", call(7471, "/../launcher/server.py")[0] in (403, 404) and "TOKEN" not in call(7471, "/..%2flauncher%2fserver.py")[1])
    check("PUT and DELETE are refused", call(7471, "/x", "PUT")[0] == 405 and call(7471, "/x", "DELETE")[0] == 405)
    check("the welcome page is served at / and has the Install and Demo choices", "Run the demo" in call(7471, "/welcome.html")[1] and "Install on a Raspberry Pi" in call(7471, "/welcome.html")[1])
    check("quit needs the token and then stops the server", call(7471, "/api/quit", "POST")[0] == 403 and call(7471, "/api/quit", "POST", {"X-Token": tok})[0] == 200)
    time.sleep(1); check("... the server process has exited", s1.poll() is not None)
finally:
    s1.kill()
s2 = start(7472, {"AGRISAT_FAKE_PI": "1", "AGRISAT_DRY_RUN": "1"})
try:
    tok = json.loads(call(7472, "/api/info")[1])["token"]
    st, body = call(7472, "/api/install", "POST", {"X-Token": tok}); j = json.loads(body)
    check("on a (simulated) Pi the install opens the installer in a terminal, with sudo, nothing else", st == 200 and j["dryRun"] and "sudo bash" in j["command"][-1] and "install_agrisat_pi.sh" in j["command"][-1])
finally:
    s2.kill(); shutil.rmtree(tmp, ignore_errors=True)

# ── kiosk: the launcher asks a Chromium browser for full screen without bars (a fake browser records what it was started with) ──
import importlib.util
spec = importlib.util.spec_from_file_location("kiosk_server", ROOT / "usb_kit/launcher/server.py"); ks = importlib.util.module_from_spec(spec); spec.loader.exec_module(ks)
ktmp = Path(tempfile.mkdtemp()); rec = ktmp / "args.txt"; fake = ktmp / "fakebrowser"
fake.write_text(f"#!/bin/sh\necho \"$@\" > {rec}\n"); fake.chmod(0o755)
os.environ["AGRISAT_BROWSER"] = str(fake)
check("a Chromium-family browser is found through AGRISAT_BROWSER", ks.find_browser() == str(fake))
ks.open_ui("http://127.0.0.1:7440/welcome.html", True)
for _ in range(40):
    if rec.exists() and rec.read_text().strip(): break
    time.sleep(0.1)
argv = rec.read_text() if rec.exists() else ""
check("kiosk start: --kiosk, its own profile folder and the welcome page address", "--kiosk" in argv and "terra-core-kiosk" in argv and "http://127.0.0.1:7440/welcome.html" in argv)
check("the welcome page is built for full screen (animation canvas, Exit and Full screen buttons)", all(s in (ROOT / "usb_kit/welcome.html").read_text() for s in ('id="c"', 'id="exit"', 'id="fs"', "requestFullscreen")))
os.environ.pop("AGRISAT_BROWSER", None); shutil.rmtree(ktmp, ignore_errors=True)
check("only the two start files are meant to be visible on the drive", B.VISIBLE == {"START_TERRA-CORE_Windows.bat", "START_TERRA-CORE_Mac.command"})

# ── the animated explainer ──
ex = (ROOT / "usb_kit/explainer.html").read_text()
texts = B.explainer_texts(ex)
scene_count = ex.split("const SCENES = [", 1)[1].split("/* ═════════ player", 1)[0].count("\n () =>")
check("explainer: eleven scenes (incl. the long-range LoRa scene), and captions exist for each in English, Hindi and Gujarati", scene_count == 11 and all(len(texts[l]) == 11 and all(len(s) > 20 for s in texts[l]) for l in ("en", "hi", "gu")))
check("explainer: Hindi and Gujarati captions really are in their scripts", all(any("\u0900" <= c <= "\u097f" for c in s) for s in texts["hi"]) and all(any("\u0a80" <= c <= "\u0aff" for c in s) for s in texts["gu"]))
check("explainer: honest about estimates and manual mode (no fake claims)", "estimates" in texts["en"][9] and "manual mode" in texts["en"][9] and "LoRa" in texts["en"][7] and "closes by itself" in texts["en"][7] and "sees through clouds" in texts["en"][1])
check("explainer: has play, pause, restart, language, voice and exit controls and keyboard shortcuts", all(s in ex for s in ('id="pp"', 'id="rs"', 'data-l="hi"', 'id="snd"', 'id="x"', "ArrowRight", "Space")))
check("welcome page links to the explainer, and the builder narrates it with English and Hindi voices", 'href="explainer.html"' in (ROOT / "usb_kit/welcome.html").read_text() and set(B.VOICES) == {"en", "hi"})

# ── Windows auto-start (opt-in, for the owner's own PC) ──
inf = (ROOT / "usb_kit/autorun.inf").read_text()
check("autorun.inf names the drive, its icon and offers the start file as the AutoPlay action", all(s in inf for s in ("label=TERRA-CORE", "icon=launcher\\terra-core.ico", "action=", "open=START_TERRA-CORE_Windows.bat", "UseAutoPlay=1")))
watch = (ROOT / "usb_kit/launcher/autostart_watch.ps1").read_text()
inst = (ROOT / "usb_kit/launcher/autostart_install.ps1").read_text()
rem = (ROOT / "usb_kit/launcher/autostart_remove.ps1").read_text()
check("auto-start only reacts to the exact pendrive that was set up (volume serial number), not any drive named TERRA-CORE",
      "VolumeSerialNumber -eq $cfg.serial" in watch and "VolumeSerialNumber" in inst and "Win32_VolumeChangeEvent" in watch)
check("auto-start needs no administrator rights: user Startup folder only, no HKLM, no RunAs, no scheduled SYSTEM task",
      "GetFolderPath('Startup')" in inst and not any(s in (watch + inst).lower() for s in ("hklm", "runas", "-verb", "schtasks", "system32\\config")))
check("auto-start only ever launches the one start file from that drive, and runs no downloaded or dynamic code", "$cfg.file" in watch and "START_TERRA-CORE_Windows.bat" in inst and "invoke-expression" not in watch.lower() and "iex " not in watch.lower() and "http" not in (watch + inst).lower())
check("auto-start can be undone: the remove script deletes the Startup entry, stops the watcher and removes its folder", all(s in rem for s in ("Remove-Item $vbs", "Stop-Process", "Remove-Item $dir")) and (ROOT / "usb_kit/launcher/Remove_AutoStart.bat").exists())
bat2 = (ROOT / "usb_kit/START_TERRA-CORE_Windows.bat").read_text()
check("the Windows start file asks about auto-start once, defaults to No after 8 s, and never asks again", "choice /C YN /T 8 /D N" in bat2 and "noask" in bat2 and "autostart.json" in bat2)
guide = (ROOT / "hardware/raspberry_pi/SETUP_GUIDE.html").read_text()
check("setup guide: every part A-I, the wiring diagram and the commissioning record are there", all(s in guide for s in ("Part A", "Part B", "Part C", "Part D", "Part E", "Part F", "Part G", "Part H", "Part I", "<svg", "Commissioning record", "Handover sheet")))
check("setup guide: pins and commands match the code (GPIO23/24/25, agrisat test, lora-key, AUTO off after E-stop)", all(s in guide for s in ("GPIO23 (pin 16)", "GPIO24 (pin 18)", "GPIO25 (pin 22)", "agrisat test", "agrisat lora-key", "AGRISAT_FLOW_PULSES_PER_L")) and "AGRISAT_VALVE_PINS=23,24,25" in (ROOT / "hardware/raspberry_pi/installer/install.sh.template").read_text())
check("setup guide: Layout B (Pi at home, ESP32 LoRa nodes in the field) with node wiring, key, all-remote settings, dead-man test and range sheet",
      all(s in guide for s in ("Layout B", "AGRISAT_LORA_ZONES=1,2,3", "AGRISAT_VALVE_PINS=", "set key PASTE", "Dead-man test", "Range test", "One node = one valve", "GPIO32")))
check("the welcome page links to the installation guide", 'href="setup_guide.html"' in (ROOT / "usb_kit/welcome.html").read_text())
print(f"\n{n} checks passed (usb kit)")
