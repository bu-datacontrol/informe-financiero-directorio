# Metodología

## 1. Datos de entrada

Hay un CSV por mes y escenario: `EEFF/EEFF_REAL_YYYY-MM.csv` y `EEFF/EEFF_PRESUPUESTO_YYYY-MM.csv`, en formato de exportación ERP.

- **Cabecera de metadatos (5 filas):** empresa, código, escenario, período y moneda.
- **Tabla:** separada por `;`, en UTF-8 con BOM. Columnas: `Estado financiero; Código cuenta; Cuenta / indicador; Nivel; Tipo de registro; Naturaleza; Grupo; Saldo CLP; Unidad`.
- **Tres estados:**
  - EERR, 38 cuentas, con subtotales y KPIs informados por el ERP;
  - Balance, 46 cuentas;
  - Flujo de Caja, 19 cuentas, por método indirecto desde el NOPAT.
- **Signos:** los costos, gastos y egresos de caja vienen en negativo. Por eso, en EERR y Flujo, "más alto" siempre significa "mejor".

El lector también acepta CSV guardados desde Excel, que traen una fila extra de `;;;;`. Es el caso de `EEFF_REAL_2025-08.csv`. Esas filas se detectan y se informan como aviso, sin abortar.

## 2. Definiciones de KPI

| KPI | Fórmula |
|---|---|
| Ventas netas | Cuenta 400000 (ventas por línea − descuentos − devoluciones) |
| Margen de contribución | Ventas + costos variables (500000). Incluye fletes variables y comisiones |
| EBITDA | Margen − costos fijos de producción − gastos operacionales |
| EBIT | EBITDA − depreciación y amortización |
| Flujo libre de caja | Flujo operacional + flujo de inversión |
| DSO | CxC promedio ÷ ventas del mes × 30 |
| DIO | Inventario promedio ÷ costo variable del mes × 30 |
| DPO | CxP promedio ÷ costo variable del mes × 30 |
| Ciclo de conversión de efectivo | DIO + DSO − DPO |

- **Promedios:** se calculan como (saldo del mes + saldo del mes anterior) ÷ 2. Si no hay mes anterior, se usa el saldo del mes.
- **Base de 30 días:** se usa un mes comercial, coherente con flujos mensuales.
- **Base de DIO y DPO:** se usa el costo variable como aproximación del costo de ventas y de las compras, porque el plan de cuentas no separa compras.

## 3. Comparaciones

Hay tres comparaciones por período, en el PDF y en el tablero:
- Real vs Presupuesto del mismo mes;
- Real vs Real del mes anterior;
- Real vs Real del mismo mes del año anterior.

Si falta un comparativo, la vista muestra "Sin datos". El valor nunca se imputa.

**Top 5 desviaciones (PDF):** las 5 partidas con mayor desviación absoluta en CLP. Se excluyen los subtotales de resultado (Margen, EBITDA, EBIT, Resultado financiero, Utilidad) porque son el efecto y ya están en las tarjetas. La tabla muestra las partidas que lo explican.

**Semáforo (PDF):**
- *Tarjetas y top 5:* el color depende de si la variación es favorable para el negocio. Por ejemplo, más inventario es rojo y más cuentas por pagar es verde.
- *Detalle de EERR y Flujo:* el signo ya incorpora la naturaleza de la cuenta, así que verde significa que mejora el resultado o la caja.
- *Detalle de Balance:* la variación se muestra sin semáforo. Un aumento de un activo o pasivo no es bueno ni malo por sí mismo.
- *Amarillo:* indica una variación menor a 1 %.

## 4. Controles de calidad

| Control | Dónde | Tolerancia |
|---|---|---|
| Totales = suma de componentes (EERR y Balance) | `procesar_datos.py` | ±5 CLP |
| Activo = Pasivo + Patrimonio; control 999999 = 0 | `procesar_datos.py` | ±5 CLP |
| Caja del flujo = Caja del balance (mismo mes) | `procesar_datos.py` | ±5 CLP |
| Saldo inicial de caja = Caja del mes anterior | `procesar_datos.py` | ±5 CLP |
| JSON vs CSV, cada KPI de cada comparación | `agente/verificar_informe.py json` | ±1 CLP / ±0,001 / ±0,5 días |
| Tablero: 11 subtotales por mes y escenario iguales a los del ERP | `agente/verificar_informe.py html` | ±5 CLP |
| Tablero: datos incrustados y 1 PDF por período | `agente/verificar_informe.py html` | exacto |

La tolerancia de ±5 CLP en las cuadraturas se debe a que cada cuenta del CSV viene redondeada a peso entero. Por eso un total puede diferir en 1 a 3 CLP de la suma de sus partes.

