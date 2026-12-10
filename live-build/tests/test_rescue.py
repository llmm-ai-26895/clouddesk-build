import base64, json, os, tempfile, time, unittest
from pathlib import Path
TMP = tempfile.mkdtemp()
TMPU = tempfile.mkdtemp()
os.environ["CLOUDDESK_STATE"] = TMP
os.environ["CLOUDDESK_RESCUE_STATE"] = TMP
os.environ["CLOUDDESK_USER_STATE"] = TMPU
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
    def test_root_rescue_never_writes_user_state(self):
        # Boot-order regression (VM acceptance 2026-12-10): root rescue ran first, created admin-audit.log
        # root-owned in the USER dir, and clouddesk-link crash-looped on PermissionError. A rescue cycle may
        # write ONLY in its own dirs (core.STATE patched to A here, R.STATE=TMP), never under CLOUDDESK_USER_STATE.
        import clouddesk_admin_core as c
        a = Path(tempfile.mkdtemp())
        before = set(Path(TMPU).iterdir())
        orig = c.STATE
        try:
            c.STATE = a
            R.poll_once()   # no relay conf anywhere -> audits + DRYRUN autoactivate restart
        finally:
            c.STATE = orig
        self.assertEqual(set(Path(TMPU).iterdir()), before, "rescue wrote into the user state dir")
        self.assertFalse((Path(TMPU) / "admin-audit.log").exists())
        self.assertTrue((a / "admin-audit.log").exists(), "rescue audit must land in its own STATE")
        self.assertTrue((Path(TMP) / "rescue.json").exists())
    def test_user_stop_file_blocks_all_but_status(self):
        # The red Stop file lives in the USER dir (the link runs as the user); root rescue must honor it.
        (Path(TMPU) / "link-stop").touch()
        try:
            self.assertEqual(R.execute("restart-link", None, ""), "stopped")
            self.assertEqual(R.execute("wake", None, ""), "stopped")
            self.assertEqual(R.execute("re-register", {"machine_id": "x"}, ""), "stopped")
            self.assertIn("stop=True", R.execute("status", None, ""))
        finally:
            (Path(TMPU) / "link-stop").unlink()
    def test_unit_pins_both_state_dirs(self):
        unit = (Path(__file__).resolve().parents[1] / "config" / "includes.chroot" / "etc" / "systemd" / "system" / "clouddesk-rescue.service").read_text()
        self.assertIn("Environment=CLOUDDESK_STATE=/var/lib/clouddesk-rescue", unit)
        self.assertIn("Environment=CLOUDDESK_USER_STATE=/home/user/.config/clouddesk", unit)
    def test_relay_conf_read_from_user_state(self):
        # relay_url() must read the user dir (autoactivate writes there), not the root rescue STATE.
        (Path(TMPU) / "relay.conf").write_text("https://relay-from-user-dir.invalid\n")
        try:
            self.assertEqual(R.relay_url(), "https://relay-from-user-dir.invalid")
        finally:
            (Path(TMPU) / "relay.conf").unlink()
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
        self.assertIn("Environment=CLOUDDESK_STATE=/var/lib/clouddesk-rescue", unit)
        self.assertIn("Environment=CLOUDDESK_RESCUE_STATE=/var/lib/clouddesk-rescue", unit)
        self.assertIn("Environment=CLOUDDESK_USER_STATE=/home/user/.config/clouddesk", unit)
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
    def test_req_sets_rescue_user_agent(self):
        # Edge regression (VM acceptance 2026-12-10): Cloudflare error 1010 bans urllib's default
        # "Python-urllib/3.x" UA; every daemon poll 403'd at the edge and poll_once read it as "idle".
        import urllib.request as u
        seen = {}
        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b"{}"
        orig = u.urlopen
        u.urlopen = lambda req, timeout=0: (seen.__setitem__("req", req), FakeResp())[1]
        try:
            R._req("GET", "https://relay.invalid/machine/rescue/poll", None, {"machine_id": "cd-0123456789ab", "secret": "s" * 40})
        finally:
            u.urlopen = orig
        self.assertEqual(seen["req"].headers.get("User-agent"), "clouddesk-rescue/1.0")

    def test_shipped_relay_requests_all_set_user_agent(self):
        # Invariant from cyber's 2026-12-10 static sweep: every urllib Request in the shipped tree that can
        # cross the Cloudflare edge sets an explicit User-Agent (edge error 1010 bans the urllib default).
        # clouddesk_preview.py / clouddesk_changeset.py are localhost-only and exempt (cyber classification).
        lib = Path(__file__).resolve().parents[1] / "config" / "includes.chroot" / "usr" / "local" / "lib" / "clouddesk"
        exempt = {"clouddesk_preview.py", "clouddesk_changeset.py"}
        bad = []
        for f in sorted(lib.glob("*.py")):
            if f.name in exempt: continue
            src = f.read_text(); i = 0
            while True:
                i = src.find("urllib.request.Request(", i)
                if i < 0: break
                depth, j = 1, i + len("urllib.request.Request(")
                while j < len(src):
                    if src[j] == "(": depth += 1
                    elif src[j] == ")":
                        depth -= 1
                        if depth == 0: break
                    j += 1
                if "User-Agent" not in src[i:j + 1]: bad.append(f.name + ":" + str(src[:i].count("\n") + 1))
                i = j + 1
        self.assertEqual(bad, [])
if __name__ == "__main__": unittest.main()
