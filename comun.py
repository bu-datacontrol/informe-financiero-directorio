#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
comun.py
========
Formato numérico es-CL y utilidades de período compartidas por los
generadores `generar_pdf.py` y `generar_html.py`.
"""

from __future__ import annotations

import re
from typing import Optional

MENOS = "\u2212"
FLECHA_ARRIBA = "\u25B2"
FLECHA_ABAJO = "\u25BC"
UMBRAL_NEUTRO = 0.05  # % bajo el cual una variación se considera neutra
UMBRAL_VAR_AMARILLO = 1.0  # % bajo el cual la variación se pinta en amarillo

MESES_CORTOS = ("ene", "feb", "mar", "abr", "may", "jun",
                "jul", "ago", "sep", "oct", "nov", "dic")
MESES_LARGOS = ("enero", "febrero", "marzo", "abril", "mayo", "junio",
                "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


def miles(valor: float, decimales: int = 0) -> str:
    """1.234.567,89 a partir de un float."""
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def fmt_clp(valor: Optional[float]) -> str:
    if valor is None:
        return "—"
    if valor < 0:
        return MENOS + "$" + miles(abs(valor), 0)
    return "$" + miles(valor, 0)


def fmt_clp_signo(valor: Optional[float]) -> str:
    if valor is None:
        return "—"
    if valor < 0:
        return MENOS + "$" + miles(abs(valor), 0)
    if valor > 0:
        return "+$" + miles(valor, 0)
    return "$0"


def fmt_ratio(valor: Optional[float], decimales: int = 4) -> str:
    if valor is None:
        return "—"
    return miles(valor, decimales) + "x"


def fmt_pct_fraccion(valor: Optional[float], decimales: int = 1) -> str:
    """0.420488 -> '42,0%'."""
    if valor is None:
        return "—"
    return miles(valor * 100, decimales) + "%"


def fmt_pct_numero(valor: Optional[float], decimales: int = 1) -> str:
    """115.09 -> '115,1%'."""
    if valor is None:
        return "—"
    return miles(valor, decimales) + "%"


def fmt_variacion(valor: Optional[float], decimales: int = 1) -> str:
    """-13.0 -> '−13,0%' (con signo tipográfico)."""
    if valor is None:
        return "—"
    if valor < 0:
        return MENOS + miles(abs(valor), decimales) + "%"
    if valor > 0:
        return "+" + miles(valor, decimales) + "%"
    return "0,0%"


def fmt_puntos(valor: Optional[float]) -> str:
    """-0.8 -> '−0,80 pp'."""
    if valor is None:
        return "—"
    if valor < 0:
        return MENOS + miles(abs(valor), 2) + " pp"
    if valor > 0:
        return "+" + miles(valor, 2) + " pp"
    return "0,00 pp"


def fmt_dias(valor: Optional[float], decimales: int = 1) -> str:
    """157.84 -> '157,8 días'."""
    if valor is None:
        return "—"
    return miles(valor, decimales) + " días"


def fmt_dias_signo(valor: Optional[float], decimales: int = 1) -> str:
    """-3.2 -> '−3,2 días'."""
    if valor is None:
        return "—"
    if valor < 0:
        return MENOS + miles(abs(valor), decimales) + " días"
    if valor > 0:
        return "+" + miles(valor, decimales) + " días"
    return "0,0 días"


def etiqueta_corta(periodo: Optional[str]) -> str:
    """'2026-09' -> 'sep-2026'."""
    if not periodo or not re.fullmatch(r"\d{4}-\d{2}", periodo):
        return "s/d"
    anio, mes = (int(parte) for parte in periodo.split("-"))
    return f"{MESES_CORTOS[mes - 1]}-{anio}"


def etiqueta_larga(periodo: Optional[str]) -> str:
    """'2026-09' -> 'septiembre 2026'."""
    if not periodo or not re.fullmatch(r"\d{4}-\d{2}", periodo):
        return "período s/d"
    anio, mes = (int(parte) for parte in periodo.split("-"))
    return f"{MESES_LARGOS[mes - 1]} {anio}"


def clase_favorable(favorable: Optional[bool]) -> str:
    if favorable is True:
        return "positivo"
    if favorable is False:
        return "negativo"
    return "neutral"


def desplazar_periodo(periodo: str, meses: int) -> str:
    """'2026-01' -1 -> '2025-12'."""
    anio, mes = (int(parte) for parte in periodo.split("-"))
    indice = anio * 12 + (mes - 1) + meses
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}"


def series_ventas(datos: dict) -> tuple:
    """Devuelve (real, presupuesto) como dict periodo -> ventas."""
    series = datos.get("series") or {}
    real = {
        item["periodo"]: item.get("ventas")
        for item in series.get("real", [])
        if item.get("periodo")
    }
    presupuesto = {
        item["periodo"]: item.get("ventas")
        for item in series.get("presupuesto", [])
        if item.get("periodo")
    }
    return real, presupuesto


def series_metricas(datos: dict) -> tuple:
    """Devuelve (real, presupuesto) con las métricas completas por período."""
    series = datos.get("series") or {}
    real = {
        item["periodo"]: item
        for item in series.get("real", [])
        if item.get("periodo")
    }
    presupuesto = {
        item["periodo"]: item
        for item in series.get("presupuesto", [])
        if item.get("periodo")
    }
    return real, presupuesto


def filas_grafico_ventas(datos: dict, periodo: str, tendencia: str) -> tuple:
    """Serie mensual de ventas del año del período, con su comparativo.

    Devuelve (filas, nombre_comparativo). Cada fila:
    periodo, mes, etiqueta, actual, comparativo, margen, seleccionado.
    `margen` es el margen de contribución real del mes (CLP).
    """
    real, presupuesto = series_metricas(datos)
    anio = periodo[:4]
    nombre = {
        "presupuesto": "Presupuesto",
        "mes_anterior": "Mes anterior",
        "ano_anterior": "Mismo mes año anterior",
    }.get(tendencia, "Comparativo")

    def ventas(mapa: dict, clave: str) -> Optional[float]:
        return (mapa.get(clave) or {}).get("ventas")

    filas = []
    for clave in sorted(real):
        if clave[:4] != anio:
            continue
        mes = clave[5:7]
        actual = ventas(real, clave)
        if tendencia == "presupuesto":
            comparativo = ventas(presupuesto, clave)
        elif tendencia == "mes_anterior":
            comparativo = ventas(real, desplazar_periodo(clave, -1))
        else:
            comparativo = ventas(real, desplazar_periodo(clave, -12))
        filas.append({
            "periodo": clave,
            "mes": mes,
            "etiqueta": MESES_CORTOS[int(mes) - 1],
            "actual": actual,
            "comparativo": comparativo,
            "margen": (real.get(clave) or {}).get("margen_contribucion"),
            "seleccionado": clave == periodo,
        })
    return filas, nombre


def es_neutro(delta_pct: Optional[float]) -> bool:
    return delta_pct is None or abs(delta_pct) < UMBRAL_NEUTRO


def valor_kpi(kpi: dict) -> str:
    """Formatea el valor de un KPI según su unidad (CLP / PCT / RATIO / DIAS)."""
    unidad = kpi.get("unidad")
    if unidad == "PCT":
        return fmt_pct_numero(kpi.get("valor"))
    if unidad == "RATIO":
        return fmt_ratio(kpi.get("valor"))
    if unidad == "DIAS":
        return fmt_dias(kpi.get("valor"))
    return fmt_clp(kpi.get("valor"))


def comparativo_kpi(kpi: dict) -> str:
    return valor_kpi({**kpi, "valor": kpi.get("comparativo")})


def variacion_kpi(kpi: dict) -> str:
    """Variación absoluta del KPI: $ para CLP, pp para porcentajes."""
    if kpi.get("valor") is None or kpi.get("comparativo") is None:
        return "—"
    if kpi.get("unidad") == "PCT":
        return fmt_puntos(kpi.get("delta_pp", kpi.get("delta")))
    return fmt_clp_signo(kpi.get("delta"))
