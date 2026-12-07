import base64, json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_activate as A, clouddesk_directory as D
from test_directory import ROOT, SIGN, NOW, make, pub
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
RELAY = Ed25519PrivateKey.generate()
R = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local"
CODE = "12345678"
def setup():
    d = Path(tempfile.mkdtemp()); c = d / "etc"; c.mkdir()
    (c / "directory-url").write_text("https://raw.example.org/dir.json\n"); (c / "directory-root").write_text(pub(ROOT) + "\n"); (c / "build-epoch").write_text(str(NOW - 86400)); (c / "relay-pubkey").write_text(pub(RELAY) + "\n")
    return d / "st", str(c)
def good_prover(url, key): return A.relay_proves_identity(url, key, opener=FakeOpener(RELAY))
class FakeResp:
    def __init__(s, body, status=200): s.b, s.status = body, status
    def __enter__(s): return s
    def __exit__(s, *a): return False
    def read(s, n=-1): return s.b
class FakeOpener:
    def __init__(s, key, status=200, junk=False): s.key, s.status, s.junk, s.urls = key, status, junk, []
    def open(s, req, timeout=0):
        s.urls.append(req.full_url); n = req.full_url.split("n=")[1]
        sig = base64.b64encode(s.key.sign(b"cd-hello|" + (b"x" if s.junk else n.encode()))).decode()
        return FakeResp(json.dumps({"sig": sig}).encode(), s.status)
class T(unittest.TestCase):
    def test_happy_path_writes_url_only_0600_and_audits(self):
        st, c = setup(); log = []
        r = A.activate(st, c, fetcher=lambda u: make(seq=9), prover=good_prover, audit=lambda e, **k: log.append((e, k)), now=NOW, code=CODE)
        self.assertEqual((r["relay_host"], r["seq"]), ("relay.example.org", 9))
        f = st / "relay.conf"; self.assertEqual(f.read_text(), "https://relay.example.org\n"); self.assertEqual(oct(os.stat(f).st_mode & 0o777), "0o600")
        self.assertFalse((st / "link.json").exists())                                    # the machine secret is never in this file or touched here
        self.assertEqual(log[-1], ("activate", {"result": "ok", "seq": 9}))
    def test_relay_that_cannot_prove_identity_gets_nothing_written(self):
        st, c = setup(); log = []
        for prover in (lambda u, k: A.relay_proves_identity(u, k, opener=FakeOpener(Ed25519PrivateKey.generate())), lambda u, k: A.relay_proves_identity(u, k, opener=FakeOpener(RELAY, junk=True)), lambda u, k: A.relay_proves_identity(u, k, opener=FakeOpener(RELAY, status=500))):
            with self.assertRaises(A.ActivateError) as e: A.activate(st, c, fetcher=lambda u: make(), prover=prover, audit=lambda *a, **k: log.append(k), now=NOW, code=CODE)
            self.assertEqual(e.exception.code, "hello"); self.assertTrue(e.exception.fr and e.exception.ar)
        self.assertFalse((st / "relay.conf").exists())
    def test_failures_are_clean_and_write_nothing(self):
        st, c = setup()
        with self.assertRaises(A.ActivateError) as e: A.activate(st, c, net_ok=lambda: False, now=NOW, code=CODE)
        self.assertEqual(e.exception.code, "net")
        with self.assertRaises(D.DirectoryError) as e: A.activate(st, c, fetcher=lambda u: make(signer=Ed25519PrivateKey.generate()), prover=good_prover, now=NOW, code=CODE)
        self.assertEqual(e.exception.code, "signature")
        with self.assertRaises(D.DirectoryError) as e: A.activate(st, c, fetcher=lambda u: make(url="http://relay.example.org"), prover=good_prover, now=NOW, code=CODE)
        self.assertEqual(e.exception.code, "url"); self.assertFalse((st / "relay.conf").exists())
        (Path(c) / "relay-pubkey").write_text("")
        with self.assertRaises(A.ActivateError) as e: A.activate(st, c, fetcher=lambda u: make(), prover=good_prover, now=NOW, code=CODE)
        self.assertEqual(e.exception.code, "nokey")
    def test_code_is_validated_first_and_written_one_shot_0600_after_success(self):
        st, c = setup(); calls = []
        for bad in ("", "1234567", "123456789", "1234567a", "١٢٣٤٥٦٧٨", " "):
            with self.assertRaises(A.ActivateError) as e: A.activate(st, c, fetcher=lambda u: calls.append(u), prover=good_prover, now=NOW, code=bad)
            self.assertEqual(e.exception.code, "code"); self.assertTrue(e.exception.fr and e.exception.ar)
        self.assertEqual(calls, []); self.assertFalse((st / "relay.conf").exists()); self.assertFalse((st / "activation-code").exists())
        A.activate(st, c, fetcher=lambda u: make(seq=9), prover=good_prover, now=NOW, code=" 12345678 ")
        f = st / "activation-code"; self.assertEqual(f.read_text(), "12345678\n"); self.assertEqual(oct(os.stat(f).st_mode & 0o777), "0o600")
    def test_no_code_file_when_the_relay_fails_the_proof(self):
        st, c = setup()
        with self.assertRaises(A.ActivateError): A.activate(st, c, fetcher=lambda u: make(), prover=lambda u, k: False, now=NOW, code=CODE)
        self.assertFalse((st / "activation-code").exists())
    def test_code_never_in_audit(self):
        st, c = setup(); log = []; A.activate(st, c, fetcher=lambda u: make(), prover=good_prover, audit=lambda e, **k: log.append((e, k)), now=NOW, code=CODE)
        self.assertNotIn(CODE, repr(log))
    def test_hello_request_shape(self):
        o = FakeOpener(RELAY); self.assertTrue(A.relay_proves_identity("https://relay.example.org", pub(RELAY), nonce="ab" * 16, opener=o))
        self.assertEqual(o.urls, ["https://relay.example.org/machine/hello?n=" + "ab" * 16])
        self.assertFalse(A.relay_proves_identity("http://relay.example.org", pub(RELAY), opener=o))
    def test_wiring_is_local_only_and_launcher_reads_state_conf(self):
        a = (R / "lib/clouddesk/clouddesk_agent.py").read_text(); self.assertIn('action=="activate_team"', a)
        import clouddesk_admin_tools as T_; self.assertFalse([n for n in T_.TOOLS if "activ" in n])            # not a team tool
        self.assertIn("$HOME/.config/clouddesk}/relay.conf", (R / "bin/clouddesk-link").read_text())
        self.assertIn('LINK_STATE/"relay.conf"', a); h = (R / "lib/clouddesk/index.html").read_text(); self.assertIn('id="sm-activate"', h); self.assertIn("sm-save-b", h)
