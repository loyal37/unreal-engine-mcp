"""Builds the UEMcpTools editor plugin and installs it into a project.

    python scripts/editor_plugin.py build   [--host D:\\_mcpb]
    python scripts/editor_plugin.py install --project D:\\ueproject\\HT [--host D:\\_mcpb]
    python scripts/editor_plugin.py clean   [--host D:\\_mcpb]

build: copies editor_plugin/UEMcpTools into a content-only host project in a short path and runs a
plugin-scoped Build.bat with -NoEngineChanges (nothing in the engine is rebuilt or written).
install: copies the descriptor (as an installed binary plugin) and Binaries/Win64 into
<project>/Plugins/UEMcpTools. Refuses while any Unreal Editor runs; a previous install is backed up
to <project>/Saved/Backups/UEMcpTools-<date>-<time> first. No source is installed, so the editor
never offers to rebuild it.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "editor_plugin" / "UEMcpTools"
ENGINE = Path(os.environ.get("UE_ROOT", r"D:\ue\UE_5.6"))
BUILD_BAT = ENGINE / "Engine" / "Build" / "BatchFiles" / "Build.bat"
NAME = "UEMcpTools"
BINARIES = ("UnrealEditor-UEMcpTools.dll", "UnrealEditor-UEMcpTools.pdb", "UnrealEditor.modules")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest().upper()


def build(host: Path) -> None:
    project = host / "Host"
    plugin = project / "Plugins" / NAME
    if plugin.exists():
        shutil.rmtree(plugin)
    (project / "Plugins").mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE, plugin)
    (project / "Host.uproject").write_text(json.dumps({
        "FileVersion": 3, "EngineAssociation": "5.6", "Category": "", "Description": f"build host for {NAME}",
        "Plugins": [{"Name": NAME, "Enabled": True}]}, indent=1), encoding="utf-8")
    log = host / "build.log"
    cmd = [str(BUILD_BAT), "UnrealEditor", "Win64", "Development", f"-Project={project / 'Host.uproject'}",
           f"-Plugin={plugin / (NAME + '.uplugin')}", "-NoEngineChanges", "-NoHotReload"]
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        code = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    print(f"build exit {code}; log {log}")
    if code != 0:
        sys.exit(code)
    for b in BINARIES:
        p = plugin / "Binaries" / "Win64" / b
        print(f"  {b}: {sha256(p) if p.exists() else 'MISSING'}")


def editor_running() -> bool:
    out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True).stdout.lower()
    return '"unrealeditor.exe"' in out or '"unrealeditor-cmd.exe"' in out


def install(host: Path, project_dir: Path) -> None:
    built = host / "Host" / "Plugins" / NAME
    if not all((built / "Binaries" / "Win64" / b).exists() for b in BINARIES):
        sys.exit(f"no build in {built}; run build first")
    if editor_running():
        sys.exit("an Unreal Editor is running; close it first (the editor locks the plugin DLL)")
    target = project_dir / "Plugins" / NAME
    if target.exists():
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = project_dir / "Saved" / "Backups" / f"{NAME}-{stamp}"
        shutil.copytree(target, backup)
        shutil.rmtree(target)
        print(f"previous install backed up to {backup}")
    (target / "Binaries" / "Win64").mkdir(parents=True)
    desc = json.loads((SOURCE / f"{NAME}.uplugin").read_text(encoding="utf-8"))
    desc["Installed"] = True
    desc["EngineVersion"] = "5.6.0"
    (target / f"{NAME}.uplugin").write_text(json.dumps(desc, indent="\t") + "\n", encoding="utf-8")
    for b in BINARIES:
        src, dst = built / "Binaries" / "Win64" / b, target / "Binaries" / "Win64" / b
        shutil.copy2(src, dst)
        if sha256(src) != sha256(dst):
            sys.exit(f"hash mismatch for {b}")
    print(f"installed {target}; DLL SHA256 {sha256(target / 'Binaries' / 'Win64' / BINARIES[0])}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["build", "install", "clean"])
    ap.add_argument("--host", default=r"D:\_mcpb", help="short path for the build host project")
    ap.add_argument("--project", help="project folder to install into")
    a = ap.parse_args()
    host = Path(a.host)
    if a.action == "build":
        build(host)
    elif a.action == "install":
        if not a.project:
            sys.exit("--project is required")
        install(host, Path(a.project))
    else:
        if host.exists():
            shutil.rmtree(host)
        print(f"removed {host}")


if __name__ == "__main__":
    main()
