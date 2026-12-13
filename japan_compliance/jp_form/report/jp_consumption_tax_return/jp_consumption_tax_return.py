"""消費税申告書（一般用・原則課税）の各欄の金額。第一表と付表1-3・付表2-3 の記入用。

集計の元データは消費税集計表（jp_consumption_tax_summary）と同じ。税率ごとに次の順で計算する。
- 課税標準額：課税資産の譲渡等の対価の額（税抜）の千円未満切捨て。消費税額は、売上税額の計算方法が割戻し計算なら
  課税標準額×7.8%・6.24%、積上げ計算なら適格請求書の税額×78/100
- 返還等対価・貸倒れ・貸倒回収（控除過大調整税額）の税額は、税込の税額×78/100
- 控除対象仕入税額は全額控除（課税売上割合 95% 以上かつ課税売上高 5 億円以下）の場合だけ。そうでなければ警告する
- 差引税額は百円未満切捨て。地方消費税（譲渡割額）は差引税額×22/78 の百円未満切捨て
簡易課税・2 割特例・個別対応方式・一括比例配分方式には対応しない。
"""

from decimal import Decimal

import frappe
from frappe import _
from frappe.utils import flt

from japan_compliance.jp_form.report.jp_consumption_tax_summary import (
	jp_consumption_tax_summary as summary,
)
from japan_compliance.jp_tax import masters

RATES = (("RED8", "6.24%", Decimal("0.0624")), ("STD10", "7.8%", Decimal("0.078")))
FULL_DEDUCTION_RATIO = 95
FULL_DEDUCTION_SALES = 500000000
SALES, PURCHASE = summary.SALES, summary.PURCHASE


def execute(filters=None):
	filters = frappe._dict(filters or {})
	settings = masters.get_settings(filters.company)
	if not settings:
		frappe.throw(_("会社 {0} の JP Tax Settings がありません。").format(filters.company))
	rows = summary.collect(frappe._dict(filters, view="申告用の計算"), settings)
	result = compute(rows, settings, flt(filters.interim_national), flt(filters.interim_local))
	columns = [
		summary.col("no", "欄", "Data", 50), summary.col("item", "項目", "Data", 320),
		summary.col("red", "税率 6.24%", "Currency", 140), summary.col("std", "税率 7.8%", "Currency", 140),
		summary.col("total", "合計（第一表）", "Currency", 150), summary.col("note", "備考", "Data", 320),
	]
	return columns, result["lines"], result["message"]


def floor_hundred(value) -> int:
	return int(value) // 100 * 100


