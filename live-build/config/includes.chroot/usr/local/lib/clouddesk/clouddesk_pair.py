#!/usr/bin/python3
"""Phone pairing (QR). The panel asks for a code through a flag file; the link asks the relay (machine-signed, like /machine/poll)
and writes pair-state.json for the panel. Codes are exactly 6 digits and live at most 300 s. No secret is ever shown or stored here."""
from __future__ import annotations
import json, os, re, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_admin_core as core
TTL_MAX = 300
def state_dir() -> Path: return core.STATE
def valid_code(c) -> bool: return isinstance(c, str) and re.fullmatch(r"[0-9]{6}", c) is not None
def clamp_ttl(v) -> int:
    try: n = int(v)
    except (TypeError, ValueError): return 0
    return max(0, min(n, TTL_MAX))
def qr_text(relay: str, machine_id: str, code: str) -> str:
    from urllib.parse import quote
    return "clouddesk://pair?r=%s&m=%s&c=%s" % (quote(relay.rstrip("/"), safe=":/"), quote(machine_id, safe=""), code)
def request(op: str) -> bool:
    if op not in ("new", "revoke"): return False
    try: state_dir().mkdir(mode=0o700, parents=True, exist_ok=True); (state_dir() / ("pair-request" if op == "new" else "pair-revoke")).touch(mode=0o600); return True
    except OSError: return False
def take(op: str) -> bool:
    f = state_dir() / ("pair-request" if op == "new" else "pair-revoke")
    try: f.unlink(); return True
    except OSError: return False
def write_state(**kw) -> None:
    state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = state_dir() / "pair-state.json.tmp"; kw["t"] = time.time()
    tmp.write_text(json.dumps(kw)); os.replace(tmp, state_dir() / "pair-state.json")
def read_state() -> dict:
    try: d = json.loads((state_dir() / "pair-state.json").read_text())
    except (OSError, ValueError): return {}
    if d.get("expires") and time.time() > float(d["expires"]): d.pop("code", None); d.pop("qr", None); d["expired"] = True
    return d
def qr_svg(text: str, px: int = 6, border: int = 2) -> str:
    import qrcode
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=border); q.add_data(text); q.make(fit=True)
    m = q.get_matrix(); n = len(m); parts = []
    for y, row in enumerate(m):
        x = 0
        while x < n:
            if row[x]:
                s = x
                while x < n and row[x]: x += 1
                parts.append("M%d %dh%dv1h-%dz" % (s, y, x - s, x - s))
            else: x += 1
    return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" shape-rendering="crispEdges"><rect width="100%%" height="100%%" fill="#fff"/><path d="%s" fill="#000"/></svg>' % (n, n, n * px, n * px, "".join(parts))
def panel_view() -> dict:
    d = read_state(); out = {k: d.get(k) for k in ("code", "expires", "expired", "error", "revoked", "t")}
    if d.get("qr"):
        try: out["svg"] = qr_svg(d["qr"])
        except Exception: pass   # QR is decorative: the typed code under it always works
    return out
