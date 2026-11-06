# Current State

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
