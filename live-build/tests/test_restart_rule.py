import json, os, sys, tempfile, time, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_pairing_stop as TP
L, au, core = TP.L, TP.au, TP.core
class Rule(unittest.TestCase):
    """Rule (consent text per the signed v27 pairing wording): Stop turns auto-installs off and they stay off across a link restart or reboot.
    Commands still arrive after a restart for a paired device, but an install needs his per-action tap (confirmation step) until he
    re-enables Autonomie in the panel (no re-pairing needed). A NEW pairing tap turns auto-installs on again."""
    def setUp(self): core.STOP.clear(); (core.STATE / "link-stop").unlink(missing_ok=True); au._file().unlink(missing_ok=True)
    def restart(self, grant_ms=None):
        l = L.Link("https://x.invalid", TP.PUB)
        body = json.dumps({"paired": True, "grant_until": grant_ms or int((time.time() + 3600) * 1000)}).encode()
        with mock.patch.object(l, "_http", return_value=(200, body)): l.register()
        return l
    def test_after_stop_and_restart_installs_need_the_tap(self):
        au.set_on(); au.set_off()
        l = self.restart(); self.assertTrue(l.paired); self.assertFalse(au.is_on())
        calls = []
        def fake_install(confirmation_id=None, **k): calls.append(confirmation_id); return json.dumps({"needs_confirmation": True, "confirmation_id": "c1"}) if not confirmation_id else "installed"
        name = sorted(au.AUTO_TOOLS)[0]
        with mock.patch.dict(L.tools.TOOLS, {name: fake_install}):
            out = l.call_tool(name, {})
        self.assertEqual(calls, [None]); self.assertIn("needs_confirmation", out)     # not auto-confirmed
        with mock.patch.dict(L.tools.TOOLS, {name: fake_install}):
            self.assertEqual(l.call_tool(name, {"confirmation_id": "c1"}), "installed")  # his tap
    def test_without_stop_a_reboot_inside_the_grant_resumes_auto(self):
        au.set_on(); d = au.read(); d["boot"] = "old"; au._write(d)
        self.restart(); self.assertTrue(au.is_on())
    def test_panel_reenable_needs_no_pairing_and_new_pairing_turns_on(self):
        au.set_off(); l = self.restart(); self.assertFalse(au.is_on())
        au.set_on(); self.assertTrue(au.is_on())
        au.set_off(); l2 = L.Link("https://x.invalid", TP.PUB); l2.set_paired(fresh=True, grant_until=None); self.assertTrue(au.is_on())
class MockGrant(unittest.TestCase):
    def test_mock_relay_grant_is_fixed_from_the_tap(self):
        s = (Path(__file__).resolve().parent / "mock_relay.py").read_text()
        self.assertIn('m["grant_until"]=', s); self.assertIn('if not m["bound"]', s); self.assertNotIn('"grant_until":int((time.time()+43200)*1000) if m["bound"]', s)
if __name__ == "__main__": unittest.main()
