#!/usr/bin/python3
"""Signed system change sets (tier 2 of the in-place channel; rulings: cyber 2026-12-08 22:02).
Declarative ops only, nothing Turing-complete: put_file, delete_file, systemctl enable|disable|restart|mask, apt_install (name=version pinned), persist_union.
Same envelope, pinned key, expiry, monotonic seq rules as the patch channel. Every op writes its pre-image to a journal BEFORE it runs; the first failure,
or a failed health check (relay ok, panel answers, every touched unit active, within 3 minutes), undoes the whole set in reverse. A set that fails is never re-offered.
Executed as root by `clouddesk-changeset`, which re-verifies the signature itself (the caller is not trusted)."""
from __future__ import annotations
import base64, hashlib, io, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_directory as dirmod
import clouddesk_selfupdate as su
from clouddesk_selfupdate import UpdateError, canonical, _ts, _uint, _read_json, _write_json

CS_NAME = "changeset.json"
MAX_BUNDLE = 32 * 1024 ** 2
MAX_FILE = 8 * 1024 ** 2
MAX_OPS = 60
HEALTH_SECONDS = 180
BUNDLE_RE = re.compile(r"^/llmm-ai-26895/clouddesk-build/releases/download/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+\.tar$")
ROOTS = ("/etc/clouddesk", "/etc/systemd/system", "/etc/NetworkManager", "/etc/xdg", "/usr/local")
DENY_PREFIX = ("/etc/clouddesk/directory-", "/etc/clouddesk/relay-pubkey", "/etc/clouddesk/build-epoch", "/usr/local/lib/clouddesk/", "/usr/local/bin/clouddesk-", "/usr/local/sbin/clouddesk-",
               "/etc/systemd/system/clouddesk-link.", "/etc/systemd/system/clouddesk-powerkey.", "/etc/systemd/system/clouddesk-update-boot.", "/etc/systemd/system/clouddesk-changeset", "/etc/systemd/system/multi-user.target.wants/clouddesk-link", "/etc/systemd/system/multi-user.target.wants/clouddesk-changeset")
DENY_ANY = ("persistence.conf", "vault", "link-stop", "/boot", "grub", "initrd", "vmlinuz", "sudoers", "/etc/shadow", "/etc/passwd")
PATH_RE = re.compile(r"^/[A-Za-z0-9_@+:,.=/-]{1,200}$")
UNIT_RE = re.compile(r"^[A-Za-z0-9_@:.-]{1,80}\.(service|timer|socket|path)$")
PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{1,60}$"); VER_RE = re.compile(r"^[A-Za-z0-9.+:~-]{1,60}$")
PROTECTED_UNITS = ("clouddesk-link.service", "clouddesk-powerkey.service", "clouddesk-update-boot.service", "clouddesk-changeset-boot.service", "systemd-", "dbus", "NetworkManager.service", "ssh")

def valid_path(p) -> bool:
    if not isinstance(p, str) or not PATH_RE.fullmatch(p) or ".." in p.split("/") or "//" in p or p.endswith("/"): return False
    if not any(p == r or p.startswith(r + "/") for r in ROOTS): return False
    if any(p.startswith(d) for d in DENY_PREFIX) or any(x in p for x in DENY_ANY): return False
    return True

def valid_op(o) -> dict:
    if not isinstance(o, dict): raise ValueError("op")
    k = o.get("op")
    if k == "put_file":
        if set(o) != {"op", "path", "sha256", "mode"} or not valid_path(o["path"]) or not re.fullmatch(r"[0-9a-f]{64}", str(o["sha256"])) or o["mode"] not in ("0644", "0755", "0600"): raise ValueError("put_file")
    elif k == "delete_file":
        if set(o) != {"op", "path"} or not valid_path(o["path"]): raise ValueError("delete_file")
    elif k == "systemctl":
        u = o.get("unit")
        if set(o) != {"op", "action", "unit"} or o["action"] not in ("enable", "disable", "restart", "mask") or not isinstance(u, str) or not UNIT_RE.fullmatch(u) or any(u.startswith(x) for x in PROTECTED_UNITS): raise ValueError("systemctl")
    elif k == "apt_install":
        if set(o) != {"op", "package", "version"} or not PKG_RE.fullmatch(str(o["package"])) or not VER_RE.fullmatch(str(o["version"])): raise ValueError("apt_install")
    elif k == "persist_union":
        if set(o) != {"op", "dir"} or not valid_path(o["dir"]) or o["dir"] in ROOTS: raise ValueError("persist_union")
    else: raise ValueError("op")
    return o

def valid_bundle_url(u) -> bool:
    if not isinstance(u, str) or not u.isascii() or len(u) > 300 or any(c in u for c in " \t\r\n\\"): return False
    p = urllib.parse.urlsplit(u)
    return p.scheme == "https" and p.hostname == "github.com" and p.username is None and not p.query and not p.fragment and p.port in (None, 443) and BUNDLE_RE.fullmatch(p.path) is not None

