import contextlib
import copy
import csv
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import cross_examine as ce
import identity as idt
import validate as v
from test_validate import CORE, ROOT, write_ontology

EXAMPLE = os.path.join(ROOT, "examples", "fictional-identity", "identity.json")
P = "urn:onto:core:Person:"
PROJECT = "urn:onto:core:Project:"
ENVELOPE = {"evidence": "e", "recorded_at": "2026-12-01", "version": 1, "data_scope": "team"}


def live(*names, version=1, **accounts):
    return {"names": list(names), "accounts": accounts, **ENVELOPE, "version": version}


def redirect(*targets, version=2):
    return {"redirect_to": list(targets), "reason": "r", **ENVELOPE, "version": version}


def doc(entities, homonyms=()):
    return {"core_version": CORE["version"], "entities": entities, "homonyms": list(homonyms)}


def build(entities, homonyms=()):
    registry, errors, _ = idt.check(doc(entities, homonyms), CORE)
    assert not errors, errors
    return registry


class CheckTest(unittest.TestCase):
    def assert_blocked(self, text, entities, homonyms=()):
        errors = idt.check(doc(entities, homonyms), CORE)[1]
        self.assertTrue(any(text in e for e in errors), errors)

    def test_example_is_valid(self):
        with open(EXAMPLE, encoding="utf-8") as f:
            _, errors, warnings = idt.check(json.load(f), CORE)
        self.assertEqual((errors, warnings), ([], []))

    def test_account_of_two_people_blocks(self):
        self.assert_blocked("one account is one entity", {
            P + "a": live("A", email=["x@example.com"]),
            P + "b": live("B", email=[" X@Example.com"])})

    def test_shared_name_blocks_until_declared(self):
        people = {P + "a": live("Same Name"), P + "b": live("same  name")}
        both = {"name": "Same Name", "ids": [P + "a", P + "b"]}
        self.assert_blocked("is shared by", people)
        build(people, [both])
        self.assert_blocked("but the name is held by", {**people, P + "c": live("Same Name")},
                            [both])
        self.assert_blocked("but the name is held by",
                            {**people, P + "b": live("Other")}, [both])

    def test_malformed_entries_block(self):
        for text, entry in [
                ("needs at least one name", live()),
                ("not a non-empty string", live("A", employee_no=[17])),
                ("must be a non-empty list", live("A", email="x@example.com")),
                ("must be lower case", live("A", Email=["x"])),
                ("reads as a stable ID", live(P + "b")),
                ("cannot have ['account']", {**live("A"), "account": {}}),
                ("evidence must be", {**live("A"), "evidence": ""}),
                ("recorded_at must be", {**live("A"), "recorded_at": "soon"}),
                ("version must be", {**live("A"), "version": True}),
                ("must be an object", "A")]:
            with self.subTest(text):
                self.assert_blocked(text, {P + "a": entry})

    def test_unusable_ids_block(self):
        self.assert_blocked("is not urn:onto", {"person-a": live("A")})
        self.assert_blocked("unknown type", {"urn:onto:core:Human:a": live("A")})
        self.assert_blocked("differ only in case", {P + "old": live("A"), P + "OLD": live("B")})
        self.assert_blocked("own repository", {"urn:onto:meeting:Person:a": live("A")})

    def test_bad_redirects_block(self):
        a = live("A")
        self.assert_blocked("not in the registry", {P + "a": a, P + "b": redirect(P + "x")})
        self.assert_blocked("another type", {PROJECT + "a": a, P + "b": redirect(PROJECT + "a")})
        self.assert_blocked("list of different IDs", {P + "a": a, P + "b": redirect()})
        self.assert_blocked("form a loop", {P + "a": redirect(P + "b"), P + "b": redirect(P + "a")})
        self.assert_blocked("cannot have ['names']",
                            {P + "a": a, P + "b": {**redirect(P + "a"), "names": ["B"]}})

    def test_duplicate_json_key_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "identity.json")
            entry = json.dumps(live("A"))
            with open(path, "w", encoding="utf-8") as f:
                f.write(f'{{"core_version": "{CORE["version"]}", "entities": '
                        f'{{"{P}a": {entry}, "{P}a": {entry}}}}}')
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                idt.load(path)


class ResolveTest(unittest.TestCase):
    def setUp(self):
        self.registry = build({
            P + "a": live("Ann", "Same", employee_no=["0001"]),
            P + "b": live("Bob", "Same", badge=["0001"]),
            P + "old": redirect(P + "older"), P + "older": redirect(P + "a"),
            P + "split": redirect(P + "a", P + "b"),
            PROJECT + "ann": live("ann")},
            [{"name": "Same", "ids": [P + "a", P + "b"]}])

    def assert_resolves(self, status, urn, *args):
        result = self.registry.resolve(*args)
        self.assertEqual((result["status"], result["id"]), (status, urn), result)
        return result["candidates"]

    def test_spelling(self):
        self.assert_resolves("resolved", P + "a", "  ANN ", "Person")
        self.assert_resolves("unresolved", None, "Ann B", "Person")
        self.assert_resolves("unresolved", None, " ")

    def test_never_picks_a_candidate(self):
        both = [P + "a", P + "b"]
        self.assertEqual(self.assert_resolves("ambiguous", None, "same"), both)
        self.assertEqual(self.assert_resolves("ambiguous", None, "0001"), both)
        self.assertEqual(self.assert_resolves("ambiguous", None, P + "split"), both)
        self.assertEqual(self.assert_resolves("ambiguous", None, "Ann"), [P + "a", PROJECT + "ann"])

    def test_system_narrows(self):
        self.assert_resolves("resolved", P + "b", "0001", "Person", "badge")
        self.assert_resolves("unresolved", None, "Ann", "Person", "badge")

    def test_ids(self):
        self.assert_resolves("resolved", P + "a", P + "old")
        self.assert_resolves("orphan", None, P + "nobody")
        self.assert_resolves("orphan", None, P + "a", "Project")

    def test_aliases_leave_out_what_is_ambiguous(self):
        table, left_out = self.registry.aliases(["Person"])
        self.assertEqual(table, {"Ann": P + "a", "Bob": P + "b",
                                 P + "old": P + "a", P + "older": P + "a"})
        self.assertEqual(set(left_out), {"same", "0001", P + "split"})
        self.assertIn("ann", self.registry.aliases()[1])


