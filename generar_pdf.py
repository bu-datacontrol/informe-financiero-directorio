#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generar_pdf.py
==============
Genera el informe ejecutivo en PDF para el Directorio a partir de
`EEFF/datos_procesados.json`.

Contenido
---------
1. Portada con identificación del informe.
2. Resumen ejecutivo: KPIs, alertas, insights con recomendación y puente de EBITDA.
3. Tres secciones de comparación (Real vs Presupuesto, vs mes anterior,
   vs mismo mes del año anterior), cada una con sus KPIs, top de
   desviaciones y alertas.
4. Anexo con TODAS las cuentas de EERR, Balance y Flujo de Caja.

El PDF se escribe en disco; `generar_html.py` reutiliza `construir_pdf()` y el
tablero enlaza el del mes seleccionado.

Uso
---
    python generar_pdf.py
    python generar_pdf.py --datos EEFF/datos_procesados.json --salida informe.pdf
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from reportlab.pdfgen import canvas

from comun import (
    UMBRAL_NEUTRO,
    UMBRAL_VAR_AMARILLO,
    etiqueta_corta,
    etiqueta_larga,
    filas_grafico_ventas,
    fmt_clp,
    fmt_clp_signo,
    fmt_dias,
    fmt_dias_signo,
    fmt_pct_fraccion,
    fmt_pct_numero,
    fmt_puntos,
    fmt_ratio,
    fmt_variacion,
    miles,
    valor_kpi,
)

BASE_DIR = Path(__file__).resolve().parent
DATOS_DEFECTO = BASE_DIR / "EEFF" / "datos_procesados.json"

# ---------------------------------------------------------------------------
# Paleta (la del tablero, sobre fondo blanco para que se pueda imprimir)
# ---------------------------------------------------------------------------

NAVY = colors.HexColor("#0D1430")
NAVY_CLARO = colors.HexColor("#1B2A5C")
TURQUESA = colors.HexColor("#0E8FAC")
TURQUESA_CLARO = colors.HexColor("#E6F5F9")
PURPURA = colors.HexColor("#C046D6")
ROJO = colors.HexColor("#C2304A")
VERDE = colors.HexColor("#15803D")
GRIS = colors.HexColor("#5B6785")
GRIS_CLARO = colors.HexColor("#DCE3EF")
GRIS_FONDO = colors.HexColor("#F6F8FC")
NEGRO = colors.HexColor("#1A2238")
BLANCO = colors.white
CIAN = colors.HexColor("#14B0D0")
CIAN_CLARO = colors.HexColor("#4FE3FB")
AMBAR = colors.HexColor("#B45309")
AMARILLO = colors.HexColor("#8A6D00")
MARGEN = colors.HexColor("#6A50E0")

# ---------------------------------------------------------------------------
# Fuentes
# ---------------------------------------------------------------------------

FUENTE = "Helvetica"
FUENTE_BOLD = "Helvetica-Bold"
FUENTE_ITALIC = "Helvetica-Oblique"


def registrar_fuentes() -> None:
    """Registra Arial (Windows) o Liberation Sans (Linux); si no, deja Helvetica."""
    global FUENTE, FUENTE_BOLD, FUENTE_ITALIC
    windows = Path(r"C:\Windows\Fonts")
    linux = Path("/usr/share/fonts/truetype/liberation")
    familias = (
        (windows / "arial.ttf", windows / "arialbd.ttf", windows / "ariali.ttf"),
        (linux / "LiberationSans-Regular.ttf", linux / "LiberationSans-Bold.ttf",
         linux / "LiberationSans-Italic.ttf"),
    )
    for rutas in familias:
        if not all(ruta.is_file() for ruta in rutas):
            continue
        try:
            from reportlab.lib.fonts import addMapping

            nombres = ("Informe", "Informe-Bold", "Informe-Italic")
            for nombre, ruta in zip(nombres, rutas):
                pdfmetrics.registerFont(TTFont(nombre, str(ruta)))
            addMapping("Informe", 0, 0, "Informe")
            addMapping("Informe", 1, 0, "Informe-Bold")
            addMapping("Informe", 0, 1, "Informe-Italic")
            addMapping("Informe", 1, 1, "Informe-Bold")
            FUENTE, FUENTE_BOLD, FUENTE_ITALIC = nombres
            return
        except Exception:  # pragma: no cover - si la fuente falla, se prueba la siguiente
            continue


# ---------------------------------------------------------------------------
# Estilos
# ---------------------------------------------------------------------------