def cs_url(directory_url: str) -> str:
    p = urllib.parse.urlsplit(directory_url)
    if p.scheme != "https" or not p.hostname: raise UpdateError("url")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rsplit("/", 1)[0] + "/" + CS_NAME, "", ""))

def verify_changeset(raw: bytes, root_b64: str, now: float | None, build_epoch: float, last_seq: int = 0, min_seq: int = 0, check_time: bool = True) -> dict:
    try:
        if len(raw) > 65536: raise ValueError("size")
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
        if p.get("product") != su.PRODUCT or p.get("kind") != "changeset": raise ValueError("kind")
        seq, mseq = _uint(p["seq"]), _uint(p["min_seq"]); iat, exp = _ts(p["issued_at"]), _ts(p["expires_at"])
        ops = p["ops"]
        if not isinstance(ops, list) or not ops or len(ops) > MAX_OPS: raise ValueError("ops")
        for o in ops: valid_op(o)
        need = [o["sha256"] for o in ops if o["op"] == "put_file"]
        b = p.get("bundle"); sha = size = url = None
        if need:
            sha, size, url = b["sha256"], _uint(b["size"]), b["url"]
            if not re.fullmatch(r"[0-9a-f]{64}", str(sha)) or size <= 0 or size > MAX_BUNDLE: raise ValueError("bundle")
        elif b is not None: raise ValueError("bundle")
        if not isinstance(p.get("version"), str) or not isinstance(p.get("notes", ""), str): raise ValueError("text")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise UpdateError("format") from None
    if check_time:
        if now < build_epoch: raise UpdateError("clock")
        if exp - iat <= 0 or now > exp: raise UpdateError("expired")
        if now < iat - dirmod.SKEW: raise UpdateError("clock")
        if seq <= last_seq or seq < min_seq: raise UpdateError("rollback")
        if url is not None and not valid_bundle_url(url): raise UpdateError("url")
    return {"version": p["version"][:80], "seq": seq, "min_seq": mseq, "ops": ops, "sha256": sha, "size": size, "url": url, "notes": p.get("notes", "")[:300]}

# ---- state / journal ----
def cs_root() -> Path | None:
    i = su.images_root(); return None if i is None else i.parent / "changesets"
def state(root: Path) -> dict: return _read_json(root / "state.json", {"last_seq": 0, "min_seq": 0, "applied": [], "failed": [], "rolled_back": []})
def save_state(root: Path, st: dict): root.mkdir(parents=True, exist_ok=True); _write_json(root / "state.json", st)

def read_bundle(bundle: bytes | None, m: dict) -> dict:
    """Content-addressed: members are named by the sha256 of their content; only hashes the signed ops declare are accepted."""
    want = {o["sha256"] for o in m["ops"] if o["op"] == "put_file"}; got = {}
    if not want: return got
    try:
        with tarfile.open(fileobj=io.BytesIO(bundle), mode="r:*") as t:
            for mem in t.getmembers():
                n = mem.name[2:] if mem.name.startswith("./") else mem.name
                if not mem.isreg() or n not in want or n in got or mem.size > MAX_FILE: raise UpdateError("format")
                d = t.extractfile(mem).read()
                if hashlib.sha256(d).hexdigest() != n: raise UpdateError("hash")
                got[n] = d
    except (tarfile.TarError, OSError, EOFError): raise UpdateError("format") from None
    if set(got) != want: raise UpdateError("format")
    return got

class Fail(Exception): pass

def _run(cmd, runner): 
    r = runner(cmd)
    if r != 0: raise Fail("cmd:" + cmd[0])

