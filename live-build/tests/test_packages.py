import unittest, subprocess
from pathlib import Path
B = Path(__file__).resolve().parents[1]
ADD = "curl jq zip unzip rsync iputils-ping traceroute ethtool mtr-tiny bind9-dnsutils smartmontools htop bubblewrap openssh-client firmware-linux-free".split()
class T(unittest.TestCase):
    def test_tools_added_to_every_profile_once(self):
        for f in ("slim", "lean", "standard"):
            names = [l.strip() for l in (B / f"profiles/{f}.list.chroot").read_text().splitlines() if l.strip() and not l.startswith("#")]
            for p in ADD: self.assertEqual(names.count(p), 1, f"{f}:{p}")
            for p in ("ntfs-3g", "exfatprogs", "network-manager", "python3-cryptography"): self.assertIn(p, names)
            self.assertNotIn("git", names); self.assertNotIn("openssh-server", names)
    def test_slimdown_hook_is_guarded_and_syntax_ok(self):
        h = B / "config/hooks/normal/0500-clouddesk-slimdown.hook.chroot"; t = h.read_text()
        self.assertEqual(subprocess.run(["sh", "-n", str(h)]).returncode, 0)
        self.assertIn("apt-get -s purge", t); self.assertIn("REFUSED", t)
        for k in ("network-manager", "lightdm", "ntfs-3g", "live-boot", "python3-cryptography"): self.assertIn(k, t.split("KEEP=")[1])
        self.assertIn("perl-base", t.split("KEEP=")[1]); self.assertNotIn("x11-xserver-utils purge", t)
if __name__ == "__main__": unittest.main()
