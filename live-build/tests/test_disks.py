import unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1] / "config/includes.chroot"
class T(unittest.TestCase):
    def test_polkit_rule_is_narrow(self):
        t = "\n".join(l for l in (R / "etc/polkit-1/rules.d/50-clouddesk-disks.rules").read_text().splitlines() if not l.strip().startswith("//"))
        self.assertIn("filesystem-mount-system", t); self.assertIn('subject.user == "user"', t); self.assertIn("subject.active", t)
        for bad in ("modify-device", "format", "encrypted", "rescan", "loop-setup", "ata-smart", "partition"): self.assertNotIn(bad, t)
    def test_ntfs_is_always_readonly(self):
        t = (R / "etc/udisks2/mount_options.conf").read_text()
        for k in ("ntfs_defaults", "ntfs3_defaults", "ntfs-3g_defaults"):
            line = [l for l in t.splitlines() if l.startswith(k + "=")][0]; self.assertTrue(line.split("=", 1)[1].startswith("ro,"))
    def test_ntfs3g_installed_and_preferred_with_norecover(self):
        for f in ("slim", "lean", "standard"): self.assertIn("ntfs-3g", (Path(__file__).resolve().parents[1] / f"profiles/{f}.list.chroot").read_text().split())
        t = (R / "etc/udisks2/mount_options.conf").read_text()
        self.assertIn("ntfs_drivers=ntfs-3g,ntfs3", t); self.assertIn("ntfs-3g_defaults=ro,norecover,", t)
    def test_panel_says_windows_read_only(self):
        self.assertIn("lecture seule", (R / "usr/local/lib/clouddesk/index.html").read_text())
if __name__ == "__main__": unittest.main()
