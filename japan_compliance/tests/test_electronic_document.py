"""電子取引データ（電子帳簿保存法、JP Electronic Document）。"""

import hashlib
import io
from unittest.mock import patch

import frappe
from pypdf import PdfWriter

from japan_compliance.jp_ebook import ebook
from japan_compliance.jp_ebook.report.jp_electronic_document_search import jp_electronic_document_search as search
from japan_compliance.tests import fixtures as fx
from japan_compliance.tests.test_invoice_tax import JPTaxTestCase, make_pi

A = fx.COMPANY_A
DOCTYPE = "JP Electronic Document"


def pdf_bytes():
	"""中身の異なる（ハッシュ値の異なる）PDF。"""
	writer = PdfWriter()
	writer.add_blank_page(width=595, height=842)
	writer.add_metadata({"/Title": frappe.generate_hash(length=12)})
	out = io.BytesIO()
	writer.write(out)
	return out.getvalue()


def upload(content=None, name=None, **attached):
	content = content or pdf_bytes()
	return frappe.get_doc({
		"doctype": "File", "file_name": name or f"請求書_{frappe.generate_hash(length=8)}.pdf",
		"content": content, "is_private": 1, **attached,
	}).insert(ignore_permissions=True)


def make_doc(submit=True, **kw):
	f = upload()
	values = {
		"doctype": DOCTYPE, "company": A, "direction": "受領", "document_type": "請求書",
		"transaction_date": "2027-04-10", "amount": 11000, "party_name": "テスト仕入先C株式会社", "file": f.file_url,
	}
	values.update(kw)
	doc = frappe.get_doc(values).insert()
	if submit:
		doc.submit()
	return doc


