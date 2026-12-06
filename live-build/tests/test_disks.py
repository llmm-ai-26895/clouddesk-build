import unittest
from pathlib import Path
R = Path(__file__).resolve().parents[1] / "config/includes.chroot"
class T(unittest.TestCase):
    def test_polkit_rule_is_narrow(self):
        t = "\n".join(l for l in (R / "etc/polkit-1/rules.d/50-clouddesk-disks.rules").read_text().splitlines() if not l.strip().startswith("//"))
        self.assertIn("filesystem-mount-system", t); self.assertIn('subject.user == "user"', t); self.assertIn("subject.active", t)
        for bad in ("modify-device", "format", "encrypted", "rescan", "loop-setup", "ata-smart", "partition"): self.assertNotIn(bad, t)
    def conf(self):
        import configparser
        c = configparser.ConfigParser(interpolation=None, delimiters=("=",)); c.optionxform = str
        c.read_string((R / "etc/udisks2/mount_options.conf").read_text()); return c["defaults"]
    def test_ntfs_is_always_readonly_for_both_udisks_generations(self):
        d = self.conf()
        self.assertEqual(d["ntfs_drivers"], "ntfs,ntfs3")
        for k in ("ntfs_defaults", "ntfs:ntfs_defaults", "ntfs:ntfs3_defaults"):
            self.assertTrue(d[k].startswith("ro,"), k)
        self.assertIn("norecover", d["ntfs:ntfs_defaults"]); self.assertNotIn("norecover", d["ntfs:ntfs3_defaults"])
        self.assertNotIn("rw", d["ntfs:ntfs3_defaults"].split(","))
    def test_ntfs3g_installed(self):
        for f in ("slim", "lean", "standard"): self.assertIn("ntfs-3g", (Path(__file__).resolve().parents[1] / f"profiles/{f}.list.chroot").read_text().split())
    def test_panel_says_windows_read_only(self):
        self.assertIn("lecture seule", (R / "usr/local/lib/clouddesk/index.html").read_text())
if __name__ == "__main__": unittest.main()
