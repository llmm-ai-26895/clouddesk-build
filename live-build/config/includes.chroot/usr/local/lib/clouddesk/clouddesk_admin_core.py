#!/usr/bin/python3
"""Pure logic for the opt-in admin MCP: audit, validation, confirmation nonces, auto-revert.
No MCP SDK import, so it is unit-testable. Commands run through an injectable runner."""
from __future__ import annotations
import contextvars, hmac, json, os, pwd, re, secrets, shutil, subprocess, threading, time
from pathlib import Path
from typing import Callable

STATE = Path(os.environ.get("CLOUDDESK_STATE", Path.home() / ".config" / "clouddesk"))
MAX_OUT = 32 * 1024
CONFIRM_TTL = 300
PKG_RE = re.compile(r"[a-z0-9][a-z0-9+.\-]{0,80}")
CONN_RE = re.compile(r"[A-Za-z0-9 _.\-]{1,60}")
SERVICES = {"NetworkManager", "ssh", "cloudflared", "clouddesk-agent"}
NETWORK_ACTIONS = {"up", "down"}

SOURCE = contextvars.ContextVar('clouddesk_source', default='relay')

def _state_owner() -> "tuple[int, int, Path] | None":
    """uid/gid and home of the user whose home holds STATE (/home/<name>/...), else None. A root process that
    shares the user's STATE (netwatch, or any future root writer) must leave what it creates owned by that
    user, or the user services crash on PermissionError (boot failure found in VM acceptance, 2026-12-10)."""
    parts = STATE.parts
    if len(parts) >= 3 and parts[0] == os.sep and parts[1] == "home":
        try:
            pw = pwd.getpwnam(parts[2]); return (pw.pw_uid, pw.pw_gid, Path(os.sep, "home", parts[2]))
        except KeyError: return None
    return None

def _chown_state_tree(uid: int, gid: int, home: Path, fd: int | None) -> None:
    """Give the audit log (via its fd, never by path: O_NOFOLLOW blocks a planted symlink) and every root-owned
    directory from STATE up to /home/<name> (exclusive) to the user. lchown: a symlinked dir is never followed."""
    if fd is not None:
        try: os.fchown(fd, uid, gid)
        except OSError: pass
    for d in [STATE, *STATE.parents]:
        if home not in d.parents: break   # stop above /home/<name>
        try:
            if d.lstat().st_uid == 0: os.lchown(d, uid, gid)
        except OSError: pass

def audit(event: str, **fields) -> None:
    """Append one JSON line to the audit file and mirror it to journald when `logger` exists."""
    own = _state_owner() if os.geteuid() == 0 else None
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "source": SOURCE.get(), **fields}
    line = json.dumps(rec, ensure_ascii=False)
    logf = STATE / "admin-audit.log"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    safe_fd = None
    if own and hasattr(os, "O_NOFOLLOW"):
        try: safe_fd = os.open(logf, flags | os.O_NOFOLLOW, 0o600)
        except OSError: safe_fd = None   # a planted symlink: fall back to the plain open, but never fchown through it
    fd = safe_fd if safe_fd is not None else os.open(logf, flags, 0o600)
    if own: _chown_state_tree(own[0], own[1], own[2], safe_fd)
    with os.fdopen(fd, "a", encoding="utf-8") as f: f.write(line + "\n")
    if shutil.which("logger"):
        try: subprocess.run(["logger", "-t", "clouddesk-admin", line], timeout=2, check=False)
        except (OSError, subprocess.TimeoutExpired): pass

STOP = threading.Event()   # set by the link on SIGTERM or the Stop button; also true while STATE/link-stop exists
def stop_requested() -> bool: return STOP.is_set() or (STATE / "link-stop").exists()
CANCEL_GEN = 0   # bumped by cancel_running(): every command that started before the bump is ended (the link stays up, later commands run normally)
_CANCEL_LOCK = threading.Lock()
def cancel_running() -> int:
    global CANCEL_GEN
    with _CANCEL_LOCK: CANCEL_GEN += 1; return CANCEL_GEN
_NO_KILL = ("apt-get", "dpkg", "apt", "pip")   # never killed mid-run: an interrupted dpkg can leave the system half-installed

def run(argv: list[str], timeout: int = 120, env: dict | None = None, cwd: str | None = None, protect: bool = False) -> dict:
    """Run one command in its own process group. Stop ends it (SIGTERM, then SIGKILL after 3 s), except apt/dpkg/pip installs which finish cleanly."""
    base = [os.path.basename(a) for a in argv[:5]]
    protected = protect or any(n in _NO_KILL for n in base)
    try:
        pr = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=True, start_new_session=True, env=env, cwd=cwd)
    except OSError as exc:
        res = {"exit": None, "error": str(exc)}; audit("exec", argv=argv, exit=None, error=res["error"]); return res
    import signal as _sg
    t0 = time.time(); res = None; gen0 = CANCEL_GEN
    while True:
        try: out, err = pr.communicate(timeout=0.2); res = {"exit": pr.returncode, "stdout": (out or "")[-MAX_OUT:], "stderr": (err or "")[-MAX_OUT:]}; break
        except subprocess.TimeoutExpired: pass
        cancelled = CANCEL_GEN != gen0
        if time.time() - t0 > timeout or ((stop_requested() or cancelled) and not protected):
            why = f"timeout after {timeout}s" if time.time() - t0 > timeout else ("cancelled" if cancelled and not stop_requested() else "stopped")
            try: os.killpg(pr.pid, _sg.SIGTERM)
            except OSError: pass
            try: pr.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                try: os.killpg(pr.pid, _sg.SIGKILL)
                except OSError: pass
                try: pr.communicate(timeout=3)
                except subprocess.TimeoutExpired: pass
            res = {"exit": None, "error": why}; break
    audit("exec", argv=argv, exit=res.get("exit"), error=res.get("error"))
    return res

