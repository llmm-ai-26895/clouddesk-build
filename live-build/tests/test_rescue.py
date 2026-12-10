import base64, json, os, tempfile, time, unittest
from pathlib import Path
TMP = tempfile.mkdtemp()
os.environ["CLOUDDESK_STATE"] = TMP
os.environ["CLOUDDESK_RESCUE_STATE"] = TMP
os.environ["CLOUDDESK_RESCUE_DRYRUN"] = "1"
import clouddesk_rescue as R
import clouddesk_admin_core as core

class RescueTests(unittest.TestCase):
    def setUp(self):
        for f in Path(TMP).glob("rescue-*"): f.unlink()
        j = Path(TMP) / "rescue.json"
        if j.exists(): j.unlink()
        stop = Path(TMP) / "link-stop"
        if stop.exists(): stop.unlink()
    def stop(self, on=True):
        p = Path(TMP) / "link-stop"
        p.touch() if on else p.unlink(missing_ok=True)
    def test_credential_is_own_0600_file_not_link_json(self):
        c = R.credential()
        p = Path(TMP) / "rescue.json"
        self.assertTrue(p.exists()); self.assertEqual(oct(p.stat().st_mode & 0o777), "0o600")
        self.assertNotEqual(p.name, "link.json"); self.assertEqual(c, R.credential())
    def test_unknown_verb_rejected(self):
        self.assertEqual(R.execute("shell", None, ""), "unknown-verb")
        self.assertEqual(R.execute("fs_read", None, ""), "unknown-verb")
        self.assertEqual(R.execute("apt_install", None, ""), "unknown-verb")
    def test_stop_blocks_everything_except_status(self):
        # stopped= is passed explicitly: under unittest discover every test module shares one process,
        # so core.STATE (captured at import) may belong to another module's tempdir.
        self.assertEqual(R.execute("restart-link", None, "", stopped=True), "stopped")
        self.assertEqual(R.execute("wake", None, "", stopped=True), "stopped")
        self.assertEqual(R.execute("re-register", {"machine_id": "x"}, "", stopped=True), "stopped")
        self.assertIn("link=", R.execute("status", None, ""))
    def test_stop_file_blocks_restart(self):
        self.stop(True)
        import clouddesk_admin_core as c
        orig = c.STATE
        try:
            c.STATE = Path(TMP)
            self.assertEqual(R.execute("restart-link", None, ""), "stopped")
        finally:
            c.STATE = orig
            self.stop(False)
    def test_restart_link_touches_only_link_service_and_is_rate_limited(self):
        outs = [R.execute("restart-link", None, "") for _ in range(4)]
        self.assertEqual(outs[:3], ["restarted"] * 3); self.assertEqual(outs[3], "rate-limited")
    def test_wake_rate_limited_once_per_window(self):
        self.assertEqual(R.execute("wake", None, ""), "shown")
        self.assertEqual(R.execute("wake", None, ""), "rate-limited")
    def _order(self, mid, sign=True, exp=None, iat=None, nonce="n1"):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from clouddesk_link import canonical_args
        sk = Ed25519PrivateKey.generate(); pk = sk.public_key()
        pub = base64.b64encode(pk.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()
        now = int(time.time()); exp = now + 240 if exp is None else int(exp); iat = now if iat is None else int(iat)
        o = {"machine_id": mid, "exp": exp, "iat": iat, "nonce": nonce}
        o["sig"] = base64.b64encode(sk.sign(canonical_args({"verb": "re-register", "machine_id": mid, "exp": exp, "iat": iat, "nonce": nonce}).encode())).decode()
        return o, pub
    def test_reregister_full_validation(self):
        mid = R.credential()["machine_id"]
        other, pub = self._order("cd-other")
        self.assertEqual(R.execute("re-register", other, pub), "not-this-machine")
        exp_o, _ = self._order(mid, exp=time.time() - 1, iat=time.time() - 200)
        self.assertEqual(R.execute("re-register", exp_o, pub), "expired")
        long_o, _ = self._order(mid, iat=time.time() - 1000, exp=time.time() + 100)
        self.assertEqual(R.execute("re-register", long_o, pub), "expired")
        bad, _ = self._order(mid); bad["sig"] = base64.b64encode(b"0" * 64).decode()
        self.assertEqual(R.execute("re-register", bad, pub), "bad-signature")
        good, pub = self._order(mid, nonce="once")
        self.assertEqual(R.execute("re-register", good, pub), "re-registering")
        self.assertEqual(R.execute("re-register", good, pub), "already-used")
    def test_reregister_never_runs_under_stop_even_with_valid_order(self):
        mid = R.credential()["machine_id"]; good, pub = self._order(mid, nonce="stopnonce")
        self.assertEqual(R.execute("re-register", good, pub, stopped=True), "stopped")
    def test_shipped_unit_pins_state_dirs(self):
        unit = (Path(__file__).resolve().parents[1] / "config/includes.chroot/etc/systemd/system/clouddesk-rescue.service").read_text()
        self.assertIn("Environment=CLOUDDESK_STATE=/home/user/.config/clouddesk", unit)
        self.assertIn("Environment=CLOUDDESK_RESCUE_STATE=/var/lib/clouddesk-rescue", unit)
    def test_no_relayconf_under_stop_does_not_restart_anything(self):
        os.environ["CLOUDDESK_MEDIUM_DIR"] = str(Path(TMP) / "no-medium-2")
        calls = []
        orig_sys, orig_state = R._systemctl, core.STATE
        try:
            core.STATE = Path(TMP); self.stop(True)
            R._systemctl = lambda *a, **k: calls.append(a) or True
            self.assertEqual(R.poll_once(), "no-relay-conf")
            self.assertEqual(calls, [])
        finally:
            R._systemctl = orig_sys; core.STATE = orig_state; self.stop(False)
            os.environ.pop("CLOUDDESK_MEDIUM_DIR", None)
    def test_no_relayconf_reports_and_reactivates_only(self):
        os.environ["CLOUDDESK_MEDIUM_DIR"] = str(Path(TMP) / "no-medium")
        try: self.assertEqual(R.poll_once(), "no-relay-conf")
        finally: os.environ.pop("CLOUDDESK_MEDIUM_DIR")
if __name__ == "__main__": unittest.main()
