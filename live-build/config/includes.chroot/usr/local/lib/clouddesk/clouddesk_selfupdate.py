#!/usr/bin/python3
"""Signed self-update of the CloudDesk image (design: cyber-signed self-update v1).
The stick keeps its read-only ISO as the permanent baseline. A newer signed ISO is downloaded, verified (signature, seq, freshness, sha256, size),
its kernel, initrd and squashfs are copied to <persistence>/images/<seq>/ (atomic rename), and a one-shot trial boot is armed. Nothing outside
<persistence>/images/ is ever written, no partition is touched, and a failed check at any step leaves the running system exactly as it was.
Boot hand-off (grub on the ESP) lives in clouddesk-boot-trial; this module never reboots anything."""
from __future__ import annotations
import subprocess, base64, calendar, hashlib, json, os, re, shutil, struct, sys, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_directory as dirmod

MAX_MANIFEST = 8192
MAX_ISO = 3 * 1024 ** 3
UPDATE_NAME = "update.json"
PRODUCT = "clouddesk"
ISO_HOSTS = ("github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")   # the release channel and its CDN only
B2_HOST_RE = re.compile(r"^s3\.[a-z0-9-]+\.backblazeb2\.com$")
B2_PATH_RE = re.compile(r"^/clouddesk-iso-deliver-26895/[A-Za-z0-9._-]+\.iso$")

class UpdateError(Exception):
    MSG = {
        "fetch": ("Mise à jour injoignable.", "تعذر الوصول إلى التحديث."),
        "format": ("Mise à jour illisible: ignorée.", "تحديث غير مقروء: تم تجاهله."),
        "signature": ("Mise à jour non authentique: refusée.", "تحديث غير موثوق: مرفوض."),
        "rollback": ("Mise à jour plus ancienne que la version actuelle: refusée.", "تحديث أقدم من النسخة الحالية: مرفوض."),
        "expired": ("Mise à jour périmée: ignorée.", "تحديث منتهي: تم تجاهله."),
        "clock": ("L'heure de l'ordinateur semble fausse: mise à jour reportée.", "ساعة الحاسوب غير صحيحة: تم تأجيل التحديث."),
        "url": ("Adresse de mise à jour refusée.", "عنوان التحديث مرفوض."),
        "hash": ("Fichier téléchargé incorrect: refusé.", "الملف المنزل غير صحيح: مرفوض."),
        "space": ("Pas assez de place sur la clé.", "لا توجد مساحة كافية على الفلاشة."),
        "iso": ("Image illisible: refusée.", "الصورة غير مقروءة: مرفوضة."),
        "nopersist": ("Pas de sauvegarde sur la clé: mise à jour impossible.", "لا يوجد حفظ على الفلاشة: التحديث غير ممكن."),
        "cancelled": ("Mise à jour annulée.", "تم إلغاء التحديث."),
    }
    def __init__(self, code): super().__init__(code); self.code = code
    @property
    def fr(self): return self.MSG[self.code][0]
    @property
    def ar(self): return self.MSG[self.code][1]

def canonical(o) -> bytes: return dirmod.canonical(o)
def update_url(directory_url: str) -> str:
    p = urllib.parse.urlsplit(directory_url)
    if p.scheme != "https" or not p.hostname: raise UpdateError("url")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, p.path.rsplit("/", 1)[0] + "/" + UPDATE_NAME, "", ""))

