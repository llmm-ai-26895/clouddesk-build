"""The REAL panel handler (not just the helper): the activation POST with its code must pass the strict body check; nothing else may widen it."""
import http.client, json, sys, threading, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_agent as ag, clouddesk_activate as ac

class T(unittest.TestCase):
    def setUp(self):
        self.srv = ag.LocalServer(("127.0.0.1", 0), ag.Handler); self.srv.csrf_token = "tok"; self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start(); self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)
    def post(self, body):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/api/action", json.dumps(body), {"Content-Type": "application/json", "Authorization": "Bearer tok", "Host": f"127.0.0.1:{ag.PORT}", "Origin": ag.BASE_URL})
        r = c.getresponse(); return r.status, json.loads(r.read() or b"{}")
    def test_activate_with_code_reaches_activate_and_passes_the_code(self):
        seen = []
        with mock.patch.object(ac, "activate", lambda *a, **k: seen.append(k.get("code")) or {"relay_host": "h", "seq": 1}), mock.patch.object(ag.subprocess, "Popen"):
            st, o = self.post({"action": "activate_team", "code": "12345678"})
        self.assertEqual((st, o.get("ok")), (200, True)); self.assertEqual(seen, ["12345678"])
    def test_strictness_is_otherwise_unchanged(self):
        for body in ({"action": "stop_link", "code": "12345678"}, {"action": "activate_team", "code": 12345678}, {"action": "activate_team", "code": "1" * 17},
                     {"action": "activate_team", "code": "12345678", "x": 1}, {"code": "12345678"}, {"action": "activate_team", "x": "1"}):
            st, o = self.post(body); self.assertEqual((st, o.get("error")), (400, "one action is required"), body)
    def test_activate_without_code_is_refused_cleanly_by_activate(self):
        import clouddesk_net as nt
        with mock.patch.object(nt, "health", lambda: {"verdict": "green"}), mock.patch("clouddesk_admin_core.audit"):
            st, o = self.post({"action": "activate_team"})
        self.assertEqual(st, 200); self.assertFalse(o["ok"]); self.assertIn("8", o["message"])
if __name__ == "__main__": unittest.main()
