#!/usr/bin/python3
"""Scoped admin tools as plain functions (stdlib only). Used by the MCP server and by the link service."""
from __future__ import annotations
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import clouddesk_admin_core as core
from clouddesk_admin_core import run
from clouddesk_workspace import WorkspaceError, list_workspace, read_workspace_file, write_workspace_file
import os
CONF = core.Confirmations(); REVERT = core.AutoRevert()
REVERT_SECONDS = int(os.environ.get("CLOUDDESK_REVERT_SECONDS", "90"))

def system_status() -> str:
    """Kernel, uptime, memory, disk. Read only and fast (no apt: use apt_upgrade's preview for updates)."""
    up = run(["uptime", "-p"], 10); df = run(["df", "-h", "/"], 10); un = run(["uname", "-r"], 5)
    mem = ""
    try:
        m = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo") if l.split()[1:2] and l.split()[1].isdigit()}
        mem = f"{(m.get('MemTotal', 0) - m.get('MemAvailable', 0)) // 1024} MB used of {m.get('MemTotal', 0) // 1024} MB"
    except (OSError, ValueError, IndexError): pass
    return json.dumps({"kernel": un.get("stdout", "").strip(), "uptime": up.get("stdout", "").strip(), "memory": mem, "disk": df.get("stdout", "")})

def network_status() -> str:
    """Interfaces and NetworkManager connections (no Wi-Fi passwords). Read only."""
    return json.dumps({"ip": run(["ip", "-brief", "address"], 10).get("stdout", ""),
                       "nm": run(["nmcli", "-t", "-f", "NAME,TYPE,DEVICE,STATE", "connection", "show"], 10).get("stdout", "")})

def service_status(name: str) -> str:
    """systemctl is-active for one allowlisted service."""
    if name not in core.SERVICES: return f"Error: service not allowed (allowed: {sorted(core.SERVICES)})"
    return json.dumps(run(["systemctl", "is-active", name], 10))

def _free_mb(path="/") -> int:
    import shutil
    try: return shutil.disk_usage(path).free // 1048576
    except OSError: return 0

