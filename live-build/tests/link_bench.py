"""Manual bench (not part of the unit suite): the real Link against the mock relay over local HTTP.
Prints p50/p95 command round trip and the time to deliver after a dropped poll. Sandbox numbers only: no real network, no real worker.
Run: python3 tests/link_bench.py [N]"""
import os, sys, tempfile, time, threading, statistics
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("CLOUDDESK_STATE", tempfile.mkdtemp())
import test_link_reliability as R, clouddesk_link as L, clouddesk_admin_tools as tools
from unittest import mock

def main(n=100):
    t = R.T("test_backoff_caps_at_15_s_once_the_relay_has_answered"); t.setUp()
    with mock.patch.dict(tools.TOOLS, {"system_status": lambda: "ok"}):
        t.start(); mid = t.pair(); lat = []
        t.send(mid, "warm"); t.wait_result("warm")
        for i in range(n):
            a = time.time(); t.send(mid, f"b{i}"); t.wait_result(f"b{i}"); lat.append(time.time() - a)
        lat.sort(); print(f"round trip over {n}: p50 {lat[n // 2] * 1000:.0f} ms, p95 {lat[int(n * .95)] * 1000:.0f} ms, max {lat[-1] * 1000:.0f} ms")
        rec = []
        for i in range(10):
            t.rel.post("/owner/fault", {"drop_poll": 1}); a = time.time(); t.send(mid, f"d{i}"); t.wait_result(f"d{i}", 30); rec.append(time.time() - a)
        print(f"after a dropped poll: median {statistics.median(rec):.2f} s, worst {max(rec):.2f} s (backoff stubbed to 50 ms in this bench: real first retry is about 2 s)")
    t.tearDown()
if __name__ == "__main__": main(int(sys.argv[1]) if len(sys.argv) > 1 else 100)
