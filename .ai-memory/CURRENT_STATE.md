# Current State

## Unreal Engine 5.4.4 and SilverPalace (2026-12-11)

- UEMcpTools 0.2.0 builds against both `E:\UE_5.4` (5.4.4, BuildId `33043543`) and `D:\ue\UE_5.6` (5.6.1, BuildId `43139311`). The build and install scripts read engine metadata and check compatibility before deploying. The installed plugin descriptor uses each Launcher engine's compatible version (5.4.0 or 5.6.0). The package filenames and build records retain the exact patch versions.
- All 32 offline tests passed. Each engine passed 46 live scratch checks, including on-demand startup, native graph actions, ordinary Blueprint exec pins, a two-spring AnimGraph with pose-space conversions, compile rollback, and undo. Both engines' launch preferences were restored after the scratch tests. Packaged DLLs and module manifests were verified in `out/UEMcpTools-UE5.4.4-Win64.zip` and `out/UEMcpTools-UE5.6.1-Win64.zip`.
- Installed the 5.4.4 plugin in `E:\sp ueproject\SilverPalace` and configured Python remote execution on `239.0.0.1:6767`, TTL 0. Codex has a separate `silverpalace-editor` profile with on-demand launch. Its live `editor_status` confirmed the exact SilverPalace project, UE 5.4.4, and `UEMcpBlueprintLibrary`. The original project settings are under `Saved/Backups/UnrealMCP-20261211-143354-682524`.
- Mapped `../../../SilverPalace/Content` in the installed game archives to project `Content` and Unreal `/Game`. The project has 12,306 matching directories, including parents, and `Saved/UnrealMCP/SilverPalacePackagePaths.json` records 94,515 package paths from 420 readable indexes. The 707 unreadable indexes are from downloaded packs. The path lookup uses the union of readable base and patch indexes and records source containers for each path. Indexing read directory metadata only.
- The Unreal Project Browser discovers the GUID-registered 5.4 engine through its own `Engine/Saved/Config/WindowsEditor/EditorSettings.ini`. Added `E:/sp ueproject` as a `CreatedProjectPaths` entry in the file identified by the startup log so a browser refresh discovers `SilverPalace.uproject`.

## Blueprint graph editing (2026-12-10)

- Added `blueprint_graph_actions` and `blueprint_edit_graph` (41 tools). Unreal's action menu supplies node variants for the target graph. A batch supports creation, deletion, connecting and disconnecting specific pins, editable node properties, input defaults and position. Graph compilation uses `SkipSave`, and a failed operation or compile rolls back the batch. `blueprint_graph` with details shows exact pin names and IDs.
- UEMcpTools 0.2.0 built in `D:\_mcpg` and loaded in HT on 2026-12-10. The versioned DLL is `UnrealEditor-UEMcpTools-124655977981864.dll` and its SHA-256 is `715FBB4967A8CCBAFE1A403D822EFDBDF7E0BD1B2BB47638F81F36E9A6C10A71`. The previous descriptor and module manifest are in `Saved\Backups\UEMcpTools-manifest-20261210-114121-821494`.
- Tests passed (29 offline and 14 in a scratch editor). The scratch AnimGraph passed through an input, two space conversions and two spring nodes with editable damping and bone properties. A single undo restored its original link. Actor Blueprint tests covered a function call, exec wiring, a pin default and deletion. An invalid connection and a separate compiler error both rolled back.
- Live HT read-only verification used the configured MCP process and found `AnimGraphNode_SpringBone` in lacrimosa's AnimGraph. The mesh uses `lacrimosa_animbp` for post-process animation and has `Bn_l_xiong_001` and `Bn_r_xiong_001` under `Bip001-Spine2`.

## On-demand editor startup (2026-12-10)

- Added `editor_start` (39 tools). On Windows, `--editor-exe` points to `UnrealEditor.exe`, and `--auto-start` lets editor tools start the configured `.uproject` and wait for its remote connection. `--startup-timeout` defaults to 180 seconds. The editor operation gets its own timeout after discovery.
- A mutex per project coordinates concurrent MCP calls. The launcher checks Windows processes before opening a project and waits for a running editor that is still loading.
- Enabled for HT in the existing Codex `unreal-editor` configuration with a 300-second client tool timeout. The current Codex session launched HT with `editor_start` and a second call reused its PID. All three script libraries were reported loaded.
- In the scratch project, two concurrent stdio calls opened one editor and returned their results. An explicit `editor_start` call reused it. The scratch editor was stopped and the two shared Unreal settings files were restored byte for byte.

