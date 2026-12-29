#!/usr/bin/env python3
"""Cross-examination gate (gate 2): deterministic checks over source data.

Usage:
    python3 tools/cross_examine.py <data-dir> [--ontology ontology-dir]
                                   [--load-json load.json]

Scans CSV/JSON/JSONL tables and Markdown docs in <data-dir> and reports
findings as JSON, plus which columns were covered by a check. Red line: silent errors are zero-tolerance — anything suspicious is
flagged (block/warn), never silently normalized, converted, or dropped.

Checks: duplicate entities (normalized name/code), reporting cycles,
numeric unit anomalies, negative and zero amounts, enum drift (mixed code systems), date format
mixing, ambiguous/unparseable dates and future dates, orphan references, link rates per relation,
orders after product discontinuation, policy-number conflicts across
documents, synonym drift, department rename candidates, partial loads,
unread files. With --ontology, tables named in mappings.json are also checked
against model.json: IDs, fact envelope, enums, declared types, units and
uniqueness, blank cells, the order of dates, references and link rates. Columns of such a table that no check
looked at are reported.

Finding nothing to check is a block finding, never a pass.

Exit code 0 = no block findings, 1 = block findings present, 2 = usage/IO.
"""
import argparse
import csv
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, datetime

import validate

CORE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core", "core.json")
NAME_COLS = ("cust_nm", "name", "prod_nm", "company_name", "product_name")
CODE_COLS = ("cust_code", "emp_no", "sku", "customer_id", "employee_id", "product_id")
REF_CODE_COLS = CODE_COLS + ("assignee_id", "sales_employee_id", "related_order_id",
                             "account_manager_id", "manager_id")
REF_SPECS = [  # (table hint, column, target kind)
    ("sales", "buyer", "customer"), ("support", "cust", "customer"),
    ("sales", "item", "product"), ("sales", "sales", "staff"),
    ("support", "assignee", "staff"), ("support", "ref_order", "order"),
    ("orders", "customer_id", "customer"), ("orders", "product_id", "product"),
    ("orders", "sales_employee_id", "staff"), ("tickets", "customer_id", "customer"),
    ("tickets", "assignee_id", "staff"), ("tickets", "related_order_id", "order"),
]
CODE_COL_KIND = {"cust_code": "customer", "customer_id": "customer",
                 "emp_no": "staff", "employee_id": "staff",
                 "sku": "product", "product_id": "product"}
KIND_TABLE_HINTS = {"customer": ("cust", "client"), "staff": ("staff", "emp"),
                    "product": ("prod", "sku", "item")}
FACT_ID_COLS = ("order_no", "order_id", "ticket_no", "ticket_id")
ORDER_ID_COLS = ("order_no", "order_id")
ORDER_ITEM_COLS = ("item", "product_id", "sku")
ORDER_DATE_COLS = ("dt", "order_date", "date", "created_date")
SYNONYM_GROUPS = [("零售", "商超"), ("支持部", "客户成功部")]


def norm_name(s):
    return re.sub(r"(有限公司|有限责任公司)$", "", (s or "").strip()).lower()


def norm_code(s):
    # Code variants (C030 / CUST-003 / C 012 / emp01 / E001) canonicalize to the
    # numeric part within an entity kind; prefix letters are not identity.
    m = re.match(r"^[A-Za-z]+[-_\s]*0*(\d+)$", (s or "").strip())
    return str(int(m.group(1))) if m else (s or "").strip().upper()


def to_text(value):
    """JSON cells as the text a CSV export would hold."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def read_rows(path, ext):
    """(rows, line numbers of malformed rows). Raises ValueError if the file
    is not a table."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        if ext == ".csv":
            rows, malformed = [], []
            reader = csv.DictReader(f)
            repeated = [c for c, n in Counter(reader.fieldnames or []).items() if n > 1]
            if repeated:  # DictReader would keep only the last of them
                raise ValueError(f"duplicate column {repeated}")
            for n, r in enumerate(reader, 1):
                if None in r or None in r.values():  # too many or too few cells
                    malformed.append(n)
                rows.append({k: v or "" for k, v in r.items() if k is not None})
            return rows, malformed
        if ext == ".jsonl":
            records = [json.loads(line, object_pairs_hook=validate.unique_keys)
                       for line in f if line.strip()]
        else:
            records = json.load(f, object_pairs_hook=validate.unique_keys)
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        raise ValueError("not a list of records")
    # Records may omit keys; checks look at the first row for the columns.
    cols = list(dict.fromkeys(k for r in records for k in r))
    return [{c: to_text(r.get(c)) for c in cols} for r in records], []


def table_names(names):
    """{file name: table name}. A table is named after its file without the
    extension, unless that would hide another: memory.csv next to memory.json,
    or memory.csv.json next to memory.csv."""
    stems = {fn: os.path.splitext(fn)[0] for fn in names
             if os.path.splitext(fn)[1].lower() in (".csv", ".json", ".jsonl")}
    count = Counter(stems.values())
    return {fn: stem if count[stem] == 1 and stem not in stems else fn
            for fn, stem in stems.items()}


def load_tables(data_dir, out):
    tables, docs = {}, {}
    names = [fn for fn in sorted(os.listdir(data_dir)) if not fn.startswith(".")]
    tnames = table_names(names)
    for fn in names:
        path = os.path.join(data_dir, fn)
        ext = os.path.splitext(fn)[1].lower()
        try:
            if ext in (".csv", ".json", ".jsonl") and os.path.isfile(path):
                rows, malformed = read_rows(path, ext)
                tname = tnames[fn]
                tables[tname] = rows
                if not rows:
                    out.append(finding("empty_table", "warn", f"{fn}: no rows", table=tname))
                if malformed:
                    out.append(finding(
                        "malformed_row", "block",
                        f"{fn}: {len(malformed)} row(s) with more or fewer cells than the "
                        f"header, rows {malformed[:5]}", table=tname, count=len(malformed)))
            elif ext == ".md" and os.path.isfile(path):
                with open(path, encoding="utf-8-sig") as f:
                    docs[fn] = f.read()
            else:
                raise ValueError("not a CSV, JSON, JSONL or Markdown file")
        except (OSError, ValueError, csv.Error) as e:
            out.append(finding("unread_file", "block",
                               f"{fn}: not read ({e}); read rate must be 100%", file=fn))
    return tables, docs


