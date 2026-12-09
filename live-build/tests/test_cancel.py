import json, os, sys, tempfile, threading, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_admin_core as core
import clouddesk_link as L
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
PUB = base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
class Conn:
    def __init__(self, seqs): self.seqs = list(seqs); self.calls = []
    def request(self, m, path, data, headers, timeout):
        self.calls.append((m, path, headers.get("Authorization"))); return 200, json.dumps({"paired": True, "cancel_seq": self.seqs.pop(0)}).encode()
class CancelTests(unittest.TestCase):
    def test_cancel_kills_the_running_process_group_for_real(self):
        out = {}
        t = threading.Thread(target=lambda: out.update(core.run(["/bin/sh", "-c", "sleep 60 & sleep 60"], timeout=120))); t0 = time.time(); t.start(); time.sleep(0.6)
        core.cancel_running(); t.join(8); self.assertFalse(t.is_alive()); self.assertEqual(out.get("error"), "cancelled"); self.assertLess(time.time() - t0, 6)
    def test_later_commands_run_normally_after_a_cancel(self):
        core.cancel_running(); r = core.run(["/bin/echo", "hi"], timeout=10); self.assertEqual(r["exit"], 0)
    def test_panel_stop_still_wins_and_says_stopped(self):
        out = {}
        t = threading.Thread(target=lambda: out.update(core.run(["/bin/sleep", "60"], timeout=120))); t.start(); time.sleep(0.5); core.STOP.set()
        try: t.join(8); self.assertEqual(out.get("error"), "stopped")
        finally: core.STOP.clear()
    def test_link_watcher_baseline_then_cancel_only_on_increase(self):
        l = L.Link("https://relay.example", PUB); l.paired = True; c = Conn([4, 4, 5, 5]); g0 = core.CANCEL_GEN
        last = l.cancel_once(c, -1); self.assertEqual((last, core.CANCEL_GEN), (4, g0))
        last = l.cancel_once(c, last); self.assertEqual(core.CANCEL_GEN, g0)
        last = l.cancel_once(c, last); self.assertEqual((last, core.CANCEL_GEN), (5, g0 + 1))
        last = l.cancel_once(c, last); self.assertEqual(core.CANCEL_GEN, g0 + 1)
        self.assertTrue(all(x[2] == "Bearer " + l.id["secret"] for x in c.calls))
    def test_link_stays_up_after_cancel(self):
        l = L.Link("https://relay.example", PUB); l.paired = True; l.cancel_once(Conn([1, 2]), -1); self.assertFalse(l.stop); self.assertFalse((L.state_dir() / "link-stop").exists())