def compute(rows, settings, interim_national=0, interim_local=0):
	def amount(field, direction, kind=None, rate_code=None, cats=None):
		s = Decimal(0)
		for r in rows:
			cat = masters.get_category(r.tax_category)
			if cat.direction != direction or (kind and r.transaction_kind != kind):
				continue
			if rate_code and cat.rate_code != rate_code:
				continue
			if cats and r.tax_category not in cats:
				continue
			s += summary.dec(r.get(field))
		return s

	per = {}
	for code, _label, rate in RATES:
		gross = amount("gross_amount", SALES, "通常", code)
		if settings.sales_calc_method == "割戻し計算":
			consideration = summary.floor_yen(gross * 100 / (108 if code == "RED8" else 110))
		else:
			consideration = summary.floor_yen(amount("net_amount", SALES, "通常", code))
		base = summary.floor_thousand(consideration)
		if settings.sales_calc_method == "割戻し計算":
			tax = summary.floor_yen(Decimal(base) * rate)
		else:
			tax = summary.floor_yen(amount("posted_tax", SALES, "通常", code) * Decimal("0.78"))
		if settings.purchase_calc_method == "割戻し計算":
			p_gross = amount("gross_amount", PURCHASE, None, code)
			purchase = summary.floor_yen(p_gross * rate * 100 / (108 if code == "RED8" else 110))
		else:
			purchase = summary.floor_yen(amount("deductible_tax", PURCHASE, None, code) * Decimal("0.78"))
		def national(kind, c=code):
			return summary.floor_yen(amount("posted_tax", SALES, kind, c) * Decimal("0.78"))

		per[code] = frappe._dict(consideration=consideration, base=base, tax=tax, adjust=national("貸倒回収"),
			purchase=purchase, returns=national("返還等"), bad_debt=national("貸倒"))

	def both(field):
		return per["RED8"][field], per["STD10"][field]

	totals = {f: per["RED8"][f] + per["STD10"][f] for f in per["RED8"]}
	subtotal = totals["purchase"] + totals["returns"] + totals["bad_debt"]
	diff = totals["tax"] + totals["adjust"] - subtotal
	shortfall = max(0, -diff)  # 控除不足還付税額
	net = floor_hundred(max(0, diff))  # 差引税額
	payable = max(0, net - int(interim_national))
	interim_refund = max(0, int(interim_national) - net)
	local_refund = shortfall * 22 // 78
	local_tax = floor_hundred(net * 22 // 78)
	local_payable = max(0, local_tax - int(interim_local))
	local_interim_refund = max(0, int(interim_local) - local_tax)
	grand_total = (payable + local_payable) - (shortfall + interim_refund + local_refund + local_interim_refund)

	taxable_sales = sum(summary.dec(r.net_amount) for r in rows if r.tax_category in ("S-TAX-10", "S-TAX-8R", "S-TAX-8", "S-TAX-5")
		and r.transaction_kind not in ("貸倒", "貸倒回収"))
	export = sum(summary.dec(r.net_amount) for r in rows if r.tax_category in ("S-EXP", "S-EXM-EXP")
		and r.transaction_kind not in ("貸倒", "貸倒回収"))
	exempt = sum(summary.dec(r.net_amount) for r in rows if r.tax_category == "S-EXM" and r.transaction_kind not in ("貸倒", "貸倒回収"))
	securities = sum(summary.dec(r.net_amount) for r in rows if r.tax_category == "S-SEC") * Decimal("0.05")
	numerator = taxable_sales + export
	denominator = numerator + exempt + securities
	ratio = float(numerator / denominator * 100) if denominator else 100.0

	lines = []

	def line(no, item, red=None, std=None, total=None, note="", bold=False):
		if total is None and red is not None and std is not None:
			total = red + std
		lines.append(frappe._dict(no=no, item=item, red=red, std=std, total=total, note=note, bold=bold))

	line("", "【消費税（国税）】", bold=True)
	line("", "課税資産の譲渡等の対価の額（付表1-3 ①-1）", *both("consideration"), note=settings.sales_calc_method)
	line("①", "課税標準額", *both("base"), note="千円未満切捨て")
	line("②", "消費税額", *both("tax"),
		note="課税標準額×7.8%・6.24%" if settings.sales_calc_method == "割戻し計算" else "適格請求書の税額×78/100")
	line("③", "控除過大調整税額", *both("adjust"), note="貸倒回収に係る消費税額")
	line("④", "控除対象仕入税額", *both("purchase"), note=settings.purchase_calc_method)
	line("⑤", "返還等対価に係る税額", *both("returns"))
	line("⑥", "貸倒れに係る税額", *both("bad_debt"))
	line("⑦", "控除税額小計", per["RED8"].purchase + per["RED8"].returns + per["RED8"].bad_debt,
		per["STD10"].purchase + per["STD10"].returns + per["STD10"].bad_debt)
	line("⑧", "控除不足還付税額", total=shortfall)
	line("⑨", "差引税額", total=net, note="百円未満切捨て")
	line("⑩", "中間納付税額", total=int(interim_national))
	line("⑪", "納付税額", total=payable)
	line("⑫", "中間納付還付税額", total=interim_refund)
	line("⑮", "課税資産の譲渡等の対価の額（課税売上割合）", total=int(numerator))
	line("⑯", "資産の譲渡等の対価の額", total=int(denominator))
	line("", "課税売上割合 %", total=round(ratio, 2))
	line("", "【地方消費税】", bold=True)
	line("⑰", "地方消費税の課税標準となる消費税額：控除不足還付税額", total=shortfall)
	line("⑱", "地方消費税の課税標準となる消費税額：差引税額", total=net)
	line("⑲", "還付額", total=local_refund, note="⑰×22/78")
	line("⑳", "納税額", total=local_tax, note="⑱×22/78（百円未満切捨て）")
	line("㉑", "中間納付譲渡割額", total=int(interim_local))
	line("㉒", "納付譲渡割額", total=local_payable)
	line("㉓", "中間納付還付譲渡割額", total=local_interim_refund)
	line("㉖", "消費税及び地方消費税の合計（納付又は還付）税額", total=grand_total, note="マイナスは還付", bold=True)

	warnings = []
	if ratio < FULL_DEDUCTION_RATIO or taxable_sales > FULL_DEDUCTION_SALES:
		warnings.append(_("課税売上割合が 95% 未満、または課税売上高が 5 億円を超えるため、仕入税額の全額控除はできません。"
			"個別対応方式・一括比例配分方式の計算は、このデータでは行っていません。"))
	message = "<br>".join(warnings) if warnings else None
	return {"lines": lines, "message": message, "per_rate": per, "net": net, "local_tax": local_tax,
		"grand_total": grand_total, "ratio": ratio}
