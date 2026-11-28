import base64
import io
import json
import mimetypes
import re

import frappe
import requests
from frappe import _
from frappe.utils import flt, nowdate

API_URL = "https://api.anthropic.com/v1/messages"
MODELO_POR_DEFECTO = "claude-sonnet-5-5"

PROMPT = """Sos un asistente contable de una ferreteria en Paraguay.
Lee la factura de compra adjunta y devolve UNICAMENTE un JSON valido, sin texto extra ni markdown, con esta forma:
{
  "proveedor": {"nombre": "", "ruc": ""},
  "numero_factura": "",
  "timbrado": "",
  "fecha": "YYYY-MM-DD",
  "moneda": "PYG",
  "precio_incluye_iva": true,
  "items": [
    {"codigo": "", "descripcion": "", "cantidad": 0, "unidad": "unidad",
     "precio_unitario": 0, "iva_porcentaje": 10}
  ],
  "total": 0
}
Reglas: numeros sin separador de miles y con punto decimal; iva_porcentaje solo 0, 5 o 10;
si un dato no aparece usa "" o null; no inventes items ni cantidades; precio_unitario es el que figura en la factura."""

UNIDADES = {
	"unidad": "Nos", "un": "Nos", "u": "Nos", "unid": "Nos", "pza": "Nos", "pieza": "Nos",
	"metro": "Meter", "mt": "Meter", "m": "Meter", "kg": "Kg", "kilo": "Kg", "kilogramo": "Kg",
	"litro": "Litre", "lt": "Litre", "l": "Litre", "caja": "Box", "par": "Pair",
}


def _api_key():
	key = frappe.conf.get("anthropic_api_key")
	if not key:
		frappe.throw(_("Falta configurar anthropic_api_key en el site_config.json"))
	return key


def _preparar_archivo(file_doc):
	"""Devuelve (tipo_bloque, media_type, base64). Reduce las fotos grandes del celular."""
	contenido = file_doc.get_content()
	if isinstance(contenido, str):
		contenido = contenido.encode()
	media_type = mimetypes.guess_type(file_doc.file_name or "")[0] or "image/jpeg"

	if media_type == "application/pdf":
		return "document", media_type, base64.b64encode(contenido).decode()

	from PIL import Image, ImageOps

	img = ImageOps.exif_transpose(Image.open(io.BytesIO(contenido))).convert("RGB")
	img.thumbnail((2000, 2000))
	buf = io.BytesIO()
	img.save(buf, "JPEG", quality=85)
	return "image", "image/jpeg", base64.b64encode(buf.getvalue()).decode()


def _leer_factura(file_doc):
	tipo, media_type, datos = _preparar_archivo(file_doc)
	resp = requests.post(
		API_URL,
		headers={
			"x-api-key": _api_key(),
			"anthropic-version": "2023-06-01",
			"content-type": "application/json",
		},
		json={
			"model": frappe.conf.get("anthropic_model") or MODELO_POR_DEFECTO,
			"max_tokens": 4000,
			"messages": [
				{
					"role": "user",
					"content": [
						{"type": tipo, "source": {"type": "base64", "media_type": media_type, "data": datos}},
						{"type": "text", "text": PROMPT},
					],
				}
			],
		},
		timeout=120,
	)
	if resp.status_code != 200:
		frappe.throw(_("Error al leer la factura ({0}): {1}").format(resp.status_code, resp.text[:300]))

	texto = "".join(b.get("text", "") for b in resp.json().get("content", []))
	texto = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.M).strip()
	try:
		return json.loads(texto)
	except json.JSONDecodeError:
		frappe.throw(_("No pude interpretar la factura. Proba con una foto mas nitida y completa."))


def _obtener_proveedor(datos):
	nombre = (datos.get("nombre") or "").strip()
	ruc = (datos.get("ruc") or "").strip()
	if ruc:
		existente = frappe.db.get_value("Supplier", {"tax_id": ruc})
		if existente:
			return existente
	if nombre:
		existente = frappe.db.get_value("Supplier", {"supplier_name": nombre})
		if existente:
			return existente
	if not nombre:
		frappe.throw(_("No se pudo leer el nombre del proveedor en la factura."))

	grupo = frappe.db.get_single_value("Buying Settings", "supplier_group") or "All Supplier Groups"
	prov = frappe.get_doc(
		{"doctype": "Supplier", "supplier_name": nombre, "tax_id": ruc,
		 "supplier_group": grupo, "supplier_type": "Company"}
	).insert()
	return prov.name


