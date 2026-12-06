import os, sys, tempfile, time, threading, unittest, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ.setdefault("CLOUDDESK_STATE", tempfile.mkdtemp())
import clouddesk_link as L, clouddesk_admin_core as core, clouddesk_autonomy as au
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
K = Ed25519PrivateKey.generate()
PUB = base64.b64encode(K.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
def req(rid="a", tool="system_status"):
    ts = int(time.time()); return {"id": rid, "ts": ts, "tool": tool, "args": {}, "sig": base64.b64encode(K.sign(L.message(rid, ts, tool, {}))).decode()}
class T(unittest.TestCase):
    def setUp(self):
        core.STOP.clear(); (core.STATE / "link-stop").unlink(missing_ok=True)
        au._file().unlink(missing_ok=True)
    def test_command_before_pairing_is_rejected_then_accepted(self):
        l = L.Link("https://x.invalid", PUB)
        self.assertEqual(l.handle(req("p1"))["error"], "not paired")
        l.set_paired(fresh=True, grant_until=None)
        self.assertNotIn("error", l.handle(req("p2")))
    def test_autonomy_off_until_paired_and_fresh_pairing_turns_on(self):
        l = L.Link("https://x.invalid", PUB); self.assertFalse(au.is_on()); self.assertFalse(l.status["linked"])
        l.set_paired(fresh=True, grant_until=None); self.assertTrue(au.is_on()); self.assertTrue(l.status["linked"])
    def test_grant_expiry_caps_the_window(self):
        now = time.time(); au.set_on(now, grant_until=now + 600); self.assertTrue(au.is_on(now + 500)); self.assertFalse(au.is_on(now + 700))
        self.assertEqual(au.SESSION_HOURS, 12)
    def test_stop_is_durable_across_reboot_until_new_pairing(self):
        au.set_on(); au.set_off(); d = au.read(); d["boot"] = "another-boot"; au._write(d)   # simulate reboot inside the grant
        au.start_session_default(fresh=False); self.assertFalse(au.is_on())                  # old pairing seen again: stays off
        au.start_session_default(fresh=True); self.assertTrue(au.is_on())                    # a new pairing tap turns it on
    def test_no_new_tool_after_stop(self):
        l = L.Link("https://x.invalid", PUB); l.set_paired(fresh=True, grant_until=None)
        (core.STATE / "link-stop").write_text("1"); self.assertEqual(l.handle(req("s1"))["error"], "stopped")
    def test_stop_ends_running_command_quickly(self):
        threading.Timer(0.6, core.STOP.set).start(); t0 = time.time()
        r = core.run(["sleep", "30"], 60); self.assertEqual(r.get("error"), "stopped"); self.assertLess(time.time() - t0, 6)
    def test_apt_is_not_killed_by_stop(self):
        core.STOP.set(); r = core.run(["sh", "-c", "sleep 1; echo done", "apt-get"], 20)   # argv carries apt-get: protected
        self.assertEqual(r.get("exit"), 0)
    def test_pip_install_is_not_killed_by_stop(self):
        core.STOP.set(); r = core.run(["sh", "-c", "sleep 1; echo done", "pip"], 20); self.assertEqual(r.get("exit"), 0)
    def test_already_paired_register_caps_window_with_grant(self):
        l = L.Link("https://x.invalid", PUB); now = time.time()
        l._http = lambda *a, **k: (200, json.dumps({"ok": True, "paired": True, "grant_until": int((now + 600) * 1000)}).encode())
        l.register(); self.assertTrue(l.paired); self.assertTrue(au.is_on(now + 300)); self.assertFalse(au.is_on(now + 700))
    def test_timeout_still_kills_group(self):
        r = core.run(["sleep", "30"], 1); self.assertIn("timeout", r.get("error", ""))
if __name__ == "__main__": unittest.main()