def _estilos() -> Dict[str, ParagraphStyle]:
    base = ParagraphStyle(
        "base", fontName=FUENTE, fontSize=8.4, leading=10.8, textColor=NEGRO,
    )
    return {
        "cuerpo": ParagraphStyle("cuerpo", parent=base),
        "celda": ParagraphStyle("celda", parent=base, fontSize=7.9, leading=9.6),
        "celda_der": ParagraphStyle("celda_der", parent=base, fontSize=7.9,
                                    leading=9.6, alignment=TA_RIGHT),
        "celda_centro": ParagraphStyle("celda_centro", parent=base, fontSize=7.9,
                                       leading=9.6, alignment=TA_CENTER),
        "celda_bold": ParagraphStyle("celda_bold", parent=base, fontSize=7.9,
                                     leading=9.6, fontName=FUENTE_BOLD),
        "cabecera": ParagraphStyle("cabecera", parent=base, fontSize=7.5,
                                   leading=9.0, fontName=FUENTE_BOLD,
                                   textColor=BLANCO),
        "cabecera_der": ParagraphStyle("cabecera_der", parent=base, fontSize=7.5,
                                       leading=9.0, fontName=FUENTE_BOLD,
                                       textColor=BLANCO, alignment=TA_RIGHT),
        "h1": ParagraphStyle("h1", parent=base, fontSize=17, leading=21,
                             fontName=FUENTE_BOLD, textColor=NAVY,
                             spaceBefore=2, spaceAfter=2),
        "h2": ParagraphStyle("h2", parent=base, fontSize=12.5, leading=16,
                             fontName=FUENTE_BOLD, textColor=NAVY,
                             spaceBefore=10, spaceAfter=2),
        "h3": ParagraphStyle("h3", parent=base, fontSize=10, leading=13,
                             fontName=FUENTE_BOLD, textColor=NAVY_CLARO,
                             spaceBefore=9, spaceAfter=4),
        "kicker": ParagraphStyle("kicker", parent=base, fontSize=8, leading=11,
                                 fontName=FUENTE_BOLD, textColor=TURQUESA),
        "nota": ParagraphStyle("nota", parent=base, fontSize=8, leading=11,
                               textColor=GRIS),
        "nota_chica": ParagraphStyle("nota_chica", parent=base, fontSize=7.2,
                                     leading=9.4, textColor=GRIS),
        "alerta": ParagraphStyle("alerta", parent=base, fontSize=8.3, leading=11.4,
                                 leftIndent=10, bulletIndent=0, spaceAfter=3),
        "portada_titulo": ParagraphStyle("portada_titulo", parent=base, fontSize=25,
                                         leading=30, fontName=FUENTE_BOLD,
                                         textColor=BLANCO),
        "portada_empresa": ParagraphStyle("portada_empresa", parent=base, fontSize=13,
                                          leading=17, fontName=FUENTE_BOLD,
                                          textColor=CIAN_CLARO),
        "portada_kicker": ParagraphStyle("portada_kicker", parent=base, fontSize=8,
                                         leading=11, fontName=FUENTE_BOLD,
                                         textColor=colors.HexColor("#B9C6DF")),
        "insight_titulo": ParagraphStyle("insight_titulo", parent=base, fontSize=10,
                                         leading=13, fontName=FUENTE_BOLD, textColor=NAVY),
        "insight_valor": ParagraphStyle("insight_valor", parent=base, fontSize=13,
                                        leading=16, fontName=FUENTE_BOLD,
                                        textColor=NAVY, alignment=TA_RIGHT),
        "insight_unidad": ParagraphStyle("insight_unidad", parent=base, fontSize=7.2,
                                         leading=9, textColor=GRIS, alignment=TA_RIGHT),
        "insight_num": ParagraphStyle("insight_num", parent=base, fontSize=10, leading=13,
                                      fontName=FUENTE_BOLD, textColor=TURQUESA),
        "portada_sub": ParagraphStyle("portada_sub", parent=base, fontSize=11,
                                      leading=15, textColor=colors.HexColor("#D7DBE6")),
        "portada_periodo": ParagraphStyle("portada_periodo", parent=base, fontSize=16,
                                          leading=20, fontName=FUENTE_BOLD,
                                          textColor=BLANCO),
    }


def _texto(valor: Any, estilo: ParagraphStyle) -> Paragraph:
    return Paragraph(escape("" if valor is None else str(valor)), estilo)


def _num(valor: Optional[str], estilo: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(valor if valor else "—"), estilo)


def _color_variacion(valor: Optional[float],
                     favorable: Optional[bool] = None) -> colors.Color:
    """Semáforo de la variación: verde, rojo o amarillo."""
    if valor is None or abs(valor) < UMBRAL_VAR_AMARILLO:
        return AMARILLO
    if favorable is not None:
        return VERDE if favorable else ROJO
    return VERDE if valor > 0 else ROJO


def _num_variacion(valor: Optional[float], estilo: ParagraphStyle,
                   favorable: Optional[bool] = None) -> Paragraph:
    texto = fmt_variacion(valor)
    color = _color_variacion(valor, favorable)
    return Paragraph(
        f'<font color="{_hex(color)}"><b>{escape(texto)}</b></font>',
        estilo,
    )


def _tabla_estilo(anchos: List[float], fila_total: Optional[int] = None) -> TableStyle:
    comandos = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.3, GRIS_CLARO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [BLANCO, GRIS_FONDO]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    if fila_total is not None:
        comandos.extend([
            ("BACKGROUND", (0, fila_total), (-1, fila_total), TURQUESA_CLARO),
            ("LINEABOVE", (0, fila_total), (-1, fila_total), 0.8, TURQUESA),
        ])
    return TableStyle(comandos)


# ---------------------------------------------------------------------------
# Piezas del informe
# ---------------------------------------------------------------------------

def _hex(color: colors.Color) -> str:
    """Color de reportlab a '#rrggbb' para usar en <font color=...>."""
    return "#%02X%02X%02X" % (
        int(round(color.red * 255)),
        int(round(color.green * 255)),
        int(round(color.blue * 255)),
    )


def _evaluacion(kpi: Dict[str, Any]) -> Tuple[str, colors.Color]:
    delta = kpi.get("delta_pct")
    if delta is None or abs(delta) < UMBRAL_NEUTRO:
        return "Neutro", AMARILLO
    if kpi.get("favorable") is True:
        return "Favorable", VERDE
    return "Desfavorable", ROJO


def _titulo_kpi(kpi: Dict[str, Any]) -> str:
    nombre = kpi["titulo"]
    if kpi.get("valor_pct") is not None:
        nombre += f"  ·  {fmt_pct_fraccion(kpi['valor_pct'])}"
    elif kpi.get("unidad") == "PCT" and kpi.get("valor_ratio") is not None:
        nombre += f"  ·  {fmt_ratio(kpi['valor_ratio'])}"
    return escape(nombre)


