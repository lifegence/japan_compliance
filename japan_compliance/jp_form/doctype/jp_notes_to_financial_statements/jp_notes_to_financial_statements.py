"""個別注記表（会社計算規則 97〜116 条）。「ひな形を入れる」で、帳簿と設定から分かる事項を入れる。"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, fmt_money, getdate

from japan_compliance.jp_asset import depreciation as dp

PLACEHOLDER = "［　］"


class JPNotestoFinancialStatements(Document):
	def validate(self):
		if frappe.db.exists(self.doctype, {"company": self.company, "fiscal_year": self.fiscal_year, "name": ("!=", self.name)}):
			frappe.throw(_("{0} の {1} の個別注記表は既にあります。").format(self.company, self.fiscal_year))

	@frappe.whitelist()
	def fill_template(self, overwrite=0):
		"""空欄の注記に、ひな形を入れる（overwrite=1 なら入っているものも置き換える）。"""
		self.check_permission("write")
		end = getdate(frappe.db.get_value("Fiscal Year", self.fiscal_year, "year_end_date"))
		texts = {
			"accounting_policies": accounting_policies(self.company),
			"balance_sheet": balance_sheet(self.company, end),
			"equity_changes": equity_changes(self.issued_shares, self.treasury_shares),
		}
		for field, text in texts.items():
			if int(overwrite) or not (self.get(field) or "").strip():
				self.set(field, text)
		return self.as_dict()


def _ol(items):
	return "<ol>" + "".join(f"<li>{i}</li>" for i in items) + "</ol>"


def inventory_policy() -> str:
	method = frappe.db.get_single_value("Stock Settings", "valuation_method")
	name = {"FIFO": "先入先出法", "Moving Average": "移動平均法", "LIFO": "後入先出法"}.get(method)
	if not name:
		return f"棚卸資産：{PLACEHOLDER}による原価法（貸借対照表価額は収益性の低下に基づく簿価切下げの方法により算定）"
	return f"棚卸資産：{name}による原価法（貸借対照表価額は収益性の低下に基づく簿価切下げの方法により算定）"


def depreciation_policy(company) -> list[str]:
	assets = frappe.get_all("Asset", filters={"company": company, "docstatus": 1, "jp_tax_treatment": ("is", "set")},
		fields=["jp_tax_treatment", "jp_depreciation_method", "jp_asset_kind"])
	if not assets:
		return [f"有形固定資産：{PLACEHOLDER}", f"無形固定資産：{PLACEHOLDER}"]
	tangible = [a for a in assets if a.jp_tax_treatment == dp.NORMAL and a.jp_asset_kind != "無形固定資産"]
	intangible = [a for a in assets if a.jp_tax_treatment == dp.NORMAL and a.jp_asset_kind == "無形固定資産"]
	out = []
	if tangible:
		if any(a.jp_depreciation_method == dp.DECLINING for a in tangible):
			out.append("有形固定資産：定率法。ただし、1998 年 4 月 1 日以後に取得した建物（建物附属設備を除く）並びに 2016 年 4 月 1 日"
				"以後に取得した建物附属設備及び構築物は定額法。耐用年数及び残存価額は、法人税法に規定する方法と同一の基準")
		else:
			out.append("有形固定資産：定額法。耐用年数及び残存価額は、法人税法に規定する方法と同一の基準")
	if intangible:
		out.append("無形固定資産：定額法。なお、自社利用のソフトウェアは、社内における利用可能期間（5 年）に基づいている")
	if any(a.jp_tax_treatment == dp.LUMP_SUM for a in assets):
		out.append("取得価額 10 万円以上 20 万円未満の減価償却資産は、3 年間で均等償却している")
	if any(a.jp_tax_treatment in (dp.SMALL, dp.SME_SMALL) for a in assets):
		out.append("取得価額 30 万円未満（中小企業者等の特例）又は 10 万円未満の減価償却資産は、取得時に全額を費用処理している")
	return out


def tax_policy(company) -> str:
	method = frappe.db.get_value("JP Tax Settings", company, "nondeductible_method")
	text = "消費税等の会計処理は、税抜方式によっている。"
	if method == "仮払消費税等に含め決算で雑損失":
		text += "控除対象外消費税等は、当事業年度の費用として処理している。"
	elif method == "本体価格に含める":
		text += "控除対象外消費税等は、資産の取得価額又は費用に含めて処理している。"
	return text


def accounting_policies(company) -> str:
	return _ol([
		"資産の評価基準及び評価方法" + _ol([f"有価証券：{PLACEHOLDER}", inventory_policy()]),
		"固定資産の減価償却の方法" + _ol(depreciation_policy(company)),
		"引当金の計上基準" + _ol([f"貸倒引当金：債権の貸倒れによる損失に備えるため、{PLACEHOLDER}を計上している",
			f"賞与引当金：{PLACEHOLDER}"]),
		f"収益及び費用の計上基準：{PLACEHOLDER}",
		"その他計算書類の作成のための基本となる重要な事項" + _ol([tax_policy(company)]),
	])


def accumulated_depreciation(company, end) -> float:
	value = frappe.db.sql("""
		select coalesce(sum(gle.credit - gle.debit), 0) from `tabGL Entry` gle join `tabAccount` acc on acc.name = gle.account
		where gle.company = %s and gle.is_cancelled = 0 and gle.posting_date <= %s and acc.account_type = 'Accumulated Depreciation'
	""", (company, end))
	return flt(value[0][0])


def balance_sheet(company, end) -> str:
	amount = accumulated_depreciation(company, end)
	currency = frappe.get_cached_value("Company", company, "default_currency")
	return _ol([f"有形固定資産の減価償却累計額　{fmt_money(amount, 0, currency)}",
		f"担保に供している資産及び担保に係る債務：{PLACEHOLDER}"])


def equity_changes(issued, treasury) -> str:
	issued_text = f"{int(issued):,} 株" if issued else f"{PLACEHOLDER} 株"
	treasury_text = f"{int(treasury):,} 株" if treasury else "なし"
	return _ol([f"当事業年度の末日における発行済株式の総数　普通株式 {issued_text}",
		f"当事業年度の末日における自己株式の数　普通株式 {treasury_text}",
		f"当事業年度中に行った剰余金の配当に関する事項：{PLACEHOLDER}",
		f"当事業年度の末日後に行う剰余金の配当に関する事項：{PLACEHOLDER}"])
