# Tasks

- OPEN: run `game_mesh_materials` (e.g. character "090_elyms") and `game_query` against the live game the next time the user is in it; adjust the parsers if the real output differs from the fake HT Reload in `tests/test_game.py`.
- OPEN: HT 1.6.4 / panel 0.1.26 installed 2026-11-06 (UE was closed); on the next editor start check that `editor_status` shows both script libraries and `material_parameters` reports the engine method.
- OPEN (user request 2026-11-06): migrate the classic toggles of lacrimosa, nanally, mint, zankou_1, Blackbird_1, female, jin, daffodill, kuhara, AKane_fashion2, radio, oneir, shinku to toggle graphs through the MCP; one pilot character first, the user checks it in game before the rest. Overlapping material IDs between classic toggles (legal there, a tree compile error) need nesting or a user decision.
- IDEAS (not requested): connect an end-to-end mod loop (save -> cook -> cooked_export -> packager -> HT Reload -> game_mesh_materials check); cancelable long calls; a `material_disconnect` tool.
- DONE 2026-11-06: registered at user scope as `unreal-editor`; phases 1-3; post-use improvements (see CURRENT_STATE).
