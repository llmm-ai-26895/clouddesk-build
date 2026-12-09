import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_link as L

import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
RELAY=Ed25519PrivateKey.generate(); OTHER=Ed25519PrivateKey.generate()
PUB=base64.b64encode(RELAY.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)).decode()
class VerifierTests(unittest.TestCase):
    def mk(self, t=1000.0): return L.Verifier(L.load_pubkey(PUB), clock=lambda: t)
    def req(self, rid="a", ts=1000, tool="system_status", args=None, secret=None):
        args = args or {}; k = OTHER if secret == "other" else RELAY
        return {"id": rid, "ts": ts, "tool": tool, "args": args, "sig": base64.b64encode(k.sign(L.message(rid, ts, tool, args))).decode()}
    def test_good_then_replay(self):
        v = self.mk(); self.assertIsNone(v.check(self.req())); self.assertEqual(v.check(self.req()), "replay")
    def test_bad_signature_and_tamper(self):
        v = self.mk(); self.assertEqual(v.check(self.req(secret="other")), "bad signature")
        r = self.req(tool="apt_upgrade"); r["tool"] = "apt_install"; self.assertEqual(v.check(r), "bad signature")
    def test_stale_and_future(self):
        v = self.mk(); self.assertEqual(v.check(self.req(ts=500)), "stale"); self.assertEqual(v.check(self.req(rid="b", ts=2000)), "stale")
    def test_no_shell_tool_exists(self):
        v = self.mk(); self.assertEqual(v.check(self.req(tool="run_command", args={"command": "id"})), "unknown tool")
        self.assertIn("Mettre à jour", v.check(self.req(tool="apt_upgrade")))   # local-only: refused with a clear line, not run, not "unknown"
    def test_pubkey_must_be_32_bytes(self):
        with self.assertRaises(ValueError): L.load_pubkey(base64.b64encode(b"short").decode())
    def test_garbage_signature(self):
        r = self.req(); r["sig"] = "not base64!!"; self.assertEqual(self.mk().check(r), "bad signature")
    def test_canonical_form_is_compact_sorted_utf8(self):
        self.assertEqual(L.canonical_args({}), "{}")
        self.assertEqual(L.canonical_args({"b": ["x", "é"], "a": 1}), '{"a":1,"b":["x","é"]}')
        self.assertEqual(L.message("r1", 5, "t", {"z": True, "a": "ب"}), 'r1|5|t|{"a":"ب","z":true}'.encode("utf-8"))
    def test_malformed(self):
        self.assertEqual(self.mk().check({"id": "x"}), "malformed")
    def test_identity_file_private_and_stable(self):
        a = L.load_identity(); b = L.load_identity(); self.assertEqual(a, b)
        self.assertEqual(oct((L.state_dir() / "link.json").stat().st_mode & 0o777), "0o600")
    def test_status_file_has_no_secret(self):
        import clouddesk_agent as ag
        (L.state_dir() / "link-state.json").write_text('{"relay":"ok","pair_code":"123456","secret":"x","actions":[]}')
        ag.LINK_STATE = L.state_dir(); self.assertNotIn("secret", ag.read_link_state())


