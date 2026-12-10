import sys
from pathlib import Path
import subprocess
import os
import unittest
import re
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"config/includes.chroot/usr/local/lib/clouddesk"))
import clouddesk_agent as agent

class LocalAgentPolicyTests(unittest.TestCase):
    def test_loopback_host(self): self.assertTrue(agent.is_local_request("127.0.0.1","127.0.0.1:8765"))
    def test_reject_remote_peer(self): self.assertFalse(agent.is_local_request("192.0.2.5","127.0.0.1:8765"))
    def test_reject_host_header(self): self.assertFalse(agent.is_local_request("127.0.0.1","attacker.example:8765"))
    def test_same_origin_for_writes(self):
        self.assertFalse(agent.is_local_request("127.0.0.1","127.0.0.1:8765","https://attacker.example",True))
        self.assertTrue(agent.is_local_request("127.0.0.1","127.0.0.1:8765","http://127.0.0.1:8765",True))
    def test_only_fixed_action(self):
        self.assertFalse(hasattr(agent,"resolve_action")); self.assertNotIn("pally.com",Path(agent.__file__).read_text())
    def test_wifi_parser_returns_interface_names_only(self):
        parsed=agent.parse_wifi_interfaces("phy#0\n\tInterface wlan0\n\t\tssid PrivateNetwork\n\tInterface p2p-dev-wlan0\n")
        self.assertEqual(parsed,["wlan0","p2p-dev-wlan0"])
        self.assertNotIn("PrivateNetwork",str(parsed))
    @patch.object(agent.subprocess,"run")
    def test_wifi_status_reports_signal_without_ssid(self,mock_run):
        mock_run.side_effect=[
            subprocess.CompletedProcess([],0,"phy#0\n\tInterface wlan0\n", ""),
            subprocess.CompletedProcess([],0,"Connected to 00:11:22:33:44:55\n\tSSID: PrivateNetwork\n\tsignal: -52 dBm\n", ""),
        ]
        status=agent.get_wifi_status()
        self.assertEqual(status,{"interfaces":[{"interface":"wlan0","connected":True,"signal_dbm":-52}],"error":None})
        self.assertNotIn("PrivateNetwork",str(status))
        self.assertNotIn("00:11:22:33:44:55",str(status))
    @patch.object(agent.subprocess,"run")
    def test_wifi_unconnected_interface_has_no_signal(self,mock_run):
        mock_run.side_effect=[subprocess.CompletedProcess([],0,"Interface wlp2s0\n",""),subprocess.CompletedProcess([],0,"Not connected.\n","")]
        self.assertEqual(agent.get_wifi_status()["interfaces"],[{"interface":"wlp2s0","connected":False,"signal_dbm":None}])