def _uom(texto):
	uom = UNIDADES.get((texto or "").strip().lower().rstrip("s.."), "Nos")
	return uom if frappe.db.exists("UOM", uom) else "Nos"


def _obtener_item(linea, proveedor):
	codigo = (linea.get("codigo") or "").strip()
	desc = (linea.get("descripcion") or "").strip()

	if codigo:
		item = frappe.db.get_value(
			"Item Supplier", {"supplier": proveedor, "supplier_part_no": codigo}, "parent"
		)
		if item:
			return item
		if frappe.db.exists("Item", codigo):
			return codigo
	if desc:
		item = frappe.db.get_value("Item", {"item_name": desc})
		if item:
			return item

	if not desc and not codigo:
		frappe.throw(_("Hay una linea sin codigo ni descripcion."))

	grupo = frappe.db.get_single_value("Stock Settings", "item_group")
	if not grupo or not frappe.db.exists("Item Group", grupo):
		grupo = "All Item Groups"

	nuevo = {
		"doctype": "Item",
		"item_code": (codigo or desc)[:140],
		"item_name": (desc or codigo)[:140],
		"item_group": grupo,
		"stock_uom": _uom(linea.get("unidad")),
		"is_stock_item": 1,
		"is_purchase_item": 1,
	}
	if codigo:
		nuevo["supplier_items"] = [{"supplier": proveedor, "supplier_part_no": codigo}]
	return frappe.get_doc(nuevo).insert().name


@frappe.whitelist()
def importar_factura(file_url):
	frappe.has_permission("Purchase Invoice", "create", throw=True)

	file_doc = frappe.get_doc("File", {"file_url": file_url})
	datos = _leer_factura(file_doc)

	proveedor = _obtener_proveedor(datos.get("proveedor") or {})
	nro = (datos.get("numero_factura") or "").strip()
	if nro and frappe.db.exists(
		"Purchase Invoice", {"supplier": proveedor, "bill_no": nro, "docstatus": ["<", 2]}
	):
		frappe.throw(_("La factura {0} de {1} ya fue cargada.").format(nro, proveedor))

	incluye_iva = bool(datos.get("precio_incluye_iva", True))
	filas = []
	for linea in datos.get("items") or []:
		cantidad = flt(linea.get("cantidad"))
		if cantidad <= 0:
			continue
		precio = flt(linea.get("precio_unitario"))
		if incluye_iva:
			precio = precio / (1 + flt(linea.get("iva_porcentaje")) / 100)
		item = _obtener_item(linea, proveedor)
		filas.append(
			{
				"item_code": item,
				"qty": cantidad,
				"rate": precio,
				"uom": frappe.db.get_value("Item", item, "stock_uom"),
				"description": linea.get("descripcion"),
			}
		)
	if not filas:
		frappe.throw(_("No se encontraron productos en la factura."))

	pi = frappe.get_doc(
		{
			"doctype": "Purchase Invoice",
			"supplier": proveedor,
			"company": frappe.defaults.get_user_default("Company"),
			"posting_date": nowdate(),
			"bill_no": nro,
			"bill_date": datos.get("fecha") or None,
			"update_stock": 1,
			"set_warehouse": frappe.db.get_single_value("Stock Settings", "default_warehouse"),
			"items": filas,
			"remarks": "Importada desde foto. Timbrado: {0}. Total leido: {1}".format(
				datos.get("timbrado") or "-", datos.get("total") or "-"
			),
		}
	)
	pi.insert()

	file_doc_adj = frappe.get_doc(
		{"doctype": "File", "file_url": file_url, "file_name": file_doc.file_name,
		 "attached_to_doctype": "Purchase Invoice", "attached_to_name": pi.name}
	)
	file_doc_adj.insert()

	return {"name": pi.name}
