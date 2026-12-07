import os, re, sys, tempfile, time, unittest, collections
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_devlog as dl
CHK = {"checks": [{"status": "green", "key": "disk", "fr": "15000 Mo libres", "ar": "x"}, {"status": "grey", "key": "memory", "fr": "Mesure indisponible", "ar": "y"}]}
class T(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp()); (self.home / "CloudDeskWorkspace").mkdir()
        sysfs = Path(tempfile.mkdtemp()); (sysfs / "class/dmi/id").mkdir(parents=True)
        (sysfs / "class/dmi/id/sys_vendor").write_text("LENOVO\n"); (sysfs / "class/dmi/id/product_name").write_text("T430 <x>/..\n"); (sysfs / "class/dmi/id/product_serial").write_text("SERIAL123\n")
        self.p = [mock.patch.dict(os.environ, {"CLOUDDESK_WORK_HOME": str(self.home), "CLOUDDESK_SYSFS": str(sysfs)}),
                  mock.patch.object(dl.rp, "hardware_report", return_value={"text": "== Ordinateur ==\nLENOVO T430\n"}), mock.patch.object(dl.stt, "run", return_value=CHK)]
        for p in self.p: p.start()
    def tearDown(self): mock.patch.stopall()
    def out(self): return self.home / "CloudDeskWorkspace/Résultats-équipe"
    def test_saves_hw_and_selftest(self):
        r = dl.save({"relay": "ok"}); self.assertTrue(r["ok"]); f = self.out() / r["file"]; t = f.read_text()
        self.assertIn("LENOVO T430", t); self.assertIn("[green] disk: 15000 Mo libres", t); self.assertEqual(oct(f.stat().st_mode & 0o777), "0o600")
    def test_filename_is_sanitised_and_has_no_serial(self):
        r = dl.save(); self.assertRegex(r["file"], r"^appareil-[A-Za-z0-9\-]+-\d{4}-\d{2}-\d{2}\.txt$"); self.assertNotIn("SERIAL123", r["file"] + (self.out() / r["file"]).read_text())
    def test_same_day_overwrites(self):
        dl.save(); dl.save(); self.assertEqual(len(list(self.out().glob("appareil-*.txt"))), 1)
    def test_keeps_at_most_30(self):
        d = self.out(); d.mkdir(); 
        for i in range(40):
            f = d / f"appareil-old{i}-2026-01-01.txt"; f.write_text("x"); os.utime(f, (1000 + i, 1000 + i))
        (d / "notes.txt").write_text("keep me"); dl.save()
        self.assertEqual(len(list(d.glob("appareil-*.txt"))), 30); self.assertTrue((d / "notes.txt").exists())
    def test_symlinked_folder_refused(self):
        real = Path(tempfile.mkdtemp()); os.symlink(real, self.out()); r = dl.save(); self.assertFalse(r["ok"]); self.assertEqual(list(real.iterdir()), [])
    def test_no_workspace_clear_message(self):
        (self.home / "CloudDeskWorkspace").rmdir(); r = dl.save(); self.assertFalse(r["ok"]); self.assertIn("message_fr", r)
    def test_failure_is_contained(self):
        with mock.patch.object(dl.rp, "hardware_report", side_effect=RuntimeError("x")): r = dl.save()
        self.assertFalse(r["ok"]); self.assertIn("message_ar", r)
    def test_local_only_no_network_code(self):
        s = (LIB / "clouddesk_devlog.py").read_text()
        for bad in ("socket", "urllib", "requests", "subprocess", "http.client", "smtplib"): self.assertNotIn(bad, s)
    def test_route_and_panel(self):
        a = (LIB / "clouddesk_agent.py").read_text(); h = (LIB / "index.html").read_text()
        self.assertIn('pth=="/api/devlog" and payload=={"op":"save"}', a); self.assertIn("/api/devlog", h)
        c = collections.Counter(re.findall(r'\bid="([^"]+)"', h)); self.assertEqual([k for k, v in c.items() if v > 1], [])
        self.assertNotIn("innerHTML", h.split("self-test: five dots")[1].split("docked panel")[0])
if __name__ == "__main__": unittest.main()
