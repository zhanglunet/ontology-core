#!/usr/bin/env python3
"""Entry gate (gate 1): check the source material before anything is drafted.

Usage:
    python3 tools/entry.py <data-dir> --inventory <sources.json> [--counts-only]

<data-dir> holds the exported tables (CSV, JSON, JSONL) and documents
(Markdown) that a draft will be based on. The inventory, kept outside that
directory, says what they are: see spec/entry.md.

Checks that the inventory and the directory list the same files, that every
file can be read in full, that each source has an origin and a registered
data_scope, that numbers have a unit and codes a meaning, and that documents
have an effective date. Whether the data itself is right is for gate 2.

The report quotes cells, names and columns. --counts-only prints a report
without them, for material whose content must stay on this machine.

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
# The last word of a column name says what the column is: 合同状态, order_status.
STATUS_NAMES = ("状态", "等级", "级别", "优先级")
REFERENCE_NAMES = ("id", "no", "编号")  # they point at records, and repeat
PARTY_NAMES = ("名称", "姓名", "主体", "name")  # one party may appear in every row
DATE_NAMES = ("日期", "date")
AMOUNT_NAMES = ("金额", "价款", "单价", "总价", "amount", "amt", "price")
CURRENCY_NAMES = ("币种", "币别", "货币", "currency")
CURRENCIES = {name: code for code, names in {
    "CNY": ("cny", "rmb", "人民币", "人民币元", "元人民币", "元", "¥", "￥"),
    "USD": ("usd", "美元", "美金", "$", "us$"),
    "EUR": ("eur", "欧元", "€"),
    "GBP": ("gbp", "英镑", "£"),
    "HKD": ("hkd", "港币", "港元", "hk$"),
    "JPY": ("jpy", "日元"),
    "SGD": ("sgd", "新加坡元"),
    "AUD": ("aud", "澳元"),
    "CAD": ("cad", "加元", "加拿大元"),
    "KRW": ("krw", "韩元"),
    "THB": ("thb", "泰铢"),
    "TWD": ("twd", "新台币", "台币"),
    "CHF": ("chf", "瑞士法郎"),
    "MYR": ("myr", "林吉特"),
    "VND": ("vnd", "越南盾"),
}.items() for name in names}
CURRENCY = "|".join(re.escape(name) for name in sorted(CURRENCIES, key=len, reverse=True))
# Wider than cross_examine.is_number: "3.5万" and "USD 1,200" need a unit most of all.
NUMERIC_RE = re.compile(
    rf"[+-]?\s*({CURRENCY})?\s*[+-]?(\d[\d,，]*(\.\d*)?|\.\d+)([eE][+-]?\d+)?"
    rf"\s*([%％‰]|[十百千万亿]*({CURRENCY}|块)?|[A-Za-z]{{1,3}})", re.IGNORECASE)
MONEY_RE = re.compile(rf"{CURRENCY}|[百千万亿块]$", re.IGNORECASE)  # within a NUMERIC_RE match
# How systems print amounts, 1,200 or 1200.50, though 1001.01 may be an account code.
AMOUNT_FORMAT_RE = re.compile(r"[+-]?(\d{1,3}([,，]\d{3})+(\.\d+)?|\d{3,}\.\d{2})")
CODE_NAMES = REFERENCE_NAMES + ("号", "编码", "代码", "版本", "code", "version")
# 高中 and 华中 are not states, so 中 needs two characters before it.
STATE_RE = re.compile(
    r"(已|待|未|部分)[\u4e00-\u9fff]{1,4}|正在[\u4e00-\u9fff]{2,4}|[\u4e00-\u9fff]{2,3}中"
    r"|完成|关闭|取消|作废|驳回|通过|不通过|拒绝|生效|失效|有效|无效|终止|中止|暂停|挂起|新建|草稿"
    r"|正常|异常|启用|停用|冻结|归档|逾期|在职|离职"
    r"|open|closed|pending|(un)?paid|(in)?active|draft|done|cancell?ed|approved|rejected"
    r"|in[ _-]?progress|(in)?complete|completed|processing|shipped|delivered|submitted|resolved"
    r"|overdue|expired|failed|suspended|on[ _-]?hold|to[ _-]?do", re.IGNORECASE)
TOTAL_RE = re.compile(r"((本页|本月|本年)?(合计|总计|小计|共计|累计)|(sub|grand )?total)"
                      r"\s*([:：(（].*)?", re.IGNORECASE)


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def named_like(col, words):
    """Whether a column name ends with one of the words. "合同状态（见附件）" does,
    "状态说明" does not; an English word must stand alone, as in orderStatus."""
    name = re.sub(r"[(（][^()（）]*[)）]\s*$", "", col).strip()
    last = re.split(r"[\W_]+", re.sub(r"([a-z])([A-Z])", r"\1_\2", name).lower())[-1]
    return any(last == w if w.isascii() else name.endswith(w) for w in words)


def currency(text, qualified=False):
    """The code of a currency written as 人民币, 万元 or USD (美元), or None.
    qualified: other words may stand next to it, as in 元/件 or 美元（含税）."""
    parts = re.split(r"[\s()（）/,，-]+", text.strip().lower())
    known = {CURRENCIES.get(p) or CURRENCIES.get(p.lstrip("十百千万亿")) for p in parts if p}
    if qualified:
        known.discard(None)
    return known.pop() if len(known) == 1 else None


def is_total(row):
    """Whether a row sums up the others: it starts with a word such as 合计 and
    leaves cells empty, which a customer called "Total" rarely does."""
    cells = [v.strip() for v in row.values()]
    first = next((v for v in cells if v), "")
    return "" in cells and TOTAL_RE.fullmatch(first) is not None


def looks_coded(values):
    """Whether text values may be codes: at most five, each used twice on
    average. A table of fewer than six rows says too little. Dates repeat too."""
    distinct = set(values)
    return (len(values) >= 6 and len(distinct) <= 5 and len(values) >= 2 * len(distinct)
            and not all(cx.parse_date(v)[1] for v in distinct))


def mostly(found, values):
    """Whether nearly all values are of one kind; a typo or an old code may be among them."""
    return len(values) >= 2 and len(found) >= 0.9 * len(values)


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
        tnames = cx.table_names(files)
        coverage, effective = {}, {}
        for fn, spec in sources.items():
            if fn not in files:
                self.add("missing_source", "block",
                         f"{fn}: in the inventory but not in the data", file=fn)
            is_table = os.path.splitext(fn)[1].lower() in TABLE_EXTENSIONS
            self.check_source(fn, spec, TABLE_KEYS if is_table else DOCUMENT_KEYS)
            if is_table:
                self.check_table(fn, spec, tables.get(tnames.get(fn)))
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
                coverage[fn]["rows"] = len(tables[tnames[fn]])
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
        # A total row must not make up for a record the export left out.
        totals = [n for n, r in enumerate(rows, 1) if is_total(r)]
        records = len(rows) - len(totals)
        if count is not None and count != records:
            self.add("row_count_mismatch", "block",
                     f"{fn}: {records} row(s) read"
                     + (f" besides {len(totals)} total row(s)" if totals else "")
                     + f", the source has {count}", file=fn)
        if not rows:
            return
        absent = [c for c in columns if c not in rows[0]]
        if absent:
            self.add("missing_column", "block",
                     f"{fn}: declared but not in the file: {absent}", file=fn, columns=absent)
        if totals:
            self.add("total_row", "block",
                     f"{fn}: {len(totals)} row(s) are totals, not records, rows {totals[:5]}; "
                     "remove them from the export", file=fn, count=len(totals))
        self.check_currency(fn, columns, rows)
        undeclared, numeric_text, few_values = [], [], {}
        for col in rows[0]:
            values = [r[col].strip() for r in rows if r[col].strip()]
            numeric = [v for v in values if NUMERIC_RE.fullmatch(v)]
            col_spec = columns.get(col, {})
            explained = is_text(col_spec.get("notes"))  # settles a guess made from the values
            # A few remarks such as 已付款 in a mostly blank column are not its states.
            states = [v for v in values if STATE_RE.fullmatch(v)]
            of_states = (mostly(states, values) and 2 * len(values) >= len(rows)
                         and col_spec.get("type", "string") == "string" and not explained
                         and not self.explains_codes(col_spec)
                         and not named_like(col, REFERENCE_NAMES + PARTY_NAMES))
            if named_like(col, cx.ENUM_COLS + STATUS_NAMES) and values and not self.explains_codes(col_spec):
                self.add("undeclared_codes", "block",
                         f"{fn}.{col}: declare the enum or code_table that explains "
                         f"{cx.samples(values)}", file=fn, column=col)
            elif of_states and len(states) >= 2 * len(set(states)):
                self.add("undeclared_codes", "block",
                         f"{fn}.{col}: {len(states)}/{len(values)} value(s) read like states "
                         f"{cx.samples(states)}; declare the enum or code_table that explains "
                         "them, or say in notes what the column holds",
                         file=fn, column=col, count=len(states))
            elif any(k in col_spec for k in ("type", "enum", "code_table")):
                if col_spec.get("type") == "string" and "enum" not in col_spec \
                        and "code_table" not in col_spec:
                    money = [v for v in numeric if MONEY_RE.search(v)]
                    printed = [v for v in numeric if AMOUNT_FORMAT_RE.fullmatch(v)]
                    if numeric and named_like(col, AMOUNT_NAMES):
                        self.add("amount_as_text", "block",
                                 f"{fn}.{col}: declared as text, but {len(numeric)}/{len(values)} "
                                 f"value(s) are amounts {cx.samples(numeric)}; declare type and "
                                 "unit", file=fn, column=col, count=len(numeric))
                    elif money:
                        certain = mostly(money, values) and not explained
                        self.add("amount_as_text", "block" if certain else "warn",
                                 f"{fn}.{col}: declared as text, but {len(money)}/{len(values)} "
                                 f"value(s) look like amounts {cx.samples(money)}"
                                 + ("; declare type and unit, or say in notes what the column "
                                    "holds" if certain else ""),
                                 file=fn, column=col, count=len(money))
                    elif printed and len(numeric) == len(values) and not explained \
                            and not named_like(col, CODE_NAMES):
                        self.add("amount_as_text", "warn",
                                 f"{fn}.{col}: declared as text, but {len(printed)}/{len(values)} "
                                 f"value(s) are written like amounts {cx.samples(printed)}; "
                                 "declare type and unit, or say in notes what the column holds",
                                 file=fn, column=col, count=len(printed))
                    else:
                        if values and len(numeric) == len(values):
                            numeric_text.append(col)
                        if values and named_like(col, DATE_NAMES) \
                                and not explained:
                            readable = sum(bool(cx.parse_date(v)[1]) for v in values)
                            self.add("date_as_text", "warn",
                                     f"{fn}.{col}: declared as text, {readable}/{len(values)} "
                                     "value(s) are plain dates; declare type date, or say in "
                                     "notes what else the column holds",
                                     file=fn, column=col, count=len(values) - readable)
                        elif of_states or looks_coded(values) and not explained \
                                and not named_like(col, REFERENCE_NAMES + PARTY_NAMES):
                            few_values[col] = cx.samples(values)
                self.check_values(fn, col, col_spec, values)
            elif numeric:
                self.add("undeclared_number", "block",
                         f"{fn}.{col}: {len(numeric)}/{len(values)} value(s) look like numbers "
                         f"{cx.samples(numeric)}; declare type and unit, or type string if "
                         "they are not amounts", file=fn, column=col, count=len(numeric))
            elif col.strip() or values:  # else an empty margin of the sheet
                undeclared.append(col)
        if undeclared:
            self.add("undeclared_column", "warn",
                     f"{fn}: nothing says what {undeclared} hold", file=fn, columns=undeclared)
        if few_values:
            self.add("possible_codes", "warn",
                     f"{fn}: declared as text, but a few values repeat: {few_values}; if they "
                     "are codes, declare an enum or code_table, otherwise say in notes what "
                     "they are", file=fn, columns=list(few_values))
        if numeric_text:
            self.add("number_as_text", "info",
                     f"{fn}: {numeric_text} hold only numbers but are declared as text, so no "
                     "unit is asked for", file=fn, columns=numeric_text)

    def check_currency(self, fn, columns, rows):
        """Whether the currency column agrees with the unit of each amount. A
        unit that names that column, such as 见币种, leaves it to each row."""
        held = {}  # column: (value, its currency) for each filled cell
        for col in rows[0]:
            name = columns.get(col, {}).get("code_table")
            codes = self.code_tables.get(name, {}) if isinstance(name, str) else {}
            held[col] = [(v, currency(cx.to_text(codes.get(v, v))))
                         for v in (r[col].strip() for r in rows) if v]
        named = [c for c in held if named_like(c, CURRENCY_NAMES)]
        # Without such a name, a column that holds currencies is one.
        guessed = [] if named else [
            c for c, cells in held.items() if mostly([v for v, code in cells if code], cells)
            and not is_text(columns.get(c, {}).get("notes"))]
        for amount, spec in columns.items():
            unit = spec.get("unit")
            expected = currency(unit, qualified=True) if isinstance(unit, str) else None
            if not expected or amount not in rows[0]:
                continue
            others = {c: [v for v, code in held[c] if code != expected] for c in named + guessed}
            if guessed and (not all(others.values()) or any(c in unit for c in guessed)):
                continue  # one guessed column agrees; the rest may be about something else
            for col, other in others.items():
                if other and col not in unit:
                    self.add("currency_mismatch", "block",
                             f"{fn}.{amount}: declared in {unit}, but {col} says otherwise in "
                             f"{len(other)} row(s) {cx.samples(other)}; split the amounts by "
                             f"currency, or declare a unit such as 见{col}",
                             file=fn, column=amount, count=len(other))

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
                # Some odd cells are for gate 2; if no cell fits, the declaration is wrong.
                self.add("unparseable_date", "block" if len(bad) == len(values) else "warn",
                         f"{fn}.{col}: {len(bad)}/{len(values)} value(s) not readable as a date "
                         f"{cx.samples(bad)}; dates mixed with other text need a column of "
                         "their own", count=len(bad), **where)
        elif kind in ("integer", "number", "boolean"):
            bad = [v for v in values if not cx.DeclaredChecks.has_type(v, kind)]
            if bad:
                self.add("invalid_value", "block",
                         f"{fn}.{col}: {len(bad)} value(s) are not {kind} {cx.samples(bad)}; "
                         "one column holds plain numbers in one unit",
                         count=len(bad), **where)


def counts_only(data_dir, inventory, findings):
    """The findings without anything taken from the material. File and column
    names can hold a party's name too (a table without a header has its first
    record there), so both are given by position: files in name order."""
    sources = inventory.get("sources")
    on_disk = {fn for fn in os.listdir(data_dir) if not fn.startswith(".")}
    files = sorted(on_disk | set(sources if isinstance(sources, dict) else ()))
    tnames = cx.table_names(on_disk)  # as load_tables names them, without missing files
    tables = {tname: fn for fn, tname in tnames.items()}
    data, _ = cx.load_tables(data_dir, [])
    out = []
    for f in findings:
        kept = {"check": f["check"], "severity": f["severity"]}
        fn = f.get("file") or tables.get(f.get("table"))
        if fn in files:
            kept["file"] = files.index(fn) + 1
            rows = data.get(tnames.get(fn)) or [{}]
            header = list(rows[0])
            columns = f.get("columns", [f["column"]] if "column" in f else [])
            present = [header.index(c) + 1 for c in columns if c in header]
            if present:
                kept["columns"] = present
            if len(present) < len(columns):
                kept["absent_columns"] = len(columns) - len(present)
        if "count" in f:
            kept["count"] = f["count"]
        out.append(kept)
    return out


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
    parser.add_argument("--counts-only", action="store_true",
                        help="print kinds, positions and counts, never names or cell values")
    args = parser.parse_args(argv[1:])
    if not os.path.isdir(args.data_dir):
        parser.error(f"not a directory: {args.data_dir}")
    if os.path.realpath(os.path.dirname(os.path.abspath(args.inventory))) == os.path.realpath(
            args.data_dir):
        parser.error("keep the inventory outside the data directory; it is not a source")
    errors = []
    inventory = validate.load_json(args.inventory, errors)
    hint = "a file cannot be read; run without --counts-only to see which"
    if errors:
        parser.error(hint if args.counts_only else errors[0])
    try:
        findings, coverage = check_entry(args.data_dir, inventory)
        if args.counts_only:
            findings = counts_only(args.data_dir, inventory, findings)
            coverage = {"read": coverage["read"]}
    except OSError as e:
        parser.error(hint if args.counts_only else str(e))
    count = {s: sum(f["severity"] == s for f in findings) for s in ("block", "warn", "info")}
    print(json.dumps({"findings": findings, "summary": count, "coverage": coverage},
                     indent=2, ensure_ascii=False))
    return 1 if count["block"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
