#!/bin/bash
# Publish update.json for an ISO on the B2 delivery bucket (owner decision 2026-12-10: no public GitHub asset).
# Usage: publish_update.sh ROOT_KEYFILE ISO_PATH ISO_PRESIGNED_URL VERSION [-- SEC extra args to update_sign.py]
# ROOT_KEYFILE is the 0600 file `tools vault write-file` made; it is copied to tmpfs, the original is shredded,
# the copy is shredded on exit (any exit). Fails closed: any error stops before a push; the manifest is verified
# exactly as a client would verify it (update_sign.py self-verifies) BEFORE it is committed.
# PAT_FILE = path of the repo token file (never printed, only sent in an HTTP header to github.com).
# NOTE: --days must not outlive the presigned URL's X-Amz-Expires (max 7 days): a manifest whose URL dies first
# fails on-device as "fetch". Re-signing and republishing is the designed cadence, same as directory.json.
set -eu
umask 077
KEY_IN="${1:?root key file}"; ISO="${2:?iso path}"; URL="${3:?presigned iso url}"; VER="${4:?version}"; DAYS="${5:-6}"
PAT_FILE="${PAT_FILE:?path of the token file}"
REPO_URL="${REPO_URL:-https://github.com/llmm-ai-26895/clouddesk-build.git}"
[ "$(stat -c %a "$KEY_IN")" = "600" ] || { echo "key file must be 0600" >&2; exit 2; }
[ -s "$ISO" ] || { echo "iso missing" >&2; exit 2; }
W="$(mktemp -d /dev/shm/pubupd.XXXXXX)"
[ "$(stat -f -c %T "$W")" = "tmpfs" ] || { rmdir "$W"; echo "no tmpfs" >&2; exit 2; }
cleanup() { [ -f "$W/root.key" ] && shred -u "$W/root.key" 2>/dev/null || true; shred -u "$KEY_IN" 2>/dev/null || true; rm -rf "$W"; }
trap cleanup EXIT
cp "$KEY_IN" "$W/root.key"
H="Authorization: Basic $(printf 'x-access-token:%s' "$(cat "$PAT_FILE")" | base64 -w0)"
git -c http.extraheader="$H" clone -q --depth 1 --branch main "$REPO_URL" "$W/repo"
R="$W/repo"
test -s "$R/live-build/directory-root"
SELF="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
python3 "$SELF/update_sign.py" --root "$W/root.key" --root-pub "$(head -n1 "$R/live-build/directory-root")" \
  --iso "$ISO" --url "$URL" --version "$VER" --days "$DAYS" --seq auto --out "$W/update.json"
shred -u "$W/root.key"
cp "$W/update.json" "$R/update.json"
cd "$R"
git add update.json
git -c user.name=clouddesk-release -c user.email=release@localhost commit -q -m "update.json: $VER"
git -c http.extraheader="$H" push -q origin main
echo "update.json published: $VER"