def run_ops(m: dict, blobs: dict, jdir: Path, fs: str = "", runner=lambda c: subprocess.run(c, capture_output=True, timeout=600).returncode, installed=lambda p: False, conf_path: str | None = None):
    """Execute ops in order; journal pre-images first. Returns the journal list. Raises Fail after undoing nothing (caller undoes)."""
    jdir.mkdir(parents=True, exist_ok=True); journal = []; (jdir / "pre").mkdir(exist_ok=True)
    def save(j): _write_json(jdir / "journal.json", j)
    for i, o in enumerate(m["ops"]):
        e = {"i": i, "op": o["op"]}; journal.append(e)
        if o["op"] in ("put_file", "delete_file"):
            tgt = Path(fs + o["path"]); e["path"] = o["path"]; e["had"] = tgt.exists() or tgt.is_symlink()
            if tgt.is_symlink() or (tgt.exists() and not tgt.is_file()): raise Fail("target")
            if e["had"]: shutil.copy2(tgt, jdir / "pre" / str(i)); e["mode"] = tgt.stat().st_mode & 0o7777
            save(journal)
            if o["op"] == "put_file":
                tgt.parent.mkdir(parents=True, exist_ok=True)
                if tgt.parent.is_symlink(): raise Fail("target")
                tmp = tgt.with_name(tgt.name + ".cs-tmp"); tmp.write_bytes(blobs[o["sha256"]]); os.chmod(tmp, int(o["mode"], 8)); os.replace(tmp, tgt)
            elif e["had"]: tgt.unlink()
        elif o["op"] == "systemctl":
            u = o["unit"]; save(journal)
            if o["action"] in ("enable", "disable", "mask"):
                st = runner(["systemctl", "is-enabled", u]); e["was"] = "enabled" if st == 0 else "other"; save(journal)
            _run(["systemctl", "daemon-reload"], runner) if o["action"] in ("enable", "mask") else None
            _run(["systemctl", o["action"], u] if o["action"] != "mask" else ["systemctl", "mask", u], runner)
        elif o["op"] == "apt_install":
            e["was_installed"] = bool(installed(o["package"])); save(journal)
            _run(["apt-get", "install", "-y", "--no-install-recommends", "%s=%s" % (o["package"], o["version"])], runner)
        elif o["op"] == "persist_union":
            cp = Path(conf_path or "/run/live/persistence/persistence.conf"); line = "%s union" % o["dir"]
            cur = cp.read_text() if cp.exists() else ""; e["had"] = line in cur.splitlines(); save(journal)
            if not e["had"]: cp.write_text(cur + ("" if cur.endswith("\n") or not cur else "\n") + line + "\n")
    save(journal); return journal

def undo(journal: list, m: dict, jdir: Path, fs: str = "", runner=lambda c: subprocess.run(c, capture_output=True, timeout=600).returncode, conf_path: str | None = None):
    """Reverse order, best effort per op (an undo failure never stops the rest)."""
    for e in reversed(journal):
        o = m["ops"][e["i"]]
        try:
            if e["op"] in ("put_file", "delete_file"):
                tgt = Path(fs + e["path"])
                if e.get("had"):
                    shutil.copy2(jdir / "pre" / str(e["i"]), tgt); os.chmod(tgt, e.get("mode", 0o644))
                elif tgt.exists(): tgt.unlink()
            elif e["op"] == "systemctl":
                a = o["action"]; u = o["unit"]
                if a == "enable" and e.get("was") != "enabled": runner(["systemctl", "disable", u])
                elif a == "disable" and e.get("was") == "enabled": runner(["systemctl", "enable", u])
                elif a == "mask": runner(["systemctl", "unmask", u])
                runner(["systemctl", "daemon-reload"])
                if a == "restart": runner(["systemctl", "restart", u])
            elif e["op"] == "apt_install":
                if not e.get("was_installed"): runner(["apt-get", "remove", "-y", o["package"]])
            elif e["op"] == "persist_union" and not e.get("had"):
                cp = Path(conf_path or "/run/live/persistence/persistence.conf"); line = "%s union" % o["dir"]
                cp.write_text("".join(l + "\n" for l in cp.read_text().splitlines() if l != line))
        except Exception: pass

def touched_units(m: dict) -> list:
    return sorted({o["unit"] for o in m["ops"] if o["op"] == "systemctl" and o["action"] in ("enable", "restart")})

def apply_changeset(root: Path, raw: bytes, m: dict, bundle: bytes | None, health, fs: str = "", runner=None, installed=lambda p: False, conf_path=None, audit=lambda *a, **k: None) -> dict:
    """Verify-already-done by the caller. Runs ops, then the health check; any failure undoes everything and marks the set failed (never re-offered)."""
    kw = {} if runner is None else {"runner": runner}
    st = state(root); jdir = root / str(m["seq"]); jdir.mkdir(parents=True, exist_ok=True); (jdir / CS_NAME).write_bytes(raw)
    blobs = read_bundle(bundle, m)
    for h, d in blobs.items(): (jdir / ("blob-" + h)).write_bytes(d)
    journal = []; result = "applied"
    try:
        journal = run_ops(m, blobs, jdir, fs, installed=installed, conf_path=conf_path, **kw)
        if not health(m): raise Fail("health")
    except Fail as ex:
        result = "undone:" + str(ex)
    except Exception as ex:
        result = "undone:" + type(ex).__name__
    if result != "applied":
        try: journal = json.loads((jdir / "journal.json").read_text())
        except (OSError, ValueError): pass
        undo(journal, m, jdir, fs, conf_path=conf_path, **kw)
        st["failed"] = sorted(set(st.get("failed", [])) | {m["seq"]}); st["last_seq"] = max(m["seq"], st["last_seq"]); save_state(root, st)
        audit("changeset_" + result, seq=m["seq"]); return {"state": "undone", "seq": m["seq"], "why": result}
    st["applied"] = sorted(set(st.get("applied", [])) | {m["seq"]}); st["last_seq"] = max(m["seq"], st["last_seq"]); save_state(root, st)
    audit("changeset_applied", seq=m["seq"]); return {"state": "applied", "seq": m["seq"], "version": m["version"]}

