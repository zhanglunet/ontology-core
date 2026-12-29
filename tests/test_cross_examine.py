import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import cross_examine as cx


def write(tmp, name, text):
    with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
        f.write(text)


class CrossExamineTest(unittest.TestCase):
    def run_exam(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            return cx.cross_examine(tmp, today=date(2026, 12, 24))

    def checks(self, findings):
        return {f["check"] for f in findings}

    def test_unit_anomaly_and_cycle_and_future_date(self):
        sales = "order_no,buyer,item,sales,qty,amt,dt,status\n" + "\n".join(
            f"SO{i},Customer {i},P01,Staff A,1,{100000 + i},2025-01-0{(i % 9) + 1},1"
            for i in range(1, 12)) + "\nSO99,Customer 1,P01,Staff A,1,9.8,2027-03-01,1\n"
        staff = ("emp_no,name,dept,title,reports_to,email\n"
                 "E001,Staff A,Dept X,lead,Staff B,a@example.invalid\n"
                 "E002,Staff B,Dept X,lead,Staff A,b@example.invalid\n")
        findings = self.run_exam({"sales_2026.csv": sales, "staff_v2.csv": staff})
        self.assertTrue({"unit_anomaly", "reporting_cycle", "future_date"}
                        <= self.checks(findings))

    def test_duplicate_and_orphan_and_link_rate(self):
        cust = ("cust_code,cust_nm,industry,city,lvl,signed,owner\n"
                "C001,Acme Ltd,retail,City A,A,2024-01-01,E001\n"
                "CUST-001,Acme,retail,City A,B,2024-01-01,E001\n")
        sales = ("order_no,buyer,item,sales,qty,amt,dt,status\n"
                 "SO1,CUST-001,P01,Staff A,1,1000,2025-01-01,1\n"
                 "SO2,Ghost Customer,P01,Staff A,1,1000,2025-01-02,1\n")
        findings = self.run_exam({"cust_export.csv": cust, "sales_2026.csv": sales})
        self.assertIn("duplicate_entity", self.checks(findings))
        orphans = [f for f in findings if f["check"] == "orphan_reference"
                   and f["column"] == "buyer"]
        self.assertEqual(orphans[0]["count"], 1)
        rates = [f for f in findings if f["check"] == "link_rate"
                 and f["column"] == "buyer"]
        self.assertEqual((rates[0]["linked"], rates[0]["should"]), (1, 2))

    def test_policy_conflict(self):
        findings = self.run_exam({
            "policy-a.md": "A 级客户故障工单：2 小时内响应。退款审批上限 5 万元。\n",
            "policy-b.md": "A 级客户故障工单响应时限调整为 4 小时。退款审批上限调整为 10 万元。\n",
        })
        conflicts = [f for f in findings if f["check"] == "policy_conflict"]
        self.assertEqual({f["policy"] for f in conflicts},
                         {"response_hours[A]", "refund_limit_wan"})

    def by_check(self, findings, check):
        return [f for f in findings if f["check"] == check]

    def test_month_first_future_date_blocks(self):
        findings = self.run_exam({"contracts.csv": "contract_id,signed\nK1,12/31/2027\n"})
        self.assertEqual(self.by_check(findings, "future_date")[0]["count"], 1)

    def test_ambiguous_and_unparseable_dates_are_flagged(self):
        findings = self.run_exam({"contracts.csv": (
            "contract_id,signed\nK1,01/02/2026\nK2,02/02/2026\nK3,2026-02-30\nK4,soon\n")})
        # 02/02 reads the same either way, so only K1 is ambiguous.
        self.assertEqual(self.by_check(findings, "ambiguous_date")[0]["count"], 1)
        self.assertEqual(self.by_check(findings, "unparseable_date")[0]["count"], 2)
        self.assertNotIn("future_date", self.checks(findings))

    PRODUCTS = "sku,prod_nm,off_date\nP01,Widget,2026-03-15\n"

    def test_discontinued_checks_every_order_table(self):
        findings = self.run_exam({
            "products.csv": self.PRODUCTS,
            "sales_01.csv": "order_no,item,dt\nSO1,P01,2026-06-01\n",
            "sales_02.csv": "order_no,item,dt\nSO2,P01,2026-01-01\n"})
        self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 1)

    def test_discontinued_supports_column_aliases(self):
        findings = self.run_exam({
            "products.csv": "product_id,product_name,off_date\nP01,Widget,2026-03-15\n",
            "orders.csv": "order_id,product_id,order_date\nO1,P01,2026-06-01\n"})
        self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 1)

    def test_discontinued_ambiguous_order_date_warns(self):
        findings = self.run_exam({
            "products.csv": self.PRODUCTS,
            "sales.csv": "order_no,item,dt\nSO1,P01,01/06/2026\n"})
        self.assertNotIn("discontinued_violation", self.checks(findings))
        self.assertEqual(self.by_check(findings, "discontinued_unverified")[0]["count"], 1)

    def test_discontinued_matches_orders_by_product_name(self):
        findings = self.run_exam({
            "products.csv": self.PRODUCTS,
            "sales.csv": "order_no,item,dt\nSO1,Widget,2026-06-01\nSO2,P01,2026-06-01\n"})
        self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 2)

    def test_product_name_that_looks_like_another_code(self):
        for name in ("365", "P365"):
            products = ("sku,prod_nm,off_date\n"
                        f"P365,Widget,2026-03-15\nP02,{name},2026-12-01\n")
            # A code column means the code.
            findings = self.run_exam({
                "products.csv": products,
                "orders.csv": "order_id,product_id,order_date\nO1,P365,2026-06-01\n"})
            self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 1)
            # A free-form item may mean either product: flag, do not pick one.
            findings = self.run_exam({
                "products.csv": products,
                "sales.csv": f"order_no,item,dt\nSO1,{name},2026-06-01\nSO2,{name},2026-12-20\n"})
            self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 1)
            self.assertEqual(self.by_check(findings, "discontinued_unverified")[0]["count"], 1)

    def test_conflicting_off_dates_are_flagged(self):
        findings = self.run_exam({
            "products.csv": "sku,off_date\nP01,2026-03-15\nP-01,2026-12-01\n",
            "sales.csv": "order_no,item,dt\nSO1,P01,2026-06-01\n"})
        self.assertEqual(self.by_check(findings, "discontinued_unverified")[0]["count"], 1)

    def test_item_that_may_be_an_active_product_is_unverified(self):
        findings = self.run_exam({
            "products.csv": "sku,prod_nm,off_date\nP01,P02,2026-03-15\nP02,Current,\n",
            "sales.csv": "order_no,item,dt\nSO1,P02,2026-06-01\n"})
        self.assertNotIn("discontinued_violation", self.checks(findings))
        self.assertEqual(self.by_check(findings, "discontinued_unverified")[0]["count"], 1)

    def test_blank_off_date_on_duplicate_row_does_not_hide_violation(self):
        findings = self.run_exam({
            "products.csv": "sku,off_date\nP01,2026-03-15\nP-01,\n",
            "sales.csv": "order_no,item,dt\nSO1,P01,2026-06-01\n"})
        self.assertEqual(self.by_check(findings, "discontinued_violation")[0]["count"], 1)

    def test_manager_id_means_the_code(self):
        findings = self.run_exam({
            "staff.csv": "emp_no,name,manager_id\nE001,E002,E002\nE002,Bob,\n"})
        self.assertNotIn("reporting_cycle", self.checks(findings))

    def test_code_variant_with_space_is_a_duplicate(self):
        findings = self.run_exam({
            "customers.csv": "cust_code,cust_nm\nC012,Acme\nC 012,Acme Group\n"})
        self.assertEqual([f["column"] for f in self.by_check(findings, "duplicate_entity")],
                         ["cust_code"])

    def test_policy_tier_after_keyword(self):
        findings = self.run_exam({"a.md": "A级客户响应时限为2小时。",
                                  "b.md": "响应时限：A级客户4小时。"})
        self.assertEqual([f["policy"] for f in self.by_check(findings, "policy_conflict")],
                         ["response_hours[A]"])
        findings = self.run_exam({"a.md": "A级客户响应时限为2小时。",
                                  "b.md": "响应时限：B级客户4小时。"})
        self.assertNotIn("policy_conflict", self.checks(findings))

    def test_code_only_entity_tables_are_indexed(self):
        findings = self.run_exam({
            "products.csv": "sku,price\nP01,100\n",
            "staff.csv": "emp_no,manager_id\nE001,\nE002,E001\n",
            "sales.csv": "order_no,item,sales\nSO1,P01,E002\nSO2,P99,E002\n"})
        orphans = self.by_check(findings, "orphan_reference")
        self.assertEqual([(f["column"], f["count"]) for f in orphans], [("item", 1)])

    def test_code_only_table_does_not_hide_orphans(self):
        findings = self.run_exam({
            "customers.csv": "customer_id,company_name\nC1,Acme\n",
            "customer_payments.csv": "customer_id,amount\nC1,5\nC9,5\n",
            "orders.csv": "order_id,customer_id,company_name\nO1,C9,Ghost\n"})
        self.assertEqual(self.by_check(findings, "orphan_reference")[0]["count"], 1)

    def test_repeated_references_are_not_duplicates(self):
        findings = self.run_exam({
            "customers.csv": "customer_id,company_name\nC1,Acme\n",
            "orders.csv": "order_id,customer_id,amount_cny\nO1,C1,5\nO2,C1,6\n",
            "payments.csv": "payment_id,customer_id\nX1,C1\nX2,C1\n"})
        self.assertNotIn("block", {f["severity"] for f in findings})

    def test_code_only_duplicates_still_block(self):
        findings = self.run_exam({"products.csv": "sku,price\nP01,1\nP01,2\n"})
        self.assertIn("duplicate_entity", self.checks(findings))

    def test_reporting_cycle_without_name_column(self):
        for col in ("reports_to", "manager_id"):
            findings = self.run_exam({
                "staff.csv": f"emp_no,{col}\nE001,E002\nE002,E001\nE003,E001\n"})
            self.assertEqual(self.by_check(findings, "reporting_cycle")[0]["cycle"],
                             ["E001", "E002", "E001"])

    def test_reporting_cycle_by_code_with_names(self):
        findings = self.run_exam({
            "staff.csv": "emp_no,name,reports_to\nE001,Ann,E002\nE002,Bob,E001\n"})
        self.assertEqual(self.by_check(findings, "reporting_cycle")[0]["cycle"],
                         ["Ann", "Bob", "Ann"])

    def test_reports_to_without_identity_is_flagged(self):
        findings = self.run_exam({"staff.csv": "dept,reports_to\nX,Y\n"})
        self.assertIn("reporting_cycle_unchecked", self.checks(findings))


