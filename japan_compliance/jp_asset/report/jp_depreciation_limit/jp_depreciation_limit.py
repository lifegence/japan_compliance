"""減価償却の限度額と償却額（法人税申告書 別表十六（一）（二）（七）（八）の記入用）。

日本の税法の区分を入れた資産について、選んだ事業年度の償却限度額を計算し、帳簿に計上した償却額（償却の仕訳）と並べる。
期首帳簿価額は、前の年度までの償却額が限度額と同じだった（償却超過額の繰越しがない）ものとして計算する。
"""

import frappe
from frappe.utils import flt, getdate, month_diff

from japan_compliance.jp_asset import depreciation as dp
from japan_compliance.jp_asset import schedule

SCHEDULE = {dp.STRAIGHT: "別表十六（一）", dp.DECLINING: "別表十六（二）", dp.SME_SMALL: "別表十六（七）", dp.LUMP_SUM: "別表十六（八）",
	dp.SMALL: "（損金算入）"}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	fy = frappe.get_doc("Fiscal Year", filters.fiscal_year)
	start, end = getdate(fy.year_start_date), getdate(fy.year_end_date)
	return columns(), rows(filters.company, start, end)


def c(fieldname, label, fieldtype="Data", width=110, options=None):
	return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, "options": options}


def columns():
	return [
		c("form", "別表", width=120), c("asset", "資産", "Link", 130, "Asset"), c("asset_name", "資産名", width=160),
		c("kind", "種類", width=110), c("acquired", "取得日", "Date", 100), c("in_use", "事業供用日", "Date", 100),
		c("cost", "取得価額", "Currency", 120), c("method", "償却方法", width=80), c("life", "耐用年数", width=70),
		c("rate", "償却率", width=70), c("revised_rate", "改定償却率", width=80), c("guarantee_rate", "保証率", width=80),
		c("guarantee", "償却保証額", "Currency", 110), c("opening", "期首帳簿価額", "Currency", 120), c("months", "月数", width=60),
		c("limit", "償却限度額", "Currency", 120), c("booked", "当期償却額", "Currency", 120),
		c("excess", "償却超過額", "Currency", 110), c("shortfall", "償却不足額", "Currency", 110),
		c("closing", "期末帳簿価額", "Currency", 120),
	]


def rows(company, start, end):
	assets = frappe.get_all("Asset", filters={"company": company, "docstatus": 1, "jp_tax_treatment": ("is", "set"),
		"available_for_use_date": ("<=", end)}, fields=["name"], order_by="available_for_use_date, name")
	out = []
	for a in assets:
		doc = frappe.get_doc("Asset", a.name)
		disposal = getdate(doc.disposal_date) if doc.disposal_date else None
		if disposal and disposal < start:
			continue
		row = limit_row(doc, start, end, disposal)
		if row:
			out.append(row)
	return out


def limit_row(doc, start, end, disposal=None):
	plan, fy0, offset = schedule.plan_for(doc)
	index = month_diff(end, fy0) // 12 - 1 - offset  # 選んだ年度が、計画の何年目か
	year = next((y for y in plan.years if y.index == index), None)
	method = doc.jp_depreciation_method if doc.jp_tax_treatment == dp.NORMAL else None
	r = dp.rates(doc.jp_useful_life) if method else {}
	use = schedule.in_use_date(doc)
	if year:
		opening, months, limit = year.opening, year.months, year.amount
		if disposal and disposal <= end:
			months = dp.months_in_use(max(start, use.replace(day=1)), disposal)
			limit = dp.disposal_amount(year, months) if plan.treatment == dp.NORMAL else 0
	else:
		if index < 0:
			return None
		done = sum(y.amount for y in plan.years)
		opening, months, limit = plan.cost - done - (flt(doc.opening_accumulated_depreciation) if offset else 0), 0, 0
	booked = booked_amount(doc.name, start, end)
	return {
		"form": SCHEDULE.get(method or doc.jp_tax_treatment), "asset": doc.name, "asset_name": doc.asset_name,
		"kind": doc.jp_asset_kind, "acquired": doc.purchase_date, "in_use": doc.available_for_use_date, "cost": plan.cost,
		"method": method or "", "life": f"{doc.jp_useful_life}年" if doc.jp_useful_life else None,
		"rate": str(r.get("straight" if method == dp.STRAIGHT else "declining")) if method else None,
		"revised_rate": str(r.get("revised")) if method == dp.DECLINING and r.get("revised") else None,
		"guarantee_rate": str(r.get("guarantee")) if method == dp.DECLINING and r.get("guarantee") else None,
		"guarantee": dp.guarantee_amount(plan.cost, doc.jp_useful_life) if method == dp.DECLINING else None,
		"opening": opening, "months": f"{months}か月", "limit": limit, "booked": booked,
		"excess": max(0, booked - limit), "shortfall": max(0, limit - booked), "closing": opening - booked,
	}


def booked_amount(asset, start, end) -> float:
	"""その年度に計上した償却額（償却予定表のうち、仕訳を作った行。財務帳簿を指定しないもの）。"""
	rows = frappe.db.sql("""
		select coalesce(sum(ds.depreciation_amount), 0)
		from `tabDepreciation Schedule` ds
		join `tabAsset Depreciation Schedule` ads on ads.name = ds.parent
		where ads.asset = %s and ads.docstatus = 1 and ifnull(ads.finance_book, '') = ''
			and ifnull(ds.journal_entry, '') != '' and ds.schedule_date between %s and %s
	""", (asset, start, end))
	return flt(rows[0][0])
