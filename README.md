# Unreal Engine MCP

An MCP server that lets Claude Code work with a **running** Unreal Editor (UE 5.4.4 and 5.6.1) while you make
character mods: inspect and edit materials and material instances, mesh slots and textures, read the
log, take screenshots, and drive the HT mod plugins (toggle trees, the NTE panel, the material
instance builder) — without closing the editor, launching headless commandlets or reading
`.uasset` bytes.

It talks to the editor through the Python plugin's built-in **remote execution**, so the core needs
no editor plugin of its own. Standard-library Python only; nothing to `pip install`. A small
editor plugin in this repo (`editor_plugin/UEMcpTools`) adds what the engine's Python API cannot
do at all, such as removing Blueprint graph nodes.

## Requirements

- Unreal Editor 5.4.4 or 5.6.1 with the **Python Editor Script Plugin** and **Editor Scripting Utilities**
  enabled in the project.
- Remote execution enabled for the project (Project Settings → Plugins → Python → *Enable Remote
  Execution*). In `Config/DefaultEngine.ini`:

  ```ini
  [/Script/PythonScriptPlugin.PythonScriptPluginSettings]
  bRemoteExecution=True
  RemoteExecutionMulticastGroupEndpoint=239.0.0.1:6766
  RemoteExecutionMulticastBindAddress=0.0.0.0
  ```

  The server reads these settings from the project and binds the same way the editor does.
- Python 3.10 or later on the machine (for example `D:\Python312\python.exe`).
- For the plugin tools: HT Blueprint Toggle Tool **1.6.4** and NTE Panel System **0.1.26** or later
  (they add `unreal.HTModScriptLibrary` and `unreal.NTEPanelScriptLibrary`). Everything else works
  without them; with them, instance-editor visibility comes from the engine itself.
