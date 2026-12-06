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

def apt_install(packages: list[str], confirmation_id: str = "") -> str:
    """Install Debian packages. First call returns a preview + confirmation_id; repeat with it to execute."""
    try: names = core.validate_packages(packages)
    except ValueError as exc: return f"Error: {exc}"
    args = {"packages": names}
    if not confirmation_id: return json.dumps(CONF.request("apt_install", args, "Install: " + ", ".join(names)))
    if not CONF.consume(confirmation_id, "apt_install", args): return "Error: confirmation invalid or expired"
    new = [n for n in names if run(["dpkg-query", "-W", n], 20).get("exit") != 0]
    res = run(["sudo", "-n", "apt-get", "install", "-y", "--no-install-recommends", *names], 900)
    if res.get("exit") == 0: core.package_journal_add({"new": new})
    return json.dumps(res)

def apt_upgrade(confirmation_id: str = "") -> str:
    """apt-get update + upgrade. Needs confirmation. Not auto-reversible; take a snapshot first if on Btrfs."""
    if not confirmation_id: return json.dumps(CONF.request("apt_upgrade", {}, "Full system upgrade (not auto-reversible)"))
    if not CONF.consume(confirmation_id, "apt_upgrade", {}): return "Error: confirmation invalid or expired"
    return json.dumps({"update": run(["sudo", "-n", "apt-get", "update"], 300), "upgrade": run(["sudo", "-n", "apt-get", "upgrade", "-y"], 1800)})

def rollback_last_package_change() -> str:
    """Remove the packages the most recent apt_install newly added."""
    last = core.package_journal_pop()
    if not last: return "Nothing to roll back."
    if not last["new"]: return "Last install added no new packages."
    return json.dumps(run(["sudo", "-n", "apt-get", "remove", "-y", *core.validate_packages(last["new"])], 600))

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

TOOLS = {f.__name__: f for f in (system_status, network_status, service_status, apt_install, apt_upgrade,
         rollback_last_package_change, network_change, network_confirm_health, read_audit_log,
         workspace_list, workspace_read_file, workspace_write_file)}