class FixtureTest(unittest.TestCase):
    """The 12-trap dirty sample and the clean sample; see the fixtures README."""

    ROOT = os.path.join(os.path.dirname(__file__), "fixtures", "cross_examine")

    @classmethod
    def setUpClass(cls):
        # Pinned: trap 8 has a "future" date of 2027-03-01.
        cls.dirty, cls.clean = (
            cx.cross_examine(os.path.join(cls.ROOT, name), today=date(2026, 12, 24))
            for name in ("dirty", "clean"))

    def values(self, check, key, severity="block"):
        return {(f.get("table"), f.get("column")): f[key] for f in self.dirty
                if f["check"] == check and f["severity"] == severity}

    def test_trap_01_link_rates(self):
        rates = {(f["table"], f["column"]): (f["linked"], f["should"])
                 for f in self.dirty if f["check"] == "link_rate"}
        self.assertEqual(rates, {
            ("sales_2026", "buyer"): (93, 96), ("sales_2026", "item"): (88, 96),
            ("sales_2026", "sales"): (96, 96), ("support_cases", "cust"): (73, 73),
            ("support_cases", "assignee"): (72, 73),
            ("support_cases", "ref_order"): (43, 45)})

    def test_traps_02_03_duplicates(self):
        # cust_nm finds 5 of 6: 虚构客户12（集团） only matches by code.
        self.assertEqual(self.values("duplicate_entity", "extra_rows"), {
            ("cust_export", "cust_nm"): 5, ("cust_export", "cust_code"): 6,
            ("staff_v2", "name"): 2, ("staff_v2", "emp_no"): 2})

    def test_traps_04_12_renames_and_synonyms(self):
        variants = [f["variants"] for f in self.dirty if f["check"] == "synonym_or_rename"]
        self.assertCountEqual(variants, [
            ["零售", "商超"], ["支持部", "客户成功部"], ["星野产品04号（旧款）"]])

    def test_trap_05_reporting_cycle(self):
        self.assertEqual(self.values("reporting_cycle", "cycle"),
                         {("staff_v2", None): ["员工01", "员工02", "员工01"]})

    def test_trap_06_unit_mixing(self):
        self.assertEqual(self.values("unit_anomaly", "count"), {("sales_2026", "amt"): 18})

    def test_trap_07_enum_drift(self):
        self.assertEqual(set(self.values("enum_drift", "systems", "warn")), {
            ("sales_2026", "status"), ("support_cases", "prio"), ("support_cases", "state")})

    def test_trap_08_dates(self):
        date_cols = {("sales_2026", "dt"), ("support_cases", "created")}
        self.assertEqual(set(self.values("date_format_mixing", "formats", "warn")), date_cols)
        self.assertEqual(set(self.values("ambiguous_date", "count", "warn")), date_cols)
        self.assertEqual(self.values("future_date", "count"), {("sales_2026", "dt"): 1})

    def test_trap_09_orphans(self):
        # item: the 8 orders for the legacy product name, not linked by guess.
        self.assertEqual(self.values("orphan_reference", "count"), {
            ("sales_2026", "buyer"): 3, ("sales_2026", "item"): 8,
            ("support_cases", "assignee"): 1, ("support_cases", "ref_order"): 2})

    def test_trap_10_discontinued(self):
        self.assertEqual(self.values("discontinued_violation", "count"), {(None, None): 6})

    def test_trap_11_policy_conflicts(self):
        policies = {f["policy"]: set(f["values"]) for f in self.dirty
                    if f["check"] == "policy_conflict"}
        self.assertEqual(policies, {"response_hours[A]": {"2", "4"},
                                    "refund_limit_wan": {"5", "10"}})

    def test_clean_sample_has_no_false_positives(self):
        self.assertEqual([f for f in self.clean if f["severity"] != "info"], [])
        rates = [f["rate"] for f in self.clean if f["check"] == "link_rate"]
        self.assertEqual(rates, [1.0] * 6)


