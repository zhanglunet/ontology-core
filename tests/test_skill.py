"""The skill and the plugin files must stay in step with the core version."""
import json
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class SkillTest(unittest.TestCase):
    def setUp(self):
        self.version = json.loads(read("core", "core.json"))["version"]
        self.skill = read("skills", "ontology", "SKILL.md")

    def test_versions_match_the_core(self):
        plugin = json.loads(read(".claude-plugin", "plugin.json"))
        self.assertEqual(plugin["version"], self.version)
        tags = set(re.findall(r"v\d+\.\d+\.\d+", self.skill))
        self.assertEqual(tags, {f"v{self.version}"})

    def test_paths_named_in_the_skill_exist(self):
        paths = set(re.findall(r"\$CORE/([\w./-]+)", self.skill))
        self.assertGreater(len(paths), 8)
        for path in paths:
            with self.subTest(path=path):
                self.assertTrue(os.path.exists(os.path.join(ROOT, path)))

    def test_description_fits_the_limits(self):
        description = re.search(r"^description: (.+)$", self.skill, re.M).group(1)
        self.assertLessEqual(len(description), 1024)
        self.assertNotRegex(description, r"[<>]|: ")


if __name__ == "__main__":
    unittest.main()
