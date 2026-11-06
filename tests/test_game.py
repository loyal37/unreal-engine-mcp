"""The game tools against a fake HT Reload that answers from a simulated memory, in its real formats."""
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from ue_mcp import game  # noqa: E402

LEVEL = "/Game/Maps/X.X.PersistentLevel"
ACTOR, COMP, MESH = 0x389467000, 0x35b8e7780, 0x119ec60c90
MID, MIC, PARENT, TEX = 0x1196f21150, 0x11a8f893a0, 0x11a8f886e0, 0x10a2161480
TEXARR, SCAARR, SLOTS = 0x120c470d80, 0x120c471000, 0x119d5bde00

OBJECTS = {
    ACTOR: ("player_090_elyms_C", f"{LEVEL}.player_090_elyms_C_2147478749"),
    COMP: ("HTSkeletalMeshComponentBudgeted", f"{LEVEL}.player_090_elyms_C_2147478749.CharacterMesh0"),
    MESH: ("SkeletalMesh", "/Game/Characters/Player/090_elyms/player_090_elyms_skin.player_090_elyms_skin"),
    MID: ("MaterialInstanceDynamic", "/Engine/Transient.MID_MI_mint_090_elyms_cloth_216"),
    MIC: ("MaterialInstanceConstant", "/Game/Characters/Player/090_elyms/ter/ter_cloth/MI_blackbird_090_elyms_body1.MI_blackbird_090_elyms_body1"),
    PARENT: ("MaterialInstanceConstant", "/Game/Characters/Player/090_elyms/ter/ter_cloth/MI_mint_090_elyms_cloth.MI_mint_090_elyms_cloth"),
    TEX: ("Texture2D", "/Game/Characters/Player/090_elyms/ter/ter_cloth/090_elyms_cloth_d2.090_elyms_cloth_d2"),
}
PROPS = {
    "props Character Mesh": "== /Script/Engine.Character\n+0x0328  ObjectProperty         Mesh  size 0x8  flags 0x1",
    "props MeshComponent OverrideMaterials": "== /Script/Engine.MeshComponent\n+0x0548  ArrayProperty          OverrideMaterials  size 0x10  flags 0x1",
    "props SkinnedMeshComponent SkeletalMesh": "== /Script/Engine.SkinnedMeshComponent\n+0x05b0  ObjectProperty         SkeletalMesh  size 0x8  flags 0x1",
    "props MaterialInstance Parent": "== /Script/Engine.MaterialInstance\n+0x0128  ObjectProperty         Parent  size 0x8  flags 0x1",
    "props MaterialInstance TextureParameterValues": "== /Script/Engine.MaterialInstance\n+0x01e8  ArrayProperty          TextureParameterValues  size 0x10  flags 0x1\n+0x0208  ArrayProperty          RuntimeVirtualTextureParameterValues  size 0x10  flags 0x1",
    "props MaterialInstance ScalarParameterValues": "== /Script/Engine.MaterialInstance\n+0x01c8  ArrayProperty          ScalarParameterValues  size 0x10  flags 0x1",
    "props MaterialInstance VectorParameterValues": "== /Script/Engine.MaterialInstance\n+0x01d8  ArrayProperty          VectorParameterValues  size 0x10  flags 0x1",
    "props TextureParameterValue": "== /Script/Engine.TextureParameterValue\n+0x0000  StructProperty         ParameterInfo  size 0x10  flags 0x1\n+0x0010  ObjectProperty         ParameterValue  size 0x8  flags 0x1",
    "props ScalarParameterValue": "== /Script/Engine.ScalarParameterValue\n+0x0000  StructProperty         ParameterInfo  size 0x10  flags 0x1\n+0x0010  FloatProperty          ParameterValue  size 0x4  flags 0x1",
    "props VectorParameterValue": "== /Script/Engine.VectorParameterValue\n+0x0000  StructProperty         ParameterInfo  size 0x10  flags 0x1\n+0x0010  StructProperty         ParameterValue  size 0x10  flags 0x1",
}


def build_memory() -> dict[int, int]:
    mem: dict[int, int] = {}

    def put(addr, data: bytes):
        data = data + b"\0" * (-len(data) % 8)
        for i in range(0, len(data), 8):
            mem[addr + i] = int.from_bytes(data[i:i + 8], "little")

    q = lambda v: struct.pack("<Q", v)  # noqa: E731
    put(ACTOR + 0x328, q(COMP))
    put(COMP + 0x548, q(SLOTS) + struct.pack("<II", 2, 4))
    put(COMP + 0x5b0, q(MESH))
    put(SLOTS, q(MID) + q(MIC))
    put(MID + 0x128, q(PARENT))
    put(MID + 0x1e8, q(TEXARR) + struct.pack("<II", 1, 1))
    put(MID + 0x1c8, q(SCAARR) + struct.pack("<II", 2, 2))
    put(MID + 0x1d8, q(0) + q(0))
    put(MIC + 0x128, q(0))
    for off in (0x1e8, 0x1c8, 0x1d8):
        put(MIC + off, q(0) + q(0))
    info = lambda nid, assoc: struct.pack("<IIBxxxi", nid, 0, assoc, -1)  # noqa: E731
    put(TEXARR, info(0x5913, 2) + q(TEX))
    put(SCAARR, info(0x6000, 2) + struct.pack("<f", 0.5) + info(0x6001, 0) + struct.pack("<f", 9.0))
    return mem


