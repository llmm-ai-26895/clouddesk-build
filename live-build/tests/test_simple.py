import unittest, re, subprocess
from pathlib import Path
L = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local"
class T(unittest.TestCase):
    def test_panel_main_view_bilingual_and_advanced_collapsed(self):
        h = (L / "lib/clouddesk/index.html").read_text()
        for s in ('id="simple"', 'Internet / الإنترنت', 'Arrêter l’équipe / إيقاف الفريق', '<details id="adv">', 'Avancé / متقدم', '/api/persist'):
            self.assertIn(s, h)
        self.assertLess(h.index('id="simple"'), h.index('<details id="adv">'))
        self.assertEqual(h.count("<details"), h.count("</details>"))
    def test_persistence_gui_flags(self):
        t = (L / "bin/clouddesk-persistence").read_text()
        for s in ("--plan", "--confirm-disk", "PLAN-ONLY"): self.assertIn(s, t)
        self.assertLess(t.index("PLAN-ONLY"), t.index("echo \"$START,${PSIZE}MiB,L\" | sfdisk --append"))
        self.assertIn('ANS=$CONFIRM_DISK', t)
    def test_persist_api_validates_disk(self):
        a = (L / "lib/clouddesk/clouddesk_agent.py").read_text()
        self.assertIn('re.fullmatch(r"/dev/[a-z0-9]+"', a); self.assertIn('payload.get("op")=="apply"', a)
        self.assertIn('pl["disk"]!=payload["disk"]', a)
    def test_boot_labels_bilingual(self):
        h = (Path(__file__).resolve().parents[1] / "config/hooks/normal/9000-clouddesk-bootmenu.hook.binary").read_text()
        self.assertIn("Demarrer en arabe", h); self.assertIn("Demarrer en francais", h)
if __name__ == "__main__": unittest.main()
