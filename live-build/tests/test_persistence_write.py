"""Runs the script's REAL write branches (partition append, image file) on a loop-free sandbox: the script text is copied with only the
hard-coded device/medium paths pointed at temp files, and mkfs/mount/lsblk/id are stubbed. sfdisk, dd and the shell logic are real.
Residual (needs root and a real stick, tester VM): real device nodes, partprobe/udev timing, real mkfs.ext4 -d, remount."""
import json, os, shutil, stat, subprocess, tempfile, unittest
from pathlib import Path
SCRIPT = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/bin/clouddesk-persistence"
PATHX = os.environ.get("PATH", "") + ":/usr/sbin:/sbin"
HAVE = all(shutil.which(x, path=PATHX) for x in ("sfdisk", "truncate", "dd"))
def stub(d, name, body):
    p = Path(d) / name; p.write_text("#!/bin/sh\n" + body + "\n"); p.chmod(0o755)
@unittest.skipUnless(HAVE, "sfdisk not available")
class Write(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.d, True); d = self.d; self.bin = Path(d) / "bin"; self.bin.mkdir()
        self.med = Path(d) / "medium"; self.med.mkdir(); self.img = Path(d) / "disk.img"; self.log = Path(d) / "calls.log"
        t = SCRIPT.read_text()
        for a, b in (("MEDDIR=/run/live/medium", "MEDDIR=%s" % self.med), ("DISK=/dev/$PK; [ -b \"$DISK\" ]", "DISK=$PK; [ -e \"$DISK\" ]"), ("[ -b \"${NEW:-/nonexistent}\" ]", "[ -e \"${NEW:-/nonexistent}\" ]"), ("[ -b \"${NEWS:-/nonexistent}\" ]", "[ -e \"${NEWS:-/nonexistent}\" ]")):
            self.assertIn(a, t, a); t = t.replace(a, b)
        self.script = Path(d) / "persist.sh"; self.script.write_text(t)
        stub(self.bin, "id", 'echo 0'); stub(self.bin, "partprobe", "true"); stub(self.bin, "partx", 'echo partx "$@" >> %s' % self.log); stub(self.bin, "udevadm", "true"); stub(self.bin, "sleep", "true")
        stub(self.bin, "mount", 'echo mount "$@" >> %s' % self.log)
        stub(self.bin, "findmnt", 'case "$*" in *SOURCE*) echo %s ;; *FSTYPE*) echo "$FAKE_FS" ;; esac' % (Path(d) / "fakemed"))
        stub(self.bin, "lsblk", 'case "$*" in *PKNAME*) echo "$FAKE_DISK";; *LABEL*) ;; *NAME,START,TYPE*) echo "$FAKE_DISK.new $FAKE_START part"; [ -n "${FAKE_START2:-}" ] && echo "$FAKE_DISK.new2 $FAKE_START2 part";; esac')
        stub(self.bin, "mkfs.ext4", 'echo mkfs "$@" >> %s; for a; do T=$a; done; [ -e "$T" ] || true; grep -q "/home union" "$(dirname "$0")/../conf.chk" 2>/dev/null || true' % self.log)
        stub(self.bin, "mkfs.exfat", 'echo mkfs.exfat "$@" >> %s' % self.log)
        self.env = dict(os.environ, PATH="%s:%s" % (self.bin, PATHX))
    def run_script(self, fs, answer, extra=()):
        env = dict(self.env, FAKE_FS=fs, FAKE_DISK=str(self.img), FAKE_START=os.environ.get("X", "0"))
        return subprocess.run(["sh", str(self.script), "--confirm-disk", answer] + list(extra), env=env, text=True, capture_output=True)
    def parts(self): return json.loads(subprocess.run(["sfdisk", "-J", str(self.img)], env=self.env, text=True, capture_output=True, check=True).stdout)["partitiontable"]["partitions"]
    def mkimg(self, spec, size="6G"):
        subprocess.run(["truncate", "-s", size, str(self.img)], check=True)
        if spec: subprocess.run(["sfdisk", "-q", str(self.img)], input=spec, text=True, check=True, env=self.env, capture_output=True)
    def test_partition_branch_appends_one_partition_and_formats_it(self):
        self.mkimg("label: dos\n64,3648448,0,*\n3648512,6656,ef\n"); before = self.parts()
        start = 3655680; (Path(str(self.img) + ".new")).write_text("")
        env = dict(self.env, FAKE_FS="iso9660", FAKE_DISK=str(self.img), FAKE_START=str(start))
        r = subprocess.run(["sh", str(self.script), "--confirm-disk", str(self.img)], env=env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        after = self.parts(); self.assertEqual(after[:len(before)], before); self.assertEqual(len(after), len(before) + 1); self.assertEqual(after[-1]["start"], start)
        log = self.log.read_text(); self.assertIn("mkfs -F -q -L persistence -d", log); self.assertIn(str(self.img) + ".new", log)
        self.assertIn("partx -a --nr 3 " + str(self.img), log)   # only the new partition (number 3) is registered; the in-use disk is not re-read as a whole
    def test_partx_nonzero_exit_does_not_abort_and_new_partition_is_still_formatted(self):
        # Helper finding on a live-mounted stick: partx -a returns non-zero (existing partitions 1-2 cannot be re-added) yet adds the new one.
        self.mkimg("label: dos\n64,3648448,0,*\n3648512,6656,ef\n"); before = self.parts()
        stub(self.bin, "partx", 'echo partx "$@" >> %s; echo "partx: error adding partitions 1-2" >&2; exit 1' % self.log)
        start = 3655680; (Path(str(self.img) + ".new")).write_text("")
        env = dict(self.env, FAKE_FS="iso9660", FAKE_DISK=str(self.img), FAKE_START=str(start))
        r = subprocess.run(["sh", str(self.script), "--confirm-disk", str(self.img)], env=env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        log = self.log.read_text(); self.assertEqual(log.count("partx -a"), 2)                 # --nr form failed, fallback tried, neither aborted
        self.assertIn("mkfs -F -q -L persistence -d", log); self.assertEqual(len(self.parts()), len(before) + 1)
    def test_share_branch_appends_two_partitions_and_formats_both(self):
        self.mkimg("label: dos\n64,3648448,0,*\n3648512,6656,ef\n", "4G"); before = self.parts()
        start = 3655680; share = 512; pstart = start + share * 1048576 // 512
        (Path(str(self.img) + ".new")).write_text(""); (Path(str(self.img) + ".new2")).write_text("")
        mp = Path(self.d) / "sharemp"; mp.mkdir()
        env = dict(self.env, FAKE_FS="iso9660", FAKE_DISK=str(self.img), FAKE_START=str(pstart), FAKE_START2=str(start), CLOUDDESK_PERSIST_SHARE_MP=str(mp))
        r = subprocess.run(["sh", str(self.script), "--confirm-disk", str(self.img), "--size-mb", "512", "--share-mb", "512"], env=env, text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        after = self.parts(); self.assertEqual(after[:len(before)], before); self.assertEqual(len(after), len(before) + 2)
        self.assertEqual(after[-2]["start"], start); self.assertEqual(after[-1]["start"], pstart)
        log = self.log.read_text()
        self.assertIn("mkfs.exfat -n CloudDesk " + str(self.img) + ".new2", log)
        self.assertIn("mkfs -F -q -L persistence -d", log); self.assertIn(str(self.img) + ".new", log)
        self.assertIn("mount -t exfat -o uid=1000,gid=1000,umask=022 " + str(self.img) + ".new2 " + str(mp), log)
    def test_wrong_confirmation_changes_nothing(self):
        self.mkimg("label: dos\n64,3648448,0,*\n"); before = self.parts(); h = open(self.img, "rb").read(4096)
        r = self.run_script("iso9660", "/dev/sdx"); self.assertNotEqual(r.returncode, 0); self.assertIn("Cancelled", r.stdout)
        self.assertEqual(self.parts(), before); self.assertEqual(open(self.img, "rb").read(4096), h); self.assertFalse(self.log.exists())
    def test_fat_medium_without_free_space_creates_nothing(self):
        self.mkimg(None, "1G")
        r = self.run_script("vfat", str(self.img), ["--size-mb", "128"])
        self.assertNotEqual(r.returncode, 0); self.assertIn("NEEDS-PARTITION", r.stdout + r.stderr)
        self.assertFalse((self.med / "persistence").exists())
        log = self.log.read_text() if self.log.exists() else ""
        for bad in ("mkfs", "remount", "dd "): self.assertNotIn(bad, log)
    def test_old_persistence_file_on_fat_is_reported_as_ignored(self):
        self.mkimg("label: dos\n64,3648448,0,*\n"); (self.med / "persistence").write_bytes(b"x")
        r = self.run_script("vfat", str(self.img), [])
        self.assertEqual(r.returncode, 0); self.assertIn("live-boot ignores it", r.stdout)
    def test_real_mkfs_makes_labelled_image_with_persistence_conf(self):
        # loop-free image test with the REAL mkfs.ext4 and the exact options the script uses: label, persistence.conf content
        import shutil as sh
        if not (sh.which("mkfs.ext4") and sh.which("dumpe2fs") and sh.which("debugfs")): self.skipTest("e2fsprogs not installed")
        d = Path(tempfile.mkdtemp()); (d / "c").mkdir(); (d / "c" / "persistence.conf").write_text("/home union\n")
        img = d / "p.img"; subprocess.run(["truncate", "-s", "64M", str(img)], check=True)
        line = [l for l in SCRIPT.read_text().splitlines() if "mkfs.ext4 -F -q -L persistence -d" in l][0]
        self.assertIn('-L persistence -d "$CONF" "$NEW"', line)
        subprocess.run(["mkfs.ext4", "-F", "-q", "-L", "persistence", "-d", str(d / "c"), str(img)], check=True, capture_output=True)
        self.assertIn("persistence", subprocess.run(["dumpe2fs", "-h", str(img)], text=True, capture_output=True).stdout.split("Filesystem volume name:")[1].split("\n")[0])
        self.assertEqual(subprocess.run(["debugfs", "-R", "cat /persistence.conf", str(img)], text=True, capture_output=True).stdout.strip(), "/home union")
        shutil.rmtree(d)
class WifiPortabilityFiles(unittest.TestCase):
    def test_saved_wifi_follows_the_stick_and_power_save_is_off(self):
        root = Path(__file__).resolve().parents[1] / "config/includes.chroot"
        sh = (root / "usr/local/bin/clouddesk-persistence").read_text()
        self.assertIn("/etc/NetworkManager/system-connections union", sh); self.assertIn("/home union", sh)
        self.assertIn("wifi.powersave = 2", (root / "etc/NetworkManager/conf.d/20-clouddesk-wifi.conf").read_text())
if __name__ == "__main__": unittest.main()
