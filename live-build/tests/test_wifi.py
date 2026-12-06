import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_agent as agent

SCAN = "*:Home\\:Net:80:WPA2\n :Cafe:55:--\n :Home\\:Net:40:WPA2\n ::70:WPA2\n :Strong:90:WPA2 WPA3\n"
class WifiTests(unittest.TestCase):
    def test_scan_parses_escaped_colons_dedupes_sorts_and_drops_hidden(self):
        def fake(cmd, timeout=20, inp=None): return (0, SCAN) if "list" in cmd else (0, "")
        with patch.object(agent, "_run", fake):
            r = agent.wifi_scan()
        self.assertTrue(r["ok"])
        self.assertEqual([n["ssid"] for n in r["networks"]], ["Strong", "Home:Net", "Cafe"])
        self.assertTrue([n for n in r["networks"] if n["ssid"] == "Home:Net"][0]["active"])
    def test_scan_failure_reports_error(self):
        with patch.object(agent, "_run", lambda *a, **k: (127, "")):
            self.assertFalse(agent.wifi_scan()["ok"])
    def test_connect_password_goes_by_stdin_not_argv(self):
        seen = {}
        def fake(cmd, timeout=20, inp=None): seen["cmd"], seen["inp"] = cmd, inp; return 0, ""
        with patch.object(agent, "_run", fake):
            r = agent.wifi_connect("Home", "s3cretpass")
        self.assertTrue(r["ok"]); self.assertNotIn("s3cretpass", " ".join(seen["cmd"])); self.assertEqual(seen["inp"], "s3cretpass\n"); self.assertIn("--ask", seen["cmd"])
    def test_connect_open_network_no_password(self):
        seen = {}
        def fake(cmd, timeout=20, inp=None): seen["cmd"], seen["inp"] = cmd, inp; return 0, ""
        with patch.object(agent, "_run", fake): agent.wifi_connect("Cafe", "")
        self.assertIsNone(seen["inp"]); self.assertNotIn("--ask", seen["cmd"])
    def test_connect_rejects_bad_input(self):
        for ssid, pw in (("", ""), ("a" * 40, ""), ("x\ny", ""), ("Home", "short"), ("Home", "p" * 64), ("Home", "ok\nok12345"), (5, ""), ("Home", None)):
            with patch.object(agent, "_run", lambda *a, **k: (0, "")):
                self.assertFalse(agent.wifi_connect(ssid, pw)["ok"], (ssid, pw))
    def test_failure_message_never_echoes_password(self):
        with patch.object(agent, "_run", lambda *a, **k: (4, "Error: password s3cretpass wrong")):
            r = agent.wifi_connect("Home", "s3cretpass")
        self.assertNotIn("s3cretpass", str(r))
    def test_local_wifi_rejects_unknown_ops_and_extra_keys(self):
        for p in ({"op": "x"}, {"op": "scan", "a": 1}, {"op": "connect", "ssid": "a"}, {}):
            self.assertEqual(agent.local_wifi(p)[0], 400)
    def test_wifi_is_not_a_remote_tool(self):
        import clouddesk_admin_tools as t
        self.assertFalse([k for k in t.TOOLS if "wifi" in k])
    def test_diag_reports_network_adapters_with_driver_and_firmware_errors(self):
        pci = "00:14.3 Network controller [0280]: Intel Corporation Wi-Fi 6 AX201 [8086:a0f0]\n\tSubsystem: X\n\tKernel driver in use: iwlwifi\n00:02.0 VGA compatible controller [0300]: Intel\n\tKernel driver in use: i915\n"
        k = "iwlwifi 0000:00:14.3: Direct firmware load for iwlwifi-so-a0-gf-a0-89.ucode failed with error -2\nusb 1-1: new device\n"
        def fake(cmd, timeout=20, inp=None):
            if cmd[0].endswith("lspci"): return 0, pci
            if cmd[0].endswith("journalctl"): return 0, k
            return 0, ""
        with patch.object(agent, "_run", fake):
            d = agent.wifi_diag()
        self.assertEqual(len(d["adapters"]), 1); self.assertIn("iwlwifi", d["adapters"][0]); self.assertNotIn("i915", str(d["adapters"]))
        self.assertEqual(len(d["firmware_msgs"]), 1)
    def test_open_network_marked_open(self):
        with patch.object(agent, "_run", lambda cmd, timeout=20, inp=None: (0, " :Cafe:55:--\n") if "list" in cmd else (0, "")):
            self.assertEqual(agent.wifi_scan()["networks"][0]["security"], "open")
if __name__ == "__main__": unittest.main()