class LocalConsoleTests(unittest.TestCase):
    def setUp(self):
        import clouddesk_agent as ag, clouddesk_admin_core as core
        self.ag, self.core = ag, core; ag.LINK_STATE = L.state_dir()
    def test_tool_allowlist_and_extra_keys(self):
        self.assertEqual(self.ag.local_tool_call({"tool":"run_command","args":{"command":"id"}})[0],400)
        self.assertEqual(self.ag.local_tool_call({"tool":"system_status","args":{},"x":1})[0],400)
        self.assertEqual(self.ag.local_tool_call({"tool":"apt_install","args":{"nope":1}})[0],400)
    def test_local_confirm_flow_and_source_tag(self):
        import json
        c,o=self.ag.local_tool_call({"tool":"apt_install","args":{"packages":["Bad;"]}}); self.assertIn("invalid",o["result"])
        c,o=self.ag.local_tool_call({"tool":"apt_upgrade","args":{}}); j=json.loads(o["result"]); self.assertTrue(j["needs_confirmation"])
        c,o=self.ag.local_tool_call({"tool":"apt_upgrade","args":{"confirmation_id":"wrong"}}); self.assertIn("invalid",o["result"])
        log=(self.core.STATE/"admin-audit.log").read_text(); self.assertIn('"source": "local"',log); self.assertIn('"event": "local_tool"',log)
    def test_chat_outbox_and_log(self):
        self.ag.chat_outbox_add("bonjour"); (L.state_dir()/"chat-inbox.jsonl").write_text('{"t": 9999999999, "text": "salut"}\n')
        log=self.ag.chat_log(); self.assertEqual([m["text"] for m in log][-2:],["bonjour","salut"])
if __name__ == "__main__": unittest.main()


class RelayTimeTests(unittest.TestCase):
    """A wrong PC clock must not block control: freshness is judged by the relay's Date header (bounded to one day)."""
    def req(self, rid, ts):
        return {"id": rid, "ts": ts, "tool": "system_status", "args": {}, "sig": base64.b64encode(RELAY.sign(L.message(rid, ts, "system_status", {}))).decode()}
    def test_offset_makes_a_skewed_pc_accept_a_fresh_command(self):
        v = L.Verifier(L.load_pubkey(PUB), clock=lambda: 1000.0 + 3600)       # PC is one hour ahead
        self.assertEqual(v.check(self.req("a", 1000)), "stale")
        v.offset = -3600.0
        self.assertIsNone(v.check(self.req("b", 1000)))
    def test_offset_does_not_make_an_old_command_fresh(self):
        v = L.Verifier(L.load_pubkey(PUB), clock=lambda: 1000.0 + 3600); v.offset = -3600.0
        self.assertEqual(v.check(self.req("c", 500)), "stale"); self.assertEqual(v.check(self.req("d", 2000)), "stale")
    def test_conn_reads_the_date_header_and_link_applies_a_bounded_offset(self):
        import time as _t, unittest.mock as mock
        lk = L.Link.__new__(L.Link); lk.id = {"secret": "s"}; lk.v = L.Verifier(L.load_pubkey(PUB))
        class C:
            date = None
            def request(s, *a, **k): s.date = (_t.time() + 3600, _t.time()); return 200, b"{}"
        lk.conn = C()
        with mock.patch.object(L, "audit") as au: lk._http("GET", "/x")
        self.assertAlmostEqual(lk.v.offset, 0.0 + 3600, delta=2); au.assert_called_once()
        class Far(C):
            def request(s, *a, **k): s.date = (_t.time() + 5 * 86400, _t.time()); return 200, b"{}"
        lk.v.offset = 0.0; lk.conn = Far(); lk._http("GET", "/x"); self.assertEqual(lk.v.offset, 0.0)   # more than a day: ignored
        class NoDate(C):
            def request(s, *a, **k): return 200, b"{}"
        lk.v.offset = 7.0; lk.conn = NoDate(); lk._http("GET", "/x"); self.assertEqual(lk.v.offset, 7.0)
    def test_real_conn_parses_the_date_header(self):
        import http.server, threading, time as _t
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(s):
                s.send_response_only(200); s.send_header("Date", "Tue, 08 Dec 2026 11:00:00 GMT"); s.send_header("Content-Length", "2"); s.end_headers(); s.wfile.write(b"{}")
            def log_message(s, *a): pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = L._Conn("http://127.0.0.1:%d" % srv.server_address[1]); c.request("GET", "/", None, {}, 5)
            self.assertEqual(c.date[0], 1796727600.0); self.assertAlmostEqual(c.date[1], _t.time(), delta=5)
        finally: srv.shutdown()
