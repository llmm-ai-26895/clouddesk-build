import base64, json, os, tempfile, time, unittest, urllib.error, urllib.request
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
    def _mk_link(self, mid="cd-aaaa1111bbbb", sec="L" * 43):
        (Path(TMPU) / "link.json").write_text(json.dumps({"machine_id": mid, "secret": sec}))
        return mid, sec
    def _rm_link(self):
        (Path(TMPU) / "link.json").unlink(missing_ok=True)
    def _audits(self):
        seen = []
        orig = core.audit
        core.audit = lambda *a, **k: seen.append((a, k))
        return seen, orig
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
        # Phase 2 (build-4 rescue wiring): with relay.conf + link.json present, a full cycle
        # (key announce via fake opener + mocked poll) must still write NOTHING under the user dir -
        # the rescue reads link.json/relay.conf there, but every write lands in its own STATE.
        mid, sec = self._mk_link()
        (Path(TMPU) / "relay.conf").write_text("https://relay.invalid\n")
        snap = {p.name: p.read_bytes() for p in Path(TMPU).iterdir()}
        orig_req, orig_pin, orig_op = R._req, R._pinned_relay_host, urllib.request.build_opener
        class _Resp:
            status = 200
            def __enter__(s): return s
            def __exit__(s, *a): return False
        class _Op:
            def open(self, req, timeout=0): return _Resp()
        try:
            c.STATE = a
            R._pinned_relay_host = lambda: "relay.invalid"
            urllib.request.build_opener = lambda *aa, **k: _Op()
            R._req = lambda *aa, **k: (200, {})
            R.poll_once()
            after = {p.name: p.read_bytes() for p in Path(TMPU).iterdir()}
        finally:
            R._req, R._pinned_relay_host, urllib.request.build_opener = orig_req, orig_pin, orig_op
            c.STATE = orig
            self._rm_link(); (Path(TMPU) / "relay.conf").unlink()
        self.assertEqual(after, snap, "rescue wrote into the user state dir during announce+poll")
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
        self.assertEqual(len(c["secret"]), 43)                 # secrets.token_urlsafe(32), on-device
        self.assertNotIn("machine_id", c)                      # the poller answers under the LINK id
    def test_no_link_registered_polls_nothing(self):
        # Without a registered link (no link.json) there is no valid id to poll under: no request at all.
        (Path(TMPU) / "relay.conf").write_text("https://relay.invalid\n")
        calls = []
        orig = R._req
        try:
            R._req = lambda *a, **k: calls.append(a) or (200, {})
            self.assertEqual(R.poll_once(), "no-link")
        finally:
            R._req = orig; (Path(TMPU) / "relay.conf").unlink()
        self.assertEqual(calls, [])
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
        mid, _ = self._mk_link()   # the relay queues verbs under the LINK machine id
        try: self._reregister_full_validation(mid)
        finally: self._rm_link()
    def _reregister_full_validation(self, mid):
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
        mid, _ = self._mk_link()
        try:
            good, pub = self._order(mid, nonce="stopnonce")
            self.assertEqual(R.execute("re-register", good, pub, stopped=True), "stopped")
        finally: self._rm_link()
    def test_reregister_without_link_is_not_this_machine(self):
        good, pub = self._order("cd-aaaa1111bbbb", nonce="nolink")
        self.assertEqual(R.execute("re-register", good, pub), "not-this-machine")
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
class SkewTests(unittest.TestCase):
    """Build-4 clock discipline (cyber 2026-12-10): re-check skew before signing at rescue time via the
    pinned directory's Date header; never widen the relay's +/-300 s window."""
    def setUp(self):
        R._SKEW.update(at=0.0, offset=0.0)
        for f in Path(TMP).glob("rescue-*"): f.unlink()
        j = Path(TMP) / "rescue.json"
        if j.exists(): j.unlink()
        self.seen = []
        self._orig = (R.D.load_config, R.D.server_time, R._now, urllib.request.urlopen)
        urllib.request.urlopen = lambda req, timeout=0: (self.seen.append(req), _FakeResp())[1]
        R.D.load_config = lambda d="/etc/clouddesk": ("https://dir.invalid/directory.json", "root", 0.0)
    def tearDown(self):
        R.D.load_config, R.D.server_time, R._now, urllib.request.urlopen = self._orig
        R._SKEW.update(at=0.0, offset=0.0)
    def _cred(self): return {"machine_id": "cd-aaaa1111bbbb", "secret": "s" * 43}
    def test_req_signs_with_directory_server_time(self):
        R._now = lambda: 1999999600.0            # guest clock 400 s behind
        R.D.server_time = lambda url, timeout=5: 2000000000.0
        R._req("GET", "https://relay.invalid/machine/rescue/poll", None, self._cred())
        self.assertEqual(self.seen[0].headers.get("X-rescue-ts"), "2000000000")
    @staticmethod
    def _raise(*a, **k): raise OSError("no net")
    def test_req_falls_back_to_local_clock_when_check_fails(self):
        R._now = lambda: 1999999600.0
        R.D.server_time = self._raise
        R._req("GET", "https://relay.invalid/machine/rescue/poll", None, self._cred())
        self.assertEqual(self.seen[0].headers.get("X-rescue-ts"), "1999999600")
    def test_skew_check_is_cached_for_ttl(self):
        calls = []
        R._now = lambda: 1999999600.0
        R.D.server_time = lambda url, timeout=5: calls.append(1) or 2000000000.0
        R._req("GET", "https://relay.invalid/machine/rescue/poll", None, self._cred())
        R._req("GET", "https://relay.invalid/machine/rescue/poll", None, self._cred())
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.seen[1].headers.get("X-rescue-ts"), "2000000000")   # offset still applied
    def test_reregister_ttl_uses_relay_now(self):
        # Guest clock 400 s AHEAD: a fresh order (relay-time iat/exp) must not be read as expired.
        mid = "cd-aaaa1111bbbb"
        (Path(TMPU) / "link.json").write_text(json.dumps({"machine_id": mid, "secret": "L" * 43}))
        R._now = lambda: 2000000200.0
        R.D.server_time = lambda url, timeout=5: 1999999800.0
        try:
            order, pub = RescueTests()._order(mid, iat=1999999650, exp=1999999950, nonce="skew1")
            self.assertEqual(R.execute("re-register", order, pub), "re-registering")
        finally:
            (Path(TMPU) / "link.json").unlink(missing_ok=True)

