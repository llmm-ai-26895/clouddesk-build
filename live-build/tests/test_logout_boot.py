import os, subprocess, tempfile, unittest, stat
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
HOOK = B / "config/hooks/normal/9000-clouddesk-bootmenu.hook.binary"
class Boot(unittest.TestCase):
    def run_hook(self, d):
        return subprocess.run(["sh", str(HOOK)], env=dict(os.environ, CLOUDDESK_BINARY_DIR=str(d)), capture_output=True, text=True)
    def layout(self):
        d = Path(tempfile.mkdtemp()); (d / "isolinux").mkdir(); (d / "boot/grub").mkdir(parents=True)
        (d / "isolinux/isolinux.cfg").write_text("default vesamenu.c32\nprompt 0\ntimeout 0\n")
        (d / "isolinux/live.cfg").write_text("label live-amd64\n\tmenu label ^Live system (amd64)\n\tmenu default\n\tlinux /l\n\tappend boot=live locales=fr_CA.UTF-8 keyboard-layouts=us\n")
        (d / "boot/grub/grub.cfg").write_text('set default=0\nset timeout=-1\nmenuentry "Live system (amd64)" {\n linux /l boot=live locales=fr_CA.UTF-8 keyboard-layouts=us\n}\n')
        return d
    def test_auto_timeout_five_seconds_french_default_idempotent(self):
        d = self.layout(); self.assertEqual(self.run_hook(d).returncode, 0); self.assertEqual(self.run_hook(d).returncode, 0)
        self.assertEqual((d / "isolinux/isolinux.cfg").read_text().count("timeout 50"), 1)
        g = (d / "boot/grub/grub.cfg").read_text(); self.assertIn("set timeout=5", g); self.assertNotIn("timeout=-1", g); self.assertEqual(g.count("clouddesk-alt"), 1)
        live = (d / "isolinux/live.cfg").read_text(); self.assertLess(live.index("fran"), live.index("clouddesk-alt")); self.assertIn("menu default", live.split("clouddesk-alt")[0])
        self.assertIn("locales=fr_CA", live.split("clouddesk-alt")[0]); self.assertIn("ar_SA", live.split("clouddesk-alt")[1])
class Safe(unittest.TestCase):
    layout = Boot.layout; run_hook = Boot.run_hook
    def test_safe_entry_added_once_not_default_with_flag(self):
        d = self.layout(); self.run_hook(d); self.run_hook(d)
        live = (d / "isolinux/live.cfg").read_text(); g = (d / "boot/grub/grub.cfg").read_text()
        self.assertEqual(live.count("label clouddesk-safe"), 1); self.assertEqual(g.count("# clouddesk-safe"), 1)
        safe = live.split("label clouddesk-safe")[1]; self.assertIn("clouddesk.safe=1", safe); self.assertNotIn("menu default", safe); self.assertIn("locales=fr_CA", safe)
        gs = g.split("# clouddesk-safe")[1]; self.assertIn("clouddesk.safe=1", gs); self.assertIn("Mode sur, sans equipe", gs)
        self.assertEqual(live.split("label clouddesk-safe")[0].count("clouddesk.safe"), 0); self.assertEqual(g.split("# clouddesk-safe")[0].count("clouddesk.safe"), 0)  # other entries untouched
        self.assertIn("menu default", live.split("clouddesk-alt")[0])
    def test_link_unit_and_script_honour_safe_mode(self):
        self.assertIn("ConditionKernelCommandLine=!clouddesk.safe", (R / "etc/systemd/system/clouddesk-link.service").read_text())
        d = Path(tempfile.mkdtemp()); cl = d / "cmdline"; cl.write_text("boot=live quiet clouddesk.safe=1\n"); med = d / "m"; med.mkdir(); (med / "clouddesk-relay.conf").write_text("https://x.invalid\n")
        r = subprocess.run(["sh", str(R / "usr/local/bin/clouddesk-link")], env=dict(os.environ, CLOUDDESK_CMDLINE=str(cl), CLOUDDESK_MEDIUM_DIR=str(med)), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0); self.assertIn("safe mode", r.stderr)
        cl.write_text("boot=live quiet\n")
        r = subprocess.run(["sh", str(R / "usr/local/bin/clouddesk-link")], env=dict(os.environ, CLOUDDESK_CMDLINE=str(cl), CLOUDDESK_MEDIUM_DIR=str(med)), capture_output=True, text=True, timeout=10)
        self.assertNotIn("safe mode", r.stderr)
