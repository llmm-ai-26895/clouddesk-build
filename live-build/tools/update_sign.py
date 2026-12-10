#!/usr/bin/env python3
"""Offline signer for update.json (see self-update-design-v1.md section 4). The canonical update payload is
Ed25519-signed DIRECTLY by the directory root key; the envelope is self-verified with the exact client
verifier (clouddesk_selfupdate.verify_manifest) before it is written. Never prints or logs the key; the key
file must be 0600 and is only read, never written.
  sign --root FILE --root-pub B64 --iso FILE --url URL --version STR --days N [--seq N|auto] [--min-seq N] [--notes STR] --out FILE
"""
import argparse, base64, hashlib, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_selfupdate as S
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

def iso_ts(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))

def main(argv=None, now=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, help="0600 file holding the base64 32-byte root seed")
    ap.add_argument("--root-pub", required=True, help="base64 root PUBLIC key (self-verification)")
    ap.add_argument("--iso", required=True); ap.add_argument("--url", required=True)
    ap.add_argument("--version", required=True); ap.add_argument("--days", type=float, required=True)
    ap.add_argument("--seq", default="auto", help="unsigned integer, or auto = UTC epoch seconds (never a stored counter)")
    ap.add_argument("--min-seq", type=int, default=0); ap.add_argument("--notes", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv); now = time.time() if now is None else now
    st = os.stat(a.root)
    if st.st_mode & 0o077: raise SystemExit("refusing a key file readable by others: " + a.root)
    if not S.valid_iso_url(a.url): raise SystemExit("iso url refused by the client rules")
    if not 0 < a.days <= 14: raise SystemExit("an update manifest lasts at most 14 days")
    h = hashlib.sha256()
    with open(a.iso, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""): h.update(chunk)
    payload = {"product": S.PRODUCT, "version": a.version,
               "seq": int(now) if a.seq == "auto" else int(a.seq),
               "issued_at": iso_ts(now), "expires_at": iso_ts(now + a.days * 86400), "min_seq": int(a.min_seq),
               "iso": {"url": a.url, "sha256": h.hexdigest(), "size": os.path.getsize(a.iso)}, "notes": a.notes}
    blob = S.canonical(payload)
    key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(Path(a.root).read_text().strip(), validate=True))
    env = json.dumps({"payload_b64": base64.b64encode(blob).decode(),
                      "sig_b64": base64.b64encode(key.sign(blob)).decode(),
                      "key_id": "clouddesk-directory-root"}).encode()
    out = S.verify_manifest(env, a.root_pub, time.time(), 0)      # never write a file the client would refuse
    assert out["url"] == a.url and out["seq"] == payload["seq"]
    tmp = a.out + ".tmp"; Path(tmp).write_bytes(env); os.replace(tmp, a.out)
    print("update.json ok: version", payload["version"], "seq", payload["seq"], "sha256", payload["iso"]["sha256"][:16] + "...")
    return 0

if __name__ == "__main__": sys.exit(main())
