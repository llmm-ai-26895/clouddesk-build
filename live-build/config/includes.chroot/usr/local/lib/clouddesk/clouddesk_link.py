#!/usr/bin/python3
"""CloudDesk link service: ONE outbound HTTPS long-poll connection to a relay. No inbound port.

The machine secret is created locally on first run (never shipped in the image) and stored 0600 in the
state dir (put that dir on the USB persistence partition to survive reboots). Every request from the relay
must carry an HMAC-SHA256 signature made with that secret, be fresh (<=120 s) and unseen. Only the scoped
tools in clouddesk_admin_tools run; there is no shell. Status for the on-screen page goes to link-state.json.
Stop: create the file `link-stop` in the state dir (the on-screen Stop button does this) or send SIGTERM.
"""
from __future__ import annotations
import argparse, base64, hashlib, hmac, http.client, io, json, os, random, secrets, signal, sys, threading, time, urllib.parse, urllib.request, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_admin_core as core
import clouddesk_admin_tools as tools
import clouddesk_autonomy as autonomy
import clouddesk_outbox as outbox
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

def canonical_args(args: dict) -> str:
    """Canonical compact JSON: sorted keys, separators ',' and ':', non-ASCII kept as UTF-8."""
    return json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

def message(rid: str, ts: int, tool: str, args: dict) -> bytes:
    return f"{rid}|{ts}|{tool}|{canonical_args(args)}".encode("utf-8")

