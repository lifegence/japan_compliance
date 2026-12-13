frappe.query_reports["JP Depreciable Assets Return"] = {
	filters: [
		{ fieldname: "company", label: __("Company"), fieldtype: "Link", options: "Company", reqd: 1,
			default: frappe.defaults.get_user_default("Company") },
		{ fieldname: "year", label: "賦課期日の年（1月1日）", fieldtype: "Int", reqd: 1, default: new Date().getFullYear() + 1 },
	],
};
