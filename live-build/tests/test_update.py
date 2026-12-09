import sys, tempfile, time, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_update as U
R = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local"
SIM = "Inst libssl3 [3.0.1] (3.0.2 Debian-Security:13/stable-security [amd64])\nInst bash [5.2] (5.3 Debian:13.1/stable [amd64])\nConf bash (5.3 Debian:13.1/stable [amd64])\nNeed to get 12.5 MB/40 MB of archives.\n"
class Fake:
    def __init__(s, sim=SIM, upd=0, up=0): s.calls, s.sim, s.upd, s.up = [], sim, upd, up
    def __call__(s, argv, timeout=0):
        s.calls.append(argv)
        if "update" in argv: return {"exit": s.upd}
        if "-s" in argv: return {"exit": 0, "stdout": s.sim}
        return {"exit": s.up}
def sync(f): f()
def reset(): U._st.update(state="idle", count=0, security=0, mb=0.0, names=[], t=0.0, error="", exit=None)
class T(unittest.TestCase):
    def setUp(self): reset()
    def test_parse(self):
        p = U.parse_sim(SIM); self.assertEqual((p["count"], p["security"], p["mb"], p["names"]), (2, 1, 12.5, ["libssl3", "bash"]))
    def test_preview_then_explicit_upgrade(self):
        f = Fake(); U.start_preview(f, sync); self.assertEqual(U.status()["state"], "preview"); self.assertEqual(len(f.calls), 2)   # update + simulated upgrade, nothing installed
        self.assertFalse([c for c in f.calls if "upgrade" in c and "-s" not in c])
        U.start_upgrade(f, sync); self.assertEqual(U.status()["state"], "done"); self.assertIn("upgrade", f.calls[-1]); self.assertIn("-y", f.calls[-1])
    def test_click_without_preview_or_with_old_preview_does_nothing(self):
        f = Fake(); self.assertEqual(U.start_upgrade(f, sync)["state"], "no-preview"); self.assertEqual(f.calls, [])
        U.start_preview(f, sync); U._st["t"] = time.time() - U.PREVIEW_TTL - 5; n = len(f.calls)
        self.assertEqual(U.start_upgrade(f, sync)["state"], "no-preview"); self.assertEqual(len(f.calls), n)
        self.assertEqual(U.status()["state"], "idle")
    def test_uptodate_and_errors_and_single_use(self):
        U.start_preview(Fake(sim="Reading...\n"), sync); self.assertEqual(U.status()["state"], "uptodate")
        reset(); U.start_preview(Fake(upd=100), sync); self.assertEqual((U.status()["state"], U.status()["error"]), ("error", "update"))
        reset(); f = Fake(up=100); U.start_preview(f, sync); U.start_upgrade(f, sync); self.assertEqual((U.status()["state"], U.status()["error"]), ("error", "upgrade"))
        reset(); f = Fake(); U.start_preview(f, sync); U.start_upgrade(f, sync); n = len(f.calls); self.assertEqual(U.start_upgrade(f, sync)["state"], "no-preview"); self.assertEqual(len(f.calls), n)   # one preview = one upgrade
    def test_wiring_local_only(self):
        a = (R / "lib/clouddesk/clouddesk_agent.py").read_text(); self.assertIn('("update_preview","update_run","update_status")', a)
        import clouddesk_admin_tools as t; self.assertFalse([n for n in t.TOOLS if "update" in n])         # not a team tool
        h = (R / "lib/clouddesk/index.html").read_text(); [self.assertIn(i, h) for i in ('id="sm-update"', 'id="sm-upgo"')]; self.assertEqual(h.count("await askc("), 12)
if __name__ == "__main__": unittest.main()
