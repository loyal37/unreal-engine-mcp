"""Read-only look into the running game through HT Reload's command file.

HT Reload (E:\\HT Reload) is an ASI plugin in the game. It runs the lines of
`HTReload.cmd.txt` (next to it in the game's Win64 folder) within about a second, writes the
answers to `HTReload.out.txt` and logs `Command done: <line>` for each. Only its read-only
queries are allowed here. Offsets are always asked from the game's reflection (`props`), never
assumed.
"""
from __future__ import annotations

import os
import re
import struct
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from .machine_lock import LockTimeout, MachineLock

DEFAULT_WIN64 = r"F:\Neverness To Everness\Client\WindowsNoEditor\HT\Binaries\Win64"
READ_ONLY = {"objects", "obj", "mem", "names", "refs", "arrayrefs", "functions", "props", "plan", "shadowed",
             "leftover", "vtable", "strref", "astrref", "callers", "code"}


class GameError(Exception):
    pass


def game_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq HTGame.exe", "/NH"], capture_output=True, text=True).stdout
    return "HTGame.exe" in out


class GameLink:
    def __init__(self, win64: str | os.PathLike = DEFAULT_WIN64, running=game_running):
        self.win64 = Path(win64)
        self._running = running

    def _read_shared(self, name: str, start: int = 0) -> str:
        p = self.win64 / name
        try:
            with open(p, "rb") as f:
                f.seek(start)
                return f.read().decode("utf-8", errors="replace")
        except FileNotFoundError:
            return ""

    def ask(self, lines: list[str], timeout: float = 90.0) -> list[tuple[str, str]]:
        """Runs read-only commands; returns (command line, answer) pairs in order."""
        lines = [ln.strip() for ln in lines if ln.strip()]
        for ln in lines:
            if ln.split()[0] not in READ_ONLY:
                raise GameError(f"refused: {ln.split()[0]!r} is not one of HT Reload's read-only queries")
        if not lines:
            return []
        if not self._running():
            raise GameError("the game (HTGame.exe) is not running")
        log = self.win64 / "HTReload.log"
        if not log.is_file():
            raise GameError(f"HT Reload is not installed in {self.win64} (no HTReload.log)")
        lock = MachineLock("ue-mcp-game-commands")
        try:
            with lock.hold(timeout):
                start = log.stat().st_size
                (self.win64 / "HTReload.cmd.txt").write_bytes(("\r\n".join(lines) + "\r\n").encode("utf-8"))
                deadline = time.monotonic() + timeout
                while self._read_shared("HTReload.log", start).count("Command done:") < len(lines):
                    if time.monotonic() > deadline:
                        raise GameError(f"HT Reload did not answer within {timeout:.0f} s")
                    if not self._running():
                        raise GameError("the game exited while the commands were running")
                    time.sleep(0.3)
                time.sleep(0.2)
                text = self._read_shared("HTReload.out.txt")
        except LockTimeout:
            raise GameError("another game query is still running")
        return split_answers(text)


def split_answers(text: str) -> list[tuple[str, str]]:
    out = []
    for block in re.split(r"^### ", text, flags=re.M):
        if not block.strip():
            continue
        head, _, body = block.partition("\n")
        out.append((head.strip(), body.rstrip()))
    return out


# ---------------------------------------------------------------------------- parsers
@dataclass
class ObjectRow:
    address: int
    cls: str
    path: str

    @property
    def name(self) -> str:
        return re.split(r"[.:]", self.path)[-1]


def parse_objects(text: str) -> list[ObjectRow]:
    rows = []
    for ln in text.splitlines():
        m = re.match(r"^(0x[0-9a-fA-F]+)\s{2}(\S+)\s{2}(\S+)\s{2}flags", ln)
        if m:
            rows.append(ObjectRow(int(m.group(1), 16), m.group(2), m.group(3)))
    return rows


@dataclass
class Word:
    offset: int
    value: int
    note: str = ""

    @property
    def object(self) -> tuple[str, str] | None:
        m = re.match(r"object (\S+) (\S+)", self.note)
        return (m.group(1), m.group(2)) if m else None


def parse_mem(text: str) -> list[Word]:
    words = []
    for ln in text.splitlines():
        m = re.match(r"^\+([0-9a-fA-F]+)\s{2}([0-9a-fA-F]{16})\s{0,2}(.*)$", ln)
        if m:
            words.append(Word(int(m.group(1), 16), int(m.group(2), 16), m.group(3).strip()))
    return words


def words_to_bytes(words: list[Word]) -> bytes:
    return b"".join(w.value.to_bytes(8, "little") for w in sorted(words, key=lambda w: w.offset))


@dataclass
class Prop:
    owner: str
    offset: int
    type: str
    name: str
    size: int


