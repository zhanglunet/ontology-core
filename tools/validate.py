#!/usr/bin/env python3
"""Validate a per-repository ontology/ directory against ontology-core.

Stdlib only. Usage:
    python3 tools/validate.py <ontology-dir> [--core core/core.json] [--json]

Exit code 0 = valid, 1 = violations found (each printed), 2 = usage/IO error.
"""
import argparse
import json
import os
import re
import sys

REQUIRED_FILES = ["manifest.json", "model.json", "mappings.json",
                  "capabilities.json", "aliases.json", "probes.json"]
MANIFEST_REQUIRED = ["namespace", "core_version", "owner", "data_scope"]
SCALAR_TYPES = {"string", "integer", "number", "boolean", "date", "datetime"}
TYPE_SPEC_KEYS = {"type", "list", "optional"}
ATTRIBUTE_KEYS = {"type", "enum", "unit", "unique", "future", "not_before", "meanings",
                  "notes"}
NUMERIC_TYPES = {"integer", "number"}
DATE_TYPES = {"date", "datetime"}
VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
PROBE_QUERY_KEYS = {"entity", "where", "follow", "return"}
URN_RE = re.compile(r"urn:onto:([a-z0-9-]+):([A-Za-z][A-Za-z0-9]*):([A-Za-z0-9][A-Za-z0-9._-]*)")
URN_IN_TEXT_RE = re.compile(r"urn:onto:[A-Za-z0-9._:-]*", re.IGNORECASE)


