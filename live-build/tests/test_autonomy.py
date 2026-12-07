import json, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_admin_core as core
import clouddesk_admin_tools as tools
import clouddesk_autonomy as au
import clouddesk_link as link

class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.p = patch.object(core, "STATE", Path(self.d.name)); self.p.start()
        self.a = patch.object(core, "audit", lambda *a, **k: None); self.a.start()
    def tearDown(self): self.a.stop(); self.p.stop(); self.d.cleanup()

class AutonomyTests(Base):
    def test_default_on_at_link_start_and_expiry(self):
        au.start_session_default(1000.0); self.assertTrue(au.is_on(1001.0)); self.assertFalse(au.is_on(1000.0 + au.SESSION_HOURS * 3600 + 1))
    def test_off_in_this_boot_is_respected_by_default_start(self):
        au.set_off(); au.start_session_default(); self.assertFalse(au.is_on())
    def test_other_boot_is_not_on(self):
        au.set_on()
        with patch.object(au, "_boot_id", lambda: "another-boot"): self.assertFalse(au.is_on())
    def test_stop_button_turns_autonomy_off(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent)); import clouddesk_agent as ag
        au.set_on()
        with patch.object(ag, "LINK_STATE", Path(self.d.name)): self.assertTrue(ag.request_link_stop())
        self.assertFalse(au.is_on())
    def test_auto_tools_are_only_installs_and_undo(self):
        self.assertEqual(set(au.AUTO_TOOLS), {"apt_install", "pip_install", "rollback_last_package_change"})
        for t in ("apt_upgrade", "network_change", "workspace_write_file"): self.assertNotIn(t, au.AUTO_TOOLS)

class LinkAutoConfirmTests(Base):
    def setUp(self):
        super().setUp(); self.calls = []
        def fake(**kw):
            self.calls.append(dict(kw))
            return json.dumps({"needs_confirmation": True, "confirmation_id": "c1"}) if "confirmation_id" not in kw else "done"
        self.fake = fake
        self.l = link.Link.__new__(link.Link)
    def run_tool(self, name, on):
        with patch.dict(tools.TOOLS, {name: self.fake}), patch.object(au, "is_on", lambda now=None: on):
            return self.l.call_tool(name, {"packages": ["vim"]})
    def test_install_auto_confirmed_when_on(self):
        self.assertEqual(self.run_tool("apt_install", True), "done"); self.assertEqual(len(self.calls), 2); self.assertEqual(self.calls[1]["confirmation_id"], "c1")
    def test_install_waits_for_keyboard_when_off(self):
        self.assertIn("needs_confirmation", self.run_tool("apt_install", False)); self.assertEqual(len(self.calls), 1)
    def test_non_install_tool_never_auto_confirmed(self):
        out = self.run_tool("network_change", True); self.assertIn("needs_confirmation", out); self.assertEqual(len(self.calls), 1)
        self.assertEqual(core.activity_list(1)[0]["tool"], "network_change")
    def test_apt_upgrade_is_not_remote_reachable(self):
        self.assertIn("apt_upgrade", tools.LOCAL_ONLY)
        out = self.run_tool("apt_upgrade", True); self.assertIn("Mettre à jour", out); self.assertEqual(self.calls, [])   # never called, even when the tool exists
    def test_backoff_grows_and_is_capped(self):
        d = [link.backoff_delay(n) for n in (1, 2, 3, 6, 20)]
        self.assertTrue(2 <= d[0] <= 3.6 and 4 <= d[1] <= 5.6 and 8 <= d[2] <= 9.6 and 60 <= d[3] <= 61.6 and 60 <= d[4] <= 61.6)