def parse_props(text: str) -> list[Prop]:
    props, owner = [], ""
    for ln in text.splitlines():
        if ln.startswith("== "):
            owner = ln[3:].strip()
            continue
        m = re.match(r"^\+(0x[0-9a-fA-F]+)\s+(\S+)\s+(\S+)\s+size (0x[0-9a-fA-F]+)", ln)
        if m:
            props.append(Prop(owner, int(m.group(1), 16), m.group(2), m.group(3), int(m.group(4), 16)))
    return props


def prop_offset(props: list[Prop], name: str) -> int:
    for p in props:
        if p.name == name:
            return p.offset
    raise GameError(f"the game's reflection has no property {name}")


def struct_stride(props: list[Prop]) -> int:
    own = [p for p in props if p.owner == props[0].owner] if props else []
    if not own:
        raise GameError("struct layout not found")
    end = max(p.offset + p.size for p in own)
    align = 8 if any(p.size == 8 and p.type in ("ObjectProperty", "ObjectPtrProperty", "ClassProperty") for p in own) else 4
    return (end + align - 1) // align * align


def parse_names(text: str) -> dict[int, str]:
    out = {}
    for ln in text.splitlines():
        m = re.match(r"^(0x[0-9a-fA-F]+)\s{2}(.+)$", ln)
        if m:
            out[int(m.group(1), 16)] = m.group(2)
    return out


# ---------------------------------------------------------------------------- mesh materials
@dataclass
class ParamLayout:
    stride: int
    value_offset: int


@dataclass
class SlotMaterial:
    index: int
    address: int
    cls: str
    path: str
    parent: str | None = None
    textures: dict = field(default_factory=dict)
    scalars: dict = field(default_factory=dict)
    vectors: dict = field(default_factory=dict)


def short(path: str | None) -> str | None:
    if not path:
        return path
    return re.split(r"[.:]", path)[-1]


