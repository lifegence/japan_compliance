frappe.query_reports["JP Cash Flow Plan"] = {
	filters: [
		{ fieldname: "company", label: __("会社"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "from_date", label: __("開始日"), fieldtype: "Date", reqd: 1, default: frappe.datetime.month_start() },
		{ fieldname: "to_date", label: __("終了日"), fieldtype: "Date", reqd: 1,
			default: frappe.datetime.add_days(frappe.datetime.add_months(frappe.datetime.month_start(), 6), -1) },
		{ fieldname: "periodicity", label: __("単位"), fieldtype: "Select", options: ["月次", "週次"], default: "月次", reqd: 1 },
		{ fieldname: "compare", label: __("予定と実績を並べる"), fieldtype: "Check" },
	],
	formatter(value, row, column, data, default_formatter) {
		if (data && data.heading && column.fieldname !== "item") return "";
		value = default_formatter(value, row, column, data);
		if (data && data.bold) value = `<b>${value}</b>`;
		if (data && data.level && column.fieldname === "item") value = `<span style="padding-left: 1.5em">${value}</span>`;
		return value;
	},
};
