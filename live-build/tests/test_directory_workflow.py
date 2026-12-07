import re, subprocess, sys, tempfile, time, unittest
from pathlib import Path
R = Path(__file__).resolve().parents[2]; W = "\n".join(l for l in (R / ".github/workflows/directory-resign.yml").read_text().splitlines() if not l.lstrip().startswith("#"))   # comments are not code
sys.path.insert(0, str(Path(__file__).resolve().parent))
class T(unittest.TestCase):
    def test_trigger_permissions_and_secrets(self):
        self.assertNotIn("\n  schedule:", W); self.assertIn("workflow_dispatch:", W)
        for bad in ("pull_request", "pull_request_target", "\n  push:", "issue_comment", "workflow_run"): self.assertNotIn(bad, W)   # nothing outside can run a job that holds a secret
        self.assertEqual(re.findall(r"secrets\.([A-Z_]+)", W), ["DIRECTORY_SIGNER_KEY", "DIRECTORY_CERT"])                               # only these two, never the root
        self.assertNotIn("ROOT_KEY", W.upper()); self.assertIn("permissions:\n  contents: write", W)
        self.assertNotIn("echo \"$SIGNER_KEY", W); self.assertNotIn("set -x", W); self.assertIn("shred -u", W)
    def test_lifetime_and_seq_rules(self):
        self.assertIn("--seq auto", W); h = float(re.search(r"--hours (\d+)", W).group(1)); self.assertTrue(24 <= h <= 48)
        self.assertNotIn('\n    - cron:', W)                         # daily: a missed day still leaves the file valid
    def test_seq_auto_is_the_utc_epoch_at_signing(self):
        import json, os, base64
        S = R / "live-build/tools/directory_sign.py"; d = Path(tempfile.mkdtemp())
        run = lambda *a: subprocess.run([sys.executable, str(S), *a], capture_output=True, text=True)
        rp = run("gen-key", "--out", str(d / "r")).stdout.strip(); sp = run("gen-key", "--out", str(d / "s")).stdout.strip()
        run("cert", "--root", str(d / "r"), "--signer-pub", sp, "--kid", "k", "--days", "30", "--out", str(d / "c"))
        t0 = int(time.time()); self.assertEqual(run("sign", "--signer", str(d / "s"), "--cert", str(d / "c"), "--root-pub", rp, "--relay-url", "https://relay.example.org", "--seq", "auto", "--hours", "47", "--out", str(d / "o")).returncode, 0)
        p = json.loads(json.loads((d / "o").read_text())["payload"]); self.assertTrue(t0 <= p["seq"] <= t0 + 5); self.assertEqual(p["expires_at"] - p["issued_at"], 47 * 3600)
if __name__ == "__main__": unittest.main()
