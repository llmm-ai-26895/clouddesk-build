"""Tester findings on the slim ISO: stock logout dialog bypass, no terminal setup, panel fit, link-off state."""
import os, subprocess, tempfile, unittest, json, sys
from pathlib import Path
R = Path(__file__).resolve().parents[1] / "config/includes.chroot"
sys.path.insert(0, str(R / "usr/local/lib/clouddesk"))

class T(unittest.TestCase):
    def test_menu_logout_without_arguments_opens_our_choice_not_the_stock_dialog(self):
        w = (R / "usr/local/bin/xfce4-session-logout").read_text()
        self.assertIn('[ "$#" -eq 0 ] && KIND=menu', w); self.assertIn("end.html?kind=$KIND", w)
        d = Path(tempfile.mkdtemp()); log = d / "log"
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("firefox-esr", 'echo fx "$@" >> %s' % log); stub("clouddesk-agent", "exit 0"); stub("real", 'echo REAL "$@" >> %s' % log)
        sc = d / "w.sh"; sc.write_text(w.replace("REAL=/usr/bin/xfce4-session-logout", "REAL=%s/real" % d).replace("/usr/local/bin/clouddesk-agent", str(d / "clouddesk-agent")))
        env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d), CLOUDDESK_END_LOCK=str(d / "lock"))
        stub("pgrep", "exit 1")
        subprocess.run(["sh", str(sc)], env=env, timeout=10); import time; time.sleep(0.5)
        self.assertIn("end.html?kind=menu", log.read_text()); self.assertNotIn("REAL", log.read_text())
        log.write_text(""); subprocess.run(["sh", str(sc), "--suspend"], env=env, timeout=10); self.assertIn("REAL --suspend", log.read_text())
    def test_end_page_menu_kind_chooses_then_asks_save_or_erase(self):
        h = (R / "usr/local/lib/clouddesk/end.html").read_text()
        self.assertIn('"menu"', h); self.assertIn("kind=k;start()", h); self.assertIn("let kind=", h)
        import re, shutil
        js = re.search(r"<script>(.*)</script>", h, re.S).group(1)
        if shutil.which("node"):
            f = Path(tempfile.mkdtemp()) / "a.js"; f.write_text(js); self.assertEqual(subprocess.run(["node", "--check", str(f)]).returncode, 0)
    def test_terminal_emulator_is_configured_for_the_dock_and_menu(self):
        self.assertIn("TerminalEmulator=xfce4-terminal", (R / "etc/xdg/xfce4/helpers.rc").read_text())
    def test_link_off_when_no_relay_configured_and_not_started_when_configured(self):
        import importlib, clouddesk_agent as a; importlib.reload(a)
        d = Path(tempfile.mkdtemp()); (d / "med").mkdir(); (d / "etc.conf").write_text("# empty\n")
        os.environ["CLOUDDESK_MEDIUM_DIR"] = str(d / "med"); os.environ["CLOUDDESK_RELAY_CONF"] = str(d / "etc.conf")
        a.LINK_STATE = d / "nostate"
        try:
            self.assertEqual(a.read_link_state()["relay"], "off")
            (d / "med/clouddesk-relay.conf").write_text("https://example.invalid\n")
            self.assertEqual(a.read_link_state()["relay"], "not started")
        finally: os.environ.pop("CLOUDDESK_MEDIUM_DIR"); os.environ.pop("CLOUDDESK_RELAY_CONF")
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn('d.relay==="off"', h); self.assertIn("clouddesk-relay.conf", h)
    def test_dock_uses_workarea_height_and_reapplies_geometry(self):
        s = (R / "usr/local/bin/clouddesk-dock").read_text()
        self.assertIn("_NET_WORKAREA", s); self.assertIn('--height "$PH"', s); self.assertIn("while [ $k -lt 6 ]", s)
    def test_end_request_fast_path_single_instance_and_lock(self):
        w = (R / "usr/local/bin/xfce4-session-logout").read_text()
        d = Path(tempfile.mkdtemp()); log = d / "log"; (d / ".cache/clouddesk-panel").mkdir(parents=True)
        def stub(n, b): p = d / n; p.write_text("#!/bin/sh\n" + b + "\n"); p.chmod(0o755)
        stub("firefox-esr", 'echo fx "$@" >> %s' % log); stub("clouddesk-agent", "exit 0"); stub("pgrep", "exit 0")
        stub("sleep", 'rm -f "$HOME/.cache/clouddesk-panel/end-request"')       # the panel page picked the request up
        sc = d / "w.sh"; sc.write_text(w.replace("/usr/local/bin/clouddesk-agent", str(d / "clouddesk-agent")))
        env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d), CLOUDDESK_END_LOCK=str(d / "lock"))
        self.assertEqual(subprocess.run(["sh", str(sc), "--halt"], env=env, timeout=10).returncode, 0)
        self.assertFalse(log.exists())                                           # no second browser start: the running panel opens the window
        stub("sleep", "exit 0")                                                  # nobody picks it up: fall back, but only once per minute
        subprocess.run(["sh", str(sc), "--halt"], env=env, timeout=10); subprocess.run(["sh", str(sc), "--halt"], env=env, timeout=10)
        import time; time.sleep(0.5); self.assertEqual(log.read_text().count("fx "), 1)
    def test_agent_hands_the_end_request_over_once_and_only_known_kinds(self):
        import importlib, clouddesk_agent as a; importlib.reload(a)
        d = Path(tempfile.mkdtemp()); os.environ["CLOUDDESK_PANEL_DIR"] = str(d)
        try:
            self.assertIsNone(a.take_end_request())
            (d / "end-request").write_text("reboot\n"); self.assertEqual(a.take_end_request(), "reboot"); self.assertIsNone(a.take_end_request())
            (d / "end-request").write_text("rm -rf /\n"); self.assertIsNone(a.take_end_request())
            (d / "end-request").write_text("halt\n"); os.utime(d / "end-request", (1, 1)); self.assertIsNone(a.take_end_request())   # stale
        finally: os.environ.pop("CLOUDDESK_PANEL_DIR")
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn("/api/end-pending", h); self.assertIn("clouddesk-end", h); self.assertIn("screen.availHeight", h)
        self.assertIn("dom.disable_open_during_load", (R / "usr/local/bin/clouddesk-dock").read_text())
    def test_power_button_goes_to_our_menu_only(self):
        import importlib.machinery, importlib.util, struct
        ld = importlib.machinery.SourceFileLoader("pk", str(R / "usr/local/bin/clouddesk-powerkey")); sp = importlib.util.spec_from_loader("pk", ld); pk = importlib.util.module_from_spec(sp); ld.exec_module(pk)
        d = Path(tempfile.mkdtemp()); f = d / "devices"
        f.write_text('I: Bus=0019\nN: Name="Power Button"\nH: Handlers=kbd event2 \n\nI: Bus=0011\nN: Name="AT Translated Set 2 keyboard"\nH: Handlers=sysrq kbd event3 leds \n\nN: Name="Sleep Button"\nH: Handlers=kbd event4\n\n')
        self.assertEqual(pk.power_devices(str(f)), ["/dev/input/event2"])
        ev = lambda t, c, v: struct.pack("llHHi", 0, 0, t, c, v)
        self.assertTrue(pk.pressed(ev(0, 0, 0) + ev(1, 116, 1))); self.assertFalse(pk.pressed(ev(1, 116, 0))); self.assertFalse(pk.pressed(ev(1, 30, 1)))
        self.assertIn("runuser", (R / "usr/local/bin/clouddesk-powerkey").read_text())
        self.assertIn("HandlePowerKey=ignore", (R / "etc/systemd/logind.conf.d/50-clouddesk.conf").read_text())
        self.assertIn('name="power-button-action" type="uint" value="0"', (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-power-manager.xml").read_text())
        self.assertIn("WantedBy=multi-user.target", (R / "etc/systemd/system/clouddesk-powerkey.service").read_text())
        self.assertIn("clouddesk-powerkey.service", (R.parents[1] / "build-iso.sh").read_text())
        self.assertEqual(subprocess.run(["python3", "-m", "py_compile", str(R / "usr/local/bin/clouddesk-powerkey")]).returncode, 0)
if __name__ == "__main__": unittest.main()
