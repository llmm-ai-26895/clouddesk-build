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
        env = dict(os.environ, PATH=str(d) + ":" + os.environ["PATH"], HOME=str(d))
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
if __name__ == "__main__": unittest.main()
