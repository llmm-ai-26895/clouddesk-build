#!/usr/bin/python3
"""Optional stdio-only MCP tools. No HTTP listener, shell, or admin operations."""
from __future__ import annotations
import json
import os
import platform
import shutil
from pathlib import Path
from mcp.server import MCPServer
from clouddesk_workspace import WorkspaceError, list_workspace, read_workspace_file, write_workspace_file

mcp = MCPServer("CloudDesk local workspace")

def _device_status() -> dict[str, object]:
    mem_total=None
    meminfo=Path("/proc/meminfo")
    try:
        for line in meminfo.read_text(encoding="ascii").splitlines():
            if line.startswith("MemTotal:"):
                mem_total=int(line.split()[1])*1024
                break
    except (OSError,ValueError,IndexError):
        pass
    root=Path.home()/"CloudDeskWorkspace"
    try:
        free=shutil.disk_usage(root if root.exists() else Path.home()).free
    except OSError:
        free=None
    return {"os":platform.system(),"architecture":platform.machine(),"kernel":platform.release(),"cpu_count":os.cpu_count(),"memory_total_bytes":mem_total,"workspace_free_bytes":free}

@mcp.tool()
def device_status() -> str:
    """Read basic OS capacity data. Does not return the hostname or user name."""
    return json.dumps(_device_status(),ensure_ascii=False)

@mcp.tool()
def wifi_status() -> str:
    """Read Wi-Fi interface state and signal only; never returns SSID or BSSID."""
    try:
        from clouddesk_agent import get_wifi_status
        value=get_wifi_status()
    except Exception:
        value={"interfaces":[],"error":"Wi-Fi diagnostics unavailable"}
    return json.dumps(value,ensure_ascii=False)

@mcp.tool()
def workspace_list() -> str:
    """List ordinary files in ~/CloudDeskWorkspace; hidden files and symlinks are omitted."""
    try:
        return json.dumps(list_workspace(),ensure_ascii=False)
    except (WorkspaceError,OSError) as exc:
        return f"Error: {exc}"

@mcp.tool()
def workspace_read_file(path: str) -> str:
    """Read one UTF-8 text file from ~/CloudDeskWorkspace, up to 512 KiB."""
    try:
        return read_workspace_file(path)
    except (WorkspaceError,OSError) as exc:
        return f"Error: {exc}"

@mcp.tool()
def workspace_write_file(path: str, content: str) -> str:
    """Create or replace one UTF-8 text file under ~/CloudDeskWorkspace. Never executes it."""
    try:
        return write_workspace_file(path,content)
    except (WorkspaceError,OSError) as exc:
        return f"Error: {exc}"

if __name__ == "__main__":
    # Default transport is stdio, as documented by the official MCP Python SDK.
    # This is deliberately not an HTTP endpoint and cannot be reached by Pally cloud.
    mcp.run()
