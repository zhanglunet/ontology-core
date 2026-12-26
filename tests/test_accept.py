import csv
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import accept as ac
from test_validate import CORE, ROOT, write_ontology

EXAMPLE = os.path.join(ROOT, "examples", "fictional-meeting")
NOTE = "urn:onto:demo:Note:"
PERSON = "urn:onto:core:Person:"
MODEL = {"entities": {"Note": {
    "attributes": {"status": {"enum": ["active", "old"]}, "topic": {}},
    "relations": {"about": "core:Person", "replaces": "Note"}}}}
MAPPINGS = {"mappings": {
    "Note": {"table": "notes", "fields": {"data_scope": {"column": "group",
                                                         "blank_means": "whole team"}}},
    "core:Person": {"table": "people"}}}
ENVELOPE = {"evidence": "minutes", "recorded_at": "2026-12-01", "version": "1"}


def note(n, **changes):
    return {"id": f"n{n}", "status": "active", "topic": "t", "about": PERSON + "p1",
            "about_ref": "", "replaces": "", "group": "", **ENVELOPE, **changes}


NOTES = [note(1, status="old"), note(2, replaces="n1"), note(3, about=PERSON + "p2")]


class AcceptTest(unittest.TestCase):
    def run_gate(self, probes, notes=NOTES, people=("p1", "p2"), private=False, model=MODEL,
                 mappings=MAPPINGS):
        with tempfile.TemporaryDirectory() as onto, tempfile.TemporaryDirectory() as data:
            doc = {"probes": [{"question": "q", "expect": "a", **p} for p in probes]}
            write_ontology(onto, model=model, mappings=mappings, probes=None if private else doc)
            tables = {"notes": notes}
            if people is not None:
                tables["people"] = [{"id": PERSON + p, "data_scope": "all", **ENVELOPE}
                                    for p in people]
            for name, rows in tables.items():
                with open(os.path.join(data, name + ".csv"), "w", newline="",
                          encoding="utf-8") as f:
                    writer = csv.DictWriter(f, list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
            path = os.path.join(onto, "private.json") if private else None
            if private:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(doc, f)
            return ac.accept(data, onto, path, CORE)

    def test_relation_to_an_extended_type_can_be_answered(self):
        model = {"entities": {**MODEL["entities"], "Staff": {"extends": "core:Person"}}}
        staff = "urn:onto:demo:Staff:s1"
        mappings = {"mappings": {**MAPPINGS["mappings"], "Staff": {}}}
        for urn in (staff, "urn:onto:hr:Employee:e1"):
            with self.subTest(urn):
                result = self.one({"where": {"about": urn}}, [NOTE + "n1"], model=model,
                                  mappings=mappings, notes=[note(1, about=urn)])
                self.assertEqual(result["status"], "pass", result)

    def one(self, query, answer, **kw):
        results, findings = self.run_gate(
            [{"query": {"entity": "Note", **query}, "answer": answer}], **kw)
        self.assertEqual([f for f in findings if f["severity"] == "block"], [])
        return results[0]

    def assert_pass(self, query, answer, **kw):
        result = self.one(query, answer, **kw)
        self.assertEqual((result["status"], result["problems"]), ("pass", []))
        return result

    def assert_problem(self, status, text, query, answer, **kw):
        result = self.one(query, answer, **kw)
        self.assertEqual(result["status"], status, result)
        self.assertIn(text, " ".join(result["problems"]))

    def test_right_answers_pass(self):
        about = {"about": PERSON + "p1"}
        self.assert_pass({"where": {**about, "status": "active"}}, [NOTE + "n2"])
        self.assert_pass({"where": about}, [NOTE + "n2", NOTE + "n1"])  # any order
        self.assert_pass({"where": {"id": [NOTE + "n1", NOTE + "n3"]}}, 2)
        self.assert_pass({"return": "about"}, [PERSON + "p1", PERSON + "p2"])
        self.assert_pass({"return": "topic"}, ["t"])

    def test_wrong_answers_fail(self):
        for answer in ([NOTE + "n2"], [NOTE + "n1", NOTE + "n2", NOTE + "n3"], [], 3):
            with self.subTest(answer):
                self.assert_problem("fail", "differs", {"where": {"about": PERSON + "p1"}}, answer)

    def test_follow_is_ordered(self):
        start = {"where": {"id": NOTE + "n2"}, "follow": "replaces"}
        self.assert_pass(start, [NOTE + "n2", NOTE + "n1"])
        self.assert_problem("fail", "differs", start, [NOTE + "n1", NOTE + "n2"])
        self.assert_problem("not_run", "exactly one", {"follow": "replaces"}, 3)
        self.assert_problem("fail", "loops", start, 2,
                            notes=[note(1, replaces="n2"), note(2, replaces="n1")])
        self.assert_problem("fail", "does not exist", start, 1, notes=[note(2, replaces="n9")])
        self.assert_problem("fail", "unresolved text", start, [NOTE + "n2"],
                            notes=[note(2, replaces_ref="the old note")])

    def test_probe_that_cannot_run_blocks(self):
        results, _ = self.run_gate([{}])
        self.assertEqual(results[0]["status"], "not_run")
        self.assert_problem("not_run", "no column for topic", {"where": {"topic": "t"}}, 0,
                            notes=[{k: v for k, v in note(1).items() if k != "topic"}])
        # An earlier filter that leaves no row must not hide the missing column.
        bare = [{k: v for k, v in note(1).items() if k not in ("topic", "replaces")}]
        old = {"status": "old"}
        for query in ({"where": {**old, "topic": "t"}}, {"where": old, "return": "topic"},
                      {"where": old, "follow": "replaces"}):
            self.assert_problem("not_run", "no column for", query, 0, notes=bare)
        results, _ = self.run_gate([{"query": {"entity": "core:Person"}, "answer": 0}],
                                   people=None)
        self.assertEqual(results[0]["status"], "not_run")

    def test_right_count_on_bad_facts_still_fails(self):
        self.assert_problem("fail", "no evidence", {}, 1, notes=[note(1, evidence="")])
        self.assert_problem("fail", "may be missing", {"where": {"status": "active"}}, 1,
                            notes=[note(1), note(2, status="Active")])
        self.assert_problem("fail", "may be missing", {"where": {"about": PERSON + "p1"}}, 1,
                            notes=[note(1), note(2, about="Example Person")])
        self.assert_problem("fail", "no usable about", {"return": "about"}, 1,
                            notes=[note(1, about="")])
        self.assert_problem("fail", "does not have", {"return": "about"}, 1,
                            notes=[note(1, about=PERSON + "p9")])

    def test_empty_answer_is_not_a_mistyped_id(self):
        self.assert_problem("fail", "does not exist", {"where": {"about": PERSON + "p9"}}, 0)
        self.assert_problem("fail", "not a type", {"where": {"about": NOTE + "n1"}}, 0)
        result = self.assert_pass({"where": {"about": PERSON + "p9"}}, 0, people=None)
        self.assertIn("no row searched", result["notes"][0])

    def test_left_out_rows_are_noted(self):
        result = self.assert_pass({"where": {"about": PERSON + "p1"}}, 1,
                                  notes=[note(1), note(2, about="", about_ref="Example P.")])
        self.assertIn("unresolved text", result["notes"][0])
        result = self.assert_pass({"where": {"status": "active"}}, 1,
                                  notes=[note(1), note(2, status="")])
        self.assertIn("no value", result["notes"][0])

    def test_separately_stored_subtype_is_noted(self):
        model = {"entities": {**MODEL["entities"], "Memo": {"extends": "Note"}}}
        mappings = MAPPINGS["mappings"]
        mappings["Memo"] = {"table": "people"}
        self.addCleanup(mappings.pop, "Memo")
        results, _ = self.run_gate([{"query": {"entity": "Note"}, "answer": 3}], model=model)
        self.assertIn("Memo extends Note", results[0]["notes"][0])

    def test_duplicate_ids_in_the_data_block(self):
        _, findings = self.run_gate([{"query": {"entity": "Note"}, "answer": 1}],
                                    notes=[note(1), note(1)])
        self.assertIn("duplicate_id", [f["check"] for f in findings])

    def test_private_probes_replace_and_are_validated(self):
        good = {"query": {"entity": "Note"}, "answer": 3}
        results, _ = self.run_gate([good], private=True)
        self.assertEqual([r["status"] for r in results], ["pass"])
        results, findings = self.run_gate([{**good, "answer": "3"}], private=True)
        self.assertEqual((results, findings[0]["check"]), ([], "invalid_ontology"))

    def test_malformed_queries_are_rejected(self):
        for query, answer in (
                ({"entity": "Nope"}, 0), ({"entity": "*"}, 0), ({"entity": ["Note"]}, 0),
                ("Note", 0), ({"entity": "Note", "wher": {}}, 0),
                ({"entity": "Note", "where": []}, 0),
                ({"entity": "Note", "where": {"sttus": "active"}}, 0),
                ({"entity": "Note", "where": {"status": "actve"}}, 0),
                ({"entity": "Note", "where": {"status": []}}, 0),
                ({"entity": "Note", "where": {"topic": None}}, 0),
                ({"entity": "Note", "where": {"about": "Example Person"}}, 0),
                ({"entity": "Note", "follow": "about"}, 0),
                ({"entity": "Note", "return": ["id"]}, 0),
                ({"entity": "Note"}, ["n1"]), ({"entity": "Note"}, True),
                ({"entity": "Note"}, -1), ({"entity": "Note"}, None)):
            with self.subTest(query=query, answer=answer):
                results, findings = self.run_gate([{"query": query, "answer": answer}])
                self.assertEqual((results, findings[0]["check"]), ([], "invalid_ontology"))
        for half in ({"query": {"entity": "Note"}}, {"answer": 0}):
            self.assertEqual(self.run_gate([half])[0], [])


class CommandTest(unittest.TestCase):
    def main(self, data, *args):
        with redirect_stdout(io.StringIO()) as out:
            code = ac.main(["accept.py", data, "--ontology", os.path.join(EXAMPLE, "ontology"),
                            *args])
        return code, json.loads(out.getvalue())

    def test_example_is_accepted(self):
        code, report = self.main(os.path.join(EXAMPLE, "data"))
        self.assertEqual((code, report["accepted"], report["summary"]["pass"]), (0, True, 2))

    def test_no_data_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as empty:
            code, report = self.main(empty)
        self.assertEqual((code, report["accepted"], report["summary"]["not_run"]), (1, False, 2))


if __name__ == "__main__":
    unittest.main()
