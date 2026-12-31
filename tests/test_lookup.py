import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from ontology_core import CORE, cli  # noqa: E402
from ontology_core.lookup import CORE_LABELS, Catalog, discover  # noqa: E402

TRACKER = os.path.join(ROOT, "tests", "fixtures", "lookup", "tracker")
MEETING = os.path.join(ROOT, "examples", "fictional-meeting", "ontology")


def run(*argv):
    """(exit code, stdout) of the command."""
    out, program = io.StringIO(), sys.argv[0]
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
    finally:
        sys.argv[0] = program
    return code, out.getvalue()


class DescribeTest(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog([TRACKER, MEETING])
        self.assertEqual(self.catalog.problems, [])

    def test_every_spelling_leads_to_the_concept(self):
        for name in ("待办", "跟进事项", "Ticket", "ticket", "tracker:Ticket", " 待办 "):
            self.assertEqual(self.catalog.describe(name)["concept"], "tracker:Ticket", name)
        for name in ("Person", "core:Person", "人员", "同事"):
            self.assertEqual(self.catalog.describe(name)["concept"], "core:Person", name)

    def test_inherited_parts_are_merged(self):
        bug = self.catalog.describe("缺陷")
        self.assertEqual(bug["extends"], ["tracker:Ticket", "core:Task"])
        self.assertEqual(set(bug["attributes"]), {"status", "due_date", "severity"})
        self.assertEqual(bug["relations"]["assigned_to"], ["core:Agent", "core:Person"])
        self.assertEqual(bug["relations"]["follows_from"], ["core:Decision"])

    def test_values_without_a_meaning_are_named(self):
        attributes = self.catalog.describe("Bug")["attributes"]
        self.assertEqual(attributes["status"]["meaning_not_written"], ["pending"])
        self.assertEqual(attributes["severity"]["meaning_not_written"], ["high", "low"])
        self.assertNotIn("meaning_not_written",
                         self.catalog.describe("Decision")["attributes"]["status"])

    def test_old_codes_are_shown_with_the_values(self):
        for name in ("Ticket", "Bug"):  # inherited
            self.assertEqual(self.catalog.describe(name)["attributes"]["status"]["old_codes"],
                             [{"ontology": "tracker", "code_table": "ticket_status",
                               "codes": {"1": "open", "2": "done"}, "same_word_other_value": []}])
        self.assertNotIn("old_codes", self.catalog.describe("Bug")["attributes"]["severity"])

    def test_same_word_for_another_value_is_named(self):
        codes = {"decided": "decided", "pending": "undecided", "to_confirm": "pending"}
        self.catalog.ontologies[1].code_tables = {"decision_status": codes}
        found = self.catalog.describe("决策")["attributes"]["status"]["old_codes"]
        self.assertEqual(found, [{"ontology": "meeting", "code_table": "decision_status",
                                  "codes": codes, "same_word_other_value": ["pending"]}])
        # Nothing to tell when every code is spelled like its value.
        self.catalog.ontologies[1].code_tables = {"decision_status": {"decided": "decided"}}
        self.assertNotIn("old_codes", self.catalog.describe("决策")["attributes"]["status"])

    def test_inheritance_decides_what_can_use_it(self):
        bug = self.catalog.describe("Bug")
        self.assertIn({"concept": "core:Decision", "relation": "spawns", "points_to": "core:Task"},
                      bug["referenced_by"])
        self.assertEqual({(c["capability"], c["returns_it"]) for c in bug["capabilities"]},
                         {("close_task", False), ("report_bug", True)})
        # Every Bug is a Ticket, but not every Ticket or Task is a Bug.
        self.assertEqual({(c["capability"], c["returns_it"])
                          for c in self.catalog.describe("Ticket")["capabilities"]},
                         {("close_task", True), ("report_bug", True)})

    def test_capability_for_anything(self):
        for ref in ("*", {"type": "*"}):
            self.catalog.ontologies[0].capabilities["inspect"] = {"input": {"subject": ref}, "write": False}
            found = [c for c in self.catalog.describe("Ticket")["capabilities"]
                     if c["capability"] == "inspect"]
            self.assertEqual([(c["takes_it_as"], c["returns_it"]) for c in found], [(["subject"], False)])

    def test_who_points_to_it(self):
        found = {(r["concept"], r["relation"], r["points_to"])
                 for r in self.catalog.describe("Decision")["referenced_by"]}
        self.assertEqual(found, {("tracker:Ticket", "follows_from", "core:Decision"),
                                 ("tracker:Bug", "follows_from", "core:Decision"),  # inherited
                                 ("core:Evidence", "supports", "*"),
                                 ("core:Permission", "governs", "*")})

    def test_where_it_is_stored_and_who_may_see_it(self):
        ticket = self.catalog.describe("待办")
        self.assertEqual(ticket["stored_in"], [{"ontology": "tracker", "source": "example_db.tickets",
                                                "table": "tickets", "fields": {"id": "ticket_no"}}])
        self.assertEqual(ticket["visible_to"], [{"ontology": "tracker",
                                                 "data_scope": {"visibility": "project_members"}}])
        # A shared concept is stored in, and limited by, every repository that maps it.
        person = self.catalog.describe("Person")
        for part in ("stored_in", "visible_to"):
            self.assertEqual({p["ontology"] for p in person[part]}, {"tracker", "meeting"})

    def test_unknown_name_is_not_guessed(self):
        found = self.catalog.describe("待办状态")
        self.assertEqual(found["status"], "none")
        self.assertNotIn("concept", found)
        self.assertEqual(found["similar"][0]["concept"], "tracker:Ticket")

    def test_name_shared_by_two_concepts_is_ambiguous(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = shutil.copytree(TRACKER, os.path.join(tmp, "o"))
            with open(os.path.join(other, "manifest.json"), "w", encoding="utf-8") as f:
                json.dump({"namespace": "other", "core_version": CORE["version"], "owner": "x",
                           "data_scope": {"visibility": "team"}}, f)
            catalog = Catalog([TRACKER, other])
        found = catalog.describe("待办")
        self.assertEqual(found["status"], "ambiguous")
        self.assertEqual([c["concept"] for c in found["candidates"]], ["tracker:Ticket", "other:Ticket"])
        self.assertEqual(catalog.describe("other:Ticket")["status"], "found")
        self.assertEqual([p["ontology"] for p in catalog.describe("other:Bug")["stored_in"]], ["other"])


class ValueTest(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog([TRACKER, MEETING])

    def test_same_word_in_two_concepts(self):
        found = self.catalog.value("pending", "Decision")
        self.assertEqual(found["status"], "found")
        self.assertIn("not yet confirmed", found["current_value_of"][0]["meaning"])
        self.assertEqual(self.catalog.value("pending")["status"], "ambiguous")

    def test_old_code(self):
        found = self.catalog.value("2", "Ticket")
        self.assertEqual(found["old_code_for"][0]["value"], "done")
        self.assertEqual(found["old_code_for"][0]["meaning"], "做完并验收了")

    def test_current_here_and_old_code_there(self):
        found = self.catalog.value("open")
        self.assertEqual(found["status"], "ambiguous")
        self.assertEqual({c["concept"] for c in found["current_value_of"]}, {"tracker:Ticket", "tracker:Bug"})
        self.assertEqual({(c["concept"], c["value"]) for c in found["old_code_for"]},
                         {("core:Decision", "pending")})

    def test_unknown(self):
        self.assertEqual(self.catalog.value("nope")["status"], "none")
        self.assertEqual(self.catalog.value("open", "nope")["status"], "unknown_concept")


class FindTest(unittest.TestCase):
    def test_find(self):
        catalog = Catalog([TRACKER, MEETING])
        self.assertEqual(catalog.find("待办状态")["items"][0]["concept"], "tracker:Ticket")
        self.assertEqual(catalog.find("验收")["items"][0]["concept"], "tracker:Ticket")
        self.assertIn("close_task", [i.get("capability") for i in catalog.find("task")["items"]])
        found = catalog.find("e", limit=2)
        self.assertEqual(len(found["items"]), 2)
        self.assertGreater(found["total"], 2)
        self.assertEqual(catalog.find("zzz")["status"], "none")

    def test_other_aliases_are_not_told(self):
        text = json.dumps([Catalog([TRACKER]).overview(), Catalog([TRACKER]).find("team")])
        self.assertNotIn("Old Team", text)


class LoadingTest(unittest.TestCase):
    def test_broken_directory_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = Catalog([tmp, MEETING]).describe("Agenda")
        self.assertEqual(result["status"], "found")
        self.assertIn("left out", result["problems"][0])

    def test_same_namespace_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = shutil.copytree(TRACKER, os.path.join(tmp, "o"))
            catalog = Catalog([TRACKER, copy])
        self.assertEqual(len(catalog.ontologies), 1)
        self.assertIn("already uses namespace", catalog.problems[0])

    def test_only_the_core(self):
        catalog = Catalog([])
        self.assertIn("only the shared core", catalog.describe("会议")["problems"][0])

    def test_discover_looks_upwards(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            shutil.copytree(TRACKER, os.path.join(tmp, "ontology"))
            os.makedirs(os.path.join(tmp, "a", "b"))
            self.assertEqual(discover(os.path.join(tmp, "a", "b")), os.path.join(tmp, "ontology"))


class CommandTest(unittest.TestCase):
    def test_exit_codes(self):
        at = ("--ontology", TRACKER)
        for argv, wanted in ((("describe", "待办", *at), 0), (("describe", "nope", *at), 1),
                             (("list", *at), 0), (("find", "待办", "状态", *at), 0),
                             (("value", "open", "--concept", "Ticket", *at), 0),
                             (("list", "--ontology", "/no/such"), 2), ((), 2), (("--version",), 0)):
            self.assertEqual(run(*argv)[0], wanted, argv)

    def test_checks_run_through_it(self):
        code, out = run("validate", TRACKER, "--json")
        self.assertEqual((code, json.loads(out)["valid"]), (0, True))
        for name in cli.CHECKS:
            code, out = run(name, "--help")
            self.assertEqual(code, 0, name)
            self.assertIn(f"usage: ontology-core {name}", out)

    def test_runs_as_a_module(self):
        done = subprocess.run([sys.executable, "-m", "ontology_core", "describe", "待办", "--ontology", TRACKER],
                              capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONPATH": ROOT, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(json.loads(done.stdout)["concept"], "tracker:Ticket", done.stderr)


class DocsTest(unittest.TestCase):
    def read(self, name):
        with open(os.path.join(ROOT, name), encoding="utf-8") as f:
            return f.read()

    def test_version_and_labels(self):
        self.assertEqual(re.search(r'^version = "(.+?)"', self.read("pyproject.toml"), re.M)[1],
                         CORE["version"])
        shown = dict(re.findall(r"`([A-Z][a-z]+)` \| ([\u4e00-\u9fff]+)", self.read("README.md")))
        self.assertEqual(shown, CORE_LABELS)
        self.assertEqual(set(CORE_LABELS), set(CORE["entities"]))

    def test_documented_fields_exist(self):
        fields = re.findall(r"^\| `(\w+)` \|", self.read("docs/agent.md"), re.M)
        ticket = Catalog([TRACKER]).describe("待办")
        self.assertGreater(len(fields), 5)
        for field in set(fields) - {"problems", "meaning_not_written", "old_codes"}:
            self.assertIn(field, ticket)


if __name__ == "__main__":
    unittest.main()
