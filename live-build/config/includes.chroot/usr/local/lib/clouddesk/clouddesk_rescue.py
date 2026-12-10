"""CloudDesk rescue poller: a tiny outbound-only fallback for when the main link breaks.

Closed verb set, enforced here AND server-side: status, restart-link, wake, re-register.
No shell, no file ops, no package ops, no config writes. Red Stop is absolute: with Stop
active the poller executes nothing except status; no verb clears Stop, ever. Autonomie is
never re-enabled by a rescue verb (wake only pops a notification). restart-link touches
ONLY clouddesk-link.service. Its secret (rescue.json, 0600) is generated on-device and is NOT
the main link's credential; the poller answers under the LINK machine id after a one-time
announce (POST /machine/rescue/key, Bearer = link secret) - https only, no redirects, and only
to the relay host the signed directory pins. A stolen main-link token alone cannot drive polls:
they HMAC with the rescue secret, which never leaves this machine except in that one POST body.
Independent of relay.conf: when it is lost the poller may only report status and re-run
autoactivate. State split: this service runs as root with its own STATE (CLOUDDESK_RESCUE_STATE /
/var/lib/clouddesk-rescue); the user's dir (CLOUDDESK_USER_STATE, default /home/user/.config/clouddesk)
is read-only here - Stop, relay.conf, autonomy - and nothing the rescue writes may land in it.
Test hook: CLOUDDESK_RESCUE_DRYRUN=1 prints instead of systemctl/notify."""
import json, os, re, secrets, subprocess, time, urllib.request, urllib.error, urllib.parse
from pathlib import Path
import clouddesk_admin_core as core
import clouddesk_directory as D

VERBS = ("status", "restart-link", "wake", "re-register")
STATE = Path(os.environ.get("CLOUDDESK_RESCUE_STATE", os.environ.get("CLOUDDESK_STATE", str(Path.home() / ".config" / "clouddesk"))))
USER_STATE = Path(os.environ.get("CLOUDDESK_USER_STATE", "/home/user/.config/clouddesk"))   # the link's dir, owned by the live user: root rescue READS Stop/relay.conf/autonomy here, never writes
USER_STOP = USER_STATE / "link-stop"
DRY = os.environ.get("CLOUDDESK_RESCUE_DRYRUN") == "1"
POLL_SEC = int(os.environ.get("CLOUDDESK_RESCUE_POLL", "60"))
RESTART_BUDGET, RESTART_WIN = 3, 600      # max 3 link restarts per 10 min (client side; server rate-limits too)
WAKE_WIN = 600                            # wake at most once per 10 min, client side
REREG_TTL = 300                           # a re-register order lives 5 minutes, single use
ANNOUNCE_BUDGET, ANNOUNCE_WIN = 3, 3600   # key announce: a few tries per hour (failed announces back off)
SKEW_TTL = 600                            # re-check the clock against the directory's Date header at most every 10 min
_SKEW = {"at": 0.0, "offset": 0.0}

def _relay_now() -> float:
    """Local time corrected by the pinned directory's Date header (TLS-authenticated, no machine info
    sent). The relay's +/-300 s window on X-Rescue-Ts and on re-register order TTLs cannot be tripped
    by guest clock drift (seen live: ~4 min drift returning after an NTP sync). Falls back to local
    time when the check fails - a dead network breaks the relay path anyway."""
    now = _now()
    if now - _SKEW["at"] < SKEW_TTL: return now + _SKEW["offset"]
    try:
        url, _, _ = D.load_config("/etc/clouddesk")
        st = D.server_time(url, timeout=5)
        _SKEW.update(at=now, offset=st - now); return st
    except Exception:
        _SKEW["at"] = now   # don't hammer on failure; keep the last known offset
        return now + _SKEW["offset"]

def _f(name): return STATE / ("rescue-" + name)
def _now(): return time.time()
def _stopped() -> bool:
    """Red Stop is absolute. The person's Stop file lives in the USER state dir; core.stop_requested() only
    covers this module's own STATE, so both are checked."""
    return core.stop_requested() or USER_STOP.exists()

