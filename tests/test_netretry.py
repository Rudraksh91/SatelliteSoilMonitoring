"""Tests for scripts/netretry.py and its use in run_daily (a single network hiccup must not cost a whole day).
Run: python3 tests/test_netretry.py   (no network, no real sleeping)"""
import json, sys, urllib.error
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import netretry as N
import run_daily as R

n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

class Flaky:
    def __init__(self, fails, exc): self.fails, self.exc, self.calls = fails, exc, 0
    def __call__(self):
        self.calls += 1
        if self.calls <= self.fails: raise self.exc
        return "ok"
waits, logs = [], []
run = lambda f, **k: N.retry(f, sleep=waits.append, log=logs.append, **k)

f = Flaky(0, None); check("a working call is made once, no waiting", run(f) == "ok" and f.calls == 1 and waits == [])
waits.clear(); f = Flaky(2, TimeoutError("_ssl.c:994: The handshake operation timed out"))
check("two TLS timeouts then success -> result returned after 3 calls", run(f) == "ok" and f.calls == 3)
check("waits double each time (3 s, 6 s)", waits == [3.0, 6.0])
check("each retry is announced in the log", len(logs) == 2 and "retry 1/3" in logs[0])
waits.clear(); f = Flaky(99, TimeoutError("down")); err = None
try: run(f)
except TimeoutError as e: err = e
check("still failing after 4 tries -> the last error is raised (the caller alerts)", err is not None and f.calls == 4 and waits == [3.0, 6.0, 12.0])
waits.clear(); f = Flaky(99, urllib.error.HTTPError("u", 404, "not found", {}, None)); err = None
try: run(f)
except urllib.error.HTTPError as e: err = e
check("a 404 is a real error: raised at once, no retries", err is not None and f.calls == 1 and waits == [])
f = Flaky(1, urllib.error.HTTPError("u", 503, "busy", {}, None)); check("HTTP 503 is temporary: retried", run(f) == "ok" and f.calls == 2)
f = Flaky(1, urllib.error.HTTPError("u", 429, "slow down", {}, None)); check("HTTP 429 (rate limit) is temporary: retried", run(f) == "ok" and f.calls == 2)

# through run_daily.fetch_weather: the exact failure that stopped the daily run
cfg = json.loads((ROOT / "config" / "farm_config.json").read_text())
body = json.dumps({"daily": {"time": ["2026-11-30"], "precipitation_sum": [0.0], "et0_fao_evapotranspiration": [4.2]}}).encode()
class Resp:
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self): return body
calls = {"n": 0}
real_open, real_sleep = R.urllib.request.urlopen, N.time.sleep
def flaky_open(url, timeout=0):
    calls["n"] += 1
    if calls["n"] < 3: raise TimeoutError("_ssl.c:994: The handshake operation timed out")
    return Resp()
R.urllib.request.urlopen, N.time.sleep = flaky_open, lambda s: None
try:
    days, raw = R.fetch_weather(cfg)
finally:
    R.urllib.request.urlopen, N.time.sleep = real_open, real_sleep
check("fetch_weather survives two handshake timeouts and returns the forecast", calls["n"] == 3 and days[date(2026, 11, 30)]["et0"] == 4.2)
print(f"\n{n} checks passed (network retries)")
