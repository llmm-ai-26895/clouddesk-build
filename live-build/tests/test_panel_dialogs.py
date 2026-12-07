"""Panel confirmations are in-page (never the native confirm() popup, which is clipped on the 340 px docked window and hides its OK button)."""
import re, shutil, subprocess, tempfile, unittest
from pathlib import Path
H = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk/index.html"
NODE = shutil.which("node")
class Dialogs(unittest.TestCase):
    def setUp(self): self.s = H.read_text(encoding="utf-8")
    def test_no_native_confirm_alert_or_prompt(self):
        for fn in ("confirm", "alert", "prompt"):
            self.assertEqual(len(re.findall(r"(?<![A-Za-z.])%s\(" % fn, self.s)), 0, fn)
        self.assertEqual(self.s.count("await askc("), 10)
    def test_in_page_dialog_fits_the_window_width(self):
        i = self.s.index("const askc="); h = self.s[i:i + 1400]
        for need in ("position:fixed", "inset:0", "max-width:100%", "overflow-wrap:anywhere", "white-space:pre-wrap", "OK", "Annuler"): self.assertIn(need, h)
    @unittest.skipUnless(NODE, "node not available")
    def test_scripts_parse_and_askc_resolves_true_on_ok_false_on_cancel(self):
        d = Path(tempfile.mkdtemp())
        for k, m in enumerate(re.finditer(r"<script[^>]*>(.*?)</script>", self.s, re.S)):
            f = d / ("s%d.js" % k); f.write_text(m.group(1), encoding="utf-8")
            self.assertEqual(subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True).returncode, 0, f.name)
        i = self.s.index("const askc="); j = self.s.index("\n", i)
        js = '''
const els=[];function el(t){const e={t,children:[],style:{},className:"",textContent:"",remove(){e.removed=true},append(...c){e.children.push(...c)},focus(){}};els.push(e);return e}
const document={createElement:el,body:{append(e){document.shown=e}}};
%s
(async()=>{
 let p=askc("Arrêter l'équipe ? texte long"); let box=document.shown; let btns=els.filter(e=>e.t==="button");
 if(btns[0].textContent!=="OK") throw new Error("first button must be OK");
 btns[0].onclick(); if((await p)!==true) throw new Error("ok->true"); if(!box.removed) throw new Error("dialog not removed");
 p=askc("x"); btns=els.filter(e=>e.t==="button").slice(-2); btns[1].onclick(); if((await p)!==false) throw new Error("cancel->false");
 console.log("askc ok");
})().catch(e=>{console.error(e.message);process.exit(1)});
''' % self.s[i:j]
        (d / "t.js").write_text(js, encoding="utf-8")
        r = subprocess.run([NODE, str(d / "t.js")], capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stdout + r.stderr); self.assertIn("askc ok", r.stdout)
    def test_persistence_messages_are_bilingual_and_visible(self):
        self.assertIn('p.code==="needs_partition"', self.s)
        for t in ("Rufus", "DD", "partition persistante", "القسم الدائم", "active après le redémarrage", "يعمل بعد إعادة التشغيل"): self.assertIn(t, self.s)
        self.assertIn('p.state==="done"', self.s)
        a = (H.parent / "clouddesk_agent.py").read_text(); self.assertIn("NEEDS-PARTITION", a)
if __name__ == "__main__": unittest.main()
