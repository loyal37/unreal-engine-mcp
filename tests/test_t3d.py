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
        pins = t3d.summarize(g, call, details=True)["pins"]
        self.assertEqual(pins[0], {"id": "B0", "name": "execute", "direction": "in", "category": "exec",
                                   "links": [{"node": "K2Node_CustomEvent_0", "pin": "A1"}]})
        self.assertTrue(t3d.matches(call, function="setmat", pin_value="32"))
        self.assertFalse(t3d.matches(call, pin_value="31"))

    def test_group_removal_keeps_shared_entries(self):
        def obj(cls, name, *body):
            return [f'   Begin Object Class=/Script/BlueprintGraph.{cls} Name="{name}" ExportPath="x"', '   End Object',
                    f'   Begin Object Name="{name}" ExportPath="x"', *("      " + b for b in body), '   End Object']
        names = ["K2Node_Event_0", "K2Node_ExecutionSequence_0", "K2Node_ExecutionSequence_1", "K2Node_CallFunction_0",
                 "K2Node_CallFunction_1", "EdGraphNode_Comment_0", "EdGraphNode_Comment_1"]
        lines = ['Begin Object Class=/Script/Engine.EdGraph Name="EventGraph" ExportPath="x"']
        lines += obj("K2Node_Event", names[0], "NodePosX=-1500", "NodePosY=100",
                     PIN.format(id="E1", name="then", dir="EGPD_Output", cat="exec",
                                extra="LinkedTo=(K2Node_ExecutionSequence_0 S0,),"))
        lines += obj("K2Node_ExecutionSequence", names[1], "NodePosX=-1240", "NodePosY=100",
                     PIN.format(id="S0", name="execute", dir="EGPD_Input", cat="exec", extra="LinkedTo=(K2Node_Event_0 E1,),"),
                     PIN.format(id="S1", name="then_0", dir="EGPD_Output", cat="exec",
                                extra="LinkedTo=(K2Node_ExecutionSequence_1 Q0,),"))
        lines += obj("K2Node_ExecutionSequence", names[2], "NodePosX=-500", "NodePosY=200",  # owned by the group
                     PIN.format(id="Q0", name="execute", dir="EGPD_Input", cat="exec",
                                extra="LinkedTo=(K2Node_ExecutionSequence_0 S1,),"),
                     PIN.format(id="Q1", name="then_0", dir="EGPD_Output", cat="exec",
                                extra="LinkedTo=(K2Node_CallFunction_0 F0,),"))
        lines += obj("K2Node_CallFunction", names[3], "NodePosX=0", "NodePosY=300",
                     PIN.format(id="F0", name="execute", dir="EGPD_Input", cat="exec",
                                extra="LinkedTo=(K2Node_ExecutionSequence_1 Q1,),"),
                     PIN.format(id="F1", name="ReturnValue", dir="EGPD_Output", cat="bool",
                                extra="LinkedTo=(K2Node_CallFunction_1 G0,),"))
        lines += obj("K2Node_CallFunction", names[4], "NodePosX=6000", "NodePosY=300",  # outside the box
                     PIN.format(id="G0", name="A", dir="EGPD_Input", cat="bool", extra="LinkedTo=(K2Node_CallFunction_0 F1,),"))
        lines += obj("EdGraphNode_Comment", names[5], "NodePosX=-1600", "NodePosY=0", "NodeWidth=5000",
                     "NodeHeight=1800", 'NodeComment="HT Update - cloth"')
        lines += obj("EdGraphNode_Comment", names[6], "NodePosX=-1600", "NodePosY=4000",  # default 400 x 100
                     'NodeComment="HT Update - other"')
        lines += [f'   Nodes({i})="/Script/BlueprintGraph.X\'{n}\'"' for i, n in enumerate(names)] + ["End Object"]
        g = t3d.parse_graph("\n".join(lines) + "\n")
        self.assertEqual(g.nodes["EdGraphNode_Comment_1"].size, [400, 100])
        plan = t3d.group_removal(g, ["HT Update - cloth"], [], orphans=False)
        self.assertEqual(plan["remove"], ["EdGraphNode_Comment_0", "K2Node_ExecutionSequence_1", "K2Node_CallFunction_0"])
        self.assertEqual(plan["groups"][0]["kept"], ["K2Node_Event_0 (Event)", "K2Node_ExecutionSequence_0 (ExecutionSequence)"])
        self.assertEqual(plan["links_cut"], ["K2Node_CallFunction_0.ReturnValue -> K2Node_CallFunction_1.A"])
        # CallFunction_1 lies outside the box but is linked only to the group: taken as an orphan.
        plan = t3d.group_removal(g, ["HT Update - cloth"], [])
        self.assertEqual(plan["orphans"], ["K2Node_CallFunction_1"])
        self.assertEqual(plan["links_cut"], [])
        self.assertNotIn("K2Node_ExecutionSequence_0", plan["remove"])  # dispatch stays though only the group used it
        # Two nodes outside the box linked to each other and to the group are one orphaned piece.
        lines2 = lines[:-1 - len(names)]
        lines2 += obj("K2Node_VariableGet", "K2Node_VariableGet_0", "NodePosX=6000", "NodePosY=500",
                      PIN.format(id="V1", name="MID", dir="EGPD_Output", cat="object",
                                 extra="LinkedTo=(K2Node_CallFunction_1 G1,),"))
        lines2 = [ln.replace('extra="LinkedTo=(K2Node_CallFunction_0 F1,),"', "") for ln in lines2]
        g2_text = "\n".join(lines2)
        g2_text = g2_text.replace(
            'PinName="A",', 'PinName="A",').replace(
            PIN.format(id="G0", name="A", dir="EGPD_Input", cat="bool", extra="LinkedTo=(K2Node_CallFunction_0 F1,),"),
            PIN.format(id="G0", name="A", dir="EGPD_Input", cat="bool", extra="LinkedTo=(K2Node_CallFunction_0 F1,),") + "\n      "
            + PIN.format(id="G1", name="self", dir="EGPD_Input", cat="object", extra="LinkedTo=(K2Node_VariableGet_0 V1,),"))
        all_names = names + ["K2Node_VariableGet_0"]
        g2_text += "\n" + "\n".join(f'   Nodes({i})="/Script/BlueprintGraph.X\'{n}\'"' for i, n in enumerate(all_names)) + "\nEnd Object\n"
        g2 = t3d.parse_graph(g2_text)
        self.assertEqual(len(g2.nodes), 8)
        plan = t3d.group_removal(g2, ["HT Update - cloth"], [])
        self.assertEqual(plan["orphans"], ["K2Node_CallFunction_1", "K2Node_VariableGet_0"])
        self.assertEqual(plan["links_cut"], [])
        plan = t3d.group_removal(g, ["HT Update - nope"], ["K2Node_CallFunction_1", "missing"])
        self.assertEqual((plan["missing_comments"], plan["missing_nodes"], plan["remove"]),
                         (["HT Update - nope"], ["missing"], ["K2Node_CallFunction_1"]))


if __name__ == "__main__":
    unittest.main()