class SourceProfileTests(unittest.TestCase):
    def test_profiles_are_explicit_and_wifi_ready(self):
        base=Path(__file__).resolve().parents[1]
        standard=(base/"profiles/standard.list.chroot").read_text().splitlines()
        lean=(base/"profiles/lean.list.chroot").read_text().splitlines()
        std={x.strip() for x in standard if x.strip() and not x.lstrip().startswith("#")}
        lrn={x.strip() for x in lean if x.strip() and not x.lstrip().startswith("#")}
        self.assertIn("task-xfce-desktop",std); self.assertIn("task-xfce-desktop",lrn)
        self.assertIn("task-french-desktop",std); self.assertIn("task-french-desktop",lrn)
        for p in (std,lrn): self.assertTrue({"network-manager","iw","firmware-iwlwifi"}.issubset(p))
        self.assertIn("firefox-esr",std); self.assertIn("firefox-esr",lrn)
        self.assertEqual(lrn-std,set()); self.assertTrue(std-lrn)  # standard = lean + extras
        self.assertIn("python3-cryptography",lrn)
    def test_slim_profile_keeps_wifi_arabic_firefox_and_link(self):
        base=Path(__file__).resolve().parents[1]
        slim={x.strip() for x in (base/"profiles/slim.list.chroot").read_text().splitlines() if x.strip() and not x.startswith("#")}
        need={"firefox-esr","libavcodec61","systemd-timesyncd","fonts-noto-core","task-arabic-desktop","task-french-desktop","network-manager","wpasupplicant","iw","firmware-iwlwifi","firmware-realtek","firmware-atheros","firmware-brcm80211","firmware-mediatek","python3","python3-cryptography","parted","e2fsprogs","fdisk","lxpolkit","polkitd"}
        self.assertEqual(need-slim,set())
        script=(base/"build-iso.sh").read_text(); self.assertIn("--apt-recommends false",script)
    def test_build_script_has_no_device_flash_path(self):
        script=(Path(__file__).resolve().parents[1]/"build-iso.sh").read_text()
        self.assertIn("--architectures amd64",script); self.assertIn("PROFILE",script)
        self.assertNotIn("/dev/sd",script); self.assertNotIn("dd if=",script)
        self.assertIn("trap 'exit 130' INT",script)
        self.assertIn("trap cleanup EXIT",script)
        self.assertIn(":-us,ca,fr,ara}",script); self.assertIn(":-fr_CA.UTF-8}",script)
        self.assertIn("keyboard-options=grp:alt_shift_toggle",script)
    def test_agent_is_loopback_only_and_has_no_arbitrary_shell_action(self):
        source=Path(agent.__file__).read_text()
        self.assertIn('HOST="127.0.0.1"',source); self.assertNotIn('"0.0.0.0"',source)
        self.assertNotIn('shell=True',source); self.assertIn('"remote_control":read_link_state()',source)

    def test_checksum_manifest_uses_portable_filename(self):
        script=(Path(__file__).resolve().parents[1]/"build-iso.sh").read_text()
        self.assertIn('sha256sum "$ISO_NAME" > "$ISO_NAME.sha256"',script)
        self.assertNotIn('sha256sum "$OUT" > "$OUT.sha256"',script)

    def test_ci_route_is_manual_and_limited(self):
        base=Path(__file__).resolve().parents[2]
        workflow=(base/".github/workflows/build-iso.yml").read_text()
        self.assertIn("workflow_dispatch:",workflow)
        self.assertNotIn("push:",workflow)
        self.assertNotIn("pull_request:",workflow)
        self.assertIn("retention-days: 1",workflow)
        self.assertIn("timeout-minutes: 180",workflow)
        self.assertIn("PROFILE=",workflow)

    def test_offline_preview_is_explicitly_simulated_and_has_no_device_api(self):
        base=Path(__file__).resolve().parents[2]
        page=(base/"CloudDesk-preview.html").read_text(encoding="utf-8")
        self.assertIn('<html lang="fr">',page)
        self.assertIn("APERÇU SIMULÉ",page)
        self.assertIn("ne lisent ni ne modifient ton ordinateur",page)
        self.assertNotIn("fetch(",page)
        self.assertNotIn("XMLHttpRequest",page)
        self.assertNotIn("localStorage",page)
        self.assertIn("Aucun fichier n’a été créé sur le disque",page)

    def test_voice_flag_ignores_comment_lines(self):
        import tempfile
        from clouddesk_agent import voice_enabled
        d = tempfile.mkdtemp()
        f = Path(d) / "features"
        f.write_text("# feature flags. voice=1 turns the mic button on (off until approved).\nvoice=0\n")
        self.assertFalse(voice_enabled(str(f)))
        f.write_text("# comment mentioning voice=1\nvoice=1\n")
        self.assertTrue(voice_enabled(str(f)))
        f.write_text("# voice=1 only in a comment, no real flag\n")
        self.assertFalse(voice_enabled(str(f)))
        self.assertFalse(voice_enabled(str(f) + ".missing"))

    def test_documented_test_count_matches_suite(self):
        base=Path(__file__).resolve().parents[1]
        count=sum(len(re.findall(r"^\s*def test_",p.read_text(),re.M)) for p in (base/"tests").glob("test_*.py"))
        self.assertEqual(count,588)
        for name in ("README.md","VERIFICATION.md"):
            self.assertIn(f"{count} tests unitaires",(base.parent/name).read_text(encoding="utf-8"))

    def test_invalid_profile_stops_before_build(self):
        base=Path(__file__).resolve().parents[1]
        env=dict(os.environ,PROFILE="unknown")
        result=subprocess.run(["sh",str(base/"build-iso.sh")],env=env,text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,2)
        self.assertIn("PROFILE must be standard, lean or slim",result.stderr)

if __name__=="__main__": unittest.main()


class BootMenuHookTests(unittest.TestCase):
    def test_hook_adds_fr_entry_once(self):
        import subprocess, tempfile
        hook=Path(__file__).resolve().parents[1]/"config/hooks/normal/9000-clouddesk-bootmenu.hook.binary"
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"isolinux").mkdir(); (Path(d)/"boot/grub").mkdir(parents=True)
            (Path(d)/"isolinux/live.cfg").write_text("label live-amd64\n\tmenu label ^Live\n\tmenu default\n\tlinux /live/v\n\tappend boot=live locales=fr_CA.UTF-8 keyboard-layouts=us,ca,fr,ara\n")
            (Path(d)/"boot/grub/grub.cfg").write_text('menuentry "Live" {\n\tlinux /live/v boot=live locales=fr_CA.UTF-8 keyboard-layouts=us,ca,fr,ara\n}\n')
            for _ in range(2): subprocess.run(["sh",str(hook)],check=True,env={"CLOUDDESK_BINARY_DIR":d,"PATH":"/usr/bin:/bin"})
            # no env override: cwd inside binary/ must be found
            (Path(d)/"x").mkdir(); import shutil; shutil.copytree(d,Path(d)/"x"/"binary",ignore=shutil.ignore_patterns("x"))
            subprocess.run(["sh",str(hook)],check=True,cwd=Path(d)/"x"/"binary",env={"PATH":"/usr/bin:/bin"})
            self.assertEqual((Path(d)/"x/binary/isolinux/live.cfg").read_text().count("locales=ar_SA.UTF-8"),1)
            for f in ("isolinux/live.cfg","boot/grub/grub.cfg"):
                s=(Path(d)/f).read_text()
                self.assertEqual(s.count("locales=fr_CA.UTF-8"),2); self.assertEqual(s.count("clouddesk.safe=1"),1); self.assertEqual(s.count("locales=ar_SA.UTF-8 keyboard-layouts=us,ara,fr"),1)
