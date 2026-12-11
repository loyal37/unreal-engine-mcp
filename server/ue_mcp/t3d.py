"""Reads T3D exports of node graphs (Blueprint, Anim Blueprint, plugin graphs).

Only the nodes listed in the graph's own `Nodes(n)=` lines are kept: an export also contains
deleted nodes that the editor's undo history still holds, often several stacked copies.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

COMMENT_CLASS = "EdGraphNode_Comment"
COMMENT_DEFAULT_SIZE = (400, 100)  # UEdGraphNode_Comment constructor
# Entry nodes that several generated groups hang on; removing a group never takes them.
EVENT_CLASSES = {"K2Node_Event", "K2Node_ComponentBoundEvent", "K2Node_ActorBoundEvent", "K2Node_InputAction",
                 "K2Node_InputKey", "K2Node_InputAxisEvent", "K2Node_InputAxisKeyEvent", "K2Node_InputTouch",
                 "K2Node_EnhancedInputAction"}
UNDELETABLE_CLASSES = {"K2Node_FunctionEntry", "K2Node_FunctionResult", "K2Node_Tunnel", "AnimGraphNode_Root"}

_DECL = re.compile(r'^(\s*)Begin Object Class=(\S+) Name="([^"]+)"')
_DEF = re.compile(r'^(\s*)Begin Object Name="([^"]+)"')
_NODE_ENTRY = re.compile(r"^\s*Nodes\(\d+\)=\"?[^']*'([^']+)'")


@dataclass
class Pin:
    name: str
    id: str
    direction: str  # "in" / "out"
    category: str
    default: str | None = None
    default_object: str | None = None
    links: list[tuple[str, str]] = field(default_factory=list)  # (node name, pin id)


@dataclass
class Node:
    name: str
    cls: str
    props: dict[str, str] = field(default_factory=dict)
    pins: list[Pin] = field(default_factory=list)

    @property
    def kind(self) -> str:
        return self.cls.replace("K2Node_", "").replace("AnimGraphNode_", "Anim:")

    def ref(self, key: str) -> str | None:
        raw = self.props.get(key)
        if not raw:
            return None
        m = re.search(r'MemberName="([^"]+)"', raw)
        return m.group(1) if m else None

    @property
    def function(self) -> str | None:
        return self.ref("FunctionReference")

    @property
    def function_owner(self) -> str | None:
        raw = self.props.get("FunctionReference") or ""
        m = re.search(r"MemberParent=[^']*'([^']+)'", raw)
        return m.group(1).rsplit(".", 1)[-1] if m else None

    @property
    def variable(self) -> str | None:
        return self.ref("VariableReference")

    @property
    def event(self) -> str | None:
        return _unquote(self.props.get("CustomFunctionName")) or self.ref("EventReference")

    @property
    def comment(self) -> str | None:
        return _unquote(self.props.get("NodeComment"))

    @property
    def pos(self) -> list[int]:
        return [int(self.props.get("NodePosX", 0) or 0), int(self.props.get("NodePosY", 0) or 0)]

    @property
    def size(self) -> list[int]:
        """Width and height as saved (comment boxes); T3D leaves out values equal to the default."""
        dw, dh = COMMENT_DEFAULT_SIZE if self.cls == COMMENT_CLASS else (0, 0)
        w, h = self.props.get("NodeWidth"), self.props.get("NodeHeight")
        return [int(w) if w else dw, int(h) if h else dh]

    def pin(self, name: str) -> Pin | None:
        return next((p for p in self.pins if p.name == name), None)


@dataclass
class Graph:
    name: str
    nodes: dict[str, Node]
    other_objects: int  # declared in the export but not in the graph (deleted, kept by undo)


def read_text(path: str) -> str:
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16")
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if len(raw) > 1 and raw[1:2] == b"\x00":
        return raw.decode("utf-16-le", errors="replace")
    return raw.decode("utf-8", errors="replace")


def _unquote(v: str | None) -> str | None:
    if v is None:
        return None
    v = v.strip()
    if len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        return v[1:-1]
    return v


def _field(s: str, key: str) -> str | None:
    m = re.search(r"(?:^|,)" + re.escape(key) + r'=("(?:[^"\\]|\\.)*"|[^,)]*)', s)
    return _unquote(m.group(1)) if m else None


def parse_pin(line: str) -> Pin | None:
    m = re.search(r"CustomProperties Pin \((.*)\)\s*$", line)
    if not m:
        return None
    s = m.group(1)
    name = _field(s, "PinName") or ""
    links = []
    lm = re.search(r"LinkedTo=\(([^)]*)\)", s)
    if lm:
        for tok in lm.group(1).split(","):
            parts = tok.strip().split(" ")
            if len(parts) == 2:
                links.append((parts[0], parts[1]))
    default_object = _field(s, "DefaultObject")
    if default_object in ("None", ""):
        default_object = None
    return Pin(name=name, id=_field(s, "PinId") or "", direction="out" if _field(s, "Direction") == "EGPD_Output" else "in",
               category=_field(s, "PinType.PinCategory") or "", default=_field(s, "DefaultValue"),
               default_object=default_object, links=links)


def parse_graph(text: str) -> Graph:
    lines = text.splitlines()
    classes: dict[str, str] = {}
    live: list[str] = []
    graph_name = ""
    depth = 0
    for ln in lines:  # pass 1: declarations, graph-level Nodes list
        m = _DECL.match(ln)
        if m:
            depth += 1
            if depth == 1:
                graph_name = m.group(3)
            elif depth == 2:
                classes[m.group(3)] = m.group(2).rsplit(".", 1)[-1]
            continue
        if _DEF.match(ln):
            depth += 1
            continue
        if ln.strip().startswith("End Object"):
            depth -= 1
            continue
        if depth == 1:
            nm = _NODE_ENTRY.match(ln)
            if nm:
                live.append(nm.group(1))
    wanted = set(live)
    nodes: dict[str, Node] = {}
    current: Node | None = None
    depth = 0
    for ln in lines:  # pass 2: bodies of the live nodes (depth 2 definitions)
        if _DECL.match(ln) or _DEF.match(ln):
            depth += 1
            m = _DEF.match(ln)
            if m and depth == 2 and m.group(2) in wanted:
                current = Node(name=m.group(2), cls=classes.get(m.group(2), "?"))
            continue
        if ln.strip().startswith("End Object"):
            if depth == 2 and current is not None:
                nodes[current.name] = current
                current = None
            depth -= 1
            continue
        if current is None or depth != 2:
            continue
        s = ln.strip()
        if s.startswith("CustomProperties Pin "):
            pin = parse_pin(s)
            if pin:
                current.pins.append(pin)
        elif "=" in s:
            key, _, value = s.partition("=")
            current.props.setdefault(key, value)
    ordered = {n: nodes[n] for n in live if n in nodes}
    return Graph(name=graph_name, nodes=ordered, other_objects=max(0, len(classes) - len(ordered)))


# ---------------------------------------------------------------------------- queries
def exec_next(graph: Graph, node: Node) -> list[str]:
    out = []
    for p in node.pins:
        if p.direction == "out" and p.category == "exec":
            out.extend(target for target, _ in p.links if target in graph.nodes)
    return out


def reachable(graph: Graph, start: str) -> list[str]:
    """Nodes executed from `start`, depth first in pin order (the order Blueprint runs them)."""
    order, seen, stack = [], set(), [start]
    while stack:
        n = stack.pop()
        if n in seen or n not in graph.nodes:
            continue
        seen.add(n)
        order.append(n)
        stack.extend(reversed(exec_next(graph, graph.nodes[n])))
    return order


def find_event(graph: Graph, name: str) -> list[str]:
    return [n for n, node in graph.nodes.items() if (node.event or "").lower() == name.lower()]


def pin_label(graph: Graph, node_name: str, pin_id: str) -> str:
    node = graph.nodes.get(node_name)
    if node is None:
        return node_name
    pin = next((p for p in node.pins if p.id == pin_id), None)
    return f"{node_name}.{pin.name}" if pin else node_name


def summarize(graph: Graph, node: Node, details: bool = False) -> dict:
    d: dict = {"id": node.name, "kind": node.kind}
    for key, value in (("function", node.function), ("of", node.function_owner), ("variable", node.variable),
                       ("event", node.event), ("comment", node.comment)):
        if value:
            d[key] = value
    if details:
        d["class"] = node.cls
        d["pos"] = node.pos
        pins = []
        for p in node.pins:
            pin = {"id": p.id, "name": p.name, "direction": p.direction, "category": p.category}
            if p.links:
                pin["links"] = [{"node": name, "pin": pin_id} for name, pin_id in p.links]
            if p.default is not None:
                pin["default"] = p.default
            if p.default_object:
                pin["default_object"] = p.default_object
            pins.append(pin)
        d["pins"] = pins
    inputs = {}
    for p in node.pins:
        if p.direction != "in" or p.category == "exec" or p.name == "self" and not p.links:
            continue
        if p.links:
            inputs[p.name] = "<- " + ", ".join(pin_label(graph, n, i) for n, i in p.links)
        elif p.default_object:
            inputs[p.name] = p.default_object.rsplit(".", 1)[-1].strip("'\"")
        elif p.default not in (None, "") and (details or p.default not in ("0", "0.0", "false", "False", "None")):
            inputs[p.name] = p.default
    if inputs:
        d["inputs"] = inputs
    nxt = exec_next(graph, node)
    if nxt:
        d["then"] = nxt
    if details:
        outs = {p.name: [pin_label(graph, n, i) for n, i in p.links] for p in node.pins
                if p.direction == "out" and p.category != "exec" and p.links}
        if outs:
            d["outputs"] = outs
        props = {k: v for k, v in node.props.items() if k not in _STANDARD_PROPS}
        if props:
            d["props"] = {k: (v if len(v) <= 400 else v[:400] + "...") for k, v in props.items()}
    return d


_STANDARD_PROPS = {"NodePosX", "NodePosY", "NodeGuid", "NodeWidth", "NodeHeight", "FunctionReference", "VariableReference",
                   "EventReference", "CustomFunctionName", "NodeComment", "bCommentBubbleVisible", "ErrorType",
                   "ErrorMsg", "bOverrideFunction", "bIsPureFunc", "bIsConstFunc"}


def comments_with_text(graph: Graph, text: str) -> list[Node]:
    return [n for n in graph.nodes.values() if n.cls == COMMENT_CLASS and (n.comment or "") == text]


def nodes_in_box(graph: Graph, comment: Node) -> list[str]:
    """Nodes whose saved position lies inside the comment box. Comment membership itself is not
    saved; this is how the HT generators find a generated group again."""
    x, y = comment.pos
    w, h = comment.size
    return [n.name for n in graph.nodes.values()
            if n is not comment and x <= n.pos[0] <= x + w and y <= n.pos[1] <= y + h]


def is_shared_entry(graph: Graph, node: Node) -> bool:
    """Comments, engine events (custom events are not), function entry/result nodes, and a
    Sequence that an event runs directly (the dispatch generated groups attach to)."""
    if node.cls == COMMENT_CLASS or node.cls in EVENT_CLASSES or node.cls in UNDELETABLE_CLASSES:
        return True
    if node.cls == "K2Node_ExecutionSequence":
        for p in node.pins:
            if p.direction == "in" and p.category == "exec":
                for src, _ in p.links:
                    s = graph.nodes.get(src)
                    if s is not None and s.cls in EVENT_CLASSES:
                        return True
    return False


def group_removal(graph: Graph, comments: list[str], names: list[str], orphans: bool = True) -> dict:
    """What removing these comment groups and named nodes takes: each comment box with the nodes
    inside it except shared entry nodes, plus the named nodes. With `orphans`, also every node
    outside them whose links all go to removed nodes (it would be left with no links at all;
    generators sometimes place nodes past their own comment box). Also lists links from removed
    nodes to nodes that stay (other than the shared entries), which would be cut."""
    remove: list[str] = []
    groups, missing_comments, missing_nodes = [], [], []
    for text in comments:
        found = comments_with_text(graph, text)
        if not found:
            missing_comments.append(text)
            continue
        for c in found:
            inside = nodes_in_box(graph, c)
            kept = [n for n in inside if is_shared_entry(graph, graph.nodes[n])]
            taken = [n for n in inside if n not in kept]
            groups.append({"comment": text, "id": c.name, "nodes": len(taken),
                           "kept": [f"{n} ({graph.nodes[n].kind})" for n in kept]})
            for n in [c.name] + taken:
                if n not in remove:
                    remove.append(n)
    for n in names:
        if n not in graph.nodes:
            missing_nodes.append(n)
        elif n not in remove:
            remove.append(n)
    taken_set = set(remove)
    orphaned: list[str] = []
    if orphans:
        # Connected pieces of the remaining graph (shared entries count as staying) whose links
        # to anything outside the piece all go to removed nodes.
        def links(name):
            return [o for p in graph.nodes[name].pins for o, _ in p.links if o in graph.nodes]
        free = [n for n, node in graph.nodes.items() if n not in taken_set and not is_shared_entry(graph, node)]
        free_set, seen = set(free), set()
        for start in free:
            if start in seen:
                continue
            piece, stack = [], [start]
            seen.add(start)
            while stack:
                n = stack.pop()
                piece.append(n)
                for o in links(n):
                    if o in free_set and o not in seen:
                        seen.add(o)
                        stack.append(o)
            members = set(piece)
            outside = [o for n in piece for o in links(n) if o not in members]
            if outside and all(o in taken_set for o in outside):
                ordered = [n for n in graph.nodes if n in members]
                orphaned.extend(ordered)
        taken_set.update(orphaned)
        remove.extend(orphaned)
    cut = []
    for n in remove:
        for p in graph.nodes[n].pins:
            for other, pid in p.links:
                o = graph.nodes.get(other)
                if o is None or other in taken_set or is_shared_entry(graph, o):
                    continue
                cut.append(f"{n}.{p.name} -> {pin_label(graph, other, pid)}")
    return {"remove": remove, "groups": groups, "orphans": orphaned, "missing_comments": missing_comments,
            "missing_nodes": missing_nodes, "links_cut": cut}


def matches(node: Node, function=None, variable=None, event=None, kind=None, pin_value=None, text=None) -> bool:
    def has(value, wanted):
        return wanted is None or (value is not None and wanted.lower() in value.lower())
    if not (has(node.function, function) and has(node.variable, variable) and has(node.event, event)
            and has(node.kind, kind)):
        return False
    if pin_value is not None:
        pv = pin_value.lower()
        if not any((p.default or "").lower() == pv or pv in (p.default_object or "").lower() for p in node.pins):
            return False
    if text is not None:
        t = text.lower()
        if t not in node.name.lower() and not any(t in str(v).lower() for v in node.props.values()) and \
                not any(t in (p.default or "").lower() or t in (p.default_object or "").lower() for p in node.pins):
            return False
    return True
