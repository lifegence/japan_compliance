"""株主資本等変動計算書・個別注記表・消費税申告書のデータ（#9）。

他のテストのデータと重ならないよう、金額は前後の差で確かめる。
"""

import frappe

from japan_compliance.jp_form.report.jp_consumption_tax_return import (
	jp_consumption_tax_return as tax_return,
)
from japan_compliance.jp_form.report.jp_statement_of_changes_in_equity import (
	jp_statement_of_changes_in_equity as soce,
)
from japan_compliance.tests.test_invoice_tax import A, JPTaxTestCase, make_pi, make_si
from japan_compliance.tests.test_tax_summary import make_je

START, END = "2027-04-01", "2028-03-31"


def equity(start=START, end=END):
	rows = soce.build(A, frappe.utils.getdate(start), frappe.utils.getdate(end))
	return {r.item.strip("　"): r for r in rows}


def diff(after, before, item, column):
	a = after.get(item, {}).get(column) or 0
	b = before.get(item, {}).get(column) or 0
	return a - b


def return_data(from_date, to_date, **kw):
	_columns, lines, message = tax_return.execute({"company": A, "from_date": from_date, "to_date": to_date, **kw})
	return {(r.no or r.item): r for r in lines}, message


class TestStatementOfChangesInEquity(JPTaxTestCase):
	def test_reasons_and_net_income(self):
		before = equity()
		make_je([("11104", 1000000, 0, None), ("31101", 0, 500000, None, {"jp_equity_change_reason": "新株の発行"}),
			("313101", 0, 500000, None, {"jp_equity_change_reason": "新株の発行"})], "2027-05-10")
		make_je([("3142201", 110000, 0, None, {"jp_equity_change_reason": "剰余金の配当"}), ("21205", 0, 100000, None),
			("314101", 0, 10000, None, {"jp_equity_change_reason": "剰余金の配当に伴う利益準備金の積立"})], "2027-06-20")
		make_je([("11101", 30000, 0, None), ("8101", 0, 30000, "S-EXM")], "2027-07-01")  # 受取利息（当期純利益になる）
		after = equity()
		self.assertEqual(diff(after, before, "新株の発行", "capital"), 500000)
		self.assertEqual(diff(after, before, "新株の発行", "capital_reserve"), 500000)
		self.assertEqual(diff(after, before, "新株の発行", "shareholders"), 1000000)
		self.assertEqual(diff(after, before, "剰余金の配当", "retained"), -110000)
		self.assertEqual(diff(after, before, "剰余金の配当に伴う利益準備金の積立", "earned_reserve"), 10000)
		self.assertEqual(diff(after, before, "剰余金の配当に伴う利益準備金の積立", "earned_surplus"), 10000)
		self.assertEqual(diff(after, before, soce.NET_INCOME, "retained"), 30000)
		self.assertEqual(diff(after, before, "当期変動額合計", "net_assets"), 1000000 - 100000 + 30000)
		# 期末残高＝期首残高＋当期変動額合計
		for col in ("capital", "retained", "net_assets"):
			self.assertEqual(after["当期末残高"][col], after["当期首残高"][col] + after["当期変動額合計"][col])

	def test_unclosed_profit_moves_to_next_opening(self):
		before = equity("2028-04-01", "2029-03-31")
		make_je([("11101", 20000, 0, None), ("8101", 0, 20000, "S-EXM")], "2028-02-01")
		after = equity("2028-04-01", "2029-03-31")
		self.assertEqual(diff(after, before, "当期首残高", "retained"), 20000)


class TestNotes(JPTaxTestCase):
	def test_fill_template(self):
		fy = frappe.db.get_value("Fiscal Year", {"year_start_date": START}, "name")
		doc = frappe.get_doc({"doctype": "JP Notes to Financial Statements", "company": A, "fiscal_year": fy,
			"issued_shares": 1000, "balance_sheet": "<p>入力済み</p>"}).insert()
		doc.fill_template()
		self.assertIn("税抜方式", doc.accounting_policies)
		self.assertIn("普通株式 1,000 株", doc.equity_changes)
		self.assertEqual(doc.balance_sheet, "<p>入力済み</p>")  # 入っている注記は置き換えない
		doc.fill_template(overwrite=1)
		self.assertIn("減価償却累計額", doc.balance_sheet)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "JP Notes to Financial Statements", "company": A, "fiscal_year": fy}).insert()
		html = frappe.get_print("JP Notes to Financial Statements", doc.name, "JP Notes to Financial Statements", doc=doc)
		self.assertIn("個別注記表", html)
		self.assertIn("重要な会計方針に係る事項に関する注記", html)
		self.assertNotIn("継続企業の前提", html)  # 空欄の注記は印刷しない


class TestConsumptionTaxReturn(JPTaxTestCase):
	def test_lines_warimodoshi(self):
		"""割戻し計算：課税標準額は千円未満、差引税額と譲渡割額は百円未満を切り捨てる。"""
		make_si(items=[("ITEM-X", 20, 5000)], posting_date="2027-08-03", submit=True)  # 税抜 100,000 + 税 10,000
		make_si(items=[("ITEM-Y", 10, 2345)], posting_date="2027-08-03", submit=True)  # 軽減 8%
		make_pi(items=[("ITEM-X", 10, 2500)], posting_date="2027-08-04", submit=True)  # 税抜 25,000 + 税 2,500
		lines, message = return_data("2027-08-03", "2027-08-04")
		self.assertIsNone(message)
		self.assertEqual(lines["①"].std, 100000)
		self.assertEqual(lines["②"].std, 7800)
		red_base = lines["①"].red
		self.assertEqual(red_base % 1000, 0)
		self.assertEqual(lines["②"].red, int(red_base * 0.0624))
		self.assertEqual(lines["④"].std, 1950)  # 2,500 × 78/100
		net = lines["②"].total - lines["⑦"].total
		self.assertEqual(lines["⑨"].total, net // 100 * 100)
		self.assertEqual(lines["⑳"].total, lines["⑨"].total * 22 // 78 // 100 * 100)
		self.assertEqual(lines["㉖"].total, lines["⑨"].total + lines["⑳"].total)

	def test_interim_and_refund(self):
		make_pi(items=[("ITEM-X", 40, 2500)], posting_date="2027-08-20", submit=True)  # 仕入だけ：還付
		lines, _ = return_data("2027-08-20", "2027-08-20", interim_national=5000, interim_local=1400)
		self.assertEqual(lines["⑧"].total, 7800)
		self.assertEqual((lines["⑨"].total, lines["⑫"].total), (0, 5000))
		self.assertEqual((lines["⑲"].total, lines["㉓"].total), (7800 * 22 // 78, 1400))
		self.assertEqual(lines["㉖"].total, -(7800 + 5000 + 7800 * 22 // 78 + 1400))