def unique_keys(pairs):
    """json.load keeps the last of two equal keys without saying so."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key {key!r}")
        result[key] = value
    return result


def load_json(path, errors):
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f, object_pairs_hook=unique_keys)
    except FileNotFoundError:
        errors.append(f"missing file: {path}")
        return None
    except (OSError, ValueError) as e:
        errors.append(f"invalid JSON in {path}: {e}")
        return None
    if not isinstance(doc, dict):
        errors.append(f"{path} must contain a JSON object")
        return None
    return doc


def version_error(declared, core_version):
    """Why a file written for core version `declared` cannot be read with this
    core, or None. Within a major version, newer cores read older files."""
    m = VERSION_RE.fullmatch(declared) if isinstance(declared, str) else None
    if not m:
        return f"core_version {declared!r} is not a version such as {core_version!r}"
    wanted = tuple(map(int, m.groups()))
    have = tuple(map(int, core_version.split(".")))
    if wanted[0] != have[0]:
        return (f"core_version {declared!r} and core {core_version!r} are different major "
                "versions; follow the migration path in CHANGELOG.md")
    if wanted > have:
        return (f"core_version {declared!r} is newer than core {core_version!r}; "
                "upgrade the ontology-core you check with")
    return None


def section(doc, key, where, errors):
    """doc[key] as a dict of dicts; anything else is reported and left out."""
    value = doc.get(key, {})
    if not isinstance(value, dict):
        errors.append(f"{where}: {key} must be an object")
        return {}
    good = {}
    for name, spec in value.items():
        if isinstance(spec, dict):
            good[name] = spec
        else:
            errors.append(f"{where}: {key}.{name} must be an object")
    return good


def type_known(ref, core_entities, domain_entities):
    if ref == "*":
        return True
    if isinstance(ref, list):
        return bool(ref) and all(isinstance(r, str) and type_known(r, core_entities, domain_entities)
                                 for r in ref)
    if not isinstance(ref, str):
        return False
    if ref.startswith("core:"):
        return ref[5:] in core_entities
    return ref in domain_entities


def check_value_type(ref, where, core_entities, domain_entities, errors):
    """A capability input/output: an ontology type, a scalar type, or
    {"type": ..., "list": bool, "optional": bool}."""
    if isinstance(ref, dict):
        unknown = sorted(set(ref) - TYPE_SPEC_KEYS)
        if unknown:
            errors.append(f"{where} has unknown keys {unknown}")
        for flag in ("list", "optional"):
            if not isinstance(ref.get(flag, False), bool):
                errors.append(f"{where}: {flag} must be true or false")
        ref = ref.get("type")
    if isinstance(ref, str) and ref in SCALAR_TYPES:
        return
    if not type_known(ref, core_entities, domain_entities):
        errors.append(f"{where} has unknown type {ref!r}")


def urn_error(urn, namespace, core_entities, domain_entities):
    """Why urn is not a usable stable ID, or None. Types of other namespaces
    are not known here, so only their format is checked."""
    m = URN_RE.fullmatch(urn)
    if not m:
        return "is not urn:onto:<namespace>:<Type>:<local-id>"
    ns, etype, _ = m.groups()
    known = {"core": core_entities, namespace: core_entities | domain_entities}.get(ns)
    if known is not None and etype not in known:
        return f"has unknown type {etype!r}"
    return None


def alias_key(text):
    """Spellings that differ only in case or spacing are the same alias."""
    return " ".join(text.split()).casefold()


def full_model(name, model_entities, core_entities):
    """(attributes, relations) of an entity, including what it inherits."""
    chain, seen = [], set()
    while isinstance(name, str) and name not in seen:
        seen.add(name)
        spec = (core_entities.get(name[5:]) if name.startswith("core:")
                else model_entities.get(name))
        if not isinstance(spec, dict):
            break
        chain.append((name.startswith("core:"), spec))
        name = spec.get("extends")
    attributes, relations = {}, {}
    for is_core, spec in reversed(chain):
        for merged, key in ((attributes, "attributes"), (relations, "relations")):
            for field, value in (spec[key] if isinstance(spec.get(key), dict) else {}).items():
                if key == "attributes" and isinstance(value, dict):
                    inherited = merged.get(field)
                    value = {**(inherited if isinstance(inherited, dict) else {}), **value}
                merged[field] = value
        if is_core:  # the core names its own types without a prefix
            for rel, target in spec.get("relations", {}).items():
                if isinstance(target, list):
                    relations[rel] = [f"core:{t}" for t in target]
                elif target != "*":
                    relations[rel] = f"core:{target}"
    return attributes, relations


def ancestry(name, model_entities):
    """The type itself, then every type it extends, nearest first."""
    chain = []
    while isinstance(name, str) and name not in chain:
        chain.append(name)
        spec = model_entities.get(name)
        name = spec.get("extends") if isinstance(spec, dict) else None
    return chain


def check_extends(name, spec, core_entities, domain_entities, model_entities, errors):
    """Whether the entity inherits from exactly one known type."""
    ext = spec.get("extends")
    if ext is None:
        return
    if not isinstance(ext, str) or ext == "*":
        errors.append(f"entity {name}: extends must name one type, not {ext!r}")
    elif not type_known(ext, core_entities, domain_entities):
        errors.append(f"entity {name} extends unknown type {ext!r}")
    else:
        chain = ancestry(name, model_entities)
        if model_entities.get(chain[-1], {}).get("extends") in chain:
            errors.append(f"entity {name}: extends goes round in a circle "
                          f"({' -> '.join(chain)})")


def check_attribute(where, spec, errors):
    unknown = sorted(set(spec) - ATTRIBUTE_KEYS)
    if unknown:
        errors.append(f"{where} has unknown keys {unknown}")
    if "enum" in spec and not (isinstance(spec["enum"], list) and spec["enum"]):
        errors.append(f"{where}: enum must be a non-empty list")
    for flag in ("unique", "future"):
        if not isinstance(spec.get(flag, False), bool):
            errors.append(f"{where}: {flag} must be true or false")
    kind = spec.get("type")
    if "type" in spec and not (isinstance(kind, str) and kind in SCALAR_TYPES):
        errors.append(f"{where} has unknown type {kind!r}")
        return
    if kind in NUMERIC_TYPES:
        if not (isinstance(spec.get("unit"), str) and spec["unit"].strip()):
            errors.append(f'{where} is a number and must declare its unit ("none" if it has none)')
    elif "unit" in spec:
        errors.append(f"{where}: unit needs type integer or number")
    if "future" in spec and kind not in DATE_TYPES:
        errors.append(f"{where}: future needs type date or datetime")
    if "not_before" in spec:
        if not (isinstance(spec["not_before"], str) and spec["not_before"].strip()):
            errors.append(f"{where}: not_before must name another date")
        if kind not in DATE_TYPES:
            errors.append(f"{where}: not_before needs type date or datetime")


def check_inherited(name, spec, model_entities, core_entities, errors):
    """An entity may narrow what it inherits, never change its meaning."""
    attributes, relations = full_model(spec.get("extends"), model_entities, core_entities)
    own = spec.get("attributes")
    for attr, attr_spec in (own if isinstance(own, dict) else {}).items():
        inherited = attributes.get(attr)
        if not isinstance(inherited, dict) or not isinstance(attr_spec, dict):
            continue
        # Left out, a flag means false; "future" on a declared date loosens it.
        inherited = {"unique": False, **({"future": False} if "type" in inherited else {}),
                     **inherited}
        for key in sorted((set(inherited) & set(attr_spec)) - {"notes"}):
            old, new = inherited[key], attr_spec[key]
            if key == "unique":
                ok = new or not old
            elif key == "future":
                ok = old or not new
            elif key == "enum" and isinstance(old, list) and isinstance(new, list):
                ok = all(v in old for v in new)
            else:
                ok = old == new
            if not ok:
                errors.append(f"entity {name} attribute {attr} redefines the inherited {key} "
                              f"{old!r} as {new!r}")
    own = spec.get("relations")
    for rel, target in (own if isinstance(own, dict) else {}).items():
        if rel not in relations:
            continue
        old = relations[rel] if isinstance(relations[rel], list) else [relations[rel]]
        new = target if isinstance(target, list) else [target]
        if "*" not in old and not all(
                any(t in old for t in ancestry(n, model_entities)) for n in new):
            errors.append(f"entity {name} relation {rel} redefines the inherited target "
                          f"{relations[rel]!r} as {target!r}")


def check_code_tables(doc, model_entities, core_entities, errors):
    """Every code must lead to a value that some attribute declares."""
    enums = [spec["enum"] for entities in (core_entities, model_entities)
             for entity in entities.values() if isinstance(entity.get("attributes"), dict)
             for spec in entity["attributes"].values()
             if isinstance(spec, dict) and isinstance(spec.get("enum"), list)]
    for name, table in section(doc, "code_tables", "aliases.json", errors).items():
        targets = list(table.values())
        if not all(isinstance(t, str) and t.strip() for t in targets) or not all(
                code.strip() for code in table):
            errors.append(f"code table {name} needs a non-empty text for every code and value")
        elif not any(all(t in enum for t in targets) for enum in enums):
            errors.append(f"code table {name}: no attribute in the model declares all of the "
                          f"values {sorted(set(targets))} in its enum")


def check_mappings(mappings, model_entities, core_entities, envelope, errors):
    for name, spec in mappings.items():
        if name not in model_entities and not (
                name.startswith("core:") and name[5:] in core_entities):
            errors.append(f"mappings.json maps unknown entity {name!r}")
            continue
        if "table" in spec and not (isinstance(spec["table"], str) and spec["table"].strip()):
            errors.append(f"mapping {name}: table must be a non-empty string")
        if "label" in spec and not (isinstance(spec["label"], str) and spec["label"].strip()):
            errors.append(f"mapping {name}: label must be a non-empty string")
        attributes, relations = full_model(name, model_entities, core_entities)
        # A relation may also name where the unresolved source text is kept.
        known = ({"id"} | set(envelope) | set(attributes) | set(relations)
                 | {f"{r}_ref" for r in relations})
        for field, column in section_fields(spec, f"mapping {name}", errors).items():
            if field not in known:
                errors.append(f"mapping {name}: unknown field {field!r}")
            if isinstance(column, dict):
                ok = (set(column) <= {"column", "blank_means"}
                      and all(isinstance(v, str) and v.strip() for v in column.values()))
                column = column.get("column") if ok else None
            if not isinstance(column, str) or not column.strip():
                errors.append(f"mapping {name}: field {field} needs a column name or "
                              '{"column": ..., "blank_means": ...}')
    for name in model_entities:
        if name not in mappings:
            errors.append(f"entity {name} has no entry in mappings.json")


def section_fields(spec, where, errors):
    fields = spec.get("fields", {})
    if not isinstance(fields, dict):
        errors.append(f"{where}: fields must be an object")
        return {}
    return fields


def check_aliases(aliases, namespace, core_entities, domain_entities, errors):
    if not isinstance(aliases, dict):
        errors.append("aliases.json: aliases must be an object")
        return
    seen, ids, names = {}, [], []
    for alias, target in aliases.items():
        if not alias.strip() or not isinstance(target, str) or not target.strip():
            errors.append(f"alias {alias!r} needs a non-empty spelling and target")
            continue
        if target.lower().startswith("urn"):
            ids.append(alias)
            problem = urn_error(target, namespace, core_entities, domain_entities)
            if problem:
                errors.append(f"alias {alias!r} target {target!r} {problem}")
        else:
            names.append(alias)
        first, first_target = seen.setdefault(alias_key(alias), (alias, target))
        if first_target != target:
            errors.append(f"aliases {first!r} and {alias!r} are the same spelling but "
                          f"point to {first_target!r} and {target!r}")
    # Plain names are fine for a rename table, but next to stable IDs one is
    # most likely a mistyped ID.
    if ids and names:
        errors.append(f"aliases.json mixes stable IDs with plain names; not an ID: {names[:5]}")


def probe_field(field, attributes, relations, envelope):
    """What a probe may ask about: "reference" (a stable ID), "value" or None."""
    if field == "id" or field in relations:
        return "reference"
    if field in attributes or field in envelope or (
            field.endswith("_ref") and field[:-4] in relations):
        return "value"
    return None


def check_probe_query(probe, where, namespace, model_entities, core, errors):
    """The executable half of a probe, run by tools/accept.py."""
    query, answer = probe.get("query"), probe.get("answer")
    if not isinstance(query, dict) or "answer" not in probe:
        errors.append(f"{where} needs both query (an object) and answer")
        return
    unknown = sorted(set(query) - PROBE_QUERY_KEYS)
    if unknown:
        errors.append(f"{where}: query has unknown keys {unknown}")
    core_entities, domain_entities = set(core["entities"]), set(model_entities)
    entity = query.get("entity")
    if not isinstance(entity, str) or entity == "*" or not type_known(
            entity, core_entities, domain_entities):
        errors.append(f"{where}: query has unknown entity {entity!r}")
        return
    attributes, relations = full_model(entity, model_entities, core["entities"])

    def check_values(field, values, part):
        kind = (probe_field(field, attributes, relations, core["fact_envelope"]["required"])
                if isinstance(field, str) else None)
        if kind is None:
            errors.append(f"{where}: {part} names unknown field {field!r} of {entity}")
            return
        spec = attributes.get(field)
        enum = spec.get("enum") if isinstance(spec, dict) else None
        for value in values:
            if isinstance(value, (dict, list)) or value is None or (
                    isinstance(value, str) and (not value or value != value.strip())):
                errors.append(f"{where}: {part} {field} has unusable value {value!r}")
            elif kind == "reference":
                problem = urn_error(str(value), namespace, core_entities, domain_entities)
                if problem:
                    errors.append(f"{where}: {part} {field} {value!r} {problem}")
            elif isinstance(enum, list) and value not in enum:
                errors.append(f"{where}: {part} {field} {value!r} is not in the declared enum")

    filters = query.get("where", {})
    if not isinstance(filters, dict):
        errors.append(f"{where}: where must be an object")
        filters = {}
    for field, wanted in filters.items():
        if wanted == []:
            errors.append(f"{where}: where {field} lists no value")
        check_values(field, wanted if isinstance(wanted, list) else [wanted], "where")
    follow = query.get("follow")
    if follow is not None and (not isinstance(follow, str) or relations.get(follow) != entity):
        errors.append(f"{where}: follow needs a relation from {entity} to itself, "
                      f"not {follow!r}")
    if isinstance(answer, list):
        check_values(query.get("return", "id"), answer, "answer")
    else:
        check_values(query.get("return", "id"), [], "return")
        if isinstance(answer, bool) or not isinstance(answer, int) or answer < 0:
            errors.append(f"{where}: answer must be a list of values or a count")


def check_probes(doc, namespace, model_entities, core, errors):
    core_entities, domain_entities = set(core["entities"]), set(model_entities)
    probes = doc.get("probes", [])
    if not isinstance(probes, list) or not probes:
        errors.append("probes.json must contain at least one acceptance probe")
        probes = []
    for i, probe in enumerate(probes):
        texts = [probe.get(k) for k in ("question", "expect")] if isinstance(probe, dict) else [None]
        if not all(isinstance(t, str) and t.strip() for t in texts):
            errors.append(f"probe #{i} needs question and expect")
            continue
        for text in texts:
            for urn in URN_IN_TEXT_RE.findall(text):
                urn = urn.rstrip(".:-_")  # sentence punctuation
                problem = urn_error(urn, namespace, core_entities, domain_entities)
                if problem:
                    errors.append(f"probe #{i}: {urn!r} {problem}")
        if "query" in probe or "answer" in probe:
            check_probe_query(probe, f"probe #{i}", namespace, model_entities, core, errors)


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
        elif not manifest[field]:
            errors.append(f"manifest.json field is empty: {field}")
    problem = version_error(manifest.get("core_version"), core["version"])
    if problem:
        errors.append(problem)
    if not isinstance(manifest.get("data_scope", {}), dict):
        errors.append("manifest.json: data_scope must be an object")
    ns = manifest.get("namespace", "")
    if not isinstance(ns, str) or not re.fullmatch(r"[a-z0-9-]+", ns):
        errors.append(f"namespace {ns!r} must be lowercase letters/digits/hyphens")
        ns = ""
    elif ns == core["namespace"]:
        errors.append(f"namespace {ns!r} is reserved for the shared core")

    entities = section(docs["model.json"], "entities", "model.json", errors)
    domain_entities = set(entities)
    for name, spec in entities.items():
        if name in core_entities:
            errors.append(f"entity {name} redefines a core concept; extend instead")
        check_extends(name, spec, core_entities, domain_entities, entities, errors)
        relations = spec.get("relations", {})
        if not isinstance(relations, dict):
            errors.append(f"entity {name}: relations must be an object")
            relations = {}
        for rel, target in relations.items():
            if not type_known(target, core_entities, domain_entities):
                errors.append(f"entity {name} relation {rel} -> unknown type {target!r}")
        effective, _ = full_model(name, entities, core["entities"])
        for attr in section(spec, "attributes", f"entity {name}", errors):
            check_attribute(f"entity {name} attribute {attr}", effective[attr], errors)
        for attr, attr_spec in effective.items():
            other = attr_spec.get("not_before") if isinstance(attr_spec, dict) else None
            if isinstance(other, str) and other.strip():
                target = effective.get(other)
                if other == attr or not isinstance(target, dict) \
                        or target.get("type") not in ("date", "datetime"):
                    errors.append(f"entity {name} attribute {attr}: not_before must name "
                                  f"another date attribute, not {other!r}")
        check_inherited(name, spec, entities, core["entities"], errors)

    check_mappings(section(docs["mappings.json"], "mappings", "mappings.json", errors),
                   entities, core["entities"], core["fact_envelope"]["required"], errors)
    check_aliases(docs["aliases.json"].get("aliases", {}), ns,
                  core_entities, domain_entities, errors)
    check_code_tables(docs["aliases.json"], entities, core["entities"], errors)

    caps = section(docs["capabilities.json"], "capabilities", "capabilities.json", errors)
    for name, spec in caps.items():
        inputs = spec.get("input", {})
        if not isinstance(inputs, dict):
            errors.append(f"capability {name}: input must be an object")
            inputs = {}
        for arg, ref in inputs.items():
            check_value_type(ref, f"capability {name} input {arg}",
                             core_entities, domain_entities, errors)
        if spec.get("output") is not None:
            check_value_type(spec["output"], f"capability {name} output",
                             core_entities, domain_entities, errors)
        # An omitted flag must not pass as "read-only".
        if not isinstance(spec.get("write"), bool):
            errors.append(f"capability {name} must declare write as true or false")
        if spec.get("write") and spec.get("gate") != "review":
            errors.append(f"capability {name} is a write without gate=review")

    check_probes(docs["probes.json"], ns, entities, core, errors)
    return errors


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("ontology_dir")
    parser.add_argument("--core", default=os.path.join(os.path.dirname(__file__), "..", "core",
                                                       "core.json"))
    parser.add_argument("--json", action="store_true", help="print one JSON object")
    args = parser.parse_args(argv[1:])
    ontology_dir, errors, notes = args.ontology_dir, [], []
    core = load_json(args.core, errors)
    if core is None:
        for e in errors:
            print(f"ERROR {e}", file=sys.stderr if args.json else sys.stdout)
        return 2
    errors = validate(ontology_dir, core)
    if not errors:
        declared = load_json(os.path.join(ontology_dir, "manifest.json"), [])["core_version"]
        if declared != core["version"]:
            notes.append(f"written for core {declared}; see CHANGELOG.md for what changed since")
        probes = load_json(os.path.join(ontology_dir, "probes.json"), [])["probes"]
        text_only = sum("query" not in p for p in probes)
        if text_only:
            notes.append(f"{text_only} of {len(probes)} probe(s) have no query, so "
                         "tools/accept.py cannot run them and will block")
    if args.json:
        print(json.dumps({"valid": not errors, "core_version": core["version"],
                          "errors": errors, "notes": notes}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    for e in errors:
        print(f"ERROR {e}")
    if errors:
        print(f"{len(errors)} violation(s) in {ontology_dir}")
        return 1
    print(f"OK {ontology_dir} (core {core['version']})")
    for note in notes:
        print(f"NOTE {note}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
