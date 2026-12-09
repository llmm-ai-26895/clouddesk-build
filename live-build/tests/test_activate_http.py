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
    # ---- clock: no time service in the image, so the panel sets it itself ----
    def test_set_time_manual_ok_and_refusals(self):
        import time as _t
        be = 1.79e9
        with mock.patch("clouddesk_directory.load_config", lambda *a, **k: ("https://x/", "r", be)), mock.patch.object(ag, "_set_clock", return_value=True) as sc, mock.patch("clouddesk_admin_core.audit"):
            st, o = self.post({"action": "set_time", "time": "2027-01-02 10:30"}); self.assertEqual((st, o["ok"]), (200, True)); sc.assert_called_once()
            self.assertAlmostEqual(sc.call_args[0][0], _t.mktime((2027, 1, 2, 10, 30, 0, 0, 0, -1)), delta=1)
            sc.reset_mock()
            for bad in ("2020-01-01 10:30", "garbage", "2027-13-40 10:30", "2027-01-02T10:30", "9999-01-01 00:00"):
                st, o = self.post({"action": "set_time", "time": bad}); self.assertEqual((st, o["ok"]), (200, False), bad)
            sc.assert_not_called()
        for body in ({"action": "set_time", "time": 5}, {"action": "set_time", "time": "2027-01-02 10:30; id"}, {"action": "set_time", "time": "2027-01-02 10:30", "x": 1}, {"action": "stop_link", "time": "2027-01-02 10:30"}):
            st, o = self.post(body); self.assertEqual((st, o.get("error")), (400, "one action is required"), body)
    def test_set_time_with_explicit_utc_offset(self):
        be = 1.79e9
        with mock.patch("clouddesk_directory.load_config", lambda *a, **k: ("https://x/", "r", be)), mock.patch.object(ag, "_set_clock", return_value=True) as sc, mock.patch("clouddesk_admin_core.audit"):
            st, o = self.post({"action": "set_time", "time": "2027-01-02 10:30", "tz": 60}); self.assertEqual((st, o["ok"]), (200, True))
            self.assertEqual(sc.call_args[0][0], 1798885800 - 3600)   # 10:30 at UTC+1 is 09:30 UTC
            sc.reset_mock()
            st, o = self.post({"action": "set_time", "time": "2027-01-02 10:30", "tz": 7}); self.assertEqual((st, o.get("error")), (400, "one action is required"))
            st, o = self.post({"action": "set_time", "time": "2027-01-02 10:30", "tz": "60"}); self.assertEqual(st, 400)
            st, o = self.post({"action": "set_time", "time": "2027-01-02 10:30", "tz": True}); self.assertEqual(st, 400)
            sc.assert_not_called()
    def test_panel_has_the_utc_offset_choice(self):
        h = (Path(ag.__file__).parent / "index.html").read_text()
        self.assertIn('id="sm-tz"', h); self.assertIn("pl.tz=", h)
    def test_set_clock_command_is_fixed_and_integer_only(self):
        with mock.patch.object(ag.subprocess, "run") as r:
            r.return_value.returncode = 0
            self.assertTrue(ag._set_clock(1800000000.9))
        self.assertEqual(r.call_args[0][0], ["sudo", "-n", "/usr/bin/date", "-u", "-s", "@1800000000"])
    def test_fix_clock_uses_https_date_header_without_ntp(self):
        import clouddesk_directory as dr, time as _t
        now = _t.time() + 7200
        with mock.patch.object(dr, "load_config", lambda *a, **k: ("https://x/", "r", 1.7e9)), mock.patch.object(dr, "server_time", lambda u: _t.time() + 86400 * 30), \
             mock.patch.object(ag, "_set_clock", return_value=True) as sc, mock.patch.object(ag.subprocess, "run", side_effect=AssertionError("no ntp")):
            self.assertTrue(ag._fix_clock()); sc.assert_called_once()
    def test_fix_clock_refuses_a_header_before_the_build_date_and_falls_back(self):
        import clouddesk_directory as dr
        with mock.patch.object(dr, "load_config", lambda *a, **k: ("https://x/", "r", 1.8e9)), mock.patch.object(dr, "server_time", lambda u: 1.7e9 + 5), \
             mock.patch.object(ag, "_set_clock", side_effect=AssertionError("no")), mock.patch.object(ag.subprocess, "run") as r:
            r.return_value.stdout = "no"; self.assertFalse(ag._fix_clock(wait=0))
    def test_server_time_reads_the_date_header_https_only(self):
        import clouddesk_directory as dr
        class R:
            headers = {"Date": "Tue, 08 Dec 2026 10:00:00 GMT"}
            def __enter__(s): return s
            def __exit__(s, *a): return False
        class Op:
            def open(s, req, timeout=0): return R()
        with mock.patch.object(dr.urllib.request, "build_opener", lambda *a: Op()):
            self.assertEqual(dr.server_time("https://x.example/d.json"), 1796724000.0)
            with self.assertRaises(dr.DirectoryError): dr.server_time("http://x.example/d.json")
    def test_panel_has_the_manual_clock_field(self):
        h = (Path(ag.__file__).parent / "index.html").read_text()
        self.assertIn('id="sm-settime"', h); self.assertIn('act("set_time"', h)
if __name__ == "__main__": unittest.main()
