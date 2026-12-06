import sys, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_repair as rp

def fake(table):
    calls = []
    def run(cmd, timeout=15):
        calls.append(cmd)
        for k, v in table.items():
            if k in " ".join(cmd): return 0, v
        return 0, ""
    return run, calls

class T(unittest.TestCase):
    def go(self, table, net=True, dns=True, lang="fr"):
        run, calls = fake(table)
        with mock.patch.object(rp, "_run", run), mock.patch.object(rp, "_tcp", lambda *a, **k: net), mock.patch.object(rp, "_dns", lambda *a, **k: dns), mock.patch.object(rp.time, "sleep", lambda s: None):
            return rp.run_playbook(lang), calls
    base = {"is-active": "active", "radio wifi": "enabled", "device": "wlan0:wifi:connected\n", "route": "default via 1.1.1.1"}
    def test_ok(self):
        r, _ = self.go(self.base); self.assertTrue(r["ok"]); self.assertEqual(r["steps"][-1]["code"], "ok")
    def test_hard_block(self):
        r, _ = self.go({**self.base, "rfkill": "Hard blocked: yes"}); self.assertEqual(r["steps"][0]["code"], "hard")
    def test_soft_block_fixed(self):
        r, c = self.go({**self.base, "rfkill list": "Soft blocked: yes"}); self.assertTrue(any("unblock" in x for x in map(" ".join, c))); self.assertTrue(r["steps"][0]["fixed"])
    def test_no_adapter_and_firmware(self):
        r, _ = self.go({**self.base, "device": "lo:loopback:unmanaged\n"}); self.assertEqual(r["steps"][-1]["code"], "noadapter")
        r, _ = self.go({**self.base, "device": "", "journalctl": "iwlwifi: Direct firmware load for iwlwifi-9000.ucode failed with error -2"}); self.assertIn("iwlwifi-9000.ucode", r["steps"][-1]["text"])
    def test_no_internet_and_dns(self):
        r, _ = self.go(self.base, net=False); self.assertEqual(r["steps"][-1]["code"], "noroute")
        r, _ = self.go({**self.base, "connection show": "Wired:eth0\n"}, dns=False); self.assertIn(r["steps"][-1]["code"], ("dnsfail", "dns"))
    def test_nm_restart_and_arabic(self):
        r, c = self.go({**self.base, "is-active": "inactive"}, lang="ar"); self.assertEqual(r["steps"][0]["code"], "nmdown"); self.assertIn("NetworkManager", r["text"]); self.assertIn("NetworkManager", r["text_fr"]); self.assertTrue(r["text_ar"])
    def test_nofix_mode_changes_nothing(self):
        run, calls = fake({**self.base, "rfkill list": "Soft blocked: yes", "is-active": "inactive"})
        with mock.patch.object(rp, "_run", run), mock.patch.object(rp, "_tcp", lambda *a, **k: True), mock.patch.object(rp, "_dns", lambda *a, **k: True):
            rp.run_playbook("fr", fix=False)
        self.assertFalse(any(x[0] == "sudo" for x in calls))
if __name__ == "__main__": unittest.main()
