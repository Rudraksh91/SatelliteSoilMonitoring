#!/usr/bin/env python3
"""Build the pendrive kit: one folder to copy onto a pendrive (or write straight to it).

    python3 scripts/build_usb_kit.py                    -> ~/Desktop/AgriSat_USB
    python3 scripts/build_usb_kit.py --out /Volumes/MYUSB/AgriSat

Contents: launchers for Raspberry Pi / Windows / Mac (a window with "Install" or "Run the demo"), the one-file Pi installer,
and an offline copy of the app (every library and font downloaded and checked against the hashes the pages already pin).
Needs internet once, at build time. Never includes the PERSONAL installer (it holds a secret command key)."""
import argparse, base64, hashlib, io, json, os, re, shutil, subprocess, sys, tarfile, urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT / "usb_kit"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"

LIBS = {   # exact URL used by the pages -> file inside demo/vendor/
    "https://cdn.tailwindcss.com/3.4.17?plugins=forms@0.5.10,container-queries@0.1.1": "tailwind.js",
    "https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js": "chart.umd.min.js",
    "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css": "leaflet.css",
    "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js": "leaflet.js",
    "https://unpkg.com/mqtt@4.3.7/dist/mqtt.min.js": "mqtt.min.js",
    "https://cdn.jsdelivr.net/npm/geotiff@2.1.3/dist-browser/geotiff.js": "geotiff.js",
}
LEAFLET_IMAGES = ["marker-icon.png", "marker-icon-2x.png", "marker-shadow.png", "layers.png", "layers-2x.png"]
FONT_CSS = [
    "https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;700&display=swap",
    "https://fonts.googleapis.com/css2?family=Material+Symbols+Outlined:wght,FILL@100..700,0..1&display=swap",
]
VISIBLE = {"START_TERRA-CORE_Windows.bat", "START_TERRA-CORE_Mac.command"}   # what a user sees at the top of the drive
DEMO_FILES = ["index.html", "farmer.html", "manifest.json", "ndvi_status.json", "ndvi_latest.jpeg"]
DEMO_DIRS = ["farmer", "icons", "ndvi_archive"]
DEMO_DATA = ["decision.json", "state.json"]


def get(url, ua=False):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def sri(data):
    return "sha384-" + base64.b64encode(hashlib.sha384(data).digest()).decode()


def tag_for(url, local):
    return (f'<link rel="stylesheet" href="{local}">' if local.endswith(".css") else f'<script src="{local}"></script>')


