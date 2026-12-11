"""Locate a Windows editor process and start the configured Unreal project."""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

DEFAULT_STARTUP_TIMEOUT = 180.0


def _positive_seconds(text: str) -> float:
    seconds = float(text)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("startup timeout must be a positive, finite number")
    return seconds


def add_launch_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--editor-exe", default=os.environ.get("UE_MCP_EDITOR_EXE"),
                        help="path to UnrealEditor.exe (or set UE_MCP_EDITOR_EXE)")
    parser.add_argument("--auto-start", action="store_true",
                        help="open the configured project when an editor tool needs it")
    parser.add_argument("--startup-timeout", type=_positive_seconds, default=DEFAULT_STARTUP_TIMEOUT,
                        help="seconds to wait for editor startup (default: %(default)s)")


def find_project_file(project_dir: Path) -> Path:
    candidates = sorted(project_dir.glob("*.uproject"))
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        raise ValueError(f"More than one .uproject file in {project_dir}. Pass the exact file to --project.")
    raise FileNotFoundError(f"no .uproject file found in {project_dir}")


def launch_editor(editor_exe: Path | None, project_file: Path) -> subprocess.Popen:
    if editor_exe is None:
        raise ValueError("set --editor-exe or UE_MCP_EDITOR_EXE to the path to UnrealEditor.exe")
    if not editor_exe.is_file():
        raise FileNotFoundError(f"Unreal Editor executable not found: {editor_exe}")
    if not project_file.is_file():
        raise FileNotFoundError(f"project file not found: {project_file}")
    return subprocess.Popen([str(editor_exe), str(project_file)], cwd=project_file.parent,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)


def running_editor_pid(project_file: Path) -> int | None:
    """Include an editor still starting or one launched without an explicit project path."""
    if sys.platform != "win32":
        raise OSError("editor startup requires Windows")
    # The project may be absent from discovery while it loads, or while a modal dialog is open.
    command = """\
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$editors = @(Get-CimInstance Win32_Process -Filter "Name LIKE 'UnrealEditor%.exe'" |
    Where-Object { $_.Name -notlike '*-Cmd.exe' } | Select-Object ProcessId, CommandLine)
ConvertTo-Json -Compress -InputObject $editors
"""
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                capture_output=True, encoding="utf-8", check=True, timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        editors = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise OSError("could not check for an existing Unreal Editor process") from e

    target = project_file.resolve()
    for editor in editors:
        args = _windows_argv(editor.get("CommandLine") or "")[1:]
        flags = [arg.casefold() for arg in args]
        if "-game" in flags or "-server" in flags or any(arg.startswith("-run=") for arg in flags):
            continue
        paths = [Path(arg.split("=", 1)[1] if arg.casefold().startswith("-project=") else arg) for arg in args]
        project = next((path for path in paths if path.suffix.casefold() == ".uproject"), None)
        if project is None or not project.is_absolute() or project.resolve() == target:
            return editor["ProcessId"]
    return None


def _windows_argv(command_line: str) -> list[str]:
    if not command_line:
        return []
    import ctypes
    from ctypes import wintypes

    split = ctypes.WinDLL("shell32", use_last_error=True).CommandLineToArgvW
    split.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    split.restype = ctypes.POINTER(wintypes.LPWSTR)
    release = ctypes.WinDLL("kernel32").LocalFree
    release.argtypes = [ctypes.c_void_p]
    release.restype = ctypes.c_void_p
    size = ctypes.c_int()
    arguments = split(command_line, ctypes.byref(size))
    if not arguments:
        raise OSError(ctypes.get_last_error(), "CommandLineToArgvW failed")
    try:
        return arguments[:size.value]
    finally:
        release(arguments)
