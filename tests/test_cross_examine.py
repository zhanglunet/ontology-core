import os
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
