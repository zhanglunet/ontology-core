#!/usr/bin/env python3
"""Cross-examination gate (gate 2): deterministic checks over source data.

Usage:
    python3 tools/cross_examine.py <data-dir> [--load-json load.json]

Scans CSV tables and Markdown docs in <data-dir> and reports findings as
JSON. Red line: silent errors are zero-tolerance — anything suspicious is
flagged (block/warn), never silently normalized, converted, or dropped.

Checks: duplicate entities (normalized name/code), reporting cycles,
numeric unit anomalies, enum drift (mixed code systems), date format
mixing, ambiguous/unparseable dates and future dates, orphan references, link rates per relation,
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


def check_duplicates(tables, out):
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


def check_reporting_cycle(tables, out):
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
    """(format, possible dates). Slash dates with the year last yield both the
    d/m/Y and m/d/Y readings when both are valid; the caller must not guess."""
    for name, pat in DATE_PATTERNS:
        if pat.match(v):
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


def check_dates(tables, out, today=None):
    today = today or date.today()
    for tname, rows in tables.items():
        for col in ("dt", "date", "created", "signed", "off_date", "order_date", "created_date", "signed_date", "hire_date"):
            if not rows or col not in rows[0]:
                continue
            formats, future = defaultdict(int), []
            ambiguous, unparseable = [], []
            for r in rows:
                v = (r.get(col) or "").strip()
                if not v:
                    continue
                fmt, parsed = parse_date(v)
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
            if future:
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
    for rows in tables.values():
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
