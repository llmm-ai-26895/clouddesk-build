"""Activation code on the link side: the one-shot file is sent once as pair_code, deleted after any answer, and a wrong or missing code never loops."""
import io, json, sys, tempfile, unittest, urllib.error
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_link as L

def mk(td):
    lk = L.Link.__new__(L.Link); lk.paired = False; lk.fresh = False; lk.stop = False; lk.wait = 1
    lk.id = {"machine_id": "mach-test1", "secret": "s" * 40}; lk.status = {"relay": "connecting", "linked": False, "pair_code": None, "registered": False, "pending_until": None, "actions": []}
    lk.relay = "http://x"; return lk
def err(code, msg): return urllib.error.HTTPError("http://x", code, "e", {}, io.BytesIO(json.dumps({"error": msg}).encode()))

class T(unittest.TestCase):
    def setUp(self):
        self.td = Path(tempfile.mkdtemp()); p = mock.patch.object(L, "state_dir", lambda: self.td); p.start(); self.addCleanup(p.stop)
        a = mock.patch.object(L, "audit", lambda *a, **k: None); a.start(); self.addCleanup(a.stop)
    def test_code_from_file_is_sent_then_file_deleted_and_pending_recorded(self):
        (self.td / "activation-code").write_text("12345678\n"); lk = mk(self.td); sent = []
        lk.write_status = lambda **kw: lk.status.update(kw)
        lk._http = lambda m, p, b=None, timeout=40: (sent.append(b), (200, json.dumps({"ok": True, "paired": False, "pending": True, "pending_until": 2000000}).encode()))[1]
        lk.register(); self.assertEqual(sent[0]["pair_code"], "12345678"); self.assertFalse((self.td / "activation-code").exists())
        self.assertTrue(lk.status["registered"]); self.assertEqual(lk.status["pending_until"], 2000.0); self.assertFalse(lk.paired)
    def test_no_file_sends_empty_code_and_paired_machine_reconnects(self):
        lk = mk(self.td); sent = []; lk.write_status = lambda **kw: lk.status.update(kw)
        lk._http = lambda m, p, b=None, timeout=40: (sent.append(b), (200, json.dumps({"ok": True, "paired": True, "grant_until": 0}).encode()))[1]
        with mock.patch.object(L.autonomy, "start_session_default"): lk.register()
        self.assertEqual(sent[0]["pair_code"], ""); self.assertTrue(lk.paired)
    def test_malformed_file_is_ignored(self):
        (self.td / "activation-code").write_text("12ab5678"); self.assertEqual(mk(self.td)._code(), "")
    def test_wrong_or_expired_code_deletes_file_asks_for_a_new_one_and_does_not_loop(self):
        for status in (403, 410):
            (self.td / "activation-code").write_text("12345678\n"); lk = mk(self.td); lk.write_status = lambda **kw: lk.status.update(kw); n = []
            def http(m, p, b=None, timeout=40):
                n.append(p)
                if p == "/machine/register": raise err(status, "code not valid")
                raise err(404, "unknown")
            lk._http = http
            with self.assertRaises(L.NeedCode): lk.register()
            self.assertEqual(lk.status["relay"], "needcode"); self.assertFalse(lk.status["registered"]); self.assertFalse((self.td / "activation-code").exists())
            self.assertEqual(n.count("/machine/register"), 1)
    def test_code_needed_but_machine_already_pending_resumes_without_a_code(self):
        lk = mk(self.td); lk.write_status = lambda **kw: lk.status.update(kw)
        def http(m, p, b=None, timeout=40):
            if p == "/machine/register": raise err(400, "code needed")
            return 200, json.dumps({"paired": False, "revoked": False, "pending": True, "pending_until": 5000}).encode()
        lk._http = http; lk.register(); self.assertTrue(lk.status["registered"]); self.assertEqual(lk.status["pending_until"], 5.0)
    def test_code_needed_and_unknown_machine_waits_for_a_new_code(self):
        lk = mk(self.td); lk.write_status = lambda **kw: lk.status.update(kw)
        def http(m, p, b=None, timeout=40):
            if p == "/machine/register": raise err(400, "code needed")
            return 200, json.dumps({"paired": False, "revoked": False}).encode()
        lk._http = http
        with self.assertRaises(L.NeedCode): lk.register()
        self.assertEqual(lk.status["relay"], "needcode")
    def test_revoked_still_means_revoked(self):
        lk = mk(self.td); lk._http = lambda *a, **k: (_ for _ in ()).throw(err(403, "revoked"))
        with self.assertRaises(ValueError): lk.register()
    def test_loop_waits_locally_while_a_code_is_needed(self):
        lk = mk(self.td); lk.status["relay"] = "needcode"; calls = []; lk.write_status = lambda **kw: lk.status.update(kw)
        lk._http = lambda *a, **k: calls.append(a) or (200, b"{}")
        with mock.patch.object(L.time, "sleep"): lk.run(max_loops=3)
        self.assertEqual(calls, [])
class Wiring(unittest.TestCase):
    def test_panel_and_agent_carry_the_code_and_state_the_waiting_window(self):
        d = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"; h = (d / "index.html").read_text(); a = (d / "clouddesk_agent.py").read_text()
        for k in ('id="sm-code"', 'relay==="needcode"', "d.pending_until", "/^\\d{8}$/", "WhatsApp"): self.assertIn(k, h)
        self.assertNotIn("accord dans l’application", h); self.assertIn('code=str(payload.get("code") or "")', a); self.assertIn('"pending_until"', a)
        self.assertNotIn("randbelow", (d / "clouddesk_link.py").read_text())   # no self-made pairing code any more
if __name__ == "__main__": unittest.main()
