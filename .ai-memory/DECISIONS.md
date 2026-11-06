# Decisions

## 2026-11-06 - Transport: Python remote execution, not Web Remote Control or an in-editor server

- Remote execution is already enabled in HT, needs no plugin build, and gives full `unreal` Python. Verified against the running editor: discovery answered in 0.4 s with `project_root D:/ueproject/HT/`.
- Web Remote Control would need another plugin enabled in HT (a project change) and exposes only UFUNCTION/UPROPERTY calls. An in-editor HTTP server (UEBridgeMCP, Epic's 5.8 MCP style) needs a C++ rebuild and editor restart for every tool change and cannot answer while the editor is down or busy.
- C++ is used only where Python cannot reach: the HT plugin generators (non-exported plain C++), the engine's exact instance-editor visibility (`FMaterialEditorUtilities::GetVisibleMaterialParameters`) and static switch override clearing.

## 2026-11-06 - Own remote-execution client instead of the engine's remote_execution.py

- Bind the multicast socket to the project's `RemoteExecutionMulticastBindAddress` (`0.0.0.0` in HT). The engine client's default `127.0.0.1` finds no node on this machine.
- Select the node by `project_root`, never the first node (a scratch editor can run at the same time).
- The editor keeps exactly one command connection (`FPythonScriptRemoteExecution::CommandConnection`); a new `open_connection` replaces it. Calls hold a machine-wide named mutex and open/close the channel per call, so several Claude sessions queue instead of breaking each other. Each process listens on an ephemeral port (the editor connects to the `command_port` we send), so 6776 is never contended.
- The engine client stops reading as soon as one `recv` returns less than 8 KB, which truncates large replies. Ours reads until the JSON message is complete.
- Commands run with `unattended=true` so script-triggered dialogs cannot block the editor.

## 2026-11-06 - Instance-editor visibility

- The instance editor lists only parameters reachable from the material outputs, following the instance's static switch values, function calls, layers and reroutes (`MaterialEditorUtilities.cpp` `GetVisibleMaterialParameters`).
- Exact answer from the HT script library when it is loaded; otherwise a Python port of the same walk (reroutes, static switches, function calls and inputs; material layers reported as unsupported). The result says which method was used.

## 2026-11-06 - Editing rules

- MaterialEditingLibrary does not call `Modify()`; the helper calls `modify()` on every touched object inside `unreal.ScopedEditorTransaction`, so Ctrl+Z undoes MCP edits.
- No implicit saves. Packages are written only by `save_assets`. Plugin generators get `bSaveAssets=false` unless the caller asks.
- A material open in the Material Editor is edited there on a copy; graph edits refuse such materials unless the caller passes `allow_open_editor`.
- Before a package is saved, its files are copied to `Saved/Backups/ue-mcp-<date>/` (the first copy of the day is kept). Plugin generators with `save: true` back up the Blueprints they write first.

## 2026-11-06 - Graphs through T3D, the game through HT Reload

- Python cannot list K2/plugin graph nodes, pins or links; the T3D exporter can, for every node class. The export includes deleted nodes the undo history keeps (10048 of them next to 1063 live nodes in elyms_animbp), so only `Nodes(n)=` entries count.
- The game is inspected only through HT Reload's read-only queries (no new injection, no writes). Offsets are never hard-coded: `props` gives them each call. Parameter names need candidates (FName ids cannot be looked up by id), taken from the editor's material parameter lists plus common names.
- Out of scope for MCP work (user, 2026-11-06): toggle plugin matters such as slot naming rules or a toggle graph reader without the plugin.

## 2026-11-06 - An editor plugin of the MCP's own for what Python cannot do

- Needed to move the user's 13 classic-toggle characters to toggle graphs: the old `HT Update - X` / `HT Init - X` groups must be deleted, and neither the engine's Python API (`BlueprintEditorLibrary` has no node removal; `EdGraph.Nodes` is not script-visible) nor the HT script libraries can delete K2 nodes (checked: the classic generator never removes groups; the tree generator and panel only remove their own prefixes).
- I first proposed an "import classic toggles" feature in the HT plugin; the user asked to do it with the MCP and then asked to add the missing capability to the MCP. So: `editor_plugin/UEMcpTools` in this repo, one generic function (remove graph nodes by name), and the group logic (comment box membership, shared entries, links cut, dry run) in Python on the server side, where it can change without a rebuild.
- Installed as a binary-only project plugin (descriptor `Installed: true`, `EngineVersion 5.6.0`, no Source) so the editor never offers to rebuild it; the HT `.uproject` stays unchanged.

## 2026-11-06 - Where each mod feature lives

- Plugin features that are C++ (toggle trees, classic generators, material instance builder, panel) are reached through script libraries added to the plugins themselves (1.6.4 / 0.1.26), JSON in and out, with no logic of their own. The generator classes are not exported, so a separate plugin could not link to them.
- The Slot Materials "Match Names" rule and the Cooked Asset Exporter's copy rules were ported to Python (helper / server) instead: they are small, live in Slate code, and the export must work without the editor. If the plugin's rules change, port the change (`SHTMaterialSlotMapper.cpp` OnAutoMatchClicked, `SHTCookedAssetExporter.cpp` ScanSourceDirectory/OnExportClicked).
- The exporter's saved selection key is `SelectedAssets_%08X` of UE's `GetTypeHash(FString)` (`FCrc::Strihash_DEPRECATED` with the MSB-first 0x04C11DB7 table) of the lower-case source folder; verified against HT's ini.
- `toggle_graph_edit` runs a batch in one transaction and undoes it with `GEditor->UndoTransaction()` when an operation fails (not when the caller already has a transaction open).
- `cooked_export` defaults to dry run; `package` launches the packager the plugin launches (`D:\NTE Mod Packager\NTE Mod Packager.exe`) unless another exe is given.
