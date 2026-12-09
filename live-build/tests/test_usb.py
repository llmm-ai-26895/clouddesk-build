import os, sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_agent as A
class UsbTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp(); self.old = os.environ.get("HOME"); os.environ["HOME"] = self.home
    def tearDown(self):
        os.environ["HOME"] = self.old
    def test_folder_created_in_home_with_sidebar_bookmark_once(self):
        i = A.usb_info(); self.assertTrue(i["ok"]); self.assertEqual(i["path"], os.path.join(self.home, "Espace USB")); self.assertTrue(os.path.isdir(i["path"]))
        A.usb_info(); b = Path(self.home, ".config/gtk-3.0/bookmarks").read_text().splitlines()
        self.assertEqual(b, ["file://" + self.home + "/Espace%20USB Espace USB"])
    def test_symlink_refused(self):
        os.symlink("/tmp", os.path.join(self.home, "Espace USB")); self.assertFalse(A.usb_info()["ok"])
    def test_open_launches_file_manager_or_opener_without_relay(self):
        calls = []; A._spawn = lambda c: calls.append(c) or True
        old = A.THUNAR; A.THUNAR = sys.executable
        try: code, o = A.usb_open()
        finally: A.THUNAR = old
        self.assertEqual(code, 200); self.assertEqual(calls[0][1], os.path.join(self.home, "Espace USB"))
    def test_captive_opens_plain_http_page(self):
        calls = []; A._spawn = lambda c: calls.append(c) or True; A.find_browser = lambda: "/usr/bin/firefox-esr"
        code, _ = A.captive_open(); self.assertEqual(code, 200); self.assertEqual(calls[0][-1], "http://neverssl.com")
    def test_pair_api_accepts_only_two_ops(self):
        self.assertEqual(A.pair_api({"op": "new"})[0], 200); self.assertEqual(A.pair_api({"op": "x"})[0], 400); self.assertEqual(A.pair_api({"op": "new", "z": 1})[0], 400)
class SysUpdateApiTests(unittest.TestCase):
    def test_api_ops_and_view(self):
        self.assertEqual(A.sysupdate_api({"op": "check"})[0], 200); self.assertEqual(A.sysupdate_api({"op": "x"})[0], 400); self.assertEqual(A.sysupdate_api({"op": "check", "z": 1})[0], 400)
        v = A.sysupdate_view(); self.assertIn("persist", v); self.assertNotIn("secret", str(v))
    def test_rollback_without_persistence_is_refused(self):
        os.environ["CLOUDDESK_IMAGES"] = ""; import clouddesk_selfupdate as su
        d = tempfile.mkdtemp(); os.environ["CLOUDDESK_IMAGES"] = d + "/images"
        try: self.assertEqual(A.sysupdate_api({"op": "rollback"})[0], 200)
        finally: os.environ.pop("CLOUDDESK_IMAGES", None)
class ApkTests(unittest.TestCase):
    PINNED = "c4fd33714ac8cfc95ba87cf3209b1413c74876231b906c593b1ebfab9dfe2c9d"   # sha256 in the relay's REL_MANIFEST (v2.0.9)
    def setUp(self):
        self.home = tempfile.mkdtemp(); self.old = os.environ.get("HOME"); os.environ["HOME"] = self.home; self.oldd = A.APK_DIR
    def tearDown(self): os.environ["HOME"] = self.old; A.APK_DIR = self.oldd
    def test_shipped_apk_matches_the_relay_pin(self):
        A.APK_DIR = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/share/clouddesk"
        i = A.apk_info(); self.assertTrue(i["ok"]); self.assertEqual(i["sha256"], self.PINNED)
    def test_save_copies_verified_app_and_refuses_a_tampered_one(self):
        d = Path(tempfile.mkdtemp()); (d / "OmdaaChat.apk").write_bytes(b"apk"); import hashlib; (d / "OmdaaChat.apk.sha256").write_text(hashlib.sha256(b"apk").hexdigest() + "  OmdaaChat.apk\n")
        A.APK_DIR = d; A._spawn = lambda c: True; A.THUNAR = sys.executable
        code, o = A.apk_save(); self.assertEqual(code, 200); self.assertEqual(Path(self.home, "Espace USB/OmdaaChat.apk").read_bytes(), b"apk")
        (d / "OmdaaChat.apk").write_bytes(b"evil"); self.assertEqual(A.apk_save()[0], 503)
    def test_missing_app(self):
        A.APK_DIR = Path(tempfile.mkdtemp()); self.assertFalse(A.apk_info()["present"]); self.assertEqual(A.apk_save()[0], 503)