def tabla_kpis(comparacion: Dict[str, Any], estilos: Dict[str, ParagraphStyle]) -> Table:
    filas: List[List[Any]] = [[
        _texto("Indicador", estilos["cabecera"]),
        _texto("Actual", estilos["cabecera_der"]),
        _texto("Comparativo", estilos["cabecera_der"]),
        _texto("Variación", estilos["cabecera_der"]),
        _texto("Var. %", estilos["cabecera_der"]),
        _texto("Evaluación", estilos["cabecera"]),
    ]]
    for kpi in comparacion["kpis"]:
        etiqueta, color = _evaluacion(kpi)
        filas.append([
            Paragraph(_titulo_kpi(kpi), estilos["celda"]),
            Paragraph(escape(
                fmt_pct_numero(kpi["valor"]) if kpi["unidad"] == "PCT"
                else (fmt_ratio(kpi["valor"]) if kpi["unidad"] == "RATIO"
                      else (fmt_dias(kpi["valor"]) if kpi["unidad"] == "DIAS"
                            else fmt_clp(kpi["valor"])))
            ), estilos["celda_der"]),
            Paragraph(escape(
                fmt_pct_numero(kpi["comparativo"]) if kpi["unidad"] == "PCT"
                else (fmt_ratio(kpi["comparativo"]) if kpi["unidad"] == "RATIO"
                      else (fmt_dias(kpi["comparativo"]) if kpi["unidad"] == "DIAS"
                            else fmt_clp(kpi["comparativo"])))
            ), estilos["celda_der"]),
            Paragraph(escape(
                fmt_puntos(kpi.get("delta_pp", kpi.get("delta")))
                if kpi["unidad"] == "PCT"
                else (fmt_dias_signo(kpi.get("delta"))
                      if kpi["unidad"] == "DIAS"
                      else fmt_clp_signo(kpi.get("delta")))
            ), estilos["celda_der"]),
            _num_variacion(kpi.get("delta_pct"), estilos["celda_der"],
                           kpi.get("favorable")),
            Paragraph(
                f'<font color="{_hex(color)}">{escape(etiqueta)}</font>',
                estilos["celda"],
            ),
        ])

    tabla = Table(filas, colWidths=[56 * mm, 30 * mm, 30 * mm, 26 * mm, 18 * mm, 20 * mm],
                  repeatRows=1)
    tabla.setStyle(_tabla_estilo([0]))
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("GRID", (0, 0), (-1, -1), 0.3, GRIS_CLARO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [BLANCO, GRIS_FONDO]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    return tabla


def tabla_top_desviaciones(comparacion: Dict[str, Any],
                           estilos: Dict[str, ParagraphStyle]) -> Table:
    etiqueta_comp = comparacion["periodo_comparativo_etiqueta"] or "Comparativo"
    filas: List[List[Any]] = [[
        _texto("Cuenta", estilos["cabecera"]),
        Paragraph(escape(etiqueta_comp), estilos["cabecera_der"]),
        _texto("Actual", estilos["cabecera_der"]),
        _texto("Desviación", estilos["cabecera_der"]),
        _texto("Var. %", estilos["cabecera_der"]),
    ]]
    for linea in comparacion["top_desviaciones"]:
        filas.append([
            _texto(linea["cuenta"], estilos["celda"]),
            _num(fmt_clp(linea["comparativo"]), estilos["celda_der"]),
            _num(fmt_clp(linea["actual"]), estilos["celda_der"]),
            _num(fmt_clp_signo(linea["diferencia"]), estilos["celda_der"]),
            _num_variacion(linea["variacion_pct"], estilos["celda_der"],
                           linea.get("favorable")),
        ])
    tabla = Table(filas, colWidths=[57 * mm, 36 * mm, 36 * mm, 30 * mm, 21 * mm],
                  repeatRows=1)
    tabla.setStyle(_tabla_estilo([0]))
    return tabla


def _flujo_alertas(comparacion: Dict[str, Any],
                   estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    colores_nivel = {"critico": ROJO, "advertencia": AMBAR, "ok": VERDE}
    elementos: List[Any] = []
    for alerta in comparacion.get("alertas") or []:
        color = colores_nivel.get(alerta["nivel"], GRIS)
        texto = (
            f'<font color="{_hex(color)}"><b>■</b></font> '
            f'<b>{escape(alerta["tipo"])}</b> — {escape(alerta["mensaje"])}'
        )
        elementos.append(Paragraph(texto, estilos["alerta"]))
    return elementos


def tabla_detalle_estado(filas: List[Dict[str, Any]],
                         etiqueta_actual: str,
                         etiqueta_comparativo: str,
                         estilos: Dict[str, ParagraphStyle],
                         neutro: bool = False) -> Table:
    """`neutro=True` (Balance): variación sin semáforo, porque en el balance un
    aumento no es bueno ni malo por sí mismo (más inventario o más CxC consume
    caja). En EERR y Flujo el signo ya incorpora la naturaleza de la cuenta."""
    encabezado: List[Any] = [
        _texto("Código", estilos["cabecera"]),
        _texto("Cuenta", estilos["cabecera"]),
        Paragraph(escape(etiqueta_actual), estilos["cabecera_der"]),
        Paragraph(escape(etiqueta_comparativo), estilos["cabecera_der"]),
        _texto("Var. %", estilos["cabecera_der"]),
    ]
    datos: List[List[Any]] = [encabezado]
    for fila in filas:
        estilo = estilos["celda_bold"] if fila.get("es_total") else estilos["celda"]
        estilo_der = estilos["celda_der"]
        es_porcentaje = fila.get("unidad") == "%"
        actual = fmt_pct_fraccion(fila["actual"]) if es_porcentaje else fmt_clp(fila["actual"])
        comparativo = (fmt_pct_fraccion(fila["comparativo"])
                       if es_porcentaje else fmt_clp(fila["comparativo"]))
        datos.append([
            _texto(fila["codigo"], estilos["celda"]),
            Paragraph(escape(fila["cuenta"]), estilo),
            _num(actual, estilo_der),
            _num(comparativo, estilo_der),
            (_num(fmt_variacion(fila.get("delta_pct")), estilo_der) if neutro
             else _num_variacion(fila.get("delta_pct"), estilo_der)),
        ])

    tabla = Table(datos, colWidths=[15 * mm, 73 * mm, 32 * mm, 32 * mm, 28 * mm],
                  repeatRows=1)
    estilo_tabla = _tabla_estilo([0])
    for indice, fila in enumerate(filas, start=1):
        if fila.get("es_total"):
            estilo_tabla.add("FONTNAME", (0, indice), (-1, indice), FUENTE_BOLD)
            estilo_tabla.add("BACKGROUND", (0, indice), (-1, indice), TURQUESA_CLARO)
    tabla.setStyle(estilo_tabla)
    return tabla


# ---------------------------------------------------------------------------
# Secciones
# ---------------------------------------------------------------------------

def _portada(datos: Dict[str, Any], vista: Dict[str, Any],
             estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    meta = datos["meta"]
    empresa = meta.get("empresa") or "Empresa"
    periodo = vista["periodo"]
    generado = datetime.now().astimezone().strftime("%d-%m-%Y %H:%M")
    archivos = meta.get("archivos_procesados", {}).get("total", 0)

    bloque = Table(
        [[[
            Paragraph(escape(empresa), estilos["portada_empresa"]),
            Spacer(1, 10),
            Paragraph("INFORME FINANCIERO DE GESTIÓN", estilos["portada_kicker"]),
            Spacer(1, 6),
            Paragraph("Resultados y análisis para el Directorio", estilos["portada_titulo"]),
            Spacer(1, 12),
            Paragraph(escape(etiqueta_larga(periodo)), estilos["portada_periodo"]),
            Spacer(1, 2),
            Paragraph("Cifras expresadas en pesos chilenos (CLP)", estilos["portada_sub"]),
        ]]],
        colWidths=[180 * mm],
    )
    bloque.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LEFTPADDING", (0, 0), (-1, -1), 18),
        ("RIGHTPADDING", (0, 0), (-1, -1), 18),
        ("TOPPADDING", (0, 0), (-1, -1), 22),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 22),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 0), (-1, -1), 3, CIAN),
    ]))

    ficha = Table([
        [
            _texto("Preparado para", estilos["nota_chica"]),
            _texto("Directorio", estilos["celda_bold"]),
            _texto("Moneda", estilos["nota_chica"]),
            _texto("CLP", estilos["celda_bold"]),
        ],
        [
            _texto("Período analizado", estilos["nota_chica"]),
            _texto(etiqueta_larga(periodo), estilos["celda_bold"]),
            _texto("Fecha de emisión", estilos["nota_chica"]),
            _texto(generado, estilos["celda_bold"]),
        ],
        [
            _texto("Fuente", estilos["nota_chica"]),
            _texto(f"{archivos} archivos EEFF (Real y Presupuesto)", estilos["celda_bold"]),
            _texto("Clasificación", estilos["nota_chica"]),
            _texto("Demostración — datos sintéticos", estilos["celda_bold"]),
        ],
    ], colWidths=[28 * mm, 62 * mm, 30 * mm, 60 * mm])
    ficha.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
    ]))

    contenido = [
        Paragraph("Contenido", estilos["h3"]),
        Paragraph("1. Resumen ejecutivo, insights y recomendaciones", estilos["cuerpo"]),
        Paragraph("2. Real vs Presupuesto", estilos["cuerpo"]),
        Paragraph("3. Mes actual vs mes anterior", estilos["cuerpo"]),
        Paragraph("4. Mes actual vs mismo mes del año anterior", estilos["cuerpo"]),
        Paragraph("5. Anexo: cuentas completas de EERR, Balance y Flujo de Caja", estilos["cuerpo"]),
    ]

    comparacion = vista["comparaciones"].get("real_vs_presupuesto") or {}
    nombres = {
        "ventas": "Ventas",
        "margen_contribucion": "Margen de contribución",
        "ebitda": "EBITDA",
        "ebit": "EBIT",
        "caja": "Caja y bancos",
        "flujo_libre_caja": "Flujo libre de caja",
        "cce": "Ciclo de conversión de efectivo",
    }
    hallazgos: List[Any] = []
    for kpi in (comparacion.get("kpis") or []):
        if kpi.get("delta_pct") is None:
            continue
        nombre = nombres.get(kpi["id"], kpi["titulo"])
        variacion = fmt_variacion(kpi["delta_pct"])
        color = _color_variacion(kpi["delta_pct"], kpi.get("favorable"))
        hallazgos.append(Paragraph(
            f'<b>{escape(nombre)}</b>: '
            f'<font color="{_hex(color)}"><b>{escape(variacion)}</b></font>'
            f' vs presupuesto',
            estilos["alerta"],
        ))

    return [
        Spacer(1, 26),
        bloque,
        Spacer(1, 20),
        ficha,
        Spacer(1, 18),
        Paragraph("Hallazgos del período", estilos["h3"]),
        *hallazgos,
        Spacer(1, 14),
        KeepTogether(contenido),
    ]


