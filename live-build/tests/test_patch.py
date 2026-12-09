import base64, hashlib, io, json, os, sys, tarfile, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_patch as P
import clouddesk_directory as D
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
ROOT = Ed25519PrivateKey.generate(); OTHER = Ed25519PrivateKey.generate()
def b64pub(k): return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
NOW = 1800000000.0
def ts(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
URL = "https://github.com/llmm-ai-26895/clouddesk-build/releases/download/p1/patch-1.tar"
def tarball(files):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for n, d in files.items():
            i = tarfile.TarInfo(n); i.size = len(d); t.addfile(i, io.BytesIO(d))
    return b.getvalue()
def make(files, seq=1, key=ROOT, **kw):
    bun = tarball(files)
    p = {"product": "clouddesk", "kind": "patch", "version": "p%d" % seq, "seq": seq, "min_seq": 0, "issued_at": ts(NOW - 100), "expires_at": ts(NOW + 86400),
         "bundle": {"url": URL, "sha256": hashlib.sha256(bun).hexdigest(), "size": len(bun)}, "files": [{"path": n, "sha256": hashlib.sha256(d).hexdigest()} for n, d in sorted(files.items())]}
    p.update(kw); pb = D.canonical(p)
    raw = json.dumps({"payload_b64": base64.b64encode(pb).decode(), "sig_b64": base64.b64encode(key.sign(pb)).decode(), "key_id": "clouddesk-directory-root"}).encode()
    return raw, bun
def ver(raw, **kw):
    a = dict(root_b64=b64pub(ROOT), now=NOW, build_epoch=NOW - 10 ** 6); a.update(kw); return P.verify_patch(raw, **a)
class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name); self.base = self.d / "base"; self.base.mkdir()
        (self.base / "clouddesk_x.py").write_text("V = 1\n"); (self.base / "index.html").write_text("<p>1</p>"); (self.base / "qrcode").mkdir(); (self.base / "qrcode" / "q.py").write_text("Q=1\n")
        self.root = self.d / "patches"
    def tearDown(self): self.t.cleanup()
    def code(self, raw, **kw):
        with self.assertRaises(P.UpdateError) as c: ver(raw, **kw)
        return c.exception.code
    def test_good_and_signature(self):
        raw, _ = make({"clouddesk_x.py": b"V = 2\n"}); self.assertEqual(ver(raw)["seq"], 1)
        raw2, _ = make({"clouddesk_x.py": b"V = 2\n"}, key=OTHER); self.assertEqual(self.code(raw2), "signature")
    def test_bad_paths_and_kinds(self):
        for n in ("../x.py", "sub/x.py", "x.sh", "etc.conf", ".hidden.py"):
            raw, _ = make({n: b"x"}); self.assertEqual(self.code(raw), "format", n)
        raw, _ = make({"a.py": b"x"}, kind="iso"); self.assertEqual(self.code(raw), "format")
    def test_replay_expiry_url(self):
        raw, _ = make({"a.py": b"A=1\n"}); self.assertEqual(self.code(raw, last_seq=1), "rollback")
        raw, _ = make({"a.py": b"A=1\n"}, expires_at=ts(NOW - 1)); self.assertEqual(self.code(raw), "expired")
        raw, _ = make({"a.py": b"A=1\n"}, bundle={"url": "https://evil.example/p.tar", "sha256": "a" * 64, "size": 5}); self.assertEqual(self.code(raw), "url")
    def test_apply_overlay_and_choose(self):
        raw, bun = make({"clouddesk_x.py": b"V = 2\n"}); m = ver(raw); P.apply(self.root, raw, m, bun, self.base)
        d = self.root / "1"; self.assertEqual((d / "clouddesk_x.py").read_text(), "V = 2\n"); self.assertEqual((d / "index.html").read_text(), "<p>1</p>"); self.assertTrue((d / "qrcode" / "q.py").exists())
        self.assertEqual((self.base / "clouddesk_x.py").read_text(), "V = 1\n")   # image code untouched
        k = b64pub(ROOT); c = P.choose(self.root, k); self.assertEqual((c[1], c[2]), (1, True))
        P.note_start(self.root, 1); P.note_start(self.root, 1); self.assertIsNone(P.choose(self.root, k))   # two starts without good: back to image code
    def test_good_then_rollback(self):
        raw, bun = make({"clouddesk_x.py": b"V = 2\n"}); P.apply(self.root, raw, ver(raw), bun, self.base); k = b64pub(ROOT)
        self.assertTrue(P.mark_good(self.root, 1)); c = P.choose(self.root, k); self.assertEqual((c[1], c[2]), (1, False))
        P.rollback(self.root); self.assertIsNone(P.choose(self.root, k)); self.assertIn(1, P.state(self.root)["rolled_back"])
    def test_tampered_file_not_run(self):
        raw, bun = make({"clouddesk_x.py": b"V = 2\n"}); P.apply(self.root, raw, ver(raw), bun, self.base); P.mark_good(self.root, 1)
        (self.root / "1" / "clouddesk_x.py").write_text("import os\n"); self.assertIsNone(P.choose(self.root, b64pub(ROOT)))
    def test_bundle_mismatch_rejected(self):
        raw, bun = make({"clouddesk_x.py": b"V = 2\n"}); m = ver(raw)
        for bad in (tarball({"clouddesk_x.py": b"V = 3\n"}), tarball({"clouddesk_x.py": b"V = 2\n", "extra.py": b"x=1\n"}), tarball({})):
            with self.assertRaises(P.UpdateError): P.apply(self.root, raw, m, bad, self.base)
        self.assertFalse((self.root / "1").exists())
    def test_syntax_error_rejected(self):
        raw, bun = make({"clouddesk_x.py": b"def (:\n"}); with_ = ver(raw)
        with self.assertRaises(P.UpdateError): P.apply(self.root, raw, with_, bun, self.base)
    def test_symlink_member_rejected(self):
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w") as t:
            i = tarfile.TarInfo("clouddesk_x.py"); i.type = tarfile.SYMTYPE; i.linkname = "/etc/passwd"; t.addfile(i)
        raw, _ = make({"clouddesk_x.py": b"V=2\n"}); m = ver(raw)
        with self.assertRaises(P.UpdateError): P.apply(self.root, raw, m, b.getvalue(), self.base)
if __name__ == "__main__": unittest.main()
