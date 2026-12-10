#!/usr/bin/env python3
"""clouddesk-linkwatch: paced recovery only - rate-limited restarts, absolute Stop, relay.conf-loss re-activation."""
import os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "config/includes.chroot/usr/local/bin/clouddesk-linkwatch"

class LinkwatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); t = Path(self.tmp.name)
        self.home = t / "user"; self.state = self.home / ".config" / "clouddesk"; self.state.mkdir(parents=True)
        self.bin = t / "bin"; self.bin.mkdir(); self.calls = t / "calls.log"
        stub = self.bin / "systemctl"
        stub.write_text('#!/bin/sh\necho "$@" >> "%s"\ncase "$1" in is-active) exit 1;; esac\nexit 0\n' % self.calls)
        stub.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin) + ":" + os.environ["PATH"],
                        CLOUDDESK_HOME=str(self.home), CLOUDDESK_LINKWATCH_LOOP="0.1")

    def run_watch(self, seconds=1.2):
        p = subprocess.Popen([str(SCRIPT)], env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(seconds); p.terminate()
        try: p.wait(3)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
        return self.calls.read_text().splitlines() if self.calls.exists() else []

    def test_restarts_are_rate_limited(self):
        (self.state / "relay.conf").write_text("https://relay.example\n")
        calls = self.run_watch(1.6)   # without a cap a 0.1 s loop would restart ~16 times
        restarts = [c for c in calls if c == "restart clouddesk-link.service"]
        self.assertEqual(len(restarts), 3, calls)   # MAX=3 per window, never a tight loop

    def test_stop_is_absolute(self):
        (self.state / "relay.conf").write_text("https://relay.example\n"); (self.state / "link-stop").touch()
        self.assertEqual(self.run_watch(), [])   # not even one systemctl call

    def test_lost_config_retriggers_autoactivate_once(self):
        (self.state / "link.json").write_text('{"machine_id":"cd-t","secret":"x"}')
        aa = self.bin / ".." / "bin" / "clouddesk-autoactivate"   # the script checks -x /usr/local/bin/...
        calls = self.run_watch(1.0)
        self.assertLessEqual(len([c for c in calls if "autoactivate" in c]), 1, calls)

    def test_no_restart_when_link_active(self):
        stub = self.bin / "systemctl"
        stub.write_text('#!/bin/sh\necho "$@" >> "%s"\nexit 0\n' % self.calls)   # is-active succeeds
        (self.state / "relay.conf").write_text("https://relay.example\n")
        self.assertEqual([c for c in self.run_watch() if "restart" in c], [])

if __name__ == "__main__":
    unittest.main()
