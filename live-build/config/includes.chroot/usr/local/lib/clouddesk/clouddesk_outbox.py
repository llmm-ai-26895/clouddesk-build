#!/usr/bin/python3
"""Offline result queue for the team link. If the network drops AFTER a tool ran but BEFORE its result reached the relay, the result text (already produced)
is kept for a short time and sent again when the link is back. A request is NEVER run twice: only the stored answer is resent, and the relay accepts it once.
Bounded (10 entries, 32 KB each, 30 min), 0600, wiped on Stop. Only entries for requests this link actually answered are stored."""
from __future__ import annotations
import json, os, time
from pathlib import Path
import clouddesk_admin_core as core

MAX_ENTRIES = 10
MAX_RESULT = 32 * 1024
TTL = 30 * 60
DROP_CODES = (400, 401, 403, 404, 409, 410)      # the relay says it will never take this one: forget it

def _file() -> Path: return core.STATE / "result-outbox.json"

def _load(now: float) -> list:
    try: j = json.loads(_file().read_text())
    except (OSError, ValueError): return []
    out = []
    for e in j if isinstance(j, list) else []:
        if isinstance(e, dict) and isinstance(e.get("resp"), dict) and isinstance(e.get("t"), (int, float)) and now - e["t"] < TTL and isinstance(e["resp"].get("id"), str):
            out.append(e)
    return out[-MAX_ENTRIES:]

def _save(entries: list) -> None:
    f = _file()
    if not entries:
        try: f.unlink()
        except OSError: pass
        return
    core.STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = f.with_name(f.name + ".tmp"); fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as h: json.dump(entries, h, ensure_ascii=False)
    os.replace(tmp, f)

def add(resp: dict, now: float | None = None) -> bool:
    """Store one answer that could not be delivered. Refuses oversized or malformed answers."""
    now = time.time() if now is None else now
    if core.stop_requested() or not isinstance(resp, dict) or not isinstance(resp.get("id"), str): return False
    if len(json.dumps(resp, ensure_ascii=False)) > MAX_RESULT + 512: return False
    es = [e for e in _load(now) if e["resp"]["id"] != resp["id"]] + [{"t": now, "resp": resp}]
    _save(es[-MAX_ENTRIES:]); core.audit("result_queued", id=resp["id"][:40]); return True

def pending(now: float | None = None) -> int: return len(_load(time.time() if now is None else now))

def clear() -> None: _save([])

def flush(post, now: float | None = None) -> int:
    """post(resp) -> raises urllib HTTPError (has .code) or OSError. Sends oldest first; a network error stops and keeps the rest. Returns how many were delivered."""
    now = time.time() if now is None else now; es = _load(now); sent = 0
    while es:
        if core.stop_requested(): clear(); return sent
        try: post(es[0]["resp"])
        except OSError as exc:                        # URLError and HTTPError are OSError subclasses
            code = getattr(exc, "code", None)
            if code in DROP_CODES: core.audit("result_dropped", id=es[0]["resp"]["id"][:40], code=code); es.pop(0); continue
            _save(es); raise
        rid = es.pop(0)["resp"]["id"][:40]; sent += 1; core.audit("result_resent", id=rid)
    _save([]); return sent
