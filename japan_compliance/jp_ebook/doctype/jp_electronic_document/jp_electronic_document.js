frappe.ui.form.on("JP Electronic Document", {
	setup(frm) {
		frm.set_query("reference_doctype", () => ({
			filters: { name: ["in", ["Sales Invoice", "Purchase Invoice", "Payment Entry", "Journal Entry"]] },
		}));
	},
	refresh(frm) {
		if (frm.doc.docstatus > 0) {
			frm.add_custom_button(__("データが変わっていないか確かめる"), () => {
				frm.call("verify").then(({ message: r }) => {
					if (r.ok) {
						frappe.msgprint({ title: __("確認しました"), indicator: "green",
							message: __("保存したときのデータと同じです。") });
					} else {
						frappe.msgprint({ title: __("一致しません"), indicator: "red",
							message: __("保存したときのデータと異なるか、データを読み取れません。管理者に連絡してください。") });
					}
				});
			});
		}
	},
	party_type(frm) {
		frm.set_value("party", null);
	},
	party(frm) {
		if (!frm.doc.party) return;
		const field = { Customer: "customer_name", Supplier: "supplier_name" }[frm.doc.party_type];
		frappe.db.get_value(frm.doc.party_type, frm.doc.party, field).then(({ message }) => {
			if (message) frm.set_value("party_name", message[field]);
		});
	},
	company(frm) {
		if (frm.doc.company && !frm.doc.currency) {
			frappe.db.get_value("Company", frm.doc.company, "default_currency").then(({ message }) => {
				frm.set_value("currency", message.default_currency);
			});
		}
	},
});
