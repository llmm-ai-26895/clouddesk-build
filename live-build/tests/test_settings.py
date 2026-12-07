import json, os, subprocess, sys, tempfile, unittest, re, shutil, tarfile, io
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"; TT = B.parent / "team-tools"
sys.path.insert(0, str(LIB)); sys.path.insert(0, str(TT))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_settings as sg, clouddesk_selftest as stt, importlib.util
spec = importlib.util.spec_from_file_location("sb", TT / "settings-backup.py"); sb = importlib.util.module_from_spec(spec); spec.loader.exec_module(sb)
def env():
    d = Path(tempfile.mkdtemp()); (d / "etc/default").mkdir(parents=True); (d / "proc").mkdir()
    (d / "etc/machine-id").write_text("0123456789abcdef0123456789abcdef\n"); (d / "etc/default/locale").write_text('LANG=fr_CA.UTF-8\nLC_ALL="SECRETLOOKING1234567890ABCDEF"\n'); (d / "etc/default/keyboard").write_text('XKBLAYOUT="fr"\n')
    (d / "proc/meminfo").write_text("MemTotal: 2000000 kB\n"); (d / "proc/cmdline").write_text("quiet clouddesk.safe=1 token=abcdefghijklmnop\n"); (d / "home/CloudDeskWorkspace").mkdir(parents=True)
    return d
class D(unittest.TestCase):
    def setUp(self):
        self.d = env(); self.p = mock.patch.dict(os.environ, {"CLOUDDESK_ETC": str(self.d / "etc"), "CLOUDDESK_PROC": str(self.d / "proc"), "CLOUDDESK_WORK_HOME": str(self.d / "home"), "CLOUDDESK_PERSIST": str(self.d / "nope")}); self.p.start()
        self.q = mock.patch.object(stt, "run", return_value={"checks": [{"key": "network", "status": "green", "fr": "Réseau SECRET-NAME"}, {"key": "bad key!", "status": "red"}]}); self.q.start()
    def tearDown(self): self.p.stop(); self.q.stop()
    def test_exact_keys_and_values(self):
        c = sg.collect({"relay": "ok"}); self.assertEqual(tuple(c), sg.ALLOWED)
        self.assertEqual((c["lang"], c["keyboard"], c["ram_class"], c["safe_mode"], c["relay_configured"], c["persistence_on"]), ("fr_CA", "fr", "1-2GB", True, True, False)); self.assertEqual(c["selftest"], {"network": "green"})
    def test_planted_secrets_never_appear(self):
        s = json.dumps(sg.collect({"relay": "ok", "pair_code": "123456", "token": "abcdefghijklmnopqrstuvwxyz0123456789ABCD"}))
        for bad in ("SECRETLOOKING", "abcdefghijklmnop", "123456", "SECRET-NAME", "0123456789abcdef0123"): self.assertNotIn(bad, s)
    def test_device_id_is_hash_only(self):
        i = sg.device_id(); self.assertRegex(i, r"^[0-9a-f]{12}$"); self.assertNotIn("0123456789abcdef", i)
    def test_save_file_perms_keep14(self):
        for n in range(20):
            r = self.d / "home/CloudDeskWorkspace/Résultats-équipe"; r.mkdir(exist_ok=True); (r / f"reglages-x{n:02d}-2026-01-{n+1:02d}.json").write_text("{}"); os.utime(r / f"reglages-x{n:02d}-2026-01-{n+1:02d}.json", (n + 1, n + 1))
        o = sg.save({"relay": "off"}); self.assertTrue(o["ok"]); f = r / o["file"]; self.assertEqual(oct(f.stat().st_mode)[-3:], "600"); self.assertEqual(len(list(r.glob("reglages-*.json"))), 14)
        self.assertLess(f.stat().st_size, 2000)
    def test_no_restore_and_no_network_code(self):
        s = (LIB / "clouddesk_settings.py").read_text()
        for bad in ("subprocess", "urllib", "socket", "requests", "json.load(", "json.loads(", "restore("): self.assertNotIn(bad.replace("restore(", "def restore"), s) if bad == "restore(" else self.assertNotIn(bad, s)
        a = (LIB / "clouddesk_agent.py").read_text(); self.assertIn('pth=="/api/settings" and payload=={"op":"save"}', a); self.assertNotIn('path=="/api/settings"', a)
    def test_panel(self):
        h = (LIB / "index.html").read_text(); self.assertIn('id="sm-sg"', h); self.assertIn("Sauvegarder mes réglages / حفظ إعداداتي", h)
        ids = re.findall(r'\bid="([^"]+)"', h); self.assertEqual(len(ids), len(set(ids)))
