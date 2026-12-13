import importlib.util
import os
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("project_files", os.path.join(os.path.dirname(__file__), "project-files.py"))
project_files = importlib.util.module_from_spec(spec)
spec.loader.exec_module(project_files)


class ProjectFilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = os.path.join(self.tmp.name, "project")
        self.config = os.path.join(self.tmp.name, "config")
        os.makedirs(self.project)
        os.makedirs(self.config)
        project_files.PROJECT = self.project
        project_files.CONFIG = self.config

    def put(self, folder, name, text):
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def get(self, name):
        with open(os.path.join(self.config, name)) as f:
            return f.read()

    def test_writes_defaults_when_neither_side_has_files(self):
        project_files.sync()
        self.assertIn("packages: !include_dir_named packages", self.get("configuration.yaml"))
        self.assertEqual(self.get("automations.yaml"), "[]\n")
        self.assertEqual(self.get("scripts.yaml"), "")
        self.assertEqual(self.get("scenes.yaml"), "")

    def test_default_configuration_includes_the_ui_files(self):
        project_files.sync()
        text = self.get("configuration.yaml")
        for line in ("automation: !include automations.yaml", "script: !include scripts.yaml", "scene: !include scenes.yaml"):
            self.assertIn(line, text)

    def test_copies_configuration_at_each_start(self):
        self.put(self.config, "configuration.yaml", "volume: old\n")
        self.put(self.project, "configuration.yaml", "project: new\n")
        project_files.sync()
        self.assertEqual(self.get("configuration.yaml"), "project: new\n")

    def test_keeps_volume_configuration_when_the_project_has_none(self):
        self.put(self.config, "configuration.yaml", "volume: kept\n")
        project_files.sync()
        self.assertEqual(self.get("configuration.yaml"), "volume: kept\n")

    def test_copies_ui_files_only_when_the_volume_has_none(self):
        self.put(self.project, "automations.yaml", "- alias: project\n")
        self.put(self.project, "scripts.yaml", "project_script: {}\n")
        self.put(self.config, "scripts.yaml", "ui_script: {}\n")
        project_files.sync()
        self.assertEqual(self.get("automations.yaml"), "- alias: project\n")
        self.assertEqual(self.get("scripts.yaml"), "ui_script: {}\n")
        self.assertEqual(self.get("scenes.yaml"), "")

    def test_keeps_an_empty_ui_file_on_the_volume(self):
        self.put(self.config, "automations.yaml", "")
        self.put(self.project, "automations.yaml", "- alias: project\n")
        project_files.sync()
        self.assertEqual(self.get("automations.yaml"), "")


    def test_adds_the_recorder_when_the_project_has_no_configuration(self):
        os.environ["HOME_ASSISTANT_RECORDER"] = "true"
        self.addCleanup(os.environ.pop, "HOME_ASSISTANT_RECORDER")
        project_files.sync()
        project_files.sync()
        text = self.get("configuration.yaml")
        self.assertEqual(text.count("recorder:"), 1)
        self.assertIn("packages: !include_dir_named packages", text)

    def test_leaves_the_recorder_to_a_project_configuration(self):
        os.environ["HOME_ASSISTANT_RECORDER"] = "true"
        self.addCleanup(os.environ.pop, "HOME_ASSISTANT_RECORDER")
        self.put(self.project, "configuration.yaml", "project: new\n")
        project_files.sync()
        self.assertEqual(self.get("configuration.yaml"), "project: new\n")


if __name__ == "__main__":
    unittest.main()