def make_demo(demo):
    shutil.rmtree(demo, ignore_errors=True)
    (demo / "vendor" / "images").mkdir(parents=True); (demo / "vendor" / "fonts").mkdir(); (demo / "data").mkdir()
    for f in DEMO_FILES:
        shutil.copy2(ROOT / f, demo / f)
    for d in DEMO_DIRS:
        shutil.copytree(ROOT / d, demo / d)
    for f in DEMO_DATA:
        shutil.copy2(ROOT / "data" / f, demo / "data" / f)
    htmls = {n: (demo / n).read_text() for n in ("index.html", "farmer.html")}

    # libraries: download, verify against the integrity hash the page already pins, point the pages at the local copy
    for url, name in LIBS.items():
        data = get(url)
        pinned = {m for t in htmls.values() for m in re.findall(re.escape(url) + r'"[^>]*?integrity="(sha384-[^"]+)"', t)}
        if pinned and sri(data) not in pinned:
            sys.exit(f"HASH MISMATCH for {url}: refusing to build (the file changed upstream)")
        (demo / "vendor" / name).write_bytes(data)
        for n in htmls:
            htmls[n] = re.sub(r'<(?:script|link)\b[^>]*' + re.escape(url) + r'[^>]*>(?:</script>)?', tag_for(url, "vendor/" + name), htmls[n])
        print(f"  vendored {name} ({len(data) // 1024} KB){' [hash verified]' if pinned else ''}")
    for img in LEAFLET_IMAGES:
        (demo / "vendor" / "images" / img).write_bytes(get(f"https://unpkg.com/leaflet@1.9.4/dist/images/{img}"))

    # fonts (the Material Symbols font draws every icon; without it icon names would show as words)
    css_all = ""
    for url in FONT_CSS:
        css = get(url, ua=True).decode()
        for furl in sorted(set(re.findall(r"url\((https://fonts\.gstatic\.com/[^)]+)\)", css))):
            fname = hashlib.sha1(furl.encode()).hexdigest()[:12] + ".woff2"
            (demo / "vendor" / "fonts" / fname).write_bytes(get(furl))
            css = css.replace(furl, "fonts/" + fname)
        css_all += css + "\n"
    (demo / "vendor" / "fonts.css").write_text(css_all)
    print(f"  vendored fonts ({len(list((demo / 'vendor' / 'fonts').iterdir()))} files)")
    for n in htmls:
        htmls[n] = re.sub(r'<link[^>]*fonts\.googleapis\.com[^>]*>', '', htmls[n])
        htmls[n] = re.sub(r'<link[^>]*fonts\.gstatic\.com[^>]*>', '', htmls[n])
        htmls[n] = htmls[n].replace("</head>", '<link rel="stylesheet" href="vendor/fonts.css"></head>', 1)

    # data from the pendrive instead of GitHub; a saved snapshot is "fresh" for a demo, and the corner badge says so
    snap = datetime.fromisoformat((demo / "data" / "decision.json").read_text().split('"generated_at": "')[1].split('"')[0]).strftime("%d %b %Y")
    h = htmls["index.html"]
    for old, new in (("https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/data/decision.json", "data/decision.json"),
                     ("https://raw.githubusercontent.com/Rudraksh91/SatelliteSoilMonitoring/main/ndvi_status.json", "ndvi_status.json"),
                     ("c._ageH<=48&&", "c._ageH<=24*3650&&"), ("if(d._ageH>48){", "if(d._ageH>24*3650){"),
                     ("if ('serviceWorker' in navigator) {\n  window.addEventListener('load', () => {\n    navigator.serviceWorker.register('sw.js')",
                      "if (false) {\n  window.addEventListener('load', () => {\n    navigator.serviceWorker.register('sw.js')")):
        if old not in h:
            sys.exit(f"demo patch target not found in index.html: {old[:60]}")
        h = h.replace(old, new)
    htmls["index.html"] = h
    # opened as a plain file (double-click, no launcher): browsers refuse fetch() of local files, so serve the two saved
    # data files from inside the page instead. Only active when the address starts with file:
    shim = ("<script>(function(){if(location.protocol!=='file:')return;var D={"
            + ",".join(f"{json.dumps(k)}:{json.dumps((demo / k).read_text()).replace('</', '<\\/')}" for k in ("data/decision.json", "ndvi_status.json"))
            + "};var f=window.fetch;window.fetch=function(u){var k=String(u).split('?')[0];if(D[k]!==undefined)"
              "return Promise.resolve(new Response(D[k],{status:200,headers:{'Content-Type':'application/json'}}));return f.apply(this,arguments);};})();</script>")
    htmls["index.html"] = htmls["index.html"].replace("<head>", "<head>" + shim, 1)
    badge = (f'<div style="position:fixed;right:8px;bottom:8px;z-index:99999;background:#1b2a22;color:#cfe;font:12px sans-serif;'
             f'padding:4px 10px;border:1px solid #3a5;border-radius:6px;opacity:.9">DEMO COPY · data snapshot {snap} · Alt+F4 / ⌘Q closes</div>')
    # a demo has no ESP32 to connect to: take the "skip - offline / API mode" path by itself when that screen appears
    autoskip = ("<script>window.addEventListener('load',function(){var t=setInterval(function(){"
                "var g=document.getElementById('wl-enter');if(g&&g.offsetParent!==null){g.click();return;}"
                "var b=document.querySelector('[onclick=\\\"setupSkip()\\\"]');"
                "if(b&&b.offsetParent!==null&&typeof setupSkip==='function'){clearInterval(t);setupSkip();}},400);"
                "setTimeout(function(){clearInterval(t)},120000);});</script>")
    htmls["index.html"] = htmls["index.html"].replace("</body>", autoskip + "</body>", 1)
    for n in htmls:
        htmls[n] = htmls[n].replace("</body>", badge + "</body>", 1)
        (demo / n).write_text(htmls[n])
    left = [(n, u) for n, t in htmls.items() for u in re.findall(r'<(?:script|link)[^>]+(?:src|href)="(https?://[^"]+)"', t)]
    if left:
        sys.exit(f"external script/style still referenced: {left}")
    return snap



VOICES = {"en": "Tara", "hi": "Lekha"}            # default macOS voices (Indian English, Hindi); there is no Gujarati voice, Gujarati has captions only


