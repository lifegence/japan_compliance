"""固定資産の日本の税法による償却（JP-ASSET）。計算例は国税庁タックスアンサー No.2106・5410 と固定資産評価基準による。"""

import unittest
from datetime import date

import frappe
from frappe.utils import getdate

from japan_compliance.jp_asset import depreciation as dp
from japan_compliance.jp_asset.report.jp_depreciable_assets_return import (
	jp_depreciable_assets_return as ret,
)
from japan_compliance.jp_asset.report.jp_depreciation_limit import (
	jp_depreciation_limit as limit,
)
from japan_compliance.tests import fixtures as fx
from japan_compliance.tests.test_invoice_tax import JPTaxTestCase

A = fx.COMPANY_A  # 4 月〜3 月の事業年度
CATEGORY = "テスト器具備品（税法）"
STANDARD_CATEGORY = "テスト器具備品（標準）"
ITEM = "TEST-JP-ASSET"
STANDARD_ITEM = "TEST-STD-ASSET"
LOCATION = "テスト本社"


class TestCalculation(unittest.TestCase):
	def test_rates_from_ordinance(self):
		r = dp.rates(10)
		self.assertEqual([str(r[k]) for k in ("straight", "declining", "revised", "guarantee", "old_declining")],
			["0.100", "0.200", "0.250", "0.06552", "0.206"])
		r = dp.rates(5)
		self.assertEqual([str(r[k]) for k in ("declining", "revised", "guarantee")], ["0.400", "0.500", "0.10800"])
		self.assertIsNone(dp.rates(2)["guarantee"])
		with self.assertRaises(ValueError):
			dp.rates(1)

	def test_declining_200_switches_to_revised_rate(self):
		"""取得価額 100 万円・耐用年数 10 年：7 年目に調整前償却額 52,428 円が償却保証額 65,520 円を下回り、改定償却率に切り替える。"""
		p = dp.plan(1000000, dp.NORMAL, dp.DECLINING, 10)
		self.assertEqual(dp.guarantee_amount(1000000, 10), 65520)
		self.assertEqual([y.amount for y in p.years],
			[200000, 160000, 128000, 102400, 81920, 65536, 65536, 65536, 65536, 65535])
		self.assertEqual((p.years[6].revised, p.years[6].base), (True, 262144))
		self.assertFalse(p.years[5].revised)
		self.assertEqual(sum(y.amount for y in p.years), 999999)  # 備忘価額 1 円を残す

	def test_straight_line(self):
		p = dp.plan(1000000, dp.NORMAL, dp.STRAIGHT, 10)
		self.assertEqual([y.amount for y in p.years], [100000] * 9 + [99999])

	def test_first_year_is_prorated_by_month(self):
		"""事業年度の途中から使う：月数（1 か月未満は 1 か月）で按分し、1 円未満を切り捨てる。"""
		self.assertEqual(dp.months_in_use(date(2026, 7, 20), date(2027, 3, 31)), 9)
		p = dp.plan(1000000, dp.NORMAL, dp.DECLINING, 10, first_months=9)
		self.assertEqual([y.amount for y in p.years[:3]], [150000, 170000, 136000])
		p = dp.plan(333333, dp.NORMAL, dp.STRAIGHT, 3, first_months=5)
		self.assertEqual(p.years[0].amount, 46388)  # 333,333 × 0.334 → 111,333（切捨て）× 5/12 → 46,388

	def test_two_year_life(self):
		self.assertEqual([y.amount for y in dp.plan(500000, dp.NORMAL, dp.DECLINING, 2).years], [499999])

	def test_lump_sum_and_small(self):
		self.assertEqual([y.amount for y in dp.plan(150000, dp.LUMP_SUM, first_months=1).years], [50000, 50000, 50000])
		self.assertEqual([y.amount for y in dp.plan(190001, dp.LUMP_SUM).years], [63333, 63333, 63335])
		self.assertEqual([y.amount for y in dp.plan(98000, dp.SMALL).years], [98000])

	def test_disposal_year(self):
		year = dp.plan(1000000, dp.NORMAL, dp.STRAIGHT, 10).years[3]
		self.assertEqual(dp.disposal_amount(year, 6), 50000)

	def test_property_tax_value(self):
		"""評価額：前年中取得は 1−r/2（10 年は 0.897）、以後は 1−r（0.794）。取得価額の 5% を下限にする。"""
		self.assertEqual(dp.property_tax_value(1000000, 10, 1), 897000)
		self.assertEqual(dp.property_tax_value(1000000, 10, 2), 712218)
		self.assertEqual(dp.property_tax_value(1000000, 5, 30), 50000)
		self.assertEqual(dp.wareki_month(date(2026, 7, 20)), "令和8年7月")
		self.assertEqual(dp.wareki_month(date(2019, 5, 1)), "令和元年5月")


