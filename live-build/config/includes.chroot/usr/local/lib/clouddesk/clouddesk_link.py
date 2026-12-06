#!/usr/bin/python3
"""CloudDesk link service: ONE outbound HTTPS long-poll connection to a relay. No inbound port.

The machine secret is created locally on first run (never shipped in the image) and stored 0600 in the
state dir (put that dir on the USB persistence partition to survive reboots). Every request from the relay
must carry an HMAC-SHA256 signature made with that secret, be fresh (<=120 s) and unseen. Only the scoped
tools in clouddesk_admin_tools run; there is no shell. Status for the on-screen page goes to link-state.json.
Stop: create the file `link-stop` in the state dir (the on-screen Stop button does this) or send SIGTERM.
"""
from __future__ import annotations
import argparse, hashlib, hmac, json, os, secrets, signal, sys, time, urllib.request, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_admin_core as core
import clouddesk_admin_tools as tools
from clouddesk_admin_core import audit

FRESH_SECONDS = 120
def state_dir() -> Path: return core.STATE

def load_identity() -> dict:
    f = state_dir() / "link.json"
    if f.exists(): return json.loads(f.read_text())
    ident = {"machine_id": "cd-" + secrets.token_hex(6), "secret": secrets.token_urlsafe(32)}
    state_dir().mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as h: h.write(json.dumps(ident))
    audit("identity_created", machine_id=ident["machine_id"]); return ident

def sign(secret: str, rid: str, ts: int, tool: str, args: dict) -> str:
    msg = f"{rid}|{ts}|{tool}|{json.dumps(args, sort_keys=True)}".encode()
    return hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()

class Verifier:
    def __init__(self, secret, clock=time.time): self.secret, self.clock, self.seen = secret, clock, set()
    def check(self, req: dict) -> str | None:
        """Return None if acceptable, else a short reason."""
        try: rid, ts, tool, args, sig = req["id"], int(req["ts"]), req["tool"], req.get("args", {}), req["sig"]
        except (KeyError, ValueError, TypeError): return "malformed"
        if not isinstance(args, dict) or not isinstance(rid, str): return "malformed"
        if not hmac.compare_digest(sig, sign(self.secret, rid, ts, tool, args)): return "bad signature"
        if abs(self.clock() - ts) > FRESH_SECONDS: return "stale"
        if rid in self.seen: return "replay"
        if tool not in tools.TOOLS: return "unknown tool"
        self.seen.add(rid); return None

class Link:
    def __init__(self, relay: str, wait: int = 20, verifier_clock=time.time):
        self.relay, self.wait, self.id = relay.rstrip("/"), wait, load_identity()
        self.v = Verifier(self.id["secret"], verifier_clock)
        self.status = {"relay": "connecting", "linked": False, "pair_code": None, "since": None, "actions": []}
        self.stop = False
    def write_status(self, **kw):
        self.status.update(kw); self.status["t"] = time.time()
        tmp = state_dir() / "link-state.json.tmp"; tmp.write_text(json.dumps(self.status)); os.replace(tmp, state_dir() / "link-state.json")
    def _http(self, method, path, body=None, timeout=40):
        data = json.dumps(body).encode() if body is not None else None
        r = urllib.request.Request(self.relay + path, data=data, method=method,
              headers={"Authorization": "Bearer " + self.id["secret"], "Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=timeout) as x: return x.status, (x.read() or b"")
    def register(self):
        code = f"{secrets.randbelow(10**6):06d}"
        self._http("POST", "/machine/register", {"machine_id": self.id["machine_id"], "pair_code": code, "secret": self.id["secret"]})
        self.write_status(relay="ok", pair_code=code, since=time.time()); audit("registered", machine_id=self.id["machine_id"])
    def handle(self, req: dict) -> dict:
        why = self.v.check(req)
        if why:
            audit("link_rejected", reason=why, id=str(req.get("id"))[:40]); return {"id": req.get("id"), "error": why}
        audit("link_request", id=req["id"], tool=req["tool"])
        try: out = tools.TOOLS[req["tool"]](**req.get("args", {}))
        except TypeError as exc: out = f"Error: bad arguments ({exc})"
        a = self.status["actions"]; a.append({"t": time.strftime("%H:%M:%S"), "tool": req["tool"]}); del a[:-5]
        self.write_status(); return {"id": req["id"], "result": out}
    def run(self, max_loops: int | None = None):
        n = 0
        while not self.stop and not (state_dir() / "link-stop").exists():
            n += 1
            if max_loops and n > max_loops: break
            try:
                if not self.status.get("pair_code"): self.register()
                code, body = self._http("GET", f"/machine/poll?id={self.id['machine_id']}&wait={self.wait}", timeout=self.wait + 15)
                self.write_status(relay="ok")
                if code == 200:
                    resp = self.handle(json.loads(body)); self._http("POST", "/machine/result", resp)
            except (urllib.error.URLError, OSError, ValueError) as exc:
                self.write_status(relay="down", error=str(exc)[:80]); time.sleep(2)
        self.write_status(relay="stopped"); audit("link_stopped")

def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("--relay", required=True); p.add_argument("--wait", type=int, default=20)
    a = p.parse_args(argv)
    if os.geteuid() == 0: print("Refusing to run as root.", file=sys.stderr); return 2
    if not a.relay.startswith("https://") and not a.relay.startswith("http://127.0.0.1"):
        print("Relay must be https:// (plain http only for 127.0.0.1 tests).", file=sys.stderr); return 2
    (state_dir() / "link-stop").unlink(missing_ok=True)
    l = Link(a.relay, a.wait); signal.signal(signal.SIGTERM, lambda *_: setattr(l, "stop", True)); audit("link_start")
    l.run(); return 0
if __name__ == "__main__": raise SystemExit(main())
