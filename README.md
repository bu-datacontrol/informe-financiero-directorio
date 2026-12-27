# Informe Financiero de Directorio · Cierre mensual automatizado

**Pipeline en Python que toma los EEFF mensuales (Real y Presupuesto), valida su cuadratura y genera el informe de Directorio: un tablero interactivo de 9 hojas, con insights y recomendaciones, y un PDF de gerencia por período.**

🔗 **[Ver el tablero con datos de ejemplo](https://bu-datacontrol.github.io/informe-financiero-directorio/#ejemplo)** — un solo archivo HTML, sin servidor ni librerías externas.

🧪 **[Probarlo desde cero](https://bu-datacontrol.github.io/informe-financiero-directorio/)** — abre vacío y se llena al subir los CSV de la carpeta [`EEFF/`](EEFF).

> Empresa ficticia (*Comercial Andina del Pacífico SpA*) y datos **100 % sintéticos**. 24 cierres mensuales (oct-2024 → sep-2026), Real y Presupuesto, en formato de exportación ERP (CSV `;`, plan de cuentas de 6 dígitos).

![Insights y recomendaciones](docs/img/05_insights.png)

---

## El problema que resuelve

En Control de Gestión, el informe mensual al Directorio suele armarse a mano. Se copian saldos del ERP a Excel, se arman las comparaciones y se pegan gráficos en una presentación. Eso toma días y los errores de cuadratura aparecen tarde.

Este proyecto convierte ese cierre en **un comando**:

```
EEFF/*.csv  →  validación y KPIs  →  QC  →  HTML + PDF  →  QC final
```

## Qué entrega

| Hoja | Pregunta que responde |
|---|---|
| **AV_BCE / AV_EERR** | ¿Cómo se componen el Balance y el resultado? (análisis vertical) |
| **AH_BCE / AH_EERR** | ¿Qué cambió contra el mes anterior o el mismo mes del año anterior? (análisis horizontal) |
| **KPI's** | ¿Cómo están la liquidez, la deuda, la rentabilidad y la gestión? |
| **KPI PPTO** | ¿Se cumple el presupuesto y qué cuentas explican la diferencia? |
| **KPI LY** | ¿Se está mejor que el año anterior? |
| **FLUJO DE CAJA** | ¿Qué movió la caja? Método indirecto desde el NOPAT, conciliado con el Balance |
| **INSIGHTS** | ¿Qué pasa, cuánto cuesta y qué se recomienda? Ordenado por impacto |
| **PDF de gerencia** | Informe por período con insights, recomendaciones y anexo de cuentas, descargable desde el tablero |

**Se actualiza en vivo:** al subir un CSV nuevo, el navegador lo valida y recalcula las 9 hojas. Los archivos no se envían a ninguna parte.

**Los insights salen de reglas explícitas, no de IA.** Cada uno muestra la evidencia, el impacto en pesos y una recomendación.

![Real vs Presupuesto](docs/img/01_real_vs_presupuesto.png)

## Hallazgos del cierre de septiembre 2026

| Indicador | Real | vs Presupuesto |
|---|---:|---:|
| Ventas | $376,9 MM | **+1,3 %** |
| Margen de contribución | $158,5 MM (42,0 %) | −2,5 % (−1,64 pp) |
| EBITDA | $60,3 MM (16,0 %) | −7,4 % |
| Caja y bancos | $942,7 MM | −13,0 % |
| Flujo libre de caja | $28,1 MM | −38,3 % |

**Lectura para el Directorio:** la empresa vende más de lo presupuestado, pero gana menos y genera menos caja.

- **El costo variable creció más que las ventas.** El costo variable quedó 4,2 % sobre el presupuesto y las ventas solo 1,3 % sobre él, así que el margen de contribución perdió 1,6 pp.
- **El capital de trabajo explica el flujo libre.** El presupuesto suponía liberar $11,4 MM entre cuentas por cobrar e inventario. En la realidad se consumieron $7,3 MM, una diferencia de $18,7 MM, mayor que toda la brecha del flujo libre ($17,5 MM).
- **La brecha de caja se acumula hace 24 meses.** El flujo operacional quedó bajo el presupuesto en 18 de los 24 meses: la caja partió $2,5 MM bajo el plan en oct-2024 y llega a $140,8 MM bajo él en sep-2026. Es un problema estructural, no del mes.
- **La liquidez no está en riesgo.** La razón corriente es 8,1x. Lo que se pierde es rentabilidad del capital, no solvencia.
- **Hay caja sin destino definido.** Los $942,7 MM equivalen a 2,5 meses de venta y superan toda la deuda financiera ($160,3 MM, más $12 MM de arrendamientos). El Directorio debería fijar una caja mínima y decidir el uso del excedente.

![Flujo de caja](docs/img/06_flujo_caja.png)

![Comparación interanual](docs/img/02_vs_anio_anterior.png)

## Arquitectura

```
EEFF/EEFF_{REAL|PRESUPUESTO}_YYYY-MM.csv
        │
        ▼
procesar_datos.py ── lee los CSV, valida cuadratura y continuidad de caja,
        │            calcula KPIs y comparaciones → EEFF/datos_procesados.json
        ▼
agente/verificar_informe.py json ── QC: estructura + cruce contra los CSV
        │
        ▼
generar_html.py + generar_pdf.py ── tablero (plantilla_tablero.html + cuentas) + PDF ReportLab
        │
        ▼
agente/verificar_informe.py html ── QC final: subtotales del tablero vs ERP y PDF
        │
        ▼
index.html  +  informes/informe_directorio_YYYY-MM.pdf
```

### Controles de calidad de datos

Ningún informe se publica si falla un control.

- **Cuadratura por estado:** cada total debe ser igual a la suma de sus cuentas (ventas, margen, EBITDA, EBIT, EBT, utilidad, activo y pasivo corriente). También se exige Activo = Pasivo + Patrimonio y caja del flujo = caja del balance.
- **Continuidad entre meses:** el saldo inicial de efectivo de un mes debe ser igual a la caja del mes anterior.
- **Cruce del JSON contra los CSV:** tolerancia de ±1 CLP, ±0,001 en ratios y ±0,5 días.
- **Cruce del tablero contra el ERP:** el tablero recalcula los subtotales desde las cuentas de detalle. Los 11 subtotales de cada mes y escenario deben ser iguales a los del CSV (±5 CLP).
- **Reglas de cierre:** si falta el Real o el Presupuesto del mes, el proceso aborta sin escribir nada. Si falta un comparativo, la pestaña muestra "Sin datos" en vez de inventarlo.

![Detalle de cuentas](docs/img/03_detalle_balance.png)

## Cómo ejecutarlo

Requiere Python 3.12 o superior.

```bash
pip install -r requirements.txt
python run_pipeline.py
```

El script detecta solo el último mes con archivos y ejecuta los 5 pasos. Al terminar, deja `index.html` y los PDF en `informes/`.

Para un cierre nuevo, se agregan `EEFF_REAL_YYYY-MM.csv` y `EEFF_PRESUPUESTO_YYYY-MM.csv` en `EEFF/` y se vuelve a ejecutar.

![PDF de gerencia](docs/img/04_pdf_gerencia.png)

## Operación con agente de IA

La carpeta `agente/` contiene la *skill* con la que un agente de IA ejecuta el cierre de forma autónoma (`SKILL.md`). Sus reglas:

- detectar el período sin preguntar;
- no avanzar si un QC falla;
- no modificar datos ni código;
- no entregar un informe parcial.

El agente orquesta, pero el cálculo es Python determinista y auditable. La IA no calcula ni redacta cifras.

## Estructura

```
├── index.html                 # informe publicado (GitHub Pages)
├── run_pipeline.py            # cierre completo en un comando
├── procesar_datos.py          # lectura, validación y KPIs
├── generar_html.py            # incrusta las cuentas en el tablero y genera los PDF
├── plantilla_tablero.html     # interfaz y cálculos del tablero
├── generar_pdf.py             # PDF de gerencia (ReportLab)
├── insights.py                # reglas de conclusiones y recomendaciones para el PDF
├── comun.py                   # formato es-CL compartido
├── agente/                    # skill del agente + script de QC
├── EEFF/                      # 48 CSV sintéticos (24 meses × Real/Presupuesto)
├── informes/                  # PDF por período
└── docs/                      # metodología y capturas
```

Las fórmulas y convenciones están en [docs/METODOLOGIA.md](docs/METODOLOGIA.md).

## Stack

Python · pandas · ReportLab · HTML/CSS/JavaScript sin dependencias · GitHub Pages

---

<sub>Proyecto de portafolio. Desarrollado con apoyo de herramientas de IA para la generación de código. El diseño del informe, los criterios de control de gestión y la validación de resultados son propios.</sub>