class T(unittest.TestCase):
    def stage(self):
        s = Path(tempfile.mkdtemp()); (s / "workflows").mkdir(); (s / "docs").mkdir(); (s / "devices").mkdir(); (s / "extra").mkdir()
        (s / "schedules.json").write_text('[{"prompt":"check relay","interval":5}]'); (s / "roster.json").write_text('["fwd-a","rcv-b"]'); (s / "workflows/build.yml").write_text("name: build\n"); (s / "docs/design.md").write_text("# design\n")
        (s / "devices/reglages-abc-2026-12-07.json").write_text(json.dumps({"schema": 1, "date": "2026-12-07", "device": "abc", "lang": "fr_CA", "evil": "hello", "selftest": {}}))
        (s / "extra/other.md").write_text("not allowlisted"); (s / "docs/leak.md").write_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz\n"); (s / "workflows/leak.yml").write_text("k: " + "A" * 45 + "\n")
        (s / "devices/reglages-bad-1.json").write_text("not json"); os.symlink("/etc/passwd", s / "docs/link.md"); (s / "docs/mac.md").write_text("aa:bb:cc:dd:ee:ff")
        return s
    def key(self): k = Path(tempfile.mkdtemp()) / "k"; k.write_text("test-key-not-real"); return k
    def test_gather_allowlist_and_secret_skip(self):
        files, skipped = sb.gather(self.stage()); names = sorted(n for n, _ in files)
        self.assertEqual(names, ["devices/reglages-abc-2026-12-07.json", "docs/design.md", "roster.json", "schedules.json", "workflows/build.yml"])
        self.assertEqual(sorted(skipped), ["devices/reglages-bad-1.json", "docs/leak.md", "docs/mac.md", "workflows/leak.yml"])
        dev = dict(files)["devices/reglages-abc-2026-12-07.json"].decode(); self.assertNotIn("evil", dev)
    def test_end_to_end_encrypted_output(self):
        if not shutil.which("openssl"): self.skipTest("no openssl")
        out = Path(tempfile.mkdtemp()) / "o"; k = self.key(); r = subprocess.run([sys.executable, str(TT / "settings-backup.py"), str(self.stage()), str(k), str(out)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("settings backup ok", r.stdout); self.assertIn("SKIPPED", r.stdout); f = next(out.glob("settings-*.tgz.enc"))
        raw = f.read_bytes(); self.assertTrue(raw.startswith(b"Salted__")); self.assertNotIn(b"check relay", raw); self.assertEqual(oct(f.stat().st_mode)[-3:], "600")
        dec = subprocess.run(["openssl", "enc", "-d", "-aes-256-cbc", "-pbkdf2", "-iter", "200000", "-pass", f"file:{k}"], input=raw, capture_output=True).stdout
        t = tarfile.open(fileobj=io.BytesIO(dec)); self.assertEqual(json.load(t.extractfile("manifest.json"))["schema"], 1); self.assertNotIn(b"Bearer", dec); self.assertNotIn(b"extra/other", dec)
    def test_keep_14_and_failure_lines(self):
        if not shutil.which("openssl"): self.skipTest("no openssl")
        out = Path(tempfile.mkdtemp()); k = self.key()
        for n in range(16): (out / f"settings-2026-01-{n+1:02d}-aaaa{n:04d}.tgz.enc").write_text("x"); os.utime(out / f"settings-2026-01-{n+1:02d}-aaaa{n:04d}.tgz.enc", (n + 1, n + 1))
        self.assertEqual(sb.main(["x", str(self.stage()), str(k), str(out)]), 0); self.assertEqual(len(list(out.glob("settings-*.tgz.enc"))), 14)
        self.assertEqual(sb.main(["x", "/nonexistent", str(k), str(out)]), 1); self.assertEqual(sb.main(["x", str(self.stage()), "/nonexistent", str(out)]), 1); self.assertEqual(sb.main(["x"]), 1)
        e = Path(tempfile.mkdtemp()); self.assertEqual(sb.main(["x", str(e), str(k), str(out)]), 1)
    def test_script_has_no_upload_and_no_restore(self):
        s = (TT / "settings-backup.py").read_text()
        for bad in ("urllib", "requests", "socket", "curl", "extractall", "tarfile.open(fileobj=io.BytesIO(enc", "def restore", "git "): self.assertNotIn(bad, s)

class U(unittest.TestCase):
    def load(self):
        sp = importlib.util.spec_from_file_location("su", TT / "settings-upload.py"); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m); return m
    def arch(self, names=("settings-2026-12-07-aaaaaaaa.tgz.enc",), head=b"Salted__"):
        d = Path(tempfile.mkdtemp())
        for n in names: (d / n).write_bytes(head + b"x" * 20)
        (d / "reglages-x.json").write_text("{}"); (d / "settings-2026-12-07-bbbbbbbb.tgz.enc.bak").write_text("Salted__")
        return d
    def fake(self, private=(True, True), remote=()):
        calls = []; seq = list(private)
        class H:
            def __init__(s, t): calls.append(("tok", t))
            def create(s, r): calls.append(("create", r))
            def is_private(s, r): return seq.pop(0) if seq else True
            def list(s, r): return list(remote) + [c[1] for c in calls if c[0] == "put"]
            def put(s, r, p): calls.append(("put", p.name))
            def delete(s, r, n): calls.append(("del", n))
        return H, calls
    def test_uploads_only_encrypted_and_verifies_private(self):
        su = self.load(); H, calls = self.fake(); tok = Path(tempfile.mkdtemp()) / "t"; tok.write_text("fake-token")
        self.assertEqual(su.main(["x", str(self.arch()), str(tok)], H), 0)
        self.assertEqual([c for c in calls if c[0] == "put"], [("put", "settings-2026-12-07-aaaaaaaa.tgz.enc")])
    def test_refuses_when_not_private(self):
        su = self.load()
        for seq in ((False,), (True, False)):
            H, calls = self.fake(private=seq); tok = Path(tempfile.mkdtemp()) / "t"; tok.write_text("t")
            self.assertEqual(su.main(["x", str(self.arch()), str(tok)], H), 1)
            if seq == (False,): self.assertFalse([c for c in calls if c[0] == "put"])
    def test_skips_plain_and_bad_names_and_bad_id(self):
        su = self.load(); H, calls = self.fake(); tok = Path(tempfile.mkdtemp()) / "t"; tok.write_text("t")
        self.assertEqual(su.main(["x", str(self.arch(head=b"PLAINTXT")), str(tok)], H), 1); self.assertFalse([c for c in calls if c[0] == "put"])
        self.assertEqual(su.main(["x", str(self.arch()), str(tok), "../evil"], H), 1); self.assertEqual(su.main(["x"], H), 1)
    def test_retention_14(self):
        su = self.load(); names = [f"settings-2026-01-{n:02d}-aaaa{n:04d}.tgz.enc" for n in range(1, 17)]
        keep, drop = su.retention(names); self.assertEqual(len(keep), 14); self.assertEqual(len(drop), 2); self.assertEqual(drop[-1], names[0])
        H, calls = self.fake(remote=names); tok = Path(tempfile.mkdtemp()) / "t"; tok.write_text("t")
        self.assertEqual(su.main(["x", str(self.arch()), str(tok)], H), 0); self.assertEqual(len([c for c in calls if c[0] == "del"]), 3)
    def test_token_never_printed_and_no_shell(self):
        su = self.load(); s = (TT / "settings-upload.py").read_text()
        for bad in ("subprocess", "os.system", "print(tok", "print(token", "extractall", "def restore"): self.assertNotIn(bad, s)
if __name__ == "__main__": unittest.main()
