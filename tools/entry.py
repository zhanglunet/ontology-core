#!/usr/bin/env python3
"""Entry gate (gate 1): check the source material before anything is drafted.

Usage:
    python3 tools/entry.py <data-dir> --inventory <sources.json>

<data-dir> holds the exported tables (CSV, JSON, JSONL) and documents
(Markdown) that a draft will be based on. The inventory, kept outside that
directory, says what they are: see spec/entry.md.

Checks that the inventory and the directory list the same files, that every
file can be read in full, that each source has an origin and a registered
data_scope, that numbers have a unit and codes a meaning, and that documents
have an effective date. Whether the data itself is right is for gate 2.

Exit code 0 = no block findings, 1 = block findings present, 2 = usage/IO.
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date

import cross_examine as cx
import validate

INVENTORY_KEYS = {"data_scopes", "sources", "not_included", "aliases", "code_tables", "notes"}
SOURCE_KEYS = {"origin", "data_scope", "notes"}
TABLE_KEYS = SOURCE_KEYS | {"rows", "columns"}
DOCUMENT_KEYS = SOURCE_KEYS | {"effective_from"}
TABLE_EXTENSIONS = (".csv", ".json", ".jsonl")
# Wider than cross_examine.is_number: "3.5万" and "¥1,200" need a unit most of all.
NUMERIC_RE = re.compile(
    r"[+-]?\s*[¥￥$€£]?\s*[+-]?(\d[\d,，]*(\.\d*)?|\.\d+)([eE][+-]?\d+)?"
    r"\s*([%％‰]|[十百千万亿]*[元块]?|[A-Za-z]{1,3})")


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


class EntryCheck:
    def __init__(self, data_dir, inventory, core, today=None):
        self.data_dir, self.inventory, self.core = data_dir, inventory, core
        self.today = today or date.today()
        self.out = []
        self.scopes, self.code_tables = {}, {}

    def add(self, check, severity, detail, **kw):
        self.out.append(cx.finding(check, severity, detail, **kw))

    def run(self):
        """(findings, coverage)"""
        tables, docs = cx.load_tables(self.data_dir, self.out)
        sources = self.check_inventory()
        names = sorted(os.listdir(self.data_dir))
        hidden = [fn for fn in names if fn.startswith(".")]
        if hidden:
            self.add("hidden_file", "warn",
                     f"not read, because the name starts with a dot: {hidden}")
        files = [fn for fn in names if not fn.startswith(".")]
        for fn in files:
            if fn not in sources:
                self.add("unlisted_source", "block", f"{fn}: in the data but not in the inventory",
                         file=fn)
        coverage, effective = {}, {}
        for fn, spec in sources.items():
            if fn not in files:
                self.add("missing_source", "block",
                         f"{fn}: in the inventory but not in the data", file=fn)
            is_table = os.path.splitext(fn)[1].lower() in TABLE_EXTENSIONS
            self.check_source(fn, spec, TABLE_KEYS if is_table else DOCUMENT_KEYS)
            if is_table:
                stem = os.path.splitext(fn)[0]
                # Named by file when two files share a stem, see load_tables.
                rows = tables.get(fn, tables.get(stem)) if fn in files else None
                self.check_table(fn, spec, rows)
            else:
                effective[fn] = self.check_effective_date(fn, spec)
        for fn, text in docs.items():
            if not text.strip():
                self.add("empty_document", "block", f"{fn}: no text", file=fn)
        self.check_policies(docs, effective)

        unread = {f["file"] for f in self.out if f["check"] == "unread_file"}
        read = [fn for fn in files if fn not in unread]
        if not read:
            self.add("nothing_examined", "block", "no source could be read; this is not a pass")
        for fn in read:
            with open(os.path.join(self.data_dir, fn), "rb") as f:
                coverage[fn] = {"sha256": hashlib.sha256(f.read()).hexdigest()}
            if fn not in docs:
                coverage[fn]["rows"] = len(tables.get(fn, tables.get(os.path.splitext(fn)[0])))
        listed = set(files) | set(sources)
        return self.out, {"read": f"{len(read)}/{len(listed)}", "files": coverage}

    def check_inventory(self):
        """Checks the parts that do not depend on one file; returns the sources."""
        errors, doc = [], self.inventory
        unknown = sorted(set(doc) - INVENTORY_KEYS)
        if unknown:
            errors.append(f"unknown keys {unknown}")
        # Left out, nobody knows whether there are none or they were forgotten.
        for key in ("data_scopes", "sources", "aliases", "code_tables"):
            if key not in doc:
                errors.append(f"{key} is missing" + (
                    "; use {} if there is nothing to rename or translate"
                    if key in ("aliases", "code_tables") else ""))
        for key in ("data_scopes", "not_included"):
            texts = doc.get(key, {})
            if not isinstance(texts, dict) or not all(
                    is_text(k) and is_text(v) for k, v in texts.items()):
                errors.append(f"{key} must map each name to a non-empty text")
        if isinstance(doc.get("data_scopes"), dict):
            self.scopes = doc["data_scopes"]
        validate.check_aliases(doc.get("aliases", {}), None, set(self.core["entities"]), set(),
                               errors)
        self.code_tables = validate.section(doc, "code_tables", "inventory", errors)
        for name, table in self.code_tables.items():
            if not all(is_text(k) and is_text(v) for k, v in table.items()):
                errors.append(f"code table {name} needs a non-empty text for every code and value")
        sources = validate.section(doc, "sources", "inventory", errors)
        for e in errors:
            self.add("invalid_inventory", "block", e)
        left_out = doc.get("not_included")
        if left_out and isinstance(left_out, dict):
            self.add("not_included", "warn",
                     f"{len(left_out)} known source(s) are not part of this material: "
                     + "; ".join(f"{k} ({v})" for k, v in left_out.items()),
                     count=len(left_out))
        return sources

    def check_source(self, fn, spec, known_keys):
        unknown = sorted(set(spec) - known_keys)
        if unknown:
            self.add("invalid_inventory", "block", f"{fn} has unknown keys {unknown}", file=fn)
        if not is_text(spec.get("origin")):
            self.add("missing_origin", "block",
                     f"{fn}: origin must say which system or person it comes from", file=fn)
        scope = spec.get("data_scope")
        if not is_text(scope):
            self.add("missing_data_scope", "block", f"{fn}: no data_scope", file=fn)
        elif scope not in self.scopes:
            self.add("missing_data_scope", "block",
                     f"{fn}: data_scope {scope!r} is not registered in data_scopes", file=fn)

    def check_effective_date(self, fn, spec):
        """The date from which the document applies, or None."""
        value = spec.get("effective_from")
        fmt, dates = cx.parse_date(value) if isinstance(value, str) else (None, [])
        if fmt != "iso" or not dates:
            self.add("missing_effective_date", "block",
                     f"{fn}: effective_from must be a date such as 2026-01-31, not {value!r}; "
                     "without it a conflict between documents cannot be settled", file=fn)
            return None
        if dates[0] > self.today:
            self.add("not_yet_effective", "warn",
                     f"{fn}: applies only from {value}; its figures are not current yet", file=fn)
        return dates[0]

    def check_policies(self, docs, effective):
        """Whether the dates settle each conflict gate 2 will find."""
        conflicts = []
        cx.check_policy_conflicts(docs, conflicts)
        for conflict in conflicts:
            values = conflict["values"]
            if any(not effective.get(fn) for fns in values.values() for fn in fns):
                continue  # reported as missing_effective_date or unlisted_source
            dated = [(effective[fn], value) for value, fns in values.items() for fn in fns
                     if effective[fn] <= self.today]
            newest = max(dated, default=(None,))[0]
            current = sorted({value for day, value in dated if day == newest})
            if len(current) == 1:
                self.add("policy_by_date", "info",
                         f"{conflict['policy']}: {current[0]} is the current value, effective "
                         f"{newest}; other values {sorted(set(values) - set(current))}",
                         policy=conflict["policy"], value=current[0])
            else:
                self.add("policy_undecided", "warn",
                         f"{conflict['policy']}: the effective dates do not settle which of "
                         f"{current or sorted(values)} is current", policy=conflict["policy"])

    def check_table(self, fn, spec, rows):
        columns, errors = spec.get("columns", {}), []
        if not isinstance(columns, dict):
            errors.append(f"{fn}: columns must be an object")
        columns = validate.section({"columns": columns} if isinstance(columns, dict) else {},
                                   "columns", fn, errors)
        for col, col_spec in columns.items():
            self.check_declaration(f"{fn}.{col}", col_spec, errors)
        count = spec.get("rows")
        if "rows" in spec and (isinstance(count, bool) or not isinstance(count, int) or count < 0):
            errors.append(f"{fn}: rows must be a count")
            count = None
        for e in errors:
            self.add("invalid_inventory", "block", e, file=fn)
        if rows is None:  # reported as missing or unread
            return
        if "rows" not in spec:
            self.add("row_count_unverified", "warn",
                     f"{fn}: {len(rows)} row(s) read; without rows, the count at the source, "
                     "a truncated export goes unnoticed", file=fn)
        elif count is not None and count != len(rows):
            self.add("row_count_mismatch", "block",
                     f"{fn}: {len(rows)} row(s) read, the source has {count}", file=fn)
        if not rows:
            return
        absent = [c for c in columns if c not in rows[0]]
        if absent:
            self.add("missing_column", "block",
                     f"{fn}: declared but not in the file: {absent}", file=fn, columns=absent)
        undeclared, numeric_text = [], []
        for col in rows[0]:
            values = [r[col].strip() for r in rows if r[col].strip()]
            numeric = [v for v in values if NUMERIC_RE.fullmatch(v)]
            col_spec = columns.get(col, {})
            if col.lower() in cx.ENUM_COLS and values and not self.explains_codes(col_spec):
                self.add("undeclared_codes", "block",
                         f"{fn}.{col}: declare the enum or code_table that explains "
                         f"{cx.samples(values)}", file=fn, column=col)
            elif any(k in col_spec for k in ("type", "enum", "code_table")):
                if col_spec.get("type") == "string" and values and len(numeric) == len(values) \
                        and "enum" not in col_spec and "code_table" not in col_spec:
                    numeric_text.append(col)
                self.check_values(fn, col, col_spec, values)
            elif numeric:
                self.add("undeclared_number", "block",
                         f"{fn}.{col}: {len(numeric)}/{len(values)} value(s) look like numbers "
                         f"{cx.samples(numeric)}; declare type and unit, or type string if "
                         "they are not amounts", file=fn, column=col, count=len(numeric))
            else:
                undeclared.append(col)
        if undeclared:
            self.add("undeclared_column", "warn",
                     f"{fn}: nothing says what {undeclared} hold", file=fn, columns=undeclared)
        if numeric_text:
            self.add("number_as_text", "info",
                     f"{fn}: {numeric_text} hold only numbers but are declared as text, so no "
                     "unit is asked for", file=fn, columns=numeric_text)

    @staticmethod
    def explains_codes(spec):
        """Whether a declaration says what the values of a status-like column
        mean. Besides codes, "level" may hold a measurement."""
        return ("enum" in spec or "code_table" in spec or spec.get("type") == "boolean"
                or spec.get("unit", "none") != "none")

    def check_declaration(self, where, spec, errors):
        """The keys of a model.json attribute, plus code_table."""
        validate.check_attribute(where, {k: v for k, v in spec.items() if k != "code_table"},
                                 errors)
        if "code_table" not in spec:
            return
        name = spec["code_table"]
        if not isinstance(name, str) or name not in self.code_tables:
            errors.append(f"{where}: code table {name!r} is not in code_tables")
            return
        if isinstance(spec.get("enum"), list):
            enum = {cx.to_text(v) for v in spec["enum"]}
            stray = sorted({str(v) for v in self.code_tables[name].values()} - enum)
            if stray:
                errors.append(f"{where}: code table {name} leads to {stray}, which the enum "
                              "does not list")
            double = sorted(c for c, v in self.code_tables[name].items() if c in enum and c != v)
            if double:
                errors.append(f"{where}: {double} are values of the enum, but code table {name} "
                              "translates them to something else")

    def check_values(self, fn, col, spec, values):
        """Whether the declaration describes what the column holds."""
        where = {"file": fn, "column": col}
        kind, name = spec.get("type"), spec.get("code_table")
        codes = self.code_tables.get(name) if isinstance(name, str) else None
        if isinstance(spec.get("enum"), list) or codes is not None:
            enum = (spec["enum"] if isinstance(spec.get("enum"), list) else codes.values())
            current = {cx.to_text(v) for v in enum}
            unknown = [v for v in values if v not in current and v not in (codes or {})]
            if unknown:
                self.add("unexplained_code", "block",
                         f"{fn}.{col}: {len(unknown)} value(s) in neither the enum nor a code "
                         f"table {cx.samples(unknown)}", count=len(unknown), **where)
            legacy = [v for v in values if v not in current and v in (codes or {})]
            if legacy:
                self.add("legacy_code", "warn",
                         f"{fn}.{col}: {len(legacy)} value(s) must be translated with code table "
                         f"{name} before gate 2 {cx.samples(legacy)}", count=len(legacy), **where)
            values = [v for v in values if v in current]
        if not isinstance(kind, str):
            return  # none, or reported as invalid_inventory
        if kind in validate.DATE_TYPES:
            bad = [v for v in values if not cx.parse_date(v)[1]]
            if bad:
                self.add("unparseable_date", "warn",
                         f"{fn}.{col}: {len(bad)} value(s) not readable as a date "
                         f"{cx.samples(bad)}", count=len(bad), **where)
        elif kind in ("integer", "number", "boolean"):
            bad = [v for v in values if not cx.DeclaredChecks.has_type(v, kind)]
            if bad:
                self.add("invalid_value", "block",
                         f"{fn}.{col}: {len(bad)} value(s) are not {kind} {cx.samples(bad)}; "
                         "one column holds plain numbers in one unit",
                         count=len(bad), **where)


def check_entry(data_dir, inventory, today=None, core=None):
    """(findings, coverage) for an inventory given as a dict."""
    if core is None:
        with open(cx.CORE_PATH, encoding="utf-8") as f:
            core = json.load(f)
    return EntryCheck(data_dir, inventory, core, today).run()


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("data_dir")
    parser.add_argument("--inventory", required=True, help="sources.json describing the files")
    args = parser.parse_args(argv[1:])
    if not os.path.isdir(args.data_dir):
        parser.error(f"not a directory: {args.data_dir}")
    if os.path.realpath(os.path.dirname(os.path.abspath(args.inventory))) == os.path.realpath(
            args.data_dir):
        parser.error("keep the inventory outside the data directory; it is not a source")
    errors = []
    inventory = validate.load_json(args.inventory, errors)
    if errors:
        parser.error(errors[0])
    try:
        findings, coverage = check_entry(args.data_dir, inventory)
    except OSError as e:
        parser.error(str(e))
    count = {s: sum(f["severity"] == s for f in findings) for s in ("block", "warn", "info")}
    print(json.dumps({"findings": findings, "summary": count, "coverage": coverage},
                     indent=2, ensure_ascii=False))
    return 1 if count["block"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
