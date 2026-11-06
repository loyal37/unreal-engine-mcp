"""blueprint_graph: read Blueprint / Anim Blueprint / plugin node graphs from their T3D export."""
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
pin's value (e.g. function=SetMaterial, group_by_pin=ElementIndex). details adds positions and
output links.""",
              {"path": STR, "graph": STR, "function": STR, "variable": STR, "event": STR, "kind": STR,
               "pin_value": STR, "text": STR, "reachable_from": STR, "group_by_pin": STR, "details": BOOL,
               "limit": INT}, ["path"])
    def blueprint_graph(path: str, graph: str | None = None, function: str | None = None,
                        variable: str | None = None, event: str | None = None, kind: str | None = None,
                        pin_value: str | None = None, text: str | None = None, reachable_from: str | None = None,
                        group_by_pin: str | None = None, details: bool = False, limit: int = 150):
        out_dir = str(app.link.work_dir / "graphs")
        if not graph:
            listing = app.call("export_graphs", {"path": path, "out_dir": out_dir, "graphs": []}, timeout=120)
            return {"asset": listing["asset"], "class": listing["class"], "graphs": listing["graphs"],
                    "hint": "pass graph=<name> to read one"}
        exported = app.call("export_graphs", {"path": path, "out_dir": out_dir, "graphs": [graph]}, timeout=600)
        info = exported["files"][0]
        try:
            g = t3d.parse_graph(t3d.read_text(info["file"]))
        finally:
            try:
                os.remove(info["file"])
            except OSError:
                pass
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
