"""資金繰り表（月次・週次）。予定と実績を並べられる。

- 繰越：現金・預金（勘定科目の種類が Cash・Bank）の残高。最初の期間は開始日の前日の実績残高
- 予定
  - 売掛金の回収：確定した売上請求書の支払予定（Payment Schedule）の期日と金額（円換算）
  - 買掛金・経費の支払：確定した仕入請求書の支払予定の期日と金額
  - 開始日より前が期日で、まだ入金・支払がない額は「期日を過ぎた分」として最初の期間に入れる
  - 定期的な入出金（JP Cash Flow Item）：家賃・給与・借入金の返済など
- 実績：現金・預金の科目の伝票ごとの増減。入金伝票は取引先が得意先なら売掛金の回収、仕入先なら買掛金・経費の支払。
  借入金の科目を含む振替伝票は財務収支、それ以外はその他の収入・支出。預金の間の振替（増減が 0 の伝票）は除く
"""

import calendar
from datetime import date, timedelta

import frappe
from frappe import _
from frappe.utils import add_days, add_months, flt, getdate

ROWS = (
	("opening", "前期繰越（現金・預金）", 0, True),
	("h_in", "【経常収入】", 0, True),
	("receivable", "売掛金の回収", 1, False),
	("other_in", "その他の収入", 1, False),
	("total_in", "経常収入 計", 0, True),
	("h_out", "【経常支出】", 0, True),
	("payable", "買掛金・経費の支払", 1, False),
	("other_out", "その他の支出", 1, False),
	("total_out", "経常支出 計", 0, True),
	("operating", "経常収支", 0, True),
	("h_fin", "【財務収支】", 0, True),
	("fin_in", "借入れなどの収入", 1, False),
	("fin_out", "返済などの支出", 1, False),
	("financing", "財務収支", 0, True),
	("closing", "翌期繰越（現金・預金）", 0, True),
)
ITEM_ROW = {"経常収入": "other_in", "経常支出": "other_out", "財務収入": "fin_in", "財務支出": "fin_out"}
WEEKDAYS = "月火水木金土日"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	start, end = getdate(filters.from_date), getdate(filters.to_date)
	if end < start:
		frappe.throw(_("終了日は開始日より後にしてください。"))
	periods = make_periods(start, end, filters.periodicity or "月次")
	plan = planned(filters.company, periods)
	actual = actuals(filters.company, periods) if filters.compare else None
	opening = cash_balance(filters.company, add_days(start, -1))
	columns, data = layout(periods, plan, actual, opening)
	chart = {
		"data": {"labels": [p[2] for p in periods],
			"datasets": [{"name": "翌期繰越（予定）", "values": [flt(data[-1].get(f"plan_{i}")) for i in range(len(periods))]}]},
		"type": "line", "fieldtype": "Currency",
	}
	return columns, data, None, chart


def make_periods(start: date, end: date, periodicity: str):
	"""[(開始日, 終了日, 見出し)]。月次は暦月、週次は月曜始まり（最初と最後は期間で切る）。"""
	out = []
	cur = start
	while cur <= end:
		if periodicity == "週次":
			p_end = min(end, cur + timedelta(days=6 - cur.weekday()))
			label = f"{cur.month}/{cur.day}〜"
		else:
			p_end = min(end, date(cur.year, cur.month, calendar.monthrange(cur.year, cur.month)[1]))
			label = f"{cur.year}年{cur.month}月"
		out.append((cur, p_end, label))
		cur = p_end + timedelta(days=1)
	return out


def period_index(periods, d) -> int | None:
	for i, (s, e, _label) in enumerate(periods):
		if s <= d <= e:
			return i
	return None


def blank(periods):
	return [dict.fromkeys(("receivable", "other_in", "payable", "other_out", "fin_in", "fin_out"), 0.0) for _ in periods]


def planned(company, periods):
	values = blank(periods)
	start, end = periods[0][0], periods[-1][1]
	for doctype, row in (("Sales Invoice", "receivable"), ("Purchase Invoice", "payable")):
		for r in frappe.db.sql(f"""
			select ps.due_date, ps.payment_amount * inv.conversion_rate as amount,
				ps.outstanding * inv.conversion_rate as outstanding
			from `tabPayment Schedule` ps join `tab{doctype}` inv on inv.name = ps.parent and ps.parenttype = %(dt)s
			where inv.company = %(company)s and inv.docstatus = 1 and inv.is_return = 0 and ps.due_date <= %(end)s""",
			{"dt": doctype, "company": company, "end": end}, as_dict=True):
			due = getdate(r.due_date)
			if due < start:  # 期日を過ぎて、まだ入金・支払のない分
				values[0][row] += flt(r.outstanding)
			else:
				values[period_index(periods, due)][row] += flt(r.amount)
	for item in frappe.get_all("JP Cash Flow Item", filters={"company": company, "disabled": 0},
			fields=["category", "amount", "frequency", "day_of_month", "weekday", "start_date", "end_date"]):
		for d in occurrences(item, start, end):
			values[period_index(periods, d)][ITEM_ROW[item.category]] += flt(item.amount)
	return values


