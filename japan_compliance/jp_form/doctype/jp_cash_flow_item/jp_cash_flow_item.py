"""資金繰り表の定期的な入出金（家賃・給与・借入金の返済など）。"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate


class JPCashFlowItem(Document):
	def validate(self):
		if self.end_date and getdate(self.end_date) < getdate(self.start_date):
			frappe.throw(_("終了日は開始日より後にしてください。"))
		if self.frequency in ("毎月", "毎年") and not (1 <= int(self.day_of_month or 0) <= 31 or int(self.day_of_month or 0) == 99):
			frappe.throw(_("日は 1〜31（月末は 99）で入れてください。"))
