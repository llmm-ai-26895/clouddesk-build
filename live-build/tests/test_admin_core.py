import os, sys, tempfile, time, unittest, importlib
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_admin_core as core

class AdminCore(unittest.TestCase):
    def test_package_names_validated(self):
        self.assertEqual(core.validate_packages(["vim","python3-pip"]),["vim","python3-pip"])
        for bad in ([],["Bad Name;"],["a"*200],["-rf"],"vim",["x; rm -rf /"]):
            with self.assertRaises(ValueError): core.validate_packages(bad)
    def test_confirmation_is_single_use_and_bound_to_args(self):
        c=core.Confirmations(); r=c.request("apt_install",{"packages":["vim"]},"p")
        self.assertFalse(c.consume(r["confirmation_id"],"apt_install",{"packages":["emacs"]}))
        r=c.request("apt_install",{"packages":["vim"]},"p"); cid=r["confirmation_id"]
        self.assertTrue(c.consume(cid,"apt_install",{"packages":["vim"]}))
        self.assertFalse(c.consume(cid,"apt_install",{"packages":["vim"]}))
    def test_confirmation_expires(self):
        t=[0.0]; c=core.Confirmations(ttl=10,clock=lambda:t[0]); cid=c.request("a",{},"p")["confirmation_id"]; t[0]=11
        self.assertFalse(c.consume(cid,"a",{}))
    def test_auto_revert_fires_unless_confirmed(self):
        hit=[]; a=core.AutoRevert(); a.arm(1,lambda:hit.append(1)); time.sleep(1.4); self.assertEqual(hit,[1]); self.assertTrue(a.reverted)
        hit.clear(); b=core.AutoRevert(); b.arm(1,lambda:hit.append(1)); self.assertTrue(b.confirm_health()); time.sleep(1.4); self.assertEqual(hit,[])
    def test_audit_written_private(self):
        core.audit("t",x=1); f=core.STATE/"admin-audit.log"; self.assertIn('"event": "t"',f.read_text()); self.assertEqual(oct(f.stat().st_mode&0o777),"0o600")
    def test_service_allowlist_has_no_shell(self):
        self.assertNotIn("bash",core.SERVICES); self.assertTrue(core.CONN_RE.fullmatch("Home WiFi")); self.assertIsNone(core.CONN_RE.fullmatch("a;b"))
if __name__=="__main__": unittest.main()

class AuditOwnershipTests(unittest.TestCase):
    def test_state_owner_only_under_home(self):
        import unittest.mock as mock
        from types import SimpleNamespace
        with mock.patch.object(core, "STATE", Path("/home/testuser/.config/clouddesk")), \
             mock.patch.object(core.pwd, "getpwnam", return_value=SimpleNamespace(pw_uid=1042, pw_gid=1043)) as gp:
            self.assertEqual(core._state_owner(), (1042, 1043, Path("/home/testuser"))); gp.assert_called_once_with("testuser")
        with mock.patch.object(core, "STATE", Path("/home/ghost/.config/clouddesk")), \
             mock.patch.object(core.pwd, "getpwnam", side_effect=KeyError):
            self.assertIsNone(core._state_owner())
        with mock.patch.object(core, "STATE", Path("/var/lib/clouddesk-rescue")):
            self.assertIsNone(core._state_owner())
    def test_audit_as_root_chowns_log_fd_and_every_rootowned_ancestor(self):
        # cyber amendment (a)+(b): the log is chowned via its fd (O_NOFOLLOW open), and every root-owned
        # directory from STATE up to /home/<name> (exclusive) is lchowned; home itself is never touched.
        import unittest.mock as mock
        from types import SimpleNamespace
        home = Path(tempfile.mkdtemp()) / "home" / "testuser"
        state = home / ".config" / "clouddesk"
        with mock.patch.object(core, "STATE", state), mock.patch("os.geteuid", return_value=0), \
             mock.patch.object(core, "_state_owner", return_value=(1000, 1000, home)), \
             mock.patch("os.fchown") as fch, mock.patch("os.lchown") as lch, \
             mock.patch.object(Path, "lstat", return_value=SimpleNamespace(st_uid=0)), \
             mock.patch("shutil.which", return_value=None):
            core.audit("test_event")
        self.assertEqual(fch.call_count, 1)
        self.assertEqual(fch.call_args_list[0][0][1:], (1000, 1000))
        chowned = sorted(str(c[0][0]) for c in lch.call_args_list)
        self.assertEqual(chowned, sorted([str(state), str(home / ".config")]))
        self.assertFalse(any(c[0][0] == home for c in lch.call_args_list), "home itself must never be chowned")
        self.assertTrue((state / "admin-audit.log").exists())
    def test_audit_as_root_skips_chown_for_nonroot_dirs(self):
        import unittest.mock as mock
        from types import SimpleNamespace
        home = Path(tempfile.mkdtemp()) / "home" / "testuser"
        state = home / ".config" / "clouddesk"
        with mock.patch.object(core, "STATE", state), mock.patch("os.geteuid", return_value=0), \
             mock.patch.object(core, "_state_owner", return_value=(1000, 1000, home)), \
             mock.patch("os.fchown"), mock.patch("os.lchown") as lch, mock.patch("shutil.which", return_value=None):
            core.audit("test_event")   # real dirs here are owned by the test user, not uid 0
        lch.assert_not_called()
    def test_audit_as_user_never_chowns(self):
        import unittest.mock as mock
        d = Path(tempfile.mkdtemp())
        with mock.patch.object(core, "STATE", d), mock.patch("os.geteuid", return_value=1000), \
             mock.patch("os.fchown") as fch, mock.patch("os.lchown") as lch, mock.patch("shutil.which", return_value=None):
            core.audit("test_event")
        fch.assert_not_called(); lch.assert_not_called()
        self.assertTrue((d / "admin-audit.log").exists())
    def test_audit_root_symlink_log_never_fchowned(self):
        # cyber amendment (b): a planted symlink at the log path must never receive root's chown.
        import unittest.mock as mock
        home = Path(tempfile.mkdtemp()) / "home" / "testuser"
        state = home / ".config" / "clouddesk"
        state.mkdir(parents=True)
        target = state / "elsewhere.log"; target.write_text("")
        os.symlink(target, state / "admin-audit.log")
        with mock.patch.object(core, "STATE", state), mock.patch("os.geteuid", return_value=0), \
             mock.patch.object(core, "_state_owner", return_value=(1000, 1000, home)), \
             mock.patch("os.fchown") as fch, mock.patch("os.lchown"), mock.patch("shutil.which", return_value=None):
            core.audit("test_event")
        fch.assert_not_called()
        self.assertIn("test_event", target.read_text())   # the append itself still lands
