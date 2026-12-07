import sys, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_repair as rp
LSPCI = "00:1f.6 Ethernet controller [0200]: Intel Corporation Ethernet Connection I219-V [8086:15bc]\n\tSubsystem: Dell X [1028:0001]\n\tKernel driver in use: e1000e\n\tKernel modules: e1000e\n03:00.0 Network controller [0280]: Realtek RTL8821CE 802.11ac [10ec:c821]\n\tSubsystem: Y [1a3b:1234]\n\tKernel modules: rtw_8821ce\n00:02.0 VGA compatible controller [0300]: Intel [8086:3e92]\n"
def fake(table):
    def run(cmd, timeout=15):
        for k, v in table.items():
            if k in " ".join(cmd): return 0, v
        return 1, ""
    return run
class T(unittest.TestCase):
    def rep(self, table):
        with mock.patch.object(rp, "_run", fake(table)): return rp.hardware_report()["text"]
    def test_lists_nics_and_flags_missing_driver(self):
        t = self.rep({"lspci": LSPCI, "lsusb": "Bus 001 Device 002: ID 0bda:8152 Realtek USB Ethernet\nBus 001 Device 001: ID 1d6b:0002 Linux root hub\n", "lsmod": "Module Size Used\ne1000e 1 0\nsnd 1 0\n", "ip": "lo UNKNOWN 0 <LOOPBACK>\nenp0s31f6 DOWN aa <BROADCAST>\n"})
        self.assertIn("[8086:15bc]", t); self.assertIn("Kernel driver in use: e1000e", t)
        self.assertIn("RTL8821CE", t); self.assertIn("PAS DE PILOTE CHARGE", t)
        self.assertIn("USB Ethernet", t); self.assertNotIn("root hub", t); self.assertIn("e1000e", t); self.assertIn("enp0s31f6 DOWN", t)
    def test_no_nic_prints_all_pci_and_advice(self):
        t = self.rep({"lspci": "00:02.0 VGA compatible controller [0300]: Intel [8086:3e92]\n00:14.0 USB controller [0c03]: Intel [8086:a36d]\n", "ip": "lo UNKNOWN 0 <LOOPBACK>\n"})
        self.assertIn("Aucune carte reseau PCI reconnue", t); self.assertIn("USB controller", t); self.assertIn("partage de connexion USB", t)
    def test_firmware_errors_are_shown_and_report_is_saved(self):
        import tempfile, os
        d = tempfile.mkdtemp()
        with mock.patch.object(rp, "_run", fake({"lspci": LSPCI, "journalctl": "iwlwifi 0000:03:00.0: Direct firmware load for iwlwifi-9000.ucode failed with error -2\nusb 1-1: new device\n"})):
            r = rp.hardware_report(os.path.join(d, "x/rapport.txt"))
        self.assertIn("Direct firmware load", r["text"]); self.assertNotIn("new device", r["text"]); self.assertTrue(os.path.exists(r["file"]))
    def test_boot_timing_is_in_the_report(self):
        t = self.rep({"analyze time": "Startup finished in 6.2s (kernel) + 31.0s (userspace) = 37.2s\ngraphical.target reached after 30s\n", "analyze blame": "12.1s apt-daily.service\n 8.0s NetworkManager.service\n", "ActiveEnterTimestampMonotonic": "9400000\n"})
        self.assertIn("Startup finished in 6.2s", t); self.assertIn("8.0s NetworkManager.service", t); self.assertIn("lien equipe actif 9.4 s apres le noyau", t)
        self.assertNotIn("graphical.target reached", t)
    def test_boot_timing_missing_tools_do_not_break_the_report(self):
        t = self.rep({"lspci": LSPCI}); self.assertIn("systemd-analyze indisponible", t); self.assertNotIn("lien equipe actif", t)
    def test_endpoint_and_button_present(self):
        a = (Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk/clouddesk_agent.py").read_text()
        h = (Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk/index.html").read_text()
        self.assertIn('op=="hwreport"', a); self.assertIn('id="sm-hw"', h); self.assertIn("Rapport matériel / تقرير الجهاز", h)
if __name__ == "__main__": unittest.main()
