"""Exports node graphs as T3D and calls the UEMcpTools editor plugin for graph editing.

T3D carries every node with its pins, default values and links, also for node classes that are
not exposed to Python. The export also contains deleted nodes that the undo history keeps alive;
the server keeps only the nodes listed in the graph's own Nodes array.
"""
from __future__ import annotations

import json
import os
import re

import unreal

from .core import UserError, expose, load, transaction

MCP_LIBRARY = "UEMcpBlueprintLibrary"

COMPILER_GRAPH = re.compile(r"^ExecuteUbergraph_|__AnimFunc$")


def _graphs_of(asset) -> list:
    graphs = [g for g in unreal.ObjectIterator(unreal.EdGraph) if g.get_outer() == asset]
    if isinstance(asset, unreal.Blueprint):
        real = []
        for g in graphs:
            name = g.get_name()
            if COMPILER_GRAPH.search(name):
                continue
            try:
                found = unreal.BlueprintEditorLibrary.find_graph(asset, name)
            except Exception:  # noqa: BLE001
                found = None
            if found is not None and found == g:
                real.append(g)
        return real
    return graphs


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name)


@expose
def export_graphs(path: str, out_dir: str, graphs: list | None = None) -> dict:
    asset = load(path)
    available = _graphs_of(asset)
    if not available:
        raise UserError(f"{asset.get_path_name()} has no node graphs")
    by_name = {g.get_name(): g for g in available}
    if graphs is not None and len(graphs) == 0:  # names only
        return {"asset": asset.get_path_name(), "class": asset.get_class().get_name(), "graphs": sorted(by_name),
                "files": []}
    wanted = list(by_name) if graphs is None else list(graphs)
    missing = [n for n in wanted if n not in by_name]
    if missing:
        raise UserError(f"no graph {missing} in {asset.get_name()}; graphs: {sorted(by_name)}")
    os.makedirs(out_dir, exist_ok=True)
    files = []
    for name in wanted:
        target = os.path.join(out_dir, f"{_safe(asset.get_name())}__{_safe(name)}.t3d")
        task = unreal.AssetExportTask()
        task.set_editor_property("object", by_name[name])
        task.set_editor_property("filename", target)
        task.set_editor_property("exporter", unreal.ObjectExporterT3D())
        task.set_editor_property("automated", True)
        task.set_editor_property("prompt", False)
        task.set_editor_property("replace_identical", True)
        if not unreal.Exporter.run_asset_export_task(task):
            raise UserError(f"exporting graph {name} failed")
        files.append({"graph": name, "file": target, "bytes": os.path.getsize(target)})
    return {"asset": asset.get_path_name(), "class": asset.get_class().get_name(), "graphs": sorted(by_name),
            "files": files}


def _graph_library_call(path: str, graph: str, method: str, *args) -> dict:
    asset = load(path, unreal.Blueprint)
    lib = getattr(unreal, MCP_LIBRARY, None)
    fn = getattr(lib, method, None)
    if fn is None:
        raise UserError("This operation needs UEMcpTools 0.2.0 or newer loaded in Unreal Editor.")
    result = json.loads(str(fn(asset, graph, *args)))
    if not result.get("success"):
        errors = result.get("errors") or ["Unreal rejected the graph operation."]
        if result.get("rolled_back"):
            errors.append("The failed batch was rolled back.")
        raise UserError("\n".join(errors), result=result)
    result["asset"] = asset.get_path_name()
    return result


@expose
def graph_actions(path: str, graph: str, query: str = "", limit: int = 50) -> dict:
    return _graph_library_call(path, graph, "list_graph_actions", query, limit)


@expose
def edit_graph(path: str, graph: str, operations: list, compile: bool = True) -> dict:
    return _graph_library_call(path, graph, "edit_graph", json.dumps(operations, ensure_ascii=False), compile)


@expose
def remove_graph_nodes(path: str, graph: str, names: list, compile: bool = True) -> dict:
    """Removes nodes by name through the UEMcpTools editor plugin (Python cannot delete graph
    nodes). One undo step; all or nothing; not saved."""
    asset = load(path)
    if not isinstance(asset, unreal.Blueprint):
        raise UserError(f"{asset.get_path_name()} is a {asset.get_class().get_name()}, not a Blueprint")
    lib = getattr(unreal, MCP_LIBRARY, None)
    if lib is None:
        raise UserError(f"unreal.{MCP_LIBRARY} is not loaded: install the UEMcpTools editor plugin "
                        "(editor_plugin/UEMcpTools in the MCP repo; scripts/editor_plugin.py) and restart the editor")
    with transaction(f"MCP: remove {len(names)} nodes from {asset.get_name()}"):
        raw = lib.remove_graph_nodes(asset, graph, [str(n) for n in names])
    result = json.loads(str(raw))
    if not result.get("success"):
        detail = []
        if result.get("missing"):
            detail.append(f"not in the graph: {result['missing'][:20]}")
        if result.get("refused"):
            detail.append(f"cannot be deleted: {result['refused'][:20]}")
        raise UserError("; ".join((result.get("errors") or []) + detail), result=result)
    result["compiled"] = False
    if compile and result.get("removed"):
        unreal.BlueprintEditorLibrary.compile_blueprint(asset)
        result["compiled"] = True
    return result
