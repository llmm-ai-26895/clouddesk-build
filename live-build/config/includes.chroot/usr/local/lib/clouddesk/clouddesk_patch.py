#!/usr/bin/python3
"""Signed in-place patch channel (small code fixes without a new ISO). Same root key, envelope and clock rules as the signed self-update.
A patch is a tar bundle of flat code files (*.py, *.html) for /usr/local/lib/clouddesk only: never units, boot files, kernel, packages or /etc.
It is built into a complete overlay copy under <persistence>/patches/<seq>/ (atomic rename), tried on the next start of the services with a
2-start counter, marked good after the first healthy relay contact, and dropped back to the previous good set (or the image's own code) otherwise.
The image's own code is never modified. Nothing here restarts anything: the launcher (clouddesk-run) picks the set at each start."""
from __future__ import annotations
import base64, hashlib, io, json, os, re, shutil, sys, tarfile, time, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_directory as dirmod
import clouddesk_selfupdate as su
from clouddesk_selfupdate import UpdateError, canonical, _ts, _uint, _read_json, _write_json

PATCH_NAME = "patch.json"
MAX_BUNDLE = 8 * 1024 ** 2
MAX_FILE = 2 * 1024 ** 2
MAX_FILES = 60
MAX_TRIES = 2
NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,60}\.(py|html)$")
BUNDLE_RE = re.compile(r"^/llmm-ai-26895/clouddesk-build/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.tar$")
BASE = Path(os.environ.get("CLOUDDESK_LIB", "/usr/local/lib/clouddesk"))

def patch_url(directory_url: str) -> str:
    p = urllib.parse.urlsplit(directory_url)
    if p.scheme != "https" or not p.hostname: raise UpdateError("url")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rsplit("/", 1)[0] + "/" + PATCH_NAME, "", ""))

def valid_bundle_url(u) -> bool:
    if not isinstance(u, str) or not u.isascii() or len(u) > 300 or any(c in u for c in " \t\r\n\\"): return False
    p = urllib.parse.urlsplit(u)
    return p.scheme == "https" and p.hostname == "github.com" and p.username is None and not p.query and not p.fragment and p.port in (None, 443) and BUNDLE_RE.fullmatch(p.path) is not None

def verify_patch(raw: bytes, root_b64: str, now: float | None, build_epoch: float, last_seq: int = 0, min_seq: int = 0, check_time: bool = True) -> dict:
    """Fail closed. check_time=False is used at start-up (signature + structure only; the clock may be wrong offline)."""
    try:
        if len(raw) > 16384: raise ValueError("size")
        env = json.loads(raw.decode("utf-8"))
        if not isinstance(env, dict) or env.get("key_id") != "clouddesk-directory-root": raise ValueError("key")
        pb = base64.b64decode(env["payload_b64"], validate=True); sig = env["sig_b64"]
        if not isinstance(sig, str): raise ValueError("sig")
        root = dirmod._pub(root_b64)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise UpdateError("format") from None
    if not dirmod._verify(root, sig, pb): raise UpdateError("signature")
    try:
        p = json.loads(pb.decode("utf-8"))
        if canonical(p) != pb: raise ValueError("canon")
        if p.get("product") != su.PRODUCT or p.get("kind") != "patch": raise ValueError("product")
        seq, mseq = _uint(p["seq"]), _uint(p["min_seq"]); iat, exp = _ts(p["issued_at"]), _ts(p["expires_at"])
        b = p["bundle"]; sha, size, url = b["sha256"], _uint(b["size"]), b["url"]
        if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)) or size <= 0 or size > MAX_BUNDLE: raise ValueError("bundle")
        files = p["files"]
        if not isinstance(files, list) or not files or len(files) > MAX_FILES: raise ValueError("files")
        seen = {}
        for f in files:
            n, h = f["path"], f["sha256"]
            if not isinstance(n, str) or not NAME_RE.fullmatch(n) or n in seen or not (isinstance(h, str) and re.fullmatch(r"[0-9a-f]{64}", h)): raise ValueError("file")
            seen[n] = h
        if not isinstance(p.get("version"), str) or not isinstance(p.get("notes", ""), str): raise ValueError("text")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise UpdateError("format") from None
    if check_time:
        if now < build_epoch: raise UpdateError("clock")
        if exp - iat <= 0 or now > exp: raise UpdateError("expired")
        if now < iat - dirmod.SKEW: raise UpdateError("clock")
        if seq <= last_seq or seq < min_seq: raise UpdateError("rollback")
        if not valid_bundle_url(url): raise UpdateError("url")
    return {"version": p["version"][:80], "seq": seq, "min_seq": mseq, "sha256": sha, "size": size, "url": url, "files": seen, "notes": p.get("notes", "")[:300]}

def patches_root() -> Path | None:
    i = su.images_root()
    return None if i is None else i.parent / "patches"
def state(root: Path) -> dict: return _read_json(root / "state.json", {"last_seq": 0, "min_seq": 0, "good": None, "pending": None, "tries": 0, "rolled_back": []})
def save_state(root: Path, st: dict): root.mkdir(parents=True, exist_ok=True); _write_json(root / "state.json", st)

