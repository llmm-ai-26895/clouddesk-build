import base64, hashlib, io, json, os, sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_selfupdate as U
import clouddesk_directory as D
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
try: import pycdlib
except ImportError: pycdlib = None
ROOT = Ed25519PrivateKey.generate(); OTHER = Ed25519PrivateKey.generate()
def b64pub(k): return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
NOW = 1800000000.0
def iso_ts(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
URL = "https://s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/clouddesk-10.iso?X-Amz-Signature=" + "a" * 64
def payload(**kw):
    p = {"product": "clouddesk", "version": "build10", "seq": 12, "issued_at": iso_ts(NOW - 100), "expires_at": iso_ts(NOW + 86400), "min_seq": 9, "iso": {"url": URL, "sha256": "a" * 64, "size": 1000}, "notes": "n"}
    p.update(kw); return p
def envelope(p, key=ROOT, raw=None):
    pb = raw if raw is not None else D.canonical(p)
    return json.dumps({"payload_b64": base64.b64encode(pb).decode(), "sig_b64": base64.b64encode(key.sign(pb)).decode(), "key_id": "clouddesk-directory-root"}).encode()
def check(raw, **kw):
    a = dict(root_b64=b64pub(ROOT), now=NOW, build_epoch=NOW - 10 ** 6, last_seq=0, running_min_seq=0); a.update(kw); return U.verify_manifest(raw, **a)
class ManifestTests(unittest.TestCase):
    def code(self, raw, **kw):
        with self.assertRaises(U.UpdateError) as c: check(raw, **kw)
        return c.exception.code
    def test_good(self): self.assertEqual(check(envelope(payload()))["seq"], 12)
    def test_wrong_key_and_tamper(self):
        self.assertEqual(self.code(envelope(payload(), key=OTHER)), "signature")
        e = json.loads(envelope(payload())); e["payload_b64"] = base64.b64encode(D.canonical(payload(seq=13))).decode(); self.assertEqual(self.code(json.dumps(e).encode()), "signature")
    def test_not_canonical_rejected(self):
        self.assertEqual(self.code(envelope(None, raw=json.dumps(payload(), indent=1).encode())), "format")
    def test_key_id_must_match(self):
        e = json.loads(envelope(payload())); e["key_id"] = "other"; self.assertEqual(self.code(json.dumps(e).encode()), "format")
    def test_replay_downgrade_and_floor(self):
        self.assertEqual(self.code(envelope(payload()), last_seq=12), "rollback"); self.assertEqual(self.code(envelope(payload()), last_seq=40), "rollback")
        self.assertEqual(self.code(envelope(payload()), running_min_seq=13), "rollback")
    def test_expired_and_clock(self):
        self.assertEqual(self.code(envelope(payload(expires_at=iso_ts(NOW - 5)))), "expired"); self.assertEqual(self.code(envelope(payload()), build_epoch=NOW + 5), "clock")
        self.assertEqual(self.code(envelope(payload(issued_at=iso_ts(NOW + 4000), expires_at=iso_ts(NOW + 9000)))), "clock")
    def test_good_b2_iso_url(self):
        b2 = "https://s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/clouddesk-v11.iso?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Signature=abc"
        self.assertEqual(check(envelope(payload(iso={"url": b2, "sha256": "a" * 64, "size": 1000})))["url"], b2)
    def test_bad_iso_urls(self):
        for u in ("http://github.com/llmm-ai-26895/clouddesk-build/releases/download/v/a.iso", "https://evil.example/llmm-ai-26895/clouddesk-build/releases/download/v/a.iso",
                  "https://github.com/llmm-ai-26895/clouddesk-build/releases/download/v/a.iso",
                  "https://github.com/other/repo/releases/download/v/a.iso", "https://user@github.com/llmm-ai-26895/clouddesk-build/releases/download/v/a.iso", "https://github.com/llmm-ai-26895/clouddesk-build/releases/download/v/a.exe"):
            self.assertEqual(self.code(envelope(payload(iso={"url": u, "sha256": "a" * 64, "size": 1000}))), "url", u)
        for u in ("https://s3.us-east-005.backblazeb2.com/other-bucket/x.iso", "https://not-b2.backblazeb2.com/clouddesk-iso-deliver-26895/x.iso",
                  "https://s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/x.exe", "http://s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/x.iso",
                  "https://user@s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/x.iso", "https://s3.us-east-005.backblazeb2.com/clouddesk-iso-deliver-26895/x.iso#frag"):
            self.assertEqual(self.code(envelope(payload(iso={"url": u, "sha256": "a" * 64, "size": 1000}))), "url", u)
    def test_bad_fields(self):
        for kw in ({"seq": True}, {"seq": -1}, {"seq": "12"}, {"product": "x"}, {"iso": {"url": URL, "sha256": "A" * 64, "size": 1000}}, {"iso": {"url": URL, "sha256": "a" * 64, "size": 0}}, {"iso": {"url": URL, "sha256": "a" * 64, "size": 4 * 1024 ** 3}}):
            self.assertEqual(self.code(envelope(payload(**kw))), "format", kw)
    def test_update_url_is_sibling_of_directory(self):
        self.assertEqual(U.update_url("https://raw.githubusercontent.com/x/y/main/directory.json"), "https://raw.githubusercontent.com/x/y/main/update.json")
        with self.assertRaises(U.UpdateError): U.update_url("http://x/y.json")
class FakeResp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): pass
class FakeOpener:
    def __init__(self, data): self.data = data
    def open(self, req, timeout=0): return FakeResp(self.data)
