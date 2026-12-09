import base64, hashlib, io, json, os, sys, tarfile, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_changeset as C
import clouddesk_directory as D
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
ROOT = Ed25519PrivateKey.generate(); OTHER = Ed25519PrivateKey.generate()
def b64pub(k): return base64.b64encode(k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
NOW = 1800000000.0
def ts(t): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))
URL = "https://github.com/llmm-ai-26895/clouddesk-build/releases/download/c1/cs-1.tar"
def sha(b): return hashlib.sha256(b).hexdigest()
def tarball(blobs):
    b = io.BytesIO()
    with tarfile.open(fileobj=b, mode="w") as t:
        for d in blobs:
            i = tarfile.TarInfo(sha(d)); i.size = len(d); t.addfile(i, io.BytesIO(d))
    return b.getvalue()
def make(ops, blobs=(), seq=1, key=ROOT, **kw):
    p = {"product": "clouddesk", "kind": "changeset", "version": "c%d" % seq, "seq": seq, "min_seq": 0, "issued_at": ts(NOW - 100), "expires_at": ts(NOW + 86400), "ops": ops}
    bun = tarball(blobs) if blobs else None
    if bun: p["bundle"] = {"url": URL, "sha256": sha(bun), "size": len(bun)}
    p.update(kw); pb = D.canonical(p)
    return json.dumps({"payload_b64": base64.b64encode(pb).decode(), "sig_b64": base64.b64encode(key.sign(pb)).decode(), "key_id": "clouddesk-directory-root"}).encode(), bun
def ver(raw, **kw):
    a = dict(root_b64=b64pub(ROOT), now=NOW, build_epoch=NOW - 10 ** 6); a.update(kw); return C.verify_changeset(raw, **a)
