import json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; S = B / "tools/directory_sign.py"
sys.path.insert(0, str(B / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_directory as D
def run(*a): return subprocess.run([sys.executable, str(S), *a], capture_output=True, text=True)
class T(unittest.TestCase):
    def test_full_ceremony_round_trip_and_client_accepts(self):
        d = Path(tempfile.mkdtemp()); r = run("gen-key", "--out", str(d / "root")); self.assertEqual(r.returncode, 0); rootpub = r.stdout.strip()
        s = run("gen-key", "--out", str(d / "sign")); signpub = s.stdout.strip()
        for f in ("root", "sign"): self.assertEqual(oct(os.stat(d / f).st_mode & 0o777), "0o600")
        self.assertNotEqual(run("gen-key", "--out", str(d / "root")).returncode, 0)
        self.assertEqual(run("cert", "--root", str(d / "root"), "--signer-pub", signpub, "--kid", "k1", "--days", "30", "--out", str(d / "cert.json")).returncode, 0)
        self.assertEqual(run("sign", "--signer", str(d / "sign"), "--cert", str(d / "cert.json"), "--root-pub", rootpub, "--relay-url", "https://relay.example.org", "--seq", "3", "--hours", "24", "--out", str(d / "directory.json")).returncode, 0)
        out = D.verify((d / "directory.json").read_bytes(), rootpub, time.time(), time.time() - 100)
        self.assertEqual((out["relay_url"], out["seq"]), ("https://relay.example.org", 3))
        self.assertNotIn((d / "root").read_text().strip(), (d / "directory.json").read_text() + (d / "cert.json").read_text())   # no private key in any output
    def test_refusals(self):
        d = Path(tempfile.mkdtemp()); rootpub = run("gen-key", "--out", str(d / "root")).stdout.strip(); signpub = run("gen-key", "--out", str(d / "sign")).stdout.strip()
        self.assertNotEqual(run("cert", "--root", str(d / "root"), "--signer-pub", signpub, "--kid", "k", "--days", "91", "--out", str(d / "c")).returncode, 0)
        run("cert", "--root", str(d / "root"), "--signer-pub", signpub, "--kid", "k", "--days", "30", "--out", str(d / "c"))
        base = ["sign", "--signer", str(d / "sign"), "--cert", str(d / "c"), "--root-pub", rootpub, "--seq", "1", "--out", str(d / "o")]
        self.assertNotEqual(run(*base, "--relay-url", "https://relay.example.org", "--hours", "49").returncode, 0)
        self.assertNotEqual(run(*base, "--relay-url", "http://relay.example.org", "--hours", "24").returncode, 0)
        os.chmod(d / "sign", 0o644); self.assertNotEqual(run(*base, "--relay-url", "https://relay.example.org", "--hours", "24").returncode, 0)
        self.assertFalse((d / "o").exists())
    def test_build_stamps_clock_floor_and_ships_only_public_directory_files(self):
        b = (B / "build-iso.sh").read_text(); self.assertIn("build-epoch", b); self.assertIn("directory-url", b); self.assertIn("directory-root", b); self.assertNotIn("directory-key", b)
        self.assertTrue((B / "directory-url").read_text().startswith("https://raw.githubusercontent.com/llmm-ai-26895/clouddesk-build/"))
        self.assertEqual(subprocess.run(["sh", "-n", str(B / "build-iso.sh")]).returncode, 0)
if __name__ == "__main__": unittest.main()
