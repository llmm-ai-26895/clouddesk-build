#!/usr/bin/python3
"""One local "Mettre à jour" button: PREVIEW (apt update + simulated upgrade: how many packages, how big) then, only after a second explicit click by the
person at this keyboard, the upgrade itself. Never automatic, never reachable by a team tool or the link: it is called only by the panel agent's local actions.
Runs in a background thread (an upgrade can take minutes); the panel polls status(). apt verifies the Debian repository signatures itself."""
from __future__ import annotations
import re, threading, time
import clouddesk_admin_core as core

PREVIEW_TTL = 600
_lock = threading.Lock()
_st = {"state": "idle", "count": 0, "security": 0, "mb": 0.0, "names": [], "t": 0.0, "error": "", "exit": None}

def parse_sim(text: str) -> dict:
    inst = re.findall(r"^Inst (\S+)(.*)$", text, re.M)
    mb = 0.0; m = re.search(r"Need to get ([\d.,]+)\s*(B|kB|MB|GB)(?:/[\d.,]+\s*(?:B|kB|MB|GB))? of archives", text)
    if m: mb = float(m.group(1).replace(",", "")) * {"B": 1e-6, "kB": 1e-3, "MB": 1, "GB": 1000}[m.group(2)]
    return {"count": len(inst), "security": sum(1 for _, r in inst if "-security" in r.lower()), "mb": round(mb, 1), "names": [n for n, _ in inst][:8]}

def status() -> dict:
    with _lock:
        s = dict(_st)
    if s["state"] == "preview" and time.time() - s["t"] > PREVIEW_TTL: s["state"] = "idle"      # an old preview is not a confirmation
    return s

def _set(**kw):
    with _lock: _st.update(kw, t=time.time())

def start_preview(run=core.run, spawn=lambda f: threading.Thread(target=f, daemon=True).start()) -> dict:
    with _lock:
        if _st["state"] in ("checking", "running"): return dict(_st)
        _st.update(state="checking", error="", exit=None, t=time.time())
    def work():
        try:
            u = run(["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "update"], 300)
            if u.get("exit") != 0: _set(state="error", error="update"); core.audit("update_preview", result="error", stage="update"); return
            sim = run(["sudo", "-n", "apt-get", "-s", "upgrade"], 120)
            if sim.get("exit") != 0: _set(state="error", error="simulate"); core.audit("update_preview", result="error", stage="simulate"); return
            p = parse_sim(sim.get("stdout", "")); _set(state="preview" if p["count"] else "uptodate", **p)
            core.audit("update_preview", result="ok", count=p["count"], security=p["security"])
        except Exception: _set(state="error", error="internal")
    spawn(work); return status()

def start_upgrade(run=core.run, spawn=lambda f: threading.Thread(target=f, daemon=True).start()) -> dict:
    """Needs a fresh preview that found updates: a click without a preview does nothing."""
    with _lock:
        if _st["state"] != "preview" or time.time() - _st["t"] > PREVIEW_TTL: return {"state": "no-preview"}
        _st.update(state="running", t=time.time(), exit=None)
        n = _st["count"]
    def work():
        try:
            r = run(["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "upgrade", "-y"], 1800)
            _set(state="done" if r.get("exit") == 0 else "error", exit=r.get("exit"), error="" if r.get("exit") == 0 else "upgrade")
            core.audit("update_run", result="ok" if r.get("exit") == 0 else "error", count=n, exit=r.get("exit"))
        except Exception: _set(state="error", error="internal")
    spawn(work); return status()
