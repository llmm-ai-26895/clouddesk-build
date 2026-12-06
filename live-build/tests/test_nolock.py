import unittest, os
from pathlib import Path
R = Path(__file__).resolve().parents[1] / "config/includes.chroot"
class T(unittest.TestCase):
    def test_autologin_dropin(self):
        t = (R / "etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf").read_text()
        self.assertIn("autologin-user=user", t); self.assertIn("autologin-user-timeout=0", t)
    def test_no_lock_paths(self):
        self.assertIn("exit 0", (R / "usr/local/bin/xflock4").read_text())
        pm = (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-power-manager.xml").read_text()
        self.assertIn('lock-screen-suspend-hibernate" type="bool" value="false"', pm)
        self.assertIn('lid-action-on-ac" type="uint" value="0"', pm)
        lg = (R / "etc/systemd/logind.conf.d/50-clouddesk.conf").read_text()
        self.assertIn("HandleLidSwitch=ignore", lg); self.assertIn("IdleAction=ignore", lg)
    def test_watchdog_unit(self):
        self.assertIn("unlock-session", (R / "usr/local/bin/clouddesk-nolock").read_text())
        u = (R / "etc/systemd/user/clouddesk-nolock.service").read_text()
        self.assertIn("Restart=always", u)
        self.assertIn("clouddesk-nolock.service", (Path(__file__).resolve().parents[1] / "build-iso.sh").read_text())
if __name__ == "__main__": unittest.main()