def credential() -> dict:
    """Own rescue secret file, 0600, created on-device; never the main link's link.json. The
    machine id the poller answers under is the LINK's (see maybe_announce); rescue.json holds
    only the rescue secret plus which link id it was announced for."""
    f = STATE / "rescue.json"
    if f.exists():
        try:
            c = json.loads(f.read_text())
            if isinstance(c, dict) and isinstance(c.get("secret"), str) and c["secret"]: return c
        except (OSError, ValueError): pass
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    c = {"secret": secrets.token_urlsafe(32)}   # 43 chars, on-device, root-owned 0600, /var/lib/clouddesk-rescue only
    fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as h: h.write(json.dumps(c))
    core.audit("rescue_credential_created"); return c

def _save_credential(c: dict) -> None:
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(STATE / "rescue.json", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: h.write(json.dumps(c))

def _link_credential() -> dict | None:
    """Read-only look at the LINK's link.json (machine_id + secret). None until the link has
    registered. The secret is held in memory only: never logged, audited, argv'd, or written."""
    try:
        d = json.loads((USER_STATE / "link.json").read_text())
        mid, sec = str(d.get("machine_id", "")), str(d.get("secret", ""))
        if re.fullmatch(r"cd-[0-9a-f]{12}", mid) and 32 <= len(sec) <= 128:
            return {"machine_id": mid, "secret": sec}
    except (OSError, ValueError): pass
    return None

def relay_url() -> str:
    """Same search order as clouddesk-link; empty when no relay is configured anywhere."""
    med = os.environ.get("CLOUDDESK_MEDIUM_DIR", "/run/live/medium")
    for f in (os.path.join(med, "clouddesk-relay.conf"), "/etc/clouddesk/relay.conf", str(USER_STATE / "relay.conf")):   # autoactivate writes relay.conf in the USER dir, not the root rescue state (read-only here)
        try:
            for line in Path(f).read_text().splitlines():
                line = line.strip()
                if line and not line.startswith("#"): return line
        except OSError: pass
    return ""

def _budget_file(): return _f("budget.json")
def _budgets() -> dict:
    try: return json.loads(_budget_file().read_text())
    except (OSError, ValueError): return {}
def _take_budget(key: str, n: int, win: int) -> bool:
    now = _now(); b = _budgets(); lst = [t for t in b.get(key, []) if now - t < win]
    if len(lst) >= n: b[key] = lst; _save_budgets(b); return False
    lst.append(now); b[key] = lst; _save_budgets(b); return True
def _save_budgets(b):
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(_budget_file(), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: h.write(json.dumps(b))

def _systemctl(*args):
    if DRY: print("systemctl", *args); return True
    try: return subprocess.run(["systemctl", *args], capture_output=True, timeout=30, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired): return False

def link_status() -> str:
    if DRY: return "dry"
    try:
        r = subprocess.run(["systemctl", "is-active", "clouddesk-link.service"], capture_output=True, text=True, timeout=15, stdin=subprocess.DEVNULL)
        return (r.stdout or "").strip() or "unknown"
    except (OSError, subprocess.TimeoutExpired): return "unknown"

def _user_autonomy() -> str:
    """Read-only look at the USER's autonomy file (the module's own is_on() reads core.STATE, which is the
    root rescue dir here)."""
    try:
        d = json.loads((USER_STATE / "autonomy.json").read_text())
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        return str(bool(d.get("mode") == "session" and d.get("boot") == boot and time.time() < float(d.get("until", 0))))
    except (OSError, ValueError, TypeError): return "unknown"

def do_status() -> str:
    return "link=%s stop=%s autonomy=%s" % (link_status(), _stopped(), _user_autonomy())

def do_restart_link() -> str:
    if not _take_budget("restart-link", RESTART_BUDGET, RESTART_WIN):
        core.audit("rescue_restart_rate_limited"); return "rate-limited"
    ok = _systemctl("reset-failed", "clouddesk-link.service") or True
    ok = _systemctl("restart", "clouddesk-link.service")
    core.audit("rescue_restart_link", ok=ok); return "restarted" if ok else "failed"

def do_wake() -> str:
    if not _take_budget("wake", 1, WAKE_WIN):
        core.audit("rescue_wake_rate_limited"); return "rate-limited"
    if DRY: print("notify-send wake"); ok = True
    else:
        env = dict(os.environ, DISPLAY=":0", DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/1000/bus")
        try: ok = subprocess.run(["sudo", "-u", "user", "notify-send", "-u", "normal", "-t", "8000", "CloudDesk", "L'equipe essaie de joindre l'ordinateur / الفريق يحاول الاتصال بالحاسوب"], env=env, capture_output=True, timeout=10, stdin=subprocess.DEVNULL).returncode == 0
        except (OSError, subprocess.TimeoutExpired): ok = False
    core.audit("rescue_wake", ok=ok); return "shown" if ok else "failed"

def do_reregister(order: dict, relay_pubkey_b64: str) -> str:
    """Only a fresh, relay-signed, machine-bound, single-use order within its 5-min TTL runs."""
    import base64
    from clouddesk_link import load_pubkey, sig_ok, canonical_args
    if not isinstance(order, dict): return "bad-order"
    link = _link_credential()   # the relay queues verbs under the LINK machine id
    if not link or order.get("machine_id") != link["machine_id"]:
        core.audit("rescue_reregister_rejected", reason="machine"); return "not-this-machine"
    try: exp = int(order.get("exp", 0)); iat = int(order.get("iat", 0))
    except (TypeError, ValueError): return "bad-order"
    now = _relay_now()   # order TTL is relay-clock business: a drifted guest clock must not reject a fresh order
    if not (now <= exp and 0 < exp - iat <= REREG_TTL):
        core.audit("rescue_reregister_rejected", reason="ttl"); return "expired"
    nonce = str(order.get("nonce", ""))
    if not nonce: return "bad-order"
    used = _f("reregister-nonces"); seen = set()
    try: seen = set(used.read_text().split())
    except OSError: pass
    if nonce in seen:
        core.audit("rescue_reregister_rejected", reason="replay"); return "already-used"
    if not relay_pubkey_b64:
        core.audit("rescue_reregister_rejected", reason="no-key"); return "no-key"
    msg = canonical_args({"verb": "re-register", "machine_id": order["machine_id"], "exp": exp, "iat": iat, "nonce": nonce}).encode()
    try: pub = load_pubkey(relay_pubkey_b64)
    except ValueError: return "no-key"
    if not sig_ok(pub, str(order.get("sig", "")), msg):
        core.audit("rescue_reregister_rejected", reason="sig"); return "bad-signature"
    # Stop is absolute even here: a re-register never clears Stop; with Stop active it does not run.
    if _stopped():
        core.audit("rescue_reregister_rejected", reason="stopped"); return "stopped"
    ok = _systemctl("restart", "clouddesk-autoactivate.service")
    if ok:
        fd = os.open(used, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "w") as h: h.write(nonce + "\n")
    core.audit("rescue_reregister", ok=ok); return "re-registering" if ok else "failed"

def execute(verb: str, order: dict | None, relay_pubkey_b64: str, stopped: bool | None = None) -> str:
    """One rescue verb under the closed allowlist and the absolute Stop gate. Returns a status string only."""
    if verb not in VERBS:
        core.audit("rescue_rejected", verb=str(verb)[:40]); return "unknown-verb"
    stopped = _stopped() if stopped is None else stopped
    if stopped and verb != "status":
        core.audit("rescue_rejected", verb=verb, reason="stopped"); return "stopped"
    if verb == "status": return do_status()
    if verb == "restart-link": return do_restart_link()
    if verb == "wake": return do_wake()
    return do_reregister(order or {}, relay_pubkey_b64)

def _req(method: str, url: str, body: dict | None, cred: dict, timeout: float = 30) -> tuple[int, dict]:
    import hashlib, hmac as hm
    ts = str(int(_relay_now())); data = json.dumps(body).encode() if body is not None else b""
    pu = urllib.parse.urlsplit(url); target = pu.path + ("?" + pu.query if pu.query else "")
    sig = hm.new(cred["secret"].encode(), ("%s|%s|%s|" % (ts, cred["machine_id"], target)).encode() + data, hashlib.sha256).hexdigest()
    r = urllib.request.Request(url, data=data or None, method=method, headers={"Content-Type": "application/json", "X-Machine-Id": cred["machine_id"], "X-Rescue-Ts": ts, "X-Rescue-Sig": sig, "User-Agent": "clouddesk-rescue/1.0"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp: return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as e: return e.code, {}
    except (OSError, ValueError): return 0, {}

def _pinned_relay_host() -> str:
    """Hostname of the relay per the SIGNED directory (root-pinned, verified). Empty when it cannot be
    verified - in which case NO Bearer may leave this machine. The directory seq file lives in our own
    STATE (D.resolve writes it), never in the user dir."""
    try:
        d = D.resolve(STATE, "/etc/clouddesk")
        return urllib.parse.urlsplit(str(d.get("relay_url", ""))).hostname or ""
    except Exception:
        return ""

def maybe_announce(base: str, link: dict, cred: dict) -> None:
    """One-time binding of the rescue secret to the LINK machine id on the relay (POST /machine/rescue/key,
    Bearer = link secret). The Bearer leaves this machine only over https, never following a redirect, and
    only to the host the signed directory pins - relay.conf is user-writable, so its value alone is not
    enough. Once per fresh state dir; failed announces retry on a budget, never in a loop."""
    if cred.get("announced_for") == link["machine_id"]: return
    p = urllib.parse.urlsplit(base)
    try: port = p.port
    except ValueError: port = -1
    if p.scheme != "https" or p.username is not None or p.fragment or port not in (None, 443):
        core.audit("rescue_announce_unpinned"); return   # a Bearer never leaves over cleartext or an odd port
    host = p.hostname or ""
    if not host or host != _pinned_relay_host():
        core.audit("rescue_announce_unpinned"); return
    if not _take_budget("announce", ANNOUNCE_BUDGET, ANNOUNCE_WIN):
        core.audit("rescue_announce_rate_limited"); return
    req = urllib.request.Request(base.rstrip("/") + "/machine/rescue/key",
        data=json.dumps({"machine_id": link["machine_id"], "rescue_secret": cred["secret"]}).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + link["secret"], "User-Agent": "clouddesk-rescue/1.0"})
    op = urllib.request.build_opener(D._NoRedirect, urllib.request.HTTPSHandler())
    try:
        with op.open(req, timeout=15) as resp: code = resp.status
    except urllib.error.HTTPError as e: code = e.code
    except (OSError, ValueError): code = 0
    if code == 200:
        cred["announced_for"] = link["machine_id"]; _save_credential(cred)
        core.audit("rescue_key_announced", machine_id=link["machine_id"]); return
    if code == 409:   # relay already holds a key: success only if a poll then authenticates with OUR secret
        c, _ = _req("GET", base.rstrip("/") + "/machine/rescue/poll", None, {"machine_id": link["machine_id"], "secret": cred["secret"]})
        if c == 200:
            cred["announced_for"] = link["machine_id"]; _save_credential(cred)
            core.audit("rescue_key_announced", machine_id=link["machine_id"], via="present"); return
        if c == 401:
            core.audit("rescue_key_mismatch", machine_id=link["machine_id"])   # back off; NO announce retry loop
            cred["announced_for"] = link["machine_id"]; _save_credential(cred); return
        core.audit("rescue_announce_failed", code=c); return   # inconclusive: budget-limited retry on a later poll
    core.audit("rescue_announce_failed", code=code)

def poll_once() -> str:
    """One poll cycle. Without a relay URL: status + autoactivate re-run only."""
    cred = credential()
    base = relay_url()
    if not base:
        core.audit("rescue_no_relayconf")
        if not _stopped(): _systemctl("restart", "clouddesk-autoactivate.service")   # red Stop is absolute: no restarts, even of autoactivate
        return "no-relay-conf"
    link = _link_credential()
    if not link:
        core.audit("rescue_no_link"); return "no-link"   # link not registered yet: nothing valid to poll under
    maybe_announce(base, link, cred)
    pcred = {"machine_id": link["machine_id"], "secret": cred["secret"]}
    key = ""
    try: key = Path("/etc/clouddesk/relay-pubkey").read_text().splitlines()[0].strip()
    except (OSError, IndexError): pass
    code, ans = _req("GET", base.rstrip("/") + "/machine/rescue/poll", None, pcred)
    if code in (404, 501): return "worker-not-deployed"      # rescue routes not live yet: harmless no-op
    if code != 200 or not isinstance(ans, dict) or not ans.get("verb"): return "idle"
    out = execute(str(ans.get("verb")), ans.get("order") if isinstance(ans.get("order"), dict) else None, key)
    _req("POST", base.rstrip("/") + "/machine/rescue/result", {"id": ans.get("id"), "status": out}, pcred)
    return out

def main():
    while True:
        try: poll_once()
        except Exception as exc: core.audit("rescue_error", error=type(exc).__name__)
        time.sleep(POLL_SEC)

if __name__ == "__main__": main()
