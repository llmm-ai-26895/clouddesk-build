"""Regression: the slim image booted to a login screen because live-config could not create the user (user-setup and sudo were missing)."""
import os, re, subprocess, tempfile, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
def pkgs(f): return {l.split()[0] for l in (B / "profiles" / f).read_text().splitlines() if l.strip() and not l.startswith("#")}
class T(unittest.TestCase):
    def test_every_profile_lists_user_setup_and_sudo(self):
        for f in ("slim.list.chroot", "lean.list.chroot", "standard.list.chroot"):
            self.assertTrue({"user-setup", "sudo"} <= pkgs(f), f)
    def test_boot_user_matches_autologin_and_no_noautologin(self):
        b = (B / "build-iso.sh").read_text(); u = re.search(r'bootappend-live "[^"]*username=([A-Za-z0-9_-]+)', b).group(1)
        self.assertIn("autologin-user=%s\n" % u, (R / "etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf").read_text())
        self.assertNotIn("noautologin", b); self.assertNotIn("nox11autologin", b)
    def fake_root(self, drop=None):
        d = Path(tempfile.mkdtemp()); r = d / "root"
        for rel, txt in {"etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf": (R / "etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf").read_text(),
                         "usr/share/xsessions/xfce.desktop": "x", "usr/lib/user-setup/user-setup-apply": "x", "usr/lib/live/config/0030-user-setup": "x",
                         "etc/sudoers": "x", "usr/lib/live/config/0040-sudo": "NOPASSWD"}.items():
            if rel == drop: continue
            (r / rel).parent.mkdir(parents=True, exist_ok=True); (r / rel).write_text(txt)
        pk = d / "pk"; pk.write_text("\n".join("%s\t1.0" % p for p in "user-setup sudo live-config live-boot lightdm lightdm-gtk-greeter xfce4-session xfce4-terminal task-xfce-desktop network-manager wpasupplicant firefox-esr ntfs-3g xdg-utils sensible-utils python3-cryptography".split()) + "\n"); return pk, r
    def run_v(self, pk, r): return subprocess.run(["sh", str(B / "verify-image.sh"), str(pk), str(r)], capture_output=True, text=True)
    def test_verify_image_accepts_a_good_image(self):
        pk, r = self.fake_root(); self.assertEqual(self.run_v(pk, r).returncode, 0)
    def test_verify_image_rejects_each_missing_piece(self):
        for drop in ("etc/sudoers", "usr/lib/user-setup/user-setup-apply", "etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf", "usr/share/xsessions/xfce.desktop"):
            pk, r = self.fake_root(drop); self.assertNotEqual(self.run_v(pk, r).returncode, 0, drop)
        pk, r = self.fake_root(); pk.write_text(pk.read_text().replace("user-setup\t1.0\n", "")); self.assertNotEqual(self.run_v(pk, r).returncode, 0)
    def test_workflow_runs_the_check(self):
        self.assertIn("verify-image.sh", (B.parent / ".github/workflows/build-iso.yml").read_text())
if __name__ == "__main__": unittest.main()
