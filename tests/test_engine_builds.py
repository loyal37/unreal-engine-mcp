import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import editor_plugin  # noqa: E402
from ue_engine import UnrealEngine  # noqa: E402


class EditorPluginBuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        engine = self.root / "UE_5.4" / "Engine"
        self.write_json(engine / "Build/Build.version", {"MajorVersion": 5, "MinorVersion": 4, "PatchVersion": 4})
        self.write_json(engine / "Binaries/Win64/UnrealEditor.modules", {"BuildId": "33043543"})
        self.engine = UnrealEngine.read(engine.parent)

        self.host = self.root / "Build"
        self.plugin = self.host / "Host/Plugins/UEMcpTools"
        binaries = self.plugin / "Binaries/Win64"
        self.write_json(binaries / "UnrealEditor.modules", {"BuildId": self.engine.build_id})
        for filename in editor_plugin.BINARIES[:2]:
            (binaries / filename).touch()
        self.write_json(self.plugin / "UEMcpTools.uplugin", {"Version": 2})
        self.write_json(self.host / editor_plugin.BUILD_RECORD, {
            "version": self.engine.version, "build_id": self.engine.build_id,
        })

    @staticmethod
    def write_json(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def test_descriptor_uses_the_launcher_compatible_version(self):
        self.assertEqual((self.engine.association, self.engine.version), ("5.4", "5.4.4"))
        built = editor_plugin.built_plugin(self.host, self.engine)
        descriptor = json.loads(editor_plugin.installed_descriptor(built, self.engine))
        self.assertEqual(descriptor["EngineVersion"], "5.4.0")
        self.assertTrue(descriptor["Installed"])

    def test_install_checks_build_id_and_patch_version(self):
        wrong_build = UnrealEngine(self.engine.root, "5.4.4", "5.4", "different-build")
        wrong_patch = UnrealEngine(self.engine.root, "5.4.3", "5.4", self.engine.build_id)
        for engine in (wrong_build, wrong_patch):
            with self.subTest(engine=engine), self.assertRaisesRegex(ValueError, "does not match UE"):
                editor_plugin.built_plugin(self.host, engine)

    def test_foreign_project_version_is_refused_before_install(self):
        project = self.root / "Project/Project.uproject"
        self.write_json(project, {"FileVersion": 3, "EngineAssociation": "5.6"})
        with self.assertRaisesRegex(ValueError, "uses Unreal 5.6"):
            editor_plugin.install(self.host, project, self.engine)
        self.assertFalse((project.parent / "Plugins").exists())


if __name__ == "__main__":
    unittest.main()
