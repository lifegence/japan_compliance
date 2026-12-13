"""標準 DocType に追加する項目（税区分定義「ERPNext実装対応」、インボイス要件 6章、C-1・C-2）。"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

# 帳簿のみ保存の特例の金額基準と住所（INV-46。Q&A 問110）
SPECIAL_CASE_LIMIT = 30000  # 1 回の取引（伝票）の税込金額
# 3 万円以上は特例の対象外（請求書等の保存が必要）
INVOICE_REQUIRED_FROM_LIMIT = ("公共交通機関特例", "自動販売機・自動サービス機特例")
# 3 万円以上は相手方の住所又は所在地の記載が必要
ADDRESS_REQUIRED_FROM_LIMIT = ("入場券等回収特例",)
# 業法で帳簿に相手方の住所の記載が義務付けられる取引だけ住所が必要（古物商・質屋・宅建業者。再生資源事業者の消費者等からの仕入は不要）
ADDRESS_REQUIRED_BY_LAW = ("古物等の購入特例",)
ADDRESS_DESCRIPTION = "入場券等回収特例で税込 3 万円以上、古物等の購入特例で業法の義務がある取引は必須"
SPECIAL_CASES = "\n公共交通機関特例\n出張旅費等特例\n通勤手当\n自動販売機・自動サービス機特例\n入場券等回収特例\n古物等の購入特例\n郵便切手類特例"


def _law_field(insert_after):
	return dict(fieldname="jp_address_required_by_law", fieldtype="Check", label="業法で相手方の住所の記載が義務付けられる取引",
		insert_after=insert_after, depends_on="eval:doc.jp_special_case=='古物等の購入特例'",
		description="古物商・質屋・宅建業者の業法で、帳簿に相手方の住所の記載が必要な取引")


def _invoice_fields(insert_after, purchase):
	fields = [
		dict(fieldname="jp_tax_section", fieldtype="Section Break", label="日本の消費税", insert_after=insert_after, collapsible=1),
		dict(fieldname="jp_transaction_date", fieldtype="Date", label="取引日（引渡日・役務の完了日）", insert_after="jp_tax_section",
			description="税率・控除割合の適用日。空欄なら計上日"),
		dict(fieldname="jp_tax_inclusive", fieldtype="Check", label="内税（単価は税込）", insert_after="jp_transaction_date"),
	]
	last = "jp_tax_inclusive"
	if purchase:
		fields += [
			dict(fieldname="jp_stated_tax_std", fieldtype="Currency", label="請求書記載の消費税額（10%）", insert_after=last,
				options="currency", description="請求書等積上げ。空欄なら自動計算"),
			dict(fieldname="jp_stated_tax_red", fieldtype="Currency", label="請求書記載の消費税額（軽減8%）", insert_after="jp_stated_tax_std",
				options="currency"),
			dict(fieldname="jp_special_case", fieldtype="Select", label="帳簿のみ保存の特例", options=SPECIAL_CASES, insert_after="jp_stated_tax_red"),
			_law_field("jp_special_case"),
			dict(fieldname="jp_counterparty_address", fieldtype="Small Text", label="相手方の住所又は所在地", insert_after="jp_address_required_by_law",
				depends_on="jp_special_case", description=ADDRESS_DESCRIPTION),
		]
		last = "jp_counterparty_address"
	fields += [
		dict(fieldname="jp_tax_cb", fieldtype="Column Break", insert_after=last),
		dict(fieldname="jp_tax_breakdown", fieldtype="Table", label="税区分ごとの計算結果", options="JP Tax Breakdown",
			insert_after="jp_tax_cb", read_only=1, no_copy=1),
		dict(fieldname="jp_calc_snapshot", fieldtype="Small Text", label="計算時の設定", insert_after="jp_tax_breakdown",
			read_only=1, no_copy=1, hidden=1),
	]
	return fields


def _item_fields(insert_after):
	return [
		dict(fieldname="jp_tax_category", fieldtype="Link", label="税区分", options="JP Tax Category", insert_after=insert_after,
			in_list_view=1, columns=2),
		dict(fieldname="jp_tax_reason", fieldtype="Data", label="税区分の選択理由", insert_after="jp_tax_category",
			description="旧税率（経過措置）など理由が必要な区分のみ"),
	]


CUSTOM_FIELDS = {
	"Item": [
		dict(fieldname="jp_reduced_rate", fieldtype="Check", label="軽減税率対象", insert_after="item_group"),
		dict(fieldname="jp_sales_tax_category", fieldtype="Link", label="売上の既定税区分", options="JP Tax Category", insert_after="jp_reduced_rate"),
		dict(fieldname="jp_purchase_tax_category", fieldtype="Link", label="仕入の既定税区分", options="JP Tax Category",
			insert_after="jp_sales_tax_category"),
	],
	"Customer": [
		dict(fieldname="jp_honorific", fieldtype="Select", label="宛名の敬称", options="御中\n様", default="御中", insert_after="customer_name"),
		dict(fieldname="jp_tax_class", fieldtype="Select", label="消費税の取引区分", options="国内課税\n輸出（国外）", default="国内課税",
			insert_after="customer_group"),
		dict(fieldname="jp_registration_number", fieldtype="Data", label="適格請求書発行事業者の登録番号", insert_after="jp_tax_class",
			description="T＋13桁", in_list_view=1),
		dict(fieldname="jp_registration_status", fieldtype="Select", label="登録区分", options="不明\n登録\n非登録", default="不明",
			insert_after="jp_registration_number", in_standard_filter=1),
		# 締め日ごとの合計請求書（closing.py）
		dict(fieldname="jp_closing_section", fieldtype="Section Break", label="請求の締め", insert_after="jp_registration_status", collapsible=1),
		dict(fieldname="jp_closing_day", fieldtype="Select", label="締め日", options="\n5\n10\n15\n20\n25\n末", insert_after="jp_closing_section",
			in_standard_filter=1, description="空欄は都度請求。締め日を入れると、締め処理で合計請求書を作る"),
		dict(fieldname="jp_closing_method", fieldtype="Select", label="まとめ方", options="請求書をまとめる\n納品書から請求書を作る",
			default="請求書をまとめる", insert_after="jp_closing_day", depends_on="jp_closing_day",
			description="「納品書から請求書を作る」は、締めの期間の納品書を 1 枚の売上請求書にまとめ、消費税を締めごとに計算する"),
		dict(fieldname="jp_closing_cb", fieldtype="Column Break", insert_after="jp_closing_method"),
		dict(fieldname="jp_payment_month", fieldtype="Select", label="支払月", options="当月\n翌月\n翌々月\n3か月後", default="翌月",
			insert_after="jp_closing_cb", depends_on="jp_closing_day"),
		dict(fieldname="jp_payment_day", fieldtype="Select", label="支払日", options="5\n10\n15\n20\n25\n末", default="末",
			insert_after="jp_payment_month", depends_on="jp_closing_day"),
	],
	"Supplier": [
		dict(fieldname="jp_registration_number", fieldtype="Data", label="適格請求書発行事業者の登録番号", insert_after="supplier_group",
			description="T＋13桁"),
		dict(fieldname="jp_registration_status", fieldtype="Select", label="登録区分", options="不明\n登録\n非登録", default="不明",
			insert_after="jp_registration_number", in_standard_filter=1),
		dict(fieldname="jp_registration_from", fieldtype="Date", label="登録日", insert_after="jp_registration_status"),
		dict(fieldname="jp_registration_to", fieldtype="Date", label="登録の取消・失効日", insert_after="jp_registration_from",
			description="この日より後の仕入は非登録として扱う"),
	],
	"Account": [
		dict(fieldname="jp_tax_category", fieldtype="Link", label="既定の税区分", options="JP Tax Category", insert_after="account_type"),
	],
	"Sales Invoice": _invoice_fields("taxes_and_charges", purchase=False) + [
		dict(fieldname="jp_issuer_registration_number", fieldtype="Data", label="発行者の登録番号（発行時点）", insert_after="jp_tax_inclusive",
			read_only=1, no_copy=1),
		dict(fieldname="jp_original_period", fieldtype="Data", label="基となった取引の時期（返還インボイス）", insert_after="jp_issuer_registration_number",
			description="複数の請求書にまたがる返品・値引のとき。例：2026年9月〜10月分", depends_on="is_return"),
	],
	"Purchase Invoice": _invoice_fields("taxes_and_charges", purchase=True),
	"Sales Invoice Item": _item_fields("item_tax_template"),
	"Purchase Invoice Item": _item_fields("item_tax_template"),
	"Journal Entry": [
		dict(fieldname="jp_section", fieldtype="Section Break", label="日本の会計", insert_after="user_remark", collapsible=1),
		dict(fieldname="jp_transaction_date", fieldtype="Date", label="取引日", insert_after="jp_section"),
		dict(fieldname="jp_counterparty", fieldtype="Data", label="相手方（帳簿に記載）", insert_after="jp_transaction_date",
			description="取引先を指定しない経費など。仕訳帳の取引先に出力"),
		dict(fieldname="jp_special_case", fieldtype="Select", label="帳簿のみ保存の特例", options=SPECIAL_CASES, insert_after="jp_counterparty"),
		_law_field("jp_special_case"),
		dict(fieldname="jp_counterparty_address", fieldtype="Small Text", label="相手方の住所又は所在地", insert_after="jp_address_required_by_law",
			depends_on="jp_special_case", description=ADDRESS_DESCRIPTION),
		dict(fieldname="jp_transaction_kind", fieldtype="Select", label="取引種別（消費税）", options="通常\n返還等\n貸倒\n貸倒回収",
			default="通常", insert_after="jp_counterparty_address"),
		dict(fieldname="jp_tax_settlement", fieldtype="Check", label="消費税の相殺・振替仕訳", insert_after="jp_transaction_kind",
			description="消費税集計表と月次締めの税額チェックから除く"),
		dict(fieldname="jp_nondeductible_period", fieldtype="Data", label="控除不能分の振替の対象期間", insert_after="jp_tax_settlement",
			read_only=1, no_copy=1, hidden=1),
		dict(fieldname="jp_cb", fieldtype="Column Break", insert_after="jp_nondeductible_period"),
		dict(fieldname="jp_correction_of_type", fieldtype="Link", label="訂正元の伝票種別", options="DocType", insert_after="jp_cb"),
		dict(fieldname="jp_correction_of", fieldtype="Dynamic Link", label="訂正元の伝票", options="jp_correction_of_type",
			insert_after="jp_correction_of_type"),
		dict(fieldname="jp_correction_reason", fieldtype="Small Text", label="訂正の理由", insert_after="jp_correction_of"),
	],
	"Journal Entry Account": [
		dict(fieldname="jp_tax_category", fieldtype="Link", label="税区分", options="JP Tax Category", insert_after="account",
			in_list_view=1, columns=2),
		# 株主資本等変動計算書の変動事由（純資産の科目の明細だけで使う）
		dict(fieldname="jp_equity_change_reason", fieldtype="Select", label="純資産の変動事由", insert_after="jp_tax_category",
			options="\n新株の発行\n剰余金の配当\n剰余金の配当に伴う利益準備金の積立\n任意積立金の積立\n任意積立金の取崩\n"
			"自己株式の取得\n自己株式の処分\n自己株式の消却\n資本金から剰余金への振替\n準備金から資本金への振替\n"
			"資本剰余金から利益剰余金への振替\n株主資本以外の項目の当期変動額（純額）\nその他",
			description="純資産の部の科目の明細に入れる（株主資本等変動計算書の行になる）"),
	],
	"Payment Entry Deduction": [
		dict(fieldname="jp_tax_category", fieldtype="Link", label="税区分", options="JP Tax Category", insert_after="account"),
	],
}

# 固定資産の日本の税法による償却（jp_asset）。区分を入れた資産だけが日本の計算になる
JP_ASSET_KINDS = "\n建物\n建物附属設備\n構築物\n機械及び装置\n船舶\n航空機\n車両及び運搬具\n工具\n器具及び備品\n無形固定資産\nその他"
JP_TREATMENTS = "\n通常の償却\n一括償却資産（3年）\n少額減価償却資産（10万円未満）\n中小企業者等の少額減価償却資産（30万円未満）"


def _asset_fields(insert_after, on_asset):
	fetch = (lambda f: dict(fetch_from=f"asset_category.{f}", fetch_if_empty=1)) if on_asset else (lambda f: {})
	rows = [
		dict(fieldname="jp_asset_section", fieldtype="Section Break", label="日本の税法の償却", insert_after=insert_after,
			collapsible=0 if on_asset else 1),
		dict(fieldname="jp_tax_treatment", fieldtype="Select", label="税法上の区分", options=JP_TREATMENTS, insert_after="jp_asset_section",
			description="空欄なら ERPNext 標準の償却。入れると、償却予定表を日本の税法で作る", **fetch("jp_tax_treatment")),
		dict(fieldname="jp_asset_kind", fieldtype="Select", label="資産の種類（耐用年数表）", options=JP_ASSET_KINDS,
			insert_after="jp_tax_treatment", **fetch("jp_asset_kind")),
		dict(fieldname="jp_depreciation_method", fieldtype="Select", label="償却方法", options="\n定額法\n定率法",
			insert_after="jp_asset_kind", depends_on="eval:doc.jp_tax_treatment=='通常の償却'", **fetch("jp_depreciation_method")),
		dict(fieldname="jp_useful_life", fieldtype="Int", label="法定耐用年数", insert_after="jp_depreciation_method",
			depends_on="eval:['通常の償却', '中小企業者等の少額減価償却資産（30万円未満）'].includes(doc.jp_tax_treatment)",
			description="耐用年数省令の別表（2〜100 年）。30 万円未満の少額資産は償却資産の申告に使う",
			**fetch("jp_useful_life")),
		dict(fieldname="jp_asset_cb", fieldtype="Column Break", insert_after="jp_useful_life"),
		dict(fieldname="jp_property_tax", fieldtype="Select", label="償却資産の申告", options="\n申告する\n申告しない",
			insert_after="jp_asset_cb", description="空欄なら種類から決める（建物・無形固定資産・車両は申告しない）",
			**fetch("jp_property_tax")),
	]
	if on_asset:
		rows.append(dict(fieldname="jp_revised_cost", fieldtype="Currency", label="改定取得価額（移行時）", insert_after="jp_property_tax",
			options="Company:company:default_currency", depends_on="eval:doc.jp_depreciation_method=='定率法' && doc.opening_accumulated_depreciation",
			description="他のシステムから移した定率法の資産で、既に改定償却率に切り替わっているときだけ入れる"))
	return rows


CUSTOM_FIELDS["Asset Category"] = _asset_fields("non_depreciable_category", on_asset=False)
CUSTOM_FIELDS["Asset"] = _asset_fields("calculate_depreciation", on_asset=True)


def setup():
	create_custom_fields(CUSTOM_FIELDS, update=True)
