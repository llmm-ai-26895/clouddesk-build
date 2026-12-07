import unittest, re, subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
class T(unittest.TestCase):
    def test_link_is_a_prioritised_system_service(self):
        u = (R / "etc/systemd/system/clouddesk-link.service").read_text()
        for k in ("User=user", "CPUWeight=200", "IOWeight=200", "OOMScoreAdjust=-300", "MemoryLow=", "MemoryMax=", "After=live-config.service", "WantedBy=multi-user.target", "Restart=on-failure"):
            self.assertIn(k, u)
        self.assertNotIn("NoNewPrivileges=true", u.replace("# No NoNewPrivileges", ""))
        self.assertFalse((R / "etc/systemd/user/clouddesk-link.service").exists())  # never two links at once
        b = (B / "build-iso.sh").read_text()
        self.assertIn("multi-user.target.wants/clouddesk-link.service", b.replace('"$SW/clouddesk-link.service"', "multi-user.target.wants/clouddesk-link.service") if False else b)
        self.assertIn('ln -s ../clouddesk-link.service "$SW/clouddesk-link.service"', b)
    def test_wallpaper_is_one_solid_colour_with_valid_xml(self):
        t = ET.parse(R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml").getroot()
        self.assertEqual(t.get("name"), "xfce4-desktop")
        self.assertIn('name="monitorVirtual-1"', (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml").read_text())
        self.assertNotIn("last-image", (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-desktop.xml").read_text())
    def test_results_folder_script(self):
        s = R / "usr/local/bin/clouddesk-desktop-setup"
        self.assertEqual(subprocess.run(["sh", "-n", str(s)]).returncode, 0)
        t = s.read_text(); self.assertIn("Résultats-équipe", t); self.assertIn("نتائج الفريق", t)
        self.assertTrue((R / "etc/xdg/autostart/clouddesk-desktop-setup.desktop").exists())
if __name__ == "__main__": unittest.main()

import sys, os, tempfile
from unittest import mock
sys.path.insert(0, str(R / "usr/local/lib/clouddesk"))
class Res(unittest.TestCase):
    def test_results_list_and_open_are_confined(self):
        import clouddesk_agent as a
        h = tempfile.mkdtemp(); r = Path(h) / "CloudDeskWorkspace/Résultats-équipe"; r.mkdir(parents=True)
        (r / "a.txt").write_text("x"); (r / ".hid").write_text("x"); os.symlink("/etc/passwd", r / "lnk")
        with mock.patch.object(a.Path, "home", return_value=Path(h)), mock.patch.object(a.subprocess, "Popen") as P, mock.patch("clouddesk_admin_core.audit"), mock.patch.dict(os.environ, {"CLOUDDESK_STATE": h}):
            self.assertEqual([x["name"] for x in a.results_list()], ["a.txt"])
            (r / "x.desktop").write_text("[Desktop Entry]"); (r / "run.sh").write_text("x"); (r / "p.txt").write_text("x"); os.chmod(r / "p.txt", 0o755)
            (r / "p.html").write_text("x"); (r / "p.svg").write_text("x")
            for bad in ("p.html", "p.svg", "x.desktop", "run.sh", "p.txt", "../x", "lnk", ".hid", "", "a/b", 5, "missing"): self.assertNotEqual(a.results_open(bad)[0], 200, bad)
            P.assert_not_called()
            with mock.patch.object(a.os, "access", return_value=True): self.assertEqual(a.results_open("a.txt")[0], 200)
            self.assertEqual(P.call_args[0][0][:2], ["/usr/bin/firefox-esr", "--new-window"]); self.assertTrue(P.call_args[0][0][2].startswith("file://") and P.call_args[0][0][2].endswith("/a.txt"))
    def test_panel_asks_before_opening(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); self.assertIn("await askc(", h); self.assertIn('/api/open', h)
    def test_opener_falls_back_to_exo_open_and_slim_has_xdg_utils(self):
        import clouddesk_agent as a
        have = {"/usr/bin/exo-open"}
        with mock.patch.object(a.os, "access", side_effect=lambda p, m: p in have):
            self.assertEqual(a.find_opener(), "/usr/bin/exo-open")
        have = {"/usr/bin/xdg-open", "/usr/bin/exo-open"}
        with mock.patch.object(a.os, "access", side_effect=lambda p, m: p in have):
            self.assertEqual(a.find_opener(), "/usr/bin/xdg-open")
        with mock.patch.object(a.os, "access", return_value=False): self.assertIsNone(a.find_opener())
        root = Path(__file__).resolve().parents[1]
        self.assertIn("xdg-utils", (root / "profiles/slim.list.chroot").read_text().split())
        self.assertIn("xdg-utils", (root / "verify-image.sh").read_text())
    def test_preview_open_failure_is_shown_in_the_panel(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); a = (R / "usr/local/lib/clouddesk/clouddesk_agent.py").read_text()
        self.assertIn("open_failed", h); self.assertIn("Impossible d’ouvrir la fenêtre", h); self.assertIn("تعذر فتح النافذة", h)
        self.assertIn('obj["open_failed"]=True', a); self.assertNotIn('os.access("/usr/bin/xdg-open"', a)
    def test_preview_starts_firefox_directly_before_any_opener(self):
        import clouddesk_agent as a
        have = {"/usr/bin/firefox-esr", "/usr/bin/xdg-open", "/usr/bin/exo-open"}
        with mock.patch.object(a.os, "access", side_effect=lambda p, m: p in have):
            c = a.preview_commands("http://127.0.0.1:8770/")
        self.assertEqual(c[0], ["/usr/bin/firefox-esr", "--new-window", "http://127.0.0.1:8770/"]); self.assertEqual(c[1][0], "/usr/bin/xdg-open")
        with mock.patch.object(a.os, "access", side_effect=lambda p, m: p == "/usr/bin/exo-open"):
            self.assertEqual(a.preview_commands("u"), [["/usr/bin/exo-open", "u"]])
        with mock.patch.object(a.os, "access", return_value=False): self.assertEqual(a.preview_commands("u"), [])
    def test_result_files_open_in_firefox_when_viewable_else_opener(self):
        import clouddesk_agent as a
        have = {"/usr/bin/firefox-esr", "/usr/bin/xdg-open"}
        with mock.patch.object(a.os, "access", side_effect=lambda p, m: p in have):
            c = a.file_commands(Path("/tmp/x y.pdf"))
            self.assertEqual(c[0], ["/usr/bin/firefox-esr", "--new-window", "file:///tmp/x%20y.pdf"]); self.assertEqual(c[1], ["/usr/bin/xdg-open", "/tmp/x y.pdf"])
            for e in (".docx", ".csv", ".md", ".mkv", ".odt"): self.assertEqual(a.file_commands(Path("/tmp/a" + e)), [["/usr/bin/xdg-open", "/tmp/a" + e]])
            for e in a.BROWSER_OK: self.assertIn(e, a.OPEN_OK)
        with mock.patch.object(a.os, "access", return_value=False): self.assertEqual(a.file_commands(Path("/tmp/a.pdf")), [])
    def test_save_button_messages_are_shown_next_to_the_button(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text()
        i = h.index('g("sm-save-b").onclick='); j = h.index("const resl=async", i); handler = h[i:j]
        self.assertIn('id="sm-savemsg"', h); self.assertLess(h.index('id="sm-save-b"'), h.index('id="sm-savemsg"')); self.assertLess(h.index('id="sm-savemsg"'), h.index('id="sm-more"'))
        self.assertNotIn('g("sm-msg")', handler); self.assertIn("Vérification de la clé", handler); self.assertIn("needs_partition", handler); self.assertIn("B.disabled=false", handler)
        self.assertIn('g("sm-savemsg").textContent=(p.state==="done"', h)
    def test_default_browser_is_preset_with_ids_that_exist(self):
        root = Path(__file__).resolve().parents[1] / "config/includes.chroot/etc/xdg"
        rc = (root / "xfce4/helpers.rc").read_text()
        # exo-open needs a helper ID from xfce4-helpers (debian-sensible-browser runs sensible-browser -> x-www-browser -> firefox-esr). The old value firefox-esr is not a helper ID, so exo-open asked the person to pick a browser.
        self.assertIn("WebBrowser=debian-sensible-browser\n", rc); self.assertNotIn("WebBrowser=firefox-esr", rc)
        m = (root / "mimeapps.list").read_text()
        for k in ("x-scheme-handler/http", "x-scheme-handler/https", "text/html"): self.assertIn(k + "=firefox-esr.desktop\n", m)
        self.assertIn("sensible-utils", (root.parents[3] / "verify-image.sh").read_text())
    def test_needs_partition_reason_and_wording_variants(self):
        import clouddesk_agent as a
        def plan(out):
            with mock.patch.object(a.subprocess, "run", return_value=mock.Mock(stdout=out, stderr="NEEDS-PARTITION: x", returncode=1)): return a.persist_plan()
        r = plan("Partition table: dos, 1 partition(s), free space after the last one: 120 MiB\nNot enough free space after the last partition (120 MiB, need 512).\n")
        self.assertEqual((r["code"], r["why"], r["free_mib"]), ("needs_partition", "space", 120))
        self.assertEqual(plan("The MBR table already has 4 primary partitions: a partition cannot be added.\n")["why"], "four")
        self.assertEqual(plan("No readable partition table on /dev/sda, so no partition will be created\n")["why"], "notable")
        self.assertEqual(plan("")["why"], "space")
        h = (R / "usr/local/lib/clouddesk/index.html").read_text()
        self.assertIn("const needPart=", h); self.assertIn('p.why==="four"', h); self.assertIn('p.why==="notable"', h); self.assertIn("il en faut 512", h); self.assertIn("M.textContent=p.code===\"needs_partition\"?needPart(p):", h)
    def test_boot_hook_clones_do_not_duplicate_the_grub_hotkey(self):
        import tempfile, subprocess
        hook = Path(__file__).resolve().parents[1] / "config/hooks/normal/9000-clouddesk-bootmenu.hook.binary"
        d = Path(tempfile.mkdtemp()); (d / "boot/grub").mkdir(parents=True); (d / "isolinux").mkdir()
        (d / "boot/grub/grub.cfg").write_text('set default=0\nsource /boot/grub/config.cfg\n\n# Live boot\nmenuentry "Live system (amd64)" --hotkey=l {\n\tlinux\t/live/vmlinuz boot=live components quiet locales=fr_CA.UTF-8 keyboard-layouts=us,ca,fr,ara\n\tinitrd\t/live/initrd.img\n}\nmenuentry "Live system (amd64 fail-safe mode)" {\n\tlinux\t/live/vmlinuz boot=live components memtest\n\tinitrd\t/live/initrd.img\n}\n')
        (d / "isolinux/live.cfg").write_text("label live-amd64\n\tmenu label ^Live system (amd64)\n\tmenu default\n\tlinux /live/vmlinuz\n\tappend boot=live components quiet locales=fr_CA.UTF-8 keyboard-layouts=us,ca,fr,ara\n")
        (d / "isolinux/isolinux.cfg").write_text("default vesamenu.c32\ntimeout 0\n")
        r = subprocess.run(["sh", str(hook)], env={"PATH": os.environ["PATH"], "CLOUDDESK_BINARY_DIR": str(d)}, capture_output=True, text=True); self.assertEqual(r.returncode, 0, r.stderr)
        g = (d / "boot/grub/grub.cfg").read_text(); entries = re.findall(r'^menuentry "([^"]*)"([^{]*)\{', g, re.M)
        names = [e[0] for e in entries]; self.assertEqual(names[0], "Demarrer en francais / Start in French"); self.assertTrue(names[-1].startswith("Mode sur")); self.assertIn("Demarrer en arabe / Start in Arabic", names)
        self.assertEqual(sum("--hotkey=l" in e[1] for e in entries), 1); self.assertIn("--hotkey=l", entries[0][1])
        safe = g[g.index("# clouddesk-safe"):]; self.assertIn("clouddesk.safe=1", safe); self.assertNotIn("clouddesk.safe", g[:g.index("# clouddesk-safe")])
        self.assertIn("set default=0", g); self.assertIn("set timeout=5", g)
        live = (d / "isolinux/live.cfg").read_text(); self.assertEqual(live.count("menu default"), 1)
if __name__ == "__main__": unittest.main()
