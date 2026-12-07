"""Real Link + the mock relay over real HTTP (keep-alive): faults must not lose or duplicate a command, a paired identity survives a restart
(the persistence case: pairing once per stick), and a revoked computer stops getting commands and can not register again."""
import json, os, sys, tempfile, threading, time, unittest, urllib.request, http.client
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk")); sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("CLOUDDESK_STATE", tempfile.mkdtemp())
import clouddesk_link as L, clouddesk_admin_core as core, clouddesk_admin_tools as tools, clouddesk_outbox as ob, clouddesk_autonomy as au
import mock_relay as M
from http.server import ThreadingHTTPServer
from unittest import mock

class Rel:
    def __init__(self):
        M.S.update({"machines": {}, "results": {}, "posts": [], "fault": {}}); M.S["q"] = M.queue.Queue()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), M.H); self.srv.daemon_threads = True; self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.url = f"http://127.0.0.1:{self.port}"
    def post(self, path, obj): return json.loads(urllib.request.urlopen(urllib.request.Request(self.url + path, data=json.dumps(obj).encode(), method="POST")).read() or b"{}")
    def get(self, path): return json.loads(urllib.request.urlopen(self.url + path).read() or b"{}")
    def close(self): self.srv.shutdown(); self.srv.server_close()

class T(unittest.TestCase):
    def setUp(self):
        core.STOP.clear(); core.STATE.mkdir(parents=True, exist_ok=True)
        for n in ("link.json", "link-stop", "result-outbox.json", "autonomy.json", "link-state.json"): (core.STATE / n).unlink(missing_ok=True)
        self.calls = []; self.rel = Rel()
        def status_stub(): self.calls.append(1); return "ok"
        self.p = mock.patch.dict(tools.TOOLS, {"system_status": status_stub}); self.p.start()
        self.q = mock.patch.object(L, "backoff_delay", return_value=0.05); self.q.start()
        self.links = []
    def tearDown(self):
        for l, th in self.links: l.stop = True
        for l, th in self.links: th.join(5)
        self.q.stop(); self.p.stop(); self.rel.close()
    def start(self):
        l = L.Link(self.rel.url, M.PUB, wait=1); th = threading.Thread(target=l.run, daemon=True); th.start(); self.links.append((l, th)); return l
    def machine(self):
        for _ in range(100):
            m = self.rel.get("/owner/machines")
            if m: return next(iter(m.items()))
            time.sleep(0.05)
        self.fail("link never registered")
    def pair(self):
        mid, info = self.machine(); self.rel.post("/owner/bind", {"code": info["code"]}); return mid
    def send(self, mid, rid): self.rel.post("/owner/send", {"machine_id": mid, "tool": "system_status", "args": {}, "id": rid})
    def wait_result(self, rid, t=15):
        end = time.time() + t
        while time.time() < end:
            r = self.rel.get("/owner/result/" + rid)
            if not r.get("pending"): return r
            time.sleep(0.03)
        return None

    def test_round_trip_is_fast_on_a_kept_alive_connection(self):
        l = self.start(); mid = self.pair(); lat = []
        self.assertIsNotNone(self.wait_result("warm") or (self.send(mid, "warm"), self.wait_result("warm"))[1])
        for i in range(20):
            t0 = time.time(); self.send(mid, f"f{i}"); r = self.wait_result(f"f{i}"); self.assertIsNotNone(r); lat.append(time.time() - t0)
        lat.sort(); self.assertLess(lat[len(lat) // 2], 0.5); self.assertLess(lat[-2], 1.5)   # loose bounds: a slow CI box must not fail it
        self.assertEqual(len(self.calls), 21); self.assertIsNotNone(l.conn.c)                   # still holding one open connection

    def test_faults_lose_no_result_and_run_no_command_twice(self):
        self.start(); mid = self.pair(); ids = [f"x{i}" for i in range(24)]
        for i, rid in enumerate(ids):
            if i % 4 == 1: self.rel.post("/owner/fault", {"lose_response": 1})      # relay stored it, the answer never came back
            if i % 4 == 2: self.rel.post("/owner/fault", {"result_500": 2})         # relay refused twice
            if i % 4 == 3: self.rel.post("/owner/fault", {"drop_poll": 1})          # connection cut during a poll
            self.send(mid, rid); self.assertIsNotNone(self.wait_result(rid, 20), rid)
        self.assertEqual(len(self.calls), len(ids))                                  # every command ran exactly once
        self.assertEqual(set(M.S["results"]), set(ids)); self.assertEqual(ob.pending(), 0)

    def test_paired_identity_survives_a_restart_without_a_new_tap(self):
        l = self.start(); mid = self.pair(); self.send(mid, "a1"); self.assertIsNotNone(self.wait_result("a1"))
        l.stop = True; self.links[0][1].join(5); ident = json.loads((core.STATE / "link.json").read_text())
        l2 = self.start()                                                            # same state dir = the persistence case
        for _ in range(100):
            if l2.paired: break
            time.sleep(0.05)
        self.assertTrue(l2.paired); self.assertFalse(l2.fresh); self.assertEqual(json.loads((core.STATE / "link.json").read_text()), ident)
        self.assertEqual(len(self.rel.get("/owner/machines")), 1)                  # no second pending machine, nothing to approve
        self.send(mid, "a2"); self.assertIsNotNone(self.wait_result("a2"))

    def test_a_new_identity_needs_a_new_tap(self):
        l = self.start(); mid = self.pair(); l.stop = True; self.links[0][1].join(5)
        (core.STATE / "link.json").unlink(); l2 = self.start(); time.sleep(0.6)
        self.assertFalse(l2.paired); self.assertEqual(len(self.rel.get("/owner/machines")), 2)

    def test_revoked_machine_gets_nothing_and_cannot_register_again(self):
        l = self.start(); mid = self.pair(); self.send(mid, "r1"); self.assertIsNotNone(self.wait_result("r1"))
        real=time.sleep
        with mock.patch.object(L.time, "sleep", side_effect=lambda s: real(0.05)):
            self.rel.post("/owner/revoke", {"machine_id": mid}); self.send(mid, "r2")
            for _ in range(100):
                if l.status.get("relay") == "revoked": break
                time.sleep(0.05)
            self.assertEqual(l.status.get("relay"), "revoked"); self.assertFalse(l.status.get("linked"))
            self.assertIsNone(self.wait_result("r2", 1.5)); self.assertEqual(len(self.calls), 1)   # the command was never delivered
        l.stop = True; self.links[0][1].join(5)
        ident = json.loads((core.STATE / "link.json").read_text())
        with self.assertRaises(urllib.error.HTTPError) as c: self.rel.post("/machine/register", {"machine_id": ident["machine_id"], "pair_code": "123456", "secret": ident["secret"]})
        self.assertEqual(c.exception.code, 403)

    def test_revoked_stick_after_reboot_shows_revoked_not_no_internet(self):
        l = self.start(); mid = self.pair(); l.stop = True; self.links[0][1].join(5)
        self.rel.post("/owner/revoke", {"machine_id": mid})
        real = time.sleep
        with mock.patch.object(L.time, "sleep", side_effect=lambda s: real(0.05)):
            l2 = self.start()
            for _ in range(100):
                if l2.status.get("relay") == "revoked": break
                time.sleep(0.05)
        self.assertEqual(l2.status.get("relay"), "revoked"); self.assertFalse(l2.paired)

    def test_backoff_caps_at_15_s_once_the_relay_has_answered(self):
        self.q.stop()
        try:
            for f in range(1, 12): self.assertLessEqual(L.backoff_delay(f, 15.0), 16.5); self.assertLessEqual(L.backoff_delay(f), 61.5)
            self.assertGreater(L.backoff_delay(8), 30)
        finally: self.q.start()
import urllib.error
if __name__ == "__main__": unittest.main()