def put(path, data, mode="0644"): return {"op": "put_file", "path": path, "sha256": sha(data), "mode": mode}
class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name); self.fs = str(self.d / "fs"); self.root = self.d / "cs"; self.calls = []
        (Path(self.fs) / "etc/xdg").mkdir(parents=True); (Path(self.fs) / "etc/xdg/a.conf").write_text("old\n")
    def tearDown(self): self.t.cleanup()
    def runner(self, fail=()):
        def r(c): self.calls.append(c); return 1 if c[0] in fail or " ".join(c[:2]) in fail else 0
        return r
    def code(self, raw, **kw):
        with self.assertRaises(C.UpdateError) as c: ver(raw, **kw)
        return c.exception.code
    def test_path_rules(self):
        for p in ("/etc/xdg/a.conf", "/usr/local/share/x/y.txt", "/etc/systemd/system/new.service", "/etc/NetworkManager/conf.d/a.conf", "/etc/clouddesk/extra.conf"): self.assertTrue(C.valid_path(p), p)
        for p in ("/etc/passwd", "/etc/clouddesk/directory-root", "/etc/clouddesk/directory-url", "/etc/clouddesk/relay-pubkey", "/usr/local/lib/clouddesk/clouddesk_link.py", "/usr/local/bin/clouddesk-link",
                  "/usr/local/sbin/clouddesk-changeset", "/etc/systemd/system/clouddesk-link.service", "/etc/systemd/system/clouddesk-link.service.d/x.conf", "/etc/xdg/../passwd", "/etc/xdg/persistence.conf",
                  "/boot/grub/grub.cfg", "/home/user/.x", "relative", "/etc/xdg/a b", "/etc/xdg//a", "/etc/xdg/", "/usr/local/etc/vault/x", "/etc/sudoers.d/x", "/usr/local/bin/link-stop"): self.assertFalse(C.valid_path(p), p)
    def test_op_rules(self):
        bad = [{"op": "run", "cmd": "id"}, {"op": "systemctl", "action": "stop", "unit": "a.service"}, {"op": "systemctl", "action": "restart", "unit": "clouddesk-link.service"}, {"op": "systemctl", "action": "mask", "unit": "ssh.service"},
               {"op": "systemctl", "action": "enable", "unit": "../a.service"}, {"op": "apt_install", "package": "x;rm", "version": "1"}, {"op": "apt_install", "package": "curl"}, {"op": "persist_union", "dir": "/etc"},
               {"op": "put_file", "path": "/etc/xdg/a", "sha256": "a" * 64, "mode": "4755"}, {"op": "put_file", "path": "/etc/xdg/a", "sha256": "a" * 64, "mode": "0644", "extra": 1}]
        for o in bad:
            raw, _ = make([o]); self.assertEqual(self.code(raw), "format", o)
        good = [{"op": "systemctl", "action": "enable", "unit": "foo.service"}, {"op": "apt_install", "package": "htop", "version": "3.4.1-5"}, {"op": "persist_union", "dir": "/usr/local/share/foo"}, {"op": "delete_file", "path": "/etc/xdg/a.conf"}]
        raw, _ = make(good); self.assertEqual(ver(raw)["seq"], 1)
    def test_signature_replay_expiry_url(self):
        raw, _ = make([{"op": "delete_file", "path": "/etc/xdg/a.conf"}], key=OTHER); self.assertEqual(self.code(raw), "signature")
        raw, _ = make([{"op": "delete_file", "path": "/etc/xdg/a.conf"}]); self.assertEqual(self.code(raw, last_seq=1), "rollback")
        raw, _ = make([{"op": "delete_file", "path": "/etc/xdg/a.conf"}], expires_at=ts(NOW - 1)); self.assertEqual(self.code(raw), "expired")
        raw, _ = make([put("/etc/xdg/b.conf", b"x")], [b"x"], bundle={"url": "https://evil.example/c.tar", "sha256": "a" * 64, "size": 5}); self.assertEqual(self.code(raw), "url")
        raw, _ = make([put("/etc/xdg/b.conf", b"x")], [b"x"], kind="patch"); self.assertEqual(self.code(raw), "format")
    def test_apply_ok_and_rollback(self):
        data = b"new\n"; ops = [put("/etc/xdg/a.conf", data), put("/etc/xdg/b.conf", b"b\n", "0755"), {"op": "systemctl", "action": "enable", "unit": "foo.service"}, {"op": "persist_union", "dir": "/usr/local/share/foo"}]
        raw, bun = make(ops, [data, b"b\n"]); m = ver(raw); conf = self.d / "persistence.conf"; conf.write_text("/home union\n")
        r = C.apply_changeset(self.root, raw, m, bun, lambda mm: True, fs=self.fs, runner=self.runner(fail=("systemctl is-enabled",)), conf_path=str(conf))
        self.assertEqual(r["state"], "applied"); self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "new\n"); self.assertEqual(os.stat(self.fs + "/etc/xdg/b.conf").st_mode & 0o777, 0o755)
        self.assertIn("/usr/local/share/foo union", conf.read_text()); self.assertIn(["systemctl", "enable", "foo.service"], self.calls)
        self.assertTrue(C.rollback(self.root, 1, b64pub(ROOT), fs=self.fs, runner=self.runner(), conf_path=str(conf)))
        self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "old\n"); self.assertFalse((Path(self.fs) / "etc/xdg/b.conf").exists()); self.assertEqual(conf.read_text(), "/home union\n")
        self.assertIn(["systemctl", "disable", "foo.service"], self.calls); self.assertIn(1, C.state(self.root)["rolled_back"])
    def test_health_failure_undoes_everything(self):
        raw, bun = make([put("/etc/xdg/a.conf", b"new\n"), {"op": "delete_file", "path": "/etc/xdg/gone.conf"}], [b"new\n"]); m = ver(raw)
        r = C.apply_changeset(self.root, raw, m, bun, lambda mm: False, fs=self.fs, runner=self.runner())
        self.assertEqual(r["state"], "undone"); self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "old\n"); self.assertIn(1, C.state(self.root)["failed"])
    def test_midway_failure_undoes_earlier_ops(self):
        raw, bun = make([put("/etc/xdg/a.conf", b"new\n"), {"op": "apt_install", "package": "htop", "version": "3.4.1-5"}], [b"new\n"]); m = ver(raw)
        r = C.apply_changeset(self.root, raw, m, bun, lambda mm: True, fs=self.fs, runner=self.runner(fail=("apt-get",)))
        self.assertEqual(r["state"], "undone"); self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "old\n")
        self.assertIn(["apt-get", "remove", "-y", "htop"], self.calls)
    def test_bundle_must_match_signed_hashes(self):
        raw, bun = make([put("/etc/xdg/a.conf", b"new\n")], [b"new\n"]); m = ver(raw)
        for bad in (tarball([b"evil\n"]), tarball([b"new\n", b"extra\n"]), None):
            with self.assertRaises((C.UpdateError, TypeError)): C.apply_changeset(self.root, raw, m, bad, lambda mm: True, fs=self.fs, runner=self.runner())
        self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "old\n")
    def test_symlink_target_refused(self):
        os.symlink("/etc/hostname", self.fs + "/etc/xdg/l.conf"); raw, bun = make([put("/etc/xdg/l.conf", b"x\n")], [b"x\n"]); m = ver(raw)
        r = C.apply_changeset(self.root, raw, m, bun, lambda mm: True, fs=self.fs, runner=self.runner()); self.assertEqual(r["state"], "undone")
    def test_boot_reapply_after_fresh_system(self):
        raw, bun = make([put("/etc/xdg/a.conf", b"new\n")], [b"new\n"]); m = ver(raw)
        C.apply_changeset(self.root, raw, m, bun, lambda mm: True, fs=self.fs, runner=self.runner())
        (Path(self.fs) / "etc/xdg/a.conf").write_text("fresh image\n")
        self.assertEqual(C.reapply_boot(self.root, b64pub(ROOT), fs=self.fs, runner=self.runner()), [1]); self.assertEqual((Path(self.fs) / "etc/xdg/a.conf").read_text(), "new\n")
        (self.root / "1" / "blob-" / "x") if False else None
        for f in (self.root / "1").glob("blob-*"): f.write_text("tampered")
        (Path(self.fs) / "etc/xdg/a.conf").write_text("fresh image\n"); self.assertEqual(C.reapply_boot(self.root, b64pub(ROOT), fs=self.fs, runner=self.runner()), [])
    def test_health_default_needs_all(self):
        sd = self.d / "st"; sd.mkdir(); m = {"ops": [{"op": "systemctl", "action": "restart", "unit": "foo.service"}]}
        (sd / "link-state.json").write_text(json.dumps({"relay": "ok", "t": time.time()}))
        self.assertFalse(C.default_health(m, sd, panel_port=1, runner=lambda c: 0, timeout=0, sleep=lambda s: None))   # panel not answering
if __name__ == "__main__": unittest.main()
