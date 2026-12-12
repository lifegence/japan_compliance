// 締め処理：締め日が同じ得意先の合計請求書（下書き）をまとめて作る
frappe.listview_settings["JP Billing Statement"] = {
	onload(listview) {
		listview.page.add_inner_button(__("締め処理"), () => {
			const d = new frappe.ui.Dialog({
				title: __("締め処理"),
				fields: [
					{ fieldname: "company", fieldtype: "Link", label: __("会社"), options: "Company", reqd: 1,
						default: frappe.defaults.get_user_default("Company") },
					{ fieldname: "closing_day", fieldtype: "Select", label: __("締め日"), options: "5\n10\n15\n20\n25\n末", reqd: 1, default: "末" },
					{ fieldname: "closing_date", fieldtype: "Date", label: __("締めの日付"), reqd: 1 },
					{ fieldname: "submit_invoices", fieldtype: "Check", label: __("納品書からまとめた売上請求書を確定する") },
				],
				primary_action_label: __("合計請求書を作る"),
				primary_action(values) {
					frappe.call({
						method: "japan_compliance.jp_invoice.closing.run_closing",
						args: values,
						freeze: true,
						callback(r) {
							d.hide();
							const m = r.message || {};
							frappe.msgprint(__("作成 {0} 件、既にあるため飛ばした得意先 {1} 件", [(m.created || []).length, (m.skipped || []).length]));
							listview.refresh();
						},
					});
				},
			});
			d.show();
		});
	},
};
