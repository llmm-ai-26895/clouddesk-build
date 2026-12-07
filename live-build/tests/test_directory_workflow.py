import re, subprocess, sys, tempfile, time, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[2]; W = "\n".join(l for l in (R / ".github/workflows/directory-resign.yml").read_text().splitlines() if not l.lstrip().startswith("#"))   # comments are not code
sys.path.insert(0, str(Path(__file__).resolve().parent))
class T(unittest.TestCase):
    def test_trigger_permissions_and_secrets(self):
        self.assertIn("\n  schedule:", W); self.assertIn("workflow_dispatch:", W)
        for bad in ("pull_request", "pull_request_target", "\n  push:", "issue_comment", "workflow_run"): self.assertNotIn(bad, W)   # nothing outside can run a job that holds a secret
        self.assertEqual(re.findall(r"secrets\.([A-Z_]+)", W), ["DIRECTORY_SIGNER_KEY"])                                                       # only the short-lived signing key, never the root
        self.assertNotIn("ROOT_KEY", W.upper()); self.assertIn("permissions:\n  contents: write", W)
        self.assertNotIn("echo \"$SIGNER_KEY", W); self.assertNotIn("set -x", W); self.assertIn("shred -u", W)
    def test_lifetime_and_seq_rules(self):
        self.assertIn("--seq auto", W); h = float(re.search(r"--hours (\d+)", W).group(1)); self.assertTrue(24 <= h <= 48)
        self.assertIn('cron: "17 4 * * *"', W)                         # daily: a missed day still leaves the file valid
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