class LoadRecordTest(unittest.TestCase):
    """--load-json: partial loads and unread documents. Records are fictional."""

    ROOT = FixtureTest.ROOT
    PARTIAL = os.path.join(ROOT, "load-partial.json")
    UNREAD = "2 of 5 documents weren't read"

    def load_findings(self, record):
        """What a load record adds to the clean sample, which has no problems."""
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "load.json", json.dumps(record))
            findings = cx.cross_examine(os.path.join(self.ROOT, "clean"),
                                        os.path.join(tmp, "load.json"),
                                        today=date(2026, 12, 24))
        return [f for f in findings if f["severity"] != "info"]

    def test_complete_load_passes(self):
        self.assertEqual(self.load_findings({"status": "succeeded", "jobs": [
            {"name": "tables"}, {"name": "documents", "error": ""}]}), [])

    def test_load_that_did_not_succeed_blocks(self):
        for status in ("partial", "failed", "running"):
            with self.subTest(status):
                findings = self.load_findings({"status": status, "jobs": []})
                self.assertEqual([(f["check"], f["severity"], f["status"]) for f in findings],
                                 [("partial_load", "block", status)])

    def test_partial_load_quotes_the_job_errors(self):
        findings = self.load_findings({"status": "partial", "jobs": [
            {"error": "orders: 3 rows rejected"}, {"name": "tables"},
            {"error": "tickets: timed out"}]})
        # Neither error is about documents, so the read rate is not in question.
        self.assertEqual([f["check"] for f in findings], ["partial_load"])
        self.assertIn("orders: 3 rows rejected", findings[0]["detail"])
        self.assertIn("tickets: timed out", findings[0]["detail"])

    def test_unread_documents_block_even_if_the_load_claims_success(self):
        for error in (self.UNREAD, "policy.md was not read"):
            with self.subTest(error):
                findings = self.load_findings({"status": "succeeded", "jobs": [{"error": error}]})
                self.assertEqual([(f["check"], f["severity"], f["error"]) for f in findings],
                                 [("document_read_rate", "block", error)])

    def test_each_job_with_unread_documents_is_reported(self):
        findings = self.load_findings({"status": "partial", "jobs": [
            {"error": self.UNREAD}, {"error": "orders: 3 rows rejected"},
            {"error": "policy.md was not read"}]})
        self.assertEqual([f["error"] for f in findings if f["check"] == "document_read_rate"],
                         [self.UNREAD, "policy.md was not read"])

    def test_missing_status_is_not_success(self):
        for record in ({}, {"jobs": []}, {"status": None}, {"status": ""},
                       {"jobs": [{"error": "tickets: timed out"}]}):
            with self.subTest(record):
                self.assertEqual([(f["check"], f["severity"]) for f in self.load_findings(record)],
                                 [("partial_load", "block")])

    def test_failed_job_blocks_even_if_the_load_claims_success(self):
        for job, reason in (({"error": "tickets: timed out"}, "tickets: timed out"),
                            ({"error": "1 document could not be read"}, "could not be read"),
                            ({"error": {"code": 7}}, '{"code": 7}'),
                            ({"status": "failed"}, "job 2 has status 'failed'"),
                            ({"status": None}, "job 2 has status None")):
            with self.subTest(job):
                findings = self.load_findings({"status": "succeeded", "jobs": [
                    {"status": "succeeded"}, job]})
                self.assertEqual([(f["check"], f["severity"]) for f in findings],
                                 [("partial_load", "block")])
                self.assertIn(reason, findings[0]["detail"])

    def test_record_that_cannot_be_understood_blocks(self):
        for text in (b"", b"{bad", b"[]", b"null", b'"succeeded"', b"\xff",
                     b'{"status": "succeeded", "jobs": null}',
                     b'{"status": "succeeded", "jobs": {"error": "x"}}',
                     b'{"status": "succeeded", "jobs": ["failed"]}',
                     b'{"status": "partial", "status": "succeeded"}'):
            with self.subTest(text), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "load.json")
                with open(path, "wb") as f:
                    f.write(text)
                out = []
                cx.check_load(path, out)
                self.assertEqual([(f["check"], f["severity"]) for f in out],
                                 [("invalid_load_record", "block")])

    def test_missing_record_file_is_a_usage_error(self):
        # An empty path is what an unset shell variable leaves behind.
        for path in ("", os.path.join(self.ROOT, "no-such-load.json")):
            with self.subTest(path), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as caught:
                cx.main(["cross_examine.py", os.path.join(self.ROOT, "clean"),
                         "--load-json", path])
            self.assertEqual(caught.exception.code, 2)

    def test_dirty_sample_with_its_load_record(self):
        dirty = os.path.join(self.ROOT, "dirty")
        without, with_load = (cx.cross_examine(dirty, load, today=date(2026, 12, 24))
                              for load in (None, self.PARTIAL))
        added = [f for f in with_load if f not in without]
        self.assertEqual([(f["check"], f["severity"]) for f in added],
                         [("partial_load", "block"), ("document_read_rate", "block")])
        self.assertEqual(len(with_load), len(without) + 2)

    def test_command_line_exit_code(self):
        command = ["cross_examine.py", os.path.join(self.ROOT, "clean")]
        for extra, code in (([], 0), (["--load-json", self.PARTIAL], 1)):
            with self.subTest(extra), redirect_stdout(io.StringIO()):
                self.assertEqual(cx.main(command + extra), code)


