"""Save-or-erase choice before the session ends (shutdown, reboot, logout). Local panel only, closed set of actions, no shell.
Save: with USB persistence on, /home is already kept: we only flush it to disk. Without persistence the person can copy the team's work
to a mounted USB volume or disk that is writable (a numbered target taken from our own list, never a path from the browser).
Erase: needs an explicit second confirmation; deletes only the team's work folder (CloudDeskWorkspace) in the home directory."""
from __future__ import annotations
import os, shutil, subprocess, threading, time
from pathlib import Path

KINDS = {"halt": "--halt", "reboot": "--reboot", "logout": "--logout"}
REAL_LOGOUT = "/usr/bin/xfce4-session-logout"
MARKER = Path(os.environ.get("CLOUDDESK_END_MARKER", "/tmp/clouddesk-ending"))   # tells the session guard that a shutdown is on purpose
WORK = "CloudDeskWorkspace"
MEDIA_PREFIX = ("/media/", "/run/media/")
SAFE_DEV = ("/dev/sd", "/dev/nvme", "/dev/mmcblk", "/dev/vd")

def work_dir() -> Path:
    return Path(os.environ.get("CLOUDDESK_WORK_HOME", str(Path.home()))) / WORK

def persist_on() -> bool:
    try: return os.path.isdir("/run/live/persistence") and bool(os.listdir("/run/live/persistence"))
    except OSError: return False

def _size(p: Path, cap: int = 4 << 30) -> int:
    n = 0
    for root, dirs, files in os.walk(p, followlinks=False):
        for f in files:
            try: n += (Path(root) / f).lstat().st_size
            except OSError: pass
            if n > cap: return n
    return n

def targets(mounts_file: str = "/proc/mounts") -> list:
    """Writable mounted volumes we may copy to. The browser only ever sends an index into this list."""
    out = []
    try: lines = Path(mounts_file).read_text().splitlines()
    except OSError: return out
    for ln in lines:
        p = ln.split()
        if len(p) < 4: continue
        dev, mp, opts = p[0], p[1].replace("\\040", " "), p[3].split(",")
        if not dev.startswith(SAFE_DEV) or "rw" not in opts or not mp.startswith(MEDIA_PREFIX): continue
        if mp.startswith("/run/live") or not os.path.isdir(mp): continue
        out.append({"name": os.path.basename(mp.rstrip("/")) or mp, "path": mp})
    return out[:6]

def state(mounts_file: str = "/proc/mounts") -> dict:
    w = work_dir(); has = w.is_dir() and not w.is_symlink()
    return {"persist": persist_on(), "has_work": has, "targets": [{"name": t["name"]} for t in targets(mounts_file)]}

def _sync() -> None:
    try: subprocess.run(["/usr/bin/sync"], timeout=60, check=False)
    except (OSError, subprocess.SubprocessError): pass

def save(target=None, mounts_file: str = "/proc/mounts") -> dict:
    if persist_on():
        _sync(); return {"ok": True, "msg_fr": "Enregistré sur la clé USB.", "msg_ar": "تم الحفظ على مفتاح USB."}
    if target is None or isinstance(target, bool) or not isinstance(target, int):
        return {"ok": False, "need": "target", "msg_fr": "Rien n’est enregistré sans la sauvegarde USB.", "msg_ar": "لن يُحفظ شيء بدون الحفظ على USB."}
    ts = targets(mounts_file)
    if not 0 <= target < len(ts): return {"ok": False, "msg_fr": "Ce disque n’est plus disponible.", "msg_ar": "هذا القرص لم يعد متاحاً."}
    w = work_dir()
    if not (w.is_dir() and not w.is_symlink()): return {"ok": True, "msg_fr": "Aucun travail à enregistrer.", "msg_ar": "لا يوجد عمل للحفظ."}
    dest_root = Path(ts[target]["path"])
    try:
        need = _size(w)
        if shutil.disk_usage(dest_root).free < need + (16 << 20): return {"ok": False, "msg_fr": "Pas assez de place sur ce disque.", "msg_ar": "لا توجد مساحة كافية على هذا القرص."}
        dest = dest_root / ("CloudDesk-sauvegarde-" + time.strftime("%Y%m%d-%H%M%S"))
        shutil.copytree(w, dest, symlinks=True, ignore_dangling_symlinks=True)
    except (OSError, shutil.Error):
        return {"ok": False, "msg_fr": "La copie a échoué. Rien n’est effacé.", "msg_ar": "فشل النسخ. لم يُحذف شيء."}
    _sync(); return {"ok": True, "msg_fr": "Copié sur : " + ts[target]["name"], "msg_ar": "تم النسخ إلى: " + ts[target]["name"]}

def erase(confirm) -> dict:
    if confirm is not True: return {"ok": False, "msg_fr": "Confirmation requise.", "msg_ar": "التأكيد مطلوب."}
    w = work_dir()
    if persist_on() and w.is_dir() and not w.is_symlink():
        try:
            for c in w.iterdir():
                if c.is_symlink() or c.is_file(): c.unlink()
                else: shutil.rmtree(c, ignore_errors=True)
        except OSError:
            return {"ok": False, "msg_fr": "Effacement incomplet.", "msg_ar": "الحذف غير مكتمل."}
        _sync()
    return {"ok": True, "msg_fr": "Tout est effacé.", "msg_ar": "تم مسح كل شيء."}

def finish(kind: str) -> bool:
    """Run the real session end after the choice. halt/reboot first tell the guard it is on purpose."""
    flag = KINDS.get(kind)
    if flag is None or not os.access(REAL_LOGOUT, os.X_OK): return False
    def go():
        time.sleep(1.5)
        if kind != "logout":
            try: MARKER.touch(mode=0o600)
            except OSError: pass
        try: subprocess.Popen([REAL_LOGOUT, flag, "--fast"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
        except OSError: pass
    threading.Thread(target=go, daemon=True).start(); return True

def handle(payload: dict, mounts_file: str = "/proc/mounts"):
    """POST /api/end. Returns (http_code, object)."""
    if not isinstance(payload, dict) or payload.get("kind") not in KINDS or payload.get("op") not in ("save", "erase", "cancel"):
        return 400, {"error": "bad request"}
    if not set(payload) <= {"op", "kind", "target", "confirm"}: return 400, {"error": "bad request"}
    op = payload["op"]
    if op == "cancel": return 200, {"ok": True}
    r = save(payload.get("target"), mounts_file) if op == "save" else erase(payload.get("confirm"))
    if r.get("ok"): r["ending"] = finish(payload["kind"])
    return 200, r
