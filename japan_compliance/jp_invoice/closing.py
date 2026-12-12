"""締め日ごとの合計請求書（請求の締め）。

得意先ごとの締め日・支払条件から、締めの期間と支払期限を決め、期間中の売上をまとめた合計請求書（JP Billing Statement）を作る。

まとめ方は得意先ごとに 2 通り。

- 請求書をまとめる：期間中に確定した売上請求書を一覧にする。消費税は売上請求書ごと（各売上請求書が適格請求書）。
- 納品書から請求書を作る：期間中の未請求の納品書を 1 枚の売上請求書にまとめる。消費税は締めごとに税率別に 1 回端数処理する
  （まとめた売上請求書が適格請求書。合計請求書はその内容をそのまま載せる）。
"""

import calendar

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, getdate

MONTH_END = "末"
CLOSING_DAYS = ["5", "10", "15", "20", "25", MONTH_END]
PAYMENT_MONTHS = {"当月": 0, "翌月": 1, "翌々月": 2, "3か月後": 3}
METHOD_INVOICES = "請求書をまとめる"
METHOD_DELIVERY_NOTES = "納品書から請求書を作る"


def day_in_month(year, month, day):
	"""その月の指定日。「末」または月の日数を超える日は月末にする（2 月の 30 日払いなど）。"""
	last = calendar.monthrange(year, month)[1]
	return getdate(f"{year:04d}-{month:02d}-{last if day == MONTH_END else min(int(day), last):02d}")


def closing_date_on_or_after(closing_day, date):
	"""date 以降で最初の締め日。"""
	date = getdate(date)
	closing = day_in_month(date.year, date.month, closing_day)
	if closing < date:
		nxt = add_months(date.replace(day=1), 1)
		closing = day_in_month(nxt.year, nxt.month, closing_day)
	return closing


def previous_closing_date(closing_day, closing_date):
	"""一つ前の締め日。"""
	prev = add_months(getdate(closing_date).replace(day=1), -1)
	return day_in_month(prev.year, prev.month, closing_day)


def due_date(closing_date, payment_month, payment_day):
	"""支払期限（例：20 日締め・翌月末払い）。"""
	target = add_months(getdate(closing_date).replace(day=1), PAYMENT_MONTHS[payment_month or "翌月"])
	return day_in_month(target.year, target.month, payment_day or MONTH_END)


def customer_terms(customer):
	terms = frappe.db.get_value("Customer", customer, ["jp_closing_day", "jp_payment_month", "jp_payment_day", "jp_closing_method"], as_dict=1)
	if not terms or not terms.jp_closing_day:
		frappe.throw(_("得意先 {0} に締め日が設定されていません。").format(customer))
	terms.jp_payment_month = terms.jp_payment_month or "翌月"
	terms.jp_payment_day = terms.jp_payment_day or MONTH_END
	terms.jp_closing_method = terms.jp_closing_method or METHOD_INVOICES
	return terms


def last_statement(company, customer, before=None, exclude=None):
	filters = {"company": company, "customer": customer, "docstatus": 1}
	if before:
		filters["closing_date"] = ("<", before)
	if exclude:
		filters["name"] = ("!=", exclude)
	return frappe.db.get_value("JP Billing Statement", filters, ["name", "closing_date", "current_billed"], as_dict=1,
		order_by="closing_date desc")


def _party_accounts(company):
	"""売掛金の科目と、前受金を別科目に計上する設定のときの前受金の科目（入金を前受金に計上し、後で売掛金と相殺する場合を含めるため）。"""
	accounts = frappe.get_all("Account", filters={"company": company, "account_type": "Receivable", "is_group": 0}, pluck="name")
	advance = frappe.get_cached_value("Company", company, "default_advance_received_account")
	if advance:
		accounts.append(advance)
	return tuple(accounts) or ("",)


def receivable_balance(company, customer, upto):
	"""得意先の売掛金の残高（upto の日まで。総勘定元帳から）。"""
	return flt(frappe.db.sql(
		"""select sum(debit - credit) from `tabGL Entry`
		where company=%s and party_type='Customer' and party=%s and posting_date<=%s and is_cancelled=0
			and account in %s""",
		(company, customer, upto, _party_accounts(company)))[0][0])


def payments_in_period(company, customer, from_date, to_date):
	"""期間中の入金・相殺（売掛金・前受金の貸方のうち、売上請求書（返品を含む）以外）。"""
	return flt(frappe.db.sql(
		"""select sum(credit - debit) from `tabGL Entry`
		where company=%s and party_type='Customer' and party=%s and posting_date between %s and %s and is_cancelled=0
			and voucher_type != 'Sales Invoice'
			and account in %s""",
		(company, customer, from_date, to_date, _party_accounts(company)))[0][0])


