import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))

from ue_mcp import t3d  # noqa: E402

PIN = ('CustomProperties Pin (PinId={id},PinName="{name}",PinFriendlyName=NSLOCTEXT("K2Node", "X", "x, y"),'
       'Direction="{dir}",PinType.PinCategory="{cat}",PinType.PinSubCategory="",{extra}PersistentGuid=0,'
       'bHidden=False,)')

SAMPLE = "\n".join([
    'Begin Object Class=/Script/Engine.EdGraph Name="EventGraph" ExportPath="x"',
    '   Begin Object Class=/Script/BlueprintGraph.K2Node_CustomEvent Name="K2Node_CustomEvent_0" ExportPath="x"',
    '   End Object',
    '   Begin Object Class=/Script/BlueprintGraph.K2Node_CallFunction Name="K2Node_CallFunction_1" ExportPath="x"',
    '   End Object',
    '   Begin Object Class=/Script/BlueprintGraph.K2Node_CallFunction Name="K2Node_CallFunction_9" ExportPath="x"',
    '   End Object',
    '   Begin Object Name="K2Node_CustomEvent_0" ExportPath="x"',
    '      CustomFunctionName="HTN_Apply_test"',
    '      NodePosX=10',
    '      ' + PIN.format(id="A1", name="then", dir="EGPD_Output", cat="exec",
                         extra="LinkedTo=(K2Node_CallFunction_1 B0,),"),
    '   End Object',
    '   Begin Object Name="K2Node_CallFunction_1" ExportPath="x"',
    '      FunctionReference=(MemberParent="/Script/CoreUObject.Class\'/Script/Engine.PrimitiveComponent\'",MemberName="SetMaterial")',
    '      ' + PIN.format(id="B0", name="execute", dir="EGPD_Input", cat="exec", extra="LinkedTo=(K2Node_CustomEvent_0 A1,),"),
    '      ' + PIN.format(id="B1", name="ElementIndex", dir="EGPD_Input", cat="int", extra='DefaultValue="32",'),
    '      ' + PIN.format(id="B2", name="Material", dir="EGPD_Input", cat="object",
                         extra='DefaultObject="/Script/Engine.MaterialInstanceConstant\'/Game/M/MI_a.MI_a\'",'),
    '   End Object',
    '   Begin Object Name="K2Node_CallFunction_9" ExportPath="x"',
    '      FunctionReference=(MemberParent="/Script/CoreUObject.Class\'/Script/Engine.PrimitiveComponent\'",MemberName="SetMaterial")',
    '      ' + PIN.format(id="C1", name="ElementIndex", dir="EGPD_Input", cat="int", extra='DefaultValue="32",'),
    '   End Object',
    '   Nodes(0)="/Script/BlueprintGraph.K2Node_CustomEvent\'K2Node_CustomEvent_0\'"',
    '   Nodes(1)="/Script/BlueprintGraph.K2Node_CallFunction\'K2Node_CallFunction_1\'"',
    '   GraphGuid=0',
    'End Object',
]) + "\n"


class T3DTests(unittest.TestCase):
    def _roundtrip(self, encoding):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "g.t3d")
            with open(p, "wb") as f:
                f.write(SAMPLE.encode(encoding))
            return t3d.parse_graph(t3d.read_text(p))

    def test_both_encodings_and_deleted_nodes(self):
        for enc in ("utf-16", "utf-8"):
            g = self._roundtrip(enc)
            self.assertEqual(g.name, "EventGraph")
            self.assertEqual(list(g.nodes), ["K2Node_CustomEvent_0", "K2Node_CallFunction_1"])
            self.assertEqual(g.other_objects, 1)  # K2Node_CallFunction_9 is not in Nodes(...)

    def test_node_fields_and_execution(self):
        g = self._roundtrip("utf-16")
        call = g.nodes["K2Node_CallFunction_1"]
        self.assertEqual((call.function, call.function_owner), ("SetMaterial", "PrimitiveComponent"))
        self.assertEqual(call.pin("ElementIndex").default, "32")
        self.assertEqual(g.nodes["K2Node_CustomEvent_0"].event, "HTN_Apply_test")
        self.assertEqual(t3d.find_event(g, "htn_apply_test"), ["K2Node_CustomEvent_0"])
        self.assertEqual(t3d.reachable(g, "K2Node_CustomEvent_0"), ["K2Node_CustomEvent_0", "K2Node_CallFunction_1"])
        s = t3d.summarize(g, call)
        self.assertEqual(s["inputs"], {"ElementIndex": "32", "Material": "MI_a"})
        self.assertTrue(t3d.matches(call, function="setmat", pin_value="32"))
        self.assertFalse(t3d.matches(call, pin_value="31"))


if __name__ == "__main__":
    unittest.main()
