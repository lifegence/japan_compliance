"""伝票から電子取引データを作る（請求書・支払の画面の「電子取引データとして保存」）。"""

import frappe
from frappe import _

from japan_compliance.jp_ebook.doctype.jp_electronic_document.jp_electronic_document import DOCTYPE

# 伝票 → (受領・発行、取引先の種類、取引先の項目、書類の日付の項目、書類の番号の項目)
VOUCHERS = {
	"Sales Invoice": ("発行", "Customer", "customer", "posting_date", "name"),
	"Purchase Invoice": ("受領", "Supplier", "supplier", "bill_date", "bill_no"),
}


@frappe.whitelist()
def voucher_files(doctype, name):
	"""伝票に添付したデータと、すでに電子取引データにしたかどうか。"""
	frappe.has_permission(doctype, "read", doc=name, throw=True)
	files = frappe.get_all("File", filters={"attached_to_doctype": doctype, "attached_to_name": name, "is_folder": 0},
		fields=["file_url", "file_name"], order_by="creation")
	saved = set(frappe.get_all(DOCTYPE, filters={"reference_doctype": doctype, "reference_name": name, "docstatus": ("<", 2)}, pluck="file"))
	for f in files:
		f.saved = f.file_url in saved
	return files


@frappe.whitelist()
def make_from_voucher(doctype, name, file_url, document_type="請求書"):
	"""伝票の内容（日付・金額・取引先・番号）を写した電子取引データを下書きで作る。"""
	if doctype not in VOUCHERS:
		frappe.throw(_("{0} からは作れません。").format(_(doctype)))
	frappe.has_permission(DOCTYPE, "create", throw=True)
	voucher = frappe.get_doc(doctype, name)
	voucher.check_permission("read")
	if not frappe.db.exists("File", {"file_url": file_url, "attached_to_doctype": doctype, "attached_to_name": name}):
		frappe.throw(_("このデータは {0} に添付されていません。").format(name))
	direction, party_type, party_field, date_field, number_field = VOUCHERS[doctype]
	party = voucher.get(party_field)
	doc = frappe.get_doc({
		"doctype": DOCTYPE,
		"company": voucher.company,
		"direction": direction,
		"document_type": document_type,
		"document_number": voucher.get(number_field),
		"transaction_date": voucher.get(date_field) or voucher.posting_date,
		"amount": abs(voucher.grand_total),
		"currency": voucher.currency,
		"party_type": party_type,
		"party": party,
		"party_name": voucher.get(f"{party_field}_name") or party,
		"file": file_url,
		"reference_doctype": doctype,
		"reference_name": name,
	})
	doc.insert()
	return doc.name
