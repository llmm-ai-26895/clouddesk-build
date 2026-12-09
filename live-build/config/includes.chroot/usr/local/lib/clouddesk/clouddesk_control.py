#!/usr/bin/python3
"""Full-control tools for the linked team (Andro's decision, 2026-12-08 02:48): shell, files, screen, mouse, keyboard, windows, apps, browser.
Safety, all local and none of it reachable through a remote tool:
  - every tool needs the local Autonomie switch ON (session-scoped, turned OFF by Arrêter l'équipe) and the link's own gates (pending machine, Pause IA, stop);
  - the link runs one action at a time, so two tools never touch the desktop together;
  - each call is written to the audit log in full (journald too) and shown on screen: a desktop notification at the start of each burst of control
    plus the panel banner "L'IA contrôle l'ordinateur" while a control tool runs;
  - the team works on its OWN virtual screen (Xvfb :99, own Firefox profile) by default, so the person's mouse, keyboard and windows stay free.
    The real screen (display "main") needs real_screen("on"): 10 minutes, banner and notification, and it ends at once when the person touches the
    mouse or keyboard (cursor moved since our last action, or the input idle time is shorter than the time since our last action);
  - the safety state folder (~/.config/clouddesk) is closed to the file tools. The shell runs as the normal user with the user's own rights: it is
    NOT sandboxed, and what it does is only as safe as the person who linked the machine decided."""
from __future__ import annotations
import base64, json, os, re, shlex, shutil, time
from pathlib import Path
import clouddesk_admin_core as core
import clouddesk_autonomy as autonomy

MAX_TEXT = 200_000          # largest file fs_write accepts
MAX_READ = 24_000           # the relay keeps 64 KB of a result AFTER JSON escaping, and a cut result is unreadable: keep every result well under it
MAX_STREAM = 12_000         # shell stdout and stderr tail, each
MAX_CHUNK = 40_000          # raw bytes per fs_read_b64 call (the relay keeps 64 KB of result)
MAX_SHELL_SECONDS = 600
SHOTS = Path("/tmp/clouddesk-shots")
VDISPLAY = os.environ.get("CLOUDDESK_VDISPLAY", ":99"); _VPROCS: list = []; VSIZE = "1366x768x24"
REAL_SECONDS = 600
_last_act = {"t": 0.0, "pos": None}   # our last action on the real screen and where we left the cursor
OFFLINE_RE = re.compile(r"Temporary failure resolving|Could not resolve|Network is unreachable|Name or service not known|Failed to fetch|Connection timed out|Cannot initiate the connection|No matching distribution found", re.I)
PKG_CMD = re.compile(r"(?<![\w-])(apt-get|apt|dpkg|pip3?|aptitude)(?![\w-])")
KEY_RE = re.compile(r"[A-Za-z0-9_+\-]{1,40}")          # xdotool key names joined with + (ctrl+l, Return, F5)
NOTIFY_EVERY = 20.0
_last_notice = [0.0]
CONTROL_TOOLS = ("real_screen", "shell_run", "fs_list", "fs_read", "fs_read_b64", "fs_write", "screen_size", "screen_capture", "mouse_move", "mouse_click",
                 "key_press", "type_text", "window_list", "window_focus", "app_launch", "open_url")

def _real_file() -> Path: return core.STATE / "real-screen.json"

def _real_active() -> bool:
    try: return float(json.loads(_real_file().read_text()).get("until", 0)) > time.time()
    except (OSError, ValueError, AttributeError): return False

def _real_end(why: str) -> None:
    try: _real_file().unlink()
    except OSError: pass
    core.audit("real_screen_end", why=why)

def _gui_env(display: str = "agent") -> dict:
    e = dict(os.environ); e.setdefault("HOME", str(Path.home()))
    if display == "main": e["DISPLAY"] = ":0"; e["XAUTHORITY"] = str(Path.home() / ".Xauthority")
    else: e["DISPLAY"] = VDISPLAY; e.pop("XAUTHORITY", None)
    return e

