#!/bin/bash
# Re-sign the relay directory from the team sandbox (no CI secret). Usage: resign_from_sandbox.sh SIGNER_KEYFILE
# SIGNER_KEYFILE is the 0600 file `tools vault write-file` made; it is copied to tmpfs, the original is shredded, the copy is shredded on exit (any exit).
# Fails closed: any error stops before a push; the directory is verified exactly as a client would verify it BEFORE it is committed.
# PAT_FILE = path of the repo token file (never printed, only sent in an HTTP header to github.com).
set -eu
umask 077
KEY_IN="${1:?signer key file}"; PAT_FILE="${PAT_FILE:?path of the token file}"
REPO_URL="${REPO_URL:-https://github.com/llmm-ai-26895/clouddesk-build.git}"   # override is for the offline test only
[ "$(stat -c %a "$KEY_IN")" = "600" ] || { echo "key file must be 0600" >&2; exit 2; }
W="$(mktemp -d /dev/shm/resign.XXXXXX)"
[ "$(stat -f -c %T "$W")" = "tmpfs" ] || { rmdir "$W"; echo "no tmpfs" >&2; exit 2; }
cleanup() { [ -f "$W/signer.key" ] && shred -u "$W/signer.key" 2>/dev/null || true; shred -u "$KEY_IN" 2>/dev/null || true; rm -rf "$W"; }
trap cleanup EXIT
cp "$KEY_IN" "$W/signer.key"
H="Authorization: Basic $(printf 'x-access-token:%s' "$(cat "$PAT_FILE")" | base64 -w0)"
git -c http.extraheader="$H" clone -q --depth 1 --branch main "$REPO_URL" "$W/repo"
R="$W/repo"
test -s "$R/live-build/directory-root" && test -s "$R/live-build/directory-cert.json" && test -s "$R/live-build/directory-relay-url"
python3 "$R/live-build/tools/directory_sign.py" sign --signer "$W/signer.key" --cert "$R/live-build/directory-cert.json" \
  --root-pub "$(head -n1 "$R/live-build/directory-root")" --relay-url "$(head -n1 "$R/live-build/directory-relay-url")" \
  --seq auto --hours 47 --out "$W/directory.json"
shred -u "$W/signer.key"
python3 - "$R" "$W/directory.json" <<'PY'
import sys, time
from pathlib import Path
R = Path(sys.argv[1]); sys.path.insert(0, str(R / "live-build/config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_directory as D
out = D.verify(Path(sys.argv[2]).read_bytes(), (R / "live-build/directory-root").read_text().splitlines()[0], time.time(), 0, 0)
assert out["relay_url"] == (R / "live-build/directory-relay-url").read_text().splitlines()[0], "relay url mismatch"
print("verified seq", out["seq"])
PY
cp "$W/directory.json" "$R/directory.json"
cd "$R"
git add directory.json
git -c user.name=llmm-ai-26895 -c user.email=llmm-agent@omdaa.com commit -q -m "directory: re-sign"
git -c http.extraheader="$H" push -q origin HEAD:main
echo "pushed $(git rev-parse --short HEAD)"
