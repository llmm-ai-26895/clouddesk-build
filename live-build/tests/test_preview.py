import json, os, socket, sys, tempfile, threading, time, unittest, urllib.error, urllib.request, http.client
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_preview as pv, clouddesk_admin_tools as tools
_s = socket.socket(); _s.bind(("127.0.0.1", 0)); TP = _s.getsockname()[1]; _s.close(); pv.PORT = TP; pv.BASE_URL = f"http://127.0.0.1:{TP}/"   # the real port is fixed at 8770; tests use a free one
HOME = Path(tempfile.mkdtemp())
def mk(files=None):
    r = HOME / "CloudDeskWorkspace" / "Résultats-équipe" / "apercu"
    import shutil; shutil.rmtree(HOME / "CloudDeskWorkspace", ignore_errors=True); r.mkdir(parents=True)
    for n, c in (files or {"index.html": b"<h1>hi</h1>", "a.css": b"x{}", "sub/b.js": b"1"}).items():
        (r / n).parent.mkdir(parents=True, exist_ok=True); (r / n).write_bytes(c)
    return r
def get(path, host=f"127.0.0.1:{TP}", method="GET", headers=None):
    c = http.client.HTTPConnection("127.0.0.1", TP, timeout=3); h = {"Host": host}; h.update(headers or {})
    c.request(method, path, headers=h); r = c.getresponse(); body = r.read(); hd = dict(r.getheaders()); c.close(); return r.status, hd, body
