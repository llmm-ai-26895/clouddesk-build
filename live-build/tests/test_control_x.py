"""The control tools against a REAL X server (Xvfb) when it is installed: skipped otherwise. This is the check that found the bare-Xvfb pointer problem."""
import json, os, shutil, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
NEED = all(shutil.which(x) for x in ("Xvfb", "xdotool", "scrot", "xmessage"))
@unittest.skipUnless(NEED, "Xvfb, xdotool, scrot and xmessage are needed")
class RealX(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["CLOUDDESK_VDISPLAY"] = ":93"; os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
        import clouddesk_control as ct, clouddesk_autonomy as au
        cls.ct = ct; cls.vd = ct.VDISPLAY; ct.VDISPLAY = ":93"; cls.p = mock.patch.object(au, "is_on", lambda *a, **k: True); cls.p.start(); cls.sh = mock.patch.object(ct, "SHOTS", Path(tempfile.mkdtemp()) / "s"); cls.sh.start()
        cls.err = ct._vscreen_up()
    @classmethod
    def tearDownClass(cls):
        cls.p.stop(); cls.sh.stop()
        for pr in cls.ct._VPROCS:
            try: pr.terminate(); pr.wait(5)
            except Exception: pass
        try: cls.ct._vsock().unlink()
        except OSError: pass
        cls.ct.VDISPLAY = cls.vd
    def test_screen_mouse_capture_window_and_click_on_a_real_screen(self):
        ct = self.ct; self.assertIsNone(self.err)
        self.assertEqual(ct.screen_size(), "1366 768")
        self.assertEqual(ct.mouse_move(321, 222), "ok")
        self.assertIn("x:321 y:222", ct._x(["xdotool", "getmouselocation"], "t", "t"))   # the pointer really moved (a bare Xvfb ignored this)
        j = json.loads(ct.screen_capture(30, 50)); self.assertGreater(j["bytes"], 500); self.assertTrue(Path(j["path"]).exists())
        r = json.loads(ct.app_launch("xmessage -geometry 200x80+400+300 -buttons Okay hello")); self.assertGreater(r["pid"], 0); time.sleep(1.5)
        self.assertIn("xmessage", ct.window_list())
        self.assertEqual(ct.mouse_click(428, 396), "ok"); time.sleep(1)          # the Okay button
        self.assertNotIn("xmessage", ct.window_list())                           # the click really reached the program: it ended
    def test_shell_on_the_virtual_screen_sees_the_display(self):
        o = json.loads(self.ct.shell_run("echo $DISPLAY; xdotool getdisplaygeometry")); self.assertEqual(o["stdout"].split(), [":93", "1366", "768"])
if __name__ == "__main__": unittest.main()
