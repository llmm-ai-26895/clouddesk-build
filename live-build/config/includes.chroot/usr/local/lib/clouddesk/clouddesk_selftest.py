#!/usr/bin/python3
"""Self-test: five green/orange/red/grey dots (network, disk, memory, display, team link). Read-only, no new probe beyond N1's cached health.
Every check is best effort: a missing tool or an odd machine gives a grey dot with one FR/AR sentence, never an error screen."""
from __future__ import annotations
import os, shutil, time
from pathlib import Path
import clouddesk_net as net

PROC = Path(os.environ.get("CLOUDDESK_PROC", "/proc"))
GREY = ("Mesure indisponible", "القياس غير متاح")

def _dot(key, status, fr, ar): return {"key": key, "status": status, "fr": fr, "ar": ar}

def check_network() -> dict:
    h = net.health()
    if not h.get("available"): return _dot("network", "grey", *GREY)
    fr, ar = h["label_fr"], h["label_ar"]
    if h["verdict"] == "green" and h["internet"].get("avg_ms") is not None: fr += f" ({h['internet']['avg_ms']:.0f} ms)"
    return _dot("network", {"green": "green", "orange": "orange", "red": "red"}.get(h["verdict"], "grey"), fr, ar)

def check_disk(path: str | None = None) -> dict:
    p = path or os.path.expanduser("~")
    try: u = shutil.disk_usage(p)
    except OSError: return _dot("disk", "grey", *GREY)
    free_mb = u.free // (1024 * 1024)
    fr, ar = f"{free_mb} Mo libres", f"{free_mb} م.ب متاحة"
    return _dot("disk", "green" if free_mb >= 500 else "orange" if free_mb >= 100 else "red", fr, ar)

def check_memory() -> dict:
    try:
        m = {}
        for ln in (PROC / "meminfo").read_text().splitlines()[:40]:
            k, _, v = ln.partition(":"); m[k] = int(v.split()[0]) // 1024
        total, avail = m["MemTotal"], m.get("MemAvailable", m["MemTotal"])
    except (OSError, ValueError, KeyError, IndexError): return _dot("memory", "grey", *GREY)
    fr, ar = f"{avail} Mo libres sur {total} Mo", f"{avail} م.ب متاحة من {total} م.ب"
    return _dot("memory", "green" if avail >= 700 else "orange" if avail >= 300 else "red", fr, ar)

def safe_mode() -> bool:
    try: return any(t == "clouddesk.safe" or t.startswith("clouddesk.safe=") for t in (PROC / "cmdline").read_text().split())
    except OSError: return False

def check_link(link: dict | None) -> dict:
    if safe_mode(): return _dot("link", "orange", "Mode sûr : lien équipe coupé", "الوضع الآمن: رابط الفريق مقطوع")
    if not isinstance(link, dict): return _dot("link", "grey", *GREY)
    r = link.get("relay"); q = link.get("queued")
    if isinstance(q, int) and not isinstance(q, bool) and q > 0 and r != "ok": return _dot("link", "orange", f"Réseau coupé : {min(q, 10)} résultat(s) en attente", f"الشبكة مقطوعة: {min(q, 10)} نتيجة في الانتظار")
    if r == "revoked": return _dot("link", "red", "Cet ordinateur a été déconnecté de l’équipe", "تم فصل هذا الحاسوب عن الفريق")
    if r == "ok": return _dot("link", "green", "Lien équipe actif", "رابط الفريق نشط")
    if r in ("off", None): return _dot("link", "orange", "Lien équipe non configuré", "رابط الفريق غير مُعدّ")
    if r == "not started": return _dot("link", "orange", "Lien équipe en démarrage", "رابط الفريق قيد البدء")
    return _dot("link", "red", "Lien équipe en erreur", "رابط الفريق به خطأ")

def run(link: dict | None = None) -> dict:
    """The display dot is added by the panel itself (it knows the real screen size); the server returns the other four."""
    out = []
    for fn in (check_network, check_disk, check_memory, lambda: check_link(link)):
        try: out.append(fn())
        except Exception: out.append(_dot("?", "grey", *GREY))
    return {"at": int(time.time()), "checks": out}