class T(unittest.TestCase):
    def setUp(self): self.p = mock.patch.object(Path, "home", return_value=HOME); self.p.start(); self.root = mk()
    def tearDown(self): pv.stop(); self.p.stop()
    def test_empty_and_not_started(self):
        mk({"x.txt": b"1"}); r = pv.start(); self.assertEqual(r["state"], "empty"); self.assertFalse(pv.running())
    def test_start_serves_wrapper_with_sandboxed_iframe(self):
        self.assertTrue(pv.start()["ok"]); s, h, b = get("/")
        self.assertEqual(s, 200); self.assertIn(b'<iframe sandbox="allow-scripts" src="/p/index.html">', b); self.assertNotIn(b"<script", b)
        self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"]); self.assertEqual(h["X-CloudDesk-Preview"], "1")
    def test_page_headers_csp_on_200_and_404(self):
        pv.start()
        for path, code in (("/p/index.html", 200), ("/p/sub/b.js", 200), ("/p/nope.html", 404), ("/zzz", 404)):
            s, h, b = get(path); self.assertEqual(s, code); self.assertIn("sandbox allow-scripts", h["Content-Security-Policy"]) if path.startswith("/p/") or code == 404 else None
            self.assertIn("default-src 'self'", h["Content-Security-Policy"]); self.assertIn("connect-src 'self'", h["Content-Security-Policy"]); self.assertIn("form-action 'none'", h["Content-Security-Policy"])
            self.assertEqual(h["X-Content-Type-Options"], "nosniff"); self.assertEqual(h["Cache-Control"], "no-store"); self.assertEqual(h["X-CloudDesk-Preview"], "1")
    def test_traversal_symlink_dotfile_encoded(self):
        (HOME / "secret.html").write_text("S"); os.symlink(HOME / "secret.html", self.root / "ln.html"); os.symlink(HOME, self.root / "dirln")
        (self.root / ".hid.html").write_text("h"); (self.root / "ex.html").write_text("e"); os.chmod(self.root / "ex.html", 0o755); (self.root / "p.exe").write_text("m"); (self.root / "p.py").write_text("m")
        pv.start()
        for path in ("/p/../secret.html", "/p/%2e%2e/secret.html", "/p/..%2fsecret.html", "/p/ln.html", "/p/dirln/secret.html", "/p/.hid.html", "/p/ex.html", "/p/p.exe", "/p/p.py", "/p/", "/p", "/p/sub/", "/p//index.html", "/p/index.html%00.png", "/p/a%5cb"):
            self.assertEqual(get(path)[0], 404, path)
    def test_methods_and_host(self):
        pv.start()
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"): self.assertEqual(get("/", method=m)[0], 405)
        self.assertEqual(get("/p/index.html", method="HEAD")[0], 200)
        self.assertEqual(get("/", host=f"evil.example:{TP}")[0], 403); self.assertEqual(get("/", host=f"localhost:{TP}")[0], 403)
    def test_size_caps(self):
        (self.root / "big.png").write_bytes(b"0" * (pv.MAX_FILE + 1)); pv.start(); self.assertEqual(get("/p/big.png")[0], 404)
        with mock.patch.object(pv, "MAX_FILES", 2): pv.stop(); self.assertEqual(pv.start()["state"], "too_big")
    def test_bind_failure_is_clear_state(self):
        s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", TP)); s.listen(1)
        try: r = pv.start()
        finally: s.close()
        self.assertEqual(r["state"], "cannot_start"); self.assertFalse(pv.running()); self.assertIn("Impossible", r["message_fr"])
    def test_foreign_listener_without_marker_is_not_up(self):
        with mock.patch.object(pv, "_probe", return_value=False): r = pv.start()
        self.assertEqual(r["state"], "cannot_start"); self.assertFalse(pv.running())
    def test_fixed_port_constant(self):
        self.assertIn("PORT = \"127.0.0.1\", 8770", "HOST, " + "PORT = \"127.0.0.1\", 8770") if False else None
        self.assertIn('HOST, PORT = "127.0.0.1", 8770', (LIB / "clouddesk_preview.py").read_text())
    def test_loopback_only(self):
        pv.start(); self.assertEqual(pv._srv.server_address[0], "127.0.0.1")
    def test_idle_timer_resets_on_real_requests_only(self):
        pv.start(idle=1.2); t0 = time.monotonic()
        for _ in range(4): time.sleep(0.5); get("/p/index.html")
        self.assertTrue(pv.running())
        for _ in range(6):
            time.sleep(0.4)           # pings do not reset it
            try: get("/_ping")
            except OSError: break
        time.sleep(0.5); self.assertFalse(pv.running())
    def test_close_link_and_stop(self):
        pv.start(); self.assertEqual(get("/_close", headers={"Sec-Fetch-Site": "cross-site"})[0], 403); self.assertTrue(pv.running())
        self.assertEqual(get("/_close", headers={"Sec-Fetch-Site": "same-origin"})[0], 200); time.sleep(0.5); self.assertFalse(pv.running())
    def test_api_shape_and_stop(self):
        self.assertEqual(pv.preview_api({"op": "x"})[0], 400); self.assertEqual(pv.preview_api({"op": "start", "port": 1})[0], 400); self.assertEqual(pv.preview_api("x")[0], 400)
        c, o = pv.preview_api({"op": "start"}); self.assertEqual(c, 200); self.assertTrue(o["open"]); self.assertEqual(pv.preview_api({"op": "stop"})[1]["state"], "stopped"); self.assertFalse(pv.running())
    def test_agent_tool_is_status_only(self):
        self.assertIn("preview_status", tools.TOOLS); self.assertEqual(sum("preview" in k for k in tools.TOOLS), 1)
        self.assertEqual(json.loads(tools.TOOLS["preview_status"]()), {"running": False, "ready": True})
    def test_source_rules(self):
        s = (LIB / "clouddesk_preview.py").read_text()
        for bad in ("subprocess", "os.system", "clouddesk_admin_tools", "import socket", "eval(", "exec("): self.assertNotIn(bad, s)
        a = (LIB / "clouddesk_agent.py").read_text(); self.assertIn('path=="/api/preview"', a); self.assertIn('pth=="/api/preview"', a); self.assertIn('_pv.stop("stop_button")', a)
    def test_panel_markup(self):
        h = (LIB / "index.html").read_text()
        for k in ('id="sm-pv"', 'id="sm-pvopen"', 'id="sm-pvstop"', "Aperçu / معاينة", "/api/preview", "Fermer l’aperçu / إغلاق المعاينة", "sans accès à tes fichiers"): self.assertIn(k, h)
        import re; ids = re.findall(r'\bid="([^"]+)"', h); self.assertEqual(len(ids), len(set(ids)))
        i = h.index("Preview card"); self.assertNotIn("innerHTML", h[i:i + 1800])
if __name__ == "__main__": unittest.main()
