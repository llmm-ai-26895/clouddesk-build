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
    def test_pause_blocks_new_actions_but_not_chat_and_resume_restores(self):
        l = L.Link("https://x.invalid", PUB); l.set_paired(fresh=True, grant_until=None); pf = core.STATE / "link-pause"; pf.unlink(missing_ok=True)
        pf.write_text("1")
        try:
            self.assertEqual(l.handle(req("pa1"))["error"], "paused")
            self.assertEqual(l.handle(req("pa2", "chat"))["result"], "ok")                 # the person can still talk to the team
            pf.unlink(); self.assertNotIn("error", l.handle(req("pa3")))
        finally: pf.unlink(missing_ok=True)
    def test_one_action_at_a_time_and_running_state_shown_then_cleared(self):
        l = L.Link("https://x.invalid", PUB); l.set_paired(fresh=True, grant_until=None); seen = []; inside = []
        def slow(name, args): seen.append(json.loads((core.STATE / "link-state.json").read_text()).get("running")); inside.append(l.action_lock.locked()); return "ok"
        l.call_tool = slow
        l.handle(req("r1")); self.assertEqual(seen, ["system_status"]); self.assertEqual(inside, [True])
        self.assertIsNone(json.loads((core.STATE / "link-state.json").read_text()).get("running")); self.assertFalse(l.action_lock.locked())
    def test_pause_is_local_only_and_focus_stealing_is_prevented(self):
        R = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local"
        self.assertNotIn("pause", " ".join(L.tools.TOOLS))                                 # no remote tool can pause or resume
        a = (R / "lib/clouddesk/clouddesk_agent.py").read_text(); self.assertIn('("pause_ai","resume_ai")', a); self.assertIn('o["paused"]', a)
        self.assertIn("prevent_focus_stealing -n -t bool -s true", (R / "bin/clouddesk-dock").read_text())
        h = (R / "lib/clouddesk/index.html").read_text(); self.assertIn('id="sm-pause"', h); self.assertIn("L’IA exécute", h)
    def test_a_hello_signature_can_never_validate_as_a_command(self):
        n = "0123456789abcdef0123456789abcdef"; hello = K.sign(("cd-hello|" + n).encode())   # what the relay signs for the nonce challenge
        l = L.Link("https://x.invalid", PUB); l.set_paired(fresh=True, grant_until=None)
        for rid, ts, tool in (("cd-hello", int(time.time()), n), ("cd-hello", int(time.time()), "system_status"), (n, int(time.time()), "system_status")):
            r = {"id": rid, "ts": ts, "tool": tool, "args": {}, "sig": base64.b64encode(hello).decode()}
            self.assertEqual(l.handle(r)["error"], "bad signature")
        self.assertEqual(len(L.message("a", 1, "t", {}).split(b"|")), 4)          # a command message always has 4 fields: a 2-field hello cannot equal one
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
