import os, subprocess, tempfile, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
S = R / "usr/local/bin/clouddesk-dock"
class Dock(unittest.TestCase):
    def test_static(self):
        self.assertEqual(subprocess.run(["sh", "-n", str(S)]).returncode, 0)
        self.assertIn("clouddesk-dock", (R / "etc/xdg/autostart/clouddesk-kiosk.desktop").read_text())
        for f in ("slim", "lean", "standard"):
            names = (B / f"profiles/{f}.list.chroot").read_text().split()
            self.assertIn("wmctrl", names); self.assertIn("x11-utils", names)
        h = (R / "usr/local/lib/clouddesk/index.html").read_text()
        self.assertIn("body.dock", h); self.assertIn('indexOf("dock=1")', h)
        a = (R / "usr/local/lib/clouddesk/clouddesk_agent.py").read_text(); self.assertIn("--ensure-server", a)
    def test_places_window_right_quarter_without_titlebar_and_relaunches(self):
        d = Path(tempfile.mkdtemp()); log = d / "log"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("xrandr", 'echo "   1366x768     60.00*+"'); stub("sleep", "exit 0")
        stub("wmctrl", 'case "$1" in -l) echo "0x01 0 host CloudDesk Live";; *) echo wmctrl "$@" >> %s;; esac' % log)
        stub("xprop", 'echo xprop "$@" >> %s' % log); stub("xfconf-query", 'echo xfconf "$@" >> %s' % log)
        stub("firefox-esr", 'echo fx "$@" >> %s' % log)
        t = S.read_text().replace("/usr/local/bin/clouddesk-agent --ensure-server >/dev/null 2>&1 || true", "true").replace("/usr/local/bin/clouddesk-agent --ensure-server || exit 1", "true").replace('$HOME/.cache', str(d) + "/cache").replace("while :; do", "for _i in 1 2; do")
        sc = d / "dock.sh"; sc.write_text(t)
        env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d))
        self.assertEqual(subprocess.run(["sh", str(sc)], env=env, timeout=20).returncode, 0)
        l = log.read_text()
        self.assertIn("xfconf -c xfwm4 -p /general/margin_right -n -t int -s 341", l)            # 1366/4
        self.assertIn("-e 0,1025,0,341,768", l); self.assertIn("_MOTIF_WM_HINTS", l); self.assertIn("add,above,skip_taskbar", l)
        self.assertEqual(l.count("fx --no-remote"), 2)                                          # relaunched after it exited
        self.assertIn("dock=1", l); css = (d / "cache/clouddesk-panel/chrome/userChrome.css").read_text(); self.assertIn("#nav-bar", css)
    def test_window_wider_than_asked_gets_real_margin_and_flush_right(self):
        d = Path(tempfile.mkdtemp()); log = d / "log"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("xrandr", 'echo "   1024x768     60.00*+"'); stub("sleep", "exit 0")
        stub("wmctrl", 'case "$1" in -l) echo "0x01 0 host CloudDesk Live";; *) echo wmctrl "$@" >> %s;; esac' % log)
        stub("xprop", "exit 0"); stub("xfconf-query", 'echo xfconf "$@" >> %s' % log); stub("firefox-esr", 'echo fx >> %s' % log)
        stub("xwininfo", 'echo "  Width: 495"')                                   # the browser kept its minimum width
        t = S.read_text().replace("/usr/local/bin/clouddesk-agent --ensure-server || exit 1", "true").replace("/usr/local/bin/clouddesk-agent --ensure-server >/dev/null 2>&1 || true", "true")
        t = t.replace("    wait \"$PID\"\n", "    wait \"$PID\"\n    touch \"$DISMISSED\"\n")
        sc = d / "dock.sh"; sc.write_text(t); env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d))
        self.assertEqual(subprocess.run(["sh", str(sc)], env=env, timeout=20).returncode, 0)
        l = log.read_text()
        self.assertIn("margin_right -n -t int -s 495", l)                           # real width, not the asked 340
        self.assertIn("-e 0,529,0,495,768", l)                                      # flush right: 1024-495
        self.assertIn("min-width: 0", (S.parent.parent.parent.parent / "usr/local/bin/clouddesk-dock").read_text())
    def test_close_button_keeps_panel_closed_until_next_login(self):
        d = Path(tempfile.mkdtemp()); log = d / "log"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("xrandr", 'echo "   1366x768     60.00*+"'); stub("sleep", "exit 0"); stub("wmctrl", "exit 0"); stub("xprop", "exit 0"); stub("xfconf-query", "exit 0")
        stub("firefox-esr", 'echo fx >> %s; touch "$HOME/.cache/clouddesk-panel/dismissed"' % log)   # the person pressed close
        t = S.read_text().replace("/usr/local/bin/clouddesk-agent --ensure-server || exit 1", "true").replace("/usr/local/bin/clouddesk-agent --ensure-server >/dev/null 2>&1 || true", "true")
        sc = d / "dock.sh"; sc.write_text(t); env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d))
        self.assertEqual(subprocess.run(["sh", str(sc)], env=env, timeout=20).returncode, 0)
        self.assertEqual(log.read_text().count("fx"), 1)                                        # not relaunched
        # next login: the flag is cleared and the panel comes back
        self.assertTrue((d / ".cache/clouddesk-panel/dismissed").exists()); subprocess.run(["sh", str(sc)], env=env, timeout=20)
        self.assertEqual(log.read_text().count("fx"), 2)
        self.assertIn('kill "$PID"', S.read_text()); self.assertIn("-e \"$DISMISSED\" ] && { kill", S.read_text())
        a = (R / "usr/local/lib/clouddesk/clouddesk_agent.py").read_text(); self.assertIn("clouddesk-panel", a.split('action=="stop_local_server"')[1][:300])
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn('id="sm-close"', h); self.assertIn("dockonly", h)
if __name__ == "__main__": unittest.main()
