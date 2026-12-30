import copy
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import validate as v

ROOT = os.path.join(os.path.dirname(__file__), "..")
with open(os.path.join(ROOT, "core", "core.json"), encoding="utf-8") as f:
    CORE = json.load(f)
EXAMPLE = os.path.join(ROOT, "examples", "fictional-meeting", "ontology")


def write_ontology(tmp, manifest=None, model=None, caps=None, probes=None,
                   mappings=None, aliases=None):
    model = model or {"entities": {"Widget": {"extends": "core:Document"}}}
    docs = {
        "manifest.json": manifest or {"namespace": "demo", "core_version": CORE["version"],
                                      "owner": "demo-team", "data_scope": {"visibility": "team"}},
        "model.json": model,
        "mappings.json": mappings or {"mappings": {n: {} for n in model["entities"]}},
        "aliases.json": aliases or {"aliases": {}},
        "capabilities.json": caps or {"capabilities": {}},
        "probes.json": probes or {"probes": [{"question": "q", "expect": "a"}]},
    }
    for name, doc in docs.items():
        with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
            json.dump(doc, f)
    return tmp


class ValidateTest(unittest.TestCase):
    def test_example_is_valid(self):
        self.assertEqual(v.validate(EXAMPLE, CORE), [])

    def test_label_must_be_text(self):
        with tempfile.TemporaryDirectory() as tmp:
            for label, wrong in (("部件", 0), (123, 1), (" ", 1)):
                write_ontology(tmp, mappings={"mappings": {"Widget": {"label": label}}})
                self.assertEqual(len(v.validate(tmp, CORE)), wrong, label)

    def test_redefining_core_entity_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_ontology(tmp, model={"entities": {"Person": {}}})
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("redefines a core concept" in e for e in errors), errors)

    def test_unknown_relation_target_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_ontology(tmp, model={"entities": {"Widget": {"relations": {"x": "core:Nope"}}}})
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("unknown type" in e for e in errors), errors)

    def test_nested_relation_target_blocks(self):
        self.assert_blocked("unknown type", model={"entities": {
            "Widget": {"relations": {"x": [["core:Person"]]}}}})

    def test_write_without_review_gate_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            caps = {"capabilities": {"do_it": {"input": {}, "output": "core:Task", "write": True}}}
            write_ontology(tmp, caps=caps)
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("gate=review" in e for e in errors), errors)

    def test_core_version_within_a_major_version(self):
        for declared, core, expected in (
                ("1.2.3", "1.2.3", None), ("1.2.3", "1.3.0", None), ("1.9.0", "1.10.0", None),
                ("0.1.0", "0.2.0", None), ("1.3.0", "1.2.9", "newer"),
                ("1.2.4", "1.2.3", "newer"), ("0.9.0", "1.0.0", "major"),
                ("2.0.0", "1.0.0", "major"), ("1.2", "1.2.3", "not a version"),
                ("v1.2.3", "1.2.3", "not a version"), (None, "1.2.3", "not a version"),
                (1.2, "1.2.3", "not a version")):
            with self.subTest(declared=declared, core=core):
                problem = v.version_error(declared, core)
                if expected:
                    self.assertIn(expected, problem)
                else:
                    self.assertIsNone(problem)

    def test_changelog_describes_the_current_version(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
            released = re.findall(r"^## (\d\S*)", f.read(), re.MULTILINE)
        self.assertEqual(released[0], CORE["version"])

    def test_core_version_mismatch_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = {"namespace": "demo", "core_version": "9.9.9",
                        "owner": "demo-team", "data_scope": {}}
            write_ontology(tmp, manifest=manifest)
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("core_version" in e for e in errors), errors)

    def errors_for(self, **docs):
        with tempfile.TemporaryDirectory() as tmp:
            return v.validate(write_ontology(tmp, **docs), CORE)

    def assert_blocked(self, text, **docs):
        errors = self.errors_for(**docs)
        self.assertTrue(any(text in e for e in errors), errors)

    def manifest(self, **changes):
        return {"namespace": "demo", "core_version": CORE["version"], "owner": "demo-team",
                "data_scope": {"visibility": "team"}, **changes}

    def test_every_file_is_required(self):
        for name in v.REQUIRED_FILES:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                os.remove(os.path.join(write_ontology(tmp), name))
                self.assertTrue(any(name in e for e in v.validate(tmp, CORE)))

    def test_duplicate_json_key_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_ontology(tmp)
            with open(os.path.join(tmp, "aliases.json"), "w", encoding="utf-8") as f:
                f.write('{"aliases": {"A": "X", "A": "Y"}}')
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("duplicate key 'A'" in e for e in errors), errors)

    def test_manifest_values(self):
        self.assert_blocked("reserved", manifest=self.manifest(namespace="core"))
        self.assert_blocked("is empty: data_scope", manifest=self.manifest(data_scope={}))

    def test_mappings_match_the_model(self):
        self.assert_blocked("no entry in mappings", mappings={"mappings": {}})
        self.assert_blocked("unknown entity 'Ghost'",
                            mappings={"mappings": {"Widget": {}, "Ghost": {}}})
        self.assert_blocked("unknown field 'colour'",
                            mappings={"mappings": {"Widget": {"fields": {"colour": "c"}}}})
        self.assert_blocked("needs a column name",
                            mappings={"mappings": {"Widget": {"fields": {"id": {"col": "x"}}}}})
        # authored_by is inherited from core:Document.
        self.assertEqual(self.errors_for(mappings={"mappings": {"Widget": {
            "table": "widgets", "fields": {
                "id": "no", "authored_by": "author", "authored_by_ref": "author_text",
                "data_scope": {"column": "team", "blank_means": "everyone"}}}}}), [])

    def test_aliases(self):
        person = "urn:onto:core:Person:p-1"
        self.assert_blocked("same spelling", aliases={"aliases": {
            "E. Person": person, "e.  person": "urn:onto:core:Person:p-2"}})
        self.assert_blocked("unknown type", aliases={"aliases": {"A": "urn:onto:core:Persn:1"}})
        self.assert_blocked("is not urn:onto", aliases={"aliases": {"A": "urn:onto:core:Person"}})
        self.assert_blocked("mixes stable IDs", aliases={"aliases": {"A": person, "B": "p-1"}})
        for good in ({"A": person, "a": person}, {"Old Dept": "New Dept"},
                     {"A": "urn:onto:other:Thing:1", "B": "urn:onto:demo:Widget:1"}):
            self.assertEqual(self.errors_for(aliases={"aliases": good}), [])

    def test_empty_enum_blocks(self):
        self.assert_blocked("non-empty list", model={"entities": {
            "Widget": {"attributes": {"kind": {"enum": []}}}}})

    def test_probe_content(self):
        for probe in ({"question": " ", "expect": "a"}, {"question": "q", "expect": ""}, "q"):
            self.assert_blocked("needs question", probes={"probes": [probe]})
        self.assert_blocked("unknown type 'Persn'", probes={"probes": [
            {"question": "Who is urn:onto:core:Persn:1?", "expect": "a"}]})
        self.assertEqual(self.errors_for(probes={"probes": [
            {"question": "Is it urn:onto:core:Person:p-1.", "expect": "a"}]}), [])

    def test_omitted_write_flag_blocks(self):
        self.assert_blocked("must declare write", caps={"capabilities": {"do_it": {}}})

    def test_scalar_and_detailed_types(self):
        def caps(ref):
            return {"capabilities": {"find": {"input": {"x": ref}, "output": ref, "write": False}}}
        for ref in ("string", {"type": "integer", "optional": True},
                    {"type": "Widget", "list": True}, {"type": ["core:Person", "Widget"]}):
            self.assertEqual(self.errors_for(caps=caps(ref)), [])
        for ref in ("text", {}, {"type": "Nope"}, {"type": "string", "lst": True},
                    {"type": "string", "list": "yes"}, 5, None):
            self.assertNotEqual(self.errors_for(caps=caps(ref)), [])

    def test_wrong_shapes_are_reported_not_raised(self):
        for docs in ({"model": {"entities": {"Widget": []}}}, {"caps": {"capabilities": []}},
                     {"caps": {"capabilities": {"x": 1}}}, {"aliases": {"aliases": []}},
                     {"mappings": {"mappings": {"Widget": {"fields": []}}}},
                     {"probes": {"probes": {"question": "q"}}},
                     {"manifest": self.manifest(namespace=5)}):
            with self.subTest(docs):
                self.assertNotEqual(self.errors_for(**docs), [])

    def entities(self, **entities):
        return self.errors_for(model={"entities": {"Widget": {}, **entities}})

    def test_extends_must_lead_to_one_type(self):
        self.assertEqual(self.entities(A={"extends": "B"}, B={"extends": "core:Task"}), [])
        for entities in ({"A": {"extends": "B"}, "B": {"extends": "A"}},
                         {"A": {"extends": "A"}}, {"A": {"extends": "*"}},
                         {"A": {"extends": ["core:Task"]}}):
            with self.subTest(entities):
                self.assertNotEqual(self.entities(**entities), [])

    def test_inherited_meaning_may_be_narrowed_not_changed(self):
        def decision(status=None, target="core:Meeting"):
            return self.entities(Review={"extends": "core:Meeting"}, D={
                "extends": "core:Decision", "attributes": {"status": status or {}},
                "relations": {"decided_in": target}})
        for args in ((), ({"enum": ["decided"]},), ({"notes": "x"}, "Review")):
            self.assertEqual(decision(*args), [])
        for args in (({"enum": ["yes", "no"]},), ({"meanings": {"decided": "maybe"}},),
                     (None, "Widget"), (None, "*"), (None, ["core:Meeting", "core:Person"])):
            with self.subTest(args):
                self.assertTrue(any("redefines the inherited" in e for e in decision(*args)))

    def test_attribute_declarations(self):
        def attribute(spec):
            return self.entities(A={"attributes": {"x": spec}})
        for spec in ({}, {"type": "string"}, {"type": "number", "unit": "元"},
                     {"type": "integer", "unit": "none"}, {"type": "date", "future": True},
                     {"enum": ["a"], "unique": False}):
            self.assertEqual(attribute(spec), [], spec)
        for spec in ({"type": "text"}, {"type": ["string"]}, {"type": None}, {"type": "number"},
                     {"type": "string", "unit": "元"}, {"unit": "元"}, {"uniqe": True},
                     {"unique": "yes"}, {"future": True}, {"enum": []}):
            self.assertNotEqual(attribute(spec), [], spec)

    def test_not_before_names_another_date(self):
        def due(spec, **others):
            return self.entities(A={"attributes": {"made": {"type": "date"}, **others}},
                                 B={"extends": "A", "attributes": {"due": spec}})
        self.assertEqual(due({"type": "date", "not_before": "made"}), [])
        for spec in ({"type": "date", "not_before": "due"}, {"type": "date", "not_before": "x"},
                     {"type": "date", "not_before": "note"}, {"type": "date", "not_before": ""},
                     {"type": "date", "not_before": ["made"]},
                     {"type": "string", "not_before": "made"}):
            with self.subTest(spec):
                self.assertNotEqual(due(spec, note={"type": "string"}), [])

    def test_attribute_completes_what_it_inherits(self):
        def child(inherited, own):
            return self.entities(A={"attributes": {"x": inherited}},
                                 B={"extends": "A", "attributes": {"x": own}})
        amount = {"type": "number", "unit": "元"}
        planned = {"type": "date", "future": True}
        for inherited, own in ((planned, {"future": True}), (planned, {"future": False}),
                               ({}, planned), ({"unique": False}, {"unique": True})):
            self.assertEqual(child(inherited, own), [])
        for inherited, own in (({"type": "date"}, {"future": True}),
                               ({"type": "date", "future": False}, {"future": True}),
                               ({"unique": True}, {"unique": False})):
            self.assertTrue(any("redefines the inherited" in e for e in child(inherited, own)))
        self.assertEqual(child(amount, {"type": "number", "unique": True}), [])
        self.assertNotEqual(child(amount, {"unit": "万元"}), [])
        self.assertNotEqual(child({"type": "string"}, {"future": True}), [])

    def test_code_tables_lead_to_declared_values(self):
        def tables(doc):
            return self.errors_for(aliases={"aliases": {}, "code_tables": doc})
        self.assertEqual(tables({"s": {"open": "undecided", "done": "decided"}}), [])
        for doc in ({"s": {"open": "no_such_status"}}, {"s": {"done": 1}},
                    {"s": {"": "decided"}}, {"s": []}, []):
            self.assertNotEqual(tables(doc), [], doc)


if __name__ == "__main__":
    unittest.main()
