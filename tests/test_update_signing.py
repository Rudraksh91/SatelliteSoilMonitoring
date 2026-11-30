"""The Pi's update.sh must install only brain.py that is signed with the owner's key.
Run: python3 tests/test_update_signing.py   (needs openssl + curl; touches nothing outside a temp folder)"""
import base64, os, pathlib, re, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PI = ROOT / "hardware/raspberry_pi"
tpl = (PI / "installer/install.sh.template").read_text()
update_sh = re.search(r"cat > \"\$APP_DIR/update.sh\" <<'EOF'\n(.*?)\nEOF\n", tpl, re.S).group(1)
n = 0
def check(name, cond):
    global n; n += 1; print(("ok   " if cond else "FAIL ") + name)
    if not cond: sys.exit(1)

def sh(*a, **k): return subprocess.run(a, capture_output=True, text=True, **k)

with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    prefix = td / "root"; app = prefix / "opt/agrisat"; (app / "venv/bin").mkdir(parents=True)
    os.symlink(sys.executable, app / "venv/bin/python")
    (app / "brain.py").write_text("# TERRA-CORE old\n")
    (app / "update_pubkey.pem").write_bytes((PI / "update_pubkey.pem").read_bytes())
    script = td / "update.sh"; script.write_text(update_sh)

    # a throw-away key stands in for the owner's: the Pi trusts only the key in update_pubkey.pem
    good_key, evil_key = td / "good.pem", td / "evil.pem"
    sh("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(good_key))
    sh("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(evil_key))
    pub = sh("openssl", "ec", "-in", str(good_key), "-pubout").stdout
    (app / "update_pubkey.pem").write_text(pub)

    def serve(code, key):
        d = td / "srv"; shutil.rmtree(d, ignore_errors=True); d.mkdir()
        (d / "brain.py").write_text(code)
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(key), str(d / "brain.py")], capture_output=True).stdout
        (d / "brain.py.sig").write_text(base64.b64encode(sig).decode() + "\n")
        return "file://" + str(d / "brain.py")

    def run(url):
        env = dict(os.environ, AGRISAT_PREFIX=str(prefix), AGRISAT_NO_SYSTEMCTL="1", AGRISAT_UPDATE_URL=url)
        return subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    r = run(serve("# TERRA-CORE new\nprint('hi')\n", good_key))
    check("update signed with the owner's key is installed", (app / "brain.py").read_text().startswith("# TERRA-CORE new") and "updated" in r.stdout)
    (app / "brain.py").write_text("# TERRA-CORE old\n")
    r = run(serve("# TERRA-CORE malicious\nimport os\n", evil_key))
    check("update signed with any OTHER key is refused", (app / "brain.py").read_text() == "# TERRA-CORE old\n" and "SIGNATURE CHECK FAILED" in r.stdout)
    url = serve("# TERRA-CORE new\n", good_key); (td / "srv/brain.py").write_text("# TERRA-CORE tampered\n")
    r = run(url)
    check("a signed file changed after signing is refused", (app / "brain.py").read_text() == "# TERRA-CORE old\n")
    url = serve("# TERRA-CORE new\n", good_key); (td / "srv/brain.py.sig").unlink()
    r = run(url)
    check("an update with no signature file is refused", (app / "brain.py").read_text() == "# TERRA-CORE old\n")
    (app / "update_pubkey.pem").unlink()
    r = run(serve("# TERRA-CORE new\n", good_key))
    check("a Pi without the public key never updates", (app / "brain.py").read_text() == "# TERRA-CORE old\n")

# the committed signature must match the committed brain.py
r = sh(sys.executable, str(ROOT / "scripts/sign_brain.py"), "--check")
check("committed brain.py.sig matches brain.py", r.returncode == 0)
print(f"\n{n} checks passed")