class Guard(unittest.TestCase):
    def test_guard_script_and_unit(self):
        s = R / "usr/local/bin/clouddesk-session-guard"; self.assertEqual(subprocess.run(["sh", "-n", str(s)]).returncode, 0)
        t = s.read_text(); self.assertIn("greeter", t); self.assertIn("-lt 3", t); self.assertEqual(t.count("show-session"), 4); self.assertIn("systemctl restart lightdm", t); self.assertIn("HAS_USER\" = 0", t)
        u = (R / "etc/systemd/system/clouddesk-session-guard.service").read_text(); self.assertIn("Restart=always", u); self.assertIn("WantedBy=multi-user.target", u)
        self.assertIn("session-guard.service", (B / "build-iso.sh").read_text())
    def test_a_closing_user_session_does_not_hold_the_guard_back(self):
        d = Path(tempfile.mkdtemp()); calls = d / "calls"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("sleep", "exit 0"); stub("systemctl", 'echo "$@" >> %s' % calls); stub("logger", "exit 0")
        # c1 = the logged-out session still closing (about 90 s), c2 = the greeter
        stub("loginctl", 'case "$1" in list-sessions) printf "c1 1000 user seat0\\nc2 110 lightdm seat0\\n";; show-session) case "$2:$4" in c1:Class) echo user;; c1:State) echo %s;; c2:Class) echo greeter;; *) echo online;; esac;; esac' % "$STATE1")
        t = (R / "usr/local/bin/clouddesk-session-guard").read_text().replace("/run/clouddesk-session-guard.stamps", str(d / "st")).replace("while :; do", "for _i in 1 2; do")
        sc = d / "g.sh"; sc.write_text(t)
        subprocess.run(["sh", str(sc)], env=dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], STATE1="closing"), check=True)
        self.assertIn("restart lightdm", calls.read_text())                # closing session ignored: back to the desktop
        calls.unlink()
        subprocess.run(["sh", str(sc)], env=dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], STATE1="active"), check=True)
        self.assertFalse(calls.exists())                                   # a really active user session: never touched
    def test_guard_logic_with_stub_commands(self):
        d = Path(tempfile.mkdtemp()); calls = d / "calls"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("sleep", "exit 0"); stub("systemctl", 'echo "$@" >> %s' % calls)
        stub("loginctl", 'case "$1" in list-sessions) printf "c1 0 gdm seat0\\n";; show-session) echo greeter;; esac')
        t = (R / "usr/local/bin/clouddesk-session-guard").read_text().replace("/run/clouddesk-session-guard.stamps", str(d / "st")).replace("while :; do", "for _i in 1 2 3 4 5 6; do")
        sc = d / "g.sh"; sc.write_text(t)
        subprocess.run(["sh", str(sc)], env=dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"]), check=True)
        self.assertEqual(calls.read_text().count("restart lightdm"), 3)    # rate limited: 6 greeter sightings, 3 restarts
        stub("loginctl", 'case "$1" in list-sessions) printf "c1 0 u seat0\\n";; show-session) echo user;; esac'); calls.unlink()
        subprocess.run(["sh", str(sc)], env=dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"]), check=True)
        self.assertFalse(calls.exists())                                   # normal session: never touched
class Ascii(unittest.TestCase):
    layout = Boot.layout; run_hook = Boot.run_hook
    def test_menu_titles_ascii_only_and_failsafe_relabelled(self):
        d = self.layout()
        with open(d / "isolinux/live.cfg", "a") as f: f.write("label live-amd64-failsafe\n\tmenu label ^Live system (amd64 fail-safe mode)\n\tlinux /l\n\tappend boot=live noapic locales=fr_CA.UTF-8 keyboard-layouts=us\n")
        with open(d / "boot/grub/grub.cfg", "a") as f: f.write('menuentry "Live system (amd64 fail-safe mode)" {\n linux /l boot=live noapic locales=fr_CA.UTF-8\n}\n')
        self.assertEqual(self.run_hook(d).returncode, 0); self.assertEqual(self.run_hook(d).returncode, 0)
        live = (d / "isolinux/live.cfg").read_text(); g = (d / "boot/grub/grub.cfg").read_text()
        import re
        titles = re.findall(r"^\s*menu label (.*)$", live, re.M) + re.findall(r'^menuentry "([^"]*)"', g, re.M)
        self.assertEqual(len(titles), 8)
        for t in titles: self.assertTrue(t.isascii(), t)
        for want in ("^Demarrer en francais / Start in French", "^Demarrer en arabe / Start in Arabic", "^Mode sur, sans equipe / Safe mode, no team", "Mode compatibilite / Compatibility mode (fail-safe)"): self.assertIn(want, live)
        self.assertIn('menuentry "Demarrer en arabe / Start in Arabic"', g); self.assertIn("Compatibility mode (fail-safe)", g); self.assertNotIn("Live system", live + g)
        self.assertIn("noapic", live.split("Compatibility mode")[1])    # same boot options kept
        self.assertTrue(self.run_hook(d).stdout == "" )
    def test_hook_source_has_no_non_ascii_labels(self):
        for line in HOOK.read_text(encoding="utf-8").splitlines():
            if "menu label" in line or "menuentry" in line: self.assertTrue(line.isascii(), line)

if __name__ == "__main__": unittest.main()
