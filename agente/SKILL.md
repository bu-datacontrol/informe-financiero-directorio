---
name: analista-financiero-corporativo
description: Automatiza el análisis financiero mensual; detecta el período más reciente en EEFF/, calcula los KPIs del cierre con procesar_datos.py, verifica el JSON y genera informes/informe_final.html con los PDF por período incrustados para descarga directa. Úsala cuando pidan el informe mensual de directorio, los KPIs del mes o procesar un nuevo cierre de EEFF.
---

# Análisis financiero mensual

Produce el informe de directorio del mes más reciente: detecta el período, calcula los KPIs, controla la calidad de los datos y genera `informes/informe_final.html` con los PDF por período.

## Cuándo usarla / cuándo no

- Sí: "hazme el informe del mes", "corre el análisis financiero mensual", "procesa el cierre de septiembre", "actualiza el dashboard de directorio", "calcula los KPIs del último mes".
- No: preguntas puntuales sobre una cuenta o un KPI sin generar informe; cambios de diseño o de fórmulas; análisis con datos que no estén en `EEFF/`.

## Flujo

Atajo sin agente: `python run_pipeline.py` ejecuta los 5 pasos y además copia el informe a `index.html`.

Todos los comandos se ejecutan desde la raíz del proyecto (la carpeta que contiene `procesar_datos.py`, `generar_html.py` y `EEFF/`).

1. **Detectar el período** (nunca preguntes qué mes usar):
   `python agente/verificar_informe.py detectar --eeff EEFF`
   Toma el `YYYY-MM` más reciente con `EEFF_REAL_*.csv`, exige que el REAL y el PRESUPUESTO de ese mes existan y tengan filas, y avisa si faltan los comparativos −1 mes o −12 meses. Salida: `PERIODO=YYYY-MM`. Exit ≠ 0 ⇒ detente y reporta el error sin generar nada.
2. **Calcular los KPIs**:
   `python procesar_datos.py --periodo YYYY-MM`
   Salida: `EEFF/datos_procesados.json` (escritura atómica). Exit ≠ 0 ⇒ detente con el mensaje de error.
3. **QC del JSON antes del HTML**:
   `python agente/verificar_informe.py json --eeff EEFF --periodo YYYY-MM --json EEFF/datos_procesados.json`
   Verifica estructura, `meta.periodo_actual`, los 7 KPIs de cada comparación (incluye Flujo Libre de Caja y CCE en días), las series y el cruce numérico contra los CSV (±1 CLP / ±0,001 / ±0,5 días). Exit ≠ 0 ⇒ no pases al HTML.
4. **Generar el HTML y los PDF**:
   ```
   if (Test-Path .\informe_final.html) { Remove-Item .\informe_final.html }
   Get-ChildItem .\informes -Filter 'informe_directorio_*.pdf' -ErrorAction SilentlyContinue | Remove-Item -Force
   python generar_html.py
   Move-Item -Force .\informe_final.html .\informes\informe_final.html
   ```
   Salida: `informes/informe_final.html` (7 tarjetas KPI: Ventas, Margen, EBITDA, EBIT, Caja, Flujo Libre de Caja y Ciclo de Conversión de Efectivo; sin NOF) y un PDF ReportLab por período en `informes/informe_directorio_YYYY-MM.pdf`, incrustado en base64 en el HTML. El botón "Descargar Informe PDF (Gerencia)" descarga el PDF del período seleccionado directo, sin abrir el diálogo de impresión.
5. **QC final del informe**:
   `python agente/verificar_informe.py html --periodo YYYY-MM --json EEFF/datos_procesados.json --html informes/informe_final.html --pdf-dir informes`
   Exit ≠ 0 ⇒ no entregues el informe; reporta el error.
6. **Reporta**: período analizado, comparativos disponibles y faltantes, advertencias de `meta.advertencias` y las rutas `informes/informe_final.html` + `informes/informe_directorio_YYYY-MM.pdf`. Si una pestaña dice "Sin datos", explica qué archivo falta.

## Reglas estrictas

- El `PERIODO` sale siempre del paso 1; nunca preguntes qué mes usar ni uses un mes sin archivos.
- Si el REAL o el PRESUPUESTO del `PERIODO` falta o está vacío, el paso 1 falla: aborta sin escribir JSON ni HTML. Nunca imputes ni inventes datos.
- No ejecutes `generar_html.py` si el QC del JSON no da exit 0; `meta.periodo_actual` distinto del `PERIODO` ⇒ aborta.
- Si faltan los comparativos −1 mes o −12 meses, sigue solo con lo disponible: la pestaña afectada muestra "Sin datos" y tú lo reportas. No fabriques comparativos.
- Nunca edites `EEFF/*.csv`, `procesar_datos.py`, `generar_html.py`, `generar_pdf.py` ni `comun.py`; solo ejecuta scripts y escribe/mueve sus salidas.
- Entrega solo si el QC final da exit 0 e `informes/` contiene `informes/informe_final.html` más un `informe_directorio_YYYY-MM.pdf` por período. Si algo falla, reporta sin presentar un informe parcial.

## Recursos

- `agente/verificar_informe.py` — subcomandos `detectar`, `json` y `html`; `--help` documenta las tolerancias. Ejecútalo en los pasos 1, 3 y 5.

## Verificación

- Paso 1 imprime `PERIODO=YYYY-MM` y termina con exit 0.
- Paso 3 imprime `[OK]` y confirma "7 KPIs por comparación (incluye Flujo Libre de Caja y CCE)" y "cruce numérico ≤ ±1 CLP / ±0,001 / ±0,5 días".
- `informes/informe_final.html` pesa más de 1 MB, contiene `id="vista-<PERIODO>"`, las 7 tarjetas KPI (incluye Flujo Libre de Caja y CCE), los selectores de año/mes, los botones de descarga y el bloque `pdfs-json` con los PDF incrustados.
- `informes/` contiene `informe_final.html` y un `informe_directorio_YYYY-MM.pdf` por período; "Descargar Informe PDF (Gerencia)" baja el PDF del período sin abrir impresión.
