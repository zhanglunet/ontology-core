#!/usr/bin/env python3
"""Validate a per-repository ontology/ directory against ontology-core.

Stdlib only. Usage:
    python3 tools/validate.py <ontology-dir> [--core core/core.json]

Exit code 0 = valid, 1 = violations found (each printed), 2 = usage/IO error.
"""
import json
import os
import sys

REQUIRED_FILES = ["manifest.json", "model.json", "capabilities.json", "probes.json"]
MANIFEST_REQUIRED = ["namespace", "core_version", "owner", "data_scope"]


def load_json(path, errors):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        errors.append(f"missing file: {path}")
    except json.JSONDecodeError as e:
        errors.append(f"invalid JSON in {path}: {e}")
    return None


def type_known(ref, core_entities, domain_entities):
    if ref == "*":
        return True
    if isinstance(ref, list):
        return all(type_known(r, core_entities, domain_entities) for r in ref)
    if ref.startswith("core:"):
        return ref[5:] in core_entities
    return ref in domain_entities


def validate(ontology_dir, core):
    errors = []
    core_entities = set(core["entities"].keys())

    docs = {}
    for name in REQUIRED_FILES:
        docs[name] = load_json(os.path.join(ontology_dir, name), errors)
    if errors:
        return errors

    manifest = docs["manifest.json"]
    for field in MANIFEST_REQUIRED:
        if field not in manifest:
            errors.append(f"manifest.json missing field: {field}")
    if manifest.get("core_version") != core["version"]:
        errors.append(
            f"core_version {manifest.get('core_version')!r} != core {core['version']!r} "
            "(declare the version you extend; upgrade deliberately)"
        )
    ns = manifest.get("namespace", "")
    if not ns or not all(c.islower() or c.isdigit() or c == "-" for c in ns):
        errors.append(f"namespace {ns!r} must be lowercase letters/digits/hyphens")

    model = docs["model.json"]
    domain_entities = set(model.get("entities", {}).keys())
    for name, spec in model.get("entities", {}).items():
        if name in core_entities:
            errors.append(f"entity {name} redefines a core concept; extend instead")
        ext = spec.get("extends")
        if ext is not None and not type_known(ext, core_entities, domain_entities):
            errors.append(f"entity {name} extends unknown type {ext!r}")
        for rel, target in spec.get("relations", {}).items():
            if not type_known(target, core_entities, domain_entities):
                errors.append(f"entity {name} relation {rel} -> unknown type {target!r}")

    caps = docs["capabilities.json"].get("capabilities", {})
    for name, spec in caps.items():
        for arg, ref in spec.get("input", {}).items():
            if not type_known(ref, core_entities, domain_entities):
                errors.append(f"capability {name} input {arg} has unknown type {ref!r}")
        out = spec.get("output")
        if out is not None and not type_known(out, core_entities, domain_entities):
            errors.append(f"capability {name} output has unknown type {out!r}")
        if spec.get("write") and spec.get("gate") != "review":
            errors.append(f"capability {name} is a write without gate=review")

    probes = docs["probes.json"].get("probes", [])
    if not probes:
        errors.append("probes.json must contain at least one acceptance probe")
    for i, probe in enumerate(probes):
        if "question" not in probe or "expect" not in probe:
            errors.append(f"probe #{i} needs question and expect")

    return errors


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    ontology_dir = argv[1]
    core_path = os.path.join(os.path.dirname(__file__), "..", "core", "core.json")
    if "--core" in argv:
        core_path = argv[argv.index("--core") + 1]
    errors = []
    core = load_json(core_path, errors)
    if core is None:
        for e in errors:
            print(f"ERROR {e}")
        return 2
    errors = validate(ontology_dir, core)
    if errors:
        for e in errors:
            print(f"ERROR {e}")
        print(f"{len(errors)} violation(s) in {ontology_dir}")
        return 1
    print(f"OK {ontology_dir} (core {core['version']})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
