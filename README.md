# Ferretería: ERPNext + importación de compras por foto

ERPNext (inventario, compras, ventas, POS, contabilidad) más la app `ferreteria_ocr`,
que agrega el botón **"Importar desde foto"** en la lista de Facturas de Compra.

Sacás una foto a la factura del proveedor → se leen proveedor, RUC, nº de factura, fecha y productos →
se crea una Factura de Compra en **borrador** (con el stock a actualizar) para que la revises y valides.
Si el proveedor o los productos no existen, se crean solos.

## 1. Subir a GitHub
Subí esta carpeta como repositorio, por ejemplo `tu-usuario/ferreteria_ocr`.

## 2. Instalar con Docker (servidor Linux con Docker, ej. un VPS de 4 GB de RAM)
```bash
git clone https://github.com/frappe/frappe_docker && cd frappe_docker

cat > apps.json <<'JSON'
[
  {"url": "https://github.com/frappe/erpnext", "branch": "version-15"},
  {"url": "https://github.com/TU-USUARIO/ferreteria_ocr", "branch": "main"}
]
JSON

export APPS_JSON_BASE64=$(base64 -w 0 apps.json)
docker build \
  --build-arg=FRAPPE_PATH=https://github.com/frappe/frappe \
  --build-arg=FRAPPE_BRANCH=version-15 \
  --build-arg=APPS_JSON_BASE64=$APPS_JSON_BASE64 \
  --tag=ferreteria:1.0 --file=images/layered/Containerfile .
```
Luego seguí la guía oficial de `frappe_docker` (docs/ "Single Server Example") usando la imagen `ferreteria:1.0`,
y al crear el sitio instalá ambas apps:
```bash
docker compose exec backend bench new-site --install-app erpnext --install-app ferreteria_ocr \
  --admin-password TU_CLAVE --db-root-password TU_CLAVE_DB mi-ferreteria.local
```
(Para probar rápido sin dominio: `pwd.yml` de frappe_docker, y después `bench --site frontend install-app ferreteria_ocr`.)

## 3. Configurar la clave de la IA
Creá una API key en https://console.anthropic.com y ejecutá:
```bash
docker compose exec backend bench --site mi-ferreteria.local set-config anthropic_api_key "sk-ant-..."
docker compose exec backend bench --site mi-ferreteria.local set-config anthropic_model "claude-sonnet-5-5"
```

## 4. Usarlo
Compras → Factura de compra → **Importar desde foto** (en el celular abre la cámara).
Revisá cantidades y precios, agregá la plantilla de IVA si corresponde, y **Validar**.

## Configuración recomendada en ERPNext
- Asistente de configuración: país Paraguay, moneda PYG.
- Stock Settings: definí almacén por defecto y grupo de productos por defecto.
- Cargá unidades de medida (Metro, Kg, Caja) y activá alertas de stock mínimo (Reorder Level).
- IVA 10 % y 5 %: creá plantillas de impuestos de compra y venta.

## Limitaciones
- La **facturación electrónica SIFEN** (DNIT) no está incluida; requiere una integración aparte.
- La lectura por IA puede equivocarse: por eso siempre queda en borrador.
