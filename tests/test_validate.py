import copy
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import validate as v

ROOT = os.path.join(os.path.dirname(__file__), "..")
with open(os.path.join(ROOT, "core", "core.json"), encoding="utf-8") as f:
    CORE = json.load(f)
EXAMPLE = os.path.join(ROOT, "examples", "fictional-meeting", "ontology")


def write_ontology(tmp, manifest=None, model=None, caps=None, probes=None):
    docs = {
        "manifest.json": manifest or {"namespace": "demo", "core_version": CORE["version"],
                                      "owner": "demo-team", "data_scope": {"visibility": "team"}},
        "model.json": model or {"entities": {"Widget": {"extends": "core:Document"}}},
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

    def test_write_without_review_gate_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            caps = {"capabilities": {"do_it": {"input": {}, "output": "core:Task", "write": True}}}
            write_ontology(tmp, caps=caps)
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("gate=review" in e for e in errors), errors)

    def test_core_version_mismatch_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest = {"namespace": "demo", "core_version": "9.9.9",
                        "owner": "demo-team", "data_scope": {}}
            write_ontology(tmp, manifest=manifest)
            errors = v.validate(tmp, CORE)
            self.assertTrue(any("core_version" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