def make_iso(path, with_live=True):
    iso = pycdlib.PyCdlib(); iso.new(interchange_level=3, rock_ridge="1.09")
    iso.add_directory("/LIVE", rr_name="live")
    if with_live:
        for n, rr, data in (("VMLINUZ.;1", "vmlinuz-6.12.0-amd64", b"K" * 3000), ("INITRD.;1", "initrd.img-6.12.0-amd64", b"I" * 5000), ("FILESYST.;1", "filesystem.squashfs", b"S" * 70000)):
            iso.add_fp(io.BytesIO(data), len(data), "/LIVE/" + n, rr_name=rr)
    iso.write(str(path)); iso.close()
class DownloadStageTests(unittest.TestCase):
    def test_download_hash_size_and_cancel(self):
        d = Path(tempfile.mkdtemp()); data = b"x" * 5000; sha = hashlib.sha256(data).hexdigest(); f = d / "a.iso"
        U.download(URL, f, 5000, sha, opener=FakeOpener(data)); self.assertEqual(f.read_bytes(), data)
        for args in ((5000, "0" * 64, data), (4000, sha, data), (6000, sha, data)):
            with self.assertRaises(U.UpdateError) as c: U.download(URL, d / "b.iso", args[0], args[1], opener=FakeOpener(args[2]))
            self.assertEqual(c.exception.code, "hash")
        with self.assertRaises(U.UpdateError) as c: U.download(URL, d / "c.iso", 5000, sha, cancel=lambda: True, opener=FakeOpener(data))
        self.assertEqual(c.exception.code, "cancelled")
        with self.assertRaises(U.UpdateError): U.download("https://evil.example/a.iso", d / "d.iso", 1, "0" * 64, opener=FakeOpener(b"x"))
    @unittest.skipUnless(pycdlib, "pycdlib not installed")
    def test_extract_stage_trial_good_and_rollback_touch_only_images(self):
        base = Path(tempfile.mkdtemp()); root = base / "images"; (base / "persistence.conf").write_text("/home union\n"); (base / "home").mkdir(); (base / "home/keep.txt").write_text("mine")
        iso = base / "t.iso"; make_iso(iso); m = {"version": "b10", "seq": 12, "min_seq": 9, "sha256": "a" * 64, "size": 1}
        d = U.stage(root, m, iso); self.assertEqual((d / "vmlinuz").read_bytes()[:1], b"K"); self.assertEqual((d / "clouddesk.iso").read_bytes(), iso.read_bytes()); self.assertFalse((d / "filesystem.squashfs").exists())
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["12"])   # no temp dirs left
        U.arm_trial(root, 12); self.assertEqual(json.loads((root / "trial.json").read_text())["tries"], 0)
        self.assertFalse(U.mark_good(root, 11)); self.assertTrue(U.mark_good(root, 12)); st = U.state(root); self.assertEqual((st["default"], st["last_applied_seq"]), (12, 12)); self.assertFalse((root / "trial.json").exists())
        U.rollback(root); st = U.state(root); self.assertIsNone(st["default"]); self.assertIn(12, st["rolled_back"]); self.assertEqual(st["last_applied_seq"], 12)
        self.assertEqual((base / "home/keep.txt").read_text(), "mine"); self.assertEqual(sorted(p.name for p in base.iterdir()), ["home", "images", "persistence.conf", "t.iso"])
    @unittest.skipUnless(pycdlib, "pycdlib not installed")
    def test_iso_without_boot_files_is_refused_and_leaves_nothing(self):
        base = Path(tempfile.mkdtemp()); iso = base / "t.iso"; make_iso(iso, with_live=False); root = base / "images"
        with self.assertRaises(U.UpdateError) as c: U.stage(root, {"version": "b", "seq": 5, "min_seq": 0, "sha256": "a" * 64, "size": 1}, iso)
        self.assertEqual(c.exception.code, "iso"); self.assertEqual(list(root.iterdir()), [])
    def test_no_persistence_means_no_update(self):
        os.environ.pop("CLOUDDESK_IMAGES", None)
        if U.images_root() is None:
            with self.assertRaises(U.UpdateError) as c: U.check_and_stage(root=None)
            self.assertEqual(c.exception.code, "nopersist")
    @unittest.skipUnless(pycdlib, "pycdlib not installed")
    def test_full_cycle_with_fake_network(self):
        base = Path(tempfile.mkdtemp()); conf = base / "conf"; conf.mkdir(); (conf / "directory-url").write_text("https://raw.githubusercontent.com/x/y/main/directory.json\n"); (conf / "directory-root").write_text(b64pub(ROOT) + "\n"); (conf / "build-epoch").write_text(str(NOW - 10 ** 6))
        iso = base / "t.iso"; make_iso(iso); data = iso.read_bytes(); root = base / "images"
        seq = int(NOW - 10 ** 6) + 100   # epoch-convention seq: must clear the build-epoch floor
        raw = envelope(payload(seq=seq, iso={"url": URL, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}))
        got = []; r = U.check_and_stage(conf_dir=str(conf), root=root, now=NOW, fetcher=lambda u: got.append(u) or raw, opener=FakeOpener(data), workdir=base / "work")
        self.assertEqual(got, ["https://raw.githubusercontent.com/x/y/main/update.json"]); self.assertEqual(r["state"], "staged"); self.assertTrue((root / str(seq) / "vmlinuz").exists()); self.assertFalse(list((base / "work").glob("*.iso")))
        r2 = U.check_and_stage(conf_dir=str(conf), root=root, now=NOW, fetcher=lambda u: raw, opener=FakeOpener(b"")); self.assertEqual(r2["state"], "staged")   # same seq: nothing downloaded again
        bad = envelope(payload(seq=seq), key=OTHER)
        with self.assertRaises(U.UpdateError): U.check_and_stage(conf_dir=str(conf), root=root, now=NOW, fetcher=lambda u: bad, opener=FakeOpener(b""))
    def test_build_epoch_floor_on_fresh_state(self):
        # Build-4 rollback floor (cyber 2026-12-10): on a fresh partition (no state.json) a manifest signed BEFORE
        # the running build's epoch is refused as rollback; one signed after clears the floor and reaches download.
        base = Path(tempfile.mkdtemp()); conf = base / "conf"; conf.mkdir()
        (conf / "directory-url").write_text("https://raw.githubusercontent.com/x/y/main/directory.json\n"); (conf / "directory-root").write_text(b64pub(ROOT) + "\n"); (conf / "build-epoch").write_text(str(NOW - 100))
        root = base / "images"
        old = envelope(payload(seq=int(NOW - 100) - 60))   # signed 60 s before this build
        with self.assertRaises(U.UpdateError) as c: U.check_and_stage(conf_dir=str(conf), root=root, now=NOW, fetcher=lambda u: old, opener=FakeOpener(b""))
        self.assertEqual(c.exception.code, "rollback")
        new = envelope(payload(seq=int(NOW - 100) + 60))   # signed 60 s after this build: passes verify, fails only the fake download
        with self.assertRaises(U.UpdateError) as c: U.check_and_stage(conf_dir=str(conf), root=root, now=NOW, fetcher=lambda u: new, opener=FakeOpener(b""), workdir=base / "work")
        self.assertEqual(c.exception.code, "hash")
        self.assertEqual(U.state(root)["last_applied_seq"], 0)   # the floor is never persisted
