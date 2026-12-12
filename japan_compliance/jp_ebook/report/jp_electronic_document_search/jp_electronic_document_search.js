// 電子取引データの検索（取引年月日・取引金額の範囲、取引先、その組み合わせ）
frappe.query_reports["JP Electronic Document Search"] = {
	filters: [
		{ fieldname: "company", label: __("会社"), fieldtype: "Link", options: "Company", default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("取引年月日（から）"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("取引年月日（まで）"), fieldtype: "Date" },
		{ fieldname: "amount_from", label: __("取引金額（から）"), fieldtype: "Currency" },
		{ fieldname: "amount_to", label: __("取引金額（まで）"), fieldtype: "Currency" },
		{ fieldname: "party_name", label: __("取引先名（一部でも可）"), fieldtype: "Data" },
		{ fieldname: "direction", label: __("受領・発行"), fieldtype: "Select", options: ["", "受領", "発行"] },
		{ fieldname: "document_type", label: __("書類の種類"), fieldtype: "Select",
			options: ["", "請求書", "領収書", "納品書", "見積書", "注文書", "契約書", "その他"] },
		{ fieldname: "document_number", label: __("書類の番号"), fieldtype: "Data" },
		{ fieldname: "include_cancelled", label: __("取消したものも出す"), fieldtype: "Check" },
	],
};
