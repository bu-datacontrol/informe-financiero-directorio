#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generar_html.py
===============
Genera `informe_final.html` desde `EEFF/datos_procesados.json`, sin depender
de ningún template externo ni de `fetch()` (funciona con doble clic, sin CORS).

Diseño
------
* Barra superior compacta: empresa, listas de Año y Mes y botón de descarga.
* Tres pestañas: Real vs Presupuesto / vs Mes Anterior / vs Mismo Mes Año Anterior.
* Por pestaña: 5 tarjetas KPI (Ventas, Margen, EBITDA, EBIT y Caja),
  top 5 desviaciones, alertas y, al final, 3 botones (EERR, Balance, Flujo de
  Caja) que abren TODAS las cuentas del estado para esa comparación.
* El informe incluye todos los períodos: al cambiar Año/Mes se reemplaza el
  contenido al instante (plantillas ya renderizadas, sin recálculo).
* Genera un PDF ReportLab por período en `informes/` y lo incrusta en base64
  en el HTML: "Descargar Informe PDF (Gerencia)" descarga el archivo del
  período seleccionado sin abrir el diálogo de impresión.

Uso
---
    python generar_html.py
    python generar_html.py --sin-pdf
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from comun import (
    UMBRAL_NEUTRO,
    UMBRAL_VAR_AMARILLO,
    etiqueta_corta,
    filas_grafico_ventas,
    fmt_clp,
    fmt_clp_signo,
    fmt_pct_fraccion,
    fmt_puntos,
    fmt_ratio,
    fmt_variacion,
    valor_kpi,
)

BASE_DIR = Path(__file__).resolve().parent
DATOS_DEFECTO = BASE_DIR / "EEFF" / "datos_procesados.json"
SALIDA_DEFECTO = BASE_DIR / "informe_final.html"

ESTADOS_DETALLE = (
    ("EERR", "EERR · Estado de Resultados"),
    ("Balance", "Balance General"),
    ("Flujo de Caja", "Flujo de Caja"),
)

TABS = (
    ("tab1", "Real vs Presupuesto", "real_vs_presupuesto"),
    ("tab2", "Mes Actual vs Mes Anterior", "mes_actual_vs_anterior"),
    ("tab3", "Mes Actual vs Mismo Mes Año Anterior", "mes_actual_vs_ano_anterior"),
)


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def esc(texto: Any) -> str:
    return html_lib.escape("" if texto is None else str(texto))


def clases_delta(delta_pct: Optional[float], favorable: Optional[bool]) -> str:
    if delta_pct is None or abs(delta_pct) < UMBRAL_NEUTRO:
        return "neutral"
    return "positivo" if favorable else "negativo"


def clase_variacion(valor: Optional[float],
                    favorable: Optional[bool] = None) -> str:
    """Semáforo de una variación: verde, rojo o amarillo."""
    if valor is None or abs(valor) < UMBRAL_VAR_AMARILLO:
        return "var-amarillo"
    if favorable is not None:
        return "var-verde" if favorable else "var-rojo"
    return "var-verde" if valor > 0 else "var-rojo"


def chip_delta(kpi: Dict[str, Any], referencia: str) -> str:
    delta_pct = kpi.get("delta_pct")
    clase = clases_delta(delta_pct, kpi.get("favorable"))
    flecha = ""
    if delta_pct is not None and abs(delta_pct) >= UMBRAL_NEUTRO:
        flecha = "▲ " if delta_pct > 0 else "▼ "
    return (
        f'<p class="kpi-delta {clase}">{flecha}{fmt_variacion(delta_pct)}'
        f'<span>{esc(referencia)}</span></p>'
    )


def tarjeta_kpi(kpi: Dict[str, Any], referencia: str) -> str:
    partes = [
        '<article class="kpi">',
        f'  <h3>{esc(kpi["titulo"])}</h3>',
        f'  <p class="kpi-valor">{esc(valor_kpi(kpi))}</p>',
    ]
    if kpi.get("valor_pct") is not None:
        extra = ""
        delta_pp = kpi.get("delta_pp")
        if delta_pp is not None and abs(delta_pp) >= UMBRAL_NEUTRO:
            color = "positivo" if delta_pp > 0 else "negativo"
            extra = f'<span class="pp {color}">{esc(fmt_puntos(delta_pp))}</span>'
        partes.append(
            f'  <p class="kpi-pct">{esc(fmt_pct_fraccion(kpi["valor_pct"], 2))}{extra}</p>'
        )
    elif kpi.get("unidad") == "PCT" and kpi.get("valor_ratio") is not None:
        partes.append(f'  <p class="kpi-sub">{esc(fmt_ratio(kpi["valor_ratio"]))}</p>')

    if kpi.get("id") == "caja":
        extras = []
        if kpi.get("cobertura_cxp") is not None:
            extras.append(f'CxP cubiertas {fmt_ratio(kpi["cobertura_cxp"], 2)}')
        if kpi.get("flujo_operacional") is not None:
            extras.append(f'Flujo op. {fmt_clp(kpi["flujo_operacional"])}')
        if extras:
            partes.append(f'  <p class="kpi-sub">{esc(" · ".join(extras))}</p>')
    elif kpi.get("id") == "flujo_libre_caja":
        extras = []
        if kpi.get("flujo_operacional") is not None:
            extras.append(f'Op. {_compacto(kpi["flujo_operacional"] / 1_000_000)}')
        if kpi.get("flujo_inversion") is not None:
            extras.append(f'Inv. {_compacto(kpi["flujo_inversion"] / 1_000_000)}')
        if extras:
            partes.append(
                f'  <p class="kpi-sub">{esc(" · ".join(extras))} (MM$)</p>'
            )
    elif kpi.get("id") == "cce":
        componentes = []
        if kpi.get("dio") is not None:
            componentes.append(f'DIO {_compacto(kpi["dio"])}')
        if kpi.get("dso") is not None:
            componentes.append(f'DSO {_compacto(kpi["dso"])}')
        if kpi.get("dpo") is not None:
            componentes.append(f'DPO {_compacto(kpi["dpo"])}')
        if componentes:
            partes.append(f'  <p class="kpi-sub">{esc(" · ".join(componentes))}</p>')

    partes.append("  " + chip_delta(kpi, referencia))
    partes.append("</article>")
    return "\n".join(partes)