def rollback(root: Path, seq: int, rootkey: str, fs: str = "", runner=None, conf_path=None) -> bool:
    """Owner action: replay the journal of an applied set in reverse; the seq is never re-offered."""
    kw = {} if runner is None else {"runner": runner}
    st = state(root)
    if seq not in st.get("applied", []): return False
    jdir = root / str(seq); m = verify_changeset((jdir / CS_NAME).read_bytes(), rootkey, None, 0.0, check_time=False)
    undo(json.loads((jdir / "journal.json").read_text()), m, jdir, fs, conf_path=conf_path, **kw)
    st["applied"] = [s for s in st["applied"] if s != seq]; st["rolled_back"] = sorted(set(st.get("rolled_back", [])) | {seq}); save_state(root, st); return True

def reapply_boot(root: Path, rootkey: str, fs: str = "", runner=None, conf_path=None) -> list:
    """After a reboot the live system is fresh: re-run the files/units of every applied set, in seq order, re-verifying each signature. No journal rewrite, no health undo."""
    kw = {} if runner is None else {"runner": runner}; done = []
    for seq in state(root).get("applied", []):
        jdir = root / str(seq)
        try:
            m = verify_changeset((jdir / CS_NAME).read_bytes(), rootkey, None, 0.0, check_time=False)
            blobs = {h: (jdir / ("blob-" + h)).read_bytes() for h in {o["sha256"] for o in m["ops"] if o["op"] == "put_file"}}
            if any(hashlib.sha256(d).hexdigest() != h for h, d in blobs.items()): continue
            run_ops(m, blobs, root / ".boot-journal", fs, conf_path=conf_path, **kw); done.append(seq)
        except Exception: continue
    return done

def default_health(m: dict, state_dir: Path, panel_port: int = 8765, runner=None, timeout=HEALTH_SECONDS, sleep=time.sleep) -> bool:
    import urllib.request
    runner = runner or (lambda c: subprocess.run(c, capture_output=True, timeout=30).returncode)
    end = time.time() + timeout
    while True:
        try:
            ls = json.loads((state_dir / "link-state.json").read_text()); relay = ls.get("relay") == "ok" and time.time() - float(ls.get("t", 0)) < 180
            urllib.request.urlopen("http://127.0.0.1:%d/" % panel_port, timeout=3).read(1)
            if relay and all(runner(["systemctl", "is-active", "--quiet", u]) == 0 for u in touched_units(m)): return True
        except Exception: pass
        if time.time() >= end: return False
        sleep(5)

def fetch_and_run(conf_dir="/etc/clouddesk", root: Path | None = None, now: float | None = None, fetcher=dirmod.fetch, opener=None, cancel=lambda: False, run_exec=None, workdir: Path | None = None) -> dict:
    """User-side cycle (the link): fetch + verify (advisory), download the bundle, hand both to the root executor, which verifies again by itself."""
    root = root or cs_root()
    if root is None: raise UpdateError("nopersist")
    try: url, rootkey, be = dirmod.load_config(conf_dir)
    except dirmod.DirectoryError: raise UpdateError("format") from None
    now = time.time() if now is None else now; st = state(root)
    try: raw = fetcher(cs_url(url))
    except dirmod.DirectoryError: raise UpdateError("fetch") from None
    m = verify_changeset(raw, rootkey, now, be, st["last_seq"], st.get("min_seq", 0))
    if m["seq"] in st.get("failed", []) or m["seq"] in st.get("rolled_back", []): return {"state": "ignored", "seq": m["seq"]}
    wd = workdir or Path("/var/tmp"); rawf = wd / ("cs-%d.json" % m["seq"]); bunf = wd / ("cs-%d.tar" % m["seq"]); wd.mkdir(parents=True, exist_ok=True)
    saved = su.valid_iso_url; su.valid_iso_url = valid_bundle_url
    try:
        rawf.write_bytes(raw)
        if m["url"]: su.download(m["url"], bunf, m["size"], m["sha256"], cancel, opener)
        r = (run_exec or default_exec)(rawf, bunf if m["url"] else None)
    finally:
        su.valid_iso_url = saved; rawf.unlink(missing_ok=True); bunf.unlink(missing_ok=True)
    return r
def default_exec(rawf: Path, bunf):
    cmd = ["sudo", "-n", "/usr/local/sbin/clouddesk-changeset", "apply", str(rawf)] + ([str(bunf)] if bunf else [])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=HEALTH_SECONDS + 900)
    try: return json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError): raise UpdateError("format") from None
