import json, os, re, sys, tempfile, unittest
from pathlib import Path
B = Path(__file__).resolve().parents[1]; LIB = B / "config/includes.chroot/usr/local/lib/clouddesk"
sys.path.insert(0, str(LIB))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_admin_core as core, clouddesk_admin_tools as tools, clouddesk_steps as st
def add(tool, what="", ok=True, t=None):
    core.activity_add(tool, what, ok)
    if t:   # force the stored time for window tests
        f = core.STATE / "activity.jsonl"; L = f.read_text().splitlines(); r = json.loads(L[-1]); r["t"] = t; L[-1] = json.dumps(r); f.write_text("\n".join(L) + "\n")
class T(unittest.TestCase):
    def setUp(self):
        f = core.STATE / "activity.jsonl"
        if f.exists(): f.unlink()
    def test_every_tool_has_labels(self):
        for k in list(tools.TOOLS) + ["rollback"]: self.assertIn(k, st.LABELS, k); fr, ar = st.LABELS[k]; self.assertTrue(fr and ar)
    def test_unknown_tool_is_generic_never_raw(self):
        add("evil_tool<script>", "rm -rf /"); s = st.view()["steps"][0]; self.assertEqual((s["fr"], s["ar"]), st.GENERIC); self.assertNotIn("evil", json.dumps(s)); self.assertNotIn("rm -rf", json.dumps(s))
    def test_package_names_only_when_clean(self):
        add("apt_install", "vim, htop: installed"); self.assertIn("vim, htop", st.view()["steps"][-1]["fr"])
        add("apt_install", "Vim<b>, x: installed"); s = st.view()["steps"][-1]; self.assertEqual(s["fr"], st.LABELS["apt_install"][0]); self.assertNotIn("<b>", json.dumps(s))
        add("apt_install", "a" * 61 + ": installed"); self.assertEqual(st.view()["steps"][-1]["fr"], st.LABELS["apt_install"][0])
        add("apt_install", "-bad: installed"); self.assertEqual(st.view()["steps"][-1]["fr"], st.LABELS["apt_install"][0])
        add("apt_install", "refused (protected): grub-pc"); self.assertEqual(st.view()["steps"][-1]["fr"], st.LABELS["apt_install"][0])
        add("pip_install", "requests==2.31.0: installed"); self.assertIn("requests", st.view()["steps"][-1]["fr"]); self.assertNotIn("2.31", st.view()["steps"][-1]["fr"])
        add("net_health", "ignored text here"); self.assertNotIn("ignored", json.dumps(st.view()["steps"][-1]))
    def test_package_regex_is_cyber_condition(self): self.assertEqual(st.PKG_RE.pattern, r"^[a-z0-9][a-z0-9+.-]{0,59}$")
    def test_grouping_and_failed(self):
        for _ in range(3): add("net_health")
        add("net_health", ok=False); v = st.view()["steps"]; self.assertEqual([(x["n"], x["ok"]) for x in v], [(3, True), (1, False)])
    def test_now_window_fake_clock(self):
        add("net_health", t="10:00:00"); self.assertIsNotNone(st.view(now_secs=36030)["now"]); self.assertIsNone(st.view(now_secs=36100)["now"])
        add("net_health", t="23:59:50"); self.assertIsNotNone(st.view(now_secs=5)["now"])   # midnight wrap
        add("net_health", t="bad"); self.assertIsNone(st.view(now_secs=5)["now"])
    def test_garbage_fields(self):
        f = core.STATE / "activity.jsonl"; f.write_text('{"tool":5,"what":{"x":1},"t":7,"ok":1}\n[1]\nnot json\n'); v = st.view(); self.assertEqual(len(v["steps"]), 1); self.assertEqual(v["steps"][0]["fr"], st.GENERIC[0])
    def test_wiring_and_panel(self):
        a = (LIB / "clouddesk_agent.py").read_text(); self.assertIn("clouddesk_steps as stp", a); self.assertEqual(a.count('"/api/activity"'), 1)
        h = (LIB / "index.html").read_text()
        for k in ('id="sm-actnow"', 'id="sm-actstop"', 'getElementById("sm-stop").click()', "En ce moment / الآن"): self.assertIn(k, h)
        ids = re.findall(r'\bid="([^"]+)"', h); self.assertEqual(len(ids), len(set(ids)))
        i = h.index('fetch("/api/activity"'); self.assertNotIn("innerHTML", h[i:i + 1200])
        self.assertIn("\\u2066", h)   # screen size isolated from surrounding RTL text
        s = (LIB / "clouddesk_steps.py").read_text()
        for bad in ("open(", "write_text", "os.replace", "subprocess", "urllib"): self.assertNotIn(bad, s)
if __name__ == "__main__": unittest.main()