def rejilla_kpis(comparacion: Dict[str, Any], referencia_corta: str) -> str:
    tarjetas = "\n".join(
        tarjeta_kpi(kpi, referencia_corta) for kpi in comparacion["kpis"]
    )
    return f'<section class="kpis">\n{tarjetas}\n</section>'


def tabla_top_desviaciones(comparacion: Dict[str, Any], referencia: str) -> str:
    filas = []
    for linea in comparacion.get("top_desviaciones") or []:
        filas.append(
            f"<tr>"
            f"<td>{esc(linea['cuenta'])}</td>"
            f'<td class="num">{esc(fmt_clp(linea["comparativo"]))}</td>'
            f'<td class="num">{esc(fmt_clp(linea["actual"]))}</td>'
            f'<td class="num">{esc(fmt_clp_signo(linea["diferencia"]))}</td>'
            f'<td class="num {clase_variacion(linea["variacion_pct"], linea.get("favorable"))}">'
            f'{esc(fmt_variacion(linea["variacion_pct"]))}</td>'
            f"</tr>"
        )
    return f"""<div class="tabla-scroll">
<table class="tabla">
  <thead>
    <tr>
      <th>Cuenta</th>
      <th class="num">{esc(referencia)}</th>
      <th class="num">Actual</th>
      <th class="num">Desviación</th>
      <th class="num">Var. %</th>
    </tr>
  </thead>
  <tbody>
    {''.join(filas)}
  </tbody>
</table>
</div>
<p class="nota">Partidas que explican la desviación (los subtotales Margen, EBITDA, EBIT y Utilidad están en las tarjetas). Color: verde = favorable para el negocio · rojo = desfavorable · amarillo = variación menor a 1%.</p>"""


def bloque_alertas(comparacion: Dict[str, Any]) -> str:
    alertas = comparacion.get("alertas") or []
    if not alertas:
        return '<p class="nota">Sin alertas para este período.</p>'
    tarjetas = []
    for alerta in alertas:
        tarjetas.append(
            f'<div class="alerta {esc(alerta["nivel"])}">'
            f'<strong>{esc(alerta["tipo"])}</strong>'
            f"<p>{esc(alerta['mensaje'])}</p>"
            f"</div>"
        )
    return '<div class="alertas">' + "".join(tarjetas) + "</div>"


def tabla_detalle(comparacion: Dict[str, Any], estado: str,
                  catalogo: Dict[str, List[Dict[str, Any]]],
                  etiqueta_actual: str, etiqueta_comparativo: str,
                  panel_id: str) -> str:
    cuentas = catalogo.get(estado) or []
    valores = (comparacion.get("detalle") or {}).get(estado) or []
    # En el Balance un aumento no es bueno ni malo por sí mismo (más inventario
    # o más CxC consume caja): se muestra la variación sin semáforo. En EERR y
    # Flujo el signo ya incorpora la naturaleza (costos y egresos negativos).
    neutro = estado == "Balance"
    nota = ("Variación sin semáforo: en el balance un aumento no es favorable ni "
            "desfavorable por sí mismo." if neutro else
            "Color: verde = mejora el resultado o la caja · rojo = la empeora · "
            "amarillo = variación menor a 1%.")

    filas = []
    for cuenta, trio in zip(cuentas, valores):
        actual, comparativo, variacion = (list(trio) + [None, None, None])[:3]
        clases = []
        if cuenta.get("es_total"):
            clases.append("total")
        elif cuenta.get("nivel") == "Subcuenta":
            clases.append("subcuenta")
        es_porcentaje = cuenta.get("unidad") == "%"
        clase_var = "var-neutra" if neutro else clase_variacion(variacion)
        monto = fmt_pct_fraccion(actual) if es_porcentaje else fmt_clp(actual)
        referencia = fmt_pct_fraccion(comparativo) if es_porcentaje else fmt_clp(comparativo)
        filas.append(
            f'<tr class="{" ".join(clases)}">'
            f'<td class="codigo">{esc(cuenta["codigo"])}</td>'
            f'<td>{esc(cuenta["cuenta"])}</td>'
            f'<td class="num">{esc(monto)}</td>'
            f'<td class="num">{esc(referencia)}</td>'
            f'<td class="num {clase_var}">'
            f'{esc(fmt_variacion(variacion))}</td>'
            f"</tr>"
        )

    return f"""<div class="detalle-panel" id="{panel_id}">
  <div class="detalle-titulo">{esc(estado)} · {len(cuentas)} cuentas</div>
  <p class="nota" style="margin:6px 8px">{esc(nota)}</p>
  <div class="tabla-scroll detalle-scroll">
    <table class="tabla">
      <thead>
        <tr>
          <th>Código</th>
          <th>Cuenta</th>
          <th class="num">{esc(etiqueta_actual)}</th>
          <th class="num">{esc(etiqueta_comparativo)}</th>
          <th class="num">Var. %</th>
        </tr>
      </thead>
      <tbody>
        {''.join(filas)}
      </tbody>
    </table>
  </div>
</div>"""