class ReadingTest(unittest.TestCase):
    def examine(self, files, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                write(tmp, name, text)
            return cx.examine(tmp, today=date(2026, 12, 24), **kw)

    def checks(self, files):
        return {f["check"]: f["severity"] for f in self.examine(files)[0]}

    def test_nothing_to_check_is_not_a_pass(self):
        self.assertEqual(self.checks({}), {"nothing_examined": "block"})
        self.assertEqual(self.checks({"notes.md": "hello"}), {"nothing_examined": "block"})
        self.assertEqual(self.checks({"x.csv": "foo,bar\n1,2\n"}),
                         {"table_unchecked": "warn", "nothing_examined": "block"})
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            self.assertEqual(cx.main(["cross_examine.py", tmp]), 1)

    def test_unread_and_malformed_files_block(self):
        good = {"contracts.csv": "contract_id,signed\nK1,2026-01-01\n"}
        self.assertEqual(self.checks(good), {})
        for name, text in (("a.xlsx", "x"), ("a.json", "{bad"), ("a.json", '{"a": 1}')):
            self.assertEqual(self.checks({**good, name: text}), {"unread_file": "block"})
        self.assertEqual(self.checks({**good, "a.csv": "contract_id,signed\nK0,2026-01-01\nK1\n"}),
                         {"malformed_row": "block"})
        self.assertEqual(self.checks({**good, "a.csv": "contract_id,signed\n"}),
                         {"empty_table": "warn"})

    def test_json_tables(self):
        rows = [{"contract_id": 1}, {"contract_id": 2, "signed": "2027-01-01", "x": None}]
        for name, text in (("c.json", json.dumps(rows)),
                           ("c.jsonl", "\n".join(map(json.dumps, rows)))):
            self.assertEqual(self.checks({name: text}), {"future_date": "block"})

    def test_repeated_keys_and_columns_block(self):
        good = {"contracts.csv": "contract_id,signed\nK1,2026-01-01\n"}
        record = '{"signed": "2099-01-01", "signed": "2026-01-01"}'
        for name, text in (("a.json", f"[{record}]"), ("a.jsonl", record),
                           ("a.csv", "signed,signed\n2099-01-01,2026-01-01\n")):
            self.assertEqual(self.checks({**good, name: text}), {"unread_file": "block"})

    def test_same_stem_does_not_hide_a_table(self):
        _, coverage = self.examine({"c.csv": "signed\n2026-01-01\n",
                                    "c.json": '[{"signed": "2026-01-01"}]'})
        self.assertEqual(set(coverage["tables"]), {"c.csv", "c.json"})

    def test_excel_byte_order_mark(self):
        self.assertEqual(self.checks({"c.csv": "\ufeffsigned\n2027-01-01\n"}),
                         {"future_date": "block"})

    def test_timestamps(self):
        for v in ("2026-12-20T13:35:21+00:00", "2026-12-20T13:35:21.5Z", "2026-12-20 13:35",
                  "2026-12-20T13:35:21+0800"):
            self.assertEqual(self.checks({"m.csv": f"created_at\n{v}\n2026-01-01\n"}), {}, v)
        self.assertEqual(self.checks({"m.csv": "created_at\n2099-01-01T00:00:00Z\n"}),
                         {"future_date": "block"})
        self.assertEqual(self.checks({"m.csv": "created_at\n2026-01-01T25:00:00Z\n"}),
                         {"unparseable_date": "warn"})

    def test_known_column_name_is_not_coverage(self):
        self.assertEqual(self.checks({"orders.csv": "order_id\nO1\nO1\n"}),
                         {"table_unchecked": "warn", "nothing_examined": "block"})
        self.assertEqual(self.checks({"p.csv": "price\n1\n"}),
                         {"table_unchecked": "warn", "nothing_examined": "block"})

    def test_numbers_that_cannot_be_read_are_reported(self):
        amounts = "".join(f"{100 + n}\n" for n in range(12))
        self.assertEqual(self.checks({"c.csv": f"amount\n{amounts}"}), {})
        self.assertEqual(self.checks({"c.csv": f"amount\n{amounts}18.6万\n"}),
                         {"unparseable_number": "warn"})

    def test_coverage_lists_unchecked_documents(self):
        _, coverage = self.examine({"a.md": "付款期限为 30 天", "b.md": "响应时限 4 小时"})
        self.assertEqual(coverage["unchecked_documents"], ["a.md"])

    def test_coverage_lists_unchecked_columns(self):
        _, coverage = self.examine({"c.csv": "signed,colour\n2026-01-01,red\n"})
        self.assertEqual(coverage["tables"]["c"]["unchecked_columns"], ["colour"])


class DeclaredChecksTest(unittest.TestCase):
    PERSON = "urn:onto:core:Person:p-1"
    MODEL = {"entities": {"Note": {
        "attributes": {"kind": {"enum": ["rule", "fact"]}},
        "relations": {"about": "core:Person", "supersedes": "Note"}}}}
    FIELDS = {"evidence": "source", "recorded_at": "made", "about_ref": "about_text",
              "data_scope": {"column": "group", "blank_means": "whole team"}}

    def row(self, n, **changes):
        return {"id": f"n{n}", "kind": "rule", "source": "minutes", "made": "2026-12-01T08:00:00Z",
                "version": 1, "group": None, "about": self.PERSON, "about_text": None,
                "supersedes": None, **changes}

    def examine(self, rows, people=("p-1",), fields=None, table="notes", model=None,
                data_table="notes"):
        mappings = {"Note": {"table": table, "fields": fields or self.FIELDS}}
        files = {f"{data_table}.json": rows}
        if people is not None:
            mappings["core:Person"] = {"table": "people", "fields": {"id": "pid"}}
            files["people.json"] = [
                {"pid": p, "evidence": "hr", "recorded_at": "2026-01-01", "version": 1,
                 "data_scope": "team", "member_of": ""} for p in people]
        for name in (model or self.MODEL)["entities"]:
            mappings.setdefault(name, {})
        ontology = {
            "manifest.json": {"namespace": "demo", "core_version": "0.1.0", "owner": "o",
                              "data_scope": {"visibility": "team"}},
            "model.json": model or self.MODEL, "mappings.json": {"mappings": mappings},
            "capabilities.json": {}, "aliases.json": {},
            "probes.json": {"probes": [{"question": "q", "expect": "a"}]}}
        with tempfile.TemporaryDirectory() as data, tempfile.TemporaryDirectory() as onto:
            for folder, docs in ((data, files), (onto, ontology)):
                for name, doc in docs.items():
                    write(folder, name, json.dumps(doc))
            return cx.cross_examine(data, today=date(2026, 12, 24), ontology_dir=onto)

    def problems(self, *args, **kw):
        return {f["check"]: f["severity"] for f in self.examine(*args, **kw)
                if f["severity"] != "info"}

    def link(self, findings, column="about"):
        return next(f for f in findings if f["check"] == "link_rate" and f["column"] == column)

    def test_clean_rows_pass(self):
        rows = [self.row(1), self.row(2, supersedes="n1"),
                self.row(3, supersedes="urn:onto:demo:Note:n2")]
        self.assertEqual(self.problems(rows), {})
        self.assertEqual(self.link(self.examine(rows))["rate"], 1)

    def test_each_planted_error_blocks(self):
        for changes, check in (
                ({"made": "2099-01-01T00:00:00Z"}, "future_date"),
                ({"id": "n1"}, "duplicate_id"), ({"id": ""}, "missing_id"),
                ({"id": "not valid!"}, "invalid_id"),
                ({"id": "urn:onto:core:Person:123"}, "invalid_id"),
                ({"supersedes": "urn:onto:other:Note:n1"}, "invalid_reference"),
                ({"supersedes": "gone"}, "orphan_reference"),
                ({"source": ""}, "missing_envelope"),
                ({"kind": "banana"}, "undeclared_value"),
                ({"about": "Some Name"}, "invalid_reference"),
                ({"about": "urn:onto:core:Project:p-1"}, "invalid_reference"),
                ({"about": "urn:onto:core:Person:nobody"}, "orphan_reference")):
            with self.subTest(changes):
                rows = [self.row(i) for i in range(1, 10)] + [self.row(10, **changes)]
                self.assertEqual(self.problems(rows).get(check), "block")

    def test_unverified_references_are_not_counted_as_linked(self):
        findings = self.examine([self.row(1)], people=None)
        link = self.link(findings)
        self.assertEqual((link["linked"], link["unverified"], link["rate"]), (0, 1, None))
        self.assertIn("unverified_reference", {f["check"] for f in findings})
        rows = [self.row(1), self.row(2, about="", about_text="A"),
                self.row(3, about="", about_text="B")]
        self.assertEqual(self.link(self.examine(rows, people=None))["severity"], "block")

    def test_declared_relation_replaces_the_built_in_guess(self):
        row = self.row(1, assignee_id=self.PERSON)
        del row["about"]
        fields = {**self.FIELDS, "about": "assignee_id"}
        self.assertEqual(self.problems([row], fields=fields, table="tickets",
                                       data_table="tickets"), {})
        row["assignee_id"] = "urn:onto:core:Person:gone"
        findings = self.examine([row], fields=fields, table="tickets", data_table="tickets")
        self.assertEqual(sum(f["check"] == "orphan_reference" for f in findings), 1)

    def test_raw_references_without_an_id_column(self):
        row = self.row(1, about_text="Someone")
        del row["about"]
        self.assertEqual(self.problems([row]), {
            "field_unchecked": "warn", "unresolved_reference": "warn", "link_rate": "block"})

    def test_empty_registry_makes_references_orphans(self):
        self.assertEqual(self.problems([self.row(1)], people=()), {
            "empty_table": "warn", "orphan_reference": "block", "link_rate": "block"})

    def test_core_type_in_another_namespace(self):
        other = "urn:onto:hr:Person:p-9"
        rows = [self.row(1, about=other)]
        self.assertEqual(self.problems(rows), {"unverified_reference": "warn"})
        self.assertEqual(self.problems(rows, people=("p-1", other)), {})

    def test_link_rate_shows_what_the_denominator_leaves_out(self):
        link = self.link(self.examine([
            self.row(1), self.row(2, about="", about_text="Someone"), self.row(3, about="")]))
        self.assertEqual((link["linked"], link["should"], link["blank"]), (1, 2, 1))
        self.assertEqual(link["severity"], "warn")

    def test_blank_needs_a_declared_meaning(self):
        fields = {**self.FIELDS, "data_scope": "group"}
        self.assertEqual(self.problems([self.row(1)], fields=fields),
                         {"missing_envelope": "block"})

    def test_missing_columns_and_tables_are_flagged(self):
        rows = [self.row(1)]
        del rows[0]["kind"], rows[0]["version"]
        self.assertEqual(self.problems(rows),
                         {"missing_envelope": "block", "field_unchecked": "warn"})
        self.assertEqual(self.problems([self.row(1)], table="other", people=None),
                         {"entity_unchecked": "warn", "nothing_examined": "block",
                          "table_unchecked": "warn"})

    def test_inherited_relations_are_checked(self):
        model = {"entities": {"Note": {"extends": "core:Document"}}}
        fields = {**self.FIELDS, "authored_by": "about"}
        del fields["about_ref"]
        findings = self.examine([self.row(1, about="urn:onto:core:Person:x")],
                                fields=fields, model=model)
        self.assertIn("orphan_reference", {f["check"] for f in findings})

    def test_invalid_ontology_blocks(self):
        self.assertEqual(self.problems([self.row(1)], model={"entities": {"Note": {
            "relations": {"x": "Nope"}}}}).get("invalid_ontology"), "block")

    def attribute(self, spec, values, column="odd_name"):
        """The problems of a column the tool has no built-in knowledge of."""
        model = {"entities": {"Note": {"attributes": {column: spec},
                                       "relations": self.MODEL["entities"]["Note"]["relations"]}}}
        rows = [self.row(n, **{column: v}) for n, v in enumerate(values, 1)]
        for r in rows:
            del r["kind"]
        return self.problems(rows, model=model)

    def test_declared_types_are_checked_whatever_the_column_is_called(self):
        amount = {"type": "number", "unit": "元"}
        plain = [100000 + n for n in range(12)]
        for spec, values, expected in (
                (amount, plain, {}),
                (amount, plain + [18.6], {"unit_anomaly": "block"}),
                (amount, [18.6] * 11 + [186000], {"unit_anomaly": "block"}),
                (amount, plain + [-100000], {"negative_value": "warn"}),
                (amount, plain + [-18.6], {"negative_value": "warn", "unit_anomaly": "block"}),
                (amount, plain + [0], {"zero_value": "warn"}),
                (amount, [0] * 6 + [100] * 4, {"zero_value": "warn"}),
                (amount, [0, 100], {"zero_value": "warn", "unit_unchecked": "warn"}),
                (amount, plain + [""], {"missing_value": "warn"}),
                (amount, plain + ["18.6万"], {"invalid_value": "block"}),
                (amount, plain + ["nan"], {"invalid_value": "block"}),
                (amount, [1, 100000], {"unit_unchecked": "warn"}),
                ({"type": "number", "unit": "none"}, plain + [1], {}),
                ({"type": "integer", "unit": "none"}, [1, 2.5], {"invalid_value": "block"}),
                ({"type": "number", "unit": "none"}, [".5", "-.25", "1.", "+2", "1e3"], {}),
                ({"type": "number", "unit": "none"}, ["."], {"invalid_value": "block"}),
                ({"type": "boolean"}, [True, "False", ""], {}),
                ({"type": "boolean"}, ["maybe"], {"invalid_value": "block"}),
                ({"type": "date"}, ["2026-01-01"], {}),
                ({"type": "date"}, ["2031-01-01"], {"future_date": "block"}),
                ({"type": "date"}, ["soon"], {"unparseable_date": "warn"}),
                ({"type": "date", "future": True}, ["2031-01-01"], {}),
                ({"type": "string", "unique": True}, ["H1", "H2", "", ""], {}),
                ({"unique": True}, ["H1", "H1"], {"duplicate_value": "block"})):
            with self.subTest(spec=spec, values=values[-2:]):
                self.assertEqual(self.attribute(spec, values), expected)

    def dated(self, *pairs):
        """The findings for (made, due) pairs, due declared not to be before made."""
        model = {"entities": {"Note": {"attributes": {
            "made": {"type": "date"},
            "due": {"type": "date", "future": True, "not_before": "made"}},
            "relations": self.MODEL["entities"]["Note"]["relations"]}}}
        rows = [self.row(n, made=a, due=b) for n, (a, b) in enumerate(pairs, 1)]
        for r in rows:
            del r["kind"]
        return self.examine(rows, model=model)

    def test_dates_in_the_wrong_order_block(self):
        def wrong(*pairs):
            return [(f["severity"], f["column"], f["rows"]) for f in self.dated(*pairs)
                    if f["check"] == "date_order"]
        self.assertEqual(wrong(("2026-01-05", "2026-01-05"), ("2026-01-05", "2099-01-01"),
                               ("2026-01-05", "2026-01-04"), ("", "2026-01-01"),
                               ("2026-01-05", ""), ("2026-02-30", "2026-01-01")),
                         [("block", "due", [3])])
        # 03/04/2026 is 3 April or 4 March: only a date before both is wrong.
        self.assertEqual(wrong(("03/04/2026", "2026-03-20"), ("03/04/2026", "2026-03-01")),
                         [("block", "due", [2])])

    def test_findings_say_which_rows(self):
        model = {"entities": {"Note": {"attributes": {"fee": {"type": "number", "unit": "元"},
                                                      "stage": {"enum": ["open"]}},
                                       "relations": self.MODEL["entities"]["Note"]["relations"]}}}
        values = [100000 + n for n in range(12)] + [18.6, -5000, 0, ""]
        rows = [self.row(n, fee=v, stage="" if n == 2 else "open")
                for n, v in enumerate(values, 1)]
        for r in rows:
            del r["kind"]
        found = {(f["check"], f["column"]): (f["severity"], f["rows"])
                 for f in self.examine(rows, model=model) if "rows" in f}
        self.assertEqual(found, {("unit_anomaly", "fee"): ("block", [13]),
                                 ("negative_value", "fee"): ("warn", [14]),
                                 ("zero_value", "fee"): ("warn", [15]),
                                 ("missing_value", "fee"): ("warn", [16]),
                                 ("missing_value", "stage"): ("info", [2])})

    def test_planned_dates_may_use_a_built_in_column_name(self):
        self.assertEqual(self.attribute({"type": "date", "future": True}, ["2031-01-01"],
                                        column="signed"), {})

    def test_declaration_replaces_the_guess_from_the_column_name(self):
        plain = [100000 + n for n in range(12)]
        for column, spec, values in (
                ("amount", {"type": "number", "unit": "none"}, plain + [1]),
                ("price", {"type": "string"}, ["on request"]),
                ("signed", {"type": "string"}, ["2031-01-01", "by the board"]),
                ("status", {"enum": ["1", "done"]}, ["1", "done"])):
            with self.subTest(column):
                self.assertEqual(self.attribute(spec, values, column=column), {})
        self.assertEqual(self.attribute({"type": "number", "unit": "元"}, plain + [1],
                                        column="amount"), {"unit_anomaly": "block"})

    def test_columns_no_check_looked_at_are_reported(self):
        self.assertEqual(self.attribute({}, ["x"]), {"column_unchecked": "warn"})
        self.assertEqual(self.attribute({"type": "string"}, ["x"]), {})
        self.assertEqual(self.problems([self.row(1, extra="x")]), {"column_unchecked": "warn"})

    def test_relation_accepts_types_that_extend_its_target(self):
        model = {"entities": {**self.MODEL["entities"],
                              "Chore": {"extends": "core:Task"}, "SubChore": {"extends": "Chore"},
                              "Other": {}}}
        model["entities"]["Note"] = {**model["entities"]["Note"], "relations": {
            "about": "core:Task", "supersedes": "Note"}}
        for urn, expected in (
                ("urn:onto:demo:SubChore:1", {"unverified_reference": "warn"}),
                ("urn:onto:demo:Other:1", {"invalid_reference": "block", "link_rate": "block"}),
                # Only that repository knows what its own type extends.
                ("urn:onto:meeting:ActionItem:1", {"unverified_reference": "warn"}),
                ("urn:onto:meeting:Person:1", {"invalid_reference": "block",
                                               "link_rate": "block"})):
            with self.subTest(urn):
                self.assertEqual(self.problems([self.row(1, about=urn)], model=model,
                                               people=None), {**expected, "entity_unchecked": "warn"})


if __name__ == "__main__":
    unittest.main()
