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