class AptGuardTests(Base):
    def test_protected_packages_refused_before_anything_runs(self):
        for n in ("linux-image-amd64", "grub-pc", "sudo", "openssh-server", "systemd", "firmware-linux", "network-manager", "polkitd"):
            self.assertIn("protected", tools.apt_install([n]))
    def test_ordinary_packages_are_not_denied(self):
        self.assertEqual(core.denied_packages(["vim", "python3-numpy", "libreoffice-writer", "nodejs", "git"]), [])
    def test_parse_apt_sim(self):
        t = "Inst vim (2:9 Debian) []\nInst vim-runtime (2:9 Debian) []\nRemv foo [1]\nAfter this operation, 41.5 MB of additional disk space will be used.\n"
        r = core.parse_apt_sim(t); self.assertEqual(r["inst"], ["vim", "vim-runtime"]); self.assertEqual(r["remv"], ["foo"]); self.assertAlmostEqual(r["mb"], 41.5)
        self.assertAlmostEqual(core.parse_apt_sim("After this operation, 1,200 kB of additional disk space will be used.")["mb"], 1.2)
    def install(self, sim_out, free_mb=5000, sim_exit=0):
        def fake_run(argv, timeout=120):
            if "-s" in argv: return {"exit": sim_exit, "stdout": sim_out, "stderr": "E: boom"}
            if "update" in argv: return {"exit": 0, "stdout": "", "stderr": ""}
            if argv[0] == "dpkg-query": return {"exit": 1}
            return {"exit": 0, "stdout": "ok", "stderr": ""}
        with patch.object(tools, "run", fake_run), patch.object(tools, "_free_mb", lambda p="/": free_mb), patch.object(tools, "_apt_update_once", lambda: None):
            first = json.loads(tools.apt_install(["vim"]))
            return tools.apt_install(["vim"], first["confirmation_id"])
    def test_refuses_when_it_would_remove_packages(self): self.assertIn("remove", self.install("Remv bash [1]\n"))
    def test_refuses_when_dependency_is_protected(self): self.assertIn("protected", self.install("Inst linux-image-6.12 (x)\n"))
    def test_refuses_too_large(self): self.assertIn("too large", self.install("After this operation, 3,000 MB of additional disk space will be used.\n"))
    def test_refuses_when_not_enough_space(self): self.assertIn("not enough", self.install("After this operation, 900 MB of additional disk space will be used.\n", free_mb=1000))
    def test_refuses_unresolvable(self): self.assertIn("cannot resolve", self.install("", sim_exit=100))
    def test_good_install_runs_and_is_logged(self):
        out = self.install("Inst vim (x)\nAfter this operation, 40.0 MB of additional disk space will be used.\n"); self.assertIn('"exit": 0', out)
        self.assertTrue(core.activity_list(1)[0]["ok"]); self.assertIn("vim", core.activity_list(1)[0]["what"])

class PipTests(Base):
    def test_names_validated(self):
        for bad in (["-r evil"], ["a;b"], ["http://x/y.whl"], ["../x"], ["x==1;rm"], []): self.assertIn("Error", tools.pip_install(bad))
        self.assertEqual(core.validate_pip(["requests", "numpy==2.1.0", "Pillow"]), ["requests", "numpy==2.1.0", "Pillow"])
    def test_pip_uses_wheels_only_fixed_index_no_root(self):
        seen = []
        def fake_run(argv, timeout=120): seen.append(argv); return {"exit": 0, "stdout": "", "stderr": ""}
        with patch.object(tools, "run", fake_run), patch.object(tools, "_free_mb", lambda p="/": 5000), patch.object(tools, "VENV", Path(self.d.name) / "venv"):
            (Path(self.d.name) / "venv" / "bin").mkdir(parents=True); (Path(self.d.name) / "venv" / "bin" / "pip").write_text("")
            first = json.loads(tools.pip_install(["requests"])); tools.pip_install(["requests"], first["confirmation_id"])
        cmd = seen[-1]; self.assertIn("--only-binary", cmd); self.assertIn(":all:", cmd); self.assertIn("https://pypi.org/simple", cmd); self.assertNotIn("sudo", cmd)

class ActivityTests(Base):
    def test_activity_is_capped_and_ordered(self):
        for i in range(core.ACTIVITY_MAX + 10): core.activity_add("t", str(i), True)
        l = core.activity_list(500); self.assertEqual(len(l), core.ACTIVITY_MAX); self.assertEqual(l[-1]["what"], str(core.ACTIVITY_MAX + 9))
    def test_unit_has_no_nonewprivileges_and_no_restart_after_stop(self):
        u = (Path(__file__).resolve().parents[1] / "config/includes.chroot/etc/systemd/system/clouddesk-link.service").read_text()
        self.assertNotIn("NoNewPrivileges=true", u.replace("# No NoNewPrivileges", "")); self.assertIn("Restart=on-failure", u); self.assertNotIn("nm-online", u); self.assertNotIn("network-online", u)   # the link never waits for the network, it retries
    def test_autonomy_not_a_remote_tool(self):
        self.assertFalse([k for k in tools.TOOLS if "autonom" in k])
if __name__ == "__main__": unittest.main()