def bloque_detalle(comparacion: Dict[str, Any], tab_id: str,
                   catalogo: Dict[str, List[Dict[str, Any]]],
                   etiqueta_actual: str, etiqueta_comparativo: str) -> str:
    botones, paneles = [], []
    for estado, etiqueta in ESTADOS_DETALLE:
        panel_id = f"det-{tab_id}-{estado.replace(' ', '-').lower()}"
        botones.append(
            f'<button class="btn-detalle" type="button" data-detalle="{panel_id}" '
            f'aria-expanded="false">{esc(etiqueta)}</button>'
        )
        paneles.append(
            tabla_detalle(comparacion, estado, catalogo, etiqueta_actual,
                          etiqueta_comparativo, panel_id)
        )
    return f"""<div class="bloque detalle">
  <div class="detalle-cabecera">
    <div>
      <h2>Detalle completo de cuentas</h2>
      <p class="nota">Abre EERR, Balance o Flujo de Caja para ver todas sus cuentas con el monto del mes y su comparación.</p>
    </div>
  </div>
  <div class="botones-detalle">
    {''.join(botones)}
  </div>
  {''.join(paneles)}
</div>"""


def _fmt_millones(valor: Optional[float]) -> str:
    """Etiqueta corta sobre cada barra, en millones de CLP: '377'."""
    if valor is None:
        return ""
    return f"{valor / 1_000_000:,.0f}".replace(",", ".")


def _fecha_generacion(iso: str) -> str:
    """'2026-12-23T17:06:42-03:00' -> '23-12-2026 17:06'."""
    if not iso or len(iso) < 16:
        return iso or ""
    return f"{iso[8:10]}-{iso[5:7]}-{iso[0:4]} {iso[11:16]}"


def _compacto(valor: Optional[float]) -> str:
    """Cifra compacta es-CL con un decimal: '44,3' / '−19,4'."""
    if valor is None:
        return "—"
    signo = "\u2212" if valor < 0 else ""
    texto = f"{abs(valor):,.1f}"
    return signo + texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def bloque_grafico(datos: Dict[str, Any], comparacion: Dict[str, Any]) -> str:
    """Barras mensuales de ventas vs el comparativo, con la línea de margen."""
    filas, nombre_comparativo = filas_grafico_ventas(
        datos, comparacion["periodo_actual"], comparacion["tendencia"]
    )
    if not filas:
        return ""

    anio = comparacion["periodo_actual"][:4]
    valores = [
        valor for fila in filas
        for valor in (fila["actual"], fila["comparativo"]) if valor
    ]
    margenes = [fila["margen"] for fila in filas if fila.get("margen")]
    maximo = max(valores + margenes) if (valores or margenes) else 1.0

    grupos = []
    puntos = []
    circulos = []
    etiquetas = []
    for indice, fila in enumerate(filas):
        alto_real = 0.0 if not fila["actual"] else max(2.0, fila["actual"] / maximo * 100.0)
        alto_comp = 0.0 if not fila["comparativo"] else max(2.0, fila["comparativo"] / maximo * 100.0)
        clase = " destacado" if fila["seleccionado"] else ""
        titulo_real = f'{fila["etiqueta"]}: Real {fmt_clp(fila["actual"])}'
        titulo_comp = f'{fila["etiqueta"]}: {nombre_comparativo} {fmt_clp(fila["comparativo"])}'

        variacion = None
        if fila["actual"] and fila["comparativo"]:
            variacion = (fila["actual"] - fila["comparativo"]) / abs(fila["comparativo"]) * 100.0
        if variacion is None or abs(variacion) < UMBRAL_VAR_AMARILLO:
            clase_var = " amarillo"
        else:
            clase_var = " positivo" if variacion > 0 else " negativo"
        texto_var = fmt_variacion(variacion) if variacion is not None else ""

        margen = fila.get("margen")
        if margen is not None:
            x = (indice + 0.5) * 1000.0 / len(filas)
            y = 18.0 + (1.0 - margen / maximo) * 162.0
            puntos.append(f"{x:.1f},{y:.1f}")
            titulo_margen = (
                f'{fila["etiqueta"]}: Margen contribución {fmt_clp(margen)}'
            )
            circulos.append(
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.6">'
                f"<title>{esc(titulo_margen)}</title></circle>"
            )
            etiqueta_x = (indice + 0.5) * 100.0 / len(filas)
            etiqueta_bottom = (
                (34.0 + (margen / maximo) * 162.0) / 214.0 * 100.0
            )
            etiquetas.append(
                f'<span class="margen-val" style="left:{etiqueta_x:.2f}%;'
                f'bottom:calc({etiqueta_bottom:.2f}% + 5px)">'
                f'{esc(_fmt_millones(margen))}</span>'
            )

        grupos.append(
            f'<div class="grupo{clase}">'
            f'<div class="par">'
            f'<div class="barra-wrap">'
            f'<span class="valor real" style="bottom:calc({alto_real:.1f}% + 3px)">'
            f'{esc(_fmt_millones(fila["actual"]))}</span>'
            f'<div class="barra-venta real" style="height:{alto_real:.1f}%" '
            f'title="{esc(titulo_real)}"></div>'
            f"</div>"
            f'<div class="barra-wrap">'
            f'<span class="valor comp" style="bottom:calc({alto_comp:.1f}% + 3px)">'
            f'{esc(_fmt_millones(fila["comparativo"]))}</span>'
            f'<div class="barra-venta comp" style="height:{alto_comp:.1f}%" '
            f'title="{esc(titulo_comp)}"></div>'
            f"</div>"
            f"</div>"
            f'<span class="mes">{esc(fila["etiqueta"])}</span>'
            f'<span class="var{clase_var}">{esc(texto_var)}</span>'
            f"</div>"
        )

    linea_margen = ""
    if len(puntos) >= 2:
        linea_margen = (
            '<svg class="linea-margen" viewBox="0 0 1000 214" '
            'preserveAspectRatio="none" aria-hidden="true">'
            f'<polyline points="{" ".join(puntos)}" fill="none" '
            'stroke="#2E6F6A" stroke-width="2" stroke-linejoin="round" '
            'vector-effect="non-scaling-stroke"/>'
            f'{"".join(circulos)}'
            "</svg>"
        )

    return f"""<div class="bloque grafico">
  <div class="grafico-cabecera">
    <h2>Ventas {esc(anio)} · Real vs {esc(nombre_comparativo)}</h2>
    <div class="leyenda">
      <span><i class="punto real"></i>Real</span>
      <span><i class="punto comp"></i>{esc(nombre_comparativo)}</span>
      <span><i class="punto margen"></i>Margen contribución real</span>
    </div>
  </div>
  <div class="barras">
    {linea_margen}
    {''.join(etiquetas)}
    {''.join(grupos)}
  </div>
  <p class="nota">Ventas mensuales del año seleccionado. Etiquetas sobre cada barra y sobre cada punto de la línea (margen de contribución real) en millones de CLP; la variación compara contra el comparativo de la pestaña.</p>
</div>"""


