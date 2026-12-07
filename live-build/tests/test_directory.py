import base64, json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_directory as D
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
def pub(k): return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
ROOT, SIGN = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
NOW = 1_800_000_000.0
def make(seq=5, url="https://relay.example.org", iat=NOW - 60, exp=NOW + 24 * 3600, mcv=0, signer=SIGN, root=ROOT, not_after=NOW + 30 * 86400, **extra):
    cert = {"kid": "k1", "pub": pub(SIGN), "not_after": not_after}
    p = {"v": 1, "relay_url": url, "seq": seq, "issued_at": iat, "expires_at": exp, "min_client_version": mcv}; p.update(extra)
    ps = json.dumps(p, sort_keys=True)
    return json.dumps({"cert": cert, "cert_sig": base64.b64encode(root.sign(b"cd-dir-cert|" + D.canonical(cert))).decode(), "payload": ps, "sig": base64.b64encode(signer.sign(b"cd-dir|" + ps.encode())).decode()}).encode()
def code(raw, **kw):
    a = dict(root_b64=pub(ROOT), now=NOW, build_epoch=NOW - 86400, last_seq=0); a.update(kw)
    try: D.verify(raw, **a); return None
    except D.DirectoryError as e: return e.code
class T(unittest.TestCase):
    def test_good(self):
        r = D.verify(make(), pub(ROOT), NOW, NOW - 86400); self.assertEqual((r["relay_url"], r["seq"]), ("https://relay.example.org", 5))
    def test_wrong_root_or_signer_or_tamper(self):
        self.assertEqual(code(make(root=Ed25519PrivateKey.generate())), "signature")
        self.assertEqual(code(make(signer=Ed25519PrivateKey.generate())), "signature")
        raw = json.loads(make()); p = json.loads(raw["payload"]); p["relay_url"] = "https://evil.example.org"; raw["payload"] = json.dumps(p, sort_keys=True)
        self.assertEqual(code(json.dumps(raw).encode()), "signature")
    def test_expiry_lifetime_clock_rollback_version(self):
        self.assertEqual(code(make(exp=NOW - 1, iat=NOW - 3600)), "expired")
        self.assertEqual(code(make(exp=NOW + 3 * 86400)), "expired")              # longer than 48 h
        self.assertEqual(code(make(not_after=NOW - 1)), "expired")                # signing key certificate over
        self.assertEqual(code(make(), build_epoch=NOW + 10), "clock")             # clock before the image build date
        self.assertEqual(code(make(iat=NOW + 4000, exp=NOW + 5000)), "clock")     # issued in the future
        self.assertEqual(code(make(seq=4), last_seq=5), "rollback"); self.assertIsNone(code(make(seq=5), last_seq=5))
        self.assertEqual(code(make(mcv=2)), "version")
    def test_url_rules(self):
        for u in ("http://relay.example.org", "https://user@relay.example.org", "https://relay.example.org/#x", "https://relay.example.org?a=1", "https://127.0.0.1", "https://localhost", "https://relay.example.org:8443", "https://relay.example.org/a b", "https://" + "a" * 250 + ".org", "https://relay.exa\u00e9mple.org"):
            self.assertEqual(code(make(url=u)), "url", u)
        self.assertIsNone(code(make(url="https://team-agent.example.workers.dev/")))
    def test_garbage_is_a_clean_error(self):
        for raw in (b"", b"{}", b"\xff\xfe", b"x" * 9000, json.dumps({"cert": 1}).encode()): self.assertIn(code(raw), ("format",))
    def test_resolve_remembers_seq_and_refuses_rollback_and_unconfigured(self):
        d = Path(tempfile.mkdtemp()); c = d / "etc"; c.mkdir(); st = d / "st"
        with self.assertRaises(D.DirectoryError) as e: D.resolve(st, str(c), NOW, lambda u: b""); 
        self.assertEqual(e.exception.code, "config")
        (c / "directory-url").write_text("https://raw.example.org/dir.json\n"); (c / "directory-root").write_text(pub(ROOT) + "\n"); (c / "build-epoch").write_text(str(NOW - 86400))
        self.assertEqual(D.resolve(st, str(c), NOW, lambda u: make(seq=7))["seq"], 7)
        self.assertEqual(oct(os.stat(st / "directory-seq").st_mode & 0o777), "0o600")
        with self.assertRaises(D.DirectoryError) as e: D.resolve(st, str(c), NOW, lambda u: make(seq=6))
        self.assertEqual(e.exception.code, "rollback")
        self.assertTrue(e.exception.fr and e.exception.ar)
    def test_fetch_is_https_only_no_redirect_capped(self):
        for u in ("http://x.example.org/a", "https://u@x.example.org/a", "https://x.example.org/a#f"):
            with self.assertRaises(D.DirectoryError): D.fetch(u)
        s = (Path(D.__file__)).read_text(); self.assertIn("_NoRedirect", s); self.assertIn("MAX_BYTES + 1", s)
if __name__ == "__main__": unittest.main()
