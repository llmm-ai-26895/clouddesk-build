import json
import os, shutil, subprocess, tempfile, unittest
from pathlib import Path
SCRIPT = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/bin/clouddesk-persistence"
ENV = dict(os.environ, PATH=os.environ.get("PATH", "") + ":/usr/sbin:/sbin")
HAVE = all(shutil.which(x, path=ENV["PATH"]) for x in ("sfdisk", "truncate", "blockdev"))

@unittest.skipUnless(HAVE, "sfdisk not available")
class PersistencePlanTests(unittest.TestCase):
    def plan(self, spec, fstype, free_mb=None):
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "d.img"
            subprocess.run(["truncate", "-s", "6G", str(img)], check=True)
            if spec: subprocess.run(["sfdisk", "-q", str(img)], input=spec, text=True, check=True, env=ENV, capture_output=True)
            env = dict(ENV, CLOUDDESK_PERSIST_DRYRUN="1", CLOUDDESK_PERSIST_DISK=str(img), CLOUDDESK_PERSIST_FSTYPE=fstype)
            if free_mb: env["CLOUDDESK_PERSIST_FREE_MB"] = str(free_mb)
            r = subprocess.run(["sh", str(SCRIPT)], env=env, text=True, capture_output=True)
            return r.returncode, r.stdout + r.stderr
    def test_free_space_after_hybrid_layout_makes_partition_aligned_after_last(self):
        rc, out = self.plan("label: dos\n64,3648448,0,*\n3648512,6656,ef\n", "iso9660")
        self.assertEqual(rc, 0); self.assertIn("PLAN method=partition start=3655680 ", out)
    def test_rufus_full_fat32_refuses_and_points_to_partition_slider(self):
        # live-boot never scans the partition holding /run/live/medium, so a persistence FILE there is useless: refuse, create nothing
        rc, out = self.plan(",,c,*\n", "vfat")
        self.assertNotEqual(rc, 0); self.assertIn("NEEDS-PARTITION", out); self.assertNotIn("method=file", out)
    def plan_img(self, size, spec):
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "d.img"
            subprocess.run(["truncate", "-s", size, str(img)], check=True)
            subprocess.run(["sfdisk", "-q", str(img)], input=spec, text=True, check=True, env=ENV, capture_output=True)
            env = dict(ENV, CLOUDDESK_PERSIST_DRYRUN="1", CLOUDDESK_PERSIST_DISK=str(img), CLOUDDESK_PERSIST_FSTYPE="iso9660")
            r = subprocess.run(["sh", str(SCRIPT)], env=env, text=True, capture_output=True)
            return r.returncode, r.stdout + r.stderr
    def test_default_data_partition_is_5120_mib_on_a_big_stick(self):
        rc, out = self.plan_img("16G", "label: dos\n64,3648448,0,*\n3648512,6656,ef\n")
        self.assertEqual(rc, 0); self.assertIn("size_mb=5120", out)
    def test_small_stick_gets_all_free_space_not_more(self):
        rc, out = self.plan_img("4G", "label: dos\n64,3648448,0,*\n3648512,6656,ef\n")
        self.assertEqual(rc, 0)
        free = int(out.split("free_mib=")[1].split()[0]); size = int(out.split("size_mb=")[1].split()[0])
        self.assertEqual(size, free); self.assertTrue(512 <= size < 5120)
    def test_sfdisk_creates_exactly_5120_mib_partition_after_the_iso(self):
        with tempfile.TemporaryDirectory() as d:
            img = Path(d) / "d.img"
            subprocess.run(["truncate", "-s", "16G", str(img)], check=True)
            subprocess.run(["sfdisk", "-q", str(img)], input="label: dos\n64,3648448,0,*\n3648512,6656,ef\n", text=True, check=True, env=ENV, capture_output=True)
            line = [l for l in SCRIPT.read_text().splitlines() if "sfdisk --append" in l and l.strip().startswith("echo")][0]
            self.assertIn("${PSIZE}MiB", line)
            subprocess.run(["sfdisk", "--append", "--quiet", str(img)], input="3655680,5120MiB,L\n", text=True, check=True, env=ENV, capture_output=True)
            ps = json.loads(subprocess.run(["sfdisk", "-J", str(img)], env=ENV, text=True, capture_output=True, check=True).stdout)["partitiontable"]["partitions"]
            self.assertEqual(len(ps), 3); self.assertEqual(ps[2]["size"] * 512, 5120 * 1048576)
    def test_gpt_free_space(self):
        rc, out = self.plan("label: gpt\n,2G,U\n,1G,L\n", "vfat")
        self.assertEqual(rc, 0); self.assertIn("method=partition", out)
    def test_four_primaries_on_iso_refuses(self):
        rc, out = self.plan("label: dos\n,500M,83\n,500M,83\n,500M,83\n,500M,83\n", "iso9660")
        self.assertNotEqual(rc, 0); self.assertIn("Nothing done", out)
    def test_no_table_never_creates_one(self):
        rc, out = self.plan(None, "iso9660")
        self.assertNotEqual(rc, 0); self.assertNotIn("PLAN", out)
    def test_panel_shows_failure_text_and_in_use_disk_uses_partx(self):
        h = (SCRIPT.parents[1] / "lib/clouddesk/index.html").read_text()
        self.assertIn('"Échec / فشل : "+String(p.msg||"")', h)
        s = SCRIPT.read_text(); self.assertIn("partx -a --nr", s); self.assertIn("--no-reread", s)
    def test_only_table_change_is_one_guarded_sfdisk_append(self):
        s = "\n".join(l for l in SCRIPT.read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertEqual(s.count("sfdisk --append"), 1)
        i = s.index("sfdisk --append")
        for guard in ('dos|gpt', 'LASTEND', '[ "$START" -ge "$LASTEND" ]'):
            self.assertIn(guard, s[:i])
        self.assertNotIn("sfdisk -", s.replace("sfdisk -J", "").replace("sfdisk --append", ""))
    def test_plan_then_separate_sfdisk_append_on_image_keeps_existing_partitions(self):
        # Covers: script PLAN (dry-run) + the identical sfdisk --append command run separately. NOT the script write path: that runs in the tester VM (root, loop image).
        import json, re
        line = [l for l in SCRIPT.read_text().splitlines() if "sfdisk --append" in l and l.strip().startswith("echo")][0]
        self.assertIn('"$START,${PSIZE}MiB,L" | sfdisk --append --no-reread --quiet "$DISK"', line)
        for spec in ("label: dos\n64,3648448,0,*\n3648512,6656,ef\n", "label: gpt\n,2G,U\n,1G,L\n"):
            with tempfile.TemporaryDirectory() as d:
                img = Path(d) / "d.img"
                subprocess.run(["truncate", "-s", "6G", str(img)], check=True)
                subprocess.run(["sfdisk", "-q", str(img)], input=spec, text=True, check=True, env=ENV, capture_output=True)
                def parts(): return json.loads(subprocess.run(["sfdisk", "-J", str(img)], env=ENV, text=True, capture_output=True, check=True).stdout)["partitiontable"]["partitions"]
                before = parts()
                env = dict(ENV, CLOUDDESK_PERSIST_DRYRUN="1", CLOUDDESK_PERSIST_DISK=str(img), CLOUDDESK_PERSIST_FSTYPE="iso9660")
                plan = subprocess.run(["sh", str(SCRIPT)], env=env, text=True, capture_output=True).stdout
                start = int(re.search(r"PLAN method=partition start=(\d+)", plan).group(1))
                subprocess.run(["sfdisk", "--append", "--quiet", str(img)], input="%d,,L\n" % start, text=True, check=True, env=ENV, capture_output=True)
                after = parts()
                self.assertEqual(after[:len(before)], before)
                self.assertEqual(len(after), len(before) + 1)
                self.assertGreaterEqual(after[-1]["start"], max(p["start"] + p["size"] for p in before))
    def test_script_never_writes_a_partition_table_or_deletes(self):
        s = SCRIPT.read_text()
        for bad in ("mklabel", "mktable", "sfdisk --delete", "wipefs", "rm -rf /", "parted -s \"$DISK\" rm"):
            self.assertNotIn(bad, s)
if __name__ == "__main__": unittest.main()
