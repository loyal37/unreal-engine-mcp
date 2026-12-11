"""Inspect Blueprint graphs and edit them through their Unreal graph schema."""
from __future__ import annotations

import collections
import os

from . import t3d
from .app import App
from .mcp_stdio import Server, ToolError

STR = {"type": "string"}
BOOL = {"type": "boolean"}
INT = {"type": "integer"}


def register(srv: Server, app: App) -> None:
    @srv.tool("blueprint_graph", """
Reads a node graph of a Blueprint, Anim Blueprint or plugin graph asset (from its T3D export, so
every node class works): nodes with their function / variable / event, input pin values and links,
and the exec order. Only nodes really in the graph are used (deleted copies kept by the undo
history are ignored). Without `graph`, lists the asset's graphs.
Filters (case-insensitive substrings): function, variable, event, kind, text; pin_value matches a
pin's default value or default object exactly/partly. reachable_from: an event name; keeps only
the nodes it executes, in execution order. group_by_pin: count the matched nodes by that input
pin's value (e.g. function=SetMaterial, group_by_pin=ElementIndex). details adds positions, pin
names and IDs, and their links.""",
              {"path": STR, "graph": STR, "function": STR, "variable": STR, "event": STR, "kind": STR,
               "pin_value": STR, "text": STR, "reachable_from": STR, "group_by_pin": STR, "details": BOOL,
               "limit": INT}, ["path"])
    def blueprint_graph(path: str, graph: str | None = None, function: str | None = None,
                        variable: str | None = None, event: str | None = None, kind: str | None = None,
                        pin_value: str | None = None, text: str | None = None, reachable_from: str | None = None,
                        group_by_pin: str | None = None, details: bool = False, limit: int = 150):
        if not graph:
            listing = app.call("export_graphs", {"path": path, "out_dir": _out_dir(app), "graphs": []}, timeout=120)
            return {"asset": listing["asset"], "class": listing["class"], "graphs": listing["graphs"],
                    "hint": "pass graph=<name> to read one"}
        exported, g = _read_graph(app, path, graph)
        if reachable_from:
            starts = t3d.find_event(g, reachable_from)
            if not starts:
                events = sorted({n.event for n in g.nodes.values() if n.event})
                raise ToolError(f"no event {reachable_from!r} in {graph}; events: {events}")
            order: list[str] = []
            for s in starts:
                order.extend(n for n in t3d.reachable(g, s) if n not in order)
            candidates = [g.nodes[n] for n in order]
        else:
            candidates = list(g.nodes.values())
        hits = [n for n in candidates if t3d.matches(n, function, variable, event, kind, pin_value, text)]
        result: dict = {"asset": exported["asset"], "graph": graph, "nodes_in_graph": len(g.nodes),
                        "ignored_objects": g.other_objects, "matched": len(hits)}
        if reachable_from:
            result["reachable_from"] = reachable_from
            result["executed_nodes"] = len(candidates)
        kinds = collections.Counter(n.function or n.variable or n.event or n.kind for n in hits)
        result["by_name"] = dict(kinds.most_common(40))
        if group_by_pin:
            groups: collections.Counter = collections.Counter()
            for n in hits:
                p = n.pin(group_by_pin)
                if p is None:
                    continue
                if p.links:
                    groups["(linked)"] += 1
                else:
                    groups[(p.default_object or p.default or "").rsplit(".", 1)[-1].strip("'\"") or "(empty)"] += 1
            result["groups"] = dict(sorted(groups.items(), key=lambda kv: (len(kv[0]), kv[0])))
        result["nodes"] = [t3d.summarize(g, n, details) for n in hits[:limit]]
        if len(hits) > limit:
            result["truncated"] = f"{len(hits) - limit} more nodes; narrow the filters or raise limit"
        return result

    @srv.tool("blueprint_graph_actions", """
Lists node actions offered by Unreal for a Blueprint or Anim Blueprint graph. Search by label,
category, node class or reference (such as a function name). Use an action ID with
blueprint_edit_graph to pick the exact variant. Requires UEMcpTools 0.2.0 or newer.""",
              {"path": STR, "graph": STR, "query": STR, "limit": INT}, ["path", "graph"])
    def blueprint_graph_actions(path: str, graph: str, query: str = "", limit: int = 50):
        return app.call("graph_actions", {"path": path, "graph": graph, "query": query, "limit": limit}, timeout=120)

    @srv.tool("blueprint_edit_graph", """
Edits a Blueprint or Anim Blueprint graph as one undoable batch. Uses normal Unreal node actions
and schema validation. Compiles by default and rolls back on failure. Does not save.
Operations:
 {"op":"add","action":"<action ID or unique node class>","alias":"a","pos":[x,y],"props":{"Node.Field":"Unreal text"}}
 {"op":"remove","node":"<node name or alias>"}
 {"op":"connect","from":{"node":"a","pin":"Out"},"to":{"node":"b","pin":"In"},"replace":false}
 {"op":"disconnect","from":{"node":"a","pin":"Out"},"to":{"node":"b","pin":"In"}}
 {"op":"set","node":"a","props":{"Node.Field":"Unreal text"}}
 {"op":"set_pin_default","node":"a","pin":"In","value":"Unreal text"}
 {"op":"move","node":"a","pos":[x,y]}
Names or pin IDs come from blueprint_graph with details=true. An alias names a new node for later
operations in this batch. Connect preserves existing wires unless replace=true. Requires
UEMcpTools 0.2.0 or newer.""",
              {"path": STR, "graph": STR, "operations": {"type": "array", "items": {"type": "object"}},
               "compile": BOOL}, ["path", "graph", "operations"], read_only=False, destructive=True)
    def blueprint_edit_graph(path: str, graph: str, operations: list, compile: bool = True):
        if not graph or not isinstance(operations, list) or not operations or not all(isinstance(o, dict) for o in operations):
            raise ToolError("Provide a graph and a non-empty array of graph operations.")
        return app.call("edit_graph", {"path": path, "graph": graph, "operations": operations, "compile": compile},
                        timeout=240)

    @srv.tool("blueprint_remove_nodes", """
Removes nodes from a Blueprint / Anim Blueprint graph as ONE undo step (not saved). `comments`:
exact comment texts; each such comment box goes with every node inside it, except engine events,
the Sequence an event runs directly, and other comments (several generated groups hang on those).
`nodes`: node ids as blueprint_graph shows them. orphans (default true): also take nodes outside
the boxes whose every link goes to removed nodes (they would be left unconnected; generators
sometimes place nodes past their comment box); they are listed. Without apply=true nothing
changes: the result says what would go, what stays, and which links to remaining nodes would be
cut. With apply the Blueprint is compiled afterwards (compile=false to skip). Needs the UEMcpTools
editor plugin.""",
              {"path": STR, "graph": STR, "comments": {"type": "array", "items": STR},
               "nodes": {"type": "array", "items": STR}, "orphans": BOOL, "apply": BOOL, "compile": BOOL},
              ["path"], read_only=False, destructive=True)
    def blueprint_remove_nodes(path: str, graph: str = "EventGraph", comments: list | None = None,
                               nodes: list | None = None, orphans: bool = True, apply: bool = False,
                               compile: bool = True):
        if not comments and not nodes:
            raise ToolError("give comments and/or nodes")
        exported, g = _read_graph(app, path, graph)
        plan = t3d.group_removal(g, list(comments or []), list(nodes or []), orphans)
        if plan["missing_comments"] or plan["missing_nodes"]:
            found = sorted({n.comment for n in g.nodes.values() if n.cls == t3d.COMMENT_CLASS and n.comment})
            raise ToolError(f"not in {graph}: comments {plan['missing_comments']}, nodes {plan['missing_nodes']}; "
                            f"comments in the graph: {found[:80]}")
        kinds = collections.Counter(g.nodes[n].function or g.nodes[n].variable or g.nodes[n].kind
                                    for n in plan["remove"])
        result = {"asset": exported["asset"], "graph": graph, "nodes_in_graph": len(g.nodes),
                  "remove": len(plan["remove"]), "by_name": dict(kinds.most_common(40)), "groups": plan["groups"],
                  "orphans": [f"{n} ({g.nodes[n].function or g.nodes[n].variable or g.nodes[n].kind})"
                              for n in plan["orphans"][:100]],
                  "links_cut": plan["links_cut"][:100]}
        if len(plan["links_cut"]) > 100:
            result["links_cut_more"] = len(plan["links_cut"]) - 100
        if not apply:
            result["applied"] = False
            result["hint"] = "nothing changed; pass apply=true to remove"
            return result
        done = app.call("remove_graph_nodes", {"path": path, "graph": graph, "names": plan["remove"],
                                                "compile": compile}, timeout=600)
        result["applied"] = True
        result["removed"] = len(done["removed"])
        result["compiled"] = done.get("compiled", False)
        result["note"] = "not saved; Ctrl+Z in the editor undoes the removal (one step)"
        return result


def _out_dir(app: App) -> str:
    return str(app.link.work_dir / "graphs")


def _read_graph(app: App, path: str, graph: str):
    exported = app.call("export_graphs", {"path": path, "out_dir": _out_dir(app), "graphs": [graph]}, timeout=600)
    info = exported["files"][0]
    try:
        g = t3d.parse_graph(t3d.read_text(info["file"]))
    finally:
        try:
            os.remove(info["file"])
        except OSError:
            pass
    return exported, g
