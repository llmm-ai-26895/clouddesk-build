import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_link as L

class VerifierTests(unittest.TestCase):
    def mk(self, t=1000.0): return L.Verifier("s3cret", clock=lambda: t)
    def req(self, rid="a", ts=1000, tool="system_status", args=None, secret="s3cret"):
        args = args or {}; return {"id": rid, "ts": ts, "tool": tool, "args": args, "sig": L.sign(secret, rid, ts, tool, args)}
    def test_good_then_replay(self):
        v = self.mk(); self.assertIsNone(v.check(self.req())); self.assertEqual(v.check(self.req()), "replay")
    def test_bad_signature_and_tamper(self):
        v = self.mk(); self.assertEqual(v.check(self.req(secret="other")), "bad signature")
        r = self.req(tool="apt_upgrade"); r["tool"] = "apt_install"; self.assertEqual(v.check(r), "bad signature")
    def test_stale_and_future(self):
        v = self.mk(); self.assertEqual(v.check(self.req(ts=500)), "stale"); self.assertEqual(v.check(self.req(rid="b", ts=2000)), "stale")
    def test_no_shell_tool_exists(self):
        v = self.mk(); self.assertEqual(v.check(self.req(tool="run_command", args={"command": "id"})), "unknown tool")
    def test_malformed(self):
        self.assertEqual(self.mk().check({"id": "x"}), "malformed")
    def test_identity_file_private_and_stable(self):
        a = L.load_identity(); b = L.load_identity(); self.assertEqual(a, b)
        self.assertEqual(oct((L.state_dir() / "link.json").stat().st_mode & 0o777), "0o600")
    def test_status_file_has_no_secret(self):
        import clouddesk_agent as ag
        (L.state_dir() / "link-state.json").write_text('{"relay":"ok","pair_code":"123456","secret":"x","actions":[]}')
        ag.LINK_STATE = L.state_dir(); self.assertNotIn("secret", ag.read_link_state())
if __name__ == "__main__": unittest.main()
