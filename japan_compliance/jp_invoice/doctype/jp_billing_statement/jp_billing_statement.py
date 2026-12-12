"""合計請求書（締め日ごとに、得意先の売上と入金をまとめた請求書）。計算は closing.py。"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import add_days, flt, getdate

from japan_compliance.jp_invoice import closing

BREAKDOWN_COPY = ("tax_category", "display_label", "rate_code", "tax_rate")


class JPBillingStatement(Document):
	def validate(self):
		if frappe.db.exists("JP Billing Statement", {"company": self.company, "customer": self.customer, "closing_date": self.closing_date,
				"docstatus": ("<", 2), "name": ("!=", self.name)}):
			frappe.throw(_("得意先 {0} の {1} 締めの合計請求書は既にあります。").format(self.customer, self.closing_date))
		later = frappe.db.get_value("JP Billing Statement", {"company": self.company, "customer": self.customer, "docstatus": 1,
			"closing_date": (">", self.closing_date), "name": ("!=", self.name)}, "name")
		if later:
			frappe.throw(_("後の締めの合計請求書 {0} が確定済みです。前の締めの合計請求書は作れません。").format(later))
		self.set_amounts()
		drafts = [r.sales_invoice for r in self.invoices if r.invoice_docstatus == 0]
		if drafts:
			frappe.msgprint(_("未確定の売上請求書があります：{0}。確定してから保存し直してください。").format("、".join(drafts)),
				indicator="orange", alert=True)

	def set_amounts(self):
		"""締めの期間・前回請求額・入金額・今回の売上を計算する（下書きの間は保存のたびに計算し直す）。"""
		terms = closing.customer_terms(self.customer)
		self.closing_date = getdate(self.closing_date)
		if self.closing_date != closing.day_in_month(self.closing_date.year, self.closing_date.month, terms.jp_closing_day):
			frappe.throw(_("{0} は得意先の締め日（{1}）ではありません。").format(self.closing_date, terms.jp_closing_day))
		self.closing_method = terms.jp_closing_method
		self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.due_date = self.due_date or closing.due_date(self.closing_date, terms.jp_payment_month, terms.jp_payment_day)

		prev = closing.last_statement(self.company, self.customer, before=self.closing_date, exclude=self.name)
		self.previous_statement = prev.name if prev else None
		self.from_date = add_days(prev.closing_date if prev else closing.previous_closing_date(terms.jp_closing_day, self.closing_date), 1)
		self.previous_billed = flt(prev.current_billed) if prev else closing.receivable_balance(self.company, self.customer, add_days(self.from_date, -1))
		self.payments = closing.payments_in_period(self.company, self.customer, self.from_date, self.closing_date)
		self.carry_over = flt(self.previous_billed) - flt(self.payments)

		self.set("invoices", [])
		self.set("tax_breakdown", [])
		breakdown = OrderedDict()
		for inv in closing.invoices_in_period(self.company, self.customer, self.from_date, self.closing_date, exclude_statement=self.name):
			si = frappe.get_doc("Sales Invoice", inv.name)
			if si.currency != self.currency:
				frappe.throw(_("売上請求書 {0} の通貨（{1}）が会社の通貨と異なります。合計請求書は会社の通貨の取引だけをまとめます。").format(si.name, si.currency))
			self.append("invoices", {
				"sales_invoice": si.name, "posting_date": si.posting_date, "is_return": si.is_return, "invoice_docstatus": si.docstatus,
				"net_amount": si.net_total, "tax_amount": si.total_taxes_and_charges, "grand_total": si.rounded_total or si.grand_total,
			})
			for row in si.get("jp_tax_breakdown") or []:
				key = row.tax_category
				if key not in breakdown:
					breakdown[key] = {f: row.get(f) for f in BREAKDOWN_COPY} | {"net_amount": 0, "gross_amount": 0, "posted_tax": 0}
				for f in ("net_amount", "gross_amount", "posted_tax"):
					breakdown[key][f] += flt(row.get(f))
		for row in breakdown.values():
			self.append("tax_breakdown", row)
		self.current_net = sum(flt(r.net_amount) for r in self.invoices)
		self.current_tax = sum(flt(r.tax_amount) for r in self.invoices)
		self.current_sales = sum(flt(r.grand_total) for r in self.invoices)
		self.current_billed = flt(self.carry_over) + flt(self.current_sales)

	def before_submit(self):
		self.set_amounts()
		drafts = [r.sales_invoice for r in self.invoices if r.invoice_docstatus == 0]
		if drafts:
			frappe.throw(_("未確定の売上請求書があるため確定できません：{0}").format("、".join(drafts)))
		if self.closing_method == closing.METHOD_DELIVERY_NOTES:
			left = closing.unbilled_delivery_notes(self.company, self.customer, self.closing_date)
			if left:
				frappe.throw(_("請求していない納品書が残っています：{0}").format("、".join(left)))

	def before_cancel(self):
		later = frappe.db.get_value("JP Billing Statement", {"company": self.company, "customer": self.customer, "docstatus": 1,
			"closing_date": (">", self.closing_date)}, "name")
		if later:
			frappe.throw(_("後の締めの合計請求書 {0} を先に取り消してください。").format(later))
