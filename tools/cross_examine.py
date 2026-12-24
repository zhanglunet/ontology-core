#!/usr/bin/env python3
"""Cross-examination gate (gate 2): deterministic checks over source data.

Usage:
    python3 tools/cross_examine.py <data-dir> [--load-json load.json]

Scans CSV tables and Markdown docs in <data-dir> and reports findings as
JSON. Red line: silent errors are zero-tolerance — anything suspicious is
flagged (block/warn), never silently normalized, converted, or dropped.

Checks: duplicate entities (normalized name/code), reporting cycles,
numeric unit anomalies, enum drift (mixed code systems), date format
mixing and future dates, orphan references, link rates per relation,
orders after product discontinuation, policy-number conflicts across
documents, synonym drift, department rename candidates, partial loads.

Exit code 0 = no block findings, 1 = block findings present, 2 = usage/IO.
"""
import csv
import json
import os
import re
import statistics
import sys
from collections import defaultdict
from datetime import date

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
SYNONYM_GROUPS = [("零售", "商超"), ("支持部", "客户成功部")]


def norm_name(s):
    return re.sub(r"(有限公司|有限责任公司)$", "", (s or "").strip()).lower()


def norm_code(s):
    # Code variants (C030 / CUST-003 / emp01 / E001) canonicalize to the
    # numeric part within an entity kind; prefix letters are not identity.
    m = re.match(r"^[A-Za-z]+[-_]?0*(\d+)$", (s or "").strip())
    return str(int(m.group(1))) if m else (s or "").strip().upper()


def load_tables(data_dir):
    tables = {}
    for fn in sorted(os.listdir(data_dir)):
        if fn.endswith(".csv"):
            with open(os.path.join(data_dir, fn), encoding="utf-8") as f:
                tables[fn[:-4]] = list(csv.DictReader(f))
    docs = {}
    for fn in sorted(os.listdir(data_dir)):
        if fn.endswith(".md"):
            with open(os.path.join(data_dir, fn), encoding="utf-8") as f:
                docs[fn] = f.read()
    return tables, docs


def finding(check, severity, detail, **kw):
    return {"check": check, "severity": severity, "detail": detail, **kw}


def check_duplicates(tables, out):
    for tname, rows in tables.items():
        if not rows:
            continue
        has_name = any(c in rows[0] for c in NAME_COLS)
        code_cols = [c for c in REF_CODE_COLS if c in rows[0]]
        # Fact tables repeat references (many code columns, no name);
        # entity tables have a name column or a single own code column.
        if not has_name and len(code_cols) != 1:
            continue
        for col in NAME_COLS + CODE_COLS:
            if col not in rows[0]:
                continue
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


def check_reporting_cycle(tables, out):
    for tname, rows in tables.items():
        if not rows or "reports_to" not in rows[0]:
            continue
        name_col = "name" if "name" in rows[0] else None
        graph = {r[name_col]: r["reports_to"] for r in rows if r.get("reports_to")}
        for start in graph:
            seen, cur = [], start
            while cur in graph and cur not in seen:
                seen.append(cur)
                cur = graph[cur]
            if cur in seen:
                cycle = seen[seen.index(cur):] + [cur]
                out.append(finding("reporting_cycle", "block",
                                   f"{tname}: reporting cycle {' -> '.join(cycle)}",
                                   table=tname, cycle=cycle))
                return


def check_unit_anomaly(tables, out):
    for tname, rows in tables.items():
        for col in ("amt", "amount", "amount_cny", "price", "list_price_cny"):
            if not rows or col not in rows[0]:
                continue
            vals = []
            for r in rows:
                try:
                    vals.append(float(r[col]))
                except (TypeError, ValueError):
                    pass
            if len(vals) < 10:
                continue
            med = statistics.median(vals)
            small = [v for v in vals if v < med / 100]
            if small:
                out.append(finding(
                    "unit_anomaly", "block",
                    f"{tname}.{col}: {len(small)}/{len(vals)} values are >100x below "
                    f"median {med:g} (suspected unit mixing, e.g. 万元 vs 元); "
                    "flagged, not converted",
                    table=tname, column=col, count=len(small), total=len(vals)))