class Source(unittest.TestCase):
    def test_effective_host_and_source_in_link_state_in_launcher_order(self):
        import clouddesk_agent as ag
        d = Path(tempfile.mkdtemp()); usb = d / "usb"; usb.mkdir(); etc = d / "etc.conf"; st = d / "st"; st.mkdir()
        old = (ag.LINK_STATE, dict(os.environ))
        ag.LINK_STATE = st; os.environ["CLOUDDESK_MEDIUM_DIR"] = str(usb); os.environ["CLOUDDESK_RELAY_CONF"] = str(etc)
        try:
            self.assertIsNone(ag.relay_source()); self.assertFalse(ag.relay_configured())
            (st / "relay.conf").write_text("https://local.example.org/path?x=1\n"); self.assertEqual(ag.relay_source(), ("local.example.org", "local"))
            etc.write_text("# c\nhttps://image.example.org\n"); self.assertEqual(ag.relay_source(), ("image.example.org", "image"))
            (usb / "clouddesk-relay.conf").write_text("https://usb.example.org\n"); self.assertEqual(ag.relay_source(), ("usb.example.org", "usb"))
            s = ag.read_link_state(); self.assertEqual((s["relay_host"], s["relay_source"]), ("usb.example.org", "usb"))
            self.assertNotIn("path", json.dumps({k: s[k] for k in ("relay_host", "relay_source")}))                         # host only
        finally:
            ag.LINK_STATE = old[0]; os.environ.clear(); os.environ.update(old[1])
        h = (R / "lib/clouddesk/index.html").read_text(); self.assertIn('id="sm-relayinfo"', h)
if __name__ == "__main__": unittest.main()
