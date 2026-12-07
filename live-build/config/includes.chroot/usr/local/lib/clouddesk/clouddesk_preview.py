#!/usr/bin/python3
"""Local preview of a small web page the team built into Résultats-équipe/apercu/. Started only by the person's tap in the panel.
Read-only static server on 127.0.0.1 (fixed port), one instance. The page runs inside a sandboxed iframe (opaque origin, no network, no navigation of the top page).
This module imports no tool code, starts no other program and never reads outside the apercu folder. The agent can only read status."""
from __future__ import annotations
import json, os, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit
import clouddesk_admin_core as core

HOST, PORT = "127.0.0.1", 8770
BASE_URL = f"http://{HOST}:{PORT}/"
MARKER = ("X-CloudDesk-Preview", "1")
SUB = "apercu"
IDLE = 30 * 60
MAX_FILE, MAX_TOTAL, MAX_FILES, MAX_DEPTH = 5 * 1024 * 1024, 50 * 1024 * 1024, 500, 6
TYPES = {"html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8", "js": "text/javascript; charset=utf-8", "json": "application/json", "txt": "text/plain; charset=utf-8",
         "svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "ico": "image/x-icon",
         "woff2": "font/woff2", "mp3": "audio/mpeg", "ogg": "audio/ogg", "mp4": "video/mp4", "webm": "video/webm"}
PAGE_CSP = "sandbox allow-scripts; default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; media-src 'self'; font-src 'self'; frame-ancestors 'self'; form-action 'none'; base-uri 'none'"
WRAP_CSP = "default-src 'none'; frame-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'"
WRAPPER = ('<!doctype html><html lang="fr"><head><meta charset="utf-8"><title>Aperçu / معاينة</title>'
           '<style>html,body{margin:0;height:100%;background:#111827;color:#f3f4f6;font:16px system-ui,sans-serif}'
           'bar{display:block;padding:.4rem .8rem;background:#1f2937}a{color:#fca5a5;margin-inline-start:1rem}iframe{width:100%;height:calc(100% - 2.6rem);border:0;background:#fff}</style></head><body>'
           '<bar>Aperçu créé par l’équipe, isolé / معاينة أنشأها الفريق، معزولة <a href="/_close">Fermer l’aperçu / إغلاق المعاينة</a></bar>'
           '<iframe sandbox="allow-scripts" src="/p/index.html"></iframe></body></html>').encode()

_lock = threading.Lock()
_srv = None; _thread = None; _watch = None; _stop_evt = threading.Event()
_last = 0.0; _count = 0; _err = ""

def folder() -> Path | None:
    r = Path.home() / "CloudDeskWorkspace" / "Résultats-équipe" / SUB
    return r if r.is_dir() and not r.is_symlink() else None

def _scan(root: Path) -> tuple[int, int]:
    n = tot = 0
    for dp, dn, fn in os.walk(root, followlinks=False):
        if len(Path(dp).relative_to(root).parts) >= MAX_DEPTH: dn[:] = []
        for f in fn:
            p = Path(dp) / f
            if p.is_symlink() or f.startswith("."): continue
            try: s = p.stat()
            except OSError: continue
            n += 1; tot += s.st_size
    return n, tot

def ready() -> bool:
    r = folder()
    return bool(r and (r / "index.html").is_file() and not (r / "index.html").is_symlink())

def resolve(url_path: str) -> Path | None:
    """Map /p/<rel> to a regular allowed file inside the folder, or None."""
    root = folder()
    if not root or "\x00" in url_path or "\\" in url_path: return None
    rel = unquote(url_path)
    if "\x00" in rel or "\\" in rel or not rel.startswith("/p/"): return None
    parts = rel[3:].split("/")
    if not parts or len(parts) > MAX_DEPTH or any(p in ("", ".", "..") or p.startswith(".") for p in parts): return None
    f = root.joinpath(*parts)
    try:
        cur = root
        for part in parts:
            cur = cur / part
            if cur.is_symlink(): return None
        if not f.is_file() or root.resolve() not in f.resolve().parents: return None
        st = f.stat()
    except OSError: return None
    if f.suffix.lower().lstrip(".") not in TYPES or st.st_mode & 0o111 or st.st_size > MAX_FILE: return None
    return f