def pick_voices():
    """Prefer a Premium / Enhanced voice if one is installed (System Settings > Accessibility > Spoken Content > Manage Voices),
    or the one named in AGRISAT_VOICE_EN / AGRISAT_VOICE_HI; otherwise the basic default above."""
    chosen = dict(VOICES)
    for lang, env in (("en", "AGRISAT_VOICE_EN"), ("hi", "AGRISAT_VOICE_HI")):
        if os.environ.get(env):
            chosen[lang] = os.environ[env]; continue
        try:
            out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
        except OSError:
            continue
        loc = "en_IN" if lang == "en" else "hi_IN"
        good = [l.split("  ")[0].strip() for l in out.splitlines() if loc in l and ("Premium" in l.split("  ")[0] or "Enhanced" in l.split("  ")[0])]
        if good:
            good.sort(key=lambda n: 0 if "Premium" in n else 1)
            chosen[lang] = good[0]
    return chosen
SPOKEN = [("ESP32", "E S P thirty two"), ("LoRa", "Lora"), ("TERRA-CORE", "Terra Core"), ("AgriSat", "Agri Sat"), ("CAET, NAU, Dediapada", "C A E T, N A U, Dediapada"), ("Wi-Fi", "Wi Fi")]


def explainer_texts(html):
    """The captions in explainer.html (one list per language), read straight from the page so voice and captions never differ."""
    block = html.split("const T = {", 1)[1].split("};\nconst BASE", 1)[0]
    out = {}
    for lang in ("en", "hi", "gu"):
        m = re.search(r"\b" + lang + r": \[(.*?)\]\s*[,}]", block + "}", re.S)
        out[lang] = re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1))
    return out


def make_narration(demo):
    """Voice for the explainer. A language gets HUMAN recordings if usb_kit/voice/<lang>_01 ... _NN (.m4a/.mp3/.wav) are all there;
    otherwise English and Hindi get the macOS `say` voice (slower pace, a pause after each sentence). Gujarati has no built-in voice,
    so it stays captions-only until recordings are added. Writes demo/audio/*.m4a and durations.json. Needs macOS (say, afconvert)."""
    if sys.platform != "darwin" or not shutil.which("afconvert"):
        print("  narration skipped (needs macOS afconvert); the explainer will have captions only")
        return
    texts = explainer_texts((demo / "explainer.html").read_text())
    audio = demo / "audio"; shutil.rmtree(audio, ignore_errors=True); audio.mkdir()
    durations, source = {}, {}
    def duration(path):
        info = subprocess.run(["afinfo", str(path)], capture_output=True, text=True).stdout
        return round(float(re.search(r"estimated duration: ([0-9.]+)", info).group(1)), 2)
    for lang in ("en", "hi", "gu"):
        n = len(texts[lang])
        human = []
        for i in range(1, n + 1):
            found = [f for ext in ("m4a", "mp3", "wav", "aiff") for f in [KIT / "voice" / f"{lang}_{i:02d}.{ext}"] if f.exists()]
            human.append(found[0] if found else None)
        if all(human):
            durations[lang] = []
            for i, src in enumerate(human, 1):
                m4a = audio / f"{lang}_{i:02d}.m4a"
                subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "64000", str(src), str(m4a)], check=True, capture_output=True)
                durations[lang].append(duration(m4a))
            source[lang] = "human recordings"
        elif lang in VOICES and shutil.which("say"):
            voice = pick_voices()[lang]
            durations[lang] = []
            rate = "165" if lang == "en" else "155"
            for i, text in enumerate(texts[lang], 1):
                spoken = text
                for a, b2 in SPOKEN:
                    spoken = spoken.replace(a, b2)
                spoken = spoken.replace(". ", ". [[slnc 350]] ").replace("। ", "। [[slnc 350]] ").replace(": ", ": [[slnc 200]] ")
                aiff, m4a = audio / f"{lang}_{i:02d}.aiff", audio / f"{lang}_{i:02d}.m4a"
                subprocess.run(["say", "-v", voice, "-r", rate, "-o", str(aiff), spoken], check=True, capture_output=True)
                subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", "64000", str(aiff), str(m4a)], check=True, capture_output=True)
                durations[lang].append(duration(m4a)); aiff.unlink()
            source[lang] = f"macOS voice {voice}"
    (audio / "durations.json").write_text(json.dumps(durations))
    print("  narration: " + ", ".join(f"{k}: {v}" for k, v in source.items()) + f"; Gujarati: {'recordings' if 'gu' in source else 'captions only'}; {sum(p.stat().st_size for p in audio.glob('*.m4a')) // 1024} KB")

