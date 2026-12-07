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
