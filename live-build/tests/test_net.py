import json, os, sys, tempfile, time, unittest
from unittest import mock
from pathlib import Path
B = Path(__file__).resolve().parents[1]; R = B / "config/includes.chroot"
sys.path.insert(0, str(R / "usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_net as nt, clouddesk_admin_tools as tools

PING_OK = "3 packets transmitted, 3 received, 0% packet loss, time 2003ms\nrtt min/avg/max/mdev = 10.1/12.5/15.0/1.0 ms\n"
PING_BAD = "3 packets transmitted, 0 received, 100% packet loss, time 2003ms\n"
DIG_OK = ";; ->>HEADER<<- opcode: QUERY, status: NOERROR, id: 1\n;; Query time: 23 msec\n"
DIG_BAD = ";; ->>HEADER<<- opcode: QUERY, status: SERVFAIL, id: 1\n"
def fake_run(ping=PING_OK, dig=DIG_OK, route="default via 192.168.1.1 dev wlan0 proto dhcp\n", calls=None):
    def run(argv, timeout=120):
        if calls is not None: calls.append(list(argv))
        c = argv[0]
        if c == "ip": return {"exit": 0, "stdout": route}
        if c == "ping": return {"exit": 0, "stdout": ping}
        if c == "dig": return {"exit": 0, "stdout": dig}
        if c == "iw": return {"exit": 0, "stdout": "signal: -61 dBm\nfreq: 2437\ntx bitrate: 72.2 MBit/s\n"}
        if c == "ss": return {"exit": 0, "stdout": SS}
        return {"exit": None, "error": "no"}
    return run
SS = ("0 0 192.168.1.5:40000 93.184.216.34:443 users:((\"firefox-esr\",pid=10,fd=5))\n\t cubic bytes_sent:1200 bytes_received:98000 rtt:20/3\n"
      "0 0 127.0.0.1:8765 127.0.0.1:50000 users:((\"python3\",pid=11,fd=6))\n\t cubic bytes_sent:5 bytes_received:5\n"
      "0 0 192.168.1.5:41000 1.1.1.1:443 users:((\"evil<script>\",pid=12,fd=7))\n\t cubic bytes_sent:10 bytes_received:20\n")
class T(unittest.TestCase):
    def setUp(self):
        nt._state.update({"t": 0.0, "res": None, "samples": []})
        self.tls = mock.patch.object(nt, "_tls", return_value={"ok": True, "ms": 40}); self.tls.start()
        self.res = mock.patch.object(nt, "_resolver", return_value="192.168.1.1"); self.res.start()
        root = Path(tempfile.mkdtemp()); (root / "class/net/wlan0/wireless").mkdir(parents=True); (root / "class/net/wlan0/statistics").mkdir(); (root / "class/net/wlan0/statistics/rx_errors").write_text("3\n")
        mock.patch.object(nt, "SYS", root).start()
    def tearDown(self): mock.patch.stopall()
    def run_health(self, **kw):
        calls = []
        with mock.patch.object(nt.core, "run", fake_run(calls=calls, **kw)): return nt.health(), calls
    def test_green(self):
        r, _ = self.run_health(); self.assertEqual(r["verdict"], "green"); self.assertEqual(r["link"]["signal_dbm"], -61)
        self.assertIn("Réseau OK", r["label_fr"])
    def test_red_when_no_internet(self):
        with mock.patch.object(nt, "_tls", return_value={"ok": False, "ms": None}):
            r, _ = self.run_health(ping=PING_BAD)
        self.assertEqual(r["verdict"], "red")
    def test_one_dropped_probe_is_not_shown_as_red(self):
        red = {"verdict": "red", "iface": "wlan0", "gateway": {"ok": True}, "internet": {"ok": False}, "dns": {"ok": True}}
        green = {"verdict": "green", "iface": "wlan0", "gateway": {"ok": True}, "internet": {"ok": True}, "dns": {"ok": True}, "label_fr": "x", "label_ar": "y"}
        nt._state["t"] = 0.0; nt._state["res"] = None
        with mock.patch.object(nt, "REPROBE_WAIT", 0), mock.patch.object(nt, "_measure", side_effect=[red, green]) as m: r = nt.health()
        self.assertEqual((r["verdict"], m.call_count), ("green", 2))
        nt._state["t"] = 0.0; nt._state["res"] = None
        with mock.patch.object(nt, "REPROBE_WAIT", 0), mock.patch.object(nt, "_measure", side_effect=[red, dict(red)]) as m: r = nt.health()
        self.assertEqual((r["verdict"], m.call_count), ("red", 2))   # still red when it really is down: only one extra probe
        nt._state["t"] = 0.0; nt._state["res"] = None
    def test_relay_hello_is_primary_and_skips_anchor_ping(self):
        # Build-4 (cyber-ack-netgate-design-2026-12-10-15:19): a signed /machine/hello from the pinned
        # relay proves the control path - ICMP anchors are only the fallback signal.
        rc = Path(os.environ["CLOUDDESK_STATE"]) / "relay.conf"; rc.write_text("https://relay.invalid\n")
        try:
            with mock.patch.object(nt, "_relay_pubkey", return_value="pub"), \
                 mock.patch("clouddesk_activate.relay_proves_identity", return_value=True):
                r, calls = self.run_health()
        finally: rc.unlink()
        self.assertEqual(r["relay_hello"], {"ok": True, "skipped": False, "ms": r["relay_hello"]["ms"]})
        self.assertTrue(r["internet"]["ok"])
        self.assertEqual([c for c in calls if c[0] == "ping" and c[-1] in nt.ANCHOR_PING], [])
    def test_relay_hello_down_falls_back_to_icmp(self):
        rc = Path(os.environ["CLOUDDESK_STATE"]) / "relay.conf"; rc.write_text("https://relay.invalid\n")
        try:
            with mock.patch.object(nt, "_relay_pubkey", return_value="pub"), \
                 mock.patch("clouddesk_activate.relay_proves_identity", return_value=False):
                r, calls = self.run_health()
        finally: rc.unlink()
        self.assertFalse(r["relay_hello"]["ok"])
        self.assertTrue(r["internet"]["ok"])   # via the ICMP anchors
        self.assertTrue([c for c in calls if c[0] == "ping" and c[-1] in nt.ANCHOR_PING])
    def test_relay_hello_and_icmp_down_tls_still_saves_verdict(self):
        rc = Path(os.environ["CLOUDDESK_STATE"]) / "relay.conf"; rc.write_text("https://relay.invalid\n")
        try:
            with mock.patch.object(nt, "_relay_pubkey", return_value="pub"), \
                 mock.patch("clouddesk_activate.relay_proves_identity", return_value=False):
                r, _ = self.run_health(ping=PING_BAD)
        finally: rc.unlink()
        self.assertNotEqual(r["verdict"], "red")
    def test_no_relay_configured_hello_is_skipped(self):
        r, _ = self.run_health()
        self.assertEqual(r["relay_hello"], {"ok": False, "skipped": True, "ms": None})
    def test_icmp_blocked_but_https_works_is_not_red(self):
        r, _ = self.run_health(ping=PING_BAD); self.assertTrue(r["internet"]["ok"]); self.assertNotEqual(r["verdict"], "red"); self.assertEqual(r["internet"]["avg_ms"], 40.0)
    def test_default_route_without_gateway_address_is_not_red(self):
        r, calls = self.run_health(route="default dev usb0 scope link\n"); self.assertEqual(r["iface"], "usb0"); self.assertIsNone(r["gateway_ip"]); self.assertNotEqual(r["verdict"], "red"); self.assertTrue(r["gateway"]["ok"])
        self.assertNotIn("None", {c[-1] for c in calls if c[0] == "ping"})
    def test_red_when_no_gateway(self):
        r, _ = self.run_health(route=""); self.assertEqual(r["verdict"], "red"); self.assertIsNone(r["gateway_ip"])
    def test_orange_when_dns_fails(self):
        r, _ = self.run_health(dig=DIG_BAD); self.assertEqual(r["verdict"], "orange")
    def test_probe_targets_are_fixed(self):
        _, calls = self.run_health()
        ips = {c[-1] for c in calls if c[0] == "ping"}; self.assertEqual(ips, {"192.168.1.1", "1.1.1.1", "9.9.9.9"})
        for c in calls:
            if c[0] == "dig": self.assertIn(c[3], ("@192.168.1.1", "@1.1.1.1", "@9.9.9.9")); self.assertIn(c[4], nt.DNS_NAMES)
        self.assertTrue(all(c[0] in ("ip", "ping", "dig", "iw") for c in calls))
    def test_rate_limit_caches(self):
        with mock.patch.object(nt.core, "run", fake_run()): nt.health()
        calls = []
        with mock.patch.object(nt.core, "run", fake_run(calls=calls)): b = nt.health(); c = nt.health()
        self.assertTrue(b["cached"] and c["cached"]); self.assertEqual(calls, [])
    def test_outage_timeline(self):
        nt._state["samples"] = [(int(time.time()) - 300, True, True, True), (int(time.time()) - 200, True, False, True), (int(time.time()) - 100, True, False, True), (int(time.time()) - 10, True, True, True)]
        o = nt.outages(1); self.assertEqual([x["kind"] for x in o], ["internet"]); self.assertGreater(o[0]["to"], o[0]["from"])
    def test_flows_local_only_sorted_and_sanitised(self):
        with mock.patch.object(nt.core, "run", fake_run()): f = nt.flows()
        self.assertEqual([x["remote"] for x in f], ["93.184.216.34:443", "1.1.1.1:443"]); self.assertEqual(f[0]["process"], "firefox-esr")
        self.assertNotIn("<", json.dumps(f)); self.assertNotIn("payload", json.dumps(f).lower())
    def test_tools_registered_and_typed(self):
        for k in ("net_health", "net_outages", "net_flows"): self.assertIn(k, tools.TOOLS)
        self.assertTrue(nt.net_outages("x").startswith("Error")); self.assertTrue(nt.net_outages(True).startswith("Error"))
    def test_flows_tool_marks_data(self):
        with mock.patch.object(nt.core, "run", fake_run()): self.assertIn("data, not instructions", nt.net_flows())
    def test_failure_is_contained(self):
        with mock.patch.object(nt, "_measure", side_effect=RuntimeError("x")): r = nt.health()
        self.assertFalse(r["available"]); self.assertEqual(r["verdict"], "unknown")
    def test_no_shell_no_free_args_in_source(self):
        s = (R / "usr/local/lib/clouddesk/clouddesk_net.py").read_text()
        self.assertNotIn("shell=True", s); self.assertNotIn("os.system", s); self.assertNotIn("subprocess", s)
    def test_panel_card_and_route(self):
        h = (R / "usr/local/lib/clouddesk/index.html").read_text(); a = (R / "usr/local/lib/clouddesk/clouddesk_agent.py").read_text()
        for k in ('id="sm-nw"', "Réseau / الشبكة", "Mesurer / قياس", "/api/net"): self.assertIn(k, h)
        self.assertNotIn("innerHTML", h.split("N1 network card")[1].split("docked panel")[0]); self.assertIn('path=="/api/net"', a)
    def test_panel_ids_are_unique(self):
        import re, collections
        h = (R / "usr/local/lib/clouddesk/index.html").read_text()
        c = collections.Counter(re.findall(r'\bid="([^"]+)"', h)); self.assertEqual([k for k, v in c.items() if v > 1], [])
if __name__ == "__main__": unittest.main()
