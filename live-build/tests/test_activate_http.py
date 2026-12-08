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
    def _clock_err(self):
        import clouddesk_directory as dr; return dr.DirectoryError("clock")
    def test_clock_error_restarts_time_service_then_retries_once(self):
        calls = []; fixes = []
        def act(*a, **k):
            calls.append(1)
            if len(calls) == 1: raise self._clock_err()
            return {"relay_host": "h", "seq": 1}
        with mock.patch.object(ac, "activate", act), mock.patch.object(ag, "_fix_clock", lambda *a, **k: fixes.append(1) or True), mock.patch.object(ag.subprocess, "Popen"):
            st, o = self.post({"action": "activate_team", "code": "12345678"})
        self.assertEqual((st, o.get("ok"), len(calls), len(fixes)), (200, True, 2, 1))
    def test_clock_still_wrong_after_fix_gives_clear_message_and_no_loop(self):
        calls = []
        def act(*a, **k): calls.append(1); raise self._clock_err()
        with mock.patch.object(ac, "activate", act), mock.patch.object(ag, "_fix_clock", lambda *a, **k: False), mock.patch.object(ag.subprocess, "Popen") as pp:
            st, o = self.post({"action": "activate_team", "code": "12345678"})
        self.assertEqual((st, o["ok"], len(calls)), (200, False, 2)); self.assertIn("Wi-Fi", o["message"]); pp.assert_not_called()
    def test_other_directory_errors_do_not_touch_the_clock(self):
        import clouddesk_directory as dr
        def act(*a, **k): raise dr.DirectoryError("fetch")
        with mock.patch.object(ac, "activate", act), mock.patch.object(ag, "_fix_clock", side_effect=AssertionError("no")):
            st, o = self.post({"action": "activate_team", "code": "12345678"})
        self.assertEqual((st, o["ok"]), (200, False))
if __name__ == "__main__": unittest.main()
