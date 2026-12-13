"""株主資本等変動計算書（会社計算規則 96 条。日本経済団体連合会のひな形の横に並べる様式）。

列は純資産の部の科目（日本式勘定科目の番号で決める）、行は当期首残高・変動事由ごとの当期変動額・当期末残高。
変動事由は、振替伝票の明細の「純資産の変動事由」で決める。決算振替（Period Closing Voucher）は当期純利益。
決算振替の前でも、損益計算書の当期純利益（収益−費用）を繰越利益剰余金の当期純利益に入れる。
前期以前の損益で決算振替をしていないものは、当期首残高の繰越利益剰余金に入れる。
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

NET_INCOME = "当期純利益（又は当期純損失）"
NON_SHAREHOLDER = "株主資本以外の項目の当期変動額（純額）"
OTHER = "その他"
REASONS = ("新株の発行", "剰余金の配当", "剰余金の配当に伴う利益準備金の積立", "任意積立金の積立", "任意積立金の取崩",
	NET_INCOME, "自己株式の取得", "自己株式の処分", "自己株式の消却", "資本金から剰余金への振替", "準備金から資本金への振替",
	"資本剰余金から利益剰余金への振替", NON_SHAREHOLDER, OTHER)

# (列, 見出し, 勘定科目の番号)。番号はその科目グループと配下の科目を表す。長い番号を先に照合する
COLUMNS = (
	("capital", "資本金", "311"),
	("capital_deposit", "新株式申込証拠金", "312"),
	("capital_reserve", "資本準備金", "3131"),
	("other_capital_surplus", "その他資本剰余金", "3132"),
	("earned_reserve", "利益準備金", "3141"),
	("voluntary_reserve", "任意積立金", "31421"),
	("retained", "繰越利益剰余金", "31422"),
	("treasury", "自己株式", "315"),
	("treasury_deposit", "自己株式申込証拠金", "316"),
	("valuation", "評価・換算差額等", "32"),
	("warrants", "新株予約権", "33"),
)
OPTIONAL = ("capital_deposit", "treasury_deposit")
SUBTOTALS = {
	"capital_surplus": ("資本剰余金合計", ("capital_reserve", "other_capital_surplus")),
	"earned_surplus": ("利益剰余金合計", ("earned_reserve", "voluntary_reserve", "retained")),
	"shareholders": ("株主資本合計", ("capital", "capital_deposit", "capital_reserve", "other_capital_surplus", "earned_reserve",
		"voluntary_reserve", "retained", "treasury", "treasury_deposit")),
	"net_assets": ("純資産合計", tuple(c for c, _label, _number in COLUMNS)),
}
ORDER = ("capital", "capital_deposit", "capital_reserve", "other_capital_surplus", "capital_surplus", "earned_reserve",
	"voluntary_reserve", "retained", "earned_surplus", "treasury", "treasury_deposit", "shareholders", "valuation", "warrants",
	"net_assets")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	fy = frappe.get_doc("Fiscal Year", filters.fiscal_year)
	data = build(filters.company, getdate(fy.year_start_date), getdate(fy.year_end_date))
	shown = [k for k in ORDER if k not in OPTIONAL or any(flt(r.get(k)) for r in data)]
	labels = {c: label for c, label, _ in COLUMNS} | {k: v[0] for k, v in SUBTOTALS.items()}
	columns = [{"fieldname": "item", "label": "", "fieldtype": "Data", "width": 300}] + [
		{"fieldname": k, "label": labels[k], "fieldtype": "Currency", "width": 120} for k in shown]
	return columns, data


def account_columns(company) -> dict:
	"""勘定科目（明細）→ 列。日本式勘定科目のグループ番号で決める。"""
	groups = frappe.get_all("Account", filters={"company": company, "root_type": "Equity", "account_number": ("in", [n for *_, n in COLUMNS])},
		fields=["account_number", "lft", "rgt"])
	if not groups:
		frappe.throw(_("会社 {0} の勘定科目に純資産の部（日本式勘定科目の番号 311・314 など）がありません。").format(company),
			title=_("株主資本等変動計算書"))
	by_number = {g.account_number: g for g in groups}
	ordered = sorted(COLUMNS, key=lambda c: -len(c[2]))
	out = {}
	for a in frappe.get_all("Account", filters={"company": company, "root_type": "Equity", "is_group": 0}, fields=["name", "lft"]):
		for key, _label, number in ordered:
			g = by_number.get(number)
			if g and g.lft <= a.lft <= g.rgt:
				out[a.name] = key
				break
	return out


def unclosed_profit(company, start=None, end=None, before=None) -> float:
	"""収益・費用の科目の残高（貸方−借方）。決算振替をした期間は 0 になる。"""
	cond, args = ["gle.company = %(company)s", "gle.is_cancelled = 0", "acc.root_type in ('Income', 'Expense')"], {"company": company}
	if before:
		cond.append("gle.posting_date < %(before)s")
		args["before"] = before
	else:
		cond.append("gle.posting_date between %(start)s and %(end)s")
		args.update(start=start, end=end)
	value = frappe.db.sql(f"""
		select coalesce(sum(gle.credit - gle.debit), 0) from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
		where {' and '.join(cond)}""", args)
	return flt(value[0][0])


def build(company, start, end):
	columns = account_columns(company)
	accounts = list(columns)
	opening = dict.fromkeys([c for c, _label, _number in COLUMNS], 0.0)
	for r in frappe.db.sql("""
		select account, sum(credit - debit) as amount from `tabGL Entry`
		where company = %s and is_cancelled = 0 and posting_date < %s and account in %s group by account""",
		(company, start, accounts), as_dict=True):
		opening[columns[r.account]] += flt(r.amount)
	opening["retained"] += unclosed_profit(company, before=start)

	changes = {}
	# 振替伝票は明細ごとに変動事由があるため明細から、それ以外の伝票は元帳から集める
	entries = frappe.db.sql("""
		select account, voucher_type, credit - debit as amount, null as reason from `tabGL Entry`
		where company = %(company)s and is_cancelled = 0 and posting_date between %(start)s and %(end)s and account in %(accounts)s
			and voucher_type != 'Journal Entry'
		union all
		select jea.account, 'Journal Entry', jea.credit - jea.debit, jea.jp_equity_change_reason
		from `tabJournal Entry Account` jea join `tabJournal Entry` je on je.name = jea.parent
		where je.company = %(company)s and je.docstatus = 1 and je.posting_date between %(start)s and %(end)s
			and jea.account in %(accounts)s""",
		{"company": company, "start": start, "end": end, "accounts": accounts}, as_dict=True)
	for r in entries:
		col = columns[r.account]
		if r.voucher_type == "Period Closing Voucher":
			reason = NET_INCOME
		elif r.reason:
			reason = r.reason
		else:
			reason = NON_SHAREHOLDER if col in ("valuation", "warrants") else OTHER
		changes.setdefault(reason, dict.fromkeys(opening, 0.0))[col] += flt(r.amount)
	profit = unclosed_profit(company, start=start, end=end)
	if profit:
		changes.setdefault(NET_INCOME, dict.fromkeys(opening, 0.0))["retained"] += profit

	def row(item, values, bold=False, indent=0):
		r = frappe._dict(item=("　" * indent) + item, bold=bold, **{k: flt(v) for k, v in values.items()})
		for key, (_label, parts) in SUBTOTALS.items():
			r[key] = sum(flt(values.get(p)) for p in parts)
		return r

	total_change = dict.fromkeys(opening, 0.0)
	data = [row("当期首残高", opening, bold=True), frappe._dict(item="当期変動額", bold=True)]
	for reason in REASONS + tuple(sorted(set(changes) - set(REASONS))):
		if reason not in changes:
			continue
		data.append(row(reason, changes[reason], indent=1))
		for k, v in changes[reason].items():
			total_change[k] += v
	data.append(row("当期変動額合計", total_change, bold=True))
	data.append(row("当期末残高", {k: opening[k] + total_change[k] for k in opening}, bold=True))
	return data