def tabla_kpis_ejecutiva(vista: Dict[str, Any],
                         estilos: Dict[str, ParagraphStyle]) -> Table:
    """Matriz ejecutiva: KPI actual y variación contra los tres comparativos."""
    orden = ("real_vs_presupuesto", "mes_actual_vs_anterior",
             "mes_actual_vs_ano_anterior")
    comparaciones = [vista["comparaciones"].get(clave) for clave in orden]
    if not any(c and c.get("disponible") for c in comparaciones):
        return Table([[""]], colWidths=[180 * mm])

    filas: List[List[Any]] = [[
        _texto("Indicador", estilos["cabecera"]),
        _texto("Actual", estilos["cabecera_der"]),
        _texto("vs Presupuesto", estilos["cabecera_der"]),
        _texto("vs Mes anterior", estilos["cabecera_der"]),
        _texto("vs Año anterior", estilos["cabecera_der"]),
    ]]
    base = next(c for c in comparaciones if c and c.get("disponible"))
    kpis_base = base["kpis"]
    for kpi_base in kpis_base:
        fila: List[Any] = [
            Paragraph(_titulo_kpi(kpi_base), estilos["celda"]),
            Paragraph(escape(valor_kpi(kpi_base)), estilos["celda_der"]),
        ]
        for comparacion in comparaciones:
            if not comparacion or not comparacion.get("disponible"):
                fila.append(_num("—", estilos["celda_der"]))
                continue
            kpi = next((k for k in comparacion["kpis"] if k["id"] == kpi_base["id"]),
                       None)
            if kpi is None or kpi.get("delta_pct") is None:
                fila.append(_num("—", estilos["celda_der"]))
                continue
            if abs(kpi["delta_pct"]) < UMBRAL_NEUTRO:
                color = AMARILLO
            elif kpi.get("favorable") is True:
                color = VERDE
            else:
                color = ROJO
            fila.append(Paragraph(
                f'<font color="{_hex(color)}">'
                f'{escape(fmt_variacion(kpi["delta_pct"]))}</font>',
                estilos["celda_der"],
            ))
        filas.append(fila)

    tabla = Table(filas, colWidths=[54 * mm, 30 * mm, 32 * mm, 32 * mm, 32 * mm],
                  repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.3, GRIS_CLARO),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [BLANCO, GRIS_FONDO]),
        ("TOPPADDING", (0, 0), (-1, -1), 3.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tabla


def _resumen_ejecutivo(datos: Dict[str, Any], vista: Dict[str, Any],
                       estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    meta = datos["meta"]
    comparacion = vista["comparaciones"]["real_vs_presupuesto"]
    elementos: List[Any] = [
        Paragraph("Resumen ejecutivo", estilos["h1"]),
        Paragraph(
            f"Desempeño de {etiqueta_larga(vista['periodo'])} contra el "
            f"presupuesto aprobado, con alertas de liquidez y de gestión.",
            estilos["nota"],
        ),
        Spacer(1, 8),
        Paragraph("Indicadores clave — variación por comparación", estilos["h3"]),
        tabla_kpis_ejecutiva(vista, estilos),
    ]
    alertas = _flujo_alertas(comparacion, estilos)
    if alertas:
        elementos.append(KeepTogether(
            [Paragraph("Alertas y observaciones", estilos["h3"])] + alertas
        ))
    return elementos


def _fmt_millones(valor: Optional[float]) -> str:
    """Etiqueta corta sobre cada barra, en millones de CLP: '377'."""
    if not valor:
        return ""
    return f"{valor / 1_000_000:,.0f}".replace(",", ".")


def _grafico_ventas(datos: Dict[str, Any], comparacion: Dict[str, Any],
                    estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    """Barras mensuales de ventas del año del período, real vs comparativo."""
    filas, nombre = filas_grafico_ventas(
        datos, comparacion["periodo_actual"], comparacion["tendencia"]
    )
    if not filas:
        return []

    valores = [
        valor for fila in filas
        for valor in (fila["actual"], fila["comparativo"]) if valor
    ]
    margenes = [fila.get("margen") for fila in filas if fila.get("margen")]
    maximo = max(valores + margenes) if (valores or margenes) else 1.0

    ancho = 180 * mm
    alto = 138
    izquierda = 34
    derecha = 4
    base = 20
    area = alto - base - 18
    paso = (ancho - izquierda - derecha) / len(filas)
    ancho_barra = min(12, paso * 0.3)

    dibujo = Drawing(ancho, alto)
    dibujo.add(Line(izquierda, base, ancho - derecha, base, strokeColor=GRIS_CLARO))

    for indice, fila in enumerate(filas):
        centro = izquierda + paso * (indice + 0.5)
        if fila["seleccionado"]:
            dibujo.add(Rect(centro - paso * 0.46, base - 6, paso * 0.92, area + 10,
                            fillColor=colors.Color(0.078, 0.690, 0.816, alpha=0.10),
                            strokeColor=None))
        if fila["actual"]:
            alto_actual = area * fila["actual"] / maximo
            dibujo.add(Rect(centro - ancho_barra - 1, base, ancho_barra,
                            alto_actual, fillColor=CIAN, strokeColor=None))
            dibujo.add(String(centro - ancho_barra / 2 - 1, base + alto_actual + 2,
                              _fmt_millones(fila["actual"]), fontSize=5.2, fontName=FUENTE,
                              fillColor=TURQUESA, textAnchor="middle"))
        if fila["comparativo"]:
            alto_comp = area * fila["comparativo"] / maximo
            dibujo.add(Rect(centro + 1, base, ancho_barra, alto_comp,
                            fillColor=PURPURA,
                            strokeColor=None))
            dibujo.add(String(centro + ancho_barra / 2 + 1, base + alto_comp + 2,
                              _fmt_millones(fila["comparativo"]), fontSize=5.2, fontName=FUENTE,
                              fillColor=PURPURA, textAnchor="middle"))
        dibujo.add(String(centro, base - 12, fila["etiqueta"],
                          fontSize=7, fontName=FUENTE, fillColor=GRIS, textAnchor="middle"))

    margenes_puntos: List[Tuple[float, float, float]] = []
    for indice, fila in enumerate(filas):
        margen = fila.get("margen")
        if margen is None:
            continue
        centro = izquierda + paso * (indice + 0.5)
        margenes_puntos.append((centro, base + area * margen / maximo, margen))
    if len(margenes_puntos) >= 2:
        dibujo.add(PolyLine(
            [coordenada for centro, y, _ in margenes_puntos
             for coordenada in (centro, y)],
            strokeColor=MARGEN, strokeWidth=1.6,
        ))
    for centro, y, margen in margenes_puntos:
        dibujo.add(Circle(centro, y, 1.7, fillColor=MARGEN,
                          strokeColor=BLANCO, strokeWidth=0.4))
        dibujo.add(Rect(centro - 4.6, y + 3.2, 9.2, 6.6,
                        fillColor=BLANCO, strokeColor=None))
        dibujo.add(String(centro, y + 4.8, _fmt_millones(margen),
                          fontSize=5.2, fontName=FUENTE, fillColor=MARGEN, textAnchor="middle"))

    titulo = Paragraph(
        f"Ventas {comparacion['periodo_actual'][:4]} · Real vs {escape(nombre)}",
        estilos["h3"],
    )
    leyenda = Paragraph(
        f'<font color="{_hex(CIAN)}">■</font> Real&nbsp;&nbsp;&nbsp;'
        f'<font color="{_hex(PURPURA)}">■</font> {escape(nombre)}'
        f'&nbsp;&nbsp;&nbsp;<font color="{_hex(MARGEN)}">■</font> Margen contribución real'
        f'&nbsp;&nbsp;&nbsp;<font size="6" color="{_hex(GRIS)}">montos en millones de CLP</font>',
        estilos["nota"],
    )
    return [KeepTogether([titulo, leyenda, dibujo])]


def _grafico_puente(puente: List[Dict[str, Any]], alto: float = 150) -> Drawing:
    """Cascada: del EBITDA de referencia al EBITDA real."""
    ancho, base = 180 * mm, 30
    pasos, acumulado = [], 0.0
    for paso in puente:
        desde, hasta = (0.0, paso["v"]) if paso["total"] else (acumulado, acumulado + paso["v"])
        pasos.append((paso, desde, hasta))
        acumulado = hasta
    maximo = max(max(d, h) for _, d, h in pasos)
    minimo = min(0.0, min(min(d, h) for _, d, h in pasos))
    escala = (alto - base - 18) / ((maximo - minimo) or 1.0)
    paso_x = ancho / len(pasos)
    barra = 40

    def y(valor: float) -> float:
        return base + (valor - minimo) * escala

    dibujo = Drawing(ancho, alto)
    dibujo.add(Line(0, y(0), ancho, y(0), strokeColor=GRIS_CLARO))
    for indice, (paso, desde, hasta) in enumerate(pasos):
        x = paso_x * indice + (paso_x - barra) / 2
        color = CIAN if paso["total"] else (MARGEN if hasta >= desde else PURPURA)
        dibujo.add(Rect(x, min(y(desde), y(hasta)), barra, max(1.2, abs(y(hasta) - y(desde))),
                        fillColor=color, strokeColor=None))
        if indice < len(pasos) - 1:
            dibujo.add(Line(x + barra, y(hasta), x + paso_x, y(hasta),
                            strokeColor=GRIS, strokeWidth=0.4))
        millones = (hasta if paso["total"] else hasta - desde) / 1e6
        texto = miles(abs(millones), 1)
        signo = "" if paso["total"] or texto == "0,0" else ("+" if millones > 0 else "\u2212")
        dibujo.add(String(x + barra / 2, max(y(desde), y(hasta)) + 4, signo + texto,
                          fontSize=7.5, fontName=FUENTE_BOLD, fillColor=NEGRO, textAnchor="middle"))
        dibujo.add(String(x + barra / 2, 12, paso["n"], fontSize=7, fontName=FUENTE,
                          fillColor=GRIS, textAnchor="middle"))
    return dibujo


def _insights(analisis: Dict[str, Any], estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    """Conclusiones con su impacto y recomendación, y el puente de EBITDA."""
    meses = analisis["meses"]
    ventana = (etiqueta_corta(meses[-1]) if len(meses) == 1
               else f"{etiqueta_corta(meses[0])} a {etiqueta_corta(meses[-1])}")
    contra = f" contra {analisis['referencia']}" if analisis["referencia"] else ""
    titulo = [
        Paragraph("Insights y recomendaciones", estilos["h2"]),
        Paragraph(f"Período {ventana}{contra}. Ordenados por su impacto en 12 meses. "
                  "Los impactos son estimaciones antes de impuesto y no se deben sumar.",
                  estilos["nota"]),
        Spacer(1, 6),
    ]
    if not analisis["insights"]:
        return titulo + [Paragraph("Ninguna regla superó su umbral en este período.",
                                   estilos["cuerpo"])]
    elementos: List[Any] = []
    for numero, item in enumerate(analisis["insights"], start=1):
        tarjeta = Table([[
            Paragraph(str(numero), estilos["insight_num"]),
            [Paragraph(escape(item["titulo"]), estilos["insight_titulo"]),
             Spacer(1, 2),
             Paragraph(item["evidencia"], estilos["cuerpo"]),
             Spacer(1, 3),
             Paragraph(f"<b>Recomendación:</b> {escape(item['recomendacion'])}", estilos["cuerpo"])],
            [Paragraph(escape(item["valor"]), estilos["insight_valor"]),
             Paragraph(escape(item["unidad"]), estilos["insight_unidad"])],
        ]], colWidths=[8 * mm, 134 * mm, 38 * mm])
        tarjeta.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("BACKGROUND", (0, 0), (-1, -1), GRIS_FONDO),
            ("LINEBEFORE", (0, 0), (0, -1), 2.4, CIAN),
            ("TOPPADDING", (0, 0), (-1, -1), 7),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ("LEFTPADDING", (0, 0), (-1, -1), 7),
            ("RIGHTPADDING", (0, 0), (-1, -1), 7),
        ]))
        bloque: List[Any] = [tarjeta, Spacer(1, 6)]
        elementos.append(KeepTogether(titulo + bloque if numero == 1 else bloque))
    if analisis["puente"]:
        referencia = analisis["referencia"]
        elementos.append(KeepTogether([
            Paragraph(f"Por qué el EBITDA difiere de{'l' + referencia[2:] if referencia.startswith('el ') else ' ' + referencia}",
                      estilos["h3"]),
            Paragraph(f"Acumulado {ventana}, en millones de pesos.", estilos["nota"]),
            # Con 3 o más insights se achica para que quepa en la misma página.
            _grafico_puente(analisis["puente"], 150 if len(analisis["insights"]) < 3 else 112),
        ]))
    return elementos


def _seccion_comparacion(numero: int, comparacion: Dict[str, Any],
                         datos: Dict[str, Any],
                         estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    periodo_actual = etiqueta_corta(comparacion["periodo_actual"])
    periodo_comp = etiqueta_corta(comparacion["periodo_comparativo"])
    actual = f"Real {periodo_actual}"
    comparativo = comparacion["periodo_comparativo_etiqueta"] or f"Real {periodo_comp}"

    cabecera = [
        Paragraph(f"{numero}. {comparacion['titulo']}", estilos["h2"]),
        Paragraph(f"{actual} contra {comparativo}", estilos["nota"]),
        Spacer(1, 6),
        Paragraph("Indicadores clave", estilos["h3"]),
        tabla_kpis(comparacion, estilos),
    ]
    desviaciones = [
        Paragraph("Top 5 partidas con mayor desviación", estilos["h3"]),
        tabla_top_desviaciones(comparacion, estilos),
        Paragraph(
            "Color: verde = favorable para el negocio · rojo = desfavorable · "
            "amarillo = variación menor a 1%.",
            estilos["nota"],
        ),
    ]
    elementos: List[Any] = [KeepTogether(cabecera)]
    elementos.extend(_grafico_ventas(datos, comparacion, estilos))
    elementos.append(KeepTogether(desviaciones))

    alertas = _flujo_alertas(comparacion, estilos)
    if alertas:
        elementos.append(KeepTogether(
            [Paragraph("Alertas y observaciones", estilos["h3"])] + alertas
        ))
    return elementos


def _anexo(datos: Dict[str, Any], vista: Dict[str, Any],
           estilos: Dict[str, ParagraphStyle]) -> List[Any]:
    comparacion = vista["comparaciones"].get("real_vs_presupuesto") or {}
    catalogo = datos.get("catalogo_cuentas") or {}
    detalle = comparacion.get("detalle") or {}
    if not catalogo or not detalle:
        return [Paragraph("Anexo", estilos["h2"]),
                Paragraph("Sin detalle de cuentas disponible.", estilos["cuerpo"])]

    actual = f"Real {etiqueta_corta(vista['periodo'])}"
    comparativo = comparacion.get("periodo_comparativo_etiqueta") or "Comparativo"

    elementos: List[Any] = [
        Paragraph("5. Anexo — Estados financieros completos", estilos["h2"]),
        Paragraph(
            f"Detalle de todas las cuentas de {actual}, con su comparación contra "
            f"{comparativo}. Los totales, subtotales e indicadores se destacan en color. "
            f"Color de la variación: verde = positiva · rojo = negativa · amarillo = menor a 1%.",
            estilos["nota"],
        ),
        Spacer(1, 6),
    ]
    titulos = {
        "EERR": "Estado de Resultados (EERR)",
        "Balance": "Balance General",
        "Flujo de Caja": "Flujo de Caja",
    }
    for estado, titulo in titulos.items():
        cuentas = catalogo.get(estado) or []
        valores = detalle.get(estado) or []
        filas: List[Dict[str, Any]] = []
        for cuenta, trio in zip(cuentas, valores):
            filas.append({
                "codigo": cuenta["codigo"],
                "cuenta": cuenta["cuenta"],
                "unidad": cuenta.get("unidad", ""),
                "es_total": cuenta.get("es_total", False),
                "actual": trio[0] if len(trio) > 0 else None,
                "comparativo": trio[1] if len(trio) > 1 else None,
                "delta_pct": trio[2] if len(trio) > 2 else None,
            })
        if not filas:
            continue
        elementos.append(Paragraph(f"{titulo} — {len(filas)} cuentas", estilos["h3"]))
        elementos.append(tabla_detalle_estado(filas, actual, comparativo, estilos,
                                              neutro=estado == "Balance"))
    return elementos


# ---------------------------------------------------------------------------
# Cabecera, pie y numeración
# ---------------------------------------------------------------------------

_PIE_DATOS: Dict[str, str] = {"empresa": "", "periodo": ""}


def _cabecera(canvas_obj: canvas.Canvas, doc: BaseDocTemplate) -> None:
    if canvas_obj.getPageNumber() == 1:
        return
    ancho, alto = A4
    canvas_obj.saveState()
    canvas_obj.setFont(FUENTE_BOLD, 8)
    canvas_obj.setFillColor(NAVY)
    canvas_obj.drawString(15 * mm, alto - 14 * mm, _PIE_DATOS["empresa"][:70])
    canvas_obj.setFont(FUENTE, 8)
    canvas_obj.setFillColor(GRIS)
    canvas_obj.drawRightString(ancho - 15 * mm, alto - 14 * mm,
                              f"Informe Financiero · {_PIE_DATOS['periodo']}")
    canvas_obj.setStrokeColor(GRIS_CLARO)
    canvas_obj.setLineWidth(0.6)
    canvas_obj.line(15 * mm, alto - 16.5 * mm, ancho - 15 * mm, alto - 16.5 * mm)
    canvas_obj.restoreState()


class LienzoNumerado(canvas.Canvas):
    """Canvas que numera 'Página X de Y' al final de la compilación."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        canvas.Canvas.__init__(self, *args, **kwargs)
        self._paginas: List[Dict[str, Any]] = []

    def showPage(self) -> None:  # noqa: N802 (API de reportlab)
        self._paginas.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total = len(self._paginas)
        for estado in self._paginas:
            self.__dict__.update(estado)
            self._pie(total)
            canvas.Canvas.showPage(self)
        canvas.Canvas.save(self)

    def _pie(self, total: int) -> None:
        if self.getPageNumber() == 1:
            return
        ancho, _ = A4
        self.saveState()
        self.setStrokeColor(GRIS_CLARO)
        self.setLineWidth(0.6)
        self.line(15 * mm, 12 * mm, ancho - 15 * mm, 12 * mm)
        self.setFont(FUENTE, 7.5)
        self.setFillColor(GRIS)
        self.drawString(15 * mm, 8 * mm, "Empresa ficticia · datos sintéticos · uso demostrativo")
        self.drawRightString(ancho - 15 * mm, 8 * mm,
                             f"Página {self.getPageNumber()} de {total}")
        self.restoreState()


# ---------------------------------------------------------------------------
# Construcción
# ---------------------------------------------------------------------------

def construir_pdf(datos: Dict[str, Any], periodo: Optional[str] = None,
                  analisis: Optional[Dict[str, Any]] = None) -> bytes:
    """Devuelve el PDF del informe ejecutivo de un período como bytes.

    `analisis` es la salida de `insights.analizar()`; sin ella se omite esa sección.
    """
    registrar_fuentes()
    estilos = _estilos()

    meta = datos["meta"]
    periodo = periodo or meta["periodo_actual"]
    vistas = datos.get("periodos") or {}
    if periodo not in vistas:
        raise ValueError(f"No hay datos para el período {periodo}.")

    vista = vistas[periodo]
    _PIE_DATOS["empresa"] = str(meta.get("empresa") or "")
    _PIE_DATOS["periodo"] = etiqueta_corta(periodo)

    story: List[Any] = []
    story.extend(_portada(datos, vista, estilos))
    story.append(PageBreak())
    story.extend(_resumen_ejecutivo(datos, vista, estilos))
    if analisis:
        story.extend(_insights(analisis, estilos))
        story.append(PageBreak())

    orden = ("real_vs_presupuesto", "mes_actual_vs_anterior",
             "mes_actual_vs_ano_anterior")
    for numero, clave in enumerate(orden, start=2):
        comparacion = vista["comparaciones"].get(clave)
        if not comparacion or not comparacion.get("disponible"):
            continue
        story.append(Spacer(1, 10))
        story.extend(_seccion_comparacion(numero, comparacion, datos, estilos))

    story.append(PageBreak())
    story.extend(_anexo(datos, vista, estilos))

    buffer = BytesIO()
    documento = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=22 * mm,
        bottomMargin=18 * mm,
        title=(
            "Informe Financiero para el Directorio · "
            f"{etiqueta_larga(periodo)}"
        ),
        author=meta.get("empresa") or "Comercial Andina del Pacífico SpA",
        subject="Informe ejecutivo de resultados y análisis financiero",
        creator="generar_pdf.py",
    )
    documento.build(
        story,
        onFirstPage=_cabecera,
        onLaterPages=_cabecera,
        canvasmaker=LienzoNumerado,
    )
    return buffer.getvalue()


def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera los informes PDF para el Directorio (uno por período)."
    )
    parser.add_argument("--datos", type=Path, default=DATOS_DEFECTO)
    parser.add_argument("--periodo", type=str, default=None,
                        help="Período YYYY-MM (por defecto: todos).")
    parser.add_argument("--carpeta-salida", type=Path, default=None,
                        help="Carpeta de los PDF (por defecto: ./informes).")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = parsear_argumentos(argv)
    datos_ruta = argumentos.datos.expanduser().resolve()
    if not datos_ruta.is_file():
        print(f"[ERROR] No existe el JSON: {datos_ruta}", file=sys.stderr)
        print("        Ejecuta primero: python procesar_datos.py", file=sys.stderr)
        return 1

    import json

    datos = json.loads(datos_ruta.read_text(encoding="utf-8"))
    meta = datos["meta"]

    if argumentos.periodo:
        periodos = [argumentos.periodo]
    else:
        periodos = list(meta.get("periodos_disponibles") or [])

    carpeta = (argumentos.carpeta_salida or (BASE_DIR / "informes")).expanduser().resolve()
    carpeta.mkdir(parents=True, exist_ok=True)

    from generar_html import leer_cuentas
    from insights import analizar

    incrustado = leer_cuentas(datos_ruta.parent, list(meta.get("periodos_disponibles") or []))
    total_paginas = 0
    total_bytes = 0
    for periodo in periodos:
        pdf = construir_pdf(datos, periodo, analizar(incrustado, periodo))
        salida = carpeta / f"informe_directorio_{periodo}.pdf"
        salida.write_bytes(pdf)
        total_paginas += _contar_paginas(pdf)
        total_bytes += len(pdf)

    print("=" * 78)
    print("GENERACIÓN DE INFORMES PDF")
    print("=" * 78)
    print(f"Empresa        : {meta.get('empresa') or 's/d'}")
    print(f"Períodos       : {len(periodos)}")
    print(f"Páginas totales: {total_paginas}")
    print(f"Tamaño total   : {total_bytes / 1024:.1f} KB")
    print(f"Carpeta        : {carpeta}")
    print(f"[OK] {len(periodos)} PDF generados")
    print("=" * 78)
    return 0


def _contar_paginas(pdf: bytes) -> int:
    try:
        from pypdf import PdfReader

        return len(PdfReader(BytesIO(pdf)).pages)
    except Exception:  # pragma: no cover
        return 0


if __name__ == "__main__":
    sys.exit(main())
