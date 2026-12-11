"""Builds the UEMcpTools editor plugin and installs it into a project.

    python scripts/editor_plugin.py build   [--engine-root <install>] [--host <build folder>]
    python scripts/editor_plugin.py install --project <project> [--engine-root <install>] [--host <build folder>]
    python scripts/editor_plugin.py stage   --project <project> [--engine-root <install>] [--host <build folder>]
    python scripts/editor_plugin.py clean   [--engine-root <install>] [--host <build folder>]

build: copies editor_plugin/UEMcpTools into a content-only host project in a short path and runs a
plugin-scoped Build.bat with -NoEngineChanges (nothing in the engine is rebuilt or written).
install: copies the descriptor (as an installed binary plugin) and Binaries/Win64 into
<project>/Plugins/UEMcpTools. A previous install is backed up
to <project>/Saved/Backups/UEMcpTools-<date>-<time> first. No source is installed, so the editor
never offers to rebuild it.
stage: prepares a new, versioned binary for the next startup of an existing installation when
the project is open.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from ue_engine import DEFAULT_ENGINE_ROOT, UnrealEngine, add_engine_argument, read_json

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "editor_plugin" / "UEMcpTools"
NAME = "UEMcpTools"
HOST_DESCRIPTION = f"build host for {NAME}"
BUILD_RECORD = "engine-build.json"
BINARIES = ("UnrealEditor-UEMcpTools.dll", "UnrealEditor-UEMcpTools.pdb", "UnrealEditor.modules")


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest().upper()


def build(host: Path, engine: UnrealEngine) -> None:
    project = host / "Host"
    host_file = project / "Host.uproject"
    plugin = project / "Plugins" / NAME
    if not engine.build_bat.is_file():
        raise FileNotFoundError(engine.build_bat)
    if host_file.exists():
        old_host = read_json(host_file)
        if (old_host.get("Description"), old_host.get("EngineAssociation")) != (HOST_DESCRIPTION, engine.association):
            raise ValueError(f"{host} belongs to another build. Choose a separate --host.")
    old_manifest = plugin / "Binaries" / "Win64" / BINARIES[-1]
    if old_manifest.exists() and read_json(old_manifest).get("BuildId") != engine.build_id:
        raise ValueError(f"{host} contains another Unreal BuildId. Choose a separate --host.")
    record = host / BUILD_RECORD
    build_identity = {"version": engine.version, "build_id": engine.build_id}
    if record.exists() and read_json(record) != build_identity:
        raise ValueError(f"{host} contains another Unreal build. Choose a separate --host.")
    if not plugin.resolve().is_relative_to(host):
        raise ValueError(f"Build plugin directory resolves outside {host}.")
    if plugin.exists():
        shutil.rmtree(plugin)
    (project / "Plugins").mkdir(parents=True, exist_ok=True)
    shutil.copytree(SOURCE, plugin)
    desc_path = plugin / f"{NAME}.uplugin"
    desc = read_json(desc_path)
    desc["EngineVersion"] = engine.plugin_version
    desc_path.write_text(json.dumps(desc, indent="\t") + "\n", encoding="utf-8")
    host_file.write_text(json.dumps({
        "FileVersion": 3, "EngineAssociation": engine.association, "Category": "", "Description": HOST_DESCRIPTION,
        "Plugins": [{"Name": NAME, "Enabled": True}]}, indent=1), encoding="utf-8")
    log = host / "build.log"
    cmd = [str(engine.build_bat), "UnrealEditor", "Win64", "Development", f"-Project={host_file}",
           f"-Plugin={desc_path}", "-NoEngineChanges", "-NoHotReload"]
    print(f"Building for UE {engine.version} (BuildId {engine.build_id}). Log {log}", flush=True)
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        code = subprocess.call(cmd, stdout=f, stderr=subprocess.STDOUT)
    print(f"build exit {code}; log {log}")
    if code != 0:
        sys.exit(code)
    record.write_text(json.dumps(build_identity, indent=2) + "\n", encoding="utf-8")
    built_plugin(host, engine)
    for b in BINARIES:
        print(f"  {b}: {sha256(plugin / 'Binaries' / 'Win64' / b)}")


def built_plugin(host: Path, engine: UnrealEngine) -> Path:
    built = host / "Host" / "Plugins" / NAME
    if not all((built / "Binaries" / "Win64" / b).exists() for b in BINARIES):
        raise FileNotFoundError(f"No complete plugin build in {built}. Run build first.")
    manifest = read_json(built / "Binaries" / "Win64" / BINARIES[-1])
    record = host / BUILD_RECORD
    built_version = read_json(record).get("version") if record.is_file() else None
    if manifest.get("BuildId") != engine.build_id or (built_version and built_version != engine.version):
        raise ValueError(f"The build in {built} does not match UE {engine.version} (BuildId {engine.build_id}).")
    return built


def installed_descriptor(built: Path, engine: UnrealEngine) -> bytes:
    desc = read_json(built / f"{NAME}.uplugin")
    desc["Installed"] = True
    desc["EngineVersion"] = engine.plugin_version
    return (json.dumps(desc, indent="\t") + "\n").encode("utf-8")


def project_file(path: Path, engine: UnrealEngine) -> Path:
    if path.is_dir():
        projects = list(path.glob("*.uproject"))
        if len(projects) != 1:
            raise ValueError(f"Pass the exact .uproject file for {path}.")
        path = projects[0]
    if path.suffix.lower() != ".uproject" or not path.is_file():
        raise FileNotFoundError(f"Unreal project not found at {path}.")
    association = str(read_json(path).get("EngineAssociation", ""))
    if re.fullmatch(r"\d+\.\d+(?:\.\d+)?", association) and association not in (engine.association, engine.version):
        raise ValueError(f"{path.name} uses Unreal {association}. The selected engine is {engine.version}.")
    return path.resolve()


def install(host: Path, project: Path, engine: UnrealEngine) -> None:
    built = built_plugin(host, engine)
    project = project_file(project, engine)
    target = project.parent / "Plugins" / NAME
    if not target.resolve().is_relative_to(project.parent):
        raise ValueError(f"Plugin directory resolves outside {project.parent}.")
    if target.exists():
        sys.path.insert(0, str(REPO / "server"))
        from ue_mcp.editor_launch import running_editor_pid

        if running_editor_pid(project):
            raise ValueError("The project may be open in Unreal Editor. Use stage for the next launch.")
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = project.parent / "Saved" / "Backups" / f"{NAME}-{stamp}"
        shutil.copytree(target, backup)
        shutil.rmtree(target)
        print(f"previous install backed up to {backup}")
    (target / "Binaries" / "Win64").mkdir(parents=True)
    (target / f"{NAME}.uplugin").write_bytes(installed_descriptor(built, engine))
    for b in BINARIES:
        src, dst = built / "Binaries" / "Win64" / b, target / "Binaries" / "Win64" / b
        shutil.copy2(src, dst)
        if sha256(src) != sha256(dst):
            sys.exit(f"hash mismatch for {b}")
    print(f"installed {target}; DLL SHA256 {sha256(target / 'Binaries' / 'Win64' / BINARIES[0])}")


def replace_bytes(path: Path, data: bytes) -> None:
    handle, temp_path = tempfile.mkstemp(dir=path.parent)
    pending = Path(temp_path)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def stage(host: Path, project: Path, engine: UnrealEngine) -> None:
    built = built_plugin(host, engine)
    project_dir = project_file(project, engine).parent
    source_bin = built / "Binaries" / "Win64"
    target = project_dir / "Plugins" / NAME
    target_bin = target / "Binaries" / "Win64"
    descriptor = target / f"{NAME}.uplugin"
    manifest = target_bin / "UnrealEditor.modules"
    if not descriptor.is_file() or not manifest.is_file():
        sys.exit(f"no installed {NAME} plugin in {target}")
    old_descriptor = descriptor.read_bytes()
    old_manifest = manifest.read_bytes()
    current = json.loads(old_manifest)
    upcoming = json.loads((source_bin / manifest.name).read_bytes())
    if not json.loads(old_descriptor).get("Installed") or current["BuildId"] != upcoming["BuildId"]:
        sys.exit("staging requires an installed binary plugin built for the same Unreal BuildId")

    dll = source_bin / BINARIES[0]
    digest = sha256(dll)
    suffix = int(digest[:12], 16)
    for filename in BINARIES[:2]:
        source = source_bin / filename
        destination = target_bin / f"{source.stem}-{suffix}{source.suffix}"
        expected = sha256(source)
        if destination.exists():
            if expected != sha256(destination):
                sys.exit(f"staged binary name already exists with different content: {destination}")
        else:
            replace_bytes(destination, source.read_bytes())
        if expected != sha256(destination):
            sys.exit(f"hash mismatch for {destination}")
    upcoming["Modules"][NAME] = f"{dll.stem}-{suffix}{dll.suffix}"
    manifest_data = (json.dumps(upcoming, indent="\t") + "\n").encode("utf-8")
    descriptor_data = installed_descriptor(built, engine)
    if (old_descriptor, old_manifest) == (descriptor_data, manifest_data):
        print(f"{NAME} is already staged in {target}")
        return

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup = project_dir / "Saved" / "Backups" / f"{NAME}-manifest-{stamp}"
    (backup / "Binaries" / "Win64").mkdir(parents=True)
    (backup / descriptor.name).write_bytes(old_descriptor)
    (backup / "Binaries" / "Win64" / manifest.name).write_bytes(old_manifest)
    replace_bytes(descriptor, descriptor_data)
    try:
        replace_bytes(manifest, manifest_data)
    except OSError:
        replace_bytes(descriptor, old_descriptor)
        raise
    print(f"staged {target_bin / upcoming['Modules'][NAME]} for the next editor startup")
    print(f"previous descriptor and module manifest backed up to {backup}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=["build", "install", "stage", "clean"])
    ap.add_argument("--host", type=Path, help="short path for the build host project")
    ap.add_argument("--project", type=Path, help="project folder or .uproject file to install into")
    add_engine_argument(ap)
    a = ap.parse_args()
    if a.action in ("install", "stage") and not a.project:
        ap.error("--project is required")
    try:
        engine = UnrealEngine.read(a.engine_root)
        build_id = re.sub(r"[^A-Za-z0-9_-]", "_", engine.build_id)
        default_host = Path(r"D:\_mcpb") if engine.root == DEFAULT_ENGINE_ROOT.resolve() else Path(
            rf"D:\_mcpb-{engine.version}-{build_id}")
        host = (a.host or default_host).resolve()
        if a.action == "build":
            build(host, engine)
        elif a.action in ("install", "stage"):
            installer = install if a.action == "install" else stage
            installer(host, a.project, engine)
        elif host.exists():
            marker = host / "Host" / "Host.uproject"
            if not marker.is_file() or read_json(marker).get("Description") != HOST_DESCRIPTION:
                raise ValueError(f"{host} is not a UEMcpTools build host.")
            shutil.rmtree(host)
            print(f"removed {host}")
    except (OSError, KeyError, ValueError) as exc:
        ap.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
