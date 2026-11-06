# Tasks

- OPEN: run `game_mesh_materials` (e.g. character "090_elyms") and `game_query` against the live game the next time the user is in it; adjust the parsers if the real output differs from the fake HT Reload in `tests/test_game.py`.
- OPEN (user): close UE and run `D:\ueproject\HT\Saved\Install-20261106-1.6.4-0.1.26\Install.ps1`, reopen HT; then `editor_status` should show both script libraries and `material_parameters` should report the engine method.
- IDEAS (not requested): connect an end-to-end mod loop (save -> cook -> cooked_export -> packager -> HT Reload -> game_mesh_materials check); cancelable long calls; a `material_disconnect` tool.
- DONE 2026-11-06: registered at user scope as `unreal-editor`; phases 1-3; post-use improvements (see CURRENT_STATE).
