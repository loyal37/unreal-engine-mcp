# Current State

## MCP improvements after the first real use (2026-11-06, later)

- From debugging a toggle tree colour that reset on one slot after re-entering the game: 37 tools now. New: `blueprint_graph` (T3D export of any node graph; live nodes only; filters, `group_by_pin`, `reachable_from` exec order), `game_mesh_materials` and `game_query` (read-only through HT Reload's command file). `run_python` returns a value once (no repr copy) and cuts output at 60000 characters. Calls reuse the last editor for two minutes: ~0.65 s instead of ~1.0 s.
- Verified: 25 offline tests (incl. a fake HT Reload answering from simulated memory in its real formats, and T3D parsing); `blueprint_graph` against the user's elyms_animbp (1063 live nodes, 10048 deleted copies ignored; SetMaterial grouped by ElementIndex = 26..37 and 40 once each; HTN_Apply_elyms executes 181 nodes) and TG_elyms_animbp. `game_*` NOT yet run against the live game (it was closed); the manual queries they automate worked in the game earlier the same day.
- User scope decision: toggle-plugin matters (slot names, toggle graph fallback) are out of scope for MCP work.

## All three phases built (2026-11-06)

- Server v0.1.0: core tools, plugin tools (toggle graph, classic toggles, instance builder, panel), slot name matching, cooked export. Repo history in `git log`.
- Plugin side: HT `0d0a05b` (1.6.4) and panel `29a7839` (0.1.26) pushed; NOT installed in HT yet (user's editor open): `D:\ueproject\HT\Saved\Install-20261106-1.6.4-0.1.26\Install.ps1`. Until installed, the user's editor uses the Python fallbacks and the plugin tools report that the library is missing.
- Registered with Claude Code at user scope as `unreal-editor` (2026-11-06, user approved). Sessions started before that do not have the tools.
