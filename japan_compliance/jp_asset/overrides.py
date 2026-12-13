"""償却予定表を、日本の税法の区分が設定された資産では日本の計算で作る。"""

from erpnext.assets.doctype.asset_depreciation_schedule.asset_depreciation_schedule import (
	AssetDepreciationSchedule,
)
from frappe.utils import flt, getdate

from japan_compliance.jp_asset import schedule


class JPAssetDepreciationSchedule(AssetDepreciationSchedule):
	def create_depreciation_schedule(self, fb_row=None, disposal_date=None):
		import frappe

		asset_doc = frappe.get_doc("Asset", self.asset)
		if not schedule.is_jp_asset(asset_doc):
			return super().create_depreciation_schedule(fb_row, disposal_date)
		self.disposal_date = disposal_date
		self.asset_doc = asset_doc
		self.get_finance_book_row(fb_row)
		self.fetch_asset_details()
		self.clear()
		booked = list(self.depreciation_schedule) + list(self.booked_rows_after_gap or [])
		last_booked = max((getdate(r.schedule_date) for r in booked), default=None)
		self.depreciation_schedule = booked
		for d, amount in schedule.build_rows(asset_doc, self.fb_row, disposal_date):
			if last_booked and getdate(d) <= last_booked:
				continue
			self.append("depreciation_schedule", {"schedule_date": d, "depreciation_amount": amount})
		if not disposal_date:
			self._match_total(booked)
		self.set_accumulated_depreciation()

	def _match_total(self, booked):
		"""計上済みの額が予定と違っていた場合に、残りの合計を「帳簿価額−残す額」に合わせる。"""
		target = flt(self.net_purchase_amount) - flt(self.opening_accumulated_depreciation) - flt(
			self.expected_value_after_useful_life)
		rows = [r for r in self.depreciation_schedule if not r.journal_entry]
		if not rows:
			return
		diff = target - sum(flt(r.depreciation_amount) for r in self.depreciation_schedule)
		if not diff:
			return
		while rows and flt(rows[-1].depreciation_amount) + diff <= 0:
			diff += flt(rows[-1].depreciation_amount)
			self.depreciation_schedule.remove(rows.pop())
		if rows:
			rows[-1].depreciation_amount = flt(rows[-1].depreciation_amount) + diff
		for i, r in enumerate(self.depreciation_schedule, 1):
			r.idx = i
