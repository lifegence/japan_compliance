"""資産の償却予定表（ERPNext の Asset Depreciation Schedule）を日本の税法の計算で作る。

事業年度は会社の会計年度（12 か月）に合わせる。登録のない将来の年度は、最初の年度から 12 か月ずつ延ばす。
償却の頻度（finance book の frequency_of_depreciation）は 12 か月の約数（1・2・3・4・6・12）に対応し、
年の償却額を、その年に事業の用に供していた月数で期間ごとに割り振る（端数は年の最後の期間に寄せる）。
"""

from datetime import date

import frappe
from frappe import _
from frappe.utils import add_days, add_months, cint, flt, getdate

from japan_compliance.jp_asset import depreciation as dp

FREQUENCIES = (1, 2, 3, 4, 6, 12)


def is_jp_asset(asset_doc) -> bool:
	return bool(asset_doc.get("jp_tax_treatment"))


def in_use_date(asset_doc) -> date:
	return getdate(asset_doc.available_for_use_date or asset_doc.purchase_date)


def first_fiscal_year_start(company: str, on: date) -> date:
	from erpnext.accounts.utils import FiscalYearError, get_fiscal_year

	try:
		fy = get_fiscal_year(on, company=company, as_dict=True)
	except FiscalYearError:
		frappe.throw(_("{0} を含む会計年度が登録されていません（会社 {1}）。").format(on, company), title=_("日本の税法の償却"))
	start, end = getdate(fy.year_start_date), getdate(fy.year_end_date)
	if add_days(add_months(start, 12), -1) != end:
		frappe.throw(_("会計年度 {0} が 12 か月ではありません。日本の税法の償却は 12 か月の事業年度だけに対応しています。").format(
			fy.name), title=_("日本の税法の償却"))
	return start


def plan_for(asset_doc, fb_row=None):
	"""資産の償却限度額の列と、最初の事業年度の開始日・年度の番号のずれ。"""
	use = in_use_date(asset_doc)
	fy0 = first_fiscal_year_start(asset_doc.company, use)
	booked_years = 0
	opening_book = None
	if flt(asset_doc.opening_accumulated_depreciation) > 0:
		frequency = cint(fb_row.frequency_of_depreciation) if fb_row else 12
		booked_years = -(-cint(asset_doc.opening_number_of_booked_depreciations) * (frequency or 12) // 12)
		opening_book = int(flt(asset_doc.net_purchase_amount) - flt(asset_doc.opening_accumulated_depreciation))
	first_months = dp.months_in_use(use, add_days(add_months(fy0, 12), -1)) if booked_years == 0 else 12
	plan = dp.plan(int(flt(asset_doc.net_purchase_amount)), asset_doc.jp_tax_treatment, asset_doc.get("jp_depreciation_method"),
		cint(asset_doc.get("jp_useful_life")) or None, first_months=first_months, opening_book=opening_book,
		revised_base=cint(asset_doc.get("jp_revised_cost")) or None)
	return plan, fy0, booked_years


def build_rows(asset_doc, fb_row, disposal_date=None) -> list[tuple[date, int]]:
	"""(計上日, 償却額) の列。disposal_date があれば、その日までで止め、その年は保有月数で按分する。"""
	frequency = cint(fb_row.frequency_of_depreciation) or 12
	if frequency not in FREQUENCIES:
		frappe.throw(_("日本の税法の償却では、償却の頻度を 1・2・3・4・6・12 か月のいずれかにしてください。"),
			title=_("日本の税法の償却"))
	plan, fy0, offset = plan_for(asset_doc, fb_row)
	use = in_use_date(asset_doc)
	disposal = getdate(disposal_date) if disposal_date else None
	rows = []
	for year in plan.years:
		start = getdate(add_months(fy0, 12 * (year.index + offset)))
		end = getdate(add_days(add_months(start, 12), -1))
		if disposal and disposal < start:
			break
		amount, first_month = year.amount, max(start, date(use.year, use.month, 1))
		last = end
		if disposal and disposal <= end:
			if plan.treatment != dp.NORMAL:
				break  # 一括償却資産・少額資産は除却した年の償却を予定表に置かない（帳簿は除却で落とす）
			last = disposal
			amount = dp.disposal_amount(year, dp.months_in_use(first_month, disposal))
		rows.extend(_split(start, frequency, first_month, last, amount, disposal if last == disposal else None))
		if last == disposal:
			break
	return [r for r in rows if r[1] > 0]


def _split(fy_start: date, frequency: int, first_month: date, last: date, amount: int, disposal):
	"""1 年の償却額を期間に割り振る。"""
	periods = []
	for j in range(12 // frequency):
		p_start = getdate(add_months(fy_start, frequency * j))
		p_end = getdate(add_days(add_months(p_start, frequency), -1))
		months = dp.months_in_use(max(p_start, first_month), min(p_end, last))
		if months > 0:
			periods.append([min(p_end, last) if disposal else p_end, months])
	total_months = sum(m for _, m in periods)
	if not periods or amount <= 0:
		return []
	per_month = amount // total_months
	out = [(d, per_month * m) for d, m in periods]
	out[-1] = (out[-1][0], amount - per_month * (total_months - periods[-1][1]))
	return out