def occurrences(item, start: date, end: date):
	first = max(start, getdate(item.start_date))
	last = min(end, getdate(item.end_date)) if item.end_date else end
	if first > last:
		return []
	if item.frequency == "1 回だけ":
		d = getdate(item.start_date)
		return [d] if first <= d <= last else []
	if item.frequency == "毎週":
		target = WEEKDAYS.index(item.weekday or "金")
		d = first + timedelta(days=(target - first.weekday()) % 7)
		out = []
		while d <= last:
			out.append(d)
			d += timedelta(days=7)
		return out
	out = []
	month = date(first.year, first.month, 1)
	step = 12 if item.frequency == "毎年" else 1
	if item.frequency == "毎年":
		anchor = getdate(item.start_date).month
		while month.month != anchor:
			month = getdate(add_months(month, 1))
	while month <= last:
		day = min(int(item.day_of_month or 0) if int(item.day_of_month or 0) != 99 else 31,
			calendar.monthrange(month.year, month.month)[1])
		d = date(month.year, month.month, max(day, 1))
		if first <= d <= last:
			out.append(d)
		month = getdate(add_months(month, step))
	return out


def cash_accounts(company):
	return frappe.get_all("Account", filters={"company": company, "account_type": ("in", ["Cash", "Bank"]), "is_group": 0}, pluck="name")


def cash_balance(company, on: date) -> float:
	accounts = cash_accounts(company)
	if not accounts:
		return 0.0
	value = frappe.db.sql("""select coalesce(sum(debit - credit), 0) from `tabGL Entry`
		where company = %s and is_cancelled = 0 and posting_date <= %s and account in %s""", (company, on, accounts))
	return flt(value[0][0])


def actuals(company, periods):
	values = blank(periods)
	accounts = cash_accounts(company)
	if not accounts:
		return values
	start, end = periods[0][0], periods[-1][1]
	loans = set(frappe.get_all("Account", filters={"company": company, "account_name": ("like", "%借入金%")}, pluck="name"))
	moves = frappe.db.sql("""
		select voucher_type, voucher_no, posting_date, sum(debit - credit) as amount from `tabGL Entry`
		where company = %s and is_cancelled = 0 and posting_date between %s and %s and account in %s
		group by voucher_type, voucher_no, posting_date having sum(debit - credit) != 0""", (company, start, end, accounts), as_dict=True)
	pe_party = dict(frappe.db.sql("""select name, party_type from `tabPayment Entry`
		where name in %s""", ([m.voucher_no for m in moves if m.voucher_type == "Payment Entry"] or [""],)))
	je_loans = {r[0] for r in frappe.db.sql("""select distinct parent from `tabJournal Entry Account`
		where parent in %s and account in %s""", ([m.voucher_no for m in moves if m.voucher_type == "Journal Entry"] or [""],
		list(loans) or [""]))}
	for m in moves:
		i = period_index(periods, getdate(m.posting_date))
		amount = flt(m.amount)
		party = pe_party.get(m.voucher_no) if m.voucher_type == "Payment Entry" else None
		if m.voucher_no in je_loans:
			row = "fin_in" if amount > 0 else "fin_out"
		elif party == "Customer" and amount > 0:
			row = "receivable"
		elif party == "Supplier" and amount < 0:
			row = "payable"
		else:
			row = "other_in" if amount > 0 else "other_out"
		values[i][row] += abs(amount)
	return values


def totals(v, opening):
	r = dict(v)
	r["total_in"] = v["receivable"] + v["other_in"]
	r["total_out"] = v["payable"] + v["other_out"]
	r["operating"] = r["total_in"] - r["total_out"]
	r["financing"] = v["fin_in"] - v["fin_out"]
	r["opening"] = opening
	r["closing"] = opening + r["operating"] + r["financing"]
	return r


def layout(periods, plan, actual, opening):
	plan_rows, actual_rows = [], []
	balance = opening
	for v in plan:
		t = totals(v, balance)
		plan_rows.append(t)
		balance = t["closing"]
	balance = opening
	for v in actual or []:
		t = totals(v, balance)
		actual_rows.append(t)
		balance = t["closing"]
	columns = [{"fieldname": "item", "label": "", "fieldtype": "Data", "width": 220}]
	for i, (_s, _e, label) in enumerate(periods):
		columns.append({"fieldname": f"plan_{i}", "label": f"{label}（予定）" if actual else label, "fieldtype": "Currency", "width": 150})
		if actual is not None:
			columns.append({"fieldname": f"actual_{i}", "label": f"{label}（実績）", "fieldtype": "Currency", "width": 150})
	data = []
	for key, label, indent, bold in ROWS:
		row = frappe._dict(item=label, level=indent, bold=bold, heading=key.startswith("h_"), key=key)
		if not key.startswith("h_"):
			for i in range(len(periods)):
				row[f"plan_{i}"] = plan_rows[i][key]
				if actual is not None:
					row[f"actual_{i}"] = actual_rows[i][key]
		data.append(row)
	return columns, data
