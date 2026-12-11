"""Identify the selected Windows Unreal installation from its build metadata."""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_ENGINE_ROOT = Path(r"D:\ue\UE_5.6")


@dataclass(frozen=True)
class UnrealEngine:
    root: Path
    version: str
    association: str
    build_id: str

    @classmethod
    def read(cls, root: Path) -> UnrealEngine:
        root = root.resolve()
        version = read_json(root / "Engine" / "Build" / "Build.version")
        manifest = read_json(root / "Engine" / "Binaries" / "Win64" / "UnrealEditor.modules")
        association = f"{version['MajorVersion']}.{version['MinorVersion']}"
        build_id = manifest.get("BuildId")
        if not build_id:
            raise ValueError(f"The Unreal editor module manifest has no BuildId in {root}.")
        return cls(root, f"{association}.{version['PatchVersion']}", association, str(build_id))

    @property
    def editor_exe(self) -> Path:
        return self.root / "Engine" / "Binaries" / "Win64" / "UnrealEditor.exe"

    @property
    def plugin_version(self) -> str:
        # Launcher editors check the descriptor against FEngineVersion::CompatibleWith().
        return f"{self.association}.0"

    @property
    def build_bat(self) -> Path:
        return self.root / "Engine" / "Build" / "BatchFiles" / "Build.bat"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def add_engine_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--engine-root", type=Path, default=Path(os.environ.get("UE_ROOT") or DEFAULT_ENGINE_ROOT),
                        help="Unreal installation folder (defaults to UE_ROOT or the local UE 5.6 install)")
