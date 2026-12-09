import importlib.machinery, importlib.util, json, tempfile, unittest
from pathlib import Path
P = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/sbin/clouddesk-update-boot"
def load():
    l = importlib.machinery.SourceFileLoader("cub", str(P)); sp = importlib.util.spec_from_loader("cub", l); m = importlib.util.module_from_spec(sp); l.exec_module(m); return m
class T(unittest.TestCase):
    def mk(self, seq):
        d = self.root / str(seq); d.mkdir(parents=True)
        for n in ("vmlinuz", "initrd.img", "clouddesk.iso"): (d / n).write_bytes(b"x")
    def setUp(self): self.t = tempfile.TemporaryDirectory(); self.root = Path(self.t.name); self.m = load()
    def tearDown(self): self.t.cleanup()
    def test_nothing_staged(self): self.assertIsNone(self.m.decide(self.root, "boot=live"))
    def test_trial_then_fallback(self):
        self.mk(5); (self.root / "trial.json").write_text(json.dumps({"seq": 5, "tries": 0}))
        self.assertEqual(self.m.decide(self.root, "boot=live"), (5, True))
        self.m.bump_tries(self.root); self.m.bump_tries(self.root)
        self.assertIsNone(self.m.decide(self.root, "boot=live"))
    def test_default_and_guards(self):
        self.mk(6); (self.root / "default.json").write_text(json.dumps({"seq": 6}))
        self.assertEqual(self.m.decide(self.root, "boot=live"), (6, False))
        self.assertIsNone(self.m.decide(self.root, "boot=live findiso=/images/6/clouddesk.iso"))
        self.assertIsNone(self.m.decide(self.root, "boot=live clouddesk.safe=1"))
    def test_incomplete_stage_ignored(self):
        self.mk(7); (self.root / "7" / "clouddesk.iso").unlink(); (self.root / "trial.json").write_text(json.dumps({"seq": 7, "tries": 0}))
        self.assertIsNone(self.m.decide(self.root, "boot=live"))
if __name__ == "__main__": unittest.main()
