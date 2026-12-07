#!/usr/bin/python3
"""Team-side settings backup (local output only; no upload, no restore code; upload is the separate settings-upload.py).
usage: settings-backup.py IN_DIR KEY_FILE OUT_DIR
IN_DIR is staged by the team and may hold ONLY these paths (anything else is ignored, never read):
  schedules.json, roster.json (device names only), workflows/*.yml, docs/*.md, devices/reglages-*.json (CloudDesk settings files)
Each file is scanned: a file that looks like it holds a secret is LEFT OUT and named in the failure line. Device JSON is re-validated against the exact key allowlist.
Encrypted with the same openssl scheme as worker-backup.sh (aes-256-cbc, pbkdf2, 200000 iterations, salt); the key file comes from the vault at run time.
Max 1 MB before encryption, schema version in the manifest, last 14 archives kept. One result line on stdout; failure is a loud line and exit 1, no retry loop."""
import hashlib, io, json, re, subprocess, sys, tarfile, time
from pathlib import Path

SCHEMA = 1; KEEP = 14; MAX_BYTES = 1024 * 1024; MAX_FILE = 256 * 1024
ALLOW_EXACT = ("schedules.json", "roster.json")
ALLOW_GLOBS = (("workflows", "*.yml"), ("docs", "*.md"), ("devices", "reglages-*.json"))
DEVICE_KEYS = ("schema", "date", "device", "lang", "keyboard", "persistence_on", "autonomy", "safe_mode", "relay_configured", "ram_class", "selftest")
SECRET_RES = [re.compile(p, re.I) for p in (
    r"bearer\s+[a-z0-9._~+/=-]{8,}", r"-----BEGIN [A-Z ]*PRIVATE KEY", r"\b(password|passwd|passphrase|secret|api[_-]?key|token|authorization)\b\s*[:=]\s*\S{6,}",
    r"\b[a-f0-9]{40,}\b", r"\b[A-Za-z0-9_\-]{40,}\b", r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", r"\b(?:ghp|github_pat|hf|sk|xox[a-z])[_-][A-Za-z0-9_]{10,}")]

def looks_secret(text: str) -> bool: return any(r.search(text) for r in SECRET_RES)

def device_clean(raw: bytes):
    try: d = json.loads(raw)
    except ValueError: return None
    if not isinstance(d, dict) or d.get("schema") != 1: return None
    out = {k: d[k] for k in DEVICE_KEYS if k in d}
    return json.dumps(out, ensure_ascii=False, indent=1).encode()

def gather(src: Path):
    files, skipped = [], []
    cands = [(src / n, n) for n in ALLOW_EXACT]
    for sub, pat in ALLOW_GLOBS: cands += [(p, f"{sub}/{p.name}") for p in sorted((src / sub).glob(pat))] if (src / sub).is_dir() else []
    for p, name in cands:
        if p.is_symlink() or not p.is_file(): continue
        try: raw = p.read_bytes()
        except OSError: skipped.append(name); continue
        if len(raw) > MAX_FILE: skipped.append(name); continue
        if name.startswith("devices/"):
            raw = device_clean(raw)
            if raw is None: skipped.append(name); continue
        if looks_secret(raw.decode("utf-8", "replace")): skipped.append(name); continue
        files.append((name, raw))
    return files, skipped

def build(files, skipped) -> bytes:
    man = {"schema": SCHEMA, "date": time.strftime("%Y-%m-%d"), "count": len(files), "skipped": len(skipped), "files": {n: hashlib.sha256(b).hexdigest() for n, b in files}}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for n, b in [("manifest.json", json.dumps(man, indent=1).encode())] + files:
            ti = tarfile.TarInfo(n); ti.size = len(b); ti.mtime = 0; ti.mode = 0o600; t.addfile(ti, io.BytesIO(b))
    return buf.getvalue()

def encrypt(data: bytes, key: Path) -> bytes:
    args = ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-salt", "-pass", f"file:{key}"]
    r = subprocess.run(args, input=data, capture_output=True, timeout=60); r.check_returncode(); return r.stdout

def verify(enc: bytes, key: Path, data: bytes) -> bool:
    r = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", f"file:{key}"], input=enc, capture_output=True, timeout=60)
    return r.returncode == 0 and r.stdout == data

def main(argv) -> int:
    if len(argv) != 4: print("!!!!!! SETTINGS BACKUP FAILED: usage !!!!!!"); return 1
    src, key, out = Path(argv[1]), Path(argv[2]), Path(argv[3])
    try:
        if not src.is_dir() or not key.is_file(): raise RuntimeError("missing input or key")
        files, skipped = gather(src)
        if not files: raise RuntimeError("nothing to back up")
        data = build(files, skipped)
        if len(data) > MAX_BYTES: raise RuntimeError("over 1 MB")
        enc = encrypt(data, key)
        if not verify(enc, key, data): raise RuntimeError("decrypt check")
        out.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = f"settings-{time.strftime('%Y-%m-%d')}-{hashlib.sha256(enc).hexdigest()[:8]}.tgz.enc"
        (out / name).write_bytes(enc); (out / name).chmod(0o600)
        for old in sorted(out.glob("settings-*.tgz.enc"), key=lambda f: f.stat().st_mtime, reverse=True)[KEEP:]: old.unlink()
        print(f"settings backup ok: {name} files={len(files)} skipped={len(skipped)}" + (" SKIPPED(secret-like or invalid): " + ", ".join(skipped) if skipped else ""))
        return 0
    except Exception as e:
        print(f"!!!!!! SETTINGS BACKUP FAILED: {type(e).__name__}: {str(e)[:80]} !!!!!!"); return 1

if __name__ == "__main__": sys.exit(main(sys.argv))
