"""Read-only views into the running game (through HT Reload)."""
from __future__ import annotations

from . import game
from .app import App
from .mcp_stdio import Server, ToolError

STR = {"type": "string"}
STR_LIST = {"type": "array", "items": {"type": "string"}}
INT_LIST = {"type": "array", "items": {"type": "integer"}}

COMMON_PARAMETERS = {"BaseColor", "ID_Tex", "LightMap", "NormalMap", "NomralMap", "Mask", "Emissive", "EmissiveColor",
                     "Color", "Tint", "Opacity"}


def register(srv: Server, app: App) -> None:
    link = game.GameLink(app.game_win64)

    @srv.tool("game_query", """
Read-only queries into the RUNNING GAME through HT Reload's command file (the game must run with
HT Reload installed). Commands: objects <name text> [max], obj <address>, mem <address> [bytes],
names <text> [max], refs <address>, arrayrefs <address>, functions <class>, props <class|struct>
[text], plan [filter], shadowed, leftover (see E:\\HT Reload\\src\\explore.h). Commands that change
the game (reload, unmount, gc, renameload, calltest) are refused.""",
              {"commands": STR_LIST}, ["commands"])
    def game_query(commands: list):
        try:
            pairs = link.ask(commands)
        except game.GameError as e:
            raise ToolError(str(e))
        return {"answers": [{"command": c, "answer": a if len(a) < 30000 else a[:30000] + "\n... (cut)"}
                            for c, a in pairs]}

    @srv.tool("game_mesh_materials", """
What a character on the field in the RUNNING GAME really shows: every material slot of its mesh
component with the material object (dynamic or not, its outer), the parent material, and the
texture, scalar and vector parameter values set on it. `character`: part of the actor's name
(e.g. "090_elyms"); `slots` limits the slots read. Slot names and parameter names come from the
connected editor when available (`parameter_names` adds more). Read-only (HT Reload).""",
              {"character": STR, "slots": INT_LIST, "parameter_names": STR_LIST}, ["character"])
    def game_mesh_materials(character: str, slots: list | None = None, parameter_names: list | None = None):
        reader = game.MeshMaterialReader(link)
        try:
            result = reader.read(character, slots)
        except game.GameError as e:
            raise ToolError(str(e))
        notes = []
        candidates = set(COMMON_PARAMETERS) | set(parameter_names or [])
        parents = sorted({row.get("parent_path") for ch in result["characters"] for row in ch["slots"]
                          if row.get("parent_path")} |
                         {f"{row['outer']}.{row['material']}" for ch in result["characters"] for row in ch["slots"]
                          if row["class"] == "MaterialInstanceConstant"})
        editor_ok = True
        try:
            for names in app.call("material_parameter_names", {"paths": parents}, timeout=120,
                                  start_if_needed=False).values():
                candidates |= set(names)
        except ToolError as e:
            editor_ok = False
            notes.append(f"parameter and slot names from the editor are missing ({str(e).splitlines()[0][:160]})")
        ids = game.name_ids(result)
        try:
            game.rename_parameters(result, reader.resolve_names(ids, candidates))
        except game.GameError as e:
            notes.append(f"parameter names not resolved: {e}")
        if editor_ok:
            for ch in result["characters"]:
                if not ch.get("mesh"):
                    continue
                try:
                    mesh = app.call("mesh_slots", {"path": ch["mesh"]}, start_if_needed=False)
                    names = {s["index"]: s["slot_name"] for s in mesh["slots"]}
                    for row in ch["slots"]:
                        if row["index"] in names:
                            row["slot_name"] = names[row["index"]]
                except ToolError as e:
                    notes.append(f"slot names not read from the editor: {e}")
        for ch in result["characters"]:
            for row in ch["slots"]:
                row.pop("parent_path", None)
        if any(k.startswith("name#") for ch in result["characters"] for row in ch["slots"]
               for d in ("textures", "scalars", "vectors") for k in row.get(d, {})):
            notes.append("name#0x... are parameter names not among the candidates; pass parameter_names")
        if notes:
            result["notes"] = sorted(set(notes))
        return result
