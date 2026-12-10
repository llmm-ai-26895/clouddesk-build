import importlib.machinery, importlib.util, os, sys, tempfile, unittest
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(B / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ.setdefault("CLOUDDESK_STATE", tempfile.mkdtemp())
import clouddesk_directory as D

def _load():
    p = B / "config/includes.chroot/usr/local/bin/clouddesk-autoactivate"
    ld = importlib.machinery.SourceFileLoader("clouddesk_autoactivate_bin", str(p))
    spec = importlib.util.spec_from_loader(ld.name, ld)
    m = importlib.util.module_from_spec(spec); ld.exec_module(m); return m

class NetGateTests(unittest.TestCase):
    """Build-4 net gate (cyber-ack-netgate-design-2026-12-10-15:19): HTTPS to the pinned directory
    URL is the only proceed signal; ICMP is a diagnostic fallback, never enough on its own."""
    def setUp(self): self.m = _load()
    def _cfg(self): return mock.patch.object(D, "load_config", return_value=("https://dir.invalid/directory.json", "root", 0.0))
    def test_https_200_means_net_ok_and_ping_is_never_run(self):
        with self._cfg(), mock.patch.object(D, "fetch", return_value=b"{}") as f, \
             mock.patch.object(self.m.subprocess, "run") as r:
            self.assertTrue(self.m.net_ok())
            f.assert_called_once_with("https://dir.invalid/directory.json", timeout=5)   # one short timeout
            r.assert_not_called()                                                        # HTTPS ok: no ICMP at all
    def test_https_down_ping_up_is_still_not_ok(self):
        # "internet but control path down": NEVER proceed to activation on ICMP alone
        # (captive portals answer ping but not HTTPS).
        with self._cfg(), mock.patch.object(D, "fetch", side_effect=D.DirectoryError("fetch")), \
             mock.patch.object(self.m.subprocess, "run", return_value=mock.Mock(returncode=0)) as r:
            self.assertFalse(self.m.net_ok())
            pings = [c for c in r.call_args_list if c[0][0][0] == "ping"]
            self.assertEqual(len(pings), 1)   # ICMP ran as the diagnostic fallback signal
            self.assertEqual(pings[0][0][0][:2], ["ping", "-n"])
    def test_https_down_ping_down_is_not_ok(self):
        with self._cfg(), mock.patch.object(D, "fetch", side_effect=D.DirectoryError("fetch")), \
             mock.patch.object(self.m.subprocess, "run", return_value=mock.Mock(returncode=1)):
            self.assertFalse(self.m.net_ok())
    def test_missing_directory_config_is_not_ok_even_with_ping(self):
        with mock.patch.object(D, "load_config", side_effect=D.DirectoryError("config")), \
             mock.patch.object(self.m.subprocess, "run", return_value=mock.Mock(returncode=0)):
            self.assertFalse(self.m.net_ok())
    def test_gate_failure_audit_carries_only_booleans(self):
        import clouddesk_admin_core as core
        seen = []
        with self._cfg(), mock.patch.object(D, "fetch", side_effect=D.DirectoryError("fetch")), \
             mock.patch.object(self.m.subprocess, "run", return_value=mock.Mock(returncode=0)), \
             mock.patch.object(core, "audit", lambda *a, **k: seen.append((a, k))):
            self.assertFalse(self.m.net_ok())
        self.assertEqual(seen, [(("autoactivate_net",), {"https": False, "icmp": True})])

if __name__ == "__main__": unittest.main()
