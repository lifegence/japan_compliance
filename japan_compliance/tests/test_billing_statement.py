"""締め日ごとの合計請求書（closing.py、JP Billing Statement）。"""

import frappe
from frappe.tests import IntegrationTestCase, UnitTestCase
from frappe.utils import getdate

from japan_compliance.jp_invoice import closing
from japan_compliance.tests import fixtures as fx
from japan_compliance.tests.test_invoice_tax import JPTaxTestCase

A = fx.COMPANY_A
D = getdate


class TestClosingDates(UnitTestCase):
	def test_due_date(self):
		self.assertEqual(closing.due_date("2027-12-20", "翌月", "末"), D("2028-01-31"))
		self.assertEqual(closing.due_date("2028-01-31", "翌々月", "10"), D("2028-03-10"))
		self.assertEqual(closing.due_date("2027-12-31", "当月", "末"), D("2027-12-31"))

	def test_month_end_and_short_months(self):
		self.assertEqual(closing.day_in_month(2028, 2, closing.MONTH_END), D("2028-02-29"))
		self.assertEqual(closing.day_in_month(2027, 2, "30"), D("2027-02-28"))
		self.assertEqual(closing.previous_closing_date(closing.MONTH_END, "2028-03-31"), D("2028-02-29"))
		self.assertEqual(closing.previous_closing_date("20", "2028-01-20"), D("2027-12-20"))
		self.assertEqual(closing.closing_date_on_or_after("20", "2027-12-21"), D("2028-01-20"))
		self.assertEqual(closing.closing_date_on_or_after("20", "2027-12-20"), D("2027-12-20"))


def new_customer(closing_day="20", method=closing.METHOD_INVOICES, payment_month="翌月", payment_day="末"):
	return frappe.get_doc({
		"doctype": "Customer", "customer_name": f"テスト締め得意先{frappe.generate_hash(length=6)}", "customer_group": fx.leaf("Customer Group"),
		"territory": fx.leaf("Territory"), "jp_tax_class": "国内課税", "default_currency": "JPY",
		"jp_closing_day": closing_day, "jp_closing_method": method, "jp_payment_month": payment_month, "jp_payment_day": payment_day,
	}).insert().name


def si_for(customer, items, posting_date, submit=True):
	doc = frappe.get_doc({
		"doctype": "Sales Invoice", "company": A, "currency": "JPY", "conversion_rate": 1, "customer": customer,
		"posting_date": posting_date, "set_posting_time": 1, "due_date": posting_date,
		"items": [{"item_code": code, "qty": qty, "rate": rate} for code, qty, rate in items],
	}).insert()
	if submit:
		doc.submit()
	return doc


def receive(customer, amount, date, against=None):
	pe = frappe.get_doc({"doctype": "Payment Entry", "payment_type": "Receive", "company": A, "posting_date": date,
		"party_type": "Customer", "party": customer, "paid_to": fx.account_by_number(A, "11104"), "paid_to_account_currency": "JPY",
		"paid_amount": amount, "received_amount": amount, "reference_no": "TEST", "reference_date": date})
	if against:
		pe.append("references", {"reference_doctype": "Sales Invoice", "reference_name": against, "allocated_amount": amount})
	pe.setup_party_account_field()
	pe.set_missing_values()
	pe.insert()
	pe.submit()
	return pe


def statement(customer, closing_date, submit=False):
	doc = frappe.get_doc({"doctype": "JP Billing Statement", "company": A, "customer": customer, "closing_date": closing_date}).insert()
	if submit:
		doc.submit()
	return doc


def delivery_note(customer, items, posting_date):
	doc = frappe.get_doc({
		"doctype": "Delivery Note", "company": A, "customer": customer, "posting_date": posting_date, "set_posting_time": 1,
		"currency": "JPY", "conversion_rate": 1,
		"items": [{"item_code": code, "qty": qty, "rate": rate} for code, qty, rate in items],
	}).insert()
	doc.submit()
	return doc