def invoices_in_period(company, customer, from_date, to_date, exclude_statement=None):
	"""期間中の売上請求書（確定・下書き）。ほかの合計請求書（取消を除く）に載せたものは除く。"""
	taken = frappe.db.sql_list(
		"""select i.sales_invoice from `tabJP Billing Statement Invoice` i
		join `tabJP Billing Statement` s on s.name = i.parent
		where s.docstatus < 2 and s.company=%s and s.customer=%s and s.name != %s""",
		(company, customer, exclude_statement or ""))
	return frappe.get_all("Sales Invoice",
		filters={"company": company, "customer": customer, "posting_date": ("between", [from_date, to_date]), "docstatus": ("<", 2),
			"name": ("not in", taken or [""])},
		fields=["name", "posting_date", "docstatus", "is_return", "net_total", "total_taxes_and_charges", "grand_total", "rounded_total"],
		order_by="posting_date, name")


def unbilled_delivery_notes(company, customer, to_date):
	return frappe.get_all("Delivery Note",
		filters={"company": company, "customer": customer, "docstatus": 1, "is_return": 0, "posting_date": ("<=", to_date),
			"per_billed": ("<", 100), "status": ("not in", ["Closed", "Completed"])},
		pluck="name", order_by="posting_date, name")


def make_invoice_from_delivery_notes(company, customer, closing_date, submit=False):
	"""締めの日までの未請求の納品書を 1 枚の売上請求書にまとめる。納品書がなければ None。

	消費税は、まとめた売上請求書で税率ごとに 1 回端数処理する（JP Tax の計算）。
	"""
	from erpnext.stock.doctype.delivery_note.delivery_note import make_sales_invoice

	names = unbilled_delivery_notes(company, customer, closing_date)
	if not names:
		return None
	terms = customer_terms(customer)
	si = None
	for name in names:
		mapped = make_sales_invoice(name)
		if si is None:
			si = mapped
		else:
			for item in mapped.items:
				si.append("items", item.as_dict(no_default_fields=True))
	si.posting_date = closing_date
	si.set_posting_time = 1
	si.jp_transaction_date = None
	si.due_date = due_date(closing_date, terms.jp_payment_month, terms.jp_payment_day)
	si.payment_terms_template = None
	si.set("payment_schedule", [])
	si.insert()
	if submit:
		si.submit()
	return si


@frappe.whitelist()
def run_closing(company, closing_day, closing_date, submit_invoices=0):
	"""締め処理：締め日が closing_day の得意先ごとに、合計請求書（下書き）を作る。

	「納品書から請求書を作る」得意先は、先に納品書をまとめた売上請求書を作る（submit_invoices のときは確定まで）。
	既に同じ締め日の合計請求書がある得意先は飛ばす。
	"""
	frappe.has_permission("JP Billing Statement", "create", throw=True)
	closing_date = getdate(closing_date)
	if closing_date != day_in_month(closing_date.year, closing_date.month, closing_day):
		frappe.throw(_("締めの日付 {0} は、締め日「{1}」の日付ではありません。").format(closing_date, closing_day))
	created, skipped = [], []
	for customer in frappe.get_all("Customer", filters={"jp_closing_day": closing_day, "disabled": 0}, pluck="name", order_by="name"):
		if frappe.db.exists("JP Billing Statement", {"company": company, "customer": customer, "closing_date": closing_date, "docstatus": ("<", 2)}):
			skipped.append(customer)
			continue
		if customer_terms(customer).jp_closing_method == METHOD_DELIVERY_NOTES:
			make_invoice_from_delivery_notes(company, customer, closing_date, submit=int(submit_invoices))
		doc = frappe.get_doc({"doctype": "JP Billing Statement", "company": company, "customer": customer, "closing_date": closing_date})
		doc.set_amounts()
		if not doc.invoices and not flt(doc.current_billed) and not flt(doc.previous_billed):
			# 売上も残高もない得意先には作らない
			continue
		doc.insert()
		created.append(doc.name)
	return {"created": created, "skipped": skipped}


def deny_cancel_in_statement(doc, method=None):
	"""確定した合計請求書に載せた売上請求書は、合計請求書を取り消すまで取り消せない（請求額が変わってしまうため）。"""
	parent = frappe.db.sql(
		"""select s.name from `tabJP Billing Statement Invoice` i join `tabJP Billing Statement` s on s.name = i.parent
		where i.sales_invoice=%s and s.docstatus=1 limit 1""", doc.name)
	if parent:
		frappe.throw(_("売上請求書 {0} は確定した合計請求書 {1} に載っています。先に合計請求書を取り消してください。").format(doc.name, parent[0][0]))
