(function () {
	const settings = (frappe.listview_settings["Purchase Invoice"] =
		frappe.listview_settings["Purchase Invoice"] || {});
	const previo = settings.onload;

	settings.onload = function (listview) {
		if (previo) previo.call(this, listview);

		listview.page.add_inner_button(__("Importar desde foto"), () => {
			new frappe.ui.FileUploader({
				restrictions: { allowed_file_types: ["image/*", ".pdf"] },
				make_attachments_public: false,
				on_success(file_doc) {
					frappe.call({
						method: "ferreteria_ocr.api.importar_factura",
						args: { file_url: file_doc.file_url },
						freeze: true,
						freeze_message: __("Leyendo la factura..."),
						callback(r) {
							if (!r.message) return;
							frappe.show_alert({
								message: __("Factura {0} creada en borrador. Revisala antes de validar.", [
									r.message.name,
								]),
								indicator: "green",
							});
							frappe.set_route("Form", "Purchase Invoice", r.message.name);
						},
					});
				},
			});
		});
	};
})();
