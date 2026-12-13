"""償却資産申告書（固定資産税、地方税法 383 条）の種類別明細書の記入用データ。

賦課期日（1 月 1 日）に持っている事業用の償却資産を、前年中に取得したもの・前年前に取得したもの・前年中に減少したものに
分けて並べる。評価額は固定資産評価基準の減価残存率（旧定率法の償却率 r による。前年中取得は 1−r/2、以後は 1−r）で
計算し、取得価額の 5% を下限とする。一括償却資産と 10 万円未満の少額資産は申告の対象外。
"""

from datetime import date

import frappe
from frappe.utils import cint, flt, getdate

from japan_compliance.jp_asset import asset as jp_asset
from japan_compliance.jp_asset import depreciation as dp

CLASS_NAMES = {1: "1 構築物", 2: "2 機械及び装置", 3: "3 船舶", 4: "4 航空機", 5: "5 車両及び運搬具", 6: "6 工具・器具及び備品"}
EXEMPTION = 1500000  # 免税点（課税標準額がこれ未満なら課税されない）
INCREASE, EXISTING, DECREASE = "前年中に取得", "前年前に取得", "前年中に減少"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	data = rows(filters.company, cint(filters.year))
	return columns(), data, None, None, summary(data)


def c(fieldname, label, fieldtype="Data", width=110, options=None):
	return {"fieldname": fieldname, "label": label, "fieldtype": fieldtype, "width": width, "options": options}


def columns():
	return [
		c("section", "区分", width=110), c("asset_class", "資産の種類", width=150), c("asset", "資産", "Link", 130, "Asset"),
		c("asset_name", "資産の名称", width=160), c("qty", "数量", "Int", 60), c("acquired", "取得年月", width=110),
		c("cost", "取得価額", "Currency", 120), c("life", "耐用年数", width=70), c("residual_rate", "減価残存率", width=90),
		c("value", "評価額", "Currency", 120), c("reason", "減少の事由", width=90),
	]


def rows(company, year):
	levy = date(year, 1, 1)
	prev_start = date(year - 1, 1, 1)
	assets = frappe.get_all("Asset", filters={"company": company, "docstatus": 1, "jp_property_tax": "申告する",
		"jp_tax_treatment": ("in", [dp.NORMAL, dp.SME_SMALL])}, fields=["name"], order_by="purchase_date, name")
	out = []
	for a in assets:
		doc = frappe.get_doc("Asset", a.name)
		acquired = jp_asset.acquired_on(doc)
		if acquired >= levy:
			continue
		cls = jp_asset.PROPERTY_TAX_CLASS.get(doc.jp_asset_kind)
		if not cls:
			continue
		disposal = getdate(doc.disposal_date) if doc.disposal_date else None
		base = {"asset_class": CLASS_NAMES[cls], "class_no": cls, "asset": doc.name, "asset_name": doc.asset_name,
			"qty": cint(doc.asset_quantity) or 1, "acquired": dp.wareki_month(acquired), "cost": flt(doc.net_purchase_amount),
			"life": f"{cint(doc.jp_useful_life)}年"}
		if disposal and disposal < levy:
			if disposal >= prev_start:
				out.append({**base, "section": DECREASE, "reason": "売却" if doc.status == "Sold" else "滅失・除却"})
			continue
		levies = year - acquired.year
		out.append({**base, "section": INCREASE if levies == 1 else EXISTING,
			"residual_rate": f"{dp.residual_rate(doc.jp_useful_life, levies == 1):.4f}".rstrip("0"),
			"value": dp.property_tax_value(doc.net_purchase_amount, doc.jp_useful_life, levies)})
	order = {INCREASE: 1, EXISTING: 0, DECREASE: 2}
	return sorted(out, key=lambda r: (order[r["section"]], r["class_no"], r["acquired"]))


def summary(data):
	held = [r for r in data if r["section"] != DECREASE]
	total_cost = sum(r["cost"] for r in held)
	total_value = sum(r["value"] for r in held)
	return [
		{"label": "取得価額の合計（賦課期日現在）", "value": total_cost, "datatype": "Currency"},
		{"label": "評価額の合計", "value": total_value, "datatype": "Currency"},
		{"label": "前年中に減少した資産の取得価額", "value": sum(r["cost"] for r in data if r["section"] == DECREASE),
			"datatype": "Currency"},
		{"label": "免税点（150 万円）", "value": "未満（課税されない見込み）" if total_value < EXEMPTION else "以上",
			"datatype": "Data"},
	]
