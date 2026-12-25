#!/usr/bin/env python3
"""Acceptance gate (gate 3): run the probe questions and compare the answers.

Usage:
    python3 tools/accept.py <data-dir> --ontology <ontology-dir> [--probes probes.json]

<data-dir> holds the tables named in mappings.json, exported from the loaded
ontology. Each probe's query runs over them and the result must equal the
probe's answer. --probes replaces the ontology's own probes.json, so that
questions about real data can stay in a private overlay.

A probe that cannot run (no query, no table, no column) blocks; it is never
counted as answered. So does an answer that rests on unreadable values, on
references to nothing, or on facts without evidence, time, version or
data_scope.

Exit code 0 = every probe passed, 1 = blocked, 2 = usage/IO.
"""
import argparse
import json
import os
import sys
from collections import defaultdict

import cross_examine as cx
import validate


class NotRun(Exception):
    """The data or the probe does not allow an answer."""


class Runner:
    def __init__(self, checks, present):
        self.checks = checks
        self.envelope = checks.core["fact_envelope"]["required"]
        self.present = {name: (mapping, table) for name, mapping, table in present}

    def run(self, probe):
        result = {"question": probe["question"], "expect": probe["expect"], "status": "not_run",
                  "problems": [], "notes": []}
        if "query" not in probe:
            result["problems"].append("the probe has no query, so nothing was run")
            return result
        result["answer"] = probe["answer"]
        try:
            actual = self.ask(probe["query"], result["problems"], result["notes"])
        except NotRun as e:
            result["problems"].append(str(e))
            return result
        expected = probe["answer"]
        if isinstance(expected, list):
            result["actual"] = actual
            expected = [cx.to_text(v) for v in expected]
            if "follow" not in probe["query"]:  # only a chain has an order
                expected, actual = sorted(expected), sorted(actual)
            same = expected == actual
        else:
            result["actual"] = len(actual)
            same = expected == len(actual)
        if not same:
            result["problems"].append("the result differs from the answer")
        result["status"] = "fail" if result["problems"] else "pass"
        return result

    def ask(self, query, problems, notes):
        """The distinct values the query returns, in table or chain order."""
        entity = query["entity"]
        if entity not in self.present:
            raise NotRun(f"the data has no rows for {entity}")
        self.entity = entity
        self.mapping, self.table = self.present[entity]
        self.attributes, self.relations = validate.full_model(
            entity, self.checks.model, self.checks.core["entities"])
        for name in self.present:
            if name != entity and self.extends(name, entity):
                notes.append(f"{name} extends {entity} but has its own table; not searched")

        # Before any filter: with no rows left, a missing column would go unnoticed.
        returned = query.get("return", "id")
        for field in ["id", *query.get("where", {}), returned,
                      *([query["follow"]] if "follow" in query else [])]:
            self.column(field)

        rows = self.checks.tables[self.table]
        for field, wanted in query.get("where", {}).items():
            rows = self.filter(rows, field, wanted, problems, notes)
        if "follow" in query:
            rows = self.follow(rows, query["follow"], problems)

        for field in self.envelope:
            col, blank_means = self.column(field)
            blank = sum(not r[col].strip() for r in rows)
            if blank and not blank_means:
                problems.append(f"{blank} fact(s) in the result have no {field}")

        field = returned
        values = [self.value(r, field) for r in rows]
        unusable = [v for v in values if not v or not self.readable(field, v)]
        if unusable:
            problems.append(f"{len(unusable)} fact(s) in the result have no usable {field} "
                            f"{cx.samples(unusable)}")
        if field in self.relations:
            orphans = [v for v in values if v not in unusable and self.missing(v)]
            if orphans:
                problems.append(f"{field} points to {cx.samples(orphans)}, which the data "
                                "does not have")
        return list(dict.fromkeys(values))

    def extends(self, name, ancestor):
        seen = set()
        while name in self.checks.model and name not in seen:
            seen.add(name)
            name = self.checks.model[name].get("extends")
            if name == ancestor:
                return True
        return False

    def column(self, field):
        col, blank_means = self.checks.column(self.mapping, self.table, field)
        if not col:
            raise NotRun(f"{self.table} has no column for {field}")
        return col, blank_means

    def value(self, row, field):
        text = row[self.column(field)[0]].strip()
        if text and field == "id":
            return self.checks.full_id(text, *self.checks.full_type(self.entity))
        if text and field in self.relations:
            return self.checks.full_reference(text, self.checks.targets(self.relations[field]))
        return text

    def readable(self, field, value):
        """Whether a cell holds what the model declares for the field. A row
        with any other value cannot be ruled in or out."""
        if field == "id":
            return self.checks.is_a(value, [self.checks.full_type(self.entity)])
        if field in self.relations:
            return self.checks.is_a(value, self.checks.targets(self.relations[field]))
        enum = self.attributes.get(field, {}).get("enum")
        return not enum or value in {cx.to_text(v) for v in enum}

    def missing(self, urn):
        """Whether the data lists this type of entity, but not this one."""
        known = self.checks.ids.get(validate.URN_RE.fullmatch(urn).groups()[:2])
        return known is not None and urn not in known

    def filter(self, rows, field, wanted, problems, notes):
        wanted = {cx.to_text(v) for v in (wanted if isinstance(wanted, list) else [wanted])}
        if field == "id" or field in self.relations:
            for urn in sorted(wanted):
                if not self.readable(field, urn):
                    problems.append(f"where {field}: {urn} is not a type {field} can hold")
                elif self.missing(urn):
                    problems.append(f"where {field}: {urn} does not exist in the data")
        values = [self.value(r, field) for r in rows]
        unreadable = [v for v in values if v and not self.readable(field, v)]
        if unreadable:
            problems.append(f"where {field}: {len(unreadable)} row(s) hold a value the model does "
                            f"not allow {cx.samples(unreadable)}, so they may be missing")
        if field in self.relations:
            raw, _ = self.checks.column(self.mapping, self.table, f"{field}_ref")
            unresolved = sum(not v and bool(raw and r[raw].strip()) for r, v in zip(rows, values))
            if unresolved:
                notes.append(f"where {field}: {unresolved} row(s) carry only unresolved text "
                             "and were left out")
        elif "" in values:
            notes.append(f"where {field}: {values.count('')} row(s) have no value and were left out")
        for v in sorted(wanted - set(values)):
            notes.append(f"where {field}: no row searched has {v!r}")
        return [r for r, v in zip(rows, values) if v in wanted]

    def follow(self, rows, relation, problems):
        """The one matching row, then each row the relation leads to."""
        if len(rows) != 1:
            raise NotRun(f"follow {relation} starts from exactly one fact, not {len(rows)}")
        raw, _ = self.checks.column(self.mapping, self.table, f"{relation}_ref")
        by_id = {self.value(r, "id"): r for r in self.checks.tables[self.table]}
        chain, seen = [], set()
        urn = self.value(rows[0], "id")
        while urn:
            if urn in seen:
                problems.append(f"follow {relation}: loops back to {urn}")
                break
            if urn not in by_id:
                problems.append(f"follow {relation}: {urn} does not exist in the data")
                break
            seen.add(urn)
            chain.append(by_id[urn])
            row, urn = by_id[urn], self.value(by_id[urn], relation)
            if not urn and raw and row[raw].strip():  # unknown, not the end
                problems.append(f"follow {relation}: the last fact found carries only "
                                f"unresolved text {row[raw]!r}, so the chain is incomplete")
        return chain