def finding(check, severity, detail, **kw):
    return {"check": check, "severity": severity, "detail": detail, **kw}


def first_col(cols, candidates):
    return next((c for c in candidates if c in cols), None)


def is_fact_table(tname, cols):
    """Orders/tickets reference entities; repeated or unknown codes in them
    say nothing about the entity tables."""
    return any(c in cols for c in FACT_ID_COLS) or any(
        hint in tname and col in cols for hint, col, _ in REF_SPECS)


def name_hints_kind(tname, kind):
    return any(h in tname.lower() for h in KIND_TABLE_HINTS[kind])


def own_code_col(tname, cols):
    """The code column identifying rows of a nameless entity table, or None."""
    own = [c for c in CODE_COLS if c in cols]
    if len(own) != 1 or is_fact_table(tname, cols):
        return None
    if name_hints_kind(tname, CODE_COL_KIND[own[0]]):
        return own[0]
    # Without a table-name hint, any other reference, or an identifier listed
    # first (payment_id, customer_id), means the code is a foreign key.
    ids = [c for c in cols if c in REF_CODE_COLS or c == "id"
           or c.endswith(("_id", "_no", "_code"))]
    refs = [c for c in cols if c in REF_CODE_COLS]
    return own[0] if len(refs) == 1 and ids[0] == own[0] else None


def check_duplicates(tables, out, covered):
    for tname, rows in tables.items():
        if not rows:
            continue
        # Fact tables legitimately repeat references; only entity tables
        # (a name column, or a code column of their own) can hold duplicates.
        if is_fact_table(tname, rows[0]):
            continue
        has_name = any(c in rows[0] for c in NAME_COLS)
        if not has_name and not own_code_col(tname, rows[0]):
            continue
        for col in NAME_COLS + CODE_COLS:
            if col not in rows[0]:
                continue
            covered[tname].add(col)
            norm = norm_name if col in NAME_COLS else norm_code
            groups = defaultdict(list)
            for i, r in enumerate(rows):
                if r.get(col):
                    groups[norm(r[col])].append(i)
            dups = {k: v for k, v in groups.items() if len(v) > 1}
            if dups:
                out.append(finding(
                    "duplicate_entity", "block",
                    f"{tname}.{col}: {sum(len(v) for v in dups.values())} rows "
                    f"collapse to {len(dups)} normalized keys; row count != entity count",
                    table=tname, column=col, groups=len(dups),
                    extra_rows=sum(len(v) - 1 for v in dups.values())))


def find_cycle(edges):
    """First cycle in {node: [node, ...]} as a node list, or None."""
    done = set()
    for start in edges:
        if start in done:
            continue
        path, on_path = [start], {start}
        stack = [iter(edges[start])]
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:
                stack.pop()
                node = path.pop()
                on_path.discard(node)
                done.add(node)
            elif nxt in on_path:
                return path[path.index(nxt):]
            elif nxt not in done:
                path.append(nxt)
                on_path.add(nxt)
                stack.append(iter(edges.get(nxt, ())))
    return None


def check_reporting_cycle(tables, out, covered):
    for tname, rows in tables.items():
        if not rows:
            continue
        cols = rows[0]
        mgr_col = first_col(cols, ("reports_to", "manager_id"))
        code_col = first_col(cols, ("emp_no", "employee_id"))
        name_col = first_col(cols, ("name",))
        if not mgr_col or (mgr_col == "manager_id" and not code_col):
            continue
        if not code_col and not name_col:
            out.append(finding(
                "reporting_cycle_unchecked", "warn",
                f"{tname}: has {mgr_col} but no employee code or name column; "
                "reporting cycles cannot be checked",
                table=tname, column=mgr_col))
            continue
        # Managers may be given by code or by name; one value can match
        # several rows when the staff table itself has duplicates.
        covered[tname].update(c for c in (mgr_col, code_col, name_col) if c)
        by_code, by_name = defaultdict(list), defaultdict(list)
        for i, r in enumerate(rows):
            if code_col and (r.get(code_col) or "").strip():
                by_code[norm_code(r[code_col])].append(i)
            if name_col and (r.get(name_col) or "").strip():
                by_name[r[name_col].strip()].append(i)
        edges = {}
        for i, r in enumerate(rows):
            mgr = (r.get(mgr_col) or "").strip()
            if mgr:
                named, coded = by_name.get(mgr, []), by_code.get(norm_code(mgr), [])
                edges[i] = (coded or named) if mgr_col == "manager_id" else (named or coded)
        cycle = find_cycle(edges)
        if cycle:
            labels = [((name_col and rows[i].get(name_col))
                       or rows[i].get(code_col) or "").strip()
                      for i in cycle + cycle[:1]]
            out.append(finding("reporting_cycle", "block",
                               f"{tname}: reporting cycle {' -> '.join(labels)}",
                               table=tname, cycle=labels))


