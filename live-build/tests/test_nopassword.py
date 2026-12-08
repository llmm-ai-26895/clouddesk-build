"""No password prompt anywhere on the live system (lock, resume, user switch, polkit): static checks of the image source, plus the guard script run against a stubbed loginctl."""
import os, stat, subprocess, tempfile, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"

class T(unittest.TestCase):
    def test_logind_ignores_lid_suspend_and_idle(self):
        t = (R / "etc/systemd/logind.conf.d/50-clouddesk.conf").read_text()
        for k in ("HandleLidSwitch=ignore", "HandleLidSwitchExternalPower=ignore", "HandleLidSwitchDocked=ignore", "HandleSuspendKey=ignore", "HandleHibernateKey=ignore", "IdleAction=ignore"): self.assertIn(k, t)
    def test_sleep_targets_are_masked_by_an_executable_hook(self):
        h = B / "config/hooks/normal/0700-clouddesk-nosleep.hook.chroot"; t = h.read_text()
        for u in ("sleep.target", "suspend.target", "hibernate.target", "hybrid-sleep.target"): self.assertIn(u, t)
        self.assertIn("systemctl mask", t); self.assertTrue(h.stat().st_mode & stat.S_IXUSR); self.assertTrue(t.startswith("#!/bin/sh"))
        self.assertEqual(subprocess.run(["sh", "-n", str(h)]).returncode, 0)
    def test_lightdm_has_no_switch_or_guest_and_still_autologins(self):
        t = (R / "etc/lightdm/lightdm.conf.d/50-clouddesk-autologin.conf").read_text()
        self.assertIn("allow-user-switching=false", t); self.assertIn("allow-guest=false", t); self.assertIn("autologin-user=user", t)
    def test_power_manager_never_blanks_or_locks(self):
        t = (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-power-manager.xml").read_text()
        for k in ('dpms-enabled" type="bool" value="false"', 'lock-screen-suspend-hibernate" type="bool" value="false"', 'blank-on-ac" type="int" value="0"', 'lid-action-on-battery" type="uint" value="0"'): self.assertIn(k, t)
    def test_no_screen_locker_is_installed_in_any_profile(self):
        for prof in ("lean", "slim", "standard"):
            names = (B / "profiles" / f"{prof}.list.chroot").read_text().split()
            for bad in ("xscreensaver", "xfce4-screensaver", "light-locker", "gnome-screensaver", "i3lock", "slock"): self.assertNotIn(bad, names)
    def test_polkit_rule_is_only_for_the_local_active_live_user(self):
        t = (R / "etc/polkit-1/rules.d/49-clouddesk-nopassword.rules").read_text()
        self.assertIn('subject.user == "user"', t); self.assertIn("subject.local", t); self.assertIn("subject.active", t); self.assertIn("polkit.Result.YES", t); self.assertNotIn("Result.AUTH", t)
    def test_xflock4_still_never_locks(self): self.assertIn("exit 0", (R / "usr/local/bin/xflock4").read_text())
    def _run_guard(self, sessions):
        """sessions: {id: (Class, State)}. Returns the loginctl calls the guard made in one pass (the loop is cut after the first full pass)."""
        d = Path(tempfile.mkdtemp()); log = d / "calls"
        lines = "\n".join(f"{i} 1000 user seat0 tty1" for i in sessions)
        cases = "\n".join(f'  "show-session {i} -p Class --value") echo {c};;\n  "show-session {i} -p State --value") echo {s};;' for i, (c, s) in sessions.items())
        (d / "loginctl").write_text(f'#!/bin/sh\ncase "$*" in\n  "list-sessions --no-legend") cat <<X\n{lines}\nX\n;;\n{cases}\n  *) echo "$*" >> {log};;\nesac\n'); os.chmod(d / "loginctl", 0o755)
        for n in ("logger", "systemctl"): (d / n).write_text(f'#!/bin/sh\necho "{n} $*" >> {log}\n'); os.chmod(d / n, 0o755)
        (d / "sleep").write_text(f'#!/bin/sh\necho x >> {d}/n\n[ $(wc -l < {d}/n) -ge 6 ] && kill -TERM $PPID\nexit 0\n'); os.chmod(d / "sleep", 0o755)
        g = (R / "usr/local/bin/clouddesk-session-guard").read_text().replace("/run/clouddesk-session-guard.stamps", str(d / "stamps"))
        (d / "guard.sh").write_text(g)
        subprocess.run(["sh", str(d / "guard.sh")], env={"PATH": f"{d}:/usr/bin:/bin"}, timeout=20, capture_output=True)
        return log.read_text() if log.exists() else ""
    def test_guard_hands_the_screen_back_when_a_greeter_covers_a_live_session(self):
        out = self._run_guard({"c1": ("user", "active"), "c2": ("greeter", "active")})
        self.assertIn("activate c1", out); self.assertIn("unlock-session c1", out); self.assertNotIn("restart lightdm", out)
    def test_guard_still_restarts_lightdm_when_only_a_greeter_exists(self):
        out = self._run_guard({"c2": ("greeter", "active")}); self.assertIn("systemctl restart lightdm", out); self.assertNotIn("activate", out)
    def test_guard_does_nothing_in_normal_state(self):
        self.assertEqual(self._run_guard({"c1": ("user", "active")}).strip(), "")
if __name__ == "__main__": unittest.main()
