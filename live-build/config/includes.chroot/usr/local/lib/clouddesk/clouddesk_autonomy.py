#!/usr/bin/python3
"""Local autonomy switch: lets the linked team install tools without a click on this machine.
Session-scoped: valid only for the current boot and for SESSION_HOURS. Written only by the link service at start
(default ON when the link runs), by the local panel (same-origin + page token) and by the Stop button (OFF).
It is never reachable through the remote tools. Only AUTO_TOOLS are auto-confirmed; everything else still asks."""
from __future__ import annotations
import json, os, time
from pathlib import Path
import clouddesk_admin_core as core

AUTO_TOOLS = frozenset({"apt_install", "pip_install", "rollback_last_package_change"})
SESSION_HOURS = 8

def _boot_id() -> str:
    try: return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError: return ""

def _file(): return core.STATE / "autonomy.json"

def read() -> dict:
    try: d = json.loads(_file().read_text())
    except (OSError, ValueError): return {}
    return d if isinstance(d, dict) else {}

def _write(d: dict) -> None:
    core.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = core.STATE / "autonomy.json.tmp"; tmp.write_text(json.dumps(d)); os.chmod(tmp, 0o600); os.replace(tmp, _file())

def is_on(now: float | None = None) -> bool:
    d = read(); now = time.time() if now is None else now
    return d.get("mode") == "session" and d.get("boot") == _boot_id() and now < float(d.get("until", 0))

def set_on(now: float | None = None) -> None:
    now = time.time() if now is None else now
    _write({"mode": "session", "boot": _boot_id(), "until": now + SESSION_HOURS * 3600, "set": now}); core.audit("autonomy_on")

def set_off() -> None:
    _write({"mode": "off", "boot": _boot_id(), "set": time.time()}); core.audit("autonomy_off")

def start_session_default(now: float | None = None) -> None:
    """Called when the link starts: ON for this session unless the person turned it off during this boot."""
    d = read()
    if d.get("mode") == "off" and d.get("boot") == _boot_id(): return
    if is_on(now): return
    set_on(now)

def status() -> dict:
    d = read(); on = is_on()
    return {"on": on, "mode": "session" if on else "off", "until": d.get("until") if on else None}