def panel_html(comparacion: Dict[str, Any], tab_id: str,
               catalogo: Dict[str, List[Dict[str, Any]]],
               datos: Dict[str, Any], activo: bool = False) -> str:
    if not comparacion.get("disponible"):
        return (
            f'<section class="panel{" activo" if activo else ""}" id="{tab_id}">'
            f'<div class="bloque"><p class="nota">'
            f'{esc(comparacion.get("motivo", "Sin datos comparativos."))}</p></div>'
            f"</section>"
        )

    actual_txt = f"Real {etiqueta_corta(comparacion['periodo_actual'])}"
    comparativo = comparacion["periodo_comparativo_etiqueta"] or "s/d"
    if comparacion["tendencia"] == "presupuesto":
        referencia_corta = f"vs Ppto {etiqueta_corta(comparacion['periodo_actual'])}"
    else:
        referencia_corta = f"vs {etiqueta_corta(comparacion['periodo_comparativo'])}"

    return f"""<section class="panel{" activo" if activo else ""}" id="{tab_id}">
  <p class="contexto"><strong>{esc(actual_txt)}</strong><span class="vs">vs</span><strong>{esc(comparativo)}</strong></p>
  {rejilla_kpis(comparacion, referencia_corta)}
  {bloque_grafico(datos, comparacion)}
  <div class="dos-columnas">
    <div class="bloque">
      <h2>Top 5 desviaciones por partida</h2>
      {tabla_top_desviaciones(comparacion, comparativo)}
    </div>
    <div class="bloque">
      <h2>Alertas y observaciones</h2>
      {bloque_alertas(comparacion)}
    </div>
  </div>
  {bloque_detalle(comparacion, tab_id, catalogo, actual_txt, comparativo)}
</section>"""


def paneles_de_periodo(datos: Dict[str, Any], periodo: str) -> str:
    vista = datos["periodos"][periodo]
    catalogo = datos["catalogo_cuentas"]
    paneles = []
    for indice, (tab_id, _titulo, clave) in enumerate(TABS):
        comparacion = vista["comparaciones"][clave]
        paneles.append(
            panel_html(comparacion, tab_id, catalogo, datos, activo=indice == 0)
        )
    return "\n".join(paneles)


# ---------------------------------------------------------------------------
# CSS / JS
# ---------------------------------------------------------------------------

