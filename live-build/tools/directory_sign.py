#!/usr/bin/env python3
"""Offline helper for the signed relay directory (see DIRECTORY.md). Never prints or logs a private key; key files are created 0600, never overwritten.
  gen-key   --out FILE                      new Ed25519 key (raw 32-byte seed, base64) -> FILE; prints the PUBLIC key
  cert      --root FILE --signer-pub B64 --kid ID --days N --out FILE     root certifies a short-lived signing key (N <= 90)
  sign      --signer FILE --cert FILE --root-pub B64 --relay-url URL --seq N|auto --hours H --out FILE    signed directory.json (H <= 48), self-verified before it is written
"""
import argparse, base64, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_directory as D
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization

def b64(b): return base64.b64encode(b).decode()
def pub_b64(k): return b64(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
def load_key(path):
    st = os.stat(path)
    if st.st_mode & 0o077: raise SystemExit("refusing a key file readable by others: " + str(path))
    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(Path(path).read_text().strip(), validate=True))
def write_new(path, data: str, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)     # fails if the file exists: nothing is overwritten
    with os.fdopen(fd, "w") as h: h.write(data)

def main(argv=None, now=None):
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("gen-key"); g.add_argument("--out", required=True)
    c = sp.add_parser("cert"); c.add_argument("--root", required=True); c.add_argument("--signer-pub", required=True); c.add_argument("--kid", required=True); c.add_argument("--days", type=int, required=True); c.add_argument("--out", required=True)
    s = sp.add_parser("sign"); [s.add_argument("--" + n, required=True) for n in ("signer", "cert", "root-pub", "relay-url", "out")]; s.add_argument("--seq", required=True, help="integer, or \"auto\" = UTC epoch seconds at signing (never a stored counter)"); s.add_argument("--hours", type=float, required=True); s.add_argument("--min-client-version", type=int, default=0)
    a = ap.parse_args(argv); now = time.time() if now is None else now
    if a.cmd == "gen-key":
        k = Ed25519PrivateKey.generate(); raw = k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        write_new(a.out, b64(raw) + "\n"); print(pub_b64(k)); return 0
    if a.cmd == "cert":
        if not 1 <= a.days <= 90: raise SystemExit("a signing key certificate lasts 1 to 90 days")
        D._pub(a.signer_pub)
        cert = {"kid": a.kid, "pub": a.signer_pub, "not_after": int(now + a.days * 86400)}
        write_new(a.out, json.dumps({"cert": cert, "cert_sig": b64(load_key(a.root).sign(b"cd-dir-cert|" + D.canonical(cert)))}) + "\n", 0o644); return 0
    if not 0 < a.hours <= 48: raise SystemExit("a directory lasts at most 48 hours")
    if not D.valid_relay_url(a.relay_url): raise SystemExit("relay url refused by the client rules")
    cc = json.loads(Path(a.cert).read_text()); seq = int(now) if a.seq == "auto" else int(a.seq)
    payload = json.dumps({"v": 1, "relay_url": a.relay_url, "seq": seq, "issued_at": int(now), "expires_at": int(now + a.hours * 3600), "min_client_version": a.min_client_version}, sort_keys=True)
    env = json.dumps({"cert": cc["cert"], "cert_sig": cc["cert_sig"], "payload": payload, "sig": b64(load_key(a.signer).sign(b"cd-dir|" + payload.encode()))}).encode()
    D.verify(env, a.root_pub, now, 0, 0)                  # never write a file the client would refuse
    tmp = a.out + ".tmp"; Path(tmp).write_bytes(env); os.replace(tmp, a.out); return 0

if __name__ == "__main__": sys.exit(main())
