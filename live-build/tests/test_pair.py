import json, os, re, sys, tempfile, time, unittest, urllib.error
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ["CLOUDDESK_STATE"] = tempfile.mkdtemp()
import clouddesk_pair as P
import clouddesk_link as L
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
PUB = base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
class FakeConn:
    def __init__(self, answers): self.answers, self.calls = answers, []
    def request(self, method, path, data, headers, timeout):
        self.calls.append((method, path, headers.get("Authorization", ""))); a = self.answers[path.split("?")[0]]
        if isinstance(a, Exception): raise a
        return 200, json.dumps(a).encode()
class PairTests(unittest.TestCase):
    def link(self, paired=True):
        l = L.Link("https://relay.example", PUB); l.paired = paired; return l
    def test_code_is_exactly_six_digits_and_ttl_capped(self):
        self.assertTrue(P.valid_code("123456")); [self.assertFalse(P.valid_code(x)) for x in ("12345", "1234567", "12345a", "", None, 123456)]
        self.assertEqual(P.clamp_ttl(9999), 300); self.assertEqual(P.clamp_ttl(-5), 0); self.assertEqual(P.clamp_ttl("x"), 0)
    def test_qr_text_format(self):
        self.assertEqual(P.qr_text("https://relay.example/", "cd-1", "123456"), "clouddesk://pair?r=https://relay.example&m=cd-1&c=123456")
    def test_svg_is_inline_svg_only(self):
        s = P.qr_svg(P.qr_text("https://relay.example", "cd-1", "123456")); self.assertTrue(s.startswith("<svg ")); self.assertNotIn("<script", s)
    def test_new_code_flow_uses_machine_secret_and_writes_state(self):
        l = self.link(); P.request("new"); c = FakeConn({"/machine/pair-code": {"code": "654321", "expires_in": 9999}}); l.pair_once(c)
        self.assertEqual(c.calls[0][1], "/machine/pair-code?id=" + l.id["machine_id"]); self.assertEqual(c.calls[0][2], "Bearer " + l.id["secret"])
        v = P.panel_view(); self.assertEqual(v["code"], "654321"); self.assertLessEqual(v["expires"] - time.time(), 301); self.assertIn("<svg", v["svg"])
        self.assertNotIn(l.id["secret"], json.dumps(v))
    def test_bad_code_from_relay_is_refused(self):
        l = self.link(); P.request("new"); l.pair_once(FakeConn({"/machine/pair-code": {"code": "12ab56", "expires_in": 300}}))
        v = P.panel_view(); self.assertIsNone(v.get("code")); self.assertTrue(v.get("error"))
    def test_not_paired_drops_requests_and_calls_nothing(self):
        l = self.link(paired=False); P.request("new"); P.request("revoke"); c = FakeConn({}); l.pair_once(c)
        self.assertEqual(c.calls, []); self.assertFalse((L.state_dir() / "pair-request").exists())
    def test_revoke_flow_and_relay_error(self):
        l = self.link(); P.request("revoke"); l.pair_once(FakeConn({"/machine/revoke-devices": {"ok": True, "revoked": 2}})); self.assertEqual(P.panel_view()["revoked"], 2)
        P.request("new"); l.pair_once(FakeConn({"/machine/pair-code": urllib.error.URLError("down")})); self.assertTrue(P.panel_view().get("error"))
    def test_only_two_ops(self):
        self.assertFalse(P.request("x"))
class HtmlTests(unittest.TestCase):
    def test_no_unicode_escape_outside_scripts(self):
        h = (Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk/index.html").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"\\u[0-9a-fA-F]{4}", re.sub(r"<script.*?</script>", "", h, flags=re.S)), [])
        for i in ('id="sm-usb"', 'id="sm-phone"', 'id="sm-portal"', "Espace USB"): self.assertIn(i, h)