def classify_enum(v):
    if re.fullmatch(r"\d+", v):
        return "numeric_code"
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", v):
        return "english_code"
    return "text"


def check_enum_drift(tables, out):
    for tname, rows in tables.items():
        for col in ("status", "state", "prio", "priority", "lvl", "level"):
            if not rows or col not in rows[0]:
                continue
            kinds = defaultdict(set)
            for r in rows:
                v = (r.get(col) or "").strip()
                if v:
                    kinds[classify_enum(v)].add(v)
            if len(kinds) > 1:
                out.append(finding(
                    "enum_drift", "warn",
                    f"{tname}.{col}: mixed code systems "
                    + ", ".join(f"{k}={sorted(v)[:6]}" for k, v in sorted(kinds.items())),
                    table=tname, column=col, systems=sorted(kinds)))


DATE_PATTERNS = [
    ("iso", re.compile(r"^\d{4}-\d{2}-\d{2}$")),
    ("slash_ymd", re.compile(r"^\d{4}/\d{1,2}/\d{1,2}$")),
    ("slash_dmy_or_mdy", re.compile(r"^\d{1,2}/\d{1,2}/\d{4}$")),
]


def parse_date(v):
    for name, pat in DATE_PATTERNS:
        if pat.match(v):
            parts = re.split(r"[-/]", v)
            try:
                if name == "slash_dmy_or_mdy":
                    d, m, y = map(int, parts)
                else:
                    y, m, d = map(int, parts)
                return name, date(y, m, d)
            except ValueError:
                return name, None
    return None, None


def check_dates(tables, out, today=None):
    today = today or date.today()
    for tname, rows in tables.items():
        for col in ("dt", "date", "created", "signed", "off_date", "order_date", "created_date", "signed_date", "hire_date"):
            if not rows or col not in rows[0]:
                continue
            formats, future = defaultdict(int), []
            for r in rows:
                v = (r.get(col) or "").strip()
                if not v:
                    continue
                fmt, parsed = parse_date(v)
                if fmt:
                    formats[fmt] += 1
                if parsed and parsed > today:
                    future.append(v)
            if len(formats) > 1:
                out.append(finding(
                    "date_format_mixing", "warn",
                    f"{tname}.{col}: {len(formats)} date formats {dict(formats)}; "
                    "ambiguous d/m/Y vs m/d/Y must be declared, not guessed",
                    table=tname, column=col, formats=dict(formats)))
            if future:
                out.append(finding(
                    "future_date", "block",
                    f"{tname}.{col}: {len(future)} future date(s) {future[:5]}",
                    table=tname, column=col, count=len(future)))


def entity_keys(tables):
    keys = {"customer": set(), "staff": set(), "product": set(), "order": set()}
    for tname, rows in tables.items():
        if not rows:
            continue
        cols = rows[0].keys()
        if "cust_nm" in cols or "company_name" in cols:  # customer entity table
            for r in rows:
                keys["customer"].add(norm_name(r.get("cust_nm") or r.get("company_name", "")))
                for c in ("cust_code", "customer_id"):
                    if r.get(c):
                        keys["customer"].add(norm_code(r[c]))
        if ("emp_no" in cols or "employee_id" in cols) and "name" in cols:  # staff entity table
            for r in rows:
                keys["staff"].add(norm_name(r.get("name", "")))
                for c in ("emp_no", "employee_id"):
                    if r.get(c):
                        keys["staff"].add(norm_code(r[c]))
        if ("sku" in cols or "product_id" in cols) and \
                ("prod_nm" in cols or "product_name" in cols):  # product entity table, not orders referencing it
            for r in rows:
                for c in ("sku", "product_id"):
                    if r.get(c):
                        keys["product"].add(norm_code(r[c]))
                keys["product"].add(norm_name(r.get("prod_nm") or r.get("product_name", "")))
        for c in ("order_no", "order_id"):
            if c in cols:
                for r in rows:
                    keys["order"].add(r[c].strip())
    return keys


