import json, os, sys, tempfile, unittest
from unittest import mock
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "config/includes.chroot/usr/local/lib/clouddesk"))
os.environ.setdefault("CLOUDDESK_STATE", tempfile.mkdtemp())
import clouddesk_operator as op, clouddesk_admin_tools as tools, clouddesk_admin_core as core
LSBLK = json.dumps({"blockdevices": [{"name": "sda", "size": 1, "model": "X", "type": "disk", "rota": True, "tran": "sata", "ro": False, "serial": "SECRET1", "children": [{"name": "sda1", "size": 1, "fstype": "ntfs", "ro": False, "mountpoint": None, "uuid": "U"}]}]})
LSPCI = "03:00.0 Network controller [0280]: Realtek RTL8821CE [10ec:c821]\n\tKernel modules: rtw_8821ce\n00:02.0 VGA compatible controller [0300]: Intel\n"
class Inv(unittest.TestCase):
    def inv(self):
        def sh(cmd, timeout=8):
            return {"lsblk": LSBLK, "lspci": LSPCI, "lsusb": "Bus 001 Device 002: ID 0bda:8152 Realtek USB Ethernet\nBus 001 Device 001: root hub\n"}.get(cmd[0], "")
        def rd(p, n=4096):
            p = str(p)
            if p.endswith("serial") or p.endswith("product_uuid"): return "LEAK"
            return {"/sys/class/dmi/id/sys_vendor": "ACME", "/sys/class/dmi/id/product_name": "OldBook 1"}.get(p, "")
        with mock.patch.object(op, "_sh", sh), mock.patch.object(op, "_read", rd):
            return json.loads(tools.device_inventory())
    def test_inventory_is_fixed_and_leaks_no_serials(self):
        j = self.inv(); raw = json.dumps(j)
        self.assertEqual(j["dmi"]["sys_vendor"], "ACME"); self.assertEqual(set(j["dmi"]), set(op.DMI_ALLOW))
        for bad in ("SECRET1", "LEAK", "uuid", "serial"): self.assertNotIn(bad, raw)
        self.assertEqual(j["disks"][0]["partitions"][0]["fstype"], "ntfs")
        self.assertEqual([d["bus"] for d in j["network_devices"]], ["pci", "usb"]); self.assertIsNone(j["network_devices"][0]["driver"])
    def test_real_run_is_json_under_cap(self):
        out = tools.device_inventory(); self.assertLessEqual(len(out), op.MAX_BYTES); self.assertIn("cpu", json.loads(out))
    def test_tools_registered_read_only_with_typed_args(self):
        self.assertIn("device_inventory", tools.TOOLS); self.assertIn("device_metrics", tools.TOOLS)
        import inspect; self.assertEqual(list(inspect.signature(tools.device_inventory).parameters), [])
        self.assertEqual({k: v.annotation for k, v in inspect.signature(tools.device_metrics).parameters.items()}, {"seconds": "int", "step": "int"})
        src = Path(op.__file__).read_text(); self.assertNotIn("shell=True", src); self.assertNotIn("os.system", src)
class Met(unittest.TestCase):
    def setUp(self): core.STOP.clear(); (core.STATE / "link-stop").unlink(missing_ok=True)
    def test_bounds_and_types(self):
        for a in ((0, 1), (31, 1), (5, 3), (5.0, 1), (True, 1), ("5", 1), (5, True)): self.assertTrue(op.device_metrics(*a).startswith("Error"), a)
    def test_series_shape_and_stop(self):
        with mock.patch.object(core.STOP, "wait", return_value=False):
            j = json.loads(op.device_metrics(4, 2))
        self.assertEqual(len(j["samples"]), 2); self.assertEqual(set(j["samples"][0]), {"cpu_percent", "mem_used_mb", "disk_kb_s", "hottest_c", "battery_percent"})
        with mock.patch.object(core.STOP, "wait", return_value=True): self.assertEqual(op.device_metrics(5, 1), "Error: stopped")
if __name__ == "__main__": unittest.main()