def build_overlay(bundle: bytes, m: dict, dest: Path, raw_manifest: bytes, base: Path = BASE):
    """Extract only the declared flat files, check each sha256, compile-check the python, copy the image's own code under them, write the manifest."""
    shutil.rmtree(dest, ignore_errors=True); dest.mkdir(parents=True)
    got = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:*") as t:
            for mem in t.getmembers():
                n = mem.name[2:] if mem.name.startswith("./") else mem.name
                if not mem.isreg(): raise UpdateError("format")
                if n not in m["files"] or n in got or mem.size > MAX_FILE: raise UpdateError("format")
                data = t.extractfile(mem).read()
                if hashlib.sha256(data).hexdigest() != m["files"][n]: raise UpdateError("hash")
                got[n] = data
    except (tarfile.TarError, OSError, EOFError): raise UpdateError("format") from None
    if set(got) != set(m["files"]): raise UpdateError("format")
    for item in base.iterdir():
        if item.is_dir() and item.name == "qrcode": shutil.copytree(item, dest / item.name, ignore=shutil.ignore_patterns("__pycache__"))
        elif item.is_file() and NAME_RE.fullmatch(item.name): shutil.copy2(item, dest / item.name)
    for n, data in got.items():
        (dest / n).write_bytes(data)
        if n.endswith(".py"):
            try: compile(data, n, "exec")
            except (SyntaxError, ValueError): raise UpdateError("format") from None
    (dest / PATCH_NAME).write_bytes(raw_manifest)

def apply(root: Path, raw: bytes, m: dict, bundle: bytes, base: Path = BASE) -> Path:
    root.mkdir(parents=True, exist_ok=True); final = root / str(m["seq"])
    if final.exists(): return final
    tmp = root / (".tmp-%d-%d" % (m["seq"], os.getpid()))
    try:
        build_overlay(bundle, m, tmp, raw, base)
        dfd = os.open(tmp, os.O_RDONLY); os.fsync(dfd); os.close(dfd); os.rename(tmp, final)
    except BaseException: shutil.rmtree(tmp, ignore_errors=True); raise
    st = state(root); st.update({"pending": m["seq"], "tries": 0, "last_seq": max(m["seq"], st.get("last_seq", 0))}); save_state(root, st)
    return final

def check_and_stage(conf_dir="/etc/clouddesk", root: Path | None = None, now: float | None = None, fetcher=dirmod.fetch, opener=None, cancel=lambda: False, base: Path = BASE) -> dict:
    root = root or patches_root()
    if root is None: raise UpdateError("nopersist")
    try: url, rootkey, be = dirmod.load_config(conf_dir)
    except dirmod.DirectoryError: raise UpdateError("format") from None
    now = time.time() if now is None else now; st = state(root)
    try: raw = fetcher(patch_url(url))
    except dirmod.DirectoryError: raise UpdateError("fetch") from None
    m = verify_patch(raw, rootkey, now, be, st["last_seq"], st.get("min_seq", 0))
    if m["seq"] in st.get("rolled_back", []): return {"state": "ignored", "seq": m["seq"]}
    if su.free_bytes(root) < 64 << 20: raise UpdateError("space")
    tmpf = root / (".dl-%d.tar" % m["seq"]); root.mkdir(parents=True, exist_ok=True)
    saved = su.valid_iso_url; su.valid_iso_url = valid_bundle_url
    try: su.download(m["url"], tmpf, m["size"], m["sha256"], cancel, opener)
    finally: su.valid_iso_url = saved
    try: data = tmpf.read_bytes()
    finally: tmpf.unlink(missing_ok=True)
    su.raise_floor  # (image floor is separate)
    st2 = state(root)
    if m["min_seq"] > st2.get("min_seq", 0): st2["min_seq"] = m["min_seq"]; save_state(root, st2)
    apply(root, raw, m, data, base)
    return {"state": "staged", "seq": m["seq"], "version": m["version"], "notes": m["notes"]}

def choose(root: Path, rootkey: str, build_epoch: float = 0.0):
    """Start-up decision (used by clouddesk-run): returns (dir, seq, is_pending) or None for the image's own code.
    Re-verifies the signature and every file hash of the chosen set, so a tampered or half-written set is never run."""
    def ok(seq):
        d = root / str(seq)
        try:
            raw = (d / PATCH_NAME).read_bytes(); m = verify_patch(raw, rootkey, None, build_epoch, check_time=False)
            if m["seq"] != seq: return False
            return all(hashlib.sha256((d / n).read_bytes()).hexdigest() == h for n, h in m["files"].items())
        except (OSError, UpdateError): return False
    st = state(root)
    if st.get("pending") is not None and st.get("tries", 0) < MAX_TRIES and ok(st["pending"]): return root / str(st["pending"]), st["pending"], True
    if st.get("good") is not None and ok(st["good"]): return root / str(st["good"]), st["good"], False
    return None

def note_start(root: Path, seq: int):
    st = state(root)
    if st.get("pending") == seq: st["tries"] = st.get("tries", 0) + 1; save_state(root, st)

def mark_good(root: Path, seq: int) -> bool:
    st = state(root)
    if st.get("pending") != seq: return False
    st.update({"good": seq, "pending": None, "tries": 0}); save_state(root, st); return True

def rollback(root: Path):
    """Owner action: drop the current/pending set; next start runs the previous good set... none, so the image's own code. The seq is never re-offered."""
    st = state(root); cur = st.get("pending") or st.get("good")
    if cur is not None: st["rolled_back"] = sorted(set(st.get("rolled_back", [])) | {cur})
    st.update({"good": None, "pending": None, "tries": 0}); save_state(root, st)

def running_seq() -> int | None:
    v = os.environ.get("CLOUDDESK_PATCH_SEQ")
    return int(v) if v and v.isdigit() else None
