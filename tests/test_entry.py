import copy
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import entry
from test_validate import CORE, ROOT

EXAMPLE = os.path.join(ROOT, "examples", "fictional-entry")
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
TODAY = date(2026, 12, 24)
FILES = {
    "orders.csv": "no,amount,status\nSO1,100,open\nSO2,200,1\n",
    "old.md": "A 级客户 2 小时内响应。\n",
    "new.md": "A 级客户 4 小时内响应。\n",
}
INVENTORY = {
    "data_scopes": {"company": "everyone in the company"},
    "sources": {
        "orders.csv": {
            "origin": "order system", "data_scope": "company", "rows": 2,
            "columns": {"no": {"type": "string"}, "amount": {"type": "number", "unit": "元"},
                        "status": {"enum": ["open", "closed"], "code_table": "status"}}},
        "old.md": {"origin": "policies", "data_scope": "company", "effective_from": "2025-01-01"},
        "new.md": {"origin": "policies", "data_scope": "company", "effective_from": "2026-01-01"},
    },
    "aliases": {}, "code_tables": {"status": {"1": "open"}},
}


class EntryTest(unittest.TestCase):
    def setUp(self):
        self.files = dict(FILES)
        self.inventory = copy.deepcopy(INVENTORY)
        self.sources = self.inventory["sources"]
        self.orders = self.sources["orders.csv"]

    def run_gate(self):
        with tempfile.TemporaryDirectory() as data:
            for name, content in self.files.items():
                with open(os.path.join(data, name), "wb") as f:
                    f.write(content if isinstance(content, bytes) else content.encode())
            self.findings, self.coverage = entry.check_entry(data, self.inventory, TODAY, CORE)
        return self.found("block")

    def found(self, severity):
        return sorted(f["check"] for f in self.findings if f["severity"] == severity)

    def test_complete_material_passes(self):
        self.assertEqual(self.run_gate(), [])
        self.assertEqual(self.found("warn"), ["legacy_code"])
        self.assertEqual(self.coverage["read"], "3/3")
        self.assertEqual(self.coverage["files"]["orders.csv"]["rows"], 2)

    def test_inventory_and_directory_must_agree(self):
        self.files["extra.md"] = "text"
        del self.files["old.md"]
        self.assertEqual(self.run_gate(), ["missing_source", "unlisted_source"])
        self.assertEqual(self.coverage["read"], "3/4")

    def test_unreadable_files_block(self):
        self.files["orders.csv"] = "no,状态\nSO1,已付款\n".encode("gbk")
        self.files["scan.pdf"] = b"%PDF"
        self.sources["scan.pdf"] = {**self.sources["old.md"]}
        self.assertEqual(self.run_gate(), ["unread_file", "unread_file"])
        self.assertEqual(self.coverage["read"], "2/4")

    def test_files_with_similar_names_are_not_mixed_up(self):
        self.files["orders.csv"] = "no,amount,status\nSO1,oops,open\nSO2,bad,open\n"
        for name, no in (("orders.csv.json", "J1"), ("orders.json", "J2")):
            self.files[name] = json.dumps([{"no": no, "amount": 1, "status": "open"}])
            self.sources[name] = {**copy.deepcopy(self.orders), "rows": 1}
            with self.subTest(name):
                self.assertEqual(self.run_gate(), ["invalid_value"])
                self.assertEqual({fn: f["rows"] for fn, f in self.coverage["files"].items()
                                  if "rows" in f},
                                 {"orders.csv": 2, **{n: 1 for n in self.files if "json" in n}})

    def test_empty_document_blocks(self):
        self.files["old.md"] = " \n"
        self.assertEqual(self.run_gate(), ["empty_document"])

    def test_nothing_to_read_blocks(self):
        self.files, self.inventory["sources"] = {}, {}
        self.assertEqual(self.run_gate(), ["nothing_examined"])

    def test_hidden_files_are_reported(self):
        self.files[".secret.md"] = "text"
        self.assertEqual(self.run_gate(), [])
        self.assertIn("hidden_file", self.found("warn"))

    def test_row_count(self):
        self.orders["rows"] = 3
        self.assertEqual(self.run_gate(), ["row_count_mismatch"])
        self.orders["rows"] = True
        self.assertEqual(self.run_gate(), ["invalid_inventory"])
        del self.orders["rows"]
        self.assertEqual(self.run_gate(), [])
        self.assertIn("row_count_unverified", self.found("warn"))

    def test_origin_and_scope(self):
        del self.orders["origin"]
        del self.orders["data_scope"]
        self.sources["old.md"]["data_scope"] = "compnay"
        self.assertEqual(self.run_gate(),
                         ["missing_data_scope", "missing_data_scope", "missing_origin"])

    def test_effective_date(self):
        for bad in (None, "", "2026", "01/02/2026", "2026-02-30", 20260101):
            with self.subTest(bad):
                self.sources["old.md"]["effective_from"] = bad
                self.assertEqual(self.run_gate(), ["missing_effective_date"])

    def test_policy_conflict_is_settled_by_date(self):
        self.run_gate()
        info = [f for f in self.findings if f["check"] == "policy_by_date"]
        self.assertEqual([f["value"] for f in info], ["4"])
        # A future document does not win yet.
        self.sources["new.md"]["effective_from"] = "2027-01-01"
        self.assertEqual(self.run_gate(), [])
        self.assertIn("not_yet_effective", self.found("warn"))
        info = [f for f in self.findings if f["check"] == "policy_by_date"]
        self.assertEqual([f["value"] for f in info], ["2"])
        self.sources["new.md"]["effective_from"] = "2025-01-01"
        self.assertEqual(self.run_gate(), [])
        self.assertIn("policy_undecided", self.found("warn"))

    def test_numbers_need_a_unit(self):
        self.orders["columns"]["amount"] = {"type": "number"}
        self.assertEqual(self.run_gate(), ["invalid_inventory"])
        for cell in ("100", "3.5万", "¥1200", "-¥5", "15%", "5 kg", "8万元"):
            with self.subTest(cell):
                self.files["orders.csv"] = f"no,amount,status\nSO1,{cell},open\nSO2,,open\n"
                self.orders["columns"].pop("amount", None)
                self.assertEqual(self.run_gate(), ["undeclared_number"])

    def test_text_columns(self):
        self.files["orders.csv"] = "no,amount,status,note,phone\nSO1,1,open,hi,555\nSO2,2,open,,666\n"
        self.orders["columns"]["phone"] = {"type": "string"}
        self.assertEqual(self.run_gate(), [])
        self.assertIn("undeclared_column", self.found("warn"))
        self.assertIn("number_as_text", self.found("info"))

    def test_values_must_fit_the_declaration(self):
        self.files["orders.csv"] = "no,amount,status\nSO1,3.5万,open\nSO2,200,lost\n"
        self.assertEqual(self.run_gate(), ["invalid_value", "unexplained_code"])
        self.orders["columns"]["gone"] = {"type": "date"}
        self.assertIn("missing_column", self.run_gate())

    def test_status_columns_need_codes(self):
        self.orders["columns"].pop("status")
        self.assertEqual(self.run_gate(), ["undeclared_codes"])

    def test_status_columns_are_known_by_their_last_word(self):
        for col, blocks in (("合同状态", 1), ("合同状态（见附件）", 1), ("客户等级", 1),
                            ("order_status", 1), ("orderStatus", 1), ("Status", 1),
                            ("状态说明", 0), ("status_note", 0), ("estate", 0)):
            with self.subTest(col):
                self.files["orders.csv"] = f"no,amount,{col}\nSO1,1,1\nSO2,2,2\n"
                self.orders["columns"].pop("status", None)
                self.orders["columns"][col] = {"type": "string"}
                self.assertEqual(self.run_gate(), ["undeclared_codes"] * blocks)
                del self.orders["columns"][col]

    def test_total_rows_block(self):
        for row, blocks in (("合计,300,", 1), (",300,", 0), ("总计：2份,300,", 1),
                            ("Grand Total,300,", 1), ("Total,300,open", 0), ("合计科技,300,", 0)):
            with self.subTest(row):
                self.files["orders.csv"] = f"no,amount,status\nSO1,100,open\n{row}\n"
                self.orders["rows"] = 2 - blocks
                self.assertEqual(self.run_gate(), ["total_row"] * blocks)

    def test_total_row_does_not_make_up_for_a_lost_record(self):
        self.files["orders.csv"] = "no,amount,status\nSO1,100,open\n合计,100,\n"
        self.orders["rows"] = 2
        self.assertEqual(self.run_gate(), ["row_count_mismatch", "total_row"])

    def test_currency_column_must_agree_with_the_unit(self):
        for unit, first, second, blocks in (
                ("元", "人民币", "美元", 1), ("元", "人民币", "CNY", 0), ("万元", "RMB", "", 0),
                ("元", "USD", "USD", 1), ("万美元", "USD", "美元", 0),
                ("元", "人民币(CNY)", "人民币", 0), ("元", "人民币", "泰铢", 1),
                ("元/件", "USD", "USD", 1), ("美元（含税）", "USD", "美元", 0),
                ("元", "人民币/泰铢", "人民币", 1), ("元（见币种）", "人民币", "美元", 0),
                ("见币种", "人民币", "美元", 0), ("none", "人民币", "美元", 0)):
            with self.subTest((unit, first, second)):
                self.files["orders.csv"] = (f"no,amount,status,币种\nSO1,1,open,{first}\n"
                                            f"SO2,2,open,{second}\n")
                self.orders["columns"]["amount"]["unit"] = unit
                self.assertEqual(self.run_gate(), ["currency_mismatch"] * blocks)

    def test_currency_codes_are_translated_first(self):
        self.files["orders.csv"] = "no,amount,status,币种\nSO1,1,open,1\nSO2,2,open,人民币\n"
        self.inventory["code_tables"]["currency"] = {"1": "人民币", "2": "美元"}
        self.orders["columns"]["币种"] = {"code_table": "currency"}
        self.assertEqual(self.run_gate(), [])
        self.files["orders.csv"] = self.files["orders.csv"].replace("open,1", "open,2")
        self.assertEqual(self.run_gate(), ["currency_mismatch"])

    def test_amounts_declared_as_text(self):
        for col, cell, blocks, warns in (
                ("合同金额", "35.5万", 1, 0), ("total_amount", "100", 1, 0),
                ("合同金额", "面议", 0, 0), ("remark", "35.5万", 0, 1), ("remark", "¥100", 0, 1),
                ("remark", "100", 0, 0), ("remark", "约35.5万", 0, 0)):
            with self.subTest((col, cell)):
                self.files["orders.csv"] = (f"no,amount,status,{col}\nSO1,1,open,{cell}\n"
                                            "SO2,2,open,面议\n")
                self.orders["columns"][col] = {"type": "string"}
                self.assertEqual(self.run_gate(), ["amount_as_text"] * blocks)
                self.assertEqual(self.found("warn"), ["amount_as_text"] * warns)
                del self.orders["columns"][col]

    def test_text_with_few_repeated_values_may_be_codes(self):
        for cells, warns in (("pass pass fail pass fail pass", 1), ("1 2 1 2 1 2", 1),
                             ("pass pass pass pass pass pass", 1), ("a b c a b c", 1),
                             ("pass fail pass fail pass", 0), ("a b c d e f", 0),
                             ("a b c d a b", 0), ("a b c d e f a b c d e f", 0),
                             (" ".join(["2026-01-01", "2026-01-02"] * 3), 0)):
            with self.subTest(cells):
                cells = cells.split()
                self.files["orders.csv"] = "no,amount,status,outcome\n" + "".join(
                    f"SO{n},{n},open,{c}\n" for n, c in enumerate(cells))
                self.orders["rows"] = len(cells)
                self.orders["columns"]["outcome"] = {"type": "string"}
                self.assertEqual(self.run_gate(), [])
                self.assertEqual(self.found("warn"), ["possible_codes"] * warns)
                for explained in ({"type": "string", "notes": "free text"},
                                  {"enum": sorted(set(cells))}):
                    self.orders["columns"]["outcome"] = explained
                    self.assertEqual(self.run_gate(), [])
                    self.assertEqual(self.found("warn"), [])

    def column(self, name, cells, spec):
        """Findings of one more column, as {severity: checks}, next to clean ones."""
        self.setUp()
        self.files["orders.csv"] = f"no,amount,status,{name}\n" + "".join(
            f'SO{n},{n},open,"{c}"\n' for n, c in enumerate(cells))
        self.orders["rows"] = len(cells)
        if spec is not None:
            self.orders["columns"][name] = spec
        return self.run_gate(), self.found("warn")

    def test_states_are_known_by_their_values(self):
        text = {"type": "string"}
        many = ["已下单", "待审批", "已发货", "部分到货", "已完成", "已取消", "审批中"] * 2
        for name, cells, spec, blocks, warns in (
                ("进展", ["已付款", "待付款"] * 2, text, 1, []),
                ("进展", ["已付款", "待付款"] * 2, None, 1, []),
                ("进展", many, text, 1, []),
                ("stage", ["Open", "in progress"] * 2, text, 1, []),
                ("进展", ["已付款"] * 19 + ["3"], text, 1, []),
                ("进展", ["已付款", "待付款"] * 2, {"type": "string", "notes": "说明"}, 0, []),
                ("进展", ["已付款", "待付款"] * 2, {"enum": ["已付款", "待付款"]}, 0, []),
                ("进展", ["已付款", "待付款", "已取消"], text, 0, ["possible_codes"]),
                ("事项名称", ["待付款", "待付款"], text, 0, []),
                ("备注", ["已付款", "已付款", "", "", ""], text, 0, []),
                ("备注", ["已付款", "客户要求月底前送到", "已付款", "请先电话联系"], text, 0, []),
                ("学历", ["高中", "初中"] * 2, text, 0, []),
                ("大区", ["华中", "华东"] * 2, text, 0, [])):
            with self.subTest((name, cells, spec)):
                self.assertEqual(self.column(name, cells, spec),
                                 (["undeclared_codes"] * blocks, warns))

    def test_amounts_are_known_by_their_values(self):
        text, noted = {"type": "string"}, {"type": "string", "notes": "说明"}
        for name, cells, spec, block, warn in (
                ("费用", ["¥1,200", "35.5万"], text, 1, 0),
                ("费用", ["USD 100", "200 usd"], text, 1, 0),
                ("费用", ["1200美元", "人民币3万元"], text, 1, 0),
                ("费用", ["¥1,200", "35.5万"], noted, 0, 1),
                ("费用", ["¥1,200", "面议"], text, 0, 1),
                ("费用", ["1,200", "980"], text, 0, 1),
                ("费用", ["1200.50", "980"], text, 0, 1),
                ("费用", ["1200.50", "980"], noted, 0, 0),
                ("科目代码", ["1001.01", "1001.02"], text, 0, 0),
                ("电话", ["13800000000", "01000000000"], text, 0, 0),
                ("章节", ["1.10", "2.35"], text, 0, 0),
                ("重量", ["5 kg", "6 kg"], text, 0, 0)):
            with self.subTest((name, cells, spec)):
                self.assertEqual(self.column(name, cells, spec),
                                 (["amount_as_text"] * block, ["amount_as_text"] * warn))
        self.assertEqual(self.column("费用", ["USD 100", "面议"], None)[0], ["undeclared_number"])

    def test_a_currency_column_is_known_by_its_values(self):
        text = {"type": "string"}
        for header, first, second, unit, blocks in (
                ("结算", "CNY", "USD", "元", 1), ("结算", "CNY", "人民币", "元", 0),
                ("结算", "CNY", "THB", "元", 1), ("结算", "CNY", "USD", "见结算", 0),
                ("结算", "CNY", "USD", "元（见结算）", 0), ("结算", "电汇", "USD", "元", 0),
                # Which of two columns the amount follows is unknown if one agrees.
                ("原币,本币", "USD,CNY", "EUR,CNY", "元", 0),
                ("原币,本币", "USD,EUR", "EUR,USD", "元", 2),
                ("结算,币种", "USD,CNY", "USD,CNY", "元", 0)):
            with self.subTest((header, first, second, unit)):
                self.setUp()
                self.files["orders.csv"] = (f"no,amount,status,{header}\nSO1,1,open,{first}\n"
                                            f"SO2,2,open,{second}\n")
                self.orders["columns"]["amount"]["unit"] = unit
                self.orders["columns"].update({c: dict(text) for c in header.split(",")})
                self.assertEqual(self.run_gate(), ["currency_mismatch"] * blocks)
        self.column("结算", ["CNY"] * 19 + ["见合同"], text)
        self.assertEqual(self.found("block"), ["currency_mismatch"])
        self.files["orders.csv"] = "no,amount,status,结算\nSO1,1,open,USD\nSO2,2,open,USD\n"
        self.orders["rows"] = 2
        self.orders["columns"] = {**copy.deepcopy(INVENTORY["sources"]["orders.csv"]["columns"]),
                                  "结算": {"type": "string", "notes": "客户的本国货币"}}
        self.assertEqual(self.run_gate(), [])

    def test_references_may_repeat(self):
        self.files["orders.csv"] = "no,amount,status,manager_id,客户编号\n" + "".join(
            f"SO{n},{n},open,E1,C1\n" for n in range(6))
        self.orders["rows"] = 6
        self.orders["columns"].update({"manager_id": {"type": "string"},
                                       "客户编号": {"type": "string"}})
        self.assertEqual(self.run_gate(), [])
        self.assertEqual(self.found("warn"), [])

    def test_a_date_column_without_any_plain_date_blocks(self):
        for cells, blocks, warns in (
                (("2025-01-03", "2025/1/4"), [], []),
                (("2025-01-03", "2025-01-04 续签"), [], ["unparseable_date"]),
                (("2025-01-03 签，2025-02-01 续", "见附件"), ["unparseable_date"], []),
                (("", ""), [], [])):
            with self.subTest(cells):
                self.files["orders.csv"] = ("no,amount,status,签约日期\n"
                                            f"SO1,1,open,{cells[0]}\nSO2,2,open,{cells[1]}\n")
                self.orders["columns"]["签约日期"] = {"type": "date"}
                self.assertEqual(self.run_gate(), blocks)
                self.assertEqual(self.found("warn"), warns)

    def test_a_date_column_declared_as_text_is_reported(self):
        self.files["orders.csv"] = ("no,amount,status,签约日期\nSO1,1,open,2025-01-03\n"
                                    "SO2,2,open,2025-01-04 续签\n")
        for spec, warns in (({"type": "string"}, ["date_as_text"]),
                            ({"type": "string", "notes": "签约和续签的说明"}, [])):
            with self.subTest(spec):
                self.orders["columns"]["签约日期"] = spec
                self.assertEqual(self.run_gate(), [])
                self.assertEqual(self.found("warn"), warns)

    def test_empty_margin_and_repeated_party_are_not_reported(self):
        self.files["orders.csv"] = ",no,amount,status,甲方签约主体\n" + "".join(
            f",SO{n},{n},open,虚构公司\n" for n in range(6))
        self.orders["rows"] = 6
        self.orders["columns"]["甲方签约主体"] = {"type": "string"}
        self.assertEqual(self.run_gate(), [])
        self.assertEqual(self.found("warn"), [])
        self.files["orders.csv"] = self.files["orders.csv"].replace("\n,SO1", "\nx,SO1")
        self.assertEqual(self.run_gate(), [])
        self.assertEqual(self.found("warn"), ["undeclared_column"])

    def test_type_is_checked_next_to_an_enum(self):
        self.files["orders.csv"] = "no,amount,status\nSO1,oops,1\nSO2,x,open\n"
        self.orders["columns"]["amount"] = {"type": "integer", "unit": "元", "enum": ["oops", 5],
                                            "code_table": "amount"}
        self.inventory["code_tables"]["amount"] = {"x": "5"}  # a legacy code is not a number
        self.assertEqual(self.run_gate(), ["invalid_value"])
        self.assertEqual([f["count"] for f in self.findings if f["check"] == "invalid_value"], [1])

    def test_a_type_alone_does_not_explain_codes(self):
        for spec, blocks in (({"type": "string"}, ["undeclared_codes"]),
                             ({"type": "integer", "unit": "none"}, ["undeclared_codes"]),
                             ({"type": "number", "unit": "米"}, [])):
            with self.subTest(spec):
                self.files["orders.csv"] = "no,amount,status\nSO1,1,3\nSO2,2,4\n"
                self.orders["columns"]["status"] = spec
                self.assertEqual(self.run_gate(), blocks)

    def test_code_tables(self):
        self.inventory["code_tables"]["status"]["2"] = "lost"  # not in the enum
        self.assertEqual(self.run_gate(), ["invalid_inventory"])
        self.inventory["code_tables"]["status"] = {"1": "open", "closed": "open"}
        self.assertEqual(self.run_gate(), ["invalid_inventory"])
        self.orders["columns"]["status"] = {"code_table": "nope"}
        self.assertEqual(self.run_gate(), ["invalid_inventory"])
        # Without an enum, the table's targets are the current values.
        self.inventory["code_tables"]["status"] = {"1": "open"}
        self.orders["columns"]["status"] = {"code_table": "status"}
        self.assertEqual(self.run_gate(), [])

    def test_top_level_keys_are_required(self):
        for key in ("data_scopes", "aliases", "code_tables"):
            with self.subTest(key):
                self.setUp()
                del self.inventory[key]
                self.assertIn("invalid_inventory", self.run_gate())

    def test_malformed_inventory_blocks_without_crashing(self):
        for changes in ({"extra": 1}, {"aliases": []}, {"data_scopes": ["company"]},
                        {"sources": []}, {"sources": {"orders.csv": "x"}}, {"code_tables": []},
                        {"not_included": {"x": ""}}, {"not_included": ["x"]},
                        {"code_tables": {"status": {"1": ["open"]}}}):
            with self.subTest(changes):
                self.setUp()
                self.inventory.update(changes)
                self.assertIn("invalid_inventory", self.run_gate())
        for columns in ([], {"no": "string"}, {"no": {"type": ["x"]}}, {"no": {"enum": "x"}},
                        {"no": {"code_table": ["x"]}}, {"no": {"typo": 1}}):
            with self.subTest(columns):
                self.setUp()
                self.orders["columns"] = columns
                self.assertIn("invalid_inventory", self.run_gate())

    def test_known_gaps_are_reported(self):
        self.inventory["not_included"] = {"orders before 2024": "system switched off"}
        self.assertEqual(self.run_gate(), [])
        self.assertIn("not_included", self.found("warn"))

    def fixture(self, name):
        with open(os.path.join(FIXTURES, "entry", name + ".json"), encoding="utf-8") as f:
            inventory = json.load(f)
        self.findings, _ = entry.check_entry(
            os.path.join(FIXTURES, "cross_examine", name), inventory, TODAY, CORE)

    def test_clean_sample_has_no_findings(self):
        self.fixture("clean")
        self.assertEqual(self.findings, [])

    def test_dirty_sample(self):
        self.fixture("dirty")
        blocks = [f for f in self.findings if f["severity"] == "block"]
        # Two ticket states that no document explains.
        self.assertEqual([(f["check"], f["column"], f["count"]) for f in blocks],
                         [("unexplained_code", "state", 30)])
        self.assertEqual(self.found("warn"), ["legacy_code", "legacy_code"]
                         + ["possible_codes"] * 3)
        self.assertEqual(self.found("info"), ["policy_by_date", "policy_by_date"])

    def cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            try:
                code = entry.main(["entry.py", *args])
            except SystemExit as e:
                code = e.code
        return code, out.getvalue()

    def test_command_line(self):
        data, inventory = os.path.join(EXAMPLE, "data"), os.path.join(EXAMPLE, "sources.json")
        code, out = self.cli(data, "--inventory", inventory)
        self.assertEqual((code, json.loads(out)["summary"]["block"]), (0, 0))
        dirty = os.path.join(FIXTURES, "cross_examine", "dirty")
        self.assertEqual(self.cli(dirty, "--inventory", inventory)[0], 1)
        self.assertEqual(self.cli(EXAMPLE, "--inventory", inventory)[0], 2)  # inside the data
        self.assertEqual(self.cli(data, "--inventory", inventory + "x")[0], 2)

    def test_counts_only_places_findings_next_to_a_missing_namesake(self):
        self.sources["orders.json"] = {**copy.deepcopy(self.orders)}
        with tempfile.TemporaryDirectory() as data:
            with open(os.path.join(data, "orders.csv"), "w", encoding="utf-8") as f:
                f.write("no,amount,status\nSO1,oops,open\nSO2,1\n")
            findings, _ = entry.check_entry(data, self.inventory, TODAY, CORE)
            report = entry.counts_only(data, self.inventory, findings)
        self.assertIn({"check": "invalid_value", "severity": "block", "file": 3, "columns": [2],
                       "count": 1}, report)
        self.assertIn({"check": "malformed_row", "severity": "block", "file": 3, "count": 1},
                      report)

    def test_counts_only_repeats_nothing_from_the_material(self):
        secret = "机密"
        with tempfile.TemporaryDirectory() as root:
            data, inventory = os.path.join(root, "data"), os.path.join(root, "sources.json")
            os.mkdir(data)
            for name, text in {
                    f"{secret}a.csv": f"no,{secret}状态,{secret}金额,币种\n{secret}1,{secret},3万,美元\n"
                                      f"合计：{secret},,1,\n{secret}\n",
                    f"{secret}b.csv": f"{secret},{secret}\n1,2\n", f"{secret}c.md": "",
                    f"{secret}d.pdf": "x", f"{secret}1.md": "A级2小时内响应",
                    f"{secret}2.md": "A级4小时内响应", f".{secret}": ""}.items():
                with open(os.path.join(data, name), "w", encoding="utf-8") as f:
                    f.write(text)
            document = {"origin": secret, "data_scope": secret, "effective_from": "2025-01-01"}
            with open(inventory, "w", encoding="utf-8") as f:
                json.dump({"data_scopes": {secret: secret}, "aliases": {secret: ""},
                           "code_tables": {secret: {"1": ""}}, "not_included": {secret: secret},
                           secret: 1, "sources": {
                    f"{secret}a.csv": {"data_scope": secret + "x", secret: 1, "rows": 9,
                                       "columns": {f"{secret}金额": {"type": "string"},
                                                   f"{secret}缺": {"type": "date"}}},
                    f"{secret}1.md": document, f"{secret}2.md": document,
                    f"{secret}e.md": {}}}, f)
            full = self.cli(data, "--inventory", inventory)
            code, out = self.cli(data, "--inventory", inventory, "--counts-only")
            self.assertIn(secret, full[1])
            self.assertNotIn(secret, json.dumps(json.loads(out), ensure_ascii=False))
            report = json.loads(out)
            self.assertEqual((code, report["summary"]), (1, json.loads(full[1])["summary"]))
            for f in report["findings"]:
                self.assertLessEqual(set(f), {"check", "severity", "file", "columns",
                                              "absent_columns", "count"})
            self.assertIn({"check": "amount_as_text", "severity": "block", "file": 3,
                           "columns": [3], "count": 2}, report["findings"])
            with open(inventory, "w", encoding="utf-8") as f:
                f.write(f'{{"{secret}": 1, "{secret}": 2}}')
            err = io.StringIO()
            with redirect_stderr(err), self.assertRaises(SystemExit):
                entry.main(["entry.py", data, "--inventory", inventory, "--counts-only"])
            self.assertNotIn(secret, err.getvalue())


if __name__ == "__main__":
    unittest.main()
