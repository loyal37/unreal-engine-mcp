"""Entry point: python -m ue_mcp --project D:\\ueproject\\HT"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .editor_launch import add_launch_arguments


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ue_mcp", description="MCP server for Unreal Editor")
    parser.add_argument("--project", default=os.environ.get("UE_MCP_PROJECT"),
                        help="project folder or .uproject file (or set UE_MCP_PROJECT)")
    parser.add_argument("--timeout", type=float, default=60.0, help="default seconds per editor call")
    parser.add_argument("--game-win64", default=os.environ.get("UE_MCP_GAME_WIN64"),
                        help="the game's Binaries\\Win64 folder where HT Reload runs (for the game_* tools)")
    add_launch_arguments(parser)
    args = parser.parse_args(argv)
    if not args.project:
        parser.error("--project is required")
    project = Path(args.project)
    if project.suffix.casefold() == ".uproject":
        if not project.is_file():
            parser.error(f"project file not found: {project}")
    elif not project.is_dir():
        parser.error(f"project folder not found: {project}")

    from .app import App
    from .tools import build

    build(App(project, timeout=args.timeout, game_win64=args.game_win64, editor_exe=args.editor_exe,
              auto_start=args.auto_start, startup_timeout=args.startup_timeout)).serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