def ref_matches(value, kind, keys):
    if kind == "order":
        return value.strip() in keys[kind]
    return norm_name(value) in keys[kind] or norm_code(value) in keys[kind]


def check_refs(tables, out):
    keys = entity_keys(tables)
    for hint, col, kind in REF_SPECS:
        for tname, rows in tables.items():
            if hint not in tname or not rows or col not in rows[0]:
                continue
            should = [r for r in rows if (r.get(col) or "").strip()]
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


def check_discontinued(tables, out):
    products = {}
    orders = []
    for tname, rows in tables.items():
        if rows and "sku" in rows[0] and "off_date" in rows[0]:
            for r in rows:
                if (r.get("off_date") or "").strip():
                    _, off = parse_date(r["off_date"].strip())
                    products[norm_code(r["sku"])] = (r["sku"], off)
        if rows and "order_no" in rows[0] and "item" in rows[0]:
            orders = rows
    violations = []
    for r in orders:
        sku = norm_code(r.get("item", ""))
        if sku in products and products[sku][1]:
            _, ordered = parse_date((r.get("dt") or "").strip())
            if ordered and ordered > products[sku][1]:
                violations.append((r["order_no"], products[sku][0], r["dt"]))
    if violations:
        out.append(finding(
            "discontinued_violation", "block",
            f"{len(violations)} order(s) after product discontinuation: {violations[:5]}",
            count=len(violations)))


POLICY_PATTERNS = [
    ("response_hours", re.compile(r"(?:响应[^。\n]{0,15}?(\d+(?:\.\d+)?)\s*小时|(\d+(?:\.\d+)?)\s*小时内响应)")),
    ("refund_limit_wan", re.compile(r"退款[^。\n]{0,20}?(\d+(?:\.\d+)?)\s*万")),
]


def check_policy_conflicts(docs, out):
    for name, pat in POLICY_PATTERNS:
        by_scope = {}
        for fn, text in docs.items():
            for m in pat.finditer(text):
                val = next(g for g in m.groups() if g is not None)
                # Scope by tier (A级/B级/C级) mentioned before the value;
                # different tiers are different policies, not a conflict.
                clause = re.split(r"[。；;\n]", text[max(0, m.start() - 60):m.start()])[-1]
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


def check_load(load_path, out):
    if not load_path:
        return
    with open(load_path, encoding="utf-8") as f:
        load = json.load(f)
    status = load.get("status")
    errors = [j.get("error", "") for j in load.get("jobs", []) if j.get("error")]
    if status and status != "succeeded":
        out.append(finding(
            "partial_load", "block",
            f"load status={status!r} must not report success; errors: {errors}",
            status=status))
    for err in errors:
        if "weren't read" in err or "not read" in err:
            out.append(finding(
                "document_read_rate", "block",
                f"documents not fully read: {err}; read rate must be 100%",
                error=err))


def cross_examine(data_dir, load_path=None, today=None):
    tables, docs = load_tables(data_dir)
    out = []
    check_duplicates(tables, out)
    check_reporting_cycle(tables, out)
    check_unit_anomaly(tables, out)
    check_enum_drift(tables, out)
    check_dates(tables, out, today=today)
    check_refs(tables, out)
    check_discontinued(tables, out)
    check_policy_conflicts(docs, out)
    check_synonyms(tables, docs, out)
    check_load(load_path, out)
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    load_path = argv[argv.index("--load-json") + 1] if "--load-json" in argv else None
    findings = cross_examine(argv[1], load_path=load_path)
    blocks = [f for f in findings if f["severity"] == "block"]
    print(json.dumps({"findings": findings,
                      "summary": {"block": len(blocks),
                                  "warn": sum(1 for f in findings if f["severity"] == "warn"),
                                  "info": sum(1 for f in findings if f["severity"] == "info")}},
                     indent=2, ensure_ascii=False))
    return 1 if blocks else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
