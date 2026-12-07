#!/usr/bin/python3
"""'Your turn' state: the team says it is waiting for something only the person can do, the person taps Done or Cancel.
SECURITY RULE: no feature may use this state as permission. 'done' only records that the person says they did a physical or system-box step.
It runs nothing, unlocks nothing, and never satisfies any other confirmation (mine tap, typed confirmation, per-action tap keep their own taps).
Nothing typed by the person ever passes through here, and the agent supplies no free text: only a closed kind and, optionally, one hashed device id from the detected list.
State lives on tmpfs (gone at reboot), is cleared by the Stop button, expires after 10 minutes, one request at a time, 30 s between requests, 20 per session."""
from __future__ import annotations
import json, os, re, time
from pathlib import Path
import clouddesk_admin_core as core

EXPIRY = 600; MIN_GAP = 30; MAX_PER_SESSION = 20
ID_RE = re.compile(r"^[0-9a-f]{12}$")
KINDS = {   # closed list, texts are ours (router_login is NOT here: it waits for the router phase)
    "wifi_password": ("Tape toi-même le mot de passe dans la case Wi-Fi du système (en haut à droite), puis touche « C’est fait ».", "اكتب كلمة السر بنفسك في خانة الواي فاي الخاصة بالنظام (أعلى اليمين) ثم المس «تم»."),
    "captive_portal": ("Ouvre le navigateur et termine toi-même la page de connexion du réseau, puis touche « C’est fait ».", "افتح المتصفح وأكمل بنفسك صفحة تسجيل الدخول إلى الشبكة ثم المس «تم»."),
    "plug_device": ("Branche l’appareil, puis touche « C’est fait ».", "وصّل الجهاز ثم المس «تم»."),
    "unplug_device": ("Débranche l’appareil, puis touche « C’est fait ».", "افصل الجهاز ثم المس «تم»."),
    "press_button": ("Appuie sur le bouton de l’appareil, puis touche « C’est fait ».", "اضغط زر الجهاز ثم المس «تم»."),
    "reboot_now_please": ("Touche toi-même « Redémarrer » dans le panneau quand tu es prêt, puis touche « C’est fait ».", "المس بنفسك «إعادة تشغيل» في اللوحة عندما تكون جاهزا ثم المس «تم»."),
    "other_physical": ("L’équipe attend une action de ta part sur l’appareil, puis touche « C’est fait ».", "ينتظر الفريق إجراء منك على الجهاز ثم المس «تم»."),
}

def _file() -> Path:
    base = os.environ.get("CLOUDDESK_RUN_DIR") or (f"/run/user/{os.getuid()}" if os.path.isdir(f"/run/user/{os.getuid()}") else "/dev/shm")
    return Path(base) / "clouddesk-person-step.json"

def _load() -> dict:
    try: j = json.loads(_file().read_text())
    except (OSError, ValueError): return {}
    return j if isinstance(j, dict) else {}

def _save(d: dict) -> None:
    f = _file(); tmp = f.with_name(f.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: json.dump(d, h)
    os.replace(tmp, f)

def _expire(d: dict, now: float) -> dict:
    if d.get("state") == "waiting" and now - float(d.get("t", 0)) > EXPIRY:
        d["state"] = "expired"; core.audit("person_expired", kind=d.get("kind"), seconds=int(now - float(d.get("t", 0)))); _save(d)
    return d

def _device_label(dev_id: str):
    import clouddesk_devices as dv
    for x in dv.detect().get("devices", []):
        if x.get("id") == dev_id and x.get("class") in dv.NOTE_FR: return dv.NOTE_FR[x["class"]], dv.NOTE_AR[x["class"]]
    return None

def ask_person(kind: str, device_id: str = "") -> str:
    """Ask the person to do a step only they can do (closed kinds). Returns {state: waiting}. One at a time. The agent cannot mark it done or read anything the person does."""
    if not isinstance(kind, str) or kind not in KINDS: return "Error: unknown kind"
    if device_id and (not isinstance(device_id, str) or not ID_RE.fullmatch(device_id) or _device_label(device_id) is None): return "Error: unknown device"
    now = time.time(); d = _expire(_load(), now)
    if d.get("state") == "waiting": return "Error: a request is already waiting"
    if d.get("count", 0) >= MAX_PER_SESSION: return "Error: too many requests this session"
    if now - float(d.get("t", 0)) < MIN_GAP: return "Error: too soon, wait 30 seconds"
    _save({"state": "waiting", "kind": kind, "device": device_id, "t": now, "count": int(d.get("count", 0)) + 1})
    core.audit("person_ask", kind=kind)
    return json.dumps({"state": "waiting"})

def person_step_status() -> str:
    """Read only: waiting, done, cancelled, expired or none."""
    d = _expire(_load(), time.time()); return json.dumps({"state": d.get("state", "none") if d.get("state") in ("waiting", "done", "cancelled", "expired") else "none"})

def _finish(state: str, why: str) -> dict:
    d = _expire(_load(), time.time())
    if d.get("state") != "waiting": return {"ok": False, "state": d.get("state", "none")}
    secs = int(time.time() - float(d.get("t", 0))); d["state"] = state; _save(d); core.audit("person_" + why, kind=d.get("kind"), seconds=secs)
    return {"ok": True, "state": state}

def cancel(reason: str = "stop") -> None:
    """Called by the Stop button. Clears a waiting request, keeps the per-session counters."""
    d = _load()
    if d.get("state") == "waiting": d["state"] = "cancelled"; _save(d); core.audit("person_cancelled", kind=d.get("kind"), why=reason)

def panel_view() -> dict:
    d = _expire(_load(), time.time())
    if d.get("state") != "waiting" or d.get("kind") not in KINDS: return {"waiting": False}
    fr, ar = KINDS[d["kind"]]; lab = _device_label(d["device"]) if d.get("device") else None
    return {"waiting": True, "fr": fr, "ar": ar, "device_fr": lab[0] if lab else "", "device_ar": lab[1] if lab else "", "seconds_left": max(0, int(EXPIRY - (time.time() - float(d["t"]))))}

def person_api(payload) -> tuple[int, dict]:
    """Panel POST: exactly {op: 'done'} or {op: 'cancel'}."""
    if not isinstance(payload, dict) or set(payload) != {"op"} or payload["op"] not in ("done", "cancel"): return 400, {"ok": False, "error": "bad request"}
    return 200, _finish("done", "done") if payload["op"] == "done" else _finish("cancelled", "cancelled")