CSS = """
:root{
  --navy:#1B2A41; --turquesa:#2F4858; --purpura:#A8894F; --coral:#9B4A3F;
  --ambar:#A8894F; --amarillo:#B8860B; --verde:#4F6F52; --texto:#2A2F36; --gris:#6E747C;
  --borde:#E1E4E8; --fondo:#F2F3F5; --blanco:#FFFFFF;
  --sombra:0 1px 2px rgba(20,30,45,.04), 0 2px 6px rgba(20,30,45,.06);
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--fondo);color:var(--texto);font-family:'Segoe UI',Arial,sans-serif;
     font-size:13.5px;line-height:1.45;-webkit-font-smoothing:antialiased}

.barra{background:var(--navy);color:#fff;display:flex;justify-content:space-between;
       align-items:center;gap:16px;padding:9px 22px;flex-wrap:wrap}
.marca{display:flex;flex-direction:column;gap:1px;min-width:0}
.marca .etiqueta{font-size:9.5px;letter-spacing:1px;text-transform:uppercase;color:#9AA3B8}
.marca strong{font-size:14.5px;font-weight:600;letter-spacing:.2px}
.controles{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.dato{display:flex;flex-direction:column;background:rgba(255,255,255,.07);
      border:1px solid rgba(255,255,255,.14);border-radius:7px;padding:3px 10px;min-width:82px}
.dato span{font-size:8.5px;letter-spacing:.9px;text-transform:uppercase;color:#9AA3B8}
.dato select{background:transparent;border:0;color:#fff;font-family:inherit;
             font-size:12.5px;font-weight:600;outline:none;cursor:pointer;padding:1px 0;
             width:100%}
.dato select option{color:#1E2235;background:#fff}
.btn-pdf{display:inline-block;text-decoration:none;text-align:center;
         background:var(--purpura);color:var(--navy);border:0;border-radius:6px;
         padding:9px 16px;font-size:12.5px;font-weight:700;cursor:pointer;
         font-family:inherit;transition:background .15s;white-space:nowrap}
.btn-pdf:hover{background:#B79A5F}
.btn-pdf.secundario{background:#fff;color:var(--navy);border:1px solid var(--borde)}
.btn-pdf.secundario:hover{background:#F3F1EC}

.tabs{max-width:1400px;margin:0 auto;padding:12px 22px 0;display:flex;gap:6px;
      flex-wrap:wrap;align-items:flex-end}
.tab{background:#fff;border:1px solid var(--borde);border-bottom:0;
     border-radius:8px 8px 0 0;padding:9px 16px;font-size:12.5px;font-weight:600;
     color:var(--gris);cursor:pointer;font-family:inherit;transition:all .15s}
.tab:hover{color:var(--navy);border-color:#C9CDD4}
.tab.activo{background:var(--navy);color:#fff;border-color:var(--navy)}

.contenido{max-width:1400px;margin:0 auto;padding:0 22px 26px}
.panel{display:none}
.panel.activo{display:block}
.contexto{margin:13px 0 0;font-size:12px;color:var(--gris)}
.contexto strong{color:var(--navy)}
.contexto .vs{color:var(--purpura);font-weight:700;margin:0 7px;text-transform:uppercase;
              font-size:10.5px;letter-spacing:.6px}

.kpis{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:9px;margin:12px 0 14px}
.kpi{background:#fff;border:1px solid var(--borde);border-top:3px solid var(--turquesa);
     border-radius:9px;padding:10px 11px;box-shadow:var(--sombra);display:flex;
     flex-direction:column;min-width:0}
.kpi:nth-child(2){border-top-color:var(--purpura)}
.kpi:nth-child(4){border-top-color:var(--purpura)}
.kpi:nth-child(5){border-top-color:var(--ambar)}
.kpi:nth-child(6){border-top-color:var(--verde)}
.kpi:nth-child(7){border-top-color:var(--coral)}
.kpi h3{margin:0 0 3px;font-size:9.5px;letter-spacing:.7px;text-transform:uppercase;
        color:var(--gris);font-weight:700}
.kpi-valor{margin:0;font-size:1.32rem;font-weight:700;color:var(--navy);
           line-height:1.12;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.kpi-pct{margin:3px 0 0;font-size:12px;font-weight:700;color:var(--purpura)}
.kpi-sub{margin:3px 0 0;font-size:11px;color:var(--gris)}
.pp{font-size:10.5px;font-weight:600;margin-left:5px}
.pp.positivo{color:var(--verde)}
.pp.negativo{color:var(--coral)}
.kpi-delta{margin:9px 0 0;font-size:11px;font-weight:600;color:var(--gris);
           background:#F3F4F6;border-radius:6px;padding:3px 7px;align-self:flex-start}
.kpi-delta span{font-weight:400;color:var(--gris);margin-left:4px;font-size:10.5px}
.kpi-delta.positivo{background:rgba(79,111,82,.12);color:var(--verde)}
.kpi-delta.negativo{background:rgba(155,74,63,.10);color:var(--coral)}
.kpi-delta.neutral{background:rgba(184,134,11,.12);color:var(--amarillo)}

/* Gráfico de ventas */
.grafico .grafico-cabecera{display:flex;justify-content:space-between;align-items:center;
                           gap:12px;flex-wrap:wrap;margin-bottom:4px}
.grafico .grafico-cabecera h2{margin:0}
.leyenda{display:flex;gap:14px;font-size:10.5px;color:var(--gris);align-items:center}
.leyenda .punto{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px}
.leyenda .punto.real{background:var(--turquesa)}
.leyenda .punto.comp{background:var(--purpura)}
.leyenda .punto.margen{background:#2E6F6A}
.grafico .barras{position:relative;display:flex;align-items:flex-end;gap:8px;height:214px;
                 padding:18px 2px 0;border-bottom:1px solid var(--borde)}
.linea-margen{position:absolute;left:0;top:0;width:100%;height:100%;
              pointer-events:none;overflow:visible}
.margen-val{position:absolute;transform:translateX(-50%);font-size:9px;
            font-weight:700;color:#2E6F6A;white-space:nowrap;pointer-events:none;
            background:#fff;border:1px solid rgba(46,111,106,.45);border-radius:4px;
            padding:0 4px;line-height:14px;z-index:3;box-shadow:0 1px 2px rgba(0,0,0,.08)}
.grupo{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:flex-end;
       align-items:center;height:100%;border-radius:5px}
.grupo.destacado{background:rgba(168,137,79,.10)}
.par{position:relative;height:calc(100% - 34px);display:flex;align-items:flex-end;
     justify-content:center;gap:4px;width:100%}
.barra-wrap{position:relative;height:100%;width:44%;max-width:22px;display:flex;
            align-items:flex-end}
.barra-venta{width:100%;min-height:2px;border-radius:3px 3px 0 0}
.barra-venta.real{background:var(--turquesa)}
.barra-venta.comp{background:var(--purpura);opacity:.7}
.valor{position:absolute;left:50%;transform:translateX(-50%);font-size:8px;
       font-weight:600;white-space:nowrap;letter-spacing:-.2px}
.valor.real{color:var(--turquesa)}
.valor.comp{color:var(--purpura)}
.mes{font-size:10px;color:var(--gris);margin-top:5px;letter-spacing:.3px}
.var{font-size:9px;font-weight:600;color:var(--gris);margin-top:1px}
.var.positivo{color:var(--verde)}
.var.negativo{color:var(--coral)}
.var.amarillo{color:var(--amarillo)}
.grafico .nota{margin-top:7px}

.bloque{background:#fff;border:1px solid var(--borde);border-radius:9px;
        padding:13px 15px;box-shadow:var(--sombra);margin-bottom:13px}
.bloque h2{margin:0 0 9px;font-size:11px;letter-spacing:.7px;text-transform:uppercase;
           color:var(--navy);font-weight:700}
.dos-columnas{display:grid;grid-template-columns:1.45fr 1fr;gap:13px;align-items:start}
.dos-columnas .bloque{margin-bottom:13px}

.tabla{width:100%;border-collapse:collapse;font-size:12.5px}
.tabla th{background:var(--navy);color:#fff;text-align:left;font-size:9.5px;
          letter-spacing:.6px;text-transform:uppercase;padding:7px 8px;font-weight:600}
.tabla td{padding:6px 8px;border-bottom:1px solid #F0F2F6;vertical-align:middle}
.tabla tbody tr:nth-child(even){background:#FAFBFC}
.tabla tbody tr:hover{background:#F5F8FF}
.tabla .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.tabla .num.var-verde{color:var(--verde);font-weight:700}
.tabla .num.var-rojo{color:var(--coral);font-weight:700}
.tabla .num.var-amarillo{color:var(--amarillo);font-weight:700}
.tabla .num.var-neutra{color:var(--texto);font-weight:600}
.tabla .total{font-weight:700;background:#F1FBF8 !important}
.tabla .total td{border-bottom:1px solid #D7F3EC}
.tabla .codigo{color:var(--gris);font-size:11.5px;font-variant-numeric:tabular-nums}
.tabla .subcuenta td:first-child{padding-left:16px}
.tabla .vacio{color:var(--gris);font-size:11px;padding:8px}
.tabla-scroll{overflow:auto}
.detalle-scroll{max-height:430px}
.detalle-scroll thead th{position:sticky;top:0;z-index:2}

.alertas{display:flex;flex-direction:column;gap:7px}
.alerta{border-left:3px solid var(--coral);background:#FAF3F2;border-radius:6px;
        padding:7px 10px}
.alerta.advertencia{border-color:var(--ambar);background:#FAF7F0}
.alerta.ok{border-color:var(--verde);background:#F2F6F2}
.alerta strong{display:block;font-size:9.5px;letter-spacing:.7px;text-transform:uppercase;
               color:var(--gris);font-weight:700}
.alerta p{margin:2px 0 0;font-size:11.8px;color:var(--texto)}
.nota{margin:0;font-size:11.5px;color:var(--gris)}

.detalle-cabecera{display:flex;justify-content:space-between;gap:12px;align-items:flex-start}
.detalle-cabecera .nota{margin:0 0 9px}
.botones-detalle{display:flex;gap:8px;flex-wrap:wrap;margin:0 0 10px}
.btn-detalle{background:#fff;border:1px solid var(--borde);border-radius:7px;
             padding:8px 14px;font-size:12px;font-weight:600;color:var(--navy);
             cursor:pointer;font-family:inherit;transition:all .15s}
.btn-detalle:hover{border-color:var(--turquesa);color:var(--verde)}
.btn-detalle.activo{background:var(--navy);color:#fff;border-color:var(--navy)}
.detalle-panel{display:none;border:1px solid var(--borde);border-radius:8px;
               overflow:hidden;margin-bottom:9px}
.detalle-panel.abierto{display:block}
.detalle-titulo{background:#F8FAFC;border-bottom:1px solid var(--borde);
                padding:7px 10px;font-size:10.5px;font-weight:700;letter-spacing:.5px;
                text-transform:uppercase;color:var(--gris)}

.pie{max-width:1400px;margin:0 auto;padding:0 22px 28px;display:flex;
     justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;
     color:var(--gris);font-size:11px}
.oculto{display:none}

@media (max-width:1150px){
  .kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
  .dos-columnas{grid-template-columns:1fr}
}
@media (max-width:720px){
  .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
  .barra{padding:9px 14px}
  .tabs,.contenido,.pie{padding-left:14px;padding-right:14px}
  .kpi-valor{font-size:1.2rem}
}
@media print{
  body{background:#fff}
  .barra,.tabs,.btn-pdf,.botones-detalle,.pie .btn-pdf{display:none !important}
  .contenido{max-width:none;padding:0}
  .panel{display:none !important}
  .panel.activo{display:block !important}
  .bloque,.kpi{box-shadow:none}
  .detalle-scroll{max-height:none}
}
"""

