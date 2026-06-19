"""
tools/sys_control.py
────────────────────
Local system control tools — file listing and application launching.

Safety note: open_app_tool requires user confirmation for any destructive
or sensitive actions. Extend the BLOCKED_APPS list as needed.
"""

from __future__ import annotations

import logging
import os
import platform
import subprocess
from pathlib import Path

from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# ── Safety blocklist ──────────────────────────────────────────────────────────
# Apps that require an extra confirmation step before launching.
_SENSITIVE_APPS: set[str] = {"cmd", "powershell", "regedit", "taskkill", "format"}


@tool
def list_files_tool(path: str = ".") -> str:
    """
    List the files and folders inside a directory on the local machine.

    Use this when the user asks what files are in a folder,
    wants to explore a directory, or needs to locate a file.

    Args:
        path: Absolute or relative directory path. Defaults to current directory.

    Returns:
        A formatted directory listing with file sizes.
    """
    try:
        target = Path(path).expanduser().resolve()
        if not target.exists():
            return f"Path does not exist: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"

        entries = sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        if not entries:
            return f"Directory is empty: {target}"

        lines = [f"📁 {target}\n"]
        for entry in entries:
            if entry.is_dir():
                lines.append(f"  📁 {entry.name}/")
            else:
                size = entry.stat().st_size
                size_str = (
                    f"{size / 1_048_576:.1f} MB" if size > 1_048_576
                    else f"{size / 1_024:.1f} KB" if size > 1_024
                    else f"{size} B"
                )
                lines.append(f"  📄 {entry.name}  ({size_str})")

        return "\n".join(lines)

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as exc:
        return f"Error listing files: {exc}"


@tool
def open_app_tool(app_name: str) -> str:
    """
    Launch a desktop application by name on the local machine.

    Use this when the user says 'open X', 'launch X', or 'start X'.

    Supported examples: notepad, chrome, spotify, code, explorer, calculator.

    Args:
        app_name: The name of the application to open (case-insensitive).

    Returns:
        Confirmation that the app was launched, or an error message.
    """
    name_lower = app_name.lower().strip()

    # Safety check
    if name_lower in _SENSITIVE_APPS:
        return (
            f"⚠️ '{app_name}' is in the sensitive apps list. "
            "Please run it manually for safety."
        )

    system = platform.system()

    # Windows app aliases
    _WIN_ALIASES: dict[str, str] = {
        "chrome": "chrome",
        "google chrome": "chrome",
        "notepad": "notepad",
        "calculator": "calc",
        "explorer": "explorer",
        "file explorer": "explorer",
        "spotify": "spotify",
        "vscode": "code",
        "vs code": "code",
        "visual studio code": "code",
        "word": "winword",
        "excel": "excel",
        "outlook": "outlook",
    }

    try:
        if system == "Windows":
            cmd = _WIN_ALIASES.get(name_lower, app_name)
            subprocess.Popen(
                cmd, shell=True,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
        elif system == "Darwin":  # macOS
            subprocess.Popen(["open", "-a", app_name])
        else:  # Linux
            subprocess.Popen([app_name])

        logger.info("[sys_control] Launched: %s", app_name)
        return f"✅ Launched **{app_name}** successfully."

    except FileNotFoundError:
        return f"❌ App not found: '{app_name}'. Make sure it's installed and in your PATH."
    except Exception as exc:
        return f"❌ Failed to launch '{app_name}': {exc}"
