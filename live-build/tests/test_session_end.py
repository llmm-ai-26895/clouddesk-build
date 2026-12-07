import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_session_end as se
R = Path(__file__).resolve().parents[1] / "config/includes.chroot"
class T(unittest.TestCase):
    def setUp(self):
        self.h = Path(tempfile.mkdtemp()); self.w = self.h / se.WORK; (self.w / "Résultats-équipe").mkdir(parents=True); (self.w / "Résultats-équipe/a.txt").write_text("x" * 100)
        self.med = Path(tempfile.mkdtemp()); self.mounts = self.h / "mounts"
        self.mounts.write_text("/dev/sdb1 %s ext4 rw,relatime 0 0\n/dev/sdc1 /media/user/NTFS ntfs ro 0 0\n/dev/sda1 /run/live/medium iso9660 ro 0 0\ntmpfs /tmp tmpfs rw 0 0\n" % self.med)
        self.p = [mock.patch.dict(os.environ, {"CLOUDDESK_WORK_HOME": str(self.h)}), mock.patch.object(se, "MEDIA_PREFIX", (str(self.med.parent) + "/",)), mock.patch.object(se, "_sync"), mock.patch.object(se, "finish", return_value=True), mock.patch.object(se, "persist_on", return_value=False)]
        for x in self.p: x.start()
    def tearDown(self):
        for x in self.p: x.stop()
    def test_targets_only_writable_removable(self):
        t = se.targets(str(self.mounts)); self.assertEqual([x["path"] for x in t], [str(self.med)])
        self.assertNotIn("path", se.state(str(self.mounts))["targets"][0])
    def test_save_without_persistence_needs_target_then_copies(self):
        self.assertFalse(se.save(None)["ok"]); self.assertFalse(se.save(True, str(self.mounts))["ok"]); self.assertFalse(se.save("0", str(self.mounts))["ok"]); self.assertFalse(se.save(5, str(self.mounts))["ok"])
        r = se.save(0, str(self.mounts)); self.assertTrue(r["ok"])
        d = [x for x in self.med.iterdir() if x.name.startswith("CloudDesk-sauvegarde-")]; self.assertEqual(len(d), 1); self.assertEqual((d[0] / "Résultats-équipe/a.txt").read_text(), "x" * 100)
        self.assertTrue((self.w / "Résultats-équipe/a.txt").exists())
    def test_save_with_persistence_only_flushes(self):
        with mock.patch.object(se, "persist_on", return_value=True): r = se.save(None); self.assertTrue(r["ok"])
        self.assertTrue((self.w / "Résultats-équipe/a.txt").exists())
    def test_erase_needs_true_confirm_and_only_with_persistence_touches_files(self):
        self.assertFalse(se.erase(None)["ok"]); self.assertFalse(se.erase("yes")["ok"]); self.assertTrue((self.w / "Résultats-équipe/a.txt").exists())
        self.assertTrue(se.erase(True)["ok"]); self.assertTrue((self.w / "Résultats-équipe/a.txt").exists())   # RAM-only: nothing to delete, all goes at power off
        with mock.patch.object(se, "persist_on", return_value=True): self.assertTrue(se.erase(True)["ok"])
        self.assertEqual(list(self.w.iterdir()), []); self.assertTrue(self.w.is_dir())
    def test_erase_does_not_follow_symlinks(self):
        out = Path(tempfile.mkdtemp()); (out / "keep").write_text("k"); (self.w / "link").symlink_to(out)
        with mock.patch.object(se, "persist_on", return_value=True): se.erase(True)
        self.assertTrue((out / "keep").exists())
    def test_handle_is_a_closed_set(self):
        for bad in ({}, {"op": "save"}, {"op": "x", "kind": "halt"}, {"op": "save", "kind": "rm -rf"}, {"op": "save", "kind": "halt", "path": "/"}, {"op": "erase", "kind": "reboot", "cmd": "x"}, []): self.assertEqual(se.handle(bad)[0], 400, bad)
        self.assertEqual(se.handle({"op": "cancel", "kind": "logout"}), (200, {"ok": True}))
        c, r = se.handle({"op": "erase", "kind": "halt"}); self.assertFalse(r["ok"]); self.assertNotIn("ending", r)
        c, r = se.handle({"op": "save", "kind": "halt", "target": 0}, str(self.mounts)); self.assertTrue(r["ok"] and r["ending"])
    def test_finish_runs_only_the_real_command_with_fixed_flags(self):
        self.assertEqual(se.KINDS, {"halt": "--halt", "reboot": "--reboot", "logout": "--logout"}); src = Path(se.__file__).read_text()
        self.assertNotIn("shell=True", src); self.assertNotIn("os.system", src)
    def test_panel_has_a_logout_button_that_opens_the_logout_window(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn('id="sm-logout"', h); self.assertIn('window.open("/end.html?kind=logout")', h)
    def test_logout_without_persistence_is_one_plain_step_not_tout_effacer(self):
        e = (R / "usr/local/lib/clouddesk/end.html").read_text(); self.assertNotIn("Tout effacer", e); self.assertIn("Continuer sans enregistrer", e)
        self.assertIn("if(!s.persist){btn(\"Continuer sans enregistrer", e)   # no second confirm screen when nothing on a disk is erased
    def test_panel_has_no_wifi_list_but_keeps_the_internet_test(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); btn = h.split('g("sm-net").onclick')[1].split('g("sm-stop")')[0]
        self.assertNotIn("sm-list", h); self.assertNotIn("/api/wifi", btn)       # the tray icon handles Wi-Fi
        self.assertIn('id="sm-net"', h); self.assertIn('post("/api/repair"', btn)  # the Internet test stays
    def test_wrapper_and_guard_and_panel_wiring(self):
        w = (R / "usr/local/bin/xfce4-session-logout").read_text(); self.assertIn("end.html?kind=", w); self.assertIn("exec \"$REAL\"", w); self.assertIn("--suspend", w)
        g = (R / "usr/local/bin/clouddesk-session-guard").read_text(); self.assertIn("/tmp/clouddesk-ending", g)
        self.assertTrue(os.access(R / "usr/local/bin/xfce4-session-logout", os.X_OK))
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn("/end.html?kind=halt", h); self.assertIn("/end.html?kind=reboot", h)
        e = (R / "usr/local/lib/clouddesk/end.html").read_text()
        for t in ("Enregistrer le travail de l’équipe / حفظ العمل", "Continuer sans enregistrer / المتابعة بدون حفظ", "Effacer le travail de l’équipe sur la clé / مسح عمل الفريق من المفتاح", "Annuler / إلغاء"): self.assertIn(t, e)
        self.assertIn("dom.allow_scripts_to_close_windows", (R / "usr/local/bin/clouddesk-dock").read_text())
if __name__ == "__main__": unittest.main()