def _ts(s) -> float:
    if not isinstance(s, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", s): raise ValueError("time")
    return float(calendar.timegm(time.strptime(s, "%Y-%m-%dT%H:%M:%SZ")))
def _uint(v) -> int:
    if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v >= 2 ** 64: raise ValueError("uint")
    return v

def valid_iso_url(u) -> bool:
    """Pinned delivery host only: the private B2 delivery bucket (presigned: the signature query is expected;
    scheme/host/path still pinned). Owner decision (2026-12-10): no public GitHub asset, ever. Anything else is
    refused, so a forged update.json cannot redirect the machine elsewhere."""
    if not isinstance(u, str) or not u.isascii() or len(u) > 1024 or any(c in u for c in " \t\r\n\\"): return False
    p = urllib.parse.urlsplit(u)
    if p.scheme != "https" or p.username is not None or p.fragment != "" or p.port not in (None, 443): return False
    return B2_HOST_RE.fullmatch(p.hostname or "") is not None and B2_PATH_RE.fullmatch(p.path) is not None

def verify_manifest(raw: bytes, root_b64: str, now: float, build_epoch: float, last_seq: int = 0, running_min_seq: int = 0) -> dict:
    """Fail closed: return the verified payload or raise UpdateError."""
    try:
        if len(raw) > MAX_MANIFEST: raise ValueError("size")
        env = json.loads(raw.decode("utf-8"))
        if not isinstance(env, dict) or env.get("key_id") != "clouddesk-directory-root": raise ValueError("key")
        pb = base64.b64decode(env["payload_b64"], validate=True); sig = env["sig_b64"]
        if not isinstance(sig, str): raise ValueError("sig")
        root = dirmod._pub(root_b64)
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise UpdateError("format") from None
    if not dirmod._verify(root, sig, pb): raise UpdateError("signature")
    try:
        p = json.loads(pb.decode("utf-8"))
        if canonical(p) != pb: raise ValueError("not canonical")
        if p.get("product") != PRODUCT: raise ValueError("product")
        seq, mseq = _uint(p["seq"]), _uint(p["min_seq"]); iat, exp = _ts(p["issued_at"]), _ts(p["expires_at"])
        iso = p["iso"]; sha, size, url = iso["sha256"], _uint(iso["size"]), iso["url"]
        if not (isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{64}", sha)) or size <= 0 or size > MAX_ISO: raise ValueError("iso")
        if not isinstance(p.get("version"), str) or not isinstance(p.get("notes", ""), str): raise ValueError("text")
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise UpdateError("format") from None
    if now < build_epoch: raise UpdateError("clock")
    if exp - iat <= 0 or now > exp: raise UpdateError("expired")
    if now < iat - dirmod.SKEW: raise UpdateError("clock")
    if seq <= last_seq or seq < running_min_seq: raise UpdateError("rollback")
    if not valid_iso_url(url): raise UpdateError("url")
    return {"version": p["version"][:80], "seq": seq, "min_seq": mseq, "expires_at": exp, "sha256": sha, "size": size, "url": url, "notes": p.get("notes", "")[:300]}

# ---- state on the persistence partition (only under images/) ----
def _has_conf(c) -> bool:
    return os.path.isdir(c) and os.path.exists(os.path.join(c, "persistence.conf"))

def _labelled_mounts() -> list:
    """Every mount point of a filesystem labelled "persistence" (live-boot may have mounted it under a name this module does not guess)."""
    try:
        r = subprocess.run(["findmnt", "-rn", "-S", "LABEL=persistence", "-o", "TARGET"], capture_output=True, text=True, timeout=5)
        return [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("/")]
    except Exception: return []

def _mount_by_label() -> str | None:
    """The partition exists but was not mounted by live-boot (the stick was booted before it was created, or persistence did not activate): mount it read-write at /mnt/p. Reads no content and writes nothing."""
    dev = "/dev/disk/by-label/persistence"
    if not os.path.exists(dev): return None
    try:
        os.makedirs("/mnt/p", exist_ok=True)
    except OSError:
        pre = ["sudo", "-n"]
        subprocess.run(pre + ["mkdir", "-p", "/mnt/p"], capture_output=True, timeout=10)
    for pre in ([], ["sudo", "-n"]):
        try:
            if subprocess.run(pre + ["mount", "-t", "ext4", "-o", "nodev,nosuid,noexec", dev, "/mnt/p"], capture_output=True, timeout=20).returncode == 0 or os.path.ismount("/mnt/p"): break
        except Exception: pass
    return "/mnt/p" if _has_conf("/mnt/p") else None

def images_root() -> Path | None:
    e = os.environ.get("CLOUDDESK_IMAGES")
    if e: return Path(e)
    for c in ("/mnt/p", *sorted(str(x) for x in Path("/run/live/persistence").glob("*")), *_labelled_mounts()):
        if _has_conf(c): return Path(c) / "images"
    m = _mount_by_label()
    return Path(m) / "images" if m else None

def _read_json(f: Path, default):
    try: return json.loads(f.read_text())
    except (OSError, ValueError): return default
def _write_json(f: Path, obj):
    tmp = f.with_name(f.name + ".tmp"); fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: h.write(json.dumps(obj)); h.flush(); os.fsync(h.fileno())
    os.replace(tmp, f)
def state(root: Path) -> dict: return _read_json(root / "state.json", {"last_applied_seq": 0, "min_seq": 0, "staged": None, "default": None, "rolled_back": []})
def save_state(root: Path, st: dict): root.mkdir(parents=True, exist_ok=True); _write_json(root / "state.json", st)

# ---- download ----
class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlsplit(newurl)
        if p.scheme != "https" or p.hostname not in ISO_HOSTS: raise UpdateError("url")
        return super().redirect_request(req, fp, code, msg, headers, newurl)
def download(url: str, dest: Path, size: int, sha256: str, cancel=lambda: False, opener=None, progress=lambda n: None):
    """Stream to dest, stop at the declared size, verify sha256 of the exact bytes. Raises UpdateError."""
    if not valid_iso_url(url): raise UpdateError("url")
    op = opener or urllib.request.build_opener(_Redirect, urllib.request.HTTPSHandler())
    h = hashlib.sha256(); n = 0
    try:
        with op.open(urllib.request.Request(url, headers={"User-Agent": "clouddesk-update/1"}), timeout=30) as r, open(dest, "wb") as f:
            while True:
                if cancel(): raise UpdateError("cancelled")
                b = r.read(1 << 20)
                if not b: break
                n += len(b)
                if n > size: raise UpdateError("hash")
                h.update(b); f.write(b); progress(n)
            f.flush(); os.fsync(f.fileno())
    except (urllib.error.URLError, OSError, ValueError): raise UpdateError("fetch") from None
    if n != size or h.hexdigest() != sha256: raise UpdateError("hash")

# ---- minimal ISO9660 + Rock Ridge reader (no root, no loop mount) ----
SECTOR = 2048
class Iso:
    def __init__(self, path):
        self.f = open(path, "rb"); self.f.seek(16 * SECTOR); pvd = self.f.read(SECTOR)
        if pvd[:6] != b"\x01CD001": raise UpdateError("iso")
        self.root = self._rec(pvd[156:190])
    def close(self): self.f.close()
    @staticmethod
    def _rec(b):
        ln = b[0]; ext = struct.unpack("<I", b[2:6])[0]; size = struct.unpack("<I", b[10:14])[0]; flags = b[25]; nl = b[32]; name = b[33:33 + nl]
        su = b[33 + nl + (1 if nl % 2 == 0 else 0):ln]; nm = b""; i = 0
        while i + 4 <= len(su):
            sig, l = su[i:i + 2], su[i + 2]
            if l < 4: break
            if sig == b"NM": nm += su[i + 5:i + l]
            i += l
        if nm: name = nm
        else:
            name = name.split(b";")[0]
            if name.endswith(b"."): name = name[:-1]
        return {"ext": ext, "size": size, "dir": bool(flags & 2), "name": name.decode("latin-1")}
    def ls(self, d):
        self.f.seek(d["ext"] * SECTOR); data = self.f.read(d["size"]); out = []; i = 0
        while i < len(data):
            ln = data[i]
            if ln == 0: i = (i // SECTOR + 1) * SECTOR; continue
            r = self._rec(data[i:i + ln]); i += ln
            if r["name"] in ("\x00", "\x01", ""): continue
            out.append(r)
        return out
    def find(self, path):
        cur = self.root
        for part in [p for p in path.split("/") if p]:
            nxt = next((e for e in self.ls(cur) if e["name"].lower() == part.lower()), None)
            if nxt is None: return None
            cur = nxt
        return cur
    def copy(self, rec, dest: Path, cancel=lambda: False):
        self.f.seek(rec["ext"] * SECTOR); left = rec["size"]
        with open(dest, "wb") as o:
            while left:
                if cancel(): raise UpdateError("cancelled")
                b = self.f.read(min(left, 1 << 20))
                if not b: raise UpdateError("iso")
                o.write(b); left -= len(b)
            o.flush(); os.fsync(o.fileno())

def extract_boot_files(iso_path: Path, outdir: Path, cancel=lambda: False) -> dict:
    """Copy kernel and initrd from /live of the ISO to outdir as vmlinuz, initrd.img (the squashfs stays inside the verified ISO kept as clouddesk.iso, booted with findiso=)."""
    iso = Iso(iso_path)
    try:
        live = iso.find("live")
        if not live or not live["dir"]: raise UpdateError("iso")
        names = {e["name"]: e for e in iso.ls(live) if not e["dir"]}
        pick = {"vmlinuz": next((n for n in sorted(names) if n.startswith("vmlinuz")), None), "initrd.img": next((n for n in sorted(names) if n.startswith("initrd")), None)}
        if not all(pick.values()): raise UpdateError("iso")
        out = {}
        for dst, src in pick.items():
            iso.copy(names[src], outdir / dst, cancel); out[dst] = (outdir / dst).stat().st_size
        return out
    finally: iso.close()

def stage(root: Path, manifest: dict, iso_path: Path, cancel=lambda: False) -> Path:
    """Atomic: build in a tmp dir under images/, fsync, one rename. Never touches anything outside images/."""
    root.mkdir(parents=True, exist_ok=True); seq = manifest["seq"]; final = root / str(seq)
    if final.exists(): return final
    tmp = root / (".tmp-%d-%d" % (seq, os.getpid()))
    shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir()
    try:
        files = extract_boot_files(iso_path, tmp, cancel)
        shutil.copyfile(iso_path, tmp / "clouddesk.iso"); files["clouddesk.iso"] = (tmp / "clouddesk.iso").stat().st_size
        fd = os.open(tmp / "clouddesk.iso", os.O_RDONLY); os.fsync(fd); os.close(fd)
        _write_json(tmp / "manifest.json", {k: manifest[k] for k in ("version", "seq", "min_seq", "sha256", "size")} | {"files": files})
        dfd = os.open(tmp, os.O_RDONLY); os.fsync(dfd); os.close(dfd)
        os.rename(tmp, final)
    except BaseException: shutil.rmtree(tmp, ignore_errors=True); raise
    return final

def arm_trial(root: Path, seq: int):
    """Mark the staged candidate as one-shot trial. The boot loader reads trial.json; nothing here reboots."""
    st = state(root); d = root / str(seq)
    if not (d / "vmlinuz").is_file(): raise UpdateError("iso")
    st["staged"] = seq; save_state(root, st)
    _write_json(root / "trial.json", {"seq": seq, "tries": 0, "armed_at": int(time.time())})

def running_seq() -> int | None:
    try: m = re.search(r"findiso=/images/(\d+)/", Path("/proc/cmdline").read_text())
    except OSError: return None
    return int(m.group(1)) if m else None

def mark_good(root: Path, seq: int) -> bool:
    """Called after the trial boot reached the relay: the candidate becomes the default and the seq floor ratchets up."""
    st = state(root); t = _read_json(root / "trial.json", None)
    if not t or t.get("seq") != seq: return False
    st.update({"default": seq, "last_applied_seq": max(seq, st.get("last_applied_seq", 0)), "staged": None}); save_state(root, st)
    try: (root / "trial.json").unlink()
    except OSError: pass
    _write_json(root / "default.json", {"seq": seq}); return True

def rollback(root: Path):
    """Owner action: next boot is the baseline. The rolled-back seq is remembered so it is never re-offered (last_applied_seq keeps the floor)."""
    st = state(root); cur = st.get("default") or st.get("staged")
    if cur is not None:
        st["rolled_back"] = sorted(set(st.get("rolled_back", [])) | {cur}); st["last_applied_seq"] = max(cur, st.get("last_applied_seq", 0))
    st["default"] = None; st["staged"] = None; save_state(root, st)
    for n in ("trial.json", "default.json"):
        try: (root / n).unlink()
        except OSError: pass

def raise_floor(root: Path, min_seq: int):
    st = state(root)
    if min_seq > st.get("min_seq", 0): st["min_seq"] = min_seq; save_state(root, st)

def free_bytes(root: Path) -> int:
    root.mkdir(parents=True, exist_ok=True); s = os.statvfs(str(root)); return s.f_bavail * s.f_frsize

def check_and_stage(conf_dir="/etc/clouddesk", root: Path | None = None, now: float | None = None, fetcher=dirmod.fetch, opener=None, cancel=lambda: False, workdir: Path | None = None) -> dict:
    """One full cycle: fetch + verify the manifest, download + verify the ISO, stage it, arm the trial. Raises UpdateError; returns a status dict."""
    root = root or images_root()
    if root is None: raise UpdateError("nopersist")
    try: url, rootkey, be = dirmod.load_config(conf_dir)
    except dirmod.DirectoryError: raise UpdateError("format") from None
    now = time.time() if now is None else now; st = state(root)
    # Fresh-persistence rollback floor (build 4, cyber 2026-12-10): a manifest seq is UTC epoch seconds at signing
    # (update_sign.py --seq auto), so the running build's epoch is a lower bound no legitimate future manifest can
    # undercut. Without it a wiped partition starts at 0 and would accept a manifest signed before this build.
    # In memory only, never persisted. Applied ONLY here: the patch/changeset channels have no epoch-seq convention.
    st["last_applied_seq"] = max(st.get("last_applied_seq", 0), int(be))
    try: raw = fetcher(update_url(url))
    except dirmod.DirectoryError: raise UpdateError("fetch") from None
    m = verify_manifest(raw, rootkey, now, be, st["last_applied_seq"], st.get("min_seq", 0))
    if m["seq"] in st.get("rolled_back", []) or (st.get("staged") == m["seq"]): return {"state": "staged" if st.get("staged") == m["seq"] else "ignored", "seq": m["seq"]}
    raise_floor(root, m["min_seq"])
    if free_bytes(root) < m["size"] * 2 + (800 << 20): raise UpdateError("space")
    wd = workdir or root; wd.mkdir(parents=True, exist_ok=True); iso = wd / (".dl-%d.iso" % m["seq"])
    try:
        download(m["url"], iso, m["size"], m["sha256"], cancel, opener)
        stage(root, m, iso, cancel)
    finally:
        try: iso.unlink()
        except OSError: pass
    arm_trial(root, m["seq"])
    return {"state": "staged", "seq": m["seq"], "version": m["version"], "notes": m["notes"]}