def ensure_asset_masters():
	if not frappe.db.exists("Location", LOCATION):
		frappe.get_doc({"doctype": "Location", "location_name": LOCATION}).insert(ignore_permissions=True)
	if not frappe.db.exists("Asset Category", CATEGORY):
		frappe.get_doc({"doctype": "Asset Category", "asset_category_name": CATEGORY, "jp_tax_treatment": dp.NORMAL,
			"jp_asset_kind": "器具及び備品", "jp_depreciation_method": dp.DECLINING, "jp_useful_life": 5,
			"accounts": [{"company_name": A, "fixed_asset_account": "12106 - 工具器具備品 - TA",
				"accumulated_depreciation_account": "12108 - 減価償却累計額 - TA", "depreciation_expense_account": "736 - 減価償却費 - TA"}],
		}).insert(ignore_permissions=True)
	if not frappe.db.exists("Asset Category", STANDARD_CATEGORY):
		frappe.get_doc({"doctype": "Asset Category", "asset_category_name": STANDARD_CATEGORY,
			"accounts": [{"company_name": A, "fixed_asset_account": "12106 - 工具器具備品 - TA",
				"accumulated_depreciation_account": "12108 - 減価償却累計額 - TA", "depreciation_expense_account": "736 - 減価償却費 - TA"}],
		}).insert(ignore_permissions=True)
	for code, category in ((ITEM, CATEGORY), (STANDARD_ITEM, STANDARD_CATEGORY)):
		if not frappe.db.exists("Item", code):
			frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": "テスト備品", "item_group": fx.leaf("Item Group"),
				"stock_uom": "Nos", "is_stock_item": 0, "is_fixed_asset": 1, "asset_category": category}).insert(ignore_permissions=True)
	frappe.db.set_value("Company", A, {"disposal_account": "12106 - 工具器具備品 - TA", "depreciation_cost_center": "Main - TA"})


def make_asset(cost=1000000, in_use="2026-04-01", frequency=12, submit=True, **kw):
	values = {"doctype": "Asset", "asset_name": "テスト複合機", "item_code": ITEM, "asset_category": CATEGORY, "company": A,
		"location": LOCATION, "purchase_date": in_use, "available_for_use_date": in_use, "net_purchase_amount": cost,
		"purchase_amount": cost, "asset_type": "Existing Asset", "calculate_depreciation": 1,
		"finance_books": [{"frequency_of_depreciation": frequency}]}
	values.update(kw)
	doc = frappe.get_doc(values).insert(ignore_permissions=True)
	if submit:
		doc.submit()
	return doc


def schedule_rows(asset):
	name = frappe.db.get_value("Asset Depreciation Schedule", {"asset": asset, "docstatus": ("<", 2)}, "name",
		order_by="creation desc")
	return [(str(r.schedule_date), r.depreciation_amount) for r in frappe.get_doc("Asset Depreciation Schedule", name).depreciation_schedule]


