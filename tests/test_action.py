import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

from test_validate import ROOT, write_ontology

CHECK = os.path.join(ROOT, "action", "check.py")
MEETING = os.path.join("examples", "fictional-meeting")
IDENTITY = os.path.join("examples", "fictional-identity", "identity.json")


class ActionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def check(self, ontology, data="", identity="", cwd=ROOT):
        """(exit code, log, summary, outputs)"""
        files = {n: os.path.join(self.tmp, n) for n in ("GITHUB_STEP_SUMMARY", "GITHUB_OUTPUT")}
        for path in files.values():
            open(path, "w").close()
        done = subprocess.run([sys.executable, CHECK], cwd=cwd, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf-8",
                              env={**os.environ, **files, "ONTOLOGY_DIR": ontology,
                                   "ONTOLOGY_DATA": data, "ONTOLOGY_IDENTITY": identity})
        texts = []
        for path in files.values():
            with open(path, encoding="utf-8") as f:
                texts.append(f.read())
        return (done.returncode, done.stdout, *texts)

    def ontology(self, **docs):
        folder = os.path.join(self.tmp, "ontology")
        os.mkdir(folder)
        write_ontology(folder, **docs)
        return folder

    def test_all_checks_pass_on_the_examples(self):
        code, log, summary, outputs = self.check(
            os.path.join(MEETING, "ontology"), os.path.join(MEETING, "data"), IDENTITY)
        self.assertEqual(code, 0, log)
        self.assertNotIn("::error", log)
        self.assertEqual(re.findall("### (.*)", summary),
                         ["✅ 本体定义", "✅ 身份注册表", "✅ 数据", "✅ 验收问题"])
        tools = re.fullmatch("tools=(.*)\n", outputs)[1]
        self.assertTrue(os.path.isfile(os.path.join(tools, "identity.py")))

    def test_broken_definition_is_marked_on_its_file(self):
        self.ontology(model={"entities": {"Widget": {"extends": "core:Nothing"}}})
        code, log, summary, _ = self.check("ontology", os.path.join(ROOT, MEETING, "data"), cwd=self.tmp)
        self.assertEqual(code, 1)
        self.assertIn(f"::error file={os.path.join('ontology', 'model.json')}::entity Widget", log)
        self.assertIn("❌ 本体定义", summary)
        self.assertIn("没有运行", summary)  # the data checks are not silently left out

    def test_text_cannot_become_a_workflow_command_or_markup(self):
        self.ontology(model={"entities": {"A\n::set-env::<b>%": {"extends": "core:Nothing"}}})
        _, log, summary, _ = self.check("ontology", cwd=self.tmp)
        self.assertFalse([line for line in log.splitlines() if line.startswith("::set-env")])
        self.assertIn("%0A::set-env::<b>%25", log)
        self.assertNotIn("<b>", summary)

    def test_wrong_answer_blocks(self):
        source = os.path.join(ROOT, MEETING, "ontology")
        docs = {}
        for name in os.listdir(source):
            with open(os.path.join(source, name), encoding="utf-8") as f:
                docs[name] = json.load(f)
        docs["probes.json"]["probes"][0]["answer"] = []
        folder = self.ontology()
        for name, doc in docs.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8") as f:
                json.dump(doc, f)
        code, log, summary, _ = self.check(folder, os.path.join(MEETING, "data"))
        self.assertEqual(code, 1, log)
        self.assertIn("答错", log)
        self.assertIn("❌ 验收问题", summary)
        self.assertIn("✅ 数据", summary)

    def test_bad_data_blocks(self):
        dirty = os.path.join(ROOT, "tests", "fixtures", "cross_examine", "dirty")
        code, log, summary, _ = self.check(self.ontology(), dirty)
        self.assertEqual(code, 1)
        self.assertIn("::error::", log)
        self.assertIn("❌ 数据", summary)

    def test_bad_identity_blocks(self):
        path = os.path.join(self.tmp, "identity.json")
        with open(path, "w") as f:
            f.write("{}")
        code, _, summary, _ = self.check(os.path.join(MEETING, "ontology"), identity=path)
        self.assertEqual(code, 1)
        self.assertIn("❌ 身份注册表", summary)

    def test_missing_path_is_an_error(self):
        for args in (["nowhere"], [""], [os.path.join(MEETING, "ontology"), "nowhere"],
                     [os.path.join(MEETING, "ontology"), "", "nowhere"]):
            code, log, summary, _ = self.check(*args)
            self.assertEqual(code, 2, args)
            self.assertIn("::error::", log)
            self.assertIn("没有运行", summary)


if __name__ == "__main__":
    unittest.main()