class TestBillingStatement(JPTaxTestCase):
	def test_invoices_method_balances_and_next_statement(self):
		c = new_customer("20")
		before = si_for(c, [("ITEM-X", 2, 5000)], "2027-11-15")  # 前回までの請求 11,000
		receive(c, 11000, "2027-12-05", against=before.name)
		si1 = si_for(c, [("ITEM-X", 1, 5000)], "2027-11-25")
		si2 = si_for(c, [("ITEM-Y", 1, 2000)], "2027-12-10")
		si3 = si_for(c, [("ITEM-X", 1, 5000)], "2027-12-21")  # 次の締め

		first = statement(c, "2027-12-20", submit=True)
		self.assertEqual(first.from_date, D("2027-11-21"))
		self.assertEqual(first.due_date, D("2028-01-31"))
		self.assertEqual([r.sales_invoice for r in first.invoices], [si1.name, si2.name])
		self.assertEqual((first.previous_billed, first.payments, first.carry_over), (11000, 11000, 0))
		self.assertEqual((first.current_net, first.current_tax, first.current_sales, first.current_billed), (7000, 660, 7660, 7660))
		self.assertEqual(sorted((r.tax_rate, r.net_amount, r.posted_tax) for r in first.tax_breakdown), [(8, 2000, 160), (10, 5000, 500)])

		second = statement(c, "2028-01-20", submit=True)
		self.assertEqual(second.previous_statement, first.name)
		self.assertEqual((second.from_date, second.previous_billed, second.payments), (D("2027-12-21"), 7660, 0))
		self.assertEqual([r.sales_invoice for r in second.invoices], [si3.name])
		self.assertEqual(second.current_billed, 7660 + 5500)

		# 確定した合計請求書に載った売上請求書は取り消せない。前の締めの合計請求書は、後の締めを残したまま取り消せない
		self.assertRaises(frappe.ValidationError, frappe.get_doc("Sales Invoice", si1.name).cancel)
		self.assertRaises(frappe.ValidationError, frappe.get_doc("JP Billing Statement", first.name).cancel)
		frappe.get_doc("JP Billing Statement", second.name).cancel()
		frappe.get_doc("JP Billing Statement", first.name).cancel()
		frappe.get_doc("Sales Invoice", si1.name).cancel()

	def test_draft_invoice_blocks_submit(self):
		c = new_customer("20")
		draft = si_for(c, [("ITEM-X", 1, 5000)], "2027-12-01", submit=False)
		doc = statement(c, "2027-12-20")
		self.assertEqual([(r.sales_invoice, r.invoice_docstatus) for r in doc.invoices], [(draft.name, 0)])
		self.assertRaises(frappe.ValidationError, doc.submit)
		frappe.get_doc("Sales Invoice", draft.name).submit()
		doc.reload()
		doc.submit()
		self.assertEqual(doc.current_billed, 5500)

	def test_wrong_date_and_duplicate(self):
		c = new_customer("20")
		si_for(c, [("ITEM-X", 1, 5000)], "2027-12-01")
		self.assertRaises(frappe.ValidationError, statement, c, "2027-12-19")
		statement(c, "2027-12-20")
		self.assertRaises(frappe.ValidationError, statement, c, "2027-12-20")

	def test_delivery_notes_are_billed_once_with_one_rounding(self):
		c = new_customer(closing.MONTH_END, closing.METHOD_DELIVERY_NOTES)
		idle = new_customer(closing.MONTH_END, closing.METHOD_DELIVERY_NOTES)
		dns = [delivery_note(c, [("ITEM-X", 1, 1005)], d) for d in ("2027-12-03", "2027-12-15", "2027-12-28")]
		delivery_note(c, [("ITEM-X", 1, 1005)], "2028-01-05")  # 次の締め

		result = closing.run_closing(A, closing.MONTH_END, "2027-12-31", submit_invoices=1)
		names = frappe.get_all("JP Billing Statement", filters={"customer": c}, pluck="name")
		self.assertEqual(len(names), 1)
		self.assertIn(names[0], result["created"])
		self.assertFalse(frappe.db.exists("JP Billing Statement", {"customer": idle}))

		doc = frappe.get_doc("JP Billing Statement", names[0])
		self.assertEqual(len(doc.invoices), 1)
		si = frappe.get_doc("Sales Invoice", doc.invoices[0].sales_invoice)
		self.assertEqual(sorted(i.delivery_note for i in si.items), sorted(d.name for d in dns))
		self.assertEqual((si.posting_date, si.due_date), (D("2027-12-31"), D("2028-01-31")))
		# 納品書ごとなら 100 円 × 3 = 300 円。締めでまとめて 1 回端数処理すると 3,015 × 10% = 301 円
		self.assertEqual(si.total_taxes_and_charges, 301)
		self.assertEqual(doc.current_billed, 3316)
		for d in dns:
			self.assertEqual(frappe.db.get_value("Delivery Note", d.name, "per_billed"), 100)
		doc.submit()

		again = closing.run_closing(A, closing.MONTH_END, "2027-12-31")
		self.assertIn(c, again["skipped"])

		html = frappe.get_print("JP Billing Statement", doc.name, print_format="合計請求書（JP）", no_letterhead=1)
		self.assertIn("今回ご請求額", html)
		self.assertIn("3,316", html)
		self.assertIn(dns[0].name, html)
		self.assertIn("1回端数処理", html)