ACTIVITY_MAX = 200
def activity_add(tool: str, what: str, ok: bool, src: str | None = None) -> None:
    """One line per team action for the on-screen list. Tool names and package names only, never arguments with content."""
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    f = STATE / "activity.jsonl"
    rec = {"t": time.strftime("%H:%M:%S"), "tool": str(tool)[:40], "what": str(what)[:160], "ok": bool(ok), "src": src or SOURCE.get()}
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else []
    lines.append(json.dumps(rec, ensure_ascii=False)); tmp = STATE / "activity.jsonl.tmp"
    tmp.write_text("\n".join(lines[-ACTIVITY_MAX:]) + "\n", encoding="utf-8"); os.chmod(tmp, 0o600); os.replace(tmp, f)

def activity_list(n: int = 20) -> list[dict]:
    f = STATE / "activity.jsonl"
    if not f.exists(): return []
    out = []
    for l in f.read_text(encoding="utf-8").splitlines()[-max(1, min(n, ACTIVITY_MAX)):]:
        try: out.append(json.loads(l))
        except ValueError: pass
    return out

APT_DENY = re.compile(r"(linux-image.*|linux-headers.*|linux-libc-dev|grub.*|shim.*|systemd.*|libc6.*|dpkg|apt|apt-.*|sudo|policykit-1|polkitd|pkexec|openssh-server|network-manager.*|wpasupplicant|lightdm.*|live-boot.*|live-config.*|initramfs-tools.*|firmware-.*|udev|dbus|xserver-xorg-core|cloudflared|clouddesk.*)")
MAX_INSTALL_MB = 1536
MIN_FREE_MB = 300
PIP_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,60}(==[0-9][A-Za-z0-9.!+_-]{0,30})?")

def denied_packages(names) -> list[str]:
    return sorted({n for n in names if APT_DENY.fullmatch(n)})

def parse_apt_sim(text: str) -> dict:
    """Read `apt-get -s install` output: packages to add/upgrade, packages to remove, extra disk in MB."""
    inst = re.findall(r"^Inst (\S+)", text, re.M); remv = re.findall(r"^Remv (\S+)", text, re.M)
    mb = 0.0
    m = re.search(r"After this operation, ([\d.,]+)\s*(B|kB|MB|GB) of additional disk space will be used", text)
    if m:
        v = float(m.group(1).replace(",", "")); mb = v * {"B": 1e-6, "kB": 1e-3, "MB": 1, "GB": 1000}[m.group(2)]
    return {"inst": inst, "remv": remv, "mb": mb}

def validate_pip(names) -> list[str]:
    if not isinstance(names, list) or not names or len(names) > 20 or not all(isinstance(n, str) and PIP_RE.fullmatch(n) for n in names):
        raise ValueError("invalid Python package names (name or name==version only)")
    return list(names)

def validate_packages(names) -> list[str]:
    if not isinstance(names, list) or not names or len(names) > 20 or not all(isinstance(n, str) and PKG_RE.fullmatch(n) for n in names):
        raise ValueError("invalid package names")
    return list(names)

class Confirmations:
    """Two-step gate for risky actions: the first call returns a preview and a one-time id; only a
    second call carrying that id (and the same action+args) executes. The human decision itself
    stays in the Pally chat; this class only stops accidental one-shot execution."""
    def __init__(self, ttl: int = CONFIRM_TTL, clock: Callable[[], float] = time.time):
        self.ttl, self.clock, self._p, self._lock = ttl, clock, {}, threading.Lock()
    def request(self, action: str, args: dict, preview: str) -> dict:
        cid = secrets.token_urlsafe(12)
        with self._lock: self._p[cid] = (action, json.dumps(args, sort_keys=True), self.clock() + self.ttl)
        audit("confirm_requested", action=action, args=args)
        return {"needs_confirmation": True, "confirmation_id": cid, "preview": preview, "expires_in_s": self.ttl}
    def consume(self, cid: str, action: str, args: dict) -> bool:
        with self._lock:
            item = self._p.pop(cid, None)
        ok = bool(item) and item[0] == action and hmac.compare_digest(item[1], json.dumps(args, sort_keys=True)) and self.clock() <= item[2]
        audit("confirm_used" if ok else "confirm_rejected", action=action)
        return ok

class AutoRevert:
    """Run `revert()` after `seconds` unless `confirm_health()` is called first."""
    def __init__(self): self._t = None; self._lock = threading.Lock(); self.reverted = False
    def arm(self, seconds: int, revert: Callable[[], None]) -> None:
        with self._lock:
            if self._t: self._t.cancel()
            self.reverted = False
            def fire(): self.reverted = True; audit("auto_revert_fired"); revert()
            self._t = threading.Timer(seconds, fire); self._t.daemon = True; self._t.start()
        audit("auto_revert_armed", seconds=seconds)
    def confirm_health(self) -> bool:
        with self._lock:
            if self._t and self._t.is_alive(): self._t.cancel(); audit("auto_revert_cancelled"); return True
        return False

def package_journal_add(entry: dict) -> None:
    f = STATE / "package-journal.json"
    j = json.loads(f.read_text()) if f.exists() else []
    j.append(entry); f.write_text(json.dumps(j)); os.chmod(f, 0o600)

def package_journal_pop() -> dict | None:
    f = STATE / "package-journal.json"
    j = json.loads(f.read_text()) if f.exists() else []
    if not j: return None
    last = j.pop(); f.write_text(json.dumps(j)); return last
