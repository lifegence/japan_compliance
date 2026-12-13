frappe.ui.form.on("JP Notes to Financial Statements", {
	refresh(frm) {
		if (frm.is_new()) return;
		frm.add_custom_button(__("ひな形を入れる"), () => {
			const run = (overwrite) =>
				frm.call("fill_template", { overwrite }).then(() => frm.dirty() || frm.refresh_fields());
			const filled = ["accounting_policies", "balance_sheet", "equity_changes"].some((f) => (frm.doc[f] || "").trim());
			if (!filled) return run(0).then(() => frm.save());
			frappe.confirm(
				__("入っている注記も、ひな形で置き換えますか？「いいえ」なら空欄の注記だけに入れます。"),
				() => run(1).then(() => frm.save()),
				() => run(0).then(() => frm.save())
			);
		});
	},
});