class CompareTest(unittest.TestCase):
    BEFORE = {P + "a": live("Ann", chat=["c1"]), P + "b": live("Annie", chat=["c2"])}

    def compare(self, after, homonyms=()):
        return idt.compare(build(copy.deepcopy(self.BEFORE)), build(after, homonyms))

    def test_clean_merge(self):
        self.assertEqual(self.compare({
            P + "a": live("Ann", "Annie", chat=["c1", "c2"], version=2),
            P + "b": redirect(P + "a")}), ([], []))

    def assert_warns(self, text, after, homonyms=()):
        errors, warnings = self.compare(after, homonyms)
        self.assertEqual(errors, [])
        self.assertTrue(any(text in w for w in warnings), warnings)

    def test_removed_id_and_same_version_block(self):
        errors, _ = self.compare({P + "a": live("Ann", "A", chat=["c1"])})
        self.assertEqual(len(errors), 2, errors)

    def test_merge_that_forgets_an_account_warns(self):
        self.assert_warns("no longer leads anywhere", {
            P + "a": live("Ann", "Annie", chat=["c1"], version=2), P + "b": redirect(P + "a")})

    def test_moved_account_warns(self):
        self.assert_warns("account chat 'c2' moved", {
            P + "a": live("Ann", chat=["c1", "c2"], version=2), P + "b": live("Annie", version=2)})

    def test_reused_id_warns(self):
        self.assert_warns("must not be reused", {
            **self.BEFORE, P + "b": live("Zoe", chat=["c9"], version=2)})

    def test_name_that_becomes_shared_warns(self):
        self.assert_warns("is now ambiguous", {**self.BEFORE, P + "c": live("Ann")},
                          [{"name": "Ann", "ids": [P + "a", P + "c"]}])

    def test_undone_merge_warns(self):
        old = build({P + "a": live("Ann"), P + "b": redirect(P + "a")})
        new = build({P + "a": live("Ann"), P + "b": live("Bob", version=3)})
        self.assertIn("no longer redirects", idt.compare(old, new)[1][0])


class CommandTest(unittest.TestCase):
    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = idt.main(["identity.py", *args])
        return code, out.getvalue(), err.getvalue()

    def test_exit_codes(self):
        self.assertEqual(self.run_main("check", EXAMPLE, "--previous", EXAMPLE)[0], 0)
        self.assertEqual(self.run_main("resolve", EXAMPLE, "E. Person")[0], 0)
        self.assertEqual(self.run_main("resolve", EXAMPLE, "Sample Name")[0], 1)
        self.assertEqual(self.run_main("resolve", EXAMPLE, "x", "--type", "Human")[0], 2)
        self.assertEqual(self.run_main("resolve", EXAMPLE, "x", "--system", "emial")[0], 2)
        self.assertEqual(self.run_main("check", EXAMPLE + ".missing")[0], 2)

    def test_invalid_registry_exports_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "identity.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(doc({P + "a": live("Same"), P + "b": live("Same")}), f)
            code, out, err = self.run_main("aliases", path)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("is shared by", err)

    def test_exports_fit_the_other_tools(self):
        """aliases passes the validator; table lets gate 2 find a merged ID."""
        aliases = json.loads(self.run_main("aliases", EXAMPLE)[1])
        table = self.run_main("table", EXAMPLE, "--type", "Person")[1]
        self.assertNotIn("Example Person", table)
        with tempfile.TemporaryDirectory() as onto, tempfile.TemporaryDirectory() as data:
            write_ontology(onto, aliases=aliases, model={"entities": {
                "Note": {"relations": {"about": "core:Person"}}}}, mappings={"mappings": {
                    "Note": {"table": "notes"}, "core:Person": {"table": "people"}}})
            self.assertEqual(v.validate(onto, CORE), [])
            with open(os.path.join(data, "people.csv"), "w", encoding="utf-8") as f:
                f.write(table)
            with open(os.path.join(data, "notes.csv"), "w", newline="", encoding="utf-8") as f:
                rows = [{"id": f"n{i}", "about": P + who, **ENVELOPE}
                        for i, who in enumerate(["example-001", "example-002"])]
                writer = csv.DictWriter(f, list(rows[0]))
                writer.writeheader()
                writer.writerows(rows)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                ce.main(["cross_examine.py", data, "--ontology", onto])
        self.assertIn("1 reference(s) to unknown core:Person", out.getvalue())
        self.assertIn("example-002", out.getvalue())


if __name__ == "__main__":
    unittest.main()