class MeshMaterialReader:
    """Reads the override materials of a character's mesh component and their parameters."""

    def __init__(self, link: GameLink):
        self.link = link

    def _ask_map(self, lines: list[str]) -> dict[str, str]:
        return dict(self.link.ask(lines))

    def read(self, character: str, slots: list[int] | None = None) -> dict:
        # Actor instances are named <BlueprintClass>_<n> and their class ends in _C; searching for
        # "<text>_C" skips the hundreds of textures and dynamic materials that share the text.
        needle = character if character.lower().endswith("_c") else character + "_C"
        r1 = self._ask_map([f"objects {needle} 400", "props Character Mesh", "props MeshComponent OverrideMaterials",
                            "props SkinnedMeshComponent SkeletalMesh", "props MaterialInstance Parent",
                            "props MaterialInstance TextureParameterValues", "props MaterialInstance ScalarParameterValues",
                            "props MaterialInstance VectorParameterValues", "props TextureParameterValue",
                            "props ScalarParameterValue", "props VectorParameterValue"])
        actors = [o for o in parse_objects(r1[f"objects {needle} 400"])
                  if ".PersistentLevel." in o.path and o.cls.endswith("_C") and o.name.startswith(o.cls[:-2])
                  and "Default__" not in o.path]
        if not actors:
            raise GameError(f"no character on the field matches {character!r} (looked for level actors whose name contains it)")
        mesh_off = prop_offset(parse_props(r1["props Character Mesh"]), "Mesh")
        over_off = prop_offset(parse_props(r1["props MeshComponent OverrideMaterials"]), "OverrideMaterials")
        skel_off = prop_offset(parse_props(r1["props SkinnedMeshComponent SkeletalMesh"]), "SkeletalMesh")
        parent_off = prop_offset(parse_props(r1["props MaterialInstance Parent"]), "Parent")
        arr_off = {k: prop_offset(parse_props(r1[f"props MaterialInstance {k}ParameterValues"]), f"{k}ParameterValues")
                   for k in ("Texture", "Scalar", "Vector")}
        layouts = {}
        for k in ("Texture", "Scalar", "Vector"):
            props = parse_props(r1[f"props {k}ParameterValue"])
            layouts[k] = ParamLayout(struct_stride(props), prop_offset(props, "ParameterValue"))

        results = []
        for actor in actors:
            comp_words = parse_mem(self._ask_map([f"mem {hex(actor.address + mesh_off)} 8"])[f"mem {hex(actor.address + mesh_off)} 8"])
            if not comp_words or not comp_words[0].value:
                continue
            comp = comp_words[0].value
            comp_path = comp_words[0].object[1] if comp_words[0].object else hex(comp)
            q_arr, q_mesh = f"mem {hex(comp + over_off)} 16", f"mem {hex(comp + skel_off)} 8"
            r2 = self._ask_map([q_arr, q_mesh])
            arr = parse_mem(r2[q_arr])
            mesh_word = parse_mem(r2[q_mesh])
            data, count = arr[0].value, arr[1].value & 0xFFFFFFFF
            q_slots = f"mem {hex(data)} {count * 8}"
            slot_words = parse_mem(self._ask_map([q_slots])[q_slots]) if count else []
            mats = []
            for w in slot_words:
                idx = w.offset // 8
                if slots is not None and idx not in slots:
                    continue
                obj = w.object
                mats.append(SlotMaterial(idx, w.value, obj[0] if obj else "?", obj[1] if obj else hex(w.value)))
            self._read_parameters(mats, parent_off, arr_off, layouts)
            results.append({
                "actor": actor.path,
                "component": comp_path,
                "mesh": mesh_word[0].object[1] if mesh_word and mesh_word[0].object else None,
                "slot_count": count,
                "slots": [self._row(m) for m in mats],
            })
        if not results:
            raise GameError("found the character but not its mesh component")
        return {"characters": results}

    @staticmethod
    def _row(m: SlotMaterial) -> dict:
        row = {"index": m.index, "material": short(m.path), "class": m.cls, "outer": m.path.rsplit(".", 1)[0]}
        if m.parent:
            row["parent"] = short(m.parent)
            row["parent_path"] = m.parent
        for k in ("textures", "scalars", "vectors"):
            if getattr(m, k):
                row[k] = getattr(m, k)
        return row

    def _read_parameters(self, mats: list[SlotMaterial], parent_off: int, arr_off: dict, layouts: dict) -> None:
        instances = [m for m in mats if "MaterialInstance" in m.cls]
        if not instances:
            return
        lines = []
        for m in instances:
            lines.append(f"mem {hex(m.address + parent_off)} 8")
            for k in ("Texture", "Scalar", "Vector"):
                lines.append(f"mem {hex(m.address + arr_off[k])} 16")
        answers = self._ask_map(lines)
        arrays = []  # (material, kind, data, count)
        for m in instances:
            pw = parse_mem(answers[f"mem {hex(m.address + parent_off)} 8"])
            if pw and pw[0].object:
                m.parent = pw[0].object[1]
            for k in ("Texture", "Scalar", "Vector"):
                aw = parse_mem(answers[f"mem {hex(m.address + arr_off[k])} 16"])
                if len(aw) >= 2 and aw[0].value and (aw[1].value & 0xFFFFFFFF):
                    arrays.append((m, k, aw[0].value, min(aw[1].value & 0xFFFFFFFF, 64)))
        if not arrays:
            return
        lines = [f"mem {hex(data)} {count * layouts[k].stride + 8}" for (_m, k, data, count) in arrays]
        answers = self._ask_map(lines)
        raw_values = []  # (material, kind, name id, value)
        for (m, k, data, count), line in zip(arrays, lines):
            words = parse_mem(answers[line])
            blob = words_to_bytes(words)
            notes = {w.offset: w.note for w in words}
            lay = layouts[k]
            for i in range(count):
                base = i * lay.stride
                if base + lay.stride > len(blob):
                    break
                name_id = struct.unpack_from("<I", blob, base)[0]
                association = blob[base + 8]
                if association != 2:  # global parameters only (EMaterialParameterAssociation::GlobalParameter)
                    continue
                at = base + lay.value_offset
                if k == "Texture":
                    note = notes.get(at, "")
                    value = short(Word(at, 0, note).object[1]) if Word(at, 0, note).object else hex(struct.unpack_from("<Q", blob, at)[0])
                elif k == "Scalar":
                    value = round(struct.unpack_from("<f", blob, at)[0], 6)
                else:
                    value = [round(x, 6) for x in struct.unpack_from("<4f", blob, at)]
                raw_values.append((m, k, name_id, value))
        for m, k, nid, value in raw_values:
            {"Texture": m.textures, "Scalar": m.scalars, "Vector": m.vectors}[k][name_key(nid)] = value

    def resolve_names(self, ids: set[int], candidates: set[str]) -> dict[int, str]:
        """FName ids -> text, for the ids that equal one of the candidate names."""
        wanted = sorted(c for c in candidates if re.fullmatch(r"[A-Za-z0-9_]+", c))
        if not ids or not wanted:
            return {}
        found: dict[int, str] = {}
        for line, answer in self.link.ask([f"names {c} 2000" for c in wanted]):
            target = line.split()[1]
            for nid, name in parse_names(answer).items():
                if name == target and nid in ids:
                    found[nid] = name
        return found


def name_key(name_id: int) -> str:
    return f"name#{name_id:#x}"


def name_ids(result: dict) -> set[int]:
    ids = set()
    for ch in result.get("characters", []):
        for row in ch["slots"]:
            for k in ("textures", "scalars", "vectors"):
                for key in row.get(k, {}):
                    if key.startswith("name#"):
                        ids.add(int(key[5:], 16))
    return ids


def rename_parameters(result: dict, names: dict[int, str]) -> None:
    for ch in result.get("characters", []):
        for row in ch["slots"]:
            for k in ("textures", "scalars", "vectors"):
                if k in row:
                    row[k] = {(names.get(int(key[5:], 16), key) if key.startswith("name#") else key): v
                              for key, v in row[k].items()}