def _vsock() -> Path: return Path("/tmp/.X11-unix/X" + VDISPLAY[1:])

def _vscreen_up() -> str | None:
    """Make sure the team's virtual screen runs: Xvfb plus a window manager. A bare Xvfb ignores pointer moves until some client window exists (found by running the tools on a real X server),
    and without a window manager there is no window list or focus; xfwm4 (already in the desktop) fixes both. None when ready, else an error string."""
    if _vsock().exists(): return None
    exe = shutil.which("Xvfb")
    if not exe: return "Error: Xvfb is not installed on this image"
    import subprocess
    try: _VPROCS.append(subprocess.Popen([exe, VDISPLAY, "-screen", "0", VSIZE, "-nolisten", "tcp"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True))
    except OSError as exc: return f"Error: {exc.strerror or exc}"
    for _ in range(40):
        if _vsock().exists(): break
        time.sleep(0.25)
    else: return "Error: the virtual screen did not start"
    wm = shutil.which("xfwm4")
    if wm:
        try: _VPROCS.append(subprocess.Popen([wm, "--display=" + VDISPLAY, "--compositor=off"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_gui_env("agent"), start_new_session=True, close_fds=True))
        except OSError: pass
        time.sleep(1.5)
    return None

def _prepare(display: str, acting: bool) -> str | None:
    """Pick the screen. The real one needs an active real_screen grant and yields when the person touched mouse or keyboard since our last action."""
    if display not in ("agent", "main"): return 'Error: display must be "agent" or "main"'
    if display == "agent": return _vscreen_up()
    if not _real_active(): return 'Error: the real screen is not granted (call real_screen("on") first). Default is the team\'s own virtual screen.'
    if acting and _last_act["t"]:
        gap = time.time() - _last_act["t"]; env = _gui_env("main")
        try:
            loc = core.run(["xdotool", "getmouselocation"], timeout=5, env=env).get("stdout", "")
            m = re.search(r"x:(\d+) y:(\d+)", loc); moved = bool(m and _last_act["pos"] and (int(m[1]), int(m[2])) != _last_act["pos"])
            idle = core.run(["xprintidle"], timeout=5, env=env).get("stdout", "").strip(); typed = idle.isdigit() and int(idle) < gap * 1000 - 700
        except Exception: moved = typed = False
        if moved or typed: _real_end("person_touched_input"); return "Error: the person touched the mouse or keyboard: the real screen is back to them. Continue on the virtual screen, or ask again later."
    return None

def _after(display: str) -> None:
    if display != "main": return
    _last_act["t"] = time.time()
    try:
        loc = core.run(["xdotool", "getmouselocation"], timeout=5, env=_gui_env("main")).get("stdout", ""); m = re.search(r"x:(\d+) y:(\d+)", loc)
        _last_act["pos"] = (int(m[1]), int(m[2])) if m else None
    except Exception: _last_act["pos"] = None

def real_screen(action: str = "on") -> str:
    """Ask for the person's real screen for 10 minutes (banner + notification) or give it back with "off"."""
    if action not in ("on", "off"): return 'Error: action must be "on" or "off"'
    if action == "off": _real_end("team_released"); return "ok real screen released"
    g = _gate("real_screen", "on")
    if g: return g
    core.STATE.mkdir(mode=0o700, parents=True, exist_ok=True); _real_file().write_text(json.dumps({"until": time.time() + REAL_SECONDS})); os.chmod(_real_file(), 0o600)
    _last_act["t"] = 0.0; _last_act["pos"] = None; _last_notice[0] = 0.0
    if shutil.which("notify-send"):
        try: core.run(["notify-send", "-u", "critical", "-t", "8000", "L'IA prend l'écran réel 10 min / الذكاء يستخدم الشاشة الحقيقية", "Touche la souris ou le clavier: elle te le rend aussitôt."], timeout=5, env=_gui_env("main"))
        except Exception: pass
    return json.dumps({"ok": True, "seconds": REAL_SECONDS})

def _gate(tool: str, detail: str) -> str | None:
    """None when allowed, else the error string. Also audits and tells the person on screen."""
    if not autonomy.is_on():
        core.audit("control_refused", tool=tool, reason="autonomy_off"); return "Error: control is off on the computer (Autonomie). Ask the person to turn it on."
    core.audit("control", tool=tool, detail=str(detail)[:2000])
    now = time.time()
    if now - _last_notice[0] > NOTIFY_EVERY and shutil.which("notify-send"):
        _last_notice[0] = now
        try: core.run(["notify-send", "-u", "critical", "-t", "6000", "L'IA contrôle l'ordinateur / الذكاء الاصطناعي يتحكم بالحاسوب", "Arrêter l'équipe pour couper."], timeout=5, env=_gui_env("main"))
        except Exception: pass
    return None

def _safe_path(path: str, write: bool = False) -> tuple[Path | None, str]:
    if not isinstance(path, str) or not path or "\x00" in path: return None, "Error: bad path"
    p = Path(os.path.expanduser(path))
    if not p.is_absolute(): return None, "Error: absolute path or ~/ required"
    try: rp = p.resolve()
    except (OSError, RuntimeError): return None, "Error: bad path"
    st = core.STATE.resolve()
    if rp == st or st in rp.parents: return None, "Error: the safety folder is closed to file tools"
    return rp, ""

def _res(r: dict) -> str:
    o = {k: r.get(k) for k in ("exit", "stdout", "stderr", "error", "hint") if r.get(k) is not None}
    for k in ("stdout", "stderr"):
        if isinstance(o.get(k), str) and len(o[k]) > MAX_STREAM: o[k] = "[cut: showing the last %d characters]\n" % MAX_STREAM + o[k][-MAX_STREAM:]
    return json.dumps(o, ensure_ascii=False)

def shell_run(command: str, timeout: int = 60, cwd: str = "", display: str = "agent") -> str:
    """Run one bash command as the normal user (GUI env set). Stop or timeout kills it. Output tail 32 KB."""
    if not isinstance(command, str) or not command.strip() or len(command) > 8000 or "\x00" in command: return "Error: bad command"
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_SHELL_SECONDS: return "Error: timeout must be 1-600"
    wd = None
    if cwd:
        rp, err = _safe_path(cwd)
        if err: return err
        if not rp.is_dir(): return "Error: cwd is not a folder"
        wd = str(rp)
    g = _gate("shell_run", f"[{display}] {command}")
    if g: return g
    e = _prepare(display, acting=False)
    if e: return e
    pkg = bool(PKG_CMD.search(command))   # an interrupted dpkg can leave the system half-installed: Stop does not kill package commands, and they get up to 30 min
    rr = core.run(["/bin/bash", "-c", command], timeout=max(timeout, 1800) if pkg else timeout, env=_gui_env(display), cwd=wd, protect=pkg)
    if pkg and isinstance(rr, dict) and rr.get("exit") not in (0, None) and OFFLINE_RE.search(str(rr.get("stderr") or "") + str(rr.get("stdout") or "")):
        rr = dict(rr); rr["hint"] = "No internet on this computer (or the package server is unreachable): check the Wi-Fi or cable, then retry."   # read-only hint, nothing is retried
    r = _res(rr); _after(display); return r

def fs_list(path: str) -> str:
    rp, err = _safe_path(path)
    if err: return err
    g = _gate("fs_list", rp)
    if g: return g
    try:
        out = []
        for e in sorted(rp.iterdir(), key=lambda x: x.name)[:500]:
            try: st = e.lstat(); out.append({"name": e.name, "dir": e.is_dir(), "size": st.st_size, "mtime": int(st.st_mtime)})
            except OSError: out.append({"name": e.name, "error": True})
        return json.dumps(out, ensure_ascii=False)
    except OSError as exc: return f"Error: {exc.strerror or exc}"

def fs_read(path: str, max_bytes: int = MAX_READ) -> str:
    rp, err = _safe_path(path)
    if err: return err
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or not 1 <= max_bytes <= MAX_READ: return "Error: max_bytes 1-24000 (use fs_read_b64 in chunks for more)"
    g = _gate("fs_read", rp)
    if g: return g
    try:
        with open(rp, "rb") as f: data = f.read(max_bytes + 1)
    except OSError as exc: return f"Error: {exc.strerror or exc}"
    return data[:max_bytes].decode("utf-8", "replace") + ("\n[truncated]" if len(data) > max_bytes else "")

def fs_read_b64(path: str, offset: int = 0, length: int = MAX_CHUNK) -> str:
    """One chunk of any file as base64 (binary files, screenshots). Call again with offset+length until done."""
    rp, err = _safe_path(path)
    if err: return err
    for v in (offset, length):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0: return "Error: bad offset or length"
    if not 1 <= length <= MAX_CHUNK: return "Error: length 1-40000"
    g = _gate("fs_read_b64", f"{rp} {offset}+{length}")
    if g: return g
    try:
        size = rp.stat().st_size
        with open(rp, "rb") as f: f.seek(offset); data = f.read(length)
    except OSError as exc: return f"Error: {exc.strerror or exc}"
    return json.dumps({"size": size, "offset": offset, "n": len(data), "done": offset + len(data) >= size, "b64": base64.b64encode(data).decode()})

def fs_write(path: str, content: str, append: bool = False) -> str:
    rp, err = _safe_path(path, write=True)
    if err: return err
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_TEXT or not isinstance(append, bool): return "Error: content must be text up to 200000 bytes"
    g = _gate("fs_write", f"{rp} {len(content)} chars append={append}")
    if g: return g
    try:
        rp.parent.mkdir(parents=True, exist_ok=True)
        with open(rp, "a" if append else "w", encoding="utf-8") as f: f.write(content)
    except OSError as exc: return f"Error: {exc.strerror or exc}"
    return f"ok {rp} {len(content)} chars"

def _x(argv: list[str], tool: str, detail: str, timeout: int = 15, display: str = "agent") -> str:
    exe = shutil.which(argv[0])
    if not exe: return f"Error: {argv[0]} is not installed on this image"
    g = _gate(tool, f"[{display}] {detail}")
    if g: return g
    e = _prepare(display, acting=True)
    if e: return e
    r = core.run([exe] + argv[1:], timeout=timeout, env=_gui_env(display)); _after(display)
    return _res(r) if r.get("exit") != 0 else (r.get("stdout") or "ok").strip()[:4000]

def _int(v, lo, hi) -> bool: return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi

def screen_size(display: str = "agent") -> str: return _x(["xdotool", "getdisplaygeometry"], "screen_size", "", display=display)

def screen_capture(quality: int = 30, scale: int = 50, display: str = "agent") -> str:
    """JPEG screenshot via scrot (quality 1-100, scale 10-100 percent). Returns the file path and, if small enough, the base64 inline; else fetch it with fs_read_b64."""
    if not _int(quality, 1, 100) or not _int(scale, 10, 100): return "Error: quality 1-100, scale 10-100"
    d = SHOTS; stamp = str(int(time.time() * 1000))
    exe = shutil.which("scrot")
    if not exe: return "Error: scrot is not installed on this image"
    g = _gate("screen_capture", f"[{display}] quality={quality} scale={scale}")
    if g: return g
    e = _prepare(display, acting=False)
    if e: return e
    d.mkdir(mode=0o700, exist_ok=True)
    for old in sorted(d.glob("*.jpg"))[:-6]:
        try: old.unlink()
        except OSError: pass
    full = d / f"s{stamp}.jpg"
    r = core.run([exe, "-q", str(quality), "-t", str(scale), str(full)], timeout=20, env=_gui_env(display))
    thumb = d / f"s{stamp}-thumb.jpg"
    if r.get("exit") != 0 or not thumb.exists(): return _res(r) if r else "Error: capture failed"
    n = thumb.stat().st_size
    out = {"path": str(thumb), "bytes": n}
    if n <= 40_000: out["b64"] = base64.b64encode(thumb.read_bytes()).decode()
    return json.dumps(out)

def mouse_move(x: int, y: int, display: str = "agent") -> str:
    if not (_int(x, 0, 10000) and _int(y, 0, 10000)): return "Error: x and y must be 0-10000"
    return _x(["xdotool", "mousemove", str(x), str(y)], "mouse_move", f"{x},{y}", display=display)

def mouse_click(x: int, y: int, button: int = 1, count: int = 1, display: str = "agent") -> str:
    if not (_int(x, 0, 10000) and _int(y, 0, 10000) and _int(button, 1, 5) and _int(count, 1, 3)): return "Error: bad coordinates, button 1-5 or count 1-3"
    return _x(["xdotool", "mousemove", str(x), str(y), "click", "--repeat", str(count), str(button)], "mouse_click", f"{x},{y} b{button} x{count}", display=display)

def key_press(keys: str, display: str = "agent") -> str:
    """One key or combo, xdotool names joined with +: ctrl+l, Return, alt+F4."""
    if not isinstance(keys, str) or not KEY_RE.fullmatch(keys): return "Error: bad key name"
    return _x(["xdotool", "key", "--", keys], "key_press", keys, display=display)

def type_text(text: str, display: str = "agent") -> str:
    if not isinstance(text, str) or not text or len(text) > 2000 or "\x00" in text: return "Error: text 1-2000 characters"
    return _x(["xdotool", "type", "--delay", "20", "--", text], "type_text", f"{len(text)} chars", timeout=60, display=display)

def window_list(display: str = "agent") -> str:
    r = _x(["wmctrl", "-l"], "window_list", "", display=display)
    try:
        o = json.loads(r)
        if isinstance(o, dict) and o.get("exit") == 1 and not (o.get("stdout") or "").strip() and not (o.get("stderr") or "").strip(): return "no windows"   # wmctrl exits 1 with no text on an empty desktop
    except ValueError: pass
    return r

def window_focus(title: str, display: str = "agent") -> str:
    if not isinstance(title, str) or not title or len(title) > 200 or "\x00" in title: return "Error: bad title"
    return _x(["wmctrl", "-a", title], "window_focus", title, display=display)

def app_launch(command: str, display: str = "agent") -> str:
    """Start a GUI program detached (argv split like a shell would, but no shell is used). It keeps running after the tool returns."""
    try: argv = shlex.split(command) if isinstance(command, str) and len(command) <= 1000 else []
    except ValueError: argv = []
    if not argv or "\x00" in command: return "Error: bad command"
    exe = shutil.which(argv[0])
    if not exe: return f"Error: {argv[0]} not found"
    g = _gate("app_launch", f"[{display}] {command}")
    if g: return g
    e = _prepare(display, acting=False)
    if e: return e
    import subprocess
    try: pr = subprocess.Popen([exe] + argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_gui_env(display), start_new_session=True, close_fds=True)
    except OSError as exc: return f"Error: {exc.strerror or exc}"
    return json.dumps({"started": argv[0], "pid": pr.pid})

def open_url(url: str, display: str = "agent") -> str:
    """Open an http(s) page in the browser (Firefox) as a new tab."""
    if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s\x00]{1,1900}", url): return "Error: http(s) URL only"
    if display == "agent":   # own browser profile, no remote: never attaches to the person's running Firefox
        prof = Path.home() / "CloudDeskWorkspace" / "agent-browser-profile"
        return app_launch("firefox-esr --no-remote --profile " + shlex.quote(str(prof)) + " --new-tab " + shlex.quote(url), display) if shutil.which("firefox-esr") else "Error: firefox-esr not found"
    return app_launch("firefox-esr --new-tab " + shlex.quote(url), display) if shutil.which("firefox-esr") else app_launch("xdg-open " + shlex.quote(url), display)

TOOLS = {f.__name__: f for f in (real_screen, shell_run, fs_list, fs_read, fs_read_b64, fs_write, screen_size, screen_capture, mouse_move, mouse_click, key_press, type_text, window_list, window_focus, app_launch, open_url)}
