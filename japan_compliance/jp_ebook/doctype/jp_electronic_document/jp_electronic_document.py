"""電子取引データ（電子帳簿保存法 第7条、施行規則 第4条）。

メール・Web などでやり取りした請求書・領収書などのデータを、受け取った・送ったままの形で保存する。

- 真実性：提出した後は変えられない。訂正は取消と修正版の作成で行い、変更の履歴（Version）と元の版が残る。
  提出済・取消済は削除できず、添付したデータも削除できない（施行規則 第4条第1項第3号）。
- 可視性：取引年月日・取引金額・取引先で検索できる（「電子取引データの検索」レポート）。
- 保存したデータのハッシュ値（SHA-256）を記録し、後から変わっていないかを確かめられる。
"""

import hashlib

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

DOCTYPE = "JP Electronic Document"


class JPElectronicDocument(Document):
	def validate(self):
		if self.docstatus == 0:
			self.status = "下書き"
		if flt(self.amount) < 0:
			frappe.throw(_("取引金額は 0 以上で入れてください。返品などの書類も、書類に書かれた金額をそのまま入れます。"))
		if self.party and not self.party_name:
			self.party_name = party_name(self.party_type, self.party)
		if not self.currency:
			self.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		self.file_hash = file_hash(self.file)

	def before_submit(self):
		if not self.file_hash:
			frappe.throw(_("添付したデータを読み取れません。"))
		self.status = "提出済"

	def before_cancel(self):
		# 状態の項目が変わることで、取消が変更の履歴（Version）と監査証跡に残る
		self.status = "取消済"

	def on_submit(self):
		attach_copy(self)

	def on_trash(self):
		if self.docstatus in (1, 2):
			frappe.throw(_("提出済・取消済の電子取引データは削除できません。訂正は取消と修正版の作成で行ってください。"))

	@frappe.whitelist()
	def verify(self):
		"""保存したデータが提出のときから変わっていないかを確かめる。"""
		current = file_hash(self.file)
		ok = bool(current) and current == self.file_hash
		return {"ok": ok, "stored": self.file_hash, "current": current}


def party_name(party_type, party):
	field = {"Customer": "customer_name", "Supplier": "supplier_name"}.get(party_type)
	return frappe.db.get_value(party_type, party, field) if field else party


def file_doc(file_url):
	if not file_url:
		return None
	name = frappe.db.get_value("File", {"file_url": file_url}, "name", order_by="creation desc")
	return frappe.get_doc("File", name) if name else None


def file_hash(file_url):
	"""添付データの SHA-256。File.get_content は文字列に変えることがあるため、ファイルのバイト列を直接読む。"""
	f = file_doc(file_url)
	if not f:
		return None
	try:
		with open(f.get_full_path(), "rb") as fh:
			return hashlib.sha256(fh.read()).hexdigest()
	except OSError:
		return None


def attach_copy(doc):
	"""伝票に添付したデータから作ったときも、電子取引データ自身に添付しておく。

	伝票の下書きを削除してその添付が消えても、ファイルは他の添付から参照されている限りディスクに残る。
	"""
	if frappe.db.exists("File", {"file_url": doc.file, "attached_to_doctype": DOCTYPE, "attached_to_name": doc.name}):
		return
	src = file_doc(doc.file)
	frappe.get_doc({
		"doctype": "File",
		"file_url": doc.file,
		"file_name": src.file_name,
		"is_private": src.is_private,
		"attached_to_doctype": DOCTYPE,
		"attached_to_name": doc.name,
	}).insert(ignore_permissions=True)


def deny_file_delete(doc, method=None):
	"""File の on_trash：提出済・取消済の電子取引データに添付したデータは削除できない。"""
	if doc.attached_to_doctype != DOCTYPE or not doc.attached_to_name:
		return
	if frappe.db.get_value(DOCTYPE, doc.attached_to_name, "docstatus") in (1, 2):
		frappe.throw(_("電子取引データ {0} に保存したデータは削除できません。").format(doc.attached_to_name))
