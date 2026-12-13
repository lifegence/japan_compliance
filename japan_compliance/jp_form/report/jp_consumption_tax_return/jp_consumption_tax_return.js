frappe.query_reports["JP Consumption Tax Return"] = {
	filters: [
		{ fieldname: "company", label: __("会社"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("課税期間の開始日"), fieldtype: "Date", reqd: 1 },
		{ fieldname: "to_date", label: __("課税期間の終了日"), fieldtype: "Date", reqd: 1 },
		{ fieldname: "interim_national", label: __("中間納付税額（国税）"), fieldtype: "Currency" },
		{ fieldname: "interim_local", label: __("中間納付譲渡割額（地方）"), fieldtype: "Currency" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (data && data.bold) value = `<b>${value}</b>`;
		return value;
	},
	onload(report) {
		const company = report.get_filter_value("company");
		if (!company) return;
		frappe.db.get_value("JP Tax Settings", company, ["tax_period_start", "tax_period_end"]).then(({ message }) => {
			if (message && message.tax_period_start && !report.get_filter_value("from_date")) {
				report.set_filter_value({ from_date: message.tax_period_start, to_date: message.tax_period_end });
			}
		});
	},
};
