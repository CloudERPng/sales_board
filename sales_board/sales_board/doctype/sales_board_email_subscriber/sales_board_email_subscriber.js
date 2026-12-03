frappe.ui.form.on("Sales Board Email Subscriber", {
	refresh(frm) {
		if (frm.is_new()) return;
		["Daily", "Weekly", "Monthly", "Stock"].forEach((kind) => {
			frm.add_custom_button(__(kind), () => {
				const go = () => frappe.call({
					method: "sales_board.digest.send_test",
					args: { kind, user: frm.doc.user },
					freeze: true,
					freeze_message: __("Building the {0} email...", [kind.toLowerCase()]),
				}).then((r) => frappe.msgprint(r.message));
				if (frm.is_dirty()) frm.save().then(go); else go();
			}, __("Send a test now"));
		});
	},
});
