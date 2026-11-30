#!/usr/bin/env python3
"""Sign hardware/raspberry_pi/brain.py so Pis accept it as an update.

Run after EVERY change to brain.py (then commit brain.py and brain.py.sig together):
    python3 scripts/sign_brain.py            # sign
    python3 scripts/sign_brain.py --check    # verify only (exit 1 if the signature is missing or stale)

The private key lives only on the owner's computer (~/.agrisat/update_signing_key.pem, mode 600, never in git).
Pis hold the matching PUBLIC key (hardware/raspberry_pi/update_pubkey.pem) and refuse any update that is not signed
with it, so a stolen GitHub login alone cannot push code to the valves."""
import base64, os, subprocess, sys
from pathlib import Path

PI = Path(__file__).resolve().parent.parent / "hardware" / "raspberry_pi"
BRAIN, SIG, PUB = PI / "brain.py", PI / "brain.py.sig", PI / "update_pubkey.pem"
KEY = Path(os.environ.get("AGRISAT_SIGNING_KEY", Path.home() / ".agrisat" / "update_signing_key.pem"))


def verify():
    if not SIG.exists():
        return False
    raw = base64.b64decode(SIG.read_text())
    tmp = SIG.with_suffix(".bin")
    tmp.write_bytes(raw)
    try:
        r = subprocess.run(["openssl", "dgst", "-sha256", "-verify", str(PUB), "-signature", str(tmp), str(BRAIN)],
                           capture_output=True, text=True)
    finally:
        tmp.unlink(missing_ok=True)
    return r.returncode == 0


if __name__ == "__main__":
    if "--check" in sys.argv:
        ok = verify()
        print("brain.py.sig OK" if ok else "brain.py.sig is MISSING or does not match brain.py - run: python3 scripts/sign_brain.py")
        sys.exit(0 if ok else 1)
    if not KEY.exists():
        sys.exit(f"signing key not found at {KEY}")
    r = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(KEY), str(BRAIN)], capture_output=True)
    if r.returncode != 0:
        sys.exit("signing failed: " + r.stderr.decode()[:200])
    SIG.write_text(base64.b64encode(r.stdout).decode() + "\n")
    print("signed" if verify() else "ERROR: signature does not verify against update_pubkey.pem")