def accept(data_dir, ontology_dir, probes_path=None, core=None):
    """(probe results, findings about the data and the ontology)."""
    findings = []
    if core is None:
        with open(cx.CORE_PATH, encoding="utf-8") as f:
            core = json.load(f)
    errors = validate.validate(ontology_dir, core)
    doc = validate.load_json(probes_path or os.path.join(ontology_dir, "probes.json"), errors)
    if probes_path and not errors:
        def read(name):
            return validate.load_json(os.path.join(ontology_dir, name), errors)
        validate.check_probes(doc, read("manifest.json")["namespace"],
                              read("model.json").get("entities", {}), core, errors)
    if errors:
        return [], [cx.finding("invalid_ontology", "block",
                               f"no probe was run: {errors[:5]}", errors=errors)]
    tables, _ = cx.load_tables(data_dir, findings)
    checks = cx.DeclaredChecks(ontology_dir, core, tables, findings, defaultdict(set))
    runner = Runner(checks, checks.index_ids())
    return [runner.run(p) for p in doc["probes"]], findings


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("data_dir")
    parser.add_argument("--ontology", required=True,
                        help="ontology/ directory describing the tables")
    parser.add_argument("--probes", help="use this file instead of the ontology's probes.json")
    args = parser.parse_args(argv[1:])
    if not os.path.isdir(args.ontology):
        parser.error(f"not a directory: {args.ontology}")
    try:
        results, findings = accept(args.data_dir, args.ontology, args.probes)
    except OSError as e:
        parser.error(str(e))
    count = {s: sum(r["status"] == s for r in results) for s in ("pass", "fail", "not_run")}
    blocks = sum(f["severity"] == "block" for f in findings)
    accepted = not blocks and count["pass"] == len(results) > 0
    print(json.dumps({"accepted": accepted, "summary": {**count, "data_blocks": blocks},
                      "probes": results, "findings": findings}, indent=2, ensure_ascii=False))
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