class TestAssetSchedule(JPTaxTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_asset_masters()

	def test_yearly_declining_schedule(self):
		"""5 年・定率法（0.400、改定 0.500、保証率 0.108）、7 月から使う：初年度は 9 か月分。"""
		doc = make_asset(cost=1000000, in_use="2026-07-20")
		self.assertEqual(doc.finance_books[0].depreciation_method, "Straight Line")
		self.assertEqual(doc.finance_books[0].expected_value_after_useful_life, 1)
		rows = schedule_rows(doc.name)
		amounts = [a for _, a in rows]
		expected = [y.amount for y in dp.plan(1000000, dp.NORMAL, dp.DECLINING, 5, first_months=9).years]
		self.assertEqual(amounts, expected)
		self.assertEqual(rows[0], ("2027-03-31", 300000))  # 400,000 × 9/12
		self.assertEqual(rows[1][0], "2028-03-31")
		self.assertEqual(sum(amounts), 999999)
		self.assertEqual(doc.finance_books[0].total_number_of_depreciations, len(rows))

	def test_monthly_schedule(self):
		"""毎月計上：年の額を、使っていた月に均等に割り振り、端数は年の最後の月に寄せる。"""
		doc = make_asset(cost=1000000, in_use="2026-10-05", frequency=1,
			jp_depreciation_method=dp.STRAIGHT, jp_useful_life=3)
		rows = schedule_rows(doc.name)
		first_year = [a for d, a in rows if d <= "2027-03-31"]
		self.assertEqual(rows[0][0], "2026-10-31")
		self.assertEqual(len(first_year), 6)
		self.assertEqual(sum(first_year), 167000)  # 334,000 × 6/12
		self.assertEqual(first_year[:5], [27833] * 5)
		self.assertEqual(sum(a for _, a in rows), 999999)

	def test_lump_sum_asset(self):
		doc = make_asset(cost=180000, in_use="2027-02-10", jp_tax_treatment=dp.LUMP_SUM)
		self.assertEqual(doc.finance_books[0].expected_value_after_useful_life, 0)
		self.assertEqual((doc.jp_depreciation_method, doc.jp_useful_life), (None, 0))  # 資産分類の定率法・5 年は使わない
		self.assertEqual(schedule_rows(doc.name), [("2027-03-31", 60000), ("2028-03-31", 60000), ("2029-03-31", 60000)])
		with self.assertRaises(frappe.ValidationError):
			make_asset(cost=200000, jp_tax_treatment=dp.LUMP_SUM)

	def test_rules(self):
		with self.assertRaises(frappe.ValidationError):  # 建物附属設備（2016 年 4 月以後の取得）は定額法だけ
			make_asset(jp_asset_kind="建物附属設備", jp_useful_life=15)
		with self.assertRaises(frappe.ValidationError):
			make_asset(cost=300000, jp_tax_treatment=dp.SME_SMALL)
		with self.assertRaises(frappe.ValidationError):
			make_asset(purchase_date="2011-04-01", available_for_use_date="2011-04-01")

	def test_sme_small_annual_limit(self):
		for _ in range(10):
			make_asset(cost=290000, in_use="2026-05-01", jp_tax_treatment=dp.SME_SMALL)
		with self.assertRaises(frappe.ValidationError):  # 290,000 × 11 = 3,190,000 円
			make_asset(cost=290000, in_use="2026-06-01", jp_tax_treatment=dp.SME_SMALL)

	def test_standard_assets_untouched(self):
		doc = make_asset(asset_category=STANDARD_CATEGORY, item_code=STANDARD_ITEM,
			finance_books=[{"depreciation_method": "Straight Line", "frequency_of_depreciation": 12,
				"total_number_of_depreciations": 5, "depreciation_start_date": "2027-03-31"}])
		self.assertEqual([a for _, a in schedule_rows(doc.name)], [200000] * 5)

	def test_disposal_reschedules_with_months_held(self):
		from erpnext.assets.doctype.asset.depreciation import scrap_asset

		doc = make_asset(cost=1200000, in_use="2025-04-01", jp_depreciation_method=dp.STRAIGHT, jp_useful_life=6)
		scrap_asset(doc.name, "2026-09-15")
		rows = schedule_rows(doc.name)
		self.assertEqual(rows, [("2026-03-31", 200400), ("2026-09-15", 100200)])  # 1,200,000 × 0.167、2 年目は 6 か月分
		fy = frappe.db.get_value("Fiscal Year", {"year_start_date": "2026-04-01"}, "name")
		row = next(r for r in limit.execute({"company": A, "fiscal_year": fy})[1] if r["asset"] == doc.name)
		self.assertEqual((row["opening"], row["months"], row["limit"], row["booked"]), (999600, "6か月", 100200, 100200))

	def test_limit_report(self):
		doc = make_asset(cost=1000000, in_use="2026-04-01")
		fy = frappe.db.get_value("Fiscal Year", {"year_start_date": "2027-04-01"}, "name")
		row = next(r for r in limit.execute({"company": A, "fiscal_year": fy})[1] if r["asset"] == doc.name)
		self.assertEqual((row["form"], row["opening"], row["limit"], row["months"]), ("別表十六（二）", 600000, 240000, "12か月"))
		self.assertEqual((row["rate"], row["guarantee"]), ("0.400", 108000))
		self.assertEqual((row["booked"], row["shortfall"]), (0, 240000))  # 仕訳はまだ作っていない

	def test_property_tax_return(self):
		old = make_asset(cost=1000000, in_use="2026-04-01", jp_useful_life=10)
		new = make_asset(cost=500000, in_use="2027-06-01", jp_useful_life=10)
		lump = make_asset(cost=150000, in_use="2027-06-01", jp_tax_treatment=dp.LUMP_SUM)
		car = make_asset(cost=800000, in_use="2027-06-01", jp_asset_kind="車両及び運搬具", jp_useful_life=6)
		_cols, data, _, _, _summary = ret.execute({"company": A, "year": 2028})
		by = {r["asset"]: r for r in data}
		self.assertEqual((by[old.name]["section"], by[old.name]["value"]), (ret.EXISTING, 712218))
		self.assertEqual((by[new.name]["section"], by[new.name]["value"], by[new.name]["acquired"]), (ret.INCREASE, 448500, "令和9年6月"))
		self.assertEqual(by[new.name]["asset_class"], "6 工具・器具及び備品")
		self.assertNotIn(lump.name, by)  # 一括償却資産は対象外
		self.assertNotIn(car.name, by)  # 車両は既定で申告しない（自動車税の対象）
		self.assertEqual(getdate(old.available_for_use_date), date(2026, 4, 1))
