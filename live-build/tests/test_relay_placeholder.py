import os, subprocess, tempfile, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
LINK = R / "usr/local/bin/clouddesk-link"
class T(unittest.TestCase):
    def test_image_has_no_relay_url_anywhere_in_source(self):
        for p in B.parent.rglob("*"):
            if p.is_file() and ".git" not in p.parts and p.suffix in (".conf", ".sh", ".py", ".yml", ".md", ".list", ".chroot", ""):
                try: t = p.read_text(errors="ignore")
                except OSError: continue
                if p.name == "test_relay_placeholder.py": continue
                if p.name in ("directory-relay-url", "directory.json"): continue   # public repo files of the signed directory, never copied into the image (checked below)
                self.assertNotIn("team-agent.llmm26895-ai", t, str(p))
        bi = (B / "build-iso.sh").read_text(); self.assertIn("for f in directory-url directory-root;", bi); self.assertNotIn("directory-relay-url", bi); self.assertNotIn("directory.json", bi)
        c = [l for l in (R / "etc/clouddesk/relay.conf").read_text().splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(c, [])
    def run_link(self, med_text=None, etc_text=None):
        d = Path(tempfile.mkdtemp()); (d / "bin").mkdir(); (d / "med").mkdir(); log = d / "log"
        (d / "bin/python3").write_text('#!/bin/sh\necho "$@" >> %s\n' % log); (d / "bin/python3").chmod(0o755)
        if med_text is not None: (d / "med/clouddesk-relay.conf").write_text(med_text)
        t = LINK.read_text().replace("/usr/local/bin/clouddesk-run clouddesk_link.py", str(d / "bin/python3")).replace("/usr/bin/python3", str(d / "bin/python3")).replace("/etc/clouddesk/relay.conf", str(d / "etc.conf")).replace("/etc/clouddesk/relay-pubkey", str(d / "key"))
        (d / "key").write_text("PUB\n")
        if etc_text is not None: (d / "etc.conf").write_text(etc_text)
        sc = d / "l.sh"; sc.write_text(t)
        r = subprocess.run(["sh", str(sc)], env=dict(os.environ, CLOUDDESK_MEDIUM_DIR=str(d / "med")), capture_output=True, text=True)
        return r, (log.read_text() if log.exists() else "")
    def test_off_without_config(self):
        r, log = self.run_link(None, "# nothing\n"); self.assertEqual(r.returncode, 0); self.assertEqual(log, ""); self.assertIn("link stays off", r.stderr)
    def test_usb_file_enables_link_and_wins_over_etc(self):
        r, log = self.run_link("# mine\nhttps://relay.example\n", "https://other.example\n")
        self.assertIn("--relay https://relay.example", log); self.assertIn("--pubkey PUB", log); self.assertNotIn("other.example", log)
    def test_etc_fallback(self):
        r, log = self.run_link(None, "https://relay.example\n"); self.assertIn("--relay https://relay.example", log)
    def test_link_code_still_requires_https(self):
        self.assertIn('startswith("https://")', (R / "usr/local/lib/clouddesk/clouddesk_link.py").read_text())
if __name__ == "__main__": unittest.main()
