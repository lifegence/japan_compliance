"""資産（Asset）の検査と、償却の設定（finance book）を日本の税法の区分に合わせる。"""

from datetime import date

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from japan_compliance.jp_asset import depreciation as dp
from japan_compliance.jp_asset import schedule

TITLE = "日本の税法の償却"
# 定額法しか選べない資産（法人税法施行令 48 条の 2 第 1 項）：種類と、その取得日の下限
STRAIGHT_ONLY = {"建物": date(1998, 4, 1), "建物附属設備": date(2016, 4, 1), "構築物": date(2016, 4, 1), "無形固定資産": date(1, 1, 1)}
NOT_DECLARED = ("建物", "無形固定資産", "車両及び運搬具")
# 償却資産申告書の資産の種類（1 構築物 … 6 工具・器具及び備品）
PROPERTY_TAX_CLASS = {"建物附属設備": 1, "構築物": 1, "機械及び装置": 2, "船舶": 3, "航空機": 4, "車両及び運搬具": 5,
	"工具": 6, "器具及び備品": 6, "その他": 6}


def acquired_on(doc) -> date:
	return getdate(doc.purchase_date or doc.available_for_use_date)


def before_validate(doc, method=None):
	if not schedule.is_jp_asset(doc):
		return
	if doc.jp_tax_treatment != dp.NORMAL:  # 資産分類から入った償却方法・耐用年数は使わない（30 万円未満は申告に耐用年数を使う）
		doc.jp_depreciation_method = None
		if doc.jp_tax_treatment != dp.SME_SMALL:
			doc.jp_useful_life = 0
	check(doc)
	if not doc.jp_property_tax:
		doc.jp_property_tax = "申告しない" if doc.jp_asset_kind in NOT_DECLARED else "申告する"
	if cint(doc.calculate_depreciation) and doc.available_for_use_date and flt(doc.net_purchase_amount) > 0:
		set_finance_books(doc)


def check(doc):
	treatment, cost = doc.jp_tax_treatment, flt(doc.net_purchase_amount)
	if treatment in dp.LIMITS and cost >= dp.LIMITS[treatment]:
		frappe.throw(_("{0} にできるのは取得価額が {1:,} 円未満の資産です（この資産は {2:,.0f} 円）。").format(
			treatment, dp.LIMITS[treatment], cost), title=_(TITLE))
	if treatment == dp.SME_SMALL and not dp.MIN_LIFE <= cint(doc.jp_useful_life) <= dp.MAX_LIFE:
		frappe.throw(_("30 万円未満の少額資産も、償却資産の申告のために法定耐用年数（{0}〜{1} 年）を入れてください。").format(
			dp.MIN_LIFE, dp.MAX_LIFE), title=_(TITLE))
	if treatment != dp.NORMAL:
		return
	if doc.jp_depreciation_method not in dp.METHODS:
		frappe.throw(_("償却方法（定額法・定率法）を選んでください。"), title=_(TITLE))
	if not dp.MIN_LIFE <= cint(doc.jp_useful_life) <= dp.MAX_LIFE:
		frappe.throw(_("法定耐用年数は {0}〜{1} 年で入れてください。").format(dp.MIN_LIFE, dp.MAX_LIFE), title=_(TITLE))
	on = acquired_on(doc)
	limit = STRAIGHT_ONLY.get(doc.jp_asset_kind)
	if doc.jp_depreciation_method == dp.DECLINING and limit and on >= limit:
		frappe.throw(_("{0} は定額法で償却します（定率法は選べません）。").format(doc.jp_asset_kind), title=_(TITLE))
	if doc.jp_depreciation_method == dp.DECLINING and on < dp.DECLINING_FROM:
		frappe.throw(_("2012 年 3 月 31 日以前に取得した資産の定率法（250% 定率法・旧定率法）には、まだ対応していません。"), title=_(TITLE))
	if doc.jp_depreciation_method == dp.STRAIGHT and on < dp.STRAIGHT_FROM:
		frappe.throw(_("2007 年 3 月 31 日以前に取得した資産の旧定額法には、まだ対応していません。"), title=_(TITLE))


def set_finance_books(doc):
	"""償却の方法・回数・開始日・残す額を、日本の計算に合わせて入れる（ERPNext の検査を通すため）。"""
	if not doc.get("finance_books"):
		doc.append("finance_books", {"frequency_of_depreciation": 12})
	residual = dp.MEMO_VALUE if doc.jp_tax_treatment == dp.NORMAL else 0
	for row in doc.finance_books:
		row.depreciation_method = "Straight Line"
		row.frequency_of_depreciation = cint(row.frequency_of_depreciation) or 12
		row.salvage_value_percentage = 0
		row.expected_value_after_useful_life = residual
		row.daily_prorata_based = 0
		row.shift_based = 0
		rows = schedule.build_rows(doc, row)
		if not rows:
			frappe.throw(_("償却する額がありません。"), title=_(TITLE))
		row.depreciation_start_date = rows[0][0]
		row.total_number_of_depreciations = len(rows) + cint(doc.opening_number_of_booked_depreciations)


def validate_sme_small_total(doc, method=None):
	"""中小企業者等の少額減価償却資産は、事業年度ごとに合計 300 万円まで（措置法 67 条の 5）。"""
	if doc.get("jp_tax_treatment") != dp.SME_SMALL or not doc.available_for_use_date:
		return
	start = schedule.first_fiscal_year_start(doc.company, getdate(doc.available_for_use_date))
	end = frappe.utils.add_days(frappe.utils.add_months(start, 12), -1)
	others = frappe.get_all("Asset", filters={"company": doc.company, "jp_tax_treatment": dp.SME_SMALL, "docstatus": 1,
		"available_for_use_date": ("between", [start, end]), "name": ("!=", doc.name)}, pluck="net_purchase_amount")
	total = sum(flt(x) for x in others) + flt(doc.net_purchase_amount)
	if total > dp.SME_SMALL_ANNUAL_LIMIT:
		frappe.throw(_("中小企業者等の少額減価償却資産は、事業年度ごとに合計 {0:,} 円までです（この年度は {1:,.0f} 円になります）。").format(
			dp.SME_SMALL_ANNUAL_LIMIT, total), title=_(TITLE))