class _FakeResp:
    status = 200
    def read(self): return b"{}"
    def __enter__(self): return self
    def __exit__(self, *a): return False

class AnnounceTests(unittest.TestCase):
    """Build-4 rescue wiring: the one-time /machine/rescue/key announce (cyber-signed design
    2026-12-10): Bearer to the directory-pinned host only, https + no redirects, no secret in
    logs/audit, once per fresh state dir, 409 verified by a poll, mismatch backs off for good."""
    LINK = {"machine_id": "cd-aaaa1111bbbb", "secret": "L" * 43}
    def setUp(self):
        for f in Path(TMP).glob("rescue-*"): f.unlink()
        j = Path(TMP) / "rescue.json"
        if j.exists(): j.unlink()
        (Path(TMPU) / "link.json").write_text(json.dumps(self.LINK))
        (Path(TMPU) / "relay.conf").write_text("https://relay.invalid\n")
        self.seen, self.audits = [], []
        self._orig = (R._req, R._pinned_relay_host, urllib.request.build_opener, core.audit)
        R._pinned_relay_host = lambda: "relay.invalid"
        core.audit = lambda *a, **k: self.audits.append((a, k))
    def tearDown(self):
        R._req, R._pinned_relay_host, urllib.request.build_opener, core.audit = self._orig
        (Path(TMPU) / "link.json").unlink(missing_ok=True)
        (Path(TMPU) / "relay.conf").unlink(missing_ok=True)
    def _opener(self, resp=None, exc=None):
        seen = self.seen
        class Op:
            def open(self, req, timeout=0):
                seen.append(req)
                if exc: raise exc
                return resp or _FakeResp()
        return Op()
    def _http(self, code):
        return urllib.error.HTTPError("https://relay.invalid/machine/rescue/key", code, str(code), {}, None)
    def test_posts_bearer_once_to_pinned_host_and_marks(self):
        captured = {}
        urllib.request.build_opener = lambda *a: (captured.setdefault("handlers", a), self._opener())[1]
        cred = R.credential()
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)
        self.assertIn(R.D._NoRedirect, captured["handlers"])          # redirects are never followed
        self.assertEqual(len(self.seen), 1)
        req = self.seen[0]
        self.assertEqual(req.full_url, "https://relay.invalid/machine/rescue/key")
        self.assertEqual(req.get_method(), "POST")
        self.assertEqual(req.headers.get("Authorization"), "Bearer " + self.LINK["secret"])
        self.assertEqual(req.headers.get("User-agent"), "clouddesk-rescue/1.0")
        body = json.loads(req.data.decode())
        self.assertEqual(body["machine_id"], self.LINK["machine_id"])
        self.assertEqual(body["rescue_secret"], cred["secret"])
        self.assertEqual(cred["announced_for"], self.LINK["machine_id"])
        self.assertEqual(json.loads((Path(TMP) / "rescue.json").read_text())["announced_for"], self.LINK["machine_id"])
        blob = repr(self.audits)                                       # no secret in logs/audit, ever
        self.assertNotIn(self.LINK["secret"], blob)
        self.assertNotIn(cred["secret"], blob)
        self.assertIn(("rescue_key_announced",), [a for a, k in self.audits])
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)  # once per fresh state dir
        self.assertEqual(len(self.seen), 1)
    def test_refuses_unpinned_host_no_request_leaves(self):
        urllib.request.build_opener = lambda *a: self._opener()
        cred = R.credential()
        R.maybe_announce("https://user-writable-evil.invalid", dict(self.LINK), cred)
        self.assertEqual(self.seen, [])
        self.assertNotIn("announced_for", cred)
        self.assertIn(("rescue_announce_unpinned",), [a for a, k in self.audits])
        self.assertNotIn(self.LINK["secret"], repr(self.audits))
    def test_redirect_is_terminal_not_followed(self):
        urllib.request.build_opener = lambda *a: self._opener(exc=self._http(302))
        cred = R.credential()
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)
        self.assertEqual(len(self.seen), 1)                            # no re-issue to a redirect target
        self.assertNotIn("announced_for", cred)
        self.assertIn(("rescue_announce_failed",), [a for a, k in self.audits])
        self.assertEqual([k.get("code") for a, k in self.audits if a == ("rescue_announce_failed",)], [302])
    def test_409_then_authenticating_poll_marks_announced(self):
        urllib.request.build_opener = lambda *a: self._opener(exc=self._http(409))
        R._req = lambda *a, **k: (200, {})
        cred = R.credential()
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)
        self.assertEqual(cred["announced_for"], self.LINK["machine_id"])
        self.assertIn(("rescue_key_announced",), [a for a, k in self.audits])
    def test_409_then_401_mismatch_backs_off_no_retry_loop(self):
        urllib.request.build_opener = lambda *a: self._opener(exc=self._http(409))
        calls = []
        R._req = lambda *a, **k: calls.append(a) or (401, {})
        cred = R.credential()
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)
        self.assertIn(("rescue_key_mismatch",), [a for a, k in self.audits])
        self.assertEqual(cred["announced_for"], self.LINK["machine_id"])   # backed off
        R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)    # no announce retry loop
        self.assertEqual(len(self.seen), 1); self.assertEqual(len(calls), 1)
        self.assertNotIn(self.LINK["secret"], repr(self.audits))
    def test_http_scheme_sends_no_request(self):
        # relay.conf is user-writable: http://<pinned-host> must NOT carry the Bearer out in cleartext.
        urllib.request.build_opener = lambda *a: self._opener()
        cred = R.credential()
        R.maybe_announce("http://relay.invalid", dict(self.LINK), cred)
        self.assertEqual(self.seen, [])
        self.assertNotIn("announced_for", cred)
        self.assertIn(("rescue_announce_unpinned",), [a for a, k in self.audits])
        self.assertNotIn(self.LINK["secret"], repr(self.audits))
    def test_nondefault_port_sends_no_request(self):
        urllib.request.build_opener = lambda *a: self._opener()
        cred = R.credential()
        R.maybe_announce("https://relay.invalid:8443", dict(self.LINK), cred)
        self.assertEqual(self.seen, [])
        self.assertNotIn("announced_for", cred)
        self.assertIn(("rescue_announce_unpinned",), [a for a, k in self.audits])
        self.assertNotIn(self.LINK["secret"], repr(self.audits))
    def test_announce_budget_caps_tries_per_hour(self):
        urllib.request.build_opener = lambda *a: self._opener(exc=OSError("net down"))
        cred = R.credential()
        for _ in range(4):
            j = Path(TMP) / "rescue.json"
            if j.exists(): j.unlink()
            cred = R.credential()
            R.maybe_announce("https://relay.invalid", dict(self.LINK), cred)
        self.assertEqual(len(self.seen), 3)                            # 3 tries/hour, then quiet
        self.assertIn(("rescue_announce_rate_limited",), [a for a, k in self.audits])

if __name__ == "__main__": unittest.main()
