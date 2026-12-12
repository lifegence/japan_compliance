"""電子取引データの検索（電子帳簿保存法施行規則 第4条第1項・第2条第6項第5号）。

取引年月日・取引金額・取引先を条件にでき、日付と金額は範囲で指定でき、複数の条件を組み合わせられる。
結果はレポートの出力機能で CSV・Excel にでき、税務職員のダウンロードの求めに応じられる。
"""

import frappe
from frappe import _

DOCTYPE = "JP Electronic Document"
DOCSTATUS = {0: "下書き", 1: "提出済", 2: "取消済"}


def execute(filters=None):
	return columns(), data(frappe._dict(filters or {}))


def conditions(filters):
	cond = {"docstatus": ("in", (1, 2)) if filters.get("include_cancelled") else 1}
	if filters.get("company"):
		cond["company"] = filters.company
	if filters.get("from_date") and filters.get("to_date"):
		cond["transaction_date"] = ("between", [filters.from_date, filters.to_date])
	elif filters.get("from_date"):
		cond["transaction_date"] = (">=", filters.from_date)
	elif filters.get("to_date"):
		cond["transaction_date"] = ("<=", filters.to_date)
	amount_from, amount_to = filters.get("amount_from"), filters.get("amount_to")
	if amount_from not in (None, "") and amount_to not in (None, ""):
		cond["amount"] = ("between", [amount_from, amount_to])
	elif amount_from not in (None, ""):
		cond["amount"] = (">=", amount_from)
	elif amount_to not in (None, ""):
		cond["amount"] = ("<=", amount_to)
	if filters.get("party_name"):
		cond["party_name"] = ("like", f"%{filters.party_name}%")
	for field in ("direction", "document_type"):
		if filters.get(field):
			cond[field] = filters[field]
	if filters.get("document_number"):
		cond["document_number"] = ("like", f"%{filters.document_number}%")
	return cond


def data(filters):
	rows = frappe.get_list(DOCTYPE, filters=conditions(filters), fields=[
		"name", "transaction_date", "amount", "currency", "party_name", "direction", "document_type", "document_number",
		"exchanged_on", "received_via", "file", "file_hash", "reference_doctype", "reference_name", "docstatus",
	], order_by="transaction_date, name")
	for r in rows:
		r.status = _(DOCSTATUS[r.docstatus])
	return rows


def columns():
	return [
		{"fieldname": "transaction_date", "label": _("取引年月日"), "fieldtype": "Date", "width": 110},
		{"fieldname": "amount", "label": _("取引金額"), "fieldtype": "Currency", "options": "currency", "width": 120},
		{"fieldname": "party_name", "label": _("取引先"), "fieldtype": "Data", "width": 200},
		{"fieldname": "direction", "label": _("受領・発行"), "fieldtype": "Data", "width": 80},
		{"fieldname": "document_type", "label": _("書類の種類"), "fieldtype": "Data", "width": 90},
		{"fieldname": "document_number", "label": _("書類の番号"), "fieldtype": "Data", "width": 130},
		{"fieldname": "name", "label": _("電子取引データ"), "fieldtype": "Link", "options": DOCTYPE, "width": 140},
		{"fieldname": "file", "label": _("データ"), "fieldtype": "Data", "width": 220},
		{"fieldname": "exchanged_on", "label": _("受領日・発行日"), "fieldtype": "Date", "width": 110},
		{"fieldname": "received_via", "label": _("受け取り方・送り方"), "fieldtype": "Data", "width": 120},
		{"fieldname": "reference_doctype", "label": _("伝票の種類"), "fieldtype": "Data", "width": 110},
		{"fieldname": "reference_name", "label": _("伝票"), "fieldtype": "Dynamic Link", "options": "reference_doctype", "width": 140},
		{"fieldname": "status", "label": _("状態"), "fieldtype": "Data", "width": 70},
		{"fieldname": "file_hash", "label": _("ハッシュ値（SHA-256）"), "fieldtype": "Data", "width": 200},
		{"fieldname": "currency", "label": _("通貨"), "fieldtype": "Link", "options": "Currency", "hidden": 1},
	]