SCRIPT = """
(function () {
  var MESES = ['ene','feb','mar','abr','may','jun','jul','ago','sep','oct','nov','dic'];
  var datos = JSON.parse(document.getElementById('periodos-json').textContent);
  var contenido = document.getElementById('contenido');
  var selAnio = document.getElementById('sel-anio');
  var selMes = document.getElementById('sel-mes');
  var botonesPdf = document.querySelectorAll('[data-pdf]');
  var periodoActual = datos.periodoActual;
  var pdfs = {};
  try {
    pdfs = JSON.parse(document.getElementById('pdfs-json').textContent || '{}');
  } catch (error) {
    pdfs = {};
  }
  var tabActiva = 'tab1';

  function opciones(select, valores, seleccionado) {
    select.innerHTML = '';
    valores.forEach(function (valor) {
      var opcion = document.createElement('option');
      opcion.value = valor;
      opcion.textContent = valor;
      if (valor === seleccionado) { opcion.selected = true; }
      select.appendChild(opcion);
    });
    if (seleccionado) { select.value = seleccionado; }
  }

  function etiquetaMes(mes) {
    var indice = parseInt(mes, 10) - 1;
    return mes + ' · ' + (MESES[indice] || '');
  }

  function opcionesMes(anio, seleccionado) {
    var meses = (datos.periodosPorAnio[anio] || []).slice();
    selMes.innerHTML = '';
    meses.forEach(function (mes) {
      var opcion = document.createElement('option');
      opcion.value = mes;
      opcion.textContent = etiquetaMes(mes);
      if (mes === seleccionado) { opcion.selected = true; }
      selMes.appendChild(opcion);
    });
    if (seleccionado) { selMes.value = seleccionado; }
  }

  function actualizarPdf(periodo) {
    periodoActual = periodo;
  }

  function descargarPdf() {
    var base64 = pdfs[periodoActual];
    if (!base64) {
      window.alert('El PDF del período ' + periodoActual +
                   ' no está incrustado en este informe.');
      return;
    }
    var binario = atob(base64);
    var bytes = new Uint8Array(binario.length);
    for (var i = 0; i < binario.length; i += 1) {
      bytes[i] = binario.charCodeAt(i);
    }
    var blob = new Blob([bytes], { type: 'application/pdf' });
    var url = URL.createObjectURL(blob);
    var enlace = document.createElement('a');
    enlace.href = url;
    enlace.download = 'informe_directorio_' + periodoActual + '.pdf';
    document.body.appendChild(enlace);
    enlace.click();
    document.body.removeChild(enlace);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 4000);
  }

  function activarTab(id) {
    tabActiva = id;
    document.querySelectorAll('.panel').forEach(function (panel) {
      panel.classList.toggle('activo', panel.id === id);
    });
    document.querySelectorAll('.tab').forEach(function (tab) {
      var activo = tab.dataset.tab === id;
      tab.classList.toggle('activo', activo);
      tab.setAttribute('aria-selected', activo ? 'true' : 'false');
    });
  }

  function aplicarPeriodo(periodo) {
    var plantilla = document.getElementById('vista-' + periodo);
    if (!plantilla) { return; }
    contenido.innerHTML = plantilla.innerHTML;
    activarTab(tabActiva);
    actualizarPdf(periodo);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function periodoSeleccionado() {
    return selAnio.value + '-' + selMes.value;
  }

  opciones(selAnio, Object.keys(datos.periodosPorAnio).sort(), datos.periodoActual.slice(0, 4));
  opcionesMes(datos.periodoActual.slice(0, 4), datos.periodoActual.slice(5, 7));

  selAnio.addEventListener('change', function () {
    var meses = datos.periodosPorAnio[selAnio.value] || [];
    opcionesMes(selAnio.value, meses[meses.length - 1]);
    aplicarPeriodo(periodoSeleccionado());
  });
  selMes.addEventListener('change', function () {
    aplicarPeriodo(periodoSeleccionado());
  });

  document.querySelectorAll('.tab').forEach(function (tab) {
    tab.addEventListener('click', function () { activarTab(tab.dataset.tab); });
  });

  contenido.addEventListener('click', function (evento) {
    var boton = evento.target.closest('[data-detalle]');
    if (!boton) { return; }
    var panel = document.getElementById(boton.dataset.detalle);
    if (!panel) { return; }
    var abierto = panel.classList.toggle('abierto');
    boton.classList.toggle('activo', abierto);
    boton.setAttribute('aria-expanded', abierto ? 'true' : 'false');
  });

  botonesPdf.forEach(function (boton) {
    boton.addEventListener('click', function (evento) {
      evento.preventDefault();
      descargarPdf();
    });
  });

  window.addEventListener('beforeprint', function () {
    document.querySelectorAll('.detalle-panel').forEach(function (panel) {
      panel.classList.add('abierto');
    });
  });

  actualizarPdf(datos.periodoActual);
})();
"""


