#!/usr/bin/python3
"""Per-device log: one local text file per machine and day in Résultats-équipe (hardware report + self-test result), so the team can compare machines.
Local file only: nothing is uploaded or sent. No serial numbers (the hardware report reads vendor and product names only). At most 30 such files are kept."""
from __future__ import annotations
import os, re, time
from pathlib import Path
import clouddesk_repair as rp
import clouddesk_selftest as stt

KEEP = 30
PREFIX = "appareil-"
SAFE = re.compile(r"[^A-Za-z0-9]+")

def _home() -> Path: return Path(os.environ.get("CLOUDDESK_WORK_HOME") or Path.home())

def _dmi(name: str) -> str:
    try: return (Path(os.environ.get("CLOUDDESK_SYSFS", "/sys")) / "class/dmi/id" / name).read_text()[:60]
    except OSError: return ""

def _fname() -> str:
    tag = SAFE.sub("-", (_dmi("sys_vendor") + " " + _dmi("product_name")).strip()).strip("-")[:40] or "pc"
    return f"{PREFIX}{tag}-{time.strftime('%Y-%m-%d')}.txt"

def _dir() -> Path | None:
    base = _home() / "CloudDeskWorkspace"
    if base.is_symlink() or not base.is_dir(): return None
    d = base / "Résultats-équipe"
    if d.is_symlink(): return None
    try: d.mkdir(mode=0o700, exist_ok=True)
    except OSError: return None
    return d if d.is_dir() else None

def _trim(d: Path) -> None:
    try:
        files = sorted((f for f in d.glob(PREFIX + "*.txt") if f.is_file() and not f.is_symlink()), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[KEEP:]: f.unlink()
    except OSError: pass

def save(link: dict | None = None) -> dict:
    d = _dir()
    if d is None: return {"ok": False, "message_fr": "Dossier Résultats-équipe introuvable", "message_ar": "مجلد نتائج الفريق غير موجود"}
    try:
        text = rp.hardware_report(None).get("text", "")
        checks = stt.run(link)["checks"]
        text += "\n== Auto-contrôle / فحص ذاتي ==\n" + "\n".join(f"[{c['status']}] {c['key']}: {c['fr']}" for c in checks) + "\n"
        target = d / _fname(); tmp = target.with_name(target.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f: f.write(text[:60000])
        os.replace(tmp, target); _trim(d)
        return {"ok": True, "file": target.name, "message_fr": "Rapport enregistré dans Résultats-équipe", "message_ar": "تم حفظ التقرير في نتائج الفريق"}
    except Exception:
        return {"ok": False, "message_fr": "Rapport non enregistré", "message_ar": "لم يتم حفظ التقرير"}