def _apt_update_once() -> None:
    """A live image has no package lists: refresh them once per boot before the first install."""
    marker = Path("/tmp") / ("clouddesk-apt-updated-" + (Path("/proc/sys/kernel/random/boot_id").read_text().strip() if os.path.exists("/proc/sys/kernel/random/boot_id") else "x"))
    if marker.exists(): return
    if run(["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "update"], 300).get("exit") == 0:
        try: marker.touch()
        except OSError: pass

def apt_install(packages: list[str], confirmation_id: str = "") -> str:
    """Install Debian packages from the image's fixed Debian archive. First call returns a preview + confirmation_id; repeat with it to execute (the link auto-repeats it while the local Autonomie switch is on)."""
    try: names = core.validate_packages(packages)
    except ValueError as exc: return f"Error: {exc}"
    bad = core.denied_packages(names)
    if bad: core.activity_add("apt_install", "refused (protected): " + ", ".join(bad), False); return "Error: protected packages cannot be installed this way: " + ", ".join(bad)
    args = {"packages": names}
    if not confirmation_id: return json.dumps(CONF.request("apt_install", args, "Install: " + ", ".join(names)))
    if not CONF.consume(confirmation_id, "apt_install", args): return "Error: confirmation invalid or expired"
    _apt_update_once()
    sim = run(["sudo", "-n", "apt-get", "-s", "install", "--no-install-recommends", *names], 120)
    plan = core.parse_apt_sim(sim.get("stdout", ""))
    why = ""
    if sim.get("exit") != 0: why = "apt cannot resolve these packages: " + (sim.get("stderr", "").strip().splitlines() or ["unknown error"])[-1][:160]
    elif plan["remv"]: why = "would remove installed packages: " + ", ".join(plan["remv"][:5])
    elif core.denied_packages(plan["inst"]): why = "would also change protected packages: " + ", ".join(core.denied_packages(plan["inst"])[:5])
    elif plan["mb"] > core.MAX_INSTALL_MB: why = f"too large ({plan['mb']:.0f} MB, limit {core.MAX_INSTALL_MB} MB)"
    elif _free_mb("/") < plan["mb"] + core.MIN_FREE_MB: why = f"not enough free space/RAM ({_free_mb('/')} MB free, needs {plan['mb']:.0f} MB + {core.MIN_FREE_MB} MB); persistence or more RAM is needed"
    if why: core.activity_add("apt_install", ", ".join(names) + ": " + why, False); return "Error: " + why
    new = [n for n in names if run(["dpkg-query", "-W", n], 20).get("exit") != 0]
    res = run(["sudo", "-n", "env", "DEBIAN_FRONTEND=noninteractive", "apt-get", "install", "-y", "--no-install-recommends", *names], 900)
    ok = res.get("exit") == 0
    if ok: core.package_journal_add({"new": new})
    core.activity_add("apt_install", ", ".join(names) + (": installed" if ok else ": failed (exit %s)" % res.get("exit")), ok)
    return json.dumps(res)

VENV = Path.home() / "CloudDeskWorkspace" / ".venv"

def pip_install(packages: list[str], confirmation_id: str = "") -> str:
    """Install Python wheels from pypi.org into ~/CloudDeskWorkspace/.venv (no root, wheels only: no build scripts run). Same two-step confirmation."""
    try: names = core.validate_pip(packages)
    except ValueError as exc: return f"Error: {exc}"
    args = {"packages": names}
    if not confirmation_id: return json.dumps(CONF.request("pip_install", args, "Python packages (wheels only, ~/CloudDeskWorkspace/.venv): " + ", ".join(names)))
    if not CONF.consume(confirmation_id, "pip_install", args): return "Error: confirmation invalid or expired"
    if _free_mb(str(Path.home())) < core.MIN_FREE_MB:
        core.activity_add("pip_install", ", ".join(names) + ": not enough free space", False); return "Error: not enough free space/RAM for Python packages"
    VENV.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not (VENV / "bin" / "pip").exists():
        v = run(["python3", "-m", "venv", str(VENV)], 120)
        if v.get("exit") != 0:
            core.activity_add("pip_install", "could not create the Python environment", False); return json.dumps(v)
    res = run([str(VENV / "bin" / "pip"), "install", "--no-input", "--disable-pip-version-check", "--only-binary", ":all:", "--index-url", "https://pypi.org/simple", *names], 900)
    ok = res.get("exit") == 0
    if ok: core.package_journal_add({"pip": names})
    core.activity_add("pip_install", ", ".join(names) + (": installed" if ok else ": failed (exit %s)" % res.get("exit")), ok)
    return json.dumps(res)

def apt_upgrade(confirmation_id: str = "") -> str:
    """apt-get update + upgrade. Needs confirmation. Not auto-reversible; take a snapshot first if on Btrfs."""
    if not confirmation_id: return json.dumps(CONF.request("apt_upgrade", {}, "Full system upgrade (not auto-reversible)"))
    if not CONF.consume(confirmation_id, "apt_upgrade", {}): return "Error: confirmation invalid or expired"
    return json.dumps({"update": run(["sudo", "-n", "apt-get", "update"], 300), "upgrade": run(["sudo", "-n", "apt-get", "upgrade", "-y"], 1800)})

def rollback_last_package_change() -> str:
    """Undo the most recent install (apt packages it newly added, or the Python packages it added)."""
    last = core.package_journal_pop()
    if not last: return "Nothing to roll back."
    if last.get("pip"):
        names = core.validate_pip(last["pip"]); names = [n.split("==")[0] for n in names]
        res = run([str(VENV / "bin" / "pip"), "uninstall", "-y", *names], 300)
        core.activity_add("rollback", "removed Python packages: " + ", ".join(names), res.get("exit") == 0); return json.dumps(res)
    if not last.get("new"): return "Last install added no new packages."
    names = core.validate_packages(last["new"])
    res = run(["sudo", "-n", "apt-get", "remove", "-y", *names], 600)
    core.activity_add("rollback", "removed: " + ", ".join(names), res.get("exit") == 0)
    return json.dumps(res)

def network_change(connection: str, action: str, confirmation_id: str = "") -> str:
    """Bring a NetworkManager connection up/down. Needs confirmation; reverts itself after 90 s unless network_confirm_health is called."""
    if action not in core.NETWORK_ACTIONS or not core.CONN_RE.fullmatch(connection): return "Error: invalid connection or action"
    args = {"connection": connection, "action": action}
    if not confirmation_id: return json.dumps(CONF.request("network_change", args, f"nmcli connection {action} '{connection}' (auto-revert in {REVERT_SECONDS}s)"))
    if not CONF.consume(confirmation_id, "network_change", args): return "Error: confirmation invalid or expired"
    undo = "down" if action == "up" else "up"
    REVERT.arm(REVERT_SECONDS, lambda: run(["nmcli", "connection", undo, connection], 60))
    return json.dumps(run(["nmcli", "connection", action, connection], 60))

def network_confirm_health() -> str:
    """Call after a network change if you can still reach the machine: cancels the pending auto-revert."""
    return "revert cancelled" if REVERT.confirm_health() else "no pending revert (already fired or none armed)"

def read_audit_log(lines: int = 50) -> str:
    """Last N audit-log lines."""
    f = core.STATE / "admin-audit.log"
    return "".join(f.read_text(encoding="utf-8").splitlines(True)[-min(max(lines, 1), 500):]) if f.exists() else ""

def workspace_list() -> str:
    """List files in ~/CloudDeskWorkspace."""
    return json.dumps(list_workspace())

def workspace_read_file(path: str) -> str:
    """Read a UTF-8 text file from ~/CloudDeskWorkspace."""
    try: return read_workspace_file(path)
    except (WorkspaceError, OSError) as exc: return f"Error: {exc}"

def workspace_write_file(path: str, content: str) -> str:
    """Write a UTF-8 text file under ~/CloudDeskWorkspace."""
    try: return write_workspace_file(path, content)
    except (WorkspaceError, OSError) as exc: return f"Error: {exc}"

import clouddesk_operator as _op
device_inventory, device_metrics = _op.device_inventory, _op.device_metrics
import clouddesk_devices as _dv
device_list, device_info = _dv.device_list, _dv.device_info
import clouddesk_net as _nt
net_health, net_outages, net_flows = _nt.net_health, _nt.net_outages, _nt.net_flows
import clouddesk_lan as _ln
lan_device_list, lan_device_info = _ln.lan_device_list, _ln.lan_device_info
import clouddesk_preview as _pv
preview_status = _pv.preview_status
import clouddesk_person as _pn
ask_person, person_step_status = _pn.ask_person, _pn.person_step_status
TOOLS = {f.__name__: f for f in (system_status, device_inventory, device_metrics, device_list, device_info, net_health, net_outages, net_flows, lan_device_list, lan_device_info, preview_status, ask_person, person_step_status, network_status, service_status, apt_install, apt_upgrade,
         rollback_last_package_change, pip_install, network_change, network_confirm_health, read_audit_log,
         workspace_list, workspace_read_file, workspace_write_file)}
# Remote-reachable set (link and MCP). apt_upgrade stays local-only: a system upgrade is approved by a person pressing "Mettre à jour" on the computer, never by the remote caller.
import clouddesk_control as _ct
TOOLS.update(_ct.TOOLS)   # full-control tools: each needs the local Autonomie switch (see clouddesk_control.py)
LOCAL_ONLY = frozenset({"apt_upgrade"})
