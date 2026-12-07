import json, os, re, sys, tempfile, time, unittest
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp(); os.environ["CLOUDDESK_RUN_DIR"] = tempfile.mkdtemp(); os.environ["CLOUDDESK_MINE_DIR"] = tempfile.mkdtemp()
import clouddesk_person as pn, clouddesk_admin_tools as tools, clouddesk_devices as dv, clouddesk_steps as st
DEV = {"devices": [{"id": "aabbccddeeff", "class": "storage", "protected": False, "mine": False, "vid_pid": "0000:0000", "vendor": "", "product": "", "driver": "", "speed_mbps": 0}]}
class T(unittest.TestCase):
    def setUp(self):
        for f in Path(os.environ["CLOUDDESK_RUN_DIR"]).glob("*"): f.unlink()
        self.d = mock.patch.object(dv, "detect", return_value=DEV); self.d.start()
    def tearDown(self): self.d.stop()
    def reset_gap(self):
        d = pn._load(); d["t"] = time.time() - 31; pn._save(d)
    def test_closed_kinds_and_no_router_login(self):
        self.assertNotIn("router_login", pn.KINDS); self.assertTrue(pn.ask_person("router_login").startswith("Error")); self.assertTrue(pn.ask_person("rm -rf").startswith("Error")); self.assertTrue(pn.ask_person(5).startswith("Error"))
        self.assertEqual(json.loads(pn.person_step_status())["state"], "none")
    def test_wifi_sentence_points_to_system_box(self): self.assertIn("système", pn.KINDS["wifi_password"][0]); self.assertIn("النظام", pn.KINDS["wifi_password"][1])
    def test_device_id_validation_and_class_name_only(self):
        self.assertTrue(pn.ask_person("plug_device", "../x").startswith("Error")); self.assertTrue(pn.ask_person("plug_device", "000000000000").startswith("Error"))
        self.assertEqual(json.loads(pn.ask_person("plug_device", "aabbccddeeff"))["state"], "waiting"); v = pn.panel_view()
        self.assertEqual(v["device_fr"], dv.NOTE_FR["storage"]); self.assertNotIn("aabbccddeeff", json.dumps(v))
    def test_one_pending_rate_limit_and_session_cap(self):
        self.assertEqual(json.loads(pn.ask_person("press_button"))["state"], "waiting"); self.assertIn("already", pn.ask_person("plug_device"))
        pn.person_api({"op": "cancel"}); self.assertIn("too soon", pn.ask_person("plug_device")); self.reset_gap(); self.assertEqual(json.loads(pn.ask_person("plug_device"))["state"], "waiting")
        for _ in range(25):
            pn.person_api({"op": "cancel"}); self.reset_gap(); r = pn.ask_person("plug_device")
            if r.startswith("Error"): break
        self.assertIn("too many", r); self.assertEqual(pn._load()["count"], pn.MAX_PER_SESSION)
    def test_done_cancel_expiry(self):
        pn.ask_person("press_button"); self.assertEqual(pn.person_api({"op": "done"}), (200, {"ok": True, "state": "done"})); self.assertEqual(json.loads(pn.person_step_status())["state"], "done"); self.assertFalse(pn.panel_view()["waiting"])
        self.assertFalse(pn.person_api({"op": "done"})[1]["ok"])
        self.reset_gap(); pn.ask_person("press_button"); d = pn._load(); d["t"] = time.time() - 601; pn._save(d); self.assertEqual(json.loads(pn.person_step_status())["state"], "expired"); self.assertFalse(pn.person_api({"op": "done"})[1]["ok"])
    def test_stop_cancels_and_keeps_counter(self):
        pn.ask_person("press_button"); pn.cancel(); self.assertEqual(json.loads(pn.person_step_status())["state"], "cancelled"); self.assertEqual(pn._load()["count"], 1)
        a = (LIB / "clouddesk_agent.py").read_text(); self.assertIn('_pn.cancel("stop_button")', a)
    def test_api_payload_exact(self):
        for bad in ({"op": "done", "x": 1}, {"op": "ask"}, {"kind": "x"}, "x", None, {}, {"op": ["done"]}): self.assertEqual(pn.person_api(bad)[0], 400)
    def test_state_file_private_and_tmpfs_style(self):
        pn.ask_person("press_button"); self.assertEqual(oct(pn._file().stat().st_mode)[-3:], "600"); s = (LIB / "clouddesk_person.py").read_text(); self.assertIn("/run/user", s); self.assertIn("/dev/shm", s)
    def test_done_satisfies_no_other_confirmation(self):
        pn.ask_person("press_button"); pn.person_api({"op": "done"})
        r = tools.apt_install(["vim"]) if hasattr(tools, "apt_install") else ""; self.assertTrue("needs_confirmation" in r or "Error" in r, r[:120]); self.assertNotIn('"ok": true', r)
        self.assertTrue(tools.device_info("aabbccddeeff").startswith("Error"))      # mine tap still required
        self.assertTrue(tools.lan_device_info("aabbccddeeff").startswith("Error"))
    def test_no_other_module_uses_the_state(self):
        for f in LIB.glob("*.py"):
            if f.name in ("clouddesk_person.py", "clouddesk_admin_tools.py", "clouddesk_agent.py"): continue
            t = f.read_text(); self.assertNotIn("clouddesk_person", t, f.name); self.assertNotIn("person_step_status", t.replace('"person_step_status"', ""), f.name)
        self.assertIn("no feature may use this state as permission", (LIB / "clouddesk_person.py").read_text())
    def test_agent_tools_exactly_two_and_cannot_mark_done(self):
        self.assertEqual(sorted(k for k in tools.TOOLS if "person" in k), ["ask_person", "person_step_status"])
        import inspect; self.assertEqual(list(inspect.signature(tools.TOOLS["ask_person"]).parameters), ["kind", "device_id"])
        self.assertEqual(list(inspect.signature(tools.TOOLS["person_step_status"]).parameters), [])
        for k in ("ask_person", "person_step_status"): self.assertIn(k, st.LABELS)
    def test_panel_no_inputs_and_unique_ids(self):
        h = (LIB / "index.html").read_text()
        for k in ('id="sm-pn"', 'id="sm-pndone"', 'id="sm-pncancel"', "C’est fait / تم", "À toi / دورك", "/api/person"): self.assertIn(k, h)
        a = h.index('id="sm-pn"'); b = h.index("</section>", a); self.assertNotIn("<input", h[a:b]); self.assertNotIn("<textarea", h[a:b])
        i = h.index("Your-turn card"); self.assertNotIn("innerHTML", h[i:i + 1500]); ids = re.findall(r'\bid="([^"]+)"', h); self.assertEqual(len(ids), len(set(ids)))
        ag = (LIB / "clouddesk_agent.py").read_text(); self.assertIn('path=="/api/person"', ag); self.assertIn('pth=="/api/person"', ag)
if __name__ == "__main__": unittest.main()
