"""資金繰り表（#10）。他のテストのデータと重ならないよう、金額は前後の差で確かめる。"""

from datetime import date

import frappe
from frappe.utils import getdate

from japan_compliance.jp_core.company import account_by_number
from japan_compliance.jp_form.report.jp_cash_flow_plan import jp_cash_flow_plan as cf
from japan_compliance.tests.test_invoice_tax import A, JPTaxTestCase, make_pi, make_si
from japan_compliance.tests.test_tax_summary import make_je

FROM, TO = "2028-01-01", "2028-03-31"  # 会社A の登録済みの会計年度の中


def report(compare=1, periodicity="月次"):
	_columns, data, _msg, chart = cf.execute({"company": A, "from_date": FROM, "to_date": TO, "periodicity": periodicity,
		"compare": compare})
	return {r.key: r for r in data}, chart


def delta(after, before, key, column):
	return (after[key].get(column) or 0) - (before[key].get(column) or 0)


def item(**kw):
	values = {"doctype": "JP Cash Flow Item", "company": A, "title": "テスト家賃", "category": "経常支出", "amount": 100000,
		"frequency": "毎月", "day_of_month": 25, "start_date": "2028-01-01"}
	values.update(kw)
	return frappe.get_doc(values).insert()


class TestPeriods(JPTaxTestCase):
	def test_periods(self):
		months = cf.make_periods(date(2028, 5, 15), date(2028, 7, 10), "月次")
		self.assertEqual([(str(s), str(e)) for s, e, _ in months],
			[("2028-05-15", "2028-05-31"), ("2028-06-01", "2028-06-30"), ("2028-07-01", "2028-07-10")])
		weeks = cf.make_periods(date(2028, 5, 3), date(2028, 5, 20), "週次")  # 2028-05-03 は水曜
		self.assertEqual([(str(s), str(e)) for s, e, _ in weeks],
			[("2028-05-03", "2028-05-07"), ("2028-05-08", "2028-05-14"), ("2028-05-15", "2028-05-20")])

	def test_occurrences(self):
		d = frappe._dict
		start, end = date(2028, 1, 1), date(2028, 4, 30)
		month_end = d(frequency="毎月", day_of_month=99, start_date="2028-01-01")
		self.assertEqual([str(x) for x in cf.occurrences(month_end, start, end)],
			["2028-01-31", "2028-02-29", "2028-03-31", "2028-04-30"])
		day31 = d(frequency="毎月", day_of_month=31, start_date="2028-02-01", end_date="2028-03-31")
		self.assertEqual([str(x) for x in cf.occurrences(day31, start, end)], ["2028-02-29", "2028-03-31"])
		weekly = d(frequency="毎週", weekday="金", start_date="2028-04-01")
		self.assertEqual([str(x) for x in cf.occurrences(weekly, start, end)], ["2028-04-07", "2028-04-14", "2028-04-21", "2028-04-28"])
		yearly = d(frequency="毎年", day_of_month=10, start_date="2027-03-01")
		self.assertEqual([str(x) for x in cf.occurrences(yearly, start, end)], ["2028-03-10"])
		once = d(frequency="1 回だけ", start_date="2028-02-15")
		self.assertEqual([str(x) for x in cf.occurrences(once, start, end)], ["2028-02-15"])


class TestCashFlowPlan(JPTaxTestCase):
	def test_plan_and_actual(self):
		before, _ = report()
		si = make_si(items=[("ITEM-X", 20, 5000)], posting_date="2028-01-10", submit=True)  # 110,000（期日は請求日）
		make_pi(items=[("ITEM-X", 10, 2500)], posting_date="2028-02-05", submit=True)  # 27,500
		item()  # 家賃 毎月 100,000
		item(title="テスト借入金の返済", category="財務支出", amount=50000, day_of_month=99)
		item(title="テスト借入", category="財務収入", amount=1000000, frequency="1 回だけ", start_date="2028-02-01")
		self._receive(si)
		make_je([("11104", 300000, 0, None), ("2201", 0, 300000, None)], "2028-03-01")  # 借入（実績）
		after, chart = report()

		self.assertEqual(delta(after, before, "receivable", "plan_0"), 110000)
		self.assertEqual(delta(after, before, "payable", "plan_1"), 27500)
		for i in range(3):
			self.assertEqual(delta(after, before, "other_out", f"plan_{i}"), 100000)
			self.assertEqual(delta(after, before, "fin_out", f"plan_{i}"), 50000)
		self.assertEqual(delta(after, before, "fin_in", "plan_1"), 1000000)
		# 実績：1 月 20 日の入金、3 月 1 日の借入
		self.assertEqual(delta(after, before, "receivable", "actual_0"), 110000)
		self.assertEqual(delta(after, before, "fin_in", "actual_2"), 300000)
		# 繰越がつながる
		for kind in ("plan", "actual"):
			for i in range(3):
				r = {k: after[k][f"{kind}_{i}"] for k in ("opening", "operating", "financing", "closing")}
				self.assertEqual(r["closing"], r["opening"] + r["operating"] + r["financing"])
				if i:
					self.assertEqual(r["opening"], after["closing"][f"{kind}_{i - 1}"])
		self.assertEqual(len(chart["data"]["labels"]), 3)

	def test_overdue_goes_to_first_period(self):
		before, _ = report(compare=0)
		make_si(items=[("ITEM-X", 2, 5000)], posting_date="2027-12-10", submit=True)  # 期日が開始日より前で未入金
		after, _ = report(compare=0)
		self.assertEqual(delta(after, before, "receivable", "plan_0"), 11000)
		self.assertNotIn("actual_0", after["receivable"])

	def _receive(self, si):
		from erpnext.accounts.doctype.payment_entry.payment_entry import (
			get_payment_entry,
		)

		pe = get_payment_entry("Sales Invoice", si.name, bank_account=account_by_number(A, "11104"))
		pe.posting_date = "2028-01-20"
		pe.reference_no, pe.reference_date = "TEST-CF", "2028-01-20"
		pe.insert()
		pe.submit()
		self.assertEqual(getdate(pe.posting_date), date(2028, 1, 20))