- For Blueprint graph editing: the **UEMcpTools** editor plugin from this repo in the project's
  `Plugins` folder (see [Editor plugin](#editor-plugin-uemcptools)).

## Setup

1. Open the project in the editor or configure [on-demand startup](#starting-unreal-editor).
2. Register the server with Claude Code (user scope, so every session can use it):

   ```bash
   claude mcp add unreal-editor -s user -- "D:\Python312\python.exe" "E:\unreal engine mcp\server\run_server.py" --project "D:\ueproject\HT"
   ```

   Or add it to a project's `.mcp.json`:

   ```json
   {
     "mcpServers": {
       "unreal-editor": {
         "command": "D:\\Python312\\python.exe",
         "args": ["E:\\unreal engine mcp\\server\\run_server.py", "--project", "D:\\ueproject\\HT"]
       }
     }
   }
   ```
3. Start a new Claude Code session (running sessions do not pick up new servers) and ask it to call
   `editor_status`.

Without an MCP host, `python scripts/call.py --project D:\ueproject\HT <tool> '<json args>'` calls
one tool from the command line.

## Tools

| Area | Tools |
|---|---|
| Editor | `editor_start`, `editor_status`, `run_python`, `console_command`, `output_log`, `screenshot` |
| Assets | `find_assets`, `asset_info` (class, parent chain, dependencies, referencers, files), `open_asset`, `unsaved_assets`, `save_assets` |
| Materials | `material_parameters` (group, default, override, **visible in the instance editor**), `material_graph`, `material_add_parameter`, `material_connect`, `material_expose_parameters` |
| Instances | `instance_set_parameters` (set / clear overrides, change parent, dry run), `instance_create` |
| Meshes, textures | `mesh_slots`, `mesh_set_slot_materials`, `slots_override`, `slot_match_names`, `texture_check` |
| Toggle trees | `toggle_graph_describe`, `toggle_graph_check`, `toggle_graph_edit`, `toggle_graph_create`, `toggle_graph_refresh_slots`, `toggle_graph_generate` |
| Generators | `toggle_generate` (classic modes), `material_instance_build`, `panel_scan`, `panel_generate`, `script_libraries` |
| Packaging | `cooked_export` (the Cooked Asset Exporter without the editor; dry run by default) |
| Node graphs | `blueprint_graph` (nodes, pins, links and execution order), `blueprint_graph_actions` (Unreal's node menu for the graph), `blueprint_edit_graph` (create, delete, wire, set properties and defaults, move), `blueprint_remove_nodes` (preview and remove groups) |
| Running game | `game_mesh_materials` (each slot's material, parent and parameter values on a character in the game), `game_query` (HT Reload's read-only queries) |

### Starting Unreal Editor

On Windows, add `--editor-exe` with the path to `UnrealEditor.exe` to your MCP server arguments.
Then call `editor_start` to open the configured project and wait for its Python connection.
Add `--auto-start` if you want tools such as `editor_status` or `find_assets` to open the project
automatically. Startup begins when a tool needs the editor.

```text
--project "D:\ueproject\HT\HT.uproject" --editor-exe "D:\ue\UE_5.6\Engine\Binaries\Win64\UnrealEditor.exe" --auto-start
```

The server reuses an open editor for the same project and coordinates startup across MCP sessions.
The editor window stays available after the tool returns. `--startup-timeout` defaults to 180
seconds. Set the MCP client's tool timeout to cover startup and the editor operation. For example,
allow 300 seconds for startup plus a default 60-second editor operation.

Use the same server for a UE 5.4.4 project by setting `--project` to that project's descriptor
and `--editor-exe` to the executable under its UE 5.4.4 installation.

### Node graphs

`blueprint_graph` reads a graph from its T3D export (the format copy/paste uses), so every node class
works, including ones not exposed to Python. An export also carries deleted nodes that the undo history
keeps alive (often several stacked copies of regenerated regions); only the nodes in the graph's own
`Nodes` list are used. Example: `function=SetMaterial, group_by_pin=ElementIndex,
reachable_from=HTN_Apply_<tree>` counts the material slots a toggle tree sets.

Use `blueprint_graph` with `details=true` to get the exact node and pin names or IDs.
`blueprint_graph_actions` searches the Unreal node menu by display name, class, category or function
reference. Pass its action ID to `blueprint_edit_graph` to choose the exact node variant. These two
tools require UEMcpTools 0.2.0 or newer.

`blueprint_edit_graph` takes a graph name or its full path and applies a list of edits together.
Assign an alias to a new node to use it in subsequent edits. Connect and disconnect use one
output pin and one input pin. To replace another connection, disconnect it explicitly or use
`replace=true`. Unreal validates pin types and handles compatible conversions.

```json
[
  {"op":"add","action":"AnimGraphNode_SpringBone","alias":"spring_l","pos":[-500,0],
   "props":{"Node.SpringBone.BoneName":"ChestSecondary_L","Node.SpringDamping":"9.0"}},
  {"op":"move","node":"spring_l","pos":[-500,120]}
]
```

`set` edits reflected properties using Unreal property paths and text values. For an exposed
input pin, use `set_pin_default` with the pin name and a text value. Edits compile by default,
roll back if an operation or compilation fails, and leave the Blueprint available for one-step
undo. Pass `compile=false` for an intermediate edit you intend to finish later.

`blueprint_remove_nodes` removes whole generated groups by their comment text (for example
`"HT Update - cloth"`), or nodes by the ids `blueprint_graph` shows. A group is the comment box and
every node whose saved position lies inside it (comment membership itself is not saved; the HT
generators find their groups the same way), except engine events, the Sequence an event runs
directly, and other comments, which several groups share. Without `apply: true` it only reports
what would go and which links to remaining nodes would be cut. The removal is one undo step,
all or nothing, and the Blueprint is compiled but not saved.

### The running game

The `game_*` tools use [HT Reload](https://github.com/loyal37/HT-Reload)'s command file in the game's
`Binaries\Win64` folder (default `F:\Neverness To Everness\Client\WindowsNoEditor\HT\Binaries\Win64`,
change it with `--game-win64` or `UE_MCP_GAME_WIN64`). Only its read-only queries are sent; offsets come
from the game's own reflection each time. Parameter and slot names are looked up in the connected editor.

### Instance-editor visibility

The material instance editor lists only parameters that reach a material output under the
instance's static switch values (`FMaterialEditorUtilities::GetVisibleMaterialParameters`). An
unconnected parameter node exists in the material but cannot be overridden in the instance editor.
`material_parameters` reports `visible_in_instance_editor` for every parameter; with the HT script
library loaded the engine function answers, otherwise a Python port of it does (material layers
are not followed by the port).

## Safety

- **Nothing is saved implicitly.** Only `save_assets` writes packages (and the plugin tools when
  you pass `save: true`). Before writing, the current files are copied to
  `<Project>/Saved/Backups/ue-mcp-<date>/`.
- **Edits are undoable.** Each editing tool call is one Ctrl+Z step (the helper calls `Modify()` on
  everything it touches inside an editor transaction). A failed `toggle_graph_edit` batch is undone
  as a whole.
- A material open in the Material Editor is refused for graph edits: that editor works on a copy
  and would overwrite the change on Apply.
- Commands run unattended, so script-triggered dialogs cannot block the editor. Console commands
  that would quit or crash the editor are refused. A request that waited too long in a busy editor
  is dropped instead of running later.

## How it works

```
Claude Code ──stdio──> server/ue_mcp (outside the editor)
                         │ UDP multicast: find the editor whose project_root matches
                         │ TCP: the editor connects back; one short bootstrap command
                         ▼
                       editor Python: imports server/ue_mcp/editor_side/ue_mcp_editor,
                       reads the request file, writes the reply file
```

- The request and reply travel as JSON files; only a short bootstrap goes over the socket, because
  the editor reads each command with a single 8 KB receive.
- The editor keeps one command connection at a time, so every server process takes a machine-wide
  mutex around each call: several Claude sessions queue instead of cutting each other off.
- The editor-side package is reloaded automatically when its source changes, so tool updates do not
  need an editor restart.
- A call goes straight to the editor that answered within the last two minutes (about 0.65 s per call
  with the editor in the background); discovery runs again only when that editor does not connect.
- The log is read straight from the editor's log file, and screenshots are taken with `PrintWindow`,
  so both work while the editor is busy.

## Editor plugin (UEMcpTools)

`editor_plugin/UEMcpTools` is an editor-only C++ plugin with `unreal.UEMcpBlueprintLibrary`.
It exposes native graph actions and edits to the Python helper. Build it in a short path and
install it as a binary plugin, or stage the upgrade of an existing installation for the next editor
startup.

For the local UE 5.6.1 installation, the default engine path is `D:\ue\UE_5.6` and the default
build host is `D:\_mcpb`. The scripts accept `--engine-root` or `UE_ROOT` for another installation.
Other engine installations use a separate default build host keyed by version and BuildId. Use
matching engine arguments for build, install and stage.

```powershell
python scripts/editor_plugin.py build --engine-root "E:\UE_5.4"
python scripts/editor_plugin.py install --engine-root "E:\UE_5.4" --project "D:\Projects\UE54\UE54.uproject"
```

Each binary is tagged with its Unreal BuildId. Installation checks the compiled BuildId and records
the editor's compatible version in the plugin descriptor. Use `stage` with the same arguments to
update an existing installation for the next launch while its editor is open. `editor_status`
reports the running engine version and whether the library loaded. The HT toggle and panel
tools also need their own matching script libraries.

## Development

```bash
python -m unittest discover -s tests        # offline: protocol, transport (fake editor), logs
```

Tools that change assets are checked against a throwaway scratch editor, never a real project:

```bash
python scripts/scratch_editor.py create --dir <scratch> [--engine-root <engine>] [--plugins <folder with built plugins>]
python scripts/scratch_editor.py start  --dir <scratch> [--engine-root <engine>]
python tests/live_scratch.py --project <scratch> [--plugins | --remove-nodes | --edit-graph]
python scripts/scratch_editor.py stop   --dir <scratch>
```

`start` backs up the selected engine version's `AutoLoadProject.txt` and `EditorSettings.ini`.
`stop` restores them from the recorded version.