class H(BaseHTTPRequestHandler):
    server_version = "CloudDeskPreview"; sys_version = ""
    def log_message(self, *a): pass
    def _hdrs(self, code, ctype, csp, n):
        self.send_response(code); self.send_header(*MARKER); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(n))
        self.send_header("Content-Security-Policy", csp); self.send_header("X-Content-Type-Options", "nosniff"); self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer"); self.send_header("Cross-Origin-Resource-Policy", "same-origin"); self.end_headers()
    def _send(self, code, body, ctype="text/plain; charset=utf-8", csp=PAGE_CSP):
        self._hdrs(code, ctype, csp, len(body))
        if self.command != "HEAD": self.wfile.write(body)
    def _go(self):
        global _last, _count
        if self.client_address[0] not in ("127.0.0.1", "::1") or self.headers.get("Host") != f"{HOST}:{PORT}": self._send(403, b"forbidden"); return
        path = urlsplit(self.path).path
        if path == "/_ping": self._send(200, b"ok"); return              # liveness probe: not a real request, does not reset the idle timer
        _last = time.monotonic(); _count += 1
        if path == "/_close":
            if self.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"): self._send(403, b"forbidden"); return
            self._send(200, "Aperçu fermé / أُغلقت المعاينة".encode(), "text/plain; charset=utf-8", WRAP_CSP); threading.Thread(target=stop, daemon=True).start(); return
        if path == "/": self._send(200, WRAPPER, "text/html; charset=utf-8", WRAP_CSP); return
        f = resolve(path)
        if not f: self._send(404, b"not found"); return
        try: data = f.read_bytes()
        except OSError: self._send(404, b"not found"); return
        self._send(200, data, TYPES[f.suffix.lower().lstrip(".")])
    def do_GET(self): self._go()
    def do_HEAD(self): self._go()
    def _no(self): self._send(405, b"method not allowed")
    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = _no

class Srv(ThreadingHTTPServer):
    daemon_threads = True; allow_reuse_address = True   # Linux: still refuses an active listener; only skips TIME_WAIT after a stop
    def handle_error(self, request, client_address): pass

def _probe() -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(BASE_URL + "_ping", headers={"Host": f"{HOST}:{PORT}"}), timeout=2) as r:
            return r.status == 200 and r.headers.get(MARKER[0]) == MARKER[1]
    except Exception: return False

def _idle_loop(idle: float):
    while not _stop_evt.wait(min(5.0, max(0.05, idle / 4))):
        if time.monotonic() - _last > idle: stop(reason="idle"); return

def running() -> bool: return _srv is not None

def start(idle: float = IDLE) -> dict:
    global _srv, _thread, _watch, _last, _count, _err
    with _lock:
        if _srv is not None: _last = time.monotonic(); return {"ok": True, "state": "running", "url": BASE_URL}
        if not ready(): return {"ok": False, "state": "empty", "message_fr": "Aucun aperçu prêt", "message_ar": "لا توجد معاينة جاهزة"}
        root = folder(); n, tot = _scan(root)
        if n > MAX_FILES or tot > MAX_TOTAL: return {"ok": False, "state": "too_big", "message_fr": "Aperçu trop gros", "message_ar": "المعاينة كبيرة جدا"}
        try: srv = Srv((HOST, PORT), H)
        except OSError:
            _err = "bind"; core.audit("preview_start_failed", why="bind")
            return {"ok": False, "state": "cannot_start", "message_fr": "Impossible de démarrer l’aperçu (port occupé)", "message_ar": "تعذر تشغيل المعاينة (المنفذ مشغول)"}
        _srv = srv; _stop_evt.clear(); _last = time.monotonic(); _count = 0
        _thread = threading.Thread(target=srv.serve_forever, daemon=True); _thread.start()
        if not _probe():
            _srv = None; srv.shutdown(); srv.server_close(); core.audit("preview_start_failed", why="probe")
            return {"ok": False, "state": "cannot_start", "message_fr": "Impossible de démarrer l’aperçu", "message_ar": "تعذر تشغيل المعاينة"}
        _watch = threading.Thread(target=_idle_loop, args=(idle,), daemon=True); _watch.start()
        core.audit("preview_start", files=n)
    return {"ok": True, "state": "running", "url": BASE_URL}

def stop(reason: str = "stop") -> dict:
    global _srv
    with _lock:
        s, _srv = _srv, None
        if s is None: return {"ok": True, "state": "stopped"}
        _stop_evt.set()
        try: s.shutdown(); s.server_close()
        except Exception: pass
        core.audit("preview_stop", why=reason, requests=_count)
    return {"ok": True, "state": "stopped"}

def status() -> dict:
    return {"available": folder() is not None, "ready": ready(), "running": running(), "url": BASE_URL if running() else None,
            "message_fr": "" if ready() else "Aucun aperçu prêt", "message_ar": "" if ready() else "لا توجد معاينة جاهزة"}

def preview_api(payload) -> tuple[int, dict]:
    """Panel POST: {op:'start'} or {op:'stop'}. A 'start' answer with open=True tells the agent to open BASE_URL in the person's browser."""
    if not isinstance(payload, dict) or set(payload) != {"op"} or payload["op"] not in ("start", "stop"): return 400, {"ok": False, "error": "bad request"}
    if payload["op"] == "stop": return 200, stop("panel")
    r = start()
    if r.get("ok"): r["open"] = True
    return (200 if r.get("ok") else 409), r

def preview_status() -> str:
    """Read-only: is a local preview of the team's page running, and is one ready. The agent cannot start or stop it: the person taps 'Aperçu' in the panel."""
    s = status(); return json.dumps({"running": s["running"], "ready": s["ready"]}, ensure_ascii=False)
