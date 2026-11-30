#!/usr/bin/env bash
# Make an encrypted backup of the Pi-update signing key. Without it you cannot ship Pi updates (every Pi would need reinstalling).
#   bash scripts/backup_signing_key.sh /Volumes/USB/agrisat_signing_key.enc       (asks you for a passphrase twice)
# Put the file on a USB stick or in a password manager's file storage, NOT in this repository, and remember the passphrase.
# Restore:   openssl enc -d -aes-256-cbc -pbkdf2 -in agrisat_signing_key.enc -out ~/.agrisat/update_signing_key.pem && chmod 600 ~/.agrisat/update_signing_key.pem
set -euo pipefail
KEY="${AGRISAT_SIGNING_KEY:-$HOME/.agrisat/update_signing_key.pem}"
OUT="${1:-}"
[ -n "$OUT" ] || { echo "usage: $0 <backup-file-path>"; exit 1; }
[ -f "$KEY" ] || { echo "signing key not found at $KEY"; exit 1; }
case "$(cd "$(dirname "$OUT")" 2>/dev/null && pwd)/" in
  "$(cd "$(dirname "$0")/.." && pwd)"/*) echo "refusing to write the backup inside the repository"; exit 1;;
esac
if [ -n "${AGRISAT_BACKUP_PASS:-}" ]; then PASS=(-pass env:AGRISAT_BACKUP_PASS); else PASS=(); fi   # unset = you are prompted
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$KEY" -out "$OUT" "${PASS[@]}"
chmod 600 "$OUT"
# prove the backup restores to the same key
TMP="$(mktemp)"; trap 'rm -f "$TMP"' EXIT
openssl enc -d -aes-256-cbc -pbkdf2 -in "$OUT" -out "$TMP" "${PASS[@]}"
if cmp -s "$KEY" "$TMP"; then echo "backup written and verified: $OUT"; else echo "VERIFY FAILED - do not rely on this backup"; exit 1; fi