def is_number(text, integer=False):
    pattern = (r"[+-]?\d+(\.0*)?" if integer
               else r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")
    return re.fullmatch(pattern, text) is not None


def columns_to_check(names, tname, declared=None, typed=()):
    """The built-in column names, except those the model describes itself, then
    the columns it declares for this check. typed: (table, column) pairs."""
    guessed = tuple(c for c in names if (tname, c) not in typed)
    return dict.fromkeys(guessed + tuple((declared or {}).get(tname, ())))


def report_amounts(tname, col, found, total, check, severity, meaning, out):
    """found: (row, value) pairs, the first record being row 1. A median says
    nothing about where to look, so the rows are named."""
    if found:
        rows = [n for n, _ in found]
        out.append(finding(
            check, severity,
            f"{tname}.{col}: {len(found)}/{total} values are {meaning}; "
            + ", ".join(f"row {n}: {v:.15g}" for n, v in found[:5])
            + (", ..." if len(found) > 5 else ""),
            table=tname, column=col, count=len(found), total=total, rows=rows[:5]))


def check_unit_anomaly(tables, out, covered, declared=None, typed=()):
    """declared: {table: columns whose unit the model declares}."""
    for tname, rows in tables.items():
        for col in columns_to_check(UNIT_COLS, tname, declared, typed):
            if not rows or col not in rows[0]:
                continue
            texts = [r[col].strip() for r in rows if r[col].strip()]
            numbers = [(n, float(r[col])) for n, r in enumerate(rows, 1)
                       if is_number(r[col].strip())]
            vals = [abs(v) for _, v in numbers]  # a refund has a size too
            is_declared = col in (declared or {}).get(tname, ())
            unreadable = [t for t in texts if not is_number(t)]
            if unreadable and not is_declared:  # a declared column blocks on these
                out.append(finding(
                    "unparseable_number", "warn",
                    f"{tname}.{col}: {len(unreadable)} value(s) not readable as a number "
                    f"{samples(unreadable)}; excluded from the unit check",
                    table=tname, column=col, count=len(unreadable)))
            report_amounts(tname, col, [(n, v) for n, v in numbers if v < 0], len(vals),
                           "negative_value", "warn", "negative (a refund, or a mistake)", out)
            if len(vals) < 10:
                if vals and is_declared:
                    out.append(finding(
                        "unit_unchecked", "warn",
                        f"{tname}.{col}: only {len(vals)} number(s), too few to tell whether "
                        "units are mixed", table=tname, column=col, count=len(vals)))
                continue
            covered[tname].add(col)
            med = statistics.median(vals)
            # Zero is zero in any unit.
            report_amounts(tname, col, [(n, v) for n, v in numbers if v == 0 < med], len(vals),
                           "zero_value", "warn", "zero", out)
            report_amounts(tname, col, [(n, v) for n, v in numbers if 0 < abs(v) < med / 100],
                           len(vals), "unit_anomaly", "block",
                           f">100x below median {med:g} (mixed units, e.g. 万元 vs 元, or "
                           "really that small); flagged, not converted", out)
            # Real amounts spread further upwards, so the bar is higher here.
            report_amounts(tname, col, [(n, v) for n, v in numbers if abs(v) > med * 1000 > 0],
                           len(vals), "unit_anomaly", "block",
                           f">1000x above median {med:g} (mixed units, e.g. 元 vs 万元, or "
                           "really that large); flagged, not converted", out)


def classify_enum(v):
    if re.fullmatch(r"\d+", v):
        return "numeric_code"
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", v):
        return "english_code"
    return "text"


def check_enum_drift(tables, out, covered, typed=()):
    for tname, rows in tables.items():
        for col in columns_to_check(ENUM_COLS, tname, typed=typed):
            if not rows or col not in rows[0]:
                continue
            kinds = defaultdict(set)
            for r in rows:
                v = (r.get(col) or "").strip()
                if v:
                    kinds[classify_enum(v)].add(v)
            if kinds:
                covered[tname].add(col)
            if len(kinds) > 1:
                out.append(finding(
                    "enum_drift", "warn",
                    f"{tname}.{col}: mixed code systems "
                    + ", ".join(f"{k}={sorted(v)[:6]}" for k, v in sorted(kinds.items())),
                    table=tname, column=col, systems=sorted(kinds)))


DATE_COLS = ("dt", "date", "created", "signed", "off_date", "order_date", "created_date",
             "signed_date", "hire_date", "created_at", "recorded_at", "updated_at")
UNIT_COLS = ("amt", "amount", "amount_cny", "price", "list_price_cny")
ENUM_COLS = ("status", "state", "prio", "priority", "lvl", "level")
DATE_PATTERNS = [
    ("iso", re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    ("iso_datetime", re.compile(r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?"
                                r"(Z|[+-]\d{2}:?\d{2})?$")),
    ("slash_ymd", re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")),
    ("slash_dmy_or_mdy", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")),
]


def parse_date(v):
    """(format, possible dates). Slash dates with the year last yield both the
    d/m/Y and m/d/Y readings when both are valid; the caller must not guess."""
    for name, pat in DATE_PATTERNS:
        if pat.match(v):
            if name == "iso_datetime":
                moment = parse_moment(v)
                return name, [moment.date()] if moment else []
            a, b, c = map(int, re.split(r"[-/]", v))
            readings = ([(c, b, a), (c, a, b)] if name == "slash_dmy_or_mdy"
                        else [(a, b, c)])
            dates = set()
            for y, m, d in readings:
                try:
                    dates.add(date(y, m, d))
                except ValueError:
                    pass
            return name, sorted(dates)
    return None, []


def parse_moment(v):
    """An ISO timestamp as a datetime, or None."""
    text = re.sub(r"Z$", "+00:00", v)
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    # Before Python 3.11 only 3 or 6 fractional digits were accepted.
    text = re.sub(r"\.(\d+)", lambda m: "." + m.group(1)[:6].ljust(6, "0"), text)
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def read_date(v):
    """parse_date, with a time of day read as the local date it falls on."""
    fmt, parsed = parse_date(v)
    if fmt == "iso_datetime":
        fmt = "iso"  # a time of day does not make the date ambiguous
        moment = parse_moment(v)
        if moment and moment.tzinfo:  # "today" is local time
            parsed = [moment.astimezone().date()]
    return fmt, parsed


def check_dates(tables, out, covered, today=None, extra_cols=None, future_ok=(), typed=()):
    """future_ok: (table, column) pairs declared to hold planned dates."""
    today = today or date.today()
    for tname, rows in tables.items():
        for col in columns_to_check(DATE_COLS, tname, extra_cols, typed):
            if not rows or col not in rows[0]:
                continue
            formats, future = defaultdict(int), []
            ambiguous, unparseable = [], []
            for r in rows:
                v = (r.get(col) or "").strip()
                if not v:
                    continue
                covered[tname].add(col)
                fmt, parsed = read_date(v)
                if fmt:
                    formats[fmt] += 1
                if not parsed:
                    unparseable.append(v)
                elif parsed[0] > today:  # future under every reading
                    future.append(v)
                elif len(parsed) > 1:
                    ambiguous.append(v)
            if len(formats) > 1:
                out.append(finding(
                    "date_format_mixing", "warn",
                    f"{tname}.{col}: {len(formats)} date formats {dict(formats)}; "
                    "ambiguous d/m/Y vs m/d/Y must be declared, not guessed",
                    table=tname, column=col, formats=dict(formats)))
            if ambiguous:
                out.append(finding(
                    "ambiguous_date", "warn",
                    f"{tname}.{col}: {len(ambiguous)} date(s) valid as both d/m/Y "
                    f"and m/d/Y {ambiguous[:5]}; declare the convention",
                    table=tname, column=col, count=len(ambiguous)))
            if unparseable:
                out.append(finding(
                    "unparseable_date", "warn",
                    f"{tname}.{col}: {len(unparseable)} value(s) not readable as a "
                    f"date {unparseable[:5]}; excluded from date checks",
                    table=tname, column=col, count=len(unparseable)))
            if future and (tname, col) not in future_ok:
                out.append(finding(
                    "future_date", "block",
                    f"{tname}.{col}: {len(future)} future date(s) {future[:5]}",
                    table=tname, column=col, count=len(future)))


def entity_keys(tables):
    keys = {"customer": set(), "staff": set(), "product": set(), "order": set()}
    kinds = [("customer", ("cust_code", "customer_id"), ("cust_nm", "company_name")),
             ("staff", ("emp_no", "employee_id"), ("name",)),
             ("product", ("sku", "product_id"), ("prod_nm", "product_name"))]
    for kind, code_cols, name_cols in kinds:
        named, code_only = [], []
        for tname, rows in tables.items():
            if not rows or is_fact_table(tname, rows[0]):
                continue
            has_code = first_col(rows[0], code_cols)
            if first_col(rows[0], name_cols) and (has_code or kind == "customer"):
                named.append(rows)
            elif own_code_col(tname, rows[0]) in code_cols and name_hints_kind(tname, kind):
                code_only.append(rows)
        # A nameless table may be a list of references, so it only defines
        # entities when no named table does; otherwise it could hide orphans.
        for rows in named or code_only:
            for r in rows:
                for c in name_cols:
                    if norm_name(r.get(c)):
                        keys[kind].add(norm_name(r[c]))
                for c in code_cols:
                    if (r.get(c) or "").strip():
                        keys[kind].add(norm_code(r[c]))
    for rows in tables.values():
        for c in ORDER_ID_COLS:
            if rows and c in rows[0]:
                keys["order"].update(r[c].strip() for r in rows if r.get(c))
    return keys


def ref_matches(value, kind, keys):
    if kind == "order":
        return value.strip() in keys[kind]
    return norm_name(value) in keys[kind] or norm_code(value) in keys[kind]


def check_refs(tables, out, covered, declared=()):
    keys = entity_keys(tables)
    for hint, col, kind in REF_SPECS:
        for tname, rows in tables.items():
            if hint not in tname or not rows or col not in rows[0] or (tname, col) in declared:
                continue
            should = [r for r in rows if (r.get(col) or "").strip()]
            if should:
                covered[tname].add(col)
                if kind == "order":
                    for target, target_rows in tables.items():
                        covered[target].update(
                            c for c in ORDER_ID_COLS if target_rows and c in target_rows[0])
            orphans = [r[col] for r in should if not ref_matches(r[col], kind, keys)]
            linked = len(should) - len(orphans)
            rate = linked / len(should) if should else 1.0
            verdict = "block" if rate < 0.5 else "warn" if rate < 0.8 else "pass"
            out.append(finding(
                "link_rate", verdict if verdict != "pass" else "info",
                f"{tname}.{col} -> {kind}: linked {linked}/{len(should)} "
                f"({rate:.1%}) by value matching (no foreign-key column)",
                table=tname, column=col, target=kind,
                linked=linked, should=len(should), rate=round(rate, 3)))
            if orphans:
                out.append(finding(
                    "orphan_reference", "block",
                    f"{tname}.{col}: {len(orphans)} orphan reference(s) "
                    f"{sorted(set(orphans))[:6]}; flagged, no entity fabricated",
                    table=tname, column=col, count=len(orphans)))


def check_discontinued(tables, out, covered):
    skus, off_dates, names = {}, defaultdict(list), defaultdict(list)
    for rows in tables.values():
        code_col = first_col(rows[0], ("sku", "product_id")) if rows else None
        if not code_col or "off_date" not in rows[0]:
            continue
        for r in rows:
            if not (r.get(code_col) or "").strip():
                continue
            code = norm_code(r[code_col])
            skus.setdefault(code, r[code_col])
            raw = (r.get("off_date") or "").strip()
            if raw:  # an unreadable date could be any date
                off_dates[code] += parse_date(raw)[1] or [date.min, date.max]
            # Orders may name the product instead of giving its code.
            for c in ("prod_nm", "product_name"):
                if norm_name(r.get(c)):
                    names[norm_name(r[c])].append(code)
    violations, unverified = [], []
    for tname, rows in tables.items():
        if not rows:
            continue
        id_col = first_col(rows[0], ORDER_ID_COLS)
        item_col = first_col(rows[0], ORDER_ITEM_COLS)
        date_col = first_col(rows[0], ORDER_DATE_COLS)
        if not (id_col and item_col and date_col):
            continue
        for r in rows:
            coded = [c for c in [norm_code(r.get(item_col))] if c in skus]
            named = names.get(norm_name(r.get(item_col)), [])
            # Only a free-form item column leaves code vs name open: a name can
            # look like another product's code, so keep every reading.
            matches = coded + named if item_col == "item" else coded or named
            _, ordered = parse_date((r.get(date_col) or "").strip())
            if not matches or not ordered:
                continue
            covered[tname].update((item_col, date_col))
            matches = list(dict.fromkeys(matches))
            sku = "/".join(skus[c] for c in matches)
            # A product without an off date is still on sale.
            offs = [d for c in matches for d in off_dates.get(c) or [date.max]]
            if ordered[0] > max(offs):  # a violation under every reading
                violations.append((r[id_col], sku, r[date_col]))
            elif ordered[-1] > min(offs):
                unverified.append((r[id_col], sku, r[date_col]))
    if violations:
        out.append(finding(
            "discontinued_violation", "block",
            f"{len(violations)} order(s) after product discontinuation: {violations[:5]}",
            count=len(violations)))
    if unverified:
        out.append(finding(
            "discontinued_unverified", "warn",
            f"{len(unverified)} order(s) may be after product discontinuation, "
            f"depending on the date format or product meant: {unverified[:5]}",
            count=len(unverified)))


POLICY_PATTERNS = [
    ("response_hours", re.compile(r"(?:响应[^。\n]{0,15}?(\d+(?:\.\d+)?)\s*小时|(\d+(?:\.\d+)?)\s*小时内响应)")),
    ("refund_limit_wan", re.compile(r"退款[^。\n]{0,20}?(\d+(?:\.\d+)?)\s*万")),
]


def check_policy_conflicts(docs, out):
    for name, pat in POLICY_PATTERNS:
        by_scope = {}
        for fn, text in docs.items():
            for m in pat.finditer(text):
                val = m.group(m.lastindex)
                # Scope by the nearest tier (A级/B级/C级) before the value, even
                # inside the match (响应时限：A级客户4小时); different tiers are
                # different policies, not a conflict.
                before = text[max(0, m.start() - 60):m.start(m.lastindex)]
                clause = re.split(r"[。；;\n]", before)[-1]
                tiers = re.findall(r"([A-C])\s*级", clause)
                scope = tiers[-1] if tiers else ""
                by_scope.setdefault(scope, {}).setdefault(val, []).append(fn)
        for scope, values in by_scope.items():
            if len(values) > 1:
                label = f"{name}[{scope}]" if scope else name
                out.append(finding(
                    "policy_conflict", "block",
                    f"{label}: conflicting values across documents "
                    + "; ".join(f"{v} in {sorted(set(f))}" for v, f in sorted(values.items()))
                    + "; adjudicate by effective date, keep history",
                    policy=label, values={k: sorted(set(v)) for k, v in values.items()}))


def check_synonyms(tables, docs, out):
    all_text = "\n".join(docs.values())
    cell_values = set()
    for rows in tables.values():
        for r in rows:
            cell_values.update((v or "").strip() for v in r.values())
    for group in SYNONYM_GROUPS:
        present = [g for g in group if g in cell_values]
        if len(present) > 1:
            in_docs = [g for g in group if g in all_text]
            out.append(finding(
                "synonym_or_rename", "warn",
                f"coexisting variants {present} in data"
                + (f"; documents mention {in_docs} (rename/migration candidate)"
                   if in_docs else "; normalize to one entity/enum"),
                variants=present))
    old_names = sorted({v for v in cell_values if "旧款" in v or "旧名" in v})
    if old_names:
        out.append(finding("synonym_or_rename", "warn",
                           f"legacy product names present: {old_names[:5]}",
                           variants=old_names[:5]))


def read_load_record(path):
    """The platform's load record. Raises ValueError if it is not one."""
    with open(path, encoding="utf-8-sig") as f:
        load = json.load(f, object_pairs_hook=validate.unique_keys)
    if not isinstance(load, dict):
        raise ValueError("not an object")
    jobs = load.get("jobs", [])
    if not isinstance(jobs, list) or not all(isinstance(j, dict) for j in jobs):
        raise ValueError("jobs is not a list of objects")
    return load


def check_load(load_path, out):
    """Only a record that says "succeeded", with no job saying otherwise, passes."""
    if load_path is None:
        return
    try:
        load = read_load_record(load_path)
    except ValueError as e:
        out.append(finding("invalid_load_record", "block",
                           f"load record not understood ({e}); it does not show that "
                           "the load succeeded"))
        return
    status = load.get("status")
    errors, unread, failed = [], [], False
    for n, job in enumerate(load.get("jobs", []), 1):
        error = to_text(job["error"]) if job.get("error") else ""
        if error:
            errors.append(error)
        if "weren't read" in error or "not read" in error:
            unread.append(error)
        elif error:
            failed = True
        if job.get("status", "succeeded") != "succeeded":
            failed = True
            if not error:
                errors.append(f"job {n} has status {job['status']!r}")
    if status != "succeeded":
        out.append(finding(
            "partial_load", "block",
            f"load status={status!r} must not report success; errors: {errors}",
            status=status))
    elif failed:
        out.append(finding(
            "partial_load", "block",
            f"load status={status!r} but not every job succeeded; errors: {errors}",
            status=status))
    for err in unread:
        out.append(finding(
            "document_read_rate", "block",
            f"documents not fully read: {err}; read rate must be 100%",
            error=err))


def field_column(mapping, field):
    """(source column, declared meaning of a blank) for an ontology field."""
    column = mapping.get("fields", {}).get(field, field)
    if isinstance(column, dict):
        return column["column"], column.get("blank_means")
    return column, None


def samples(values):
    return sorted(set(values))[:5]


class DeclaredChecks:
    """Checks tables against the ontology/ directory that describes them."""

    def __init__(self, ontology_dir, core, tables, out, covered):
        def read(name):
            return validate.load_json(os.path.join(ontology_dir, name), [])
        self.core, self.tables, self.out = core, tables, out
        self.namespace = read("manifest.json")["namespace"]
        self.model = read("model.json").get("entities", {})
        self.mappings = read("mappings.json").get("mappings", {})
        self.covered = covered
        self.date_cols = defaultdict(list)
        self.future_ok = set()
        self.typed = set()  # (table, column) pairs the built-in guesses must leave alone
        self.unit_cols = defaultdict(list)
        self.free_text = set()  # (table, column) pairs declared to need no check
        self.present = []
        self.ids = {}
        self.relations = set()  # (table, column) pairs check_refs must not guess about

    def add(self, check, severity, detail, **kw):
        self.out.append(finding(check, severity, detail, **kw))

    def full_type(self, name):
        """(namespace, type) of a type reference in the model or mappings."""
        return ("core", name[5:]) if name.startswith("core:") else (self.namespace, name)

    def full_id(self, value, ns, etype):
        value = value.strip()
        return value if value.startswith("urn:") else f"urn:onto:{ns}:{etype}:{value}"

    @staticmethod
    def is_a(urn, targets):
        """Whether urn is a stable ID of one of the (namespace, type) targets;
        no targets means any type."""
        m = validate.URN_RE.fullmatch(urn)
        return bool(m) and (not targets or any(
            m.group(2) == etype and ns in ("core", m.group(1)) for ns, etype in targets))

    def reference_fits(self, urn, targets):
        """Whether a relation to targets may hold urn: True, False, or None if
        only the repository that owns the type can tell what it extends."""
        if self.is_a(urn, targets):
            return True
        m = validate.URN_RE.fullmatch(urn)
        if not m:
            return False
        ns, etype = m.group(1), m.group(2)
        if ns == self.namespace:
            return any(self.full_type(t) in targets
                       for t in validate.ancestry(etype, self.model))
        if ns != "core" and etype not in self.core["entities"] and any(
                target_ns == "core" for target_ns, _ in targets):
            return None
        return False

    def targets(self, target):
        """(namespace, type) pairs a relation may point to; empty means any."""
        return [self.full_type(t) for t in (target if isinstance(target, list) else [target])
                if t != "*"]

    def full_reference(self, value, targets):
        """A bare local ID is only clear within this repository's own types."""
        if len(targets) == 1 and targets[0][0] != "core":
            return self.full_id(value, *targets[0])
        return value

    def index_ids(self):
        """Checks and collects the IDs of every mapped table; returns the
        (name, mapping, table) of those that have rows."""
        present = []
        for name, mapping in self.mappings.items():
            table = mapping.get("table")
            if table not in self.tables:
                self.add("entity_unchecked", "warn",
                         f"{name}: " + (f"table {table!r} is not in the data" if table else
                                        "mappings.json names no table") + "; not checked",
                         entity=name)
            elif self.tables[table]:
                present.append((name, mapping, table))
            else:  # an empty list is still a list: every reference to it is an orphan
                self.ids.setdefault(self.full_type(name), set())
        if not present:
            self.add("nothing_examined", "block",
                     "no table described in mappings.json has rows in the data, so nothing "
                     "was checked against the ontology; this is not a pass")
        for name, mapping, table in present:
            self.check_ids(name, mapping, table)
        return present

    def run(self):
        self.present = self.index_ids()
        for name, mapping, table in self.present:
            self.check_entity(name, mapping, table)

    def report_uncovered(self):
        """Run last: the columns of mapped tables that no check looked at."""
        for table in dict.fromkeys(table for _, _, table in self.present):
            cols = [c for c in self.tables[table][0] if c not in self.covered[table]
                    and (table, c) not in self.free_text]
            if cols:
                self.add("column_unchecked", "warn",
                         f"{table}: no check applied to {cols}; declare a type, enum or unique "
                         "in model.json, or type string if any text is fine",
                         table=table, columns=cols)

    def column(self, mapping, table, field, covers=True):
        """(column or None if the table lacks it, meaning of a blank).
        covers: whether the caller checks what the column holds."""
        column, blank_means = field_column(mapping, field)
        if column not in self.tables[table][0]:
            return None, blank_means
        if covers:
            self.covered[table].add(column)
        return column, blank_means

    def check_ids(self, name, mapping, table):
        ns, etype = self.full_type(name)
        rows = self.tables[table]
        col, _ = self.column(mapping, table, "id")
        if not col:
            self.add("missing_id", "block", f"{table}: no ID column for {name}",
                     table=table, entity=name)
            return
        values = [self.full_id(r[col], ns, etype) for r in rows if r[col].strip()]
        blank = [n for n, r in enumerate(rows, 1) if not r[col].strip()]
        if blank:
            self.add("missing_id", "block",
                     f"{table}.{col}: {len(blank)} row(s) without an ID, rows {blank[:5]}",
                     table=table, column=col, count=len(blank), rows=blank[:5])
        # Core types may carry the namespace of the repository that owns the fact.
        invalid = [v for v in values if not self.is_a(v, [(ns, etype)])]
        if invalid:
            self.add("invalid_id", "block",
                     f"{table}.{col}: {len(invalid)} value(s) are not a stable ID of {name} "
                     f"{samples(invalid)}", table=table, column=col, count=len(invalid))
        repeated = [v for v, n in Counter(values).items() if n > 1]
        if repeated:
            self.add("duplicate_id", "block",
                     f"{table}.{col}: {len(repeated)} ID(s) used more than once "
                     f"{samples(repeated)}", table=table, column=col, count=len(repeated))
        self.ids.setdefault((ns, etype), set())
        for v in set(values) - set(invalid):
            self.ids.setdefault(validate.URN_RE.fullmatch(v).groups()[:2], set()).add(v)

    def check_entity(self, name, mapping, table):
        attributes, relations = validate.full_model(name, self.model, self.core["entities"])
        rows = self.tables[table]
        unchecked = []

        for field in self.core["fact_envelope"]["required"]:
            col, blank_means = self.column(mapping, table, field)
            if not col:
                self.add("missing_envelope", "block",
                         f"{table}: no column for {field}; every fact needs it "
                         "(name the source column in mappings.json fields)",
                         table=table, field=field)
                continue
            if field == "recorded_at":
                self.date_cols[table].append(col)
            blank = sum(not r[col].strip() for r in rows)
            if blank:
                self.add("missing_envelope", "info" if blank_means else "block",
                         f"{table}.{col}: {blank}/{len(rows)} row(s) without {field}"
                         + (f"; declared to mean {blank_means!r}" if blank_means else ""),
                         table=table, column=col, field=field, count=blank)

        for attr, spec in attributes.items():
            col, _ = self.column(mapping, table, attr, covers=False)
            if not col:
                unchecked.append(attr)
                continue
            self.check_attribute(table, col, spec)
            if "enum" in spec:
                self.covered[table].add(col)
                allowed = {to_text(v) for v in spec["enum"]}
                bad = [r[col] for r in rows if r[col].strip() and r[col].strip() not in allowed]
                if bad:
                    self.add("undeclared_value", "block",
                             f"{table}.{col}: {len(bad)} value(s) outside the declared enum "
                             f"{samples(bad)}", table=table, column=col, count=len(bad))

        for attr, spec in attributes.items():
            if "not_before" in spec:
                self.check_order(table, self.column(mapping, table, spec["not_before"])[0],
                                 self.column(mapping, table, attr)[0])

        for rel, target in relations.items():
            col, _ = self.column(mapping, table, rel)
            raw, _ = self.column(mapping, table, f"{rel}_ref")
            if col or raw:
                self.check_relation(table, rel, col, raw, target)
            if not col:
                unchecked.append(rel)
        if unchecked:
            self.add("field_unchecked", "warn",
                     f"{table}: {name} declares {unchecked} but the data has no such "
                     "column; not checked", table=table, fields=unchecked)

    def check_attribute(self, table, col, spec):
        """The declared type, unit and uniqueness of a column."""
        kind = spec.get("type")
        if kind or "enum" in spec:
            self.typed.add((table, col))
        values = [r[col].strip() for r in self.tables[table] if r[col].strip()]
        blank = [n for n, r in enumerate(self.tables[table], 1) if not r[col].strip()]
        if blank and (kind or "enum" in spec) and kind != "string":
            # Whether a blank is right only the source can say. A sum leaves a
            # blank amount out without a word, so that one is a warning.
            self.add("missing_value", "warn" if spec.get("unit", "none") != "none" else "info",
                     f"{table}.{col}: {len(blank)} blank cell(s), rows {blank[:5]}",
                     table=table, column=col, count=len(blank), rows=blank[:5])
        if kind == "string":
            self.free_text.add((table, col))
        elif kind in validate.DATE_TYPES:  # check_dates reads the values
            self.covered[table].add(col)
            self.date_cols[table].append(col)
            if spec.get("future"):
                self.future_ok.add((table, col))
        elif kind:
            self.covered[table].add(col)
            bad = [v for v in values if not self.has_type(v, kind)]
            if bad:
                self.add("invalid_value", "block",
                         f"{table}.{col}: {len(bad)} value(s) are not {kind} {samples(bad)}",
                         table=table, column=col, count=len(bad))
            if spec.get("unit", "none") != "none":
                self.unit_cols[table].append(col)
        if spec.get("unique"):
            self.covered[table].add(col)
            repeated = [v for v, n in Counter(values).items() if n > 1]
            if repeated:
                self.add("duplicate_value", "block",
                         f"{table}.{col}: {len(repeated)} value(s) declared unique are used "
                         f"more than once {samples(repeated)}",
                         table=table, column=col, count=len(repeated))

    def check_order(self, table, first, second):
        """No row may have its second date before its first. Dates that can be
        read two ways count only if they are wrong either way."""
        if not first or not second:
            return  # reported as field_unchecked
        wrong = []
        for n, r in enumerate(self.tables[table], 1):
            _, start = read_date(r[first].strip())
            _, end = read_date(r[second].strip())
            if start and end and end[-1] < start[0]:
                wrong.append((n, r[first].strip(), r[second].strip()))
        if wrong:
            self.add("date_order", "block",
                     f"{table}.{second}: {len(wrong)} date(s) before {first}; "
                     + ", ".join(f"row {n}: {b} < {a}" for n, a, b in wrong[:5])
                     + (", ..." if len(wrong) > 5 else ""),
                     table=table, column=second, count=len(wrong),
                     rows=[n for n, _, _ in wrong[:5]])

    @staticmethod
    def has_type(value, kind):
        if kind == "boolean":
            return value.lower() in ("true", "false")
        return is_number(value, integer=kind == "integer")

    def check_relation(self, table, rel, col, raw, target):
        rows = self.tables[table]
        self.relations.update((table, c) for c in (col, raw) if c)
        targets = self.targets(target)
        linked, invalid, orphans, unverified, unresolved = 0, [], [], 0, []
        for r in rows:
            value = r[col].strip() if col else ""
            if not value:
                if raw and r[raw].strip():
                    unresolved.append(r[raw].strip())
                continue
            value = self.full_reference(value, targets)
            fits = self.reference_fits(value, targets)
            if fits is False:
                invalid.append(value)
                continue
            known = self.ids.get(validate.URN_RE.fullmatch(value).groups()[:2])
            if known is None:
                unverified += 1
            elif value in known:
                linked += 1
            else:
                orphans.append(value)
        should = linked + len(invalid) + len(orphans) + unverified + len(unresolved)
        blank = len(rows) - should
        where = {"table": table, "column": col or raw}
        if invalid:
            self.add("invalid_reference", "block",
                     f"{table}.{col}: {len(invalid)} value(s) are not a stable ID of "
                     f"{target} {samples(invalid)}", count=len(invalid), **where)
        if orphans:
            self.add("orphan_reference", "block",
                     f"{table}.{col}: {len(orphans)} reference(s) to unknown {target} "
                     f"{samples(orphans)}; flagged, no entity fabricated",
                     count=len(orphans), **where)
        if unverified:
            self.add("unverified_reference", "warn",
                     f"{table}.{col}: {unverified} reference(s) to {target} are well formed, "
                     "but the data has no list to check them against; not counted as linked",
                     count=unverified, **where)
        if unresolved:
            self.add("unresolved_reference", "warn",
                     f"{table}.{raw}: {len(unresolved)} reference(s) kept as raw text "
                     f"{samples(unresolved)}", count=len(unresolved), table=table, column=raw)
        # Unverified references may or may not link, so there is no single rate;
        # the verdict uses the best case and unverified_reference warns.
        best = (linked + unverified) / should if should else 1.0
        rate = round(linked / should, 3) if should and not unverified else None
        severity = "info" if best >= 0.8 else "warn" if best >= 0.5 else "block"
        self.add("link_rate", severity,
                 f"{table}.{col or raw} -> {target}: linked {linked}/{should}"
                 + (f" ({unverified} unverified, at best {best:.1%})" if unverified else "")
                 + f"; {blank}/{len(rows)} row(s) carry no reference",
                 linked=linked, should=should, unverified=unverified, blank=blank,
                 rate=rate, **where)


def examine(data_dir, load_path=None, today=None, ontology_dir=None, core=None):
    """(findings, coverage): coverage lists the columns no check looked at."""
    out = []
    tables, docs = load_tables(data_dir, out)
    declared, covered = None, defaultdict(set)
    if ontology_dir:
        if core is None:
            with open(CORE_PATH, encoding="utf-8") as f:
                core = json.load(f)
        errors = validate.validate(ontology_dir, core)
        if errors:
            out.append(finding("invalid_ontology", "block",
                               f"{ontology_dir} fails validate.py, so the data was not "
                               f"checked against it: {errors[:5]}", errors=errors))
        else:
            declared = DeclaredChecks(ontology_dir, core, tables, out, covered)
            declared.run()
    check_duplicates(tables, out, covered)
    check_reporting_cycle(tables, out, covered)
    typed = declared.typed if declared else ()
    check_unit_anomaly(tables, out, covered, declared.unit_cols if declared else None, typed)
    check_enum_drift(tables, out, covered, typed)
    check_dates(tables, out, covered, today=today,
                extra_cols=declared.date_cols if declared else None,
                future_ok=declared.future_ok if declared else (), typed=typed)
    check_refs(tables, out, covered, declared.relations if declared else ())
    check_discontinued(tables, out, covered)
    check_policy_conflicts(docs, out)
    check_synonyms(tables, docs, out)
    check_load(load_path, out)
    if declared:
        declared.report_uncovered()

    coverage = {"tables": {}, "documents": len(docs), "unchecked_documents": [
        fn for fn, text in docs.items()
        if not any(pat.search(text) for _, pat in POLICY_PATTERNS)]}
    for tname, rows in tables.items():
        cols = list(rows[0]) if rows else []
        checked = [c for c in cols if c in covered[tname]]
        coverage["tables"][tname] = {
            "rows": len(rows), "checked_columns": checked,
            "unchecked_columns": [c for c in cols if c not in checked]}
        if rows and not checked:
            out.append(finding("table_unchecked", "warn",
                               f"{tname}: no check applied to any column; describe the "
                               "table in an ontology/ directory and pass --ontology",
                               table=tname))
    has_policy = len(coverage["unchecked_documents"]) < len(docs)
    if not has_policy and not any(t["checked_columns"] for t in coverage["tables"].values()):
        out.append(finding("nothing_examined", "block",
                           f"{len(tables)} table(s) and {len(docs)} document(s) read, but "
                           "nothing in them could be checked; this is not a pass"))
    return out, coverage


def cross_examine(data_dir, load_path=None, today=None, ontology_dir=None):
    return examine(data_dir, load_path, today, ontology_dir)[0]


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("data_dir")
    parser.add_argument("--ontology", help="ontology/ directory describing the tables")
    parser.add_argument("--load-json", help="load record from the platform")
    args = parser.parse_args(argv[1:])
    if args.ontology and not os.path.isdir(args.ontology):
        parser.error(f"not a directory: {args.ontology}")
    try:
        findings, coverage = examine(args.data_dir, args.load_json, ontology_dir=args.ontology)
    except (OSError, json.JSONDecodeError) as e:
        parser.error(str(e))
    blocks = [f for f in findings if f["severity"] == "block"]
    print(json.dumps({"findings": findings,
                      "summary": {"block": len(blocks),
                                  "warn": sum(1 for f in findings if f["severity"] == "warn"),
                                  "info": sum(1 for f in findings if f["severity"] == "info")},
                      "coverage": coverage},
                     indent=2, ensure_ascii=False))
    return 1 if blocks else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
