#!/usr/bin/python3
"""Device inventory and live metrics for the team (read-only, no arguments that name a host, path or command).
Everything comes from /proc, /sys and a fixed list of read-only commands. DMI uses an allowlist (no serial numbers, no UUID)."""
from __future__ import annotations
import json, os, re, subprocess, time
from pathlib import Path
import clouddesk_admin_core as core

MAX_BYTES = 32 * 1024
DMI_ALLOW = ("sys_vendor", "product_name", "product_version", "bios_vendor", "bios_version", "bios_date", "chassis_type")
CPU_FLAGS = ("lm", "vmx", "svm", "avx", "avx2", "sse4_2", "aes")
NET_CLASS = re.compile(r"network|ethernet|wireless|802\.11|\[02\d\d\]", re.I)

def _read(path, n=4096) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as f: return f.read(n).strip()
    except OSError: return ""

def _sh(cmd, timeout=8) -> str:
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False).stdout
    except (OSError, subprocess.SubprocessError): return ""

def _meminfo() -> dict:
    out = {}
    for ln in _read("/proc/meminfo", 8192).splitlines():
        k, _, v = ln.partition(":")
        try: out[k] = int(v.split()[0]) // 1024
        except (ValueError, IndexError): pass
    return out

def _cpu() -> dict:
    model, flags, cores = "", set(), 0
    for ln in _read("/proc/cpuinfo", 200000).splitlines():
        if ln.startswith("model name") and not model: model = ln.split(":", 1)[1].strip()[:80]
        if ln.startswith("flags") and not flags: flags = set(ln.split(":", 1)[1].split())
        if ln.startswith("processor"): cores += 1
    return {"model": model, "threads": cores or (os.cpu_count() or 0), "flags": [f for f in CPU_FLAGS if f in flags]}

def _temps() -> list:
    out = []
    for base in sorted(Path("/sys/class/hwmon").glob("hwmon*"))[:10] if Path("/sys/class/hwmon").is_dir() else []:
        name = _read(base / "name", 40)
        for t in sorted(base.glob("temp*_input"))[:6]:
            v = _read(t, 20)
            if v.lstrip("-").isdigit(): out.append({"sensor": name, "label": t.name[:-6], "c": round(int(v) / 1000, 1)})
    return out[:20]

def _battery() -> list:
    out = []
    root = Path("/sys/class/power_supply")
    for d in sorted(root.glob("*"))[:6] if root.is_dir() else []:
        if _read(d / "type", 20) != "Battery": continue
        cap = _read(d / "capacity", 10)
        out.append({"name": d.name, "percent": int(cap) if cap.isdigit() else None, "status": _read(d / "status", 20)})
    return out

def _disks() -> list:
    try: j = json.loads(_sh(["lsblk", "-J", "-b", "-o", "NAME,SIZE,MODEL,FSTYPE,RO,MOUNTPOINT,TYPE,ROTA,TRAN"]) or "{}")
    except ValueError: return []
    out = []
    for d in j.get("blockdevices", [])[:24]:
        out.append({k: d.get(k) for k in ("name", "size", "model", "type", "rota", "tran", "ro")} | {"partitions": [{k: p.get(k) for k in ("name", "size", "fstype", "ro", "mountpoint")} for p in (d.get("children") or [])[:16]]})
    return out

def _net_devices() -> list:
    o = _sh(["lspci", "-nnk"]); out = []
    for b in [b for b in re.split(r"\n(?=\S)", o) if b.strip()]:
        ls = [x.strip() for x in b.splitlines() if x.strip()]
        if NET_CLASS.search(ls[0]):
            drv = next((x.split(":", 1)[1].strip() for x in ls if x.startswith("Kernel driver in use")), None)
            out.append({"bus": "pci", "device": ls[0][:140], "driver": drv})
    for l in _sh(["lsusb"]).splitlines():
        if "root hub" not in l and re.search(r"ethernet|network|wireless|wlan|802\.11|wi-?fi|lan", l, re.I): out.append({"bus": "usb", "device": l[:140]})
    return out[:20]

