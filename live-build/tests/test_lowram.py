import subprocess, unittest, sys
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
class Low(unittest.TestCase):
    def test_config_present(self):
        self.assertIn("vm.swappiness=100", (R / "etc/sysctl.d/99-clouddesk-lowram.conf").read_text())
        z = (R / "etc/default/zramswap").read_text(); self.assertIn("ALGO=zstd", z); self.assertIn("PERCENT=50", z)
        for f in ("slim", "lean", "standard"): self.assertEqual((B / f"profiles/{f}.list.chroot").read_text().split().count("zram-tools"), 1)
    def test_services_hook_only_disables_unneeded(self):
        h = B / "config/hooks/normal/0600-clouddesk-lowram.hook.chroot"; self.assertEqual(subprocess.run(["sh", "-n", str(h)]).returncode, 0)
        t = h.read_text(); body = t.split("for u in")[1].split(";")[0]
        for need in ("NetworkManager", "lightdm", "dbus", "polkit", "udisks", "zram", "clouddesk", "wpa"): self.assertNotIn(need, body)
        for off in ("bluetooth.service", "cron.service", "apt-daily.timer"): self.assertIn(off, body)
        self.assertIn("disable", t); self.assertNotIn("mask", t)
    def test_dock_profile_limits_firefox_memory(self):
        d = (R / "usr/local/bin/clouddesk-dock").read_text()
        for k in ("dom.ipc.processCount", "browser.cache.memory.capacity", "browser.tabs.unloadOnLowMemory"): self.assertIn(k, d)
    def test_report_has_memory_section(self):
        sys.path.insert(0, str(R / "usr/local/lib/clouddesk")); import clouddesk_repair as rp
        t = rp.hardware_report()["text"]; self.assertIn("Memoire", t); self.assertIn("RAM ", t)
if __name__ == "__main__": unittest.main()