## UEMcpTools editor plugin and blueprint_remove_nodes (2026-11-06, evening)

- Why: the user wants the 13 classic-toggle characters moved to toggle graphs with the MCP; deleting the old groups had no API (see DECISIONS). New: `editor_plugin/UEMcpTools` 0.1.0 (`UEMcpBlueprintLibrary.RemoveGraphNodes`), tool `blueprint_remove_nodes` (38 tools), `scripts/editor_plugin.py build|install|clean`, `editor_status` / `script_libraries` report the library.
- Built plugin-scoped in `D:\_mcpb` (8 actions, no warnings from this code). Live checks 16/16 on a scratch editor with HT 1.6.4 / panel 0.1.26 copies (`tests/live_scratch.py --remove-nodes`): two classic toggles, dry run changes nothing and keeps the events, apply removes exactly that set, the other group intact, compiles clean, one TRANSACTION UNDO restores it, unknown and undeletable names refused with nothing removed. AutoLoadProject.txt / EditorSettings.ini restored. Offline tests 26.
- INSTALLED in `D:\ueproject\HT\Plugins\UEMcpTools` (UE closed), DLL SHA256 `01CE531C1411DC5D7742212DC7BA4749FBBDE78676BC861B9991B94AA0D36103`. HT 1.6.4 / panel 0.1.26 were installed the same evening. The tool is listed only in Claude sessions started after this; an older session can reach the same helper function (`graphs.remove_graph_nodes`) through `run_python`.
- 2026-11-06: lacrimosa pilot migrated through the MCP (details in HT's `.ai-memory`; scripts in `D:\ueproject\HT\Saved\Scripts\classic_toggles`). The dry run showed classic nodes outside their boxes, so `blueprint_remove_nodes` gained `orphans` (`d9415bf`).
- Next (user's request): migrate the classic toggles character by character (pilot first): read the groups with `blueprint_graph`, build `TG_<AnimBP>` with the same variable names, keys and character name (SaveGame slots `<var> <character>` and `<var>Save` stay the same), generate, remove the old groups, compare, panel Scan/Generate, the user cooks and checks in game.

## MCP improvements after the first real use (2026-11-06, later)

- From debugging a toggle tree colour that reset on one slot after re-entering the game: 37 tools now. New: `blueprint_graph` (T3D export of any node graph; live nodes only; filters, `group_by_pin`, `reachable_from` exec order), `game_mesh_materials` and `game_query` (read-only through HT Reload's command file). `run_python` returns a value once (no repr copy) and cuts output at 60000 characters. Calls reuse the last editor for two minutes: ~0.65 s instead of ~1.0 s.
- Verified: 25 offline tests (incl. a fake HT Reload answering from simulated memory in its real formats, and T3D parsing); `blueprint_graph` against the user's elyms_animbp (1063 live nodes, 10048 deleted copies ignored; SetMaterial grouped by ElementIndex = 26..37 and 40 once each; HTN_Apply_elyms executes 181 nodes) and TG_elyms_animbp. `game_*` NOT yet run against the live game (it was closed); the manual queries they automate worked in the game earlier the same day.
- User scope decision: toggle-plugin matters (slot names, toggle graph fallback) are out of scope for MCP work.

## All three phases built (2026-11-06)

- Server v0.1.0: core tools, plugin tools (toggle graph, classic toggles, instance builder, panel), slot name matching, cooked export. Repo history in `git log`.
- Plugin side: HT `0d0a05b` (1.6.4) and panel `29a7839` (0.1.26) pushed; installed in HT on the evening of 2026-11-06 (`Saved\Install-20261106-1.6.4-0.1.26\Install.ps1`, run while UE was closed).
- Registered with Claude Code at user scope as `unreal-editor` (2026-11-06, user approved). Sessions started before that do not have the tools.
