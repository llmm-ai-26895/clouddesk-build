import json, os, sys, tempfile, time, unittest, urllib.error
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_outbox as ob, clouddesk_admin_core as core
def http_err(code): return urllib.error.HTTPError("http://x", code, "e", {}, None)
class T(unittest.TestCase):
    def setUp(self):
        ob.clear(); core.STOP.clear()
        try: (core.STATE / "link-stop").unlink()
        except OSError: pass
    def test_add_and_flush_in_order_then_empty(self):
        ob.add({"id": "a", "result": "1"}); ob.add({"id": "b", "result": "2"}); seen = []
        self.assertEqual(ob.flush(lambda r: seen.append(r["id"])), 2); self.assertEqual(seen, ["a", "b"]); self.assertEqual(ob.pending(), 0); self.assertFalse(ob._file().exists())
    def test_network_error_keeps_the_rest_and_raises(self):
        ob.add({"id": "a", "result": "1"}); ob.add({"id": "b", "result": "2"})
        def post(r):
            if r["id"] == "b": raise urllib.error.URLError("down")
        with self.assertRaises(OSError): ob.flush(post)
        self.assertEqual(ob.pending(), 1)
    def test_relay_refusal_drops_entry(self):
        for code in (409, 401, 404):
            ob.clear(); ob.add({"id": "a", "result": "1"})
            def post(r): raise http_err(code)
            self.assertEqual(ob.flush(post), 0); self.assertEqual(ob.pending(), 0)
    def test_server_error_keeps_entry(self):
        ob.add({"id": "a", "result": "1"})
        with self.assertRaises(OSError): ob.flush(lambda r: (_ for _ in ()).throw(http_err(503)))
        self.assertEqual(ob.pending(), 1)
    def test_ttl_and_cap(self):
        ob.add({"id": "old", "result": "x"}, now=time.time() - ob.TTL - 5); self.assertEqual(ob.pending(), 0)
        for i in range(15): ob.add({"id": f"r{i}", "result": "x"})
        self.assertEqual(ob.pending(), ob.MAX_ENTRIES); sent = []; ob.flush(lambda r: sent.append(r["id"])); self.assertEqual(sent[0], "r5")
    def test_oversized_and_malformed_refused(self):
        self.assertFalse(ob.add({"id": "a", "result": "x" * (ob.MAX_RESULT + 1000)})); self.assertFalse(ob.add({"result": "x"})); self.assertFalse(ob.add("x")); self.assertEqual(ob.pending(), 0)
    def test_same_id_is_not_duplicated(self):
        ob.add({"id": "a", "result": "1"}); ob.add({"id": "a", "result": "1"}); self.assertEqual(ob.pending(), 1)
    def test_stop_refuses_and_wipes(self):
        ob.add({"id": "a", "result": "1"}); core.STOP.set()
        self.assertFalse(ob.add({"id": "b", "result": "2"})); sent = []
        self.assertEqual(ob.flush(lambda r: sent.append(r)), 0); self.assertEqual(sent, []); self.assertEqual(ob.pending(), 0)
        core.STOP.clear()
    def test_file_private_and_garbage_tolerated(self):
        ob.add({"id": "a", "result": "1"}); self.assertEqual(oct(ob._file().stat().st_mode & 0o777), "0o600")
        ob._file().write_text("{not json"); self.assertEqual(ob.pending(), 0)
        ob._file().write_text(json.dumps([{"t": time.time(), "resp": "str"}, 5, {"t": "x"}])); self.assertEqual(ob.pending(), 0)
    def test_link_wiring(self):
        s = (LIB / "clouddesk_link.py").read_text()
        self.assertIn("outbox.add(resp)", s); self.assertIn("outbox.flush(", s); self.assertIn("outbox.clear()", s); self.assertIn("outbox.DROP_CODES", s)
        self.assertLess(s.index("outbox.flush("), s.index('"/machine/poll?'))          # resend before taking a new request
        self.assertNotIn("self.call_tool", s.split("outbox.flush(")[1].split('"/machine/poll?')[0])   # the flush never runs a tool
    def test_link_loop_resends_after_outage_without_rerunning(self):
        import clouddesk_link as L
        lk = L.Link.__new__(L.Link); lk.paired = True; lk.fresh = False; lk.stop = False; lk.wait = 1
        lk.id = {"machine_id": "m", "secret": "s"}; lk.status = {"relay": "ok", "actions": [], "pair_code": "000000"}; lk.relay = "http://x"
        ran = []; posts = []; polls = []
        def http(method, path, body=None, timeout=40):
            if path.startswith("/machine/poll"):
                polls.append(1); return (200, json.dumps({"id": "r1"}).encode()) if len(polls) == 1 else (204, b"")
            if path == "/machine/result":
                posts.append(body["id"])
                if len(posts) == 1: raise urllib.error.URLError("dropped")
                return 200, b"{}"
            return 200, b"{}"
        lk._http = http; lk.handle = lambda req: (ran.append(req["id"]), {"id": req["id"], "result": "done"})[1]; lk.flush_outbox = lambda: None
        with mock.patch.object(L.time, "sleep"), mock.patch.object(L, "backoff_delay", return_value=0): lk.run(max_loops=4)
        self.assertEqual(ran, ["r1"]); self.assertEqual(posts, ["r1", "r1"]); self.assertEqual(ob.pending(), 0)    # ran once, delivered on the second try
    def test_module_never_runs_tools_or_shell(self):
        t = (LIB / "clouddesk_outbox.py").read_text()
        for bad in ("subprocess", "TOOLS", "call_tool", "os.system", "socket"): self.assertNotIn(bad, t)
    def test_selftest_shows_queue(self):
        import clouddesk_selftest as st
        c = st.check_link({"relay": "down", "queued": 3}); self.assertEqual(c["status"], "orange"); self.assertIn("3 résultat", c["fr"])
        self.assertEqual(st.check_link({"relay": "ok", "queued": 0})["status"], "green")
if __name__ == "__main__": unittest.main()
