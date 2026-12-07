#!/usr/bin/python3
"""Device settings file: one small JSON (non-secret choices only) saved by the person's tap into Résultats-équipe. Local file only, nothing is uploaded or sent.
The team may later read it through the workspace and include it in its own encrypted backup. THERE IS NO RESTORE CODE in CloudDesk: nothing reads such a file back.
Output keys are a fixed allowlist (ALLOWED). Values are read from the fixed sources listed in SOURCES, validated by type and range, everything else is dropped.
Device id: first 12 hex of sha256("clouddesk-settings:" + contents of /etc/machine-id). Never a serial, MAC, bus path or hostname."""
from __future__ import annotations
import hashlib, json, os, re, time
from pathlib import Path
import clouddesk_autonomy as au
import clouddesk_selftest as stt

SCHEMA = 1
KEEP = 14
MAX_BYTES = 1024 * 1024
PREFIX = "reglages-"
ALLOWED = ("schema", "date", "device", "lang", "keyboard", "persistence_on", "autonomy", "safe_mode", "relay_configured", "ram_class", "selftest")
SOURCES = {"lang": "/etc/default/locale (LANG, first token)", "keyboard": "/etc/default/keyboard (XKBLAYOUT)", "persistence_on": "/run/live/persistence non-empty",
           "autonomy": "clouddesk_autonomy.status()['mode']", "safe_mode": "/proc/cmdline has clouddesk.safe=1", "relay_configured": "relay.conf has a URL (bool only, value never read out)",
           "ram_class": "/proc/meminfo MemTotal bucket", "selftest": "dot status per check key (green/orange/red/grey), no text"}
LANG_RE = re.compile(r"^[a-z]{2,3}(_[A-Z]{2})?$"); KB_RE = re.compile(r"^[a-z0-9_,-]{1,24}$")

def _root(name: str, default: str) -> Path: return Path(os.environ.get(name) or default)
def _read(p: Path, n: int = 4096) -> str:
    try: return p.read_text(errors="replace")[:n]
    except OSError: return ""
def _kv(text: str, key: str) -> str:
    m = re.search(rf'^{key}=("?)([^"\n]*)\1\s*$', text, re.M); return m.group(2) if m else ""

def device_id() -> str:
    mid = _read(_root("CLOUDDESK_ETC", "/etc") / "machine-id", 64).strip()
    return hashlib.sha256(("clouddesk-settings:" + mid).encode()).hexdigest()[:12]

def collect(link: dict | None = None) -> dict:
    etc = _root("CLOUDDESK_ETC", "/etc"); proc = _root("CLOUDDESK_PROC", "/proc")
    lang = _kv(_read(etc / "default/locale"), "LANG").split(".")[0]
    kb = _kv(_read(etc / "default/keyboard"), "XKBLAYOUT")
    mem = re.search(r"^MemTotal:\s+(\d+) kB", _read(proc / "meminfo"), re.M); mb = int(mem.group(1)) // 1024 if mem else 0
    ram = "unknown" if not mb else "<1GB" if mb < 1024 else "1-2GB" if mb < 2048 else "2-4GB" if mb < 4096 else "4GB+"
    try: checks = {c["key"]: c["status"] for c in stt.run(link)["checks"]}
    except Exception: checks = {}
    try: mode = au.status().get("mode", "off")
    except Exception: mode = "off"
    out = {"schema": SCHEMA, "date": time.strftime("%Y-%m-%d"), "device": device_id(), "lang": lang if LANG_RE.match(lang) else "",
           "keyboard": kb if KB_RE.match(kb) else "", "persistence_on": os.path.isdir(_root("CLOUDDESK_PERSIST", "/run/live/persistence")) and bool(os.listdir(_root("CLOUDDESK_PERSIST", "/run/live/persistence"))),
           "autonomy": mode if mode in ("session", "off") else "off", "safe_mode": "clouddesk.safe=1" in _read(proc / "cmdline"),
           "relay_configured": bool(link and link.get("relay") not in (None, "off")), "ram_class": ram,
           "selftest": {k: v for k, v in checks.items() if re.fullmatch(r"[a-z_]{1,20}", str(k)) and v in ("green", "orange", "red", "grey")}}
    return {k: out[k] for k in ALLOWED}

def _dir() -> Path | None:
    base = _root("CLOUDDESK_WORK_HOME", str(Path.home())) / "CloudDeskWorkspace"
    if base.is_symlink() or not base.is_dir(): return None
    d = base / "Résultats-équipe"
    if d.is_symlink(): return None
    try: d.mkdir(mode=0o700, exist_ok=True)
    except OSError: return None
    return d if d.is_dir() else None

def _trim(d: Path) -> None:
    try:
        fs = sorted((f for f in d.glob(PREFIX + "*.json") if f.is_file() and not f.is_symlink()), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in fs[KEEP:]: f.unlink()
    except OSError: pass

def save(link: dict | None = None) -> dict:
    d = _dir()
    if d is None: return {"ok": False, "message_fr": "Dossier Résultats-équipe introuvable", "message_ar": "مجلد نتائج الفريق غير موجود"}
    try:
        data = json.dumps(collect(link), ensure_ascii=False, indent=1).encode()
        if len(data) > MAX_BYTES: raise ValueError
        target = d / f"{PREFIX}{device_id()}-{time.strftime('%Y-%m-%d')}.json"; tmp = target.with_name(target.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f: f.write(data)
        os.replace(tmp, target); _trim(d)
        return {"ok": True, "file": target.name, "message_fr": "Réglages enregistrés dans Résultats-équipe", "message_ar": "تم حفظ الإعدادات في نتائج الفريق"}
    except Exception:
        return {"ok": False, "message_fr": "Réglages non enregistrés", "message_ar": "لم يتم حفظ الإعدادات"}