class TestElectronicDocument(JPTaxTestCase):
	def test_hash_and_verify(self):
		doc = make_doc()
		f = frappe.get_doc("File", {"file_url": doc.file, "attached_to_doctype": DOCTYPE, "attached_to_name": doc.name})
		path = f.get_full_path()
		with open(path, "rb") as fh:
			original = fh.read()
		self.assertEqual(doc.file_hash, hashlib.sha256(original).hexdigest())
		self.assertTrue(doc.verify()["ok"])
		try:
			with open(path, "wb") as fh:
				fh.write(original + b"x")
			self.assertFalse(doc.verify()["ok"])
		finally:
			with open(path, "wb") as fh:
				fh.write(original)

	def test_submitted_cannot_be_changed_or_deleted(self):
		doc = make_doc()
		doc.reload()
		doc.amount = 1
		with self.assertRaises(frappe.ValidationError):
			doc.save()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(DOCTYPE, doc.name)
		f = frappe.get_doc("File", {"file_url": doc.file, "attached_to_doctype": DOCTYPE, "attached_to_name": doc.name})
		with self.assertRaises(frappe.ValidationError):
			f.delete()
		# 取消した後も、記録と添付は消せない
		doc.reload()
		doc.cancel()
		with self.assertRaises(frappe.ValidationError):
			frappe.delete_doc(DOCTYPE, doc.name)
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("File", f.name).delete()

	def test_correction_keeps_history(self):
		# テストの実行中は変更の履歴（Version）が作られないため、frappe.in_test を外して操作する
		with patch.object(frappe, "in_test", False):
			doc = make_doc(amount=11000)
			doc.cancel()
			amended = frappe.copy_doc(doc)
			amended.amended_from = doc.name
			amended.docstatus = 0
			amended.amount = 12100
			amended.insert()
			amended.submit()
		self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "amount"), 11000)
		self.assertEqual(frappe.db.get_value(DOCTYPE, doc.name, "docstatus"), 2)
		# 提出・取消・修正版の作成が変更の履歴に残り、監査証跡に出る
		from japan_compliance.jp_audit.report.jp_audit_trail import jp_audit_trail

		_columns, rows = jp_audit_trail.execute({"company": A, "ref_doctype": DOCTYPE, "from_date": frappe.utils.today(), "to_date": frappe.utils.today()})
		ops = {(r.docname, r.operation) for r in rows}
		self.assertTrue({(doc.name, "提出"), (doc.name, "取消"), (amended.name, "修正版の作成")} <= ops, ops)

	def test_draft_can_be_deleted(self):
		doc = make_doc(submit=False)
		frappe.delete_doc(DOCTYPE, doc.name)
		self.assertFalse(frappe.db.exists(DOCTYPE, doc.name))
		self.assertTrue(frappe.db.exists("Deleted Document", {"deleted_doctype": DOCTYPE, "deleted_name": doc.name}))

	def test_negative_amount(self):
		with self.assertRaises(frappe.ValidationError):
			make_doc(amount=-1)

	def test_make_from_purchase_invoice(self):
		pi = make_pi(items=[("ITEM-X", 2, 2500)], posting_date="2027-04-12", bill_no="INV-8841", submit=True)
		f = upload(attached_to_doctype="Purchase Invoice", attached_to_name=pi.name)
		files = ebook.voucher_files("Purchase Invoice", pi.name)
		self.assertEqual([x.file_url for x in files if not x.saved], [f.file_url])

		name = ebook.make_from_voucher("Purchase Invoice", pi.name, f.file_url)
		doc = frappe.get_doc(DOCTYPE, name)
		self.assertEqual((doc.direction, doc.party_type, doc.party, doc.document_number), ("受領", "Supplier", pi.supplier, "INV-8841"))
		self.assertEqual((str(doc.transaction_date), doc.amount), ("2027-04-12", pi.grand_total))
		self.assertEqual(doc.party_name, pi.supplier_name)
		doc.submit()
		self.assertTrue(ebook.voucher_files("Purchase Invoice", pi.name)[0].saved)

		# 伝票側の添付を消しても、電子取引データに保存したデータは残る
		frappe.get_doc("File", f.name).delete()
		self.assertTrue(doc.verify()["ok"])

	def test_make_from_voucher_requires_attachment_of_that_voucher(self):
		pi = make_pi(items=[("ITEM-X", 1, 2500)], posting_date="2027-04-12", submit=True)
		other = upload()
		with self.assertRaises(frappe.ValidationError):
			ebook.make_from_voucher("Purchase Invoice", pi.name, other.file_url)

	def test_search(self):
		tag = frappe.generate_hash(length=6)
		a = make_doc(transaction_date="2027-05-01", amount=5000, party_name=f"検索テスト{tag}商事")
		b = make_doc(transaction_date="2027-05-20", amount=50000, party_name=f"検索テスト{tag}商事")
		c = make_doc(transaction_date="2027-06-15", amount=50000, party_name=f"別の会社{tag}")
		draft = make_doc(submit=False, transaction_date="2027-05-10", amount=5000, party_name=f"検索テスト{tag}商事")

		def names(**filters):
			_columns, rows = search.execute({"company": A, **filters})
			return {r.name for r in rows} & {a.name, b.name, c.name, draft.name}

		# 取引先（一部の文字）
		self.assertEqual(names(party_name=f"検索テスト{tag}"), {a.name, b.name})
		# 取引年月日の範囲
		self.assertEqual(names(from_date="2027-05-01", to_date="2027-05-31"), {a.name, b.name})
		# 取引金額の範囲
		self.assertEqual(names(amount_from=10000, amount_to=100000), {b.name, c.name})
		self.assertEqual(names(amount_to=5000), {a.name})
		# 組み合わせ
		self.assertEqual(names(party_name=f"検索テスト{tag}", from_date="2027-05-15", amount_from=10000), {b.name})
		self.assertEqual(names(party_name=tag, amount_from=50000), {b.name, c.name})
		# 取消したものは、指定したときだけ出す
		c.cancel()
		self.assertEqual(names(party_name=tag, amount_from=50000), {b.name})
		self.assertEqual(names(party_name=tag, amount_from=50000, include_cancelled=1), {b.name, c.name})
