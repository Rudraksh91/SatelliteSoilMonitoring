#!/usr/bin/env python3
"""TERRA-CORE AgriSat pendrive: small local web server for the welcome page (Mac / Linux / Raspberry Pi; stdlib only).

    python3 server.py                 start, open the welcome page (Install or Run the demo) in the browser
    python3 server.py --page index.html?campus=1     open the dashboard directly
    python3 server.py --no-browser --port 7462       for tests

Safety: it listens on 127.0.0.1 only; every request must carry the expected Host header (blocks DNS-rebinding); the only action
that does anything is POST /api/install, which needs a random per-run token (a web page from elsewhere cannot read it) and refuses
unless this really is a Raspberry Pi. The installer itself then asks for the Pi's password in a normal terminal window."""
import argparse, http.server, json, os, platform, secrets, shlex, shutil, socket, subprocess, sys, threading, webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "demo"
INSTALLER = ROOT / "installer" / "install_agrisat_pi.sh"
TOKEN = secrets.token_urlsafe(24)
STATE = {"port": 0, "httpd": None}


def is_pi():
    if os.environ.get("AGRISAT_FAKE_PI") == "1":          # test hook only
        return True
    try:
        return "raspberry pi" in Path("/proc/device-tree/model").read_text(errors="ignore").lower()
    except Exception:
        return False


def terminal_command():
    """The command that opens the installer in a terminal window the user can type a password into. None if no terminal found."""
    inner = f"sudo bash {shlex.quote(str(INSTALLER))}; echo; read -r -p 'Press Enter to close this window'"
    for term in ("x-terminal-emulator", "lxterminal", "xterm"):
        path = shutil.which(term)
        if path:
            return [path, "-e", "bash -c " + shlex.quote(inner)] if term == "lxterminal" else [path, "-e", "bash", "-c", inner]
    return None


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(DEMO), **k)

    def log_message(self, *a):           # quiet
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def _host_ok(self):
        p = STATE["port"]
        return self.headers.get("Host", "") in (f"127.0.0.1:{p}", f"localhost:{p}")

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "bad host"})
        path = self.path.split("?")[0]
        if path in ("/", ""):
            self.send_response(302); self.send_header("Location", "/welcome.html"); self.end_headers(); return
        if path == "/api/info":
            return self._json(200, {"ok": True, "isPi": is_pi(), "os": platform.system(), "token": TOKEN,
                                    "installer": INSTALLER.exists(), "terminal": terminal_command() is not None})
        if path.startswith("/api/"):
            return self._json(404, {"ok": False})
        return super().do_GET()

    def do_POST(self):
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "bad host"})
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{STATE['port']}", f"http://localhost:{STATE['port']}"):
            return self._json(403, {"ok": False, "error": "bad origin"})
        if not secrets.compare_digest(self.headers.get("X-Token", ""), TOKEN):
            return self._json(403, {"ok": False, "error": "bad token"})
        path = self.path.split("?")[0]
        if path == "/api/quit":
            self._json(200, {"ok": True})
            threading.Thread(target=STATE["httpd"].shutdown, daemon=True).start()
            return
        if path == "/api/install":
            if not is_pi():
                return self._json(403, {"ok": False, "error": "not a Raspberry Pi: nothing was installed"})
            if not INSTALLER.exists():
                return self._json(500, {"ok": False, "error": "installer file missing from the pendrive"})
            cmd = terminal_command()
            if cmd is None:
                return self._json(500, {"ok": False, "error": "no terminal program found",
                                        "manual": f"sudo bash {shlex.quote(str(INSTALLER))}"})
            if os.environ.get("AGRISAT_DRY_RUN") == "1":       # test hook: report, do not run
                return self._json(200, {"ok": True, "dryRun": True, "command": cmd})
            subprocess.Popen(cmd, start_new_session=True)
            return self._json(200, {"ok": True})
        return self._json(404, {"ok": False})

    def do_PUT(self): self._json(405, {"ok": False})
    do_DELETE = do_PUT


def find_browser():
    """A Chromium-family browser that can run in kiosk (full screen, no bars) mode, or None."""
    env = os.environ.get("AGRISAT_BROWSER")
    if env and Path(env).exists():
        return env
    if platform.system() == "Darwin":
        names = ["Google Chrome.app/Contents/MacOS/Google Chrome", "Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                 "Brave Browser.app/Contents/MacOS/Brave Browser", "Chromium.app/Contents/MacOS/Chromium"]
        for n in names:
            for base in ("/Applications", str(Path.home() / "Applications")):
                if (Path(base) / n).exists():
                    return str(Path(base) / n)
        return None
    for n in ("chromium-browser", "chromium", "google-chrome", "google-chrome-stable", "microsoft-edge", "brave-browser"):
        if shutil.which(n):
            return shutil.which(n)
    return None


def open_ui(url, kiosk):
    """Open the page: full-screen kiosk window if a suitable browser exists, else the normal browser."""
    if kiosk:
        exe = find_browser()
        if exe:
            profile = Path(os.environ.get("TMPDIR", "/tmp")) / "terra-core-kiosk"
            try:
                subprocess.Popen([exe, "--kiosk", "--no-first-run", "--noerrdialogs", "--disable-infobars",
                                  "--autoplay-policy=no-user-gesture-required", f"--user-data-dir={profile}", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return
            except OSError:
                pass
    webbrowser.open(url)


def free_port(start):
    for p in range(start, start + 60):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    raise SystemExit("no free port found")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--page", default="welcome.html")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--kiosk", action="store_true", help="open full screen without browser bars when a suitable browser is installed")
    a = ap.parse_args()
    if not (DEMO / "welcome.html").exists():
        raise SystemExit("the demo folder is missing from the pendrive")
    STATE["port"] = a.port or free_port(7440)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", STATE["port"]), Handler)
    STATE["httpd"] = httpd
    url = f"http://127.0.0.1:{STATE['port']}/{a.page}"
    print(f"TERRA-CORE AgriSat is running at {url}\nPress Cmd+Q / Alt+F4 in the full-screen window to close it, then close this window (or Ctrl+C).", flush=True)
    if not a.no_browser:
        threading.Timer(0.6, lambda: open_ui(url, a.kiosk)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
