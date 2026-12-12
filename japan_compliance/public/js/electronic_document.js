// 請求書の画面から、添付したデータを電子取引データ（電子帳簿保存法）として保存する。
(() => {
	const make_button = (frm) => {
		if (frm.is_new() || frm.doc.docstatus === 2) return;
		frm.add_custom_button(__("電子取引データとして保存"), () => {
			frappe.call({
				method: "japan_compliance.jp_ebook.ebook.voucher_files",
				args: { doctype: frm.doctype, name: frm.doc.name },
			}).then(({ message: files }) => {
				const choices = (files || []).filter((f) => !f.saved);
				if (!choices.length) {
					frappe.msgprint(__("保存できる添付データがありません。メールの添付ファイルなど、受け取った・送ったデータをこの伝票に添付してください。"));
					return;
				}
				const d = new frappe.ui.Dialog({
					title: __("電子取引データとして保存"),
					fields: [
						{
							fieldname: "file_url", fieldtype: "Select", label: __("添付データ"), reqd: 1,
							options: choices.map((f) => ({ label: f.file_name, value: f.file_url })),
							default: choices[0].file_url,
						},
						{
							fieldname: "document_type", fieldtype: "Select", label: __("書類の種類"), reqd: 1,
							options: ["請求書", "領収書", "納品書", "見積書", "注文書", "契約書", "その他"], default: "請求書",
						},
					],
					primary_action_label: __("作る"),
					primary_action: (values) => {
						frappe.call({
							method: "japan_compliance.jp_ebook.ebook.make_from_voucher",
							args: { doctype: frm.doctype, name: frm.doc.name, ...values },
							freeze: true,
						}).then(({ message }) => {
							d.hide();
							frappe.set_route("Form", "JP Electronic Document", message);
						});
					},
				});
				d.show();
			});
		}, __("作成"));
	};
	frappe.ui.form.on("Sales Invoice", { refresh: make_button });
	frappe.ui.form.on("Purchase Invoice", { refresh: make_button });
})();