def load_pubkey(b64: str):
    """Pinned relay public key: base64 of the raw 32-byte Ed25519 key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    raw = base64.b64decode(b64.strip(), validate=True)
    if len(raw) != 32: raise ValueError("Ed25519 public key must be 32 bytes")
    return Ed25519PublicKey.from_public_bytes(raw)

def sig_ok(pub, sig_b64: str, msg: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    try: pub.verify(base64.b64decode(sig_b64, validate=True), msg); return True
    except (InvalidSignature, ValueError, TypeError): return False

class Verifier:
    def __init__(self, pubkey, clock=time.time, is_paired=lambda: True): self.pub, self.clock, self.seen, self.is_paired = pubkey, clock, set(), is_paired
    def check(self, req: dict) -> str | None:
        """Return None if acceptable, else a short reason."""
        if not self.is_paired(): return "not paired"   # belt and braces: the relay already refuses to send commands before pairing
        try: rid, ts, tool, args, sig = req["id"], int(req["ts"]), req["tool"], req.get("args", {}), req["sig"]
        except (KeyError, ValueError, TypeError): return "malformed"
        if not isinstance(args, dict) or not isinstance(rid, str): return "malformed"
        if not sig_ok(self.pub, sig, message(rid, ts, tool, args)): return "bad signature"
        if abs(self.clock() - ts) > FRESH_SECONDS: return "stale"
        if rid in self.seen: return "replay"
        if tool in tools.LOCAL_ONLY: return "unavailable: ask the person to press Mettre à jour on the computer"
        if tool not in tools.TOOLS and tool != "chat": return "unknown tool"
        self.seen.add(rid); return None

def backoff_delay(fails: int, cap: float = 60.0) -> float:
    """2 s growing to `cap` with jitter. The cap is 15 s once the relay has answered in this run (a short blip must not cost a minute), 60 s before that."""
    return min(cap, 2.0 * (2 ** min(max(fails, 1) - 1, 5))) + random.uniform(0, 1.5)

class _Conn:
    """One persistent HTTP(S) connection to the relay (keep-alive): no new TLS handshake for every poll/result on slow links.
    A reused connection that the server already closed is reopened and the request sent once more (the relay treats result posts as idempotent
    by id and a poll as a fresh ask). Timeouts are NOT retried. Errors keep the urllib types the Link already handles (HTTPError with .code, URLError/OSError)."""
    def __init__(self, base: str):
        u = urllib.parse.urlsplit(base); self.https = u.scheme == "https"; self.host = u.hostname or ""; self.port = u.port or (443 if self.https else 80)
        self.prefix = u.path.rstrip("/"); self.base = base.rstrip("/"); self.c = None
    def close(self):
        c, self.c = self.c, None
        if c is not None:
            try: c.close()
            except OSError: pass
    def request(self, method: str, path: str, data, headers: dict, timeout: float):
        for attempt in (0, 1):
            reused = self.c is not None
            if self.c is None: self.c = (http.client.HTTPSConnection if self.https else http.client.HTTPConnection)(self.host, self.port, timeout=timeout)
            try:
                self.c.timeout = timeout
                if self.c.sock is not None: self.c.sock.settimeout(timeout)
                self.c.request(method, self.prefix + path, body=data, headers=headers)
                r = self.c.getresponse(); body = r.read(); status = r.status
                if r.will_close: self.close()
            except TimeoutError: self.close(); raise
            except (http.client.HTTPException, OSError) as exc:
                self.close()
                if attempt == 0 and reused: continue
                if isinstance(exc, OSError): raise
                raise urllib.error.URLError(exc)
            if status >= 300: raise urllib.error.HTTPError(self.base + path, status, r.reason, r.msg, io.BytesIO(body))
            return status, body

class NeedCode(Exception):
    """The relay wants a fresh activation code (none sent, or it was wrong or expired). Nothing is retried until the owner enters a new one."""

class Link:
    seen_ok = False   # set once the relay has answered in this run
    def __init__(self, relay: str, pubkey_b64: str, wait: int = 20, verifier_clock=time.time):
        self.relay, self.wait, self.id = relay.rstrip("/"), wait, load_identity()
        self.paired = False; self.fresh = False; self.v = Verifier(load_pubkey(pubkey_b64), verifier_clock, lambda: self.paired)
        self.status = {"relay": "connecting", "linked": False, "pair_code": None, "registered": False, "pending_until": None, "since": None, "actions": []}
        self.stop = False; self.conn = _Conn(self.relay); self.action_lock = threading.Lock()
    def write_status(self, **kw):
        self.status.update(kw); self.status["t"] = time.time()
        tmp = state_dir() / "link-state.json.tmp"; tmp.write_text(json.dumps(self.status)); os.replace(tmp, state_dir() / "link-state.json")
    def _http(self, method, path, body=None, timeout=40):
        data = json.dumps(body).encode() if body is not None else None
        out = self.conn.request(method, path, data,
              {"Authorization": "Bearer " + self.id["secret"], "Content-Type": "application/json", "User-Agent": "clouddesk-link/1.0"}, timeout)   # Cloudflare answers 403 to the default Python-urllib UA
        self.seen_ok = True; return out
    def _code(self) -> str:
        try: c = (state_dir() / "activation-code").read_text().strip()
        except OSError: return ""
        return c if len(c) == 8 and c.isascii() and c.isdigit() else ""
    def register(self):
        """Send the one-shot 8-digit code from the activation-code file (empty when there is none: an already paired computer reconnects without one).
        The file is deleted after ANY answer from the relay: a code is never sent twice. The computer then waits as 'pending' (30 min on the relay) for the owner's yes on WhatsApp."""
        code, f = self._code(), state_dir() / "activation-code"
        try: _, body = self._http("POST", "/machine/register", {"machine_id": self.id["machine_id"], "pair_code": code, "secret": self.id["secret"]})
        except urllib.error.HTTPError as exc:
            try: why = str(json.loads(exc.read() or b"{}").get("error", ""))
            except (ValueError, OSError): why = ""
            if exc.code in (400, 403, 410) and why in ("code needed", "code not valid"):
                f.unlink(missing_ok=True)
                if why == "code needed":   # already known and waiting (the link restarted while pending)? ask the relay before asking for a new code
                    try:
                        self.check_paired()
                        if self.paired or self.status.get("pending_until"): self.write_status(relay="ok", registered=True, since=time.time()); return
                    except urllib.error.HTTPError: pass
                self.write_status(relay="needcode", registered=False); audit("code_needed", why=why); raise NeedCode(why)
            if exc.code == 403: raise ValueError("revoked") from None   # the relay refuses a revoked identity at register: same screen as 410 after a reboot
            raise
        f.unlink(missing_ok=True)
        try: rj = json.loads(body or b"{}")
        except ValueError: rj = {}
        already = bool(rj.get("paired"))
        self.write_status(relay="ok", registered=True, since=time.time(), pending_until=(float(rj["pending_until"]) / 1000.0 if rj.get("pending_until") else None)); audit("registered", machine_id=self.id["machine_id"])
        if already: self.set_paired(fresh=False, grant_until=(float(rj["grant_until"]) / 1000.0 if rj.get("grant_until") else None))
    def set_paired(self, fresh: bool, grant_until):
        """The relay confirmed the pairing tap. Only now may commands run and the install window start."""
        if self.paired: return
        self.paired, self.fresh = True, fresh
        autonomy.start_session_default(fresh=fresh, grant_until=grant_until)
        self.write_status(linked=True); audit("paired", fresh=fresh)
    def check_paired(self):
        code, body = self._http("GET", f"/machine/state?id={self.id['machine_id']}", timeout=15)
        d = json.loads(body or b"{}")
        if d.get("revoked"): raise ValueError("revoked")
        if d.get("pending"): self.write_status(pending_until=float(d.get("pending_until") or 0) / 1000.0 or None)
        if d.get("paired"): self.set_paired(fresh=True, grant_until=(float(d["grant_until"]) / 1000.0 if d.get("grant_until") else None))
    def handle(self, req: dict) -> dict:
        why = self.v.check(req)
        if why:
            audit("link_rejected", reason=why, id=str(req.get("id"))[:40]); return {"id": req.get("id"), "error": why}
        if req["tool"] == "chat":
            with open(state_dir() / "chat-inbox.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.time(), "text": str(req.get("args", {}).get("text", ""))[:2000]}, ensure_ascii=False) + "\n")
            audit("chat_in", id=req["id"]); return {"id": req["id"], "result": "ok"}
        if core.stop_requested(): audit("link_rejected", reason="stopped", id=str(req.get("id"))[:40]); return {"id": req.get("id"), "error": "stopped"}
        if (state_dir() / "link-pause").exists(): audit("link_rejected", reason="paused", id=str(req.get("id"))[:40]); return {"id": req.get("id"), "error": "paused"}   # the person at the keyboard paused the AI: chat still flows, no new action runs
        audit("link_request", id=req["id"], tool=req["tool"])
        with self.action_lock:   # one action at a time: two tools never touch the desktop together
            self.write_status(running=req["tool"])
            try: out = self.call_tool(req["tool"], req.get("args", {}))
            finally: self.write_status(running=None)
        a = self.status["actions"]; a.append({"t": time.strftime("%H:%M:%S"), "tool": req["tool"]}); del a[:-5]
        self.write_status(); return {"id": req["id"], "result": out}
    def call_tool(self, name: str, args: dict) -> str:
        """Run one scoped tool. While the local Autonomie switch is on, only AUTO_TOOLS get their confirmation step repeated for them."""
        if name in tools.LOCAL_ONLY: return "Error: unavailable remotely, ask the person to press Mettre à jour on the computer"
        fn = tools.TOOLS[name]
        try: out = fn(**args)
        except TypeError as exc: return f"Error: bad arguments ({exc})"
        except Exception as exc:   # a tool that raises (a file error, a bad path) must answer with an error: an uncaught OSError here would be taken for a network failure and the result would never be sent
            audit("tool_error", tool=name, error=type(exc).__name__); return f"Error: tool failed ({type(exc).__name__})"
        if name in autonomy.AUTO_TOOLS and autonomy.is_on():
            try: j = json.loads(out)
            except (ValueError, TypeError): j = None
            if isinstance(j, dict) and j.get("needs_confirmation") and j.get("confirmation_id"):
                audit("auto_confirm", tool=name)
                try: out = fn(**args, confirmation_id=j["confirmation_id"])
                except TypeError as exc: out = f"Error: bad arguments ({exc})"
        elif name not in autonomy.AUTO_TOOLS:
            core.activity_add(name, "", not str(out).startswith("Error"))
        return out
    def flush_outbox(self):
        f = state_dir() / "chat-outbox.jsonl"; sent = state_dir() / "chat-outbox.sent"
        if not f.exists(): return
        lines = f.read_text(encoding="utf-8").splitlines(); done = int(sent.read_text() or 0) if sent.exists() else 0
        for line in lines[done:]:
            self._http("POST", "/machine/chat", {"machine_id": self.id["machine_id"], "text": json.loads(line)["text"]}); done += 1
            sent.write_text(str(done)); audit("chat_out")
    def run(self, max_loops: int | None = None):
        n = 0; fails = 0
        # (start-before-pairing was inert; the install window now starts only when the relay confirms the pairing)
        while not self.stop and not (state_dir() / "link-stop").exists():
            n += 1
            if max_loops and n > max_loops: break
            try:
                if not self.status.get("registered"):
                    if self.status.get("relay") == "needcode" and not self._code(): time.sleep(2); continue   # wait for a new code on this computer, no relay traffic
                    self.register()
                if not self.paired:
                    self.check_paired(); self.write_status(relay="ok")
                    if not self.paired: time.sleep(3); continue
                if outbox.pending(): outbox.flush(lambda r: self._http("POST", "/machine/result", r)); self.write_status(queued=0)
                code, body = self._http("GET", f"/machine/poll?id={self.id['machine_id']}&wait={self.wait}", timeout=self.wait + 15)
                fails = 0; self.write_status(relay="ok"); self.flush_outbox()
                if code == 200:
                    resp = self.handle(json.loads(body))
                    try: self._http("POST", "/machine/result", resp)
                    except OSError as exc:
                        if getattr(exc, "code", None) not in outbox.DROP_CODES: outbox.add(resp); self.write_status(queued=outbox.pending())
                        raise
            except NeedCode: continue
            except (urllib.error.URLError, OSError, ValueError) as exc:
                if getattr(exc, "code", None) == 410 or str(exc) == "revoked":   # the owner revoked this computer: say so, ask rarely, never hammer the relay
                    if self.status.get("relay") != "revoked": audit("link_revoked")
                    self.write_status(relay="revoked", linked=False); time.sleep(60 + random.uniform(0, 5)); continue
                fails += 1; self.write_status(relay="down", error=str(exc)[:80])
                time.sleep(backoff_delay(fails, 15.0 if self.seen_ok else 60.0))   # 2 s growing to 15 s (60 s before the relay ever answered), with jitter; any success resets it
        outbox.clear(); self.write_status(relay="stopped", queued=0); audit("link_stopped")

def main(argv=None) -> int:
    p = argparse.ArgumentParser(); p.add_argument("--relay", required=True); p.add_argument("--pubkey", required=True, help="base64 raw Ed25519 public key of the relay (pinned)"); p.add_argument("--wait", type=int, default=20)
    a = p.parse_args(argv)
    if os.geteuid() == 0: print("Refusing to run as root.", file=sys.stderr); return 2
    if not a.relay.startswith("https://") and not a.relay.startswith("http://127.0.0.1"):
        print("Relay must be https:// (plain http only for 127.0.0.1 tests).", file=sys.stderr); return 2
    (state_dir() / "link-stop").unlink(missing_ok=True)
    l = Link(a.relay, a.pubkey, a.wait); signal.signal(signal.SIGTERM, lambda *_: (setattr(l, "stop", True), core.STOP.set())); audit("link_start")
    l.run(); return 0
if __name__ == "__main__": raise SystemExit(main())