# ---------------------------------------------------------------------------
# Documento
# ---------------------------------------------------------------------------

def construir_documento(datos: Dict[str, Any],
                        pdfs_b64: Dict[str, str]) -> str:
    meta = datos["meta"]
    periodo_actual = meta["periodo_actual"]
    empresa = esc(meta.get("empresa") or "Empresa")
    periodos = meta.get("periodos_disponibles") or []

    botones_tab = "".join(
        f'<button class="tab{" activo" if indice == 0 else ""}" type="button" '
        f'data-tab="{tab_id}" role="tab" aria-selected="{"true" if indice == 0 else "false"}">'
        f"{esc(titulo)}</button>"
        for indice, (tab_id, titulo, _clave) in enumerate(TABS)
    )

    contenido_inicial = paneles_de_periodo(datos, periodo_actual)

    plantillas = []
    for periodo in periodos:
        plantillas.append(
            f'<template id="vista-{esc(periodo)}">{paneles_de_periodo(datos, periodo)}</template>'
        )

    datos_js = json.dumps(
        {
            "periodoActual": periodo_actual,
            "periodosPorAnio": meta.get("periodos_por_anio") or {},
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )

    pdfs_js = json.dumps(pdfs_b64, separators=(",", ":"))
    boton_pdf = ('<button class="btn-pdf" type="button" data-pdf>'
                 "Descargar Informe PDF (Gerencia)</button>")
    boton_pdf_pie = ('<button class="btn-pdf secundario" type="button" data-pdf>'
                     "Descargar informe PDF</button>")

    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Informe Financiero · Directorio</title>
<style>{CSS}</style>
</head>
<body>
<header class="barra">
  <div class="marca">
    <span class="etiqueta">Informe financiero · Directorio · Empresa ficticia, datos sintéticos</span>
    <strong>{empresa}</strong>
  </div>
  <div class="controles">
    <label class="dato"><span>Año</span><select id="sel-anio" aria-label="Año"></select></label>
    <label class="dato"><span>Mes</span><select id="sel-mes" aria-label="Mes"></select></label>
    {boton_pdf}
  </div>
</header>

<nav class="tabs" role="tablist" aria-label="Comparaciones">
  {botones_tab}
</nav>

<main class="contenido" id="contenido">
{contenido_inicial}
</main>

<footer class="pie">
  <span>Generado el {esc(_fecha_generacion(meta.get("generado_en", "")))} · {meta.get("archivos_procesados", {}).get("total", 0)} archivos EEFF · Cifras en {esc(meta.get("moneda") or "CLP")}</span>
  {boton_pdf_pie}
</footer>

<div id="vistas" hidden>
{''.join(plantillas)}
</div>
<script type="application/json" id="periodos-json">{datos_js}</script>
<script type="application/json" id="pdfs-json">{pdfs_js}</script>
<script>{SCRIPT}</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Verificación
# ---------------------------------------------------------------------------

def verificar_documento(documento: str, datos: Dict[str, Any]) -> List[str]:
    problemas: List[str] = []
    periodos = datos["meta"].get("periodos_disponibles") or []

    if documento.count('id="vista-') != len(periodos):
        problemas.append("no hay una plantilla por período")
    if documento.count('class="kpi"') < 7 * (len(periodos) - 4):
        problemas.append(
            f"tarjetas KPI insuficientes: {documento.count('class=\"kpi\"')}"
        )
    if documento.count('<select id="sel-anio"') != 1:
        problemas.append("falta el selector de año")
    if documento.count('<select id="sel-mes"') != 1:
        problemas.append("falta el selector de mes")
    if documento.count("data-pdf") < 2:
        problemas.append("faltan los enlaces de descarga PDF")
    if "Resumen por estado" in documento:
        problemas.append("quedó el bloque de resumen de EEFF")
    for codigo in ("571000", "572000", "573000", "574000"):
        if f'"codigo">{codigo}' in documento or f">{codigo}<" in documento:
            problemas.append(f"quedó la cuenta excluida {codigo}")
    for residuo in ("dashboard.html", "fetch(", "datos_procesados.json", "Cargando datos"):
        if residuo in documento:
            problemas.append(f"residuo: {residuo!r}")
    return problemas


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera informe_final.html con los PDF por período incrustados."
    )
    parser.add_argument("--datos", type=Path, default=DATOS_DEFECTO)
    parser.add_argument("--salida", type=Path, default=SALIDA_DEFECTO)
    parser.add_argument("--sin-pdf", action="store_true",
                        help="No genera ni incrusta PDF (el botón queda inactivo).")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = parsear_argumentos(argv)
    datos_ruta = argumentos.datos.expanduser().resolve()
    salida = argumentos.salida.expanduser().resolve()

    if not datos_ruta.is_file():
        print(f"[ERROR] No existe el JSON: {datos_ruta}", file=sys.stderr)
        print("        Ejecuta primero: python procesar_datos.py", file=sys.stderr)
        return 1

    datos = json.loads(datos_ruta.read_text(encoding="utf-8"))
    meta = datos["meta"]
    periodos = meta.get("periodos_disponibles") or []

    import base64

    pdfs_b64: Dict[str, str] = {}
    if not argumentos.sin_pdf:
        try:
            from generar_pdf import construir_pdf

            carpeta_pdf = salida.parent / "informes"
            carpeta_pdf.mkdir(parents=True, exist_ok=True)
            for periodo in periodos:
                pdf = construir_pdf(datos, periodo)
                (carpeta_pdf / f"informe_directorio_{periodo}.pdf").write_bytes(pdf)
                pdfs_b64[periodo] = base64.b64encode(pdf).decode("ascii")
        except Exception as error:  # pragma: no cover
            print(f"[ERROR] No se pudieron generar los PDF ({error}).",
                  file=sys.stderr)
            return 1
        if len(pdfs_b64) != len(periodos):
            print(f"[ERROR] PDF incompletos: {len(pdfs_b64)} de "
                  f"{len(periodos)} períodos.", file=sys.stderr)
            return 1

    documento = construir_documento(datos, pdfs_b64)
    pdfs = len(pdfs_b64)
    problemas = verificar_documento(documento, datos)
    if problemas:
        print("[ERROR] El HTML generado no pasó la verificación:", file=sys.stderr)
        for problema in problemas:
            print(f"  - {problema}", file=sys.stderr)
        return 1

    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(documento, encoding="utf-8", newline="\n")

    print("=" * 78)
    print("GENERACIÓN DEL INFORME HTML")
    print("=" * 78)
    print(f"Datos        : {datos_ruta}")
    print(f"Período base : {meta.get('periodo_actual')} "
          f"({len(periodos)} períodos seleccionables)")
    print(f"Empresa      : {meta.get('empresa') or 's/d'}")
    print(f"Vistas       : 3 pestañas x {len(periodos)} períodos")
    if pdfs:
        print(f"PDF          : {pdfs} archivos en {salida.parent / 'informes'} "
              f"(incrustados en el HTML)")
    else:
        print("PDF          : no generados (el botón queda inactivo)")
    print(f"[OK] Informe generado: {salida}  "
          f"({salida.stat().st_size / 1024:.0f} KB)")
    print("=" * 78)
    return 0


if __name__ == "__main__":
    sys.exit(main())
