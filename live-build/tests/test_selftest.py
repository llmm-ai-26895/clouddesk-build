import json, os, re, sys, tempfile, unittest, collections
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_selftest as st
H = lambda v, ms=20.0: {"available": True, "verdict": v, "label_fr": "Réseau OK", "label_ar": "ok", "internet": {"avg_ms": ms}}
def meminfo(total, avail):
    d = Path(tempfile.mkdtemp()); (d / "meminfo").write_text(f"MemTotal: {total*1024} kB\nMemAvailable: {avail*1024} kB\n"); return d
class T(unittest.TestCase):
    def test_network_levels(self):
        for v, s in (("green", "green"), ("orange", "orange"), ("red", "red")):
            with mock.patch.object(st.net, "health", return_value=H(v)): self.assertEqual(st.check_network()["status"], s)
    def test_network_unavailable_is_grey(self):
        with mock.patch.object(st.net, "health", return_value={"available": False}): self.assertEqual(st.check_network()["status"], "grey")
    def test_memory_levels(self):
        for tot, av, s in ((2048, 1200, "green"), (1024, 500, "orange"), (512, 100, "red")):
            with mock.patch.object(st, "PROC", meminfo(tot, av)): self.assertEqual(st.check_memory()["status"], s)
    def test_memory_unreadable_is_grey(self):
        with mock.patch.object(st, "PROC", Path("/nonexistent")): self.assertEqual(st.check_memory()["status"], "grey")
    def test_disk_levels(self):
        U = lambda mb: mock.Mock(free=mb * 1024 * 1024)
        for mb, s in ((2000, "green"), (200, "orange"), (10, "red")):
            with mock.patch.object(st.shutil, "disk_usage", return_value=U(mb)): self.assertEqual(st.check_disk()["status"], s)
        with mock.patch.object(st.shutil, "disk_usage", side_effect=OSError): self.assertEqual(st.check_disk()["status"], "grey")
    def test_link_states(self):
        self.assertEqual(st.check_link({"relay": "ok"})["status"], "green"); self.assertEqual(st.check_link({"relay": "off"})["status"], "orange")
        self.assertEqual(st.check_link({"relay": "boom"})["status"], "red"); self.assertEqual(st.check_link(None)["status"], "grey")
    def test_safe_mode_shows_link_cut(self):
        d = Path(tempfile.mkdtemp()); (d / "cmdline").write_text("boot=live clouddesk.safe=1\n")
        with mock.patch.object(st, "PROC", d): c = st.check_link({"relay": "ok"})
        self.assertEqual(c["status"], "orange"); self.assertIn("Mode sûr", c["fr"])
        (d / "cmdline").write_text("boot=live quiet\n")
        with mock.patch.object(st, "PROC", d): self.assertEqual(st.check_link({"relay": "ok"})["status"], "green")
    def test_run_contains_a_crash_and_has_fr_ar(self):
        with mock.patch.object(st, "check_disk", side_effect=RuntimeError("x")), mock.patch.object(st.net, "health", return_value=H("green")):
            r = st.run({"relay": "ok"})
        self.assertEqual(len(r["checks"]), 4); self.assertEqual(r["checks"][1]["status"], "grey")
        for c in r["checks"]: self.assertTrue(c["fr"] and c["ar"])
    def test_no_secret_or_pair_code_in_output(self):
        with mock.patch.object(st.net, "health", return_value=H("green")): o = json.dumps(st.run({"relay": "ok", "pair_code": "123456", "error": "secret"}))
        self.assertNotIn("123456", o); self.assertNotIn("secret", o)
    def test_panel_and_route(self):
        h = (LIB / "index.html").read_text(); a = (LIB / "clouddesk_agent.py").read_text()
        for k in ('id="sm-st"', "Auto-contrôle / فحص ذاتي", "/api/selftest", "Refaire / إعادة"): self.assertIn(k, h)
        blk = h.split("self-test: five dots")[1].split("docked panel")[0]; self.assertNotIn("innerHTML", blk); self.assertIn("textContent", blk)
        self.assertIn('path=="/api/selftest"', a)
        c = collections.Counter(re.findall(r'\bid="([^"]+)"', h)); self.assertEqual([k for k, v in c.items() if v > 1], [])
if __name__ == "__main__": unittest.main()
