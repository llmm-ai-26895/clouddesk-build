#!/usr/bin/python3
"""Restricted text workspace helpers for CloudDesk's optional local MCP tools."""
from __future__ import annotations
import os
import tempfile
from pathlib import Path
from typing import Iterable

MAX_TEXT_BYTES = 512 * 1024
MAX_LIST_ENTRIES = 300
EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "vendor"}

class WorkspaceError(ValueError):
    """A workspace operation violated the fixed local boundary."""

def ensure_workspace_root(root: Path | str | None = None) -> Path:
    base = Path(root) if root is not None else Path.home() / "CloudDeskWorkspace"
    if base.is_symlink():
        raise WorkspaceError("Workspace root must not be a symlink")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    if base.is_symlink() or not base.is_dir():
        raise WorkspaceError("Workspace root is not a regular directory")
    return base.resolve(strict=True)

def _parts(relative: str) -> tuple[str, ...]:
    if not isinstance(relative, str) or not relative or len(relative) > 240:
        raise WorkspaceError("Use a short relative path inside CloudDeskWorkspace")
    if "\x00" in relative or "\\" in relative or relative.startswith("/"):
        raise WorkspaceError("Use a relative path inside CloudDeskWorkspace")
    parts=tuple(relative.split("/"))
    if any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise WorkspaceError("Hidden files and path traversal are not allowed")
    if any(len(p)>120 for p in parts):
        raise WorkspaceError("Path component is too long")
    return parts

def safe_workspace_path(relative: str, root: Path | str | None = None) -> Path:
    base=ensure_workspace_root(root)
    parts=_parts(relative)
    candidate=base
    for part in parts:
        candidate=candidate/part
        if candidate.is_symlink():
            raise WorkspaceError("Symbolic links are not allowed in the workspace")
    if not candidate.resolve(strict=False).is_relative_to(base):
        raise WorkspaceError("Path escapes CloudDeskWorkspace")
    return candidate

def list_workspace(root: Path | str | None = None) -> list[dict[str, str]]:
    base=ensure_workspace_root(root)
    result=[]
    for current, dirs, names in os.walk(base, followlinks=False):
        current_path=Path(current)
        dirs[:]=sorted(d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith(".") and not (current_path/d).is_symlink())
        depth=len(current_path.relative_to(base).parts)
        if depth >= 4:
            dirs[:]=[]
        for name in sorted(dirs)+sorted(names):
            path=current_path/name
            if name.startswith(".") or path.is_symlink():
                continue
            rel=path.relative_to(base).as_posix()
            result.append({"path":rel,"type":"directory" if path.is_dir() else "file"})
            if len(result)>=MAX_LIST_ENTRIES:
                return result
    return result

def read_workspace_file(relative: str, root: Path | str | None = None) -> str:
    path=safe_workspace_path(relative,root)
    if not path.exists() or not path.is_file() or path.is_symlink():
        raise WorkspaceError("File not found in CloudDeskWorkspace")
    st=path.stat()
    if st.st_nlink != 1:
        raise WorkspaceError("Files with multiple hard links are not readable")
    if st.st_size>MAX_TEXT_BYTES:
        raise WorkspaceError("File exceeds the 512 KiB text limit")
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        raise WorkspaceError("Only UTF-8 text files can be read") from exc

def write_workspace_file(relative: str, content: str, root: Path | str | None = None) -> str:
    if not isinstance(content,str):
        raise WorkspaceError("Content must be UTF-8 text")
    data=content.encode("utf-8")
    if len(data)>MAX_TEXT_BYTES:
        raise WorkspaceError("Content exceeds the 512 KiB text limit")
    path=safe_workspace_path(relative,root)
    parent=path.parent
    parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    # Re-check each path component after creating directories.
    safe_workspace_path(relative,root)
    if path.exists() and (not path.is_file() or path.is_symlink()):
        raise WorkspaceError("Target must be a regular file")
    tmp_name=None
    try:
        with tempfile.NamedTemporaryFile(mode="wb",dir=parent,prefix=".clouddesk-tmp-",delete=False) as tmp:
            tmp_name=tmp.name
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_name,0o600)
        os.replace(tmp_name,path)
    finally:
        if tmp_name and os.path.exists(tmp_name):
            os.unlink(tmp_name)
    return f"Saved {relative} ({len(data)} bytes). No program was executed."