## 5. Convenciones de los datos sintéticos

- **Resultado del ejercicio:** el balance informa en "Resultado del ejercicio" la utilidad del mes. Al mes siguiente, esa utilidad pasa a "Resultados acumulados". Es un cierre mensual simplificado.
- **Balance:** proveedores se paga en torno a 45 días, los dividendos se reparten en noviembre y mayo, la inversión supera la depreciación y el costo de la deuda es de 0,85 % mensual. Son supuestos de la simulación, no datos de mercado.
- **Deterioro del capital de trabajo:** desde oct-2025, los días de cobro y de inventario reales suben de forma gradual respecto del presupuesto. Es intencional, para que el informe tenga algo que detectar.
- **Período cubierto:** va de oct-2024 a sep-2026, con 24 meses × 2 escenarios = 48 archivos.

## 6. Cambios respecto de la versión original del agente

1. **Formato de negativos:** ahora se muestra `−$214.983.841`, antes `$-214.983.841`.
2. **Top 5:** ahora lista solo partidas explicativas y ya no mezcla subtotales.
3. **Tarjeta de flujo libre:** el desglose operacional e inversión ahora está en millones (MM$). Antes la etiqueta decía "mm CLP", pero mostraba pesos.
4. **Etiquetas del margen en el gráfico:** ahora tienen fondo blanco y se leen sobre las barras.
5. **Semáforo del Balance:** el detalle del Balance ahora va sin semáforo. Antes coloreaba según el signo y contradecía al top 5; por ejemplo, el inventario salía rojo en el top 5 y verde en el detalle.
6. **Nuevo control de continuidad de caja entre meses.** Detectó que oct-2026 y nov-2026, y los meses posteriores de una extensión, se habían generado escalando el mes anterior: todas las cuentas variaban exactamente igual, por ejemplo +0,69 %, y el saldo inicial no calzaba con la caja previa. Esos meses se excluyeron del repositorio. El informe cierra en sep-2026.
7. **Tolerancia de cuadratura:** subió de ±1 a ±5 CLP por el redondeo de la fuente, lo que está documentado arriba.
8. **Balance y flujo rehechos.** La versión anterior acumulaba caja sin límite: $942,7 MM y una razón corriente de 8,1x en sep-2026. Se simularon de nuevo el Balance y el Flujo de Caja; el Estado de Resultados no cambió. Se agregó la cuenta 632000 (intereses netos de impuesto) y la variación de Acreedores pasó al flujo operacional.
9. **Umbral de caja sobre cuentas por pagar:** la alerta bajó de 1,00x a 0,50x y el nivel crítico de 0,50x a 0,30x. Exigir caja para cubrir todas las cuentas por pagar daba una alerta permanente.
10. **Rotulado:** la empresa ahora se identifica como ficticia, con datos sintéticos, en el HTML y en el PDF.
9. **Ejecución:** `run_pipeline.py` ejecuta los 5 pasos en cualquier sistema operativo y publica `index.html`.

## 7. Tablero interactivo

**Cálculo.** El tablero solo recibe cuentas de detalle. Los subtotales, indicadores y el flujo de caja se calculan en el navegador, con las mismas fórmulas de la sección 2 (días sobre saldos promedio, base de 30 días).

**Flujo de caja.** Flujo operativo = NOPAT + depreciación ± variación de NOF. Los intereses van en financiamiento, netos de impuesto, porque el NOPAT ya cargó el impuesto completo sobre el EBIT.

**Conciliación con el ERP.** El flujo que calcula el tablero desde el Balance coincide línea por línea con el que informa el ERP y usa el PDF. Los intereses van en la cuenta 632000 del flujo, dentro del financiamiento.

**Semáforo de KPI PPTO.** Verde si llega al 100 % del presupuesto; amarillo si queda bajo el 100 %, pero sobre el umbral elegido (95 % por defecto); rojo si queda bajo el umbral. En costos y gastos la lectura se invierte.

**Insights.** Comparan los últimos 3 meses, o solo el mes, contra el presupuesto y, si falta, contra el año anterior. La diferencia de EBITDA se separa en volumen de venta, costo variable sobre venta, costos fijos de producción y gastos operacionales. Las partes suman la diferencia total. Los impactos son estimaciones antes de impuesto.

**Insights en el PDF.** `insights.py` aplica las mismas reglas, con ventana de 3 meses. Una regla que cambie en `plantilla_tablero.html` debe cambiar también ahí.

**Carga de archivos.** Acepta el formato ERP de la sección 1. Toma el escenario y el período de la cabecera, no del nombre del archivo. Si un archivo falla, no se cambia ningún dato.
