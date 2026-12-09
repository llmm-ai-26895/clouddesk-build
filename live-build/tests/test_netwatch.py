"""The internet watchdog: the ladder, the backoff, the no-touch rules. All commands are recorded, none is run."""
import importlib.machinery, importlib.util, sys, unittest
from unittest import mock
from pathlib import Path
P = Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/bin/clouddesk-netwatch"
ld = importlib.machinery.SourceFileLoader("nw", str(P)); sp = importlib.util.spec_from_loader("nw", ld); nw = importlib.util.module_from_spec(sp); ld.exec_module(nw)

class Fake:
    def __init__(self, up_after=None, radio="enabled", wifi=True):
        self.t = 1000.0; self.cmds = []; self.events = []; self.up_after = up_after; self.radio = radio; self.wifi = wifi
        self.w = nw.Watch(run=self.run, sleep=self.sleep, now=lambda: self.t, tcp=self.tcp, audit=lambda e, **k: self.events.append((e, k)))
    def sleep(self, s): self.t += s
    def tcp(self, h, p=443, timeout=3): return self.up_after is not None and len([c for c in self.cmds if c[0] in ("nmcli", "systemctl") and c[:2] != ["nmcli", "radio"] or c[:3] == ["nmcli", "radio", "wifi"] and len(c) == 4]) >= self.up_after
    def run(self, argv, timeout=40):
        self.cmds.append(list(argv))
        if argv[:4] == ["nmcli", "-t", "-f", "NAME,TYPE,DEVICE"]: return 0, getattr(self, "profiles", "")
        if argv[:3] == ["nmcli", "-t", "-f"]: return 0, ("wlan0:wifi\neth0:ethernet\n" if self.wifi else "eth0:ethernet\n")
        if argv[:3] == ["nmcli", "radio", "wifi"] and len(argv) == 3: return 0, self.radio + "\n"
        return 1 if argv[0] == "ping" else 0, ""

class T(unittest.TestCase):
    def test_up_does_nothing(self):
        f = Fake(up_after=0); self.assertEqual(f.w.tick(), "ok"); self.assertEqual([c for c in f.cmds if c[0] != "ping"], [])
    def test_short_drop_waits_30_seconds_before_acting(self):
        f = Fake(up_after=99); self.assertEqual(f.w.tick(), "waiting"); f.t += 20; self.assertEqual(f.w.tick(), "waiting")
        self.assertFalse([c for c in f.cmds if c[:2] == ["nmcli", "device"]])
    def test_ladder_stops_at_the_first_step_that_works(self):
        f = Fake(up_after=1); f.w.tick(); f.t += 31; self.assertEqual(f.w.tick(), "recovered")
        self.assertIn(["nmcli", "device", "connect", "wlan0"], f.cmds); self.assertFalse([c for c in f.cmds if c[:2] == ["systemctl", "restart"]])
        self.assertEqual([e[0] for e in f.events], ["netwatch_step", "netwatch_recovered"])
    def test_full_ladder_then_backoff_and_it_never_gives_up(self):
        f = Fake(up_after=99); f.w.tick(); f.t += 31; t0 = f.t; self.assertEqual(f.w.tick(), "failed")
        steps = [k["step"] for e, k in f.events if e == "netwatch_step"]; self.assertEqual(steps, ["reconnect", "rescan", "radio", "restart-networkmanager"])
        self.assertIn(["nmcli", "radio", "wifi", "off"], f.cmds); self.assertIn(["nmcli", "radio", "wifi", "on"], f.cmds); self.assertIn(["systemctl", "restart", "NetworkManager"], f.cmds)
        for _ in range(6): f.w.tick()
        self.assertEqual(f.w.rounds, 7)   # still trying after seven rounds
        self.assertEqual(nw.BACKOFF[-1], 300)
    def test_comes_back_then_the_counters_reset(self):
        f = Fake(up_after=1); f.w.tick(); f.t += 31; f.w.tick(); self.assertEqual((f.w.down_since, f.w.rounds), (None, 0))
    def test_radio_switched_off_by_the_person_is_left_alone(self):
        f = Fake(up_after=99, radio="disabled"); f.w.tick(); f.t += 31; self.assertEqual(f.w.tick(), "skipped")
        self.assertFalse([c for c in f.cmds if c[0] == "systemctl" or c[:3] == ["nmcli", "device", "connect"]])
    def test_no_wifi_device_is_left_alone(self):
        f = Fake(up_after=99, wifi=False); f.w.tick(); f.t += 31; self.assertEqual(f.w.tick(), "skipped")
    def test_only_fixed_commands_and_no_profile_edits(self):
        f = Fake(up_after=99); f.w.tick(); f.t += 31; f.w.tick()
        for c in f.cmds:
            self.assertIn(c[0], ("ping", "nmcli", "systemctl")); self.assertFalse(set(c) & {"modify", "delete", "add", "down", "up", "edit"}, c)
class Units(unittest.TestCase):
    def test_units_and_enabling(self):
        R = Path(__file__).resolve().parents[1] / "config/includes.chroot"; B = Path(__file__).resolve().parents[1] / "build-iso.sh"
        w = (R / "etc/systemd/system/clouddesk-netwatch.service").read_text(); self.assertIn("Restart=always", w); self.assertIn("ExecStart=/usr/local/bin/clouddesk-netwatch", w)
        b = B.read_text(); self.assertIn('ln -s ../clouddesk-netwatch.service "$SW/clouddesk-netwatch.service"', b)
if __name__ == "__main__": unittest.main()


class SleepKeyTests(unittest.TestCase):
    def test_sleep_and_hibernate_keys_do_nothing_because_suspend_is_masked(self):
        R = Path(__file__).resolve().parents[1] / "config/includes.chroot"; x = (R / "etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-power-manager.xml").read_text()
        self.assertIn('name="sleep-button-action" type="uint" value="0"', x); self.assertIn('name="hibernate-button-action" type="uint" value="0"', x)


class OtherNetworkTests(unittest.TestCase):
    PROFILES = "TOPNET_CTRY:802-11-wireless:wlan0\nOrange-10F1_plus:802-11-wireless:\nWired:802-3-ethernet:\nSecond\\:Net:802-11-wireless:\n"
    def test_a_network_without_internet_is_left_for_another_saved_network(self):
        f = Fake(up_after=99); f.profiles = self.PROFILES; f.w.tick(); f.t += 31; f.w.tick()
        steps = [k["step"] for e, k in f.events if e == "netwatch_step"]
        self.assertEqual(steps[:4], ["reconnect", "other-network", "other-network", "rescan"])
        ups = [c for c in f.cmds if c[:3] == ["nmcli", "connection", "up"]]
        self.assertEqual([c[4] for c in ups], ["Orange-10F1_plus", "Second:Net"])   # never the active profile, never the wired one
        self.assertTrue(all(c[5:] == ["ifname", "wlan0"] for c in ups))
    def test_without_other_saved_networks_the_ladder_is_unchanged(self):
        f = Fake(up_after=99); f.w.tick(); f.t += 31; f.w.tick()
        self.assertEqual([k["step"] for e, k in f.events if e == "netwatch_step"], ["reconnect", "rescan", "radio", "restart-networkmanager"])