def device_inventory() -> str:
    """Fixed read-only inventory of this computer: model, CPU, memory, disks, network devices and drivers, sensors, battery, load, addresses."""
    mi = _meminfo()
    data = {
        "dmi": {k: _read("/sys/class/dmi/id/" + k, 80) for k in DMI_ALLOW},
        "boot": "uefi" if os.path.isdir("/sys/firmware/efi") else "bios",
        "kernel": _sh(["uname", "-r"]).strip(),
        "cpu": _cpu(),
        "memory_mb": {"total": mi.get("MemTotal"), "available": mi.get("MemAvailable"), "swap_total": mi.get("SwapTotal"), "swap_free": mi.get("SwapFree"), "zram": os.path.exists("/sys/block/zram0")},
        "disks": _disks(),
        "network_devices": _net_devices(),
        "rfkill": _sh(["rfkill", "list"])[:600].strip(),
        "interfaces": _sh(["ip", "-br", "address"])[:1500].strip(),
        "default_route": _sh(["ip", "route", "show", "default"])[:300].strip(),
        "dns": [l.split()[1] for l in _read("/etc/resolv.conf").splitlines() if l.startswith("nameserver") and len(l.split()) > 1][:3],
        "wifi": _sh(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"])[:600].strip(),
        "temps_c": _temps(), "battery": _battery(),
        "uptime_s": int(float((_read("/proc/uptime", 60).split() or ["0"])[0])), "load": (_read("/proc/loadavg", 60).split() or [""])[:3],
    }
    out = json.dumps(data, ensure_ascii=False)
    return out if len(out) <= MAX_BYTES else json.dumps({"error": "inventory too large", "truncated": out[:MAX_BYTES - 64]})

def _cpu_times():
    f = _read("/proc/stat", 2048).splitlines()[:1]
    p = [int(x) for x in f[0].split()[1:8]] if f and f[0].startswith("cpu ") else [0] * 7
    return sum(p), p[3] + p[4]

def _disk_sectors() -> int:
    tot = 0
    for ln in _read("/proc/diskstats", 65536).splitlines():
        f = ln.split()
        if len(f) > 9 and re.fullmatch(r"(sd[a-z]+|vd[a-z]+|nvme\d+n\d+|mmcblk\d+|hd[a-z]+)", f[2]):
            try: tot += int(f[5]) + int(f[9])
            except ValueError: pass
    return tot

def device_metrics(seconds: int = 5, step: int = 1) -> str:
    """Short live series (1 to 30 s, step 1, 2 or 5 s): CPU %, memory used, disk throughput, hottest sensor, battery. Taken only when asked."""
    if isinstance(seconds, bool) or isinstance(step, bool) or not isinstance(seconds, int) or not isinstance(step, int): return "Error: seconds and step must be whole numbers"
    if not 1 <= seconds <= 30 or step not in (1, 2, 5): return "Error: seconds must be 1 to 30 and step 1, 2 or 5"
    out = []; t0, i0 = _cpu_times(); d0 = _disk_sectors(); n = max(1, seconds // step)
    for _ in range(n):
        if core.STOP.wait(step) or core.stop_requested(): return "Error: stopped"
        t1, i1 = _cpu_times(); d1 = _disk_sectors(); mi = _meminfo(); temps = _temps(); bat = _battery()
        dt = max(1, t1 - t0)
        out.append({"cpu_percent": round(100 * (1 - (i1 - i0) / dt), 1), "mem_used_mb": (mi.get("MemTotal", 0) - mi.get("MemAvailable", 0)),
                    "disk_kb_s": round((d1 - d0) * 512 / 1024 / step), "hottest_c": max([t["c"] for t in temps], default=None), "battery_percent": bat[0]["percent"] if bat else None})
        t0, i0, d0 = t1, i1, d1
    return json.dumps({"step_s": step, "samples": out})