class FakeHTReload:
    def __init__(self, win64: Path):
        self.win64 = win64
        self.mem = build_memory()
        (win64 / "HTReload.log").write_text("started\n", encoding="utf-8")
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def answer(self, line: str) -> str:
        cmd, *args = line.split()
        if line in PROPS:
            return PROPS[line]
        if cmd == "objects":
            rows = [f"{addr:#x}  {cls}  {path}  flags 0x40 internal 0x4000 size 0x10" for addr, (cls, path) in OBJECTS.items()
                    if args[0].lower() in path.rsplit(".", 1)[-1].lower()]
            rows.append("0x1  player_090_elyms_C  /Game/X.Default__player_090_elyms_C  flags 0x1 internal 0x1 size 0x1")
            return "\n".join(rows + [f"{len(rows)} listed"])
        if cmd == "mem":
            addr, size = int(args[0], 16), int(args[1], 0)
            out = []
            for off in range(0, size, 8):
                value = self.mem.get(addr + off, 0)
                note = f"  object {OBJECTS[value][0]} {OBJECTS[value][1]}" if value in OBJECTS else "  "
                out.append(f"+{off:04x}  {value:016x}{note}")
            return "\n".join(out)
        if cmd == "names":
            known = {0x5913: "BaseColor", 0x5914: "BaseColorTint", 0x6000: "GradientSpeed", 0x6001: "Other"}
            return "\n".join(f"{nid:#010x}  {n}" for nid, n in known.items() if args[0].lower() in n.lower())
        return f"unknown {line}"

    def run(self):
        cmd = self.win64 / "HTReload.cmd.txt"
        while not self.stop.is_set():
            if cmd.exists():
                lines = [ln for ln in cmd.read_text(encoding="utf-8").splitlines() if ln.strip()]
                cmd.unlink()
                answers, log = "", ""
                for ln in lines:
                    answers += f"### {ln}\r\n{self.answer(ln)}\r\n"
                    log += f"Command done: {ln}\n"
                (self.win64 / "HTReload.out.txt").write_text(answers, encoding="utf-8")
                with open(self.win64 / "HTReload.log", "a", encoding="utf-8") as f:
                    f.write(log)
            time.sleep(0.05)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join(2)


class GameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.win64 = Path(self.tmp.name)
        self.link = game.GameLink(self.win64, running=lambda: True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_commands_refused(self):
        for bad in ("reload x", "unmount", "gc 5", "renameload /Game/X"):
            with self.assertRaises(game.GameError):
                self.link.ask([bad])

    def test_not_running(self):
        with self.assertRaises(game.GameError):
            game.GameLink(self.win64, running=lambda: False).ask(["objects x"])

    def test_mesh_materials_end_to_end(self):
        with FakeHTReload(self.win64):
            reader = game.MeshMaterialReader(self.link)
            result = reader.read("090_elyms")
            game.rename_parameters(result, reader.resolve_names(game.name_ids(result), {"BaseColor", "GradientSpeed"}))
        ch = result["characters"][0]
        self.assertTrue(ch["component"].endswith("CharacterMesh0"))
        self.assertTrue(ch["mesh"].endswith("player_090_elyms_skin"))
        self.assertEqual(ch["slot_count"], 2)
        mid, mic = ch["slots"]
        self.assertEqual((mid["material"], mid["class"], mid["parent"]),
                         ("MID_MI_mint_090_elyms_cloth_216", "MaterialInstanceDynamic", "MI_mint_090_elyms_cloth"))
        self.assertEqual(mid["textures"], {"BaseColor": "090_elyms_cloth_d2"})
        self.assertEqual(mid["scalars"], {"GradientSpeed": 0.5})  # the layer parameter (association 0) is skipped
        self.assertEqual(mic["material"], "MI_blackbird_090_elyms_body1")
        self.assertNotIn("textures", mic)

    def test_parsers(self):
        self.assertEqual(game.struct_stride(game.parse_props(PROPS["props ScalarParameterValue"])), 0x14)
        self.assertEqual(game.struct_stride(game.parse_props(PROPS["props TextureParameterValue"])), 0x18)
        self.assertEqual(game.struct_stride(game.parse_props(PROPS["props VectorParameterValue"])), 0x20)
        w = game.parse_mem("+0000  0000001196f2ca90  object MaterialInstanceDynamic /Engine/Transient.MID_x_1\n+0008  0000004000000029  ")
        self.assertEqual((w[0].object, w[1].value & 0xFFFFFFFF), (("MaterialInstanceDynamic", "/Engine/Transient.MID_x_1"), 0x29))


if __name__ == "__main__":
    unittest.main()