def check_installer():
    """The Pi installer must contain the CURRENT, signed brain.py (and not a personal key)."""
    inst = ROOT / "hardware" / "raspberry_pi" / "install_agrisat_pi.sh"
    text = inst.read_text()
    payload = text.split("\n__PAYLOAD__\n", 1)[1]
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(payload)), mode="r:gz") as tar:
        names = tar.getnames()
        brain = tar.extractfile("brain.py").read()
    if "preset.env" in names:
        sys.exit("refusing: this installer contains a personal command key")
    if brain != (ROOT / "hardware" / "raspberry_pi" / "brain.py").read_bytes():
        sys.exit("installer is out of date: run  python3 scripts/build_pi_installer.py  (after  python3 scripts/sign_brain.py)")
    if subprocess.run([sys.executable, str(ROOT / "scripts" / "sign_brain.py"), "--check"]).returncode != 0:
        sys.exit("brain.py is not signed: run  python3 scripts/sign_brain.py")
    return inst


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", default=str(Path.home() / "Desktop" / "AgriSat_USB")); a = ap.parse_args()
    out = Path(a.out).expanduser()
    inst = check_installer()
    out.mkdir(parents=True, exist_ok=True)
    print("offline demo:"); snap = make_demo(out / "demo")
    shutil.rmtree(out / "launcher", ignore_errors=True); (out / "installer").mkdir(exist_ok=True)
    for f in KIT.iterdir():
        if f.name in ("welcome.html", "explainer.html"):
            shutil.copy2(f, out / "demo" / f.name)       # the welcome page lives inside demo/ next to vendor/ and icons/
        elif f.is_dir():
            shutil.copytree(f, out / f.name)
        else:
            shutil.copy2(f, out / f.name)
    guide_dir = ROOT / "hardware" / "raspberry_pi"
    shutil.copy2(guide_dir / "SETUP_GUIDE.html", out / "demo" / "setup_guide.html")
    if (guide_dir / "SETUP_GUIDE.pdf").exists():
        shutil.copy2(guide_dir / "SETUP_GUIDE.pdf", out / "demo" / "TERRA-CORE_Pi_Setup_Guide.pdf")
    make_narration(out / "demo")
    shutil.copy2(inst, out / "installer" / "install_agrisat_pi.sh")
    top = out.parent == Path("/Volumes") or out.parent.name == "media"       # kit at the top level of the pendrive?
    readme = (out / "README_FIRST.txt").read_text()
    readme = (readme.replace("{FOLDER_STEP}", "" if top else f" open the folder  {out.name} ,")
                    .replace("{PATH_CD}", f"<pendrive name>" + ("" if top else f"/{out.name}"))
                    .replace("{PATH}", "<pendrive name>/" + ("" if top else f"{out.name}/")))
    (out / "README_FIRST.txt").write_text(readme)
    for f in ("START_HERE_RaspberryPi_or_Linux.sh", "START_TERRA-CORE_Mac.command"):
        (out / f).chmod(0o755)
    sums = []
    for p in sorted(out.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS" and not any(part.startswith(".") for part in p.relative_to(out).parts):
            sums.append(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(out).as_posix()}")
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n")
    if sys.platform == "darwin":                     # FAT drives collect "._name" shadow files; remove them (best effort)
        subprocess.run(["xattr", "-cr", str(out)], capture_output=True)
        subprocess.run(["dot_clean", "-m", str(out)], capture_output=True)
        for junk in list(out.rglob("._*")) + list(out.rglob(".DS_Store")):
            try: junk.unlink()
            except OSError: pass
    if sys.platform == "darwin" and out.parent == Path("/Volumes"):
        # at the top of a drive: show only the start files (everything else gets the "hidden" attribute, which Windows honours too)
        for item in out.iterdir():
            if item.name not in VISIBLE:
                subprocess.run(["chflags", "hidden", str(item)], capture_output=True)
        for junk in list(out.rglob("._*")):               # setting the flag leaves "._name" shadow files that Windows would show
            try: junk.unlink()
            except OSError: pass
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file()) / 1e6
    print(f"\nkit written to {out}  ({size:.1f} MB, demo snapshot {snap})")


if __name__ == "__main__":
    main()
