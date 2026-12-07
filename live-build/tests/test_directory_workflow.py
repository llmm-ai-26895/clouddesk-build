import re, subprocess, sys, tempfile, time, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[2]; SH = (R / "live-build/tools/resign_from_sandbox.sh").read_text()
sys.path.insert(0, str(Path(__file__).resolve().parent))
class T(unittest.TestCase):
    def test_no_ci_job_or_secret_signs_the_directory(self):
        self.assertFalse((R / ".github/workflows/directory-resign.yml").exists())
        for f in (R / ".github/workflows").glob("*.yml"):
            t = f.read_text(); self.assertNotIn("DIRECTORY_SIGNER_KEY", t); self.assertNotIn("directory_sign", t)   # the signing key is never a CI secret
    def test_script_rules_and_lifetime(self):
        for k in ("--seq auto", "--hours 47", "mktemp -d /dev/shm", "tmpfs", "shred -u", "trap cleanup EXIT", "set -eu", "umask 077"): self.assertIn(k, SH)
        self.assertNotIn("set -x", SH); self.assertNotIn('echo "$KEY', SH); self.assertNotIn("cat \"$KEY_IN\"", SH.replace('cp "$KEY_IN"', ""))
        self.assertLess(SH.index("D.verify"), SH.index("git add directory.json"))   # verified as a client would, before anything is committed
    def test_offline_round_trip_signs_verifies_pushes_and_shreds_the_key(self):
        import os, shutil, json, glob
        d = Path(tempfile.mkdtemp()); run = lambda *a, **k: subprocess.run(a, capture_output=True, text=True, **k)
        S = R / "live-build/tools/directory_sign.py"; shutil.copytree(R / "live-build", d / "src" / "live-build", ignore=shutil.ignore_patterns("__pycache__"))
        w = d / "src"; kd = d / "keys"; kd.mkdir()
        rp = run(sys.executable, str(S), "gen-key", "--out", str(kd / "r")).stdout.strip(); sp = run(sys.executable, str(S), "gen-key", "--out", str(kd / "s")).stdout.strip()
        (w / "live-build/directory-cert.json").unlink(); run(sys.executable, str(S), "cert", "--root", str(kd / "r"), "--signer-pub", sp, "--kid", "k", "--days", "30", "--out", str(w / "live-build/directory-cert.json"))
        (w / "live-build/directory-root").write_text(rp + "\n"); (w / "live-build/directory-relay-url").write_text("https://relay.example.org\n")
        g = lambda *a: run("git", "-c", "user.name=t", "-c", "user.email=t@t", *a, cwd=w)
        g("init", "-q", "-b", "main"); g("add", "-A"); g("commit", "-q", "-m", "x"); bare = d / "bare.git"; run("git", "clone", "-q", "--bare", str(w), str(bare))
        pat = d / "pat"; pat.write_text("tok\n"); before = set(glob.glob("/dev/shm/resign.*"))
        env = dict(os.environ, PAT_FILE=str(pat), REPO_URL="file://" + str(bare))
        r = run("bash", str(R / "live-build/tools/resign_from_sandbox.sh"), str(kd / "s"), env=env)
        self.assertEqual(r.returncode, 0, r.stderr); self.assertIn("verified seq", r.stdout); self.assertNotIn("tok", r.stdout + r.stderr)
        self.assertFalse((kd / "s").exists()); self.assertEqual(set(glob.glob("/dev/shm/resign.*")), before)   # key shredded, nothing left on tmpfs
        out = run("git", "--git-dir", str(bare), "show", "main:directory.json"); sys.path.insert(0, str(R / "live-build/config/includes.chroot/usr/local/lib/clouddesk")); import clouddesk_directory as D
        self.assertEqual(D.verify(out.stdout.encode(), rp, time.time(), 0, 0)["relay_url"], "https://relay.example.org")   # the pushed file verifies exactly as a client would
    def test_script_fails_closed_without_pushing(self):
        import os, shutil
        d = Path(tempfile.mkdtemp()); k = d / "s"; k.write_text("x\n"); os.chmod(k, 0o644); pat = d / "pat"; pat.write_text("t")
        r = subprocess.run(["bash", str(R / "live-build/tools/resign_from_sandbox.sh"), str(k)], capture_output=True, text=True, env=dict(os.environ, PAT_FILE=str(pat), REPO_URL="file:///nonexistent"))
        self.assertNotEqual(r.returncode, 0)   # wrong key file mode: refused before anything
        os.chmod(k, 0o600); r = subprocess.run(["bash", str(R / "live-build/tools/resign_from_sandbox.sh"), str(k)], capture_output=True, text=True, env=dict(os.environ, PAT_FILE=str(pat), REPO_URL="file:///nonexistent"))
        self.assertNotEqual(r.returncode, 0); self.assertFalse(k.exists())   # clone fails: still shredded, nothing pushed
    def test_seq_auto_is_the_utc_epoch_at_signing(self):
        import json, os, base64
        S = R / "live-build/tools/directory_sign.py"; d = Path(tempfile.mkdtemp())
        run = lambda *a: subprocess.run([sys.executable, str(S), *a], capture_output=True, text=True)
        rp = run("gen-key", "--out", str(d / "r")).stdout.strip(); sp = run("gen-key", "--out", str(d / "s")).stdout.strip()
        run("cert", "--root", str(d / "r"), "--signer-pub", sp, "--kid", "k", "--days", "30", "--out", str(d / "c"))
        t0 = int(time.time()); self.assertEqual(run("sign", "--signer", str(d / "s"), "--cert", str(d / "c"), "--root-pub", rp, "--relay-url", "https://relay.example.org", "--seq", "auto", "--hours", "47", "--out", str(d / "o")).returncode, 0)
        p = json.loads(json.loads((d / "o").read_text())["payload"]); self.assertTrue(t0 <= p["seq"] <= t0 + 5); self.assertEqual(p["expires_at"] - p["issued_at"], 47 * 3600)
    def test_published_public_values_are_consistent(self):
        import json, base64, time
        sys.path.insert(0, str(R / "live-build/config/includes.chroot/usr/local/lib/clouddesk")); import clouddesk_directory as D
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        root = (R / "live-build/directory-root").read_text().strip(); cc = json.loads((R / "live-build/directory-cert.json").read_text())
        self.assertEqual(len(base64.b64decode(root, validate=True)), 32); self.assertEqual(cc["cert"]["pub"][-1], "=")
        Ed25519PublicKey.from_public_bytes(base64.b64decode(root)).verify(base64.b64decode(cc["cert_sig"]), b"cd-dir-cert|" + D.canonical(cc["cert"]))   # root signed this certificate
        self.assertLessEqual(cc["cert"]["not_after"] - 1796683000, 31 * 86400)                                                                         # 30-day certificate
        self.assertTrue(D.valid_relay_url((R / "live-build/directory-relay-url").read_text().strip()))
        self.assertEqual((R / "live-build/directory-url").read_text().strip(), "https://raw.githubusercontent.com/llmm-ai-26895/clouddesk-build/main/directory.json")
        self.assertNotIn("PRIVATE", (R / "live-build/directory-root").read_text())
if __name__ == "__main__": unittest.main()
