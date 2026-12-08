#!/usr/bin/python3
"""Plain-language view of what the team did on this device (FR + AR). Pure function over the existing activity list: no new data, no new write path.
The only free text allowed through is a package name that matches PKG_RE; anything else is replaced by a fixed sentence. Raw tool strings never reach the page."""
from __future__ import annotations
import re, time
import clouddesk_admin_core as core

PKG_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]{0,59}$")
NOW_WINDOW = 60
GENERIC = ("Action de l’équipe", "إجراء من الفريق")
LABELS = {
    "apt_install": ("A installé un paquet", "ثبّت حزمة"), "pip_install": ("A installé un module Python", "ثبّت وحدة Python"),
    "rollback": ("A annulé une installation", "تراجع عن تثبيت"), "rollback_last_package_change": ("A annulé la dernière installation", "تراجع عن آخر تثبيت"),
    "apt_upgrade": ("A mis à jour le système", "حدّث النظام"), "system_status": ("A regardé l’état de l’appareil", "نظر في حالة الجهاز"),
    "service_status": ("A regardé un service", "نظر في خدمة"), "device_inventory": ("A regardé le matériel", "نظر في العتاد"),
    "device_metrics": ("A mesuré l’appareil", "قاس أداء الجهاز"), "device_list": ("A regardé les appareils branchés", "نظر في الأجهزة الموصولة"),
    "device_info": ("A lu les infos d’un appareil branché", "قرأ معلومات جهاز موصول"), "net_health": ("A vérifié ta connexion", "فحص اتصالك"),
    "net_outages": ("A regardé les coupures réseau", "نظر في انقطاعات الشبكة"), "net_flows": ("A regardé les connexions en cours", "نظر في الاتصالات الجارية"),
    "network_status": ("A regardé le réseau", "نظر في الشبكة"), "network_change": ("A changé un réglage réseau", "غيّر إعداد الشبكة"),
    "network_confirm_health": ("A confirmé que le réseau marche", "أكد أن الشبكة تعمل"), "lan_device_list": ("A regardé les appareils du réseau", "نظر في أجهزة الشبكة"),
    "lan_device_info": ("A lu les infos d’un appareil du réseau", "قرأ معلومات جهاز في الشبكة"), "ask_person": ("A demandé quelque chose à faire toi-même", "طلب منك إجراء بنفسك"), "person_step_status": ("A regardé si tu as fini", "نظر هل أنهيت"), "preview_status": ("A regardé si un aperçu est prêt", "نظر هل المعاينة جاهزة"),
    "read_audit_log": ("A lu le journal", "قرأ السجل"), "workspace_list": ("A listé l’espace de travail", "عرض مساحة العمل"),
    "workspace_read_file": ("A lu un fichier de l’espace de travail", "قرأ ملفا من مساحة العمل"), "workspace_write_file": ("A écrit un fichier dans l’espace de travail", "كتب ملفا في مساحة العمل"),
}
LABELS.update({
    "real_screen": ("A demandé ou rendu l’écran réel", "طلب الشاشة الحقيقية أو أعادها"), "shell_run": ("A lancé une commande", "شغّل أمرا"), "fs_list": ("A listé un dossier", "عرض مجلدا"),
    "fs_read": ("A lu un fichier", "قرأ ملفا"), "fs_read_b64": ("A lu un fichier", "قرأ ملفا"), "fs_write": ("A écrit un fichier", "كتب ملفا"),
    "screen_size": ("A lu la taille de l’écran", "قرأ حجم الشاشة"), "screen_capture": ("A pris une capture d’écran", "التقط صورة للشاشة"),
    "mouse_move": ("A bougé la souris", "حرّك الفأرة"), "mouse_click": ("A cliqué avec la souris", "نقر بالفأرة"), "key_press": ("A appuyé sur une touche", "ضغط على مفتاح"),
    "type_text": ("A tapé du texte", "كتب نصا"), "window_list": ("A listé les fenêtres", "عرض النوافذ"), "window_focus": ("A changé de fenêtre", "بدّل النافذة"),
    "app_launch": ("A lancé une application", "شغّل تطبيقا"), "open_url": ("A ouvert une page web", "فتح صفحة ويب"),
})
FAILED = ("a échoué", "فشل")
PKG_TOOLS = ("apt_install", "pip_install")

def _pkgs(tool: str, what: str) -> list[str]:
    """Package names from 'a, b: installed' lines, only when every one is clean. Pip names may carry ==version: the version is dropped."""
    if tool not in PKG_TOOLS or not isinstance(what, str): return []
    head = what.split(":", 1)[0]
    names = [n.strip().split("==")[0] for n in head.split(",") if n.strip()]
    return names[:3] if names and all(PKG_RE.match(n) for n in names) else []

def _secs(t: str) -> int | None:
    m = re.fullmatch(r"(\d\d):(\d\d):(\d\d)", t) if isinstance(t, str) else None
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else None

def _item(rec: dict) -> dict:
    tool = rec.get("tool") if isinstance(rec.get("tool"), str) else ""
    fr, ar = LABELS.get(tool, GENERIC); names = _pkgs(tool, rec.get("what", ""))
    if names: fr += " : " + ", ".join(names); ar += " : \u2066" + ", ".join(names) + "\u2069"
    t = rec.get("t") if _secs(rec.get("t")) is not None else ""
    return {"t": t, "fr": fr, "ar": ar, "ok": bool(rec.get("ok")), "n": 1}

def view(n: int = 20, now_secs: int | None = None) -> dict:
    items: list[dict] = []
    for rec in core.activity_list(n):
        if not isinstance(rec, dict): continue
        it = _item(rec)
        if items and (items[-1]["fr"], items[-1]["ar"], items[-1]["ok"]) == (it["fr"], it["ar"], it["ok"]): items[-1]["n"] += 1; items[-1]["t"] = it["t"]
        else: items.append(it)
    if now_secs is None: lt = time.localtime(); now_secs = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
    cur = None
    if items:
        s = _secs(items[-1]["t"])
        if s is not None and 0 <= (now_secs - s) % 86400 <= NOW_WINDOW: cur = {"fr": items[-1]["fr"], "ar": items[-1]["ar"]}
    return {"now": cur, "steps": items, "failed": list(FAILED)}
