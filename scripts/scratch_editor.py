"""Creates, starts and stops a throwaway editor for testing tools that change assets.

Every editor launch rewrites %LOCALAPPDATA%/UnrealEngine/<ver>/Saved/AutoLoadProject.txt and
moves its project to the top of the recent list in .../Saved/Config/WindowsEditor/
EditorSettings.ini. `start` backs both files up first; `stop` closes the scratch editor (only
it: the process is identified by PID and by its project) and restores both files.

    python scripts/scratch_editor.py create  --dir <scratch> [--engine-root <install>] [--plugins <folder> ...]
    python scripts/scratch_editor.py start   --dir <scratch> [--engine-root <install>]
    python scripts/scratch_editor.py stop    --dir <scratch>
    python scripts/scratch_editor.py restore --dir <scratch>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from ue_engine import UnrealEngine, add_engine_argument, read_json

REPO = Path(__file__).resolve().parents[1]
PROJECT_NAME = "McpTest"
PROJECT_DESCRIPTION = "ue-mcp scratch project"

ENGINE_INI = """[/Script/PythonScriptPlugin.PythonScriptPluginSettings]
bRemoteExecution=True
RemoteExecutionMulticastGroupEndpoint=239.0.0.1:6766
RemoteExecutionMulticastBindAddress=0.0.0.0
RemoteExecutionMulticastTtl=0
"""
EDITOR_USER_INI = """[/Script/UnrealEd.EditorPerformanceSettings]
bThrottleCPUWhenNotForeground=False
"""


def uproject(d: Path) -> Path:
    return d / f"{PROJECT_NAME}.uproject"


def create(d: Path, plugins: list[str], engine: UnrealEngine) -> None:
    if uproject(d).exists():
        check_project(d, engine)
    d.mkdir(parents=True, exist_ok=True)
    (d / "Config").mkdir(exist_ok=True)
    (d / "Content").mkdir(exist_ok=True)
    desc = {"FileVersion": 3, "EngineAssociation": engine.association, "Category": "", "Description": PROJECT_DESCRIPTION,
            "Plugins": [{"Name": "PythonScriptPlugin", "Enabled": True},
                        {"Name": "EditorScriptingUtilities", "Enabled": True}]}
    if plugins:
        desc["AdditionalPluginDirectories"] = [str(Path(p).resolve()) for p in plugins]
        for p in plugins:
            for up in Path(p).glob("*/*.uplugin"):
                desc["Plugins"].append({"Name": up.stem, "Enabled": True})
    uproject(d).write_text(json.dumps(desc, indent=1), encoding="utf-8")
    (d / "Config" / "DefaultEngine.ini").write_text(ENGINE_INI, encoding="utf-8")
    (d / "Config" / "DefaultEditorPerProjectUserSettings.ini").write_text(EDITOR_USER_INI, encoding="utf-8")
    print(f"created {uproject(d)}")


def backup_dir(d: Path) -> Path:
    return d / "_editor_settings_backup"


def preference_files(association: str) -> tuple[Path, Path]:
    if not re.fullmatch(r"\d+\.\d+", association):
        raise ValueError(f"Invalid Unreal editor preference version {association!r}.")
    saved = Path(os.environ["LOCALAPPDATA"]) / "UnrealEngine" / association / "Saved"
    return saved / "AutoLoadProject.txt", saved / "Config" / "WindowsEditor" / "EditorSettings.ini"


def backup_engine(directory: Path) -> str:
    marker = directory / "engine.txt"
    # The old scratch script used 5.6 preferences for all of its backups.
    return marker.read_text(encoding="utf-8").strip() if marker.is_file() else "5.6"


def backup(d: Path, engine: UnrealEngine) -> None:
    b = backup_dir(d)
    if b.exists():
        if backup_engine(b) != engine.association:
            raise ValueError(f"Restore the earlier preference backup in {b} before switching Unreal versions.")
        print(f"backup already exists in {b}; keeping it (restore first if it is stale)")
        return
    with tempfile.TemporaryDirectory(prefix=".editor-settings-", dir=d) as temporary:
        pending = Path(temporary).resolve()
        for f in preference_files(engine.association):
            if f.exists():
                shutil.copy2(f, pending / f.name)
        (pending / "engine.txt").write_text(engine.association, encoding="utf-8")
        pending.rename(b)
    print(f"backed up UE {engine.association} editor preferences to {b}")


def restore(d: Path) -> None:
    b = backup_dir(d)
    if not b.exists():
        print("nothing to restore")
        return
    if b.resolve().parent != d.resolve():
        raise ValueError(f"The settings backup is outside the scratch directory {d}.")
    association = backup_engine(b)
    for f in preference_files(association):
        src = b / f.name
        if src.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, f)
        elif (b / "engine.txt").is_file():
            f.unlink(missing_ok=True)
    shutil.rmtree(b)
    print(f"restored UE {association} editor preferences")


def check_project(d: Path, engine: UnrealEngine) -> None:
    desc = read_json(uproject(d))
    if desc.get("Description") != PROJECT_DESCRIPTION or desc.get("EngineAssociation") != engine.association:
        raise ValueError(f"{uproject(d)} is not a scratch project for Unreal {engine.association}.")


def start(d: Path, wait: float, engine: UnrealEngine) -> None:
    check_project(d, engine)
    if not engine.editor_exe.is_file():
        raise FileNotFoundError(engine.editor_exe)
    pid_file = d / "editor.pid"
    if pid_file.exists() and scratch_process_exists(d, int(pid_file.read_text())):
        print("scratch editor already running, pid", pid_file.read_text())
        return
    backup(d, engine)
    proc = subprocess.Popen([str(engine.editor_exe), str(uproject(d)), "-nosplash", "-unattended", "-nopause",
                             "-NoLiveCoding"], cwd=str(d))
    pid_file.write_text(str(proc.pid))
    print("started scratch editor, pid", proc.pid)
    sys.path.insert(0, str(REPO / "server"))
    from ue_mcp.editor import EditorLink

    link = EditorLink(d, discover_timeout=1.0)
    deadline = time.time() + wait
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit("the scratch editor exited during startup; see its Saved/Logs")
        if any(n.matches_project(d) for n in link.discover(1.0)):
            print(f"scratch editor answers remote execution after {wait - (deadline - time.time()):.0f} s")
            return
        time.sleep(2)
    raise SystemExit("scratch editor did not answer remote execution in time")


def scratch_process_exists(d: Path, pid: int) -> bool:
    sys.path.insert(0, str(REPO / "server"))
    from ue_mcp.editor_launch import _windows_argv

    query = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
        f"$process = Get-CimInstance Win32_Process -Filter 'ProcessId = {pid}' -ErrorAction Stop\n"
        "if ($process) { $process | Select-Object Name, CommandLine | ConvertTo-Json -Compress }\n"
    )
    response = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query],
                              capture_output=True, encoding="utf-8", check=True, timeout=10,
                              creationflags=subprocess.CREATE_NO_WINDOW)
    if not response.stdout.strip():
        return False
    process = json.loads(response.stdout)
    args = _windows_argv(process.get("CommandLine") or "")
    if process["Name"].casefold() != "unrealeditor.exe" or uproject(d).resolve() not in map(Path, args[1:]):
        raise ValueError(f"PID {pid} does not belong to the scratch editor for {uproject(d)}.")
    return True


def stop_scratch_process(d: Path, pid: int) -> None:
    import _winapi

    try:
        process = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
    except OSError as exc:
        if exc.winerror == 87:  # ERROR_INVALID_PARAMETER when the PID has already exited.
            return
        raise
    try:
        if _winapi.WaitForSingleObject(process, 0) == _winapi.WAIT_OBJECT_0:
            return
        try:
            owned = scratch_process_exists(d, pid)
        except ValueError:
            if _winapi.WaitForSingleObject(process, 1000) == _winapi.WAIT_OBJECT_0:
                return
            raise
        if owned:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        if _winapi.WaitForSingleObject(process, 30_000) != _winapi.WAIT_OBJECT_0:
            raise ValueError(f"The scratch editor for {uproject(d)} is still running.")
    finally:
        _winapi.CloseHandle(process)


def stop(d: Path) -> None:
    pid_file = d / "editor.pid"
    if pid_file.exists():
        pid = int(pid_file.read_text())
        stop_scratch_process(d, pid)
        pid_file.unlink()
        print("stopped scratch editor", pid)
    restore(d)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["create", "start", "stop", "restore"])
    p.add_argument("--dir", required=True, type=Path)
    p.add_argument("--plugins", action="append", default=[])
    p.add_argument("--wait", type=float, default=600)
    add_engine_argument(p)
    a = p.parse_args()
    d = a.dir.resolve()
    try:
        if a.command == "stop":
            stop(d)
        elif a.command == "restore":
            restore(d)
        else:
            engine = UnrealEngine.read(a.engine_root)
            if a.command == "create":
                create(d, a.plugins, engine)
            else:
                start(d, a.wait, engine)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
        p.exit(1, f"{exc}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
