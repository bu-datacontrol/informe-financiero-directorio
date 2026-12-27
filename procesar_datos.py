#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
procesar_datos.py
=================
ETL de los estados financieros mensuales (Real y Presupuesto) para el
Dashboard Ejecutivo de Directorio.

Entradas
--------
EEFF/EEFF_REAL_YYYY-MM.csv
EEFF/EEFF_PRESUPUESTO_YYYY-MM.csv
    Formato: 5 lineas de metadatos + 1 linea en blanco + cabecera,
    separador ';' y columnas:
    Estado financiero; Codigo cuenta; Cuenta / indicador; Nivel;
    Tipo de registro; Naturaleza; Grupo; Saldo CLP; Unidad

Salida
------
EEFF/datos_procesados.json
    Un unico JSON con: metadatos, serie historica, validaciones de
    cuadratura, las 3 comparaciones que consume el dashboard
    (Real vs Presupuesto, Mes actual vs Mes anterior,
    Mes actual vs Mismo mes del ano anterior) y, dentro de cada
    comparacion, el resumen por estado financiero y el detalle de
    TODAS las cuentas de EERR, Balance y Flujo de Caja.

Uso
---
    python procesar_datos.py
    python procesar_datos.py --periodo 2026-08
    python procesar_datos.py --eeff "C:\\ruta\\EEFF" --salida "C:\\ruta\\datos.json"

Criterios de negocio
--------------------
Ventas            = 400000 (INGRESOS NETOS)
Marcen contrib.   = 519999 (KPI informado; fallback 400000 + 500000)
EBITDA            = 539999 (KPI informado)
Caja y bancos     = 111000
CxC               = 113100 + 113200 + 113900
Inventario        = 114100 + 114200 + 114300 + 114900
CxP               = 211000 + 212000
NOF               = (CxC + Inventario - CxP) / Ventas
Flujo libre caja  = 619999 + 629999
CCE               = DIO + DSO - DPO (días; factor 30 = mes comercial, no 365)
    DIO = (Inventario promedio / |500000|) * 30
    DSO = (CxC promedio / Ventas netas) * 30   (no hay desglose de ventas a crédito)
    DPO = (CxP promedio / |500000|) * 30
    Promedios = (mes anterior + mes actual) / 2; en el primer mes, saldo actual.

Notas de robustez
-----------------
* Los codigos de cuenta se repiten entre estados financieros (p. ej.
  411000 existe en EERR y en Balance), por lo que la clave interna es
  (Estado financiero, Codigo cuenta).
* EEFF_REAL_2025-08.csv trae ';;;;;;;;' en la linea 6 (no esta vacia);
  el lector lo detecta y reintenta con skiprows=6.
* Los montos se guardan como float; los ratios y porcentajes como
  fraccion (0.42 = 42 %).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd

# ---------------------------------------------------------------------------
# Configuracion
# ---------------------------------------------------------------------------

VERSION = "3.1.0"
DIAS_MES = 30  # factor mensual de rotación (mes comercial), no 365

BASE_DIR = Path(__file__).resolve().parent
CARPETA_EEFF_DEFECTO = BASE_DIR / "EEFF"
JSON_DEFECTO = CARPETA_EEFF_DEFECTO / "datos_procesados.json"

COLUMNAS_REQUERIDAS = (
    "Estado financiero",
    "Código cuenta",
    "Cuenta / indicador",
    "Saldo CLP",
)
ESTADOS_VALIDOS = ("EERR", "Balance", "Flujo de Caja")

PATRON_ARCHIVO = re.compile(r"^EEFF_(REAL|PRESUPUESTO)_(\d{4}-\d{2})\.csv$")

# Umbrales de las alertas (ajustables por Gerencia).
UMBRAL_RAZON_CRITICA = 1.00   # razon corriente
UMBRAL_RAZON_ALERTA = 1.20
UMBRAL_CAJA_CXP_CRITICO = 0.30  # caja / cuentas por pagar
UMBRAL_CAJA_CXP_ALERTA = 0.50

UMBRAL_DESV_VENTAS = -5.0     # % vs presupuesto
UMBRAL_DESV_EBITDA = -10.0
UMBRAL_DESV_CAJA = -10.0
UMBRAL_ALZA_NOF = 5.0

UMBRAL_CAIDA_VENTAS = -10.0   # % vs mes / ano comparativo
UMBRAL_CAIDA_EBITDA = -15.0
UMBRAL_CAIDA_CAJA = -15.0

# Cuentas usadas en los calculos.
CTA = {
    "ventas": ("EERR", "400000"),
    "costo_variable": ("EERR", "500000"),
    "margen": ("EERR", "519999"),
    "costos_fijos": ("EERR", "520000"),
    "gastos_op": ("EERR", "530000"),
    "ebitda": ("EERR", "539999"),
    "depreciacion": ("EERR", "540000"),
    "ebit": ("EERR", "549999"),
    "res_financiero": ("EERR", "550000"),
    "ebt": ("EERR", "559999"),
    "impuesto": ("EERR", "560000"),
    "utilidad_neta": ("EERR", "569999"),
    "margen_pct": ("EERR", "571000"),
    "ebitda_pct": ("EERR", "572000"),
    "caja": ("Balance", "111000"),
    "depositos_plazo": ("Balance", "112000"),
    "activo_corriente": ("Balance", "100000"),
    "pasivo_corriente": ("Balance", "200000"),
    "activo_total": ("Balance", "199999"),
    "pasivo_total": ("Balance", "299999"),
    "patrimonio": ("Balance", "399999"),
    "control": ("Balance", "999999"),
    "flujo_operacional": ("Flujo de Caja", "619999"),
    "flujo_inversion": ("Flujo de Caja", "629999"),
    "flujo_financiamiento": ("Flujo de Caja", "639999"),
    "variacion_efectivo": ("Flujo de Caja", "649999"),
    "saldo_inicial": ("Flujo de Caja", "650000"),
    "saldo_final": ("Flujo de Caja", "659999"),
}

CODIGOS_VENTAS_DETALLE = ["411000", "412000", "413000", "414000", "419100", "419200"]
CODIGOS_CXC = ["113100", "113200", "113900"]
CODIGOS_INVENTARIO = ["114100", "114200", "114300", "114900"]
CODIGOS_CXP = ["211000", "212000"]
CODIGOS_ACTIVO_CORRIENTE = [
    "111000", "112000", "113100", "113200", "113900",
    "114100", "114200", "114300", "114900",
    "115100", "115200", "115300",
]
CODIGOS_PASIVO_CORRIENTE = [
    "211000", "212000", "213000", "214000", "215000",
    "216000", "217000", "218000", "219000",
]

# Lineas de gestion que se muestran en las tablas de desviaciones.
# (clave_metrica, nombre, tipo, mejor_si)
LINEAS_GESTION: Tuple[Tuple[str, str, str, str], ...] = (
    ("ventas", "Ventas netas", "ingreso", "mayor"),
    ("costo_variable", "Costo variable", "costo", "mayor"),
    ("margen_contribucion", "Margen de contribución", "resultado", "mayor"),
    ("costos_fijos", "Costos fijos de producción", "costo", "mayor"),
    ("gastos_operacionales", "Gastos operacionales", "costo", "mayor"),
    ("ebitda", "EBITDA", "resultado", "mayor"),
    ("depreciacion", "Depreciación y amortización", "costo", "mayor"),
    ("ebit", "EBIT", "resultado", "mayor"),
    ("resultado_financiero", "Resultado financiero", "resultado", "mayor"),
    ("impuesto", "Impuesto a la renta", "costo", "mayor"),
    ("utilidad_neta", "Utilidad neta", "resultado", "mayor"),
    ("caja_bancos", "Caja y bancos", "liquidez", "mayor"),
    ("cuentas_por_cobrar", "Cuentas por cobrar", "capital_trabajo", "menor"),
    ("inventario", "Inventario", "capital_trabajo", "menor"),
    ("cuentas_por_pagar", "Cuentas por pagar", "capital_trabajo", "mayor"),
    ("nof", "NOF / Ventas", "ratio", "menor"),
)

# Orden de los 5 KPIs del dashboard.
KPIS_DASHBOARD = ("ventas", "margen_contribucion", "ebitda", "caja_bancos", "nof")

ADVERTENCIAS: List[str] = []


def advertir(mensaje: str) -> None:
    """Registra una advertencia de calidad de datos (sin abortar)."""
    ADVERTENCIAS.append(mensaje)


# ---------------------------------------------------------------------------
# Formato (se reutiliza desde generar_html.py)
# ---------------------------------------------------------------------------

def _miles(valor: float, decimales: int = 0) -> str:
    """Formatea con separador de miles '.' y decimal ',' (es-CL)."""
    texto = f"{valor:,.{decimales}f}"
    return texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def fmt_clp(valor: Optional[float]) -> str:
    if valor is None:
        return "s/d"
    return "$" + _miles(valor, 0)


def fmt_pct(valor: Optional[float], decimales: int = 1, signo: bool = False) -> str:
    if valor is None:
        return "s/d"
    marca = "+" if signo and valor > 0 else ""
    return f"{marca}{_miles(valor * 100, decimales)}%"


def fmt_ratio(valor: Optional[float], decimales: int = 4) -> str:
    if valor is None:
        return "s/d"
    return _miles(valor, decimales) + "x"


def fmt_dias(valor: Optional[float], decimales: int = 1) -> str:
    if valor is None:
        return "s/d"
    return _miles(valor, decimales) + " días"


def fmt_variacion_pct(valor: Optional[float], decimales: int = 1) -> str:
    """-13.0 -> '−13,0%' (con signo)."""
    if valor is None:
        return "s/d"
    if valor < 0:
        return "\u2212" + _miles(abs(valor), decimales) + "%"
    if valor > 0:
        return "+" + _miles(valor, decimales) + "%"
    return "0,0%"


# ---------------------------------------------------------------------------
# Lectura y normalizacion
# ---------------------------------------------------------------------------

def leer_metadatos(ruta: Path) -> Dict[str, str]:
    """Lee las 5 lineas de cabecera 'clave;valor' del CSV."""
    meta: Dict[str, str] = {}
    try:
        with ruta.open("r", encoding="utf-8-sig") as archivo:
            for _ in range(5):
                linea = archivo.readline()
                if not linea:
                    break
                partes = linea.rstrip("\r\n").split(";")
                if len(partes) >= 2:
                    meta[partes[0].strip()] = partes[1].strip()
    except OSError as error:  # pragma: no cover - defensivo
        advertir(f"{ruta.name}: no se pudieron leer los metadatos ({error}).")
    return meta


def a_numero(texto: Any) -> Optional[float]:
    """Convierte un saldo textual a float tolerando separadores es-CL."""
    if texto is None:
        return None
    limpio = str(texto).strip().replace("\u00a0", "").replace(" ", "")
    if limpio in ("", "-", "--"):
        return None
    if "," in limpio and "." in limpio:          # 1.234.567,89
        limpio = limpio.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", limpio):  # 1.234.567
        limpio = limpio.replace(".", "")
    elif "," in limpio:                          # 1234,56
        limpio = limpio.replace(",", ".")
    try:
        return float(limpio)
    except ValueError:
        return None


def leer_eeff(ruta: Path) -> pd.DataFrame:
    """Lee un CSV de EEFF aplicando skiprows=5 y separador ';'.

    Si la linea 6 no esta en blanco (caso EEFF_REAL_2025-08.csv, que trae
    ';;;;;;;;'), la cabecera queda desplazada; se detecta y se reintenta
    con skiprows=6.
    """
    opciones = dict(sep=";", dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df = pd.read_csv(ruta, skiprows=5, **opciones)

    if "Estado financiero" not in df.columns:
        df = pd.read_csv(ruta, skiprows=6, **opciones)
        advertir(
            f"{ruta.name}: la linea 6 no estaba en blanco; "
            "cabecera leida con skiprows=6."
        )

    df.columns = [str(columna).strip() for columna in df.columns]
    faltantes = [columna for columna in COLUMNAS_REQUERIDAS if columna not in df.columns]
    if faltantes:
        raise ValueError(
            f"{ruta.name}: faltan columnas obligatorias {faltantes}. "
            f"Columnas encontradas: {list(df.columns)}"
        )

    df["Estado financiero"] = df["Estado financiero"].astype(str).str.strip()
    df["Código cuenta"] = df["Código cuenta"].astype(str).str.strip()
    df = df[
        df["Estado financiero"].isin(ESTADOS_VALIDOS)
        & (df["Código cuenta"] != "")
    ].copy()

    duplicados = df[["Estado financiero", "Código cuenta"]].duplicated()
    if duplicados.any():
        advertir(
            f"{ruta.name}: {int(duplicados.sum())} fila(s) duplicadas por "
            "(estado, código); se conserva la última."
        )
        df = df.drop_duplicates(subset=["Estado financiero", "Código cuenta"], keep="last")

    return df


def extraer_datos(df: pd.DataFrame, ruta: Path) -> Dict[str, Any]:
    """Extrae saldos, metadatos de cada cuenta y el orden original de las filas.

    Devuelve {"saldos": {(estado, codigo): float},
              "cuentas": {(estado, codigo): {cuenta, nivel, tipo, naturaleza, grupo}},
              "orden":   [(estado, codigo), ...]}
    """
    saldos: Dict[Tuple[str, str], float] = {}
    cuentas: Dict[Tuple[str, str], Dict[str, str]] = {}
    orden: List[Tuple[str, str]] = []

    columnas_meta = {
        "cuenta": "Cuenta / indicador",
        "nivel": "Nivel",
        "tipo": "Tipo de registro",
        "naturaleza": "Naturaleza",
        "grupo": "Grupo",
        "unidad": "Unidad",
    }
    metadatos = {
        campo: df[columna].astype(str).str.strip().tolist()
        for campo, columna in columnas_meta.items()
        if columna in df.columns
    }

    for indice, (estado, codigo, bruto) in enumerate(
        zip(df["Estado financiero"], df["Código cuenta"], df["Saldo CLP"])
    ):
        clave = (estado, codigo)
        valor = a_numero(bruto)
        if valor is None:
            advertir(f"{ruta.name}: saldo no numerico en {estado} {codigo} ('{bruto}').")
            valor = 0.0

        saldos[clave] = valor
        cuentas[clave] = {
            campo: valores[indice]
            for campo, valores in metadatos.items()
        }
        orden.append(clave)

    return {"saldos": saldos, "cuentas": cuentas, "orden": orden}


# ---------------------------------------------------------------------------
# Metricas
# ---------------------------------------------------------------------------

def _valor(saldos: Dict[Tuple[str, str], float], clave: str, defecto: float = 0.0) -> float:
    return saldos.get(CTA[clave], defecto)


def _presente(saldos: Dict[Tuple[str, str], float], clave: str) -> bool:
    return CTA[clave] in saldos


def _suma(saldos: Dict[Tuple[str, str], float], estado: str, codigos: Iterable[str]) -> float:
    return sum(saldos.get((estado, codigo), 0.0) for codigo in codigos)


def _ratio(numerador: Optional[float], denominador: Optional[float]) -> Optional[float]:
    if numerador is None or denominador in (None, 0):
        return None
    return numerador / denominador


def _r(valor: Optional[float], decimales: int = 2) -> Optional[float]:
    return None if valor is None else round(float(valor), decimales)


def extraer_metricas(saldos: Dict[Tuple[str, str], float],
                     saldos_previos: Optional[Dict[Tuple[str, str], float]] = None,
                     dias_periodo: int = 30
                     ) -> Dict[str, Any]:
    """Calcula todos los KPIs de un periodo/escenario a partir de los saldos.

    `saldos_previos` (mes anterior) se usa para los promedios de inventario,
    cuentas por cobrar y cuentas por pagar. `dias_periodo` es el factor
    mensual de rotación (30 días = mes comercial, no 365).
    """
    notas: List[str] = []

    # --- Estado de resultados -------------------------------------------------
    if _presente(saldos, "ventas"):
        ventas = _valor(saldos, "ventas")
    else:
        ventas = _suma(saldos, "EERR", CODIGOS_VENTAS_DETALLE)
        notas.append("Ventas: se usó la suma de líneas (falta 400000).")

    costo_variable = _valor(saldos, "costo_variable")
    margen_calculado = ventas + costo_variable
    if _presente(saldos, "margen"):
        margen = _valor(saldos, "margen")
    else:
        margen = margen_calculado
        notas.append("Margen de contribución calculado (falta 519999).")

    costos_fijos = _valor(saldos, "costos_fijos")
    gastos_operacionales = _valor(saldos, "gastos_op")
    ebitda_calculado = margen + costos_fijos + gastos_operacionales
    if _presente(saldos, "ebitda"):
        ebitda = _valor(saldos, "ebitda")
    else:
        ebitda = ebitda_calculado
        notas.append("EBITDA calculado (falta 539999).")

    depreciacion = _valor(saldos, "depreciacion")
    ebit_calculado = ebitda + depreciacion
    if _presente(saldos, "ebit"):
        ebit = _valor(saldos, "ebit")
    else:
        ebit = ebit_calculado
        notas.append("EBIT calculado (falta 549999).")

    resultado_financiero = _valor(saldos, "res_financiero")
    ebt_calculado = ebit + resultado_financiero
    if _presente(saldos, "ebt"):
        ebt = _valor(saldos, "ebt")
    else:
        ebt = ebt_calculado
        notas.append("EBT calculado (falta 559999).")

    impuesto = _valor(saldos, "impuesto")
    utilidad_calculada = ebt + impuesto
    if _presente(saldos, "utilidad_neta"):
        utilidad_neta = _valor(saldos, "utilidad_neta")
    else:
        utilidad_neta = utilidad_calculada
        notas.append("Utilidad neta calculada (falta 569999).")

    # --- Balance --------------------------------------------------------------
    caja = _valor(saldos, "caja")
    depositos_plazo = _valor(saldos, "depositos_plazo")
    cuentas_por_cobrar = _suma(saldos, "Balance", CODIGOS_CXC)
    inventario = _suma(saldos, "Balance", CODIGOS_INVENTARIO)
    cuentas_por_pagar = _suma(saldos, "Balance", CODIGOS_CXP)
    nof_clp = cuentas_por_cobrar + inventario - cuentas_por_pagar

    if _presente(saldos, "activo_corriente"):
        activo_corriente = _valor(saldos, "activo_corriente")
    else:
        activo_corriente = _suma(saldos, "Balance", CODIGOS_ACTIVO_CORRIENTE)
        notas.append("Activo corriente calculado (falta 100000).")

    if _presente(saldos, "pasivo_corriente"):
        pasivo_corriente = _valor(saldos, "pasivo_corriente")
    else:
        pasivo_corriente = _suma(saldos, "Balance", CODIGOS_PASIVO_CORRIENTE)
        notas.append("Pasivo corriente calculado (falta 200000).")

    # --- Flujo de caja --------------------------------------------------------
    flujo_operacional = _valor(saldos, "flujo_operacional")
    flujo_inversion = _valor(saldos, "flujo_inversion")
    flujo_financiamiento = _valor(saldos, "flujo_financiamiento")
    variacion_efectivo = _valor(saldos, "variacion_efectivo")
    saldo_inicial = _valor(saldos, "saldo_inicial")
    saldo_final = _valor(saldos, "saldo_final")

    # Flujo libre de caja y ciclo de conversión de efectivo (días) -----------
    flujo_libre_caja = flujo_operacional + flujo_inversion

    costo_ventas = abs(costo_variable)
    if saldos_previos:
        inventario_promedio = (
            inventario + _suma(saldos_previos, "Balance", CODIGOS_INVENTARIO)
        ) / 2.0
        cuentas_cobrar_promedio = (
            cuentas_por_cobrar + _suma(saldos_previos, "Balance", CODIGOS_CXC)
        ) / 2.0
        cuentas_pagar_promedio = (
            cuentas_por_pagar + _suma(saldos_previos, "Balance", CODIGOS_CXP)
        ) / 2.0
    else:
        inventario_promedio = inventario
        cuentas_cobrar_promedio = cuentas_por_cobrar
        cuentas_pagar_promedio = cuentas_por_pagar
        notas.append(
            "CCE: sin mes anterior disponible; promedios calculados con el saldo del mes."
        )

    dio = _ratio(inventario_promedio, costo_ventas)
    dso = _ratio(cuentas_cobrar_promedio, ventas)
    dpo = _ratio(cuentas_pagar_promedio, costo_ventas)
    dio = dio * dias_periodo if dio is not None else None
    dso = dso * dias_periodo if dso is not None else None
    dpo = dpo * dias_periodo if dpo is not None else None
    cce = dio + dso - dpo if None not in (dio, dso, dpo) else None

    metricas: Dict[str, Any] = {
        # EERR
        "ventas": _r(ventas),
        "costo_variable": _r(costo_variable),
        "margen_contribucion": _r(margen),
        "margen_contribucion_pct": _r(_ratio(margen, ventas), 6),
        "costos_fijos": _r(costos_fijos),
        "gastos_operacionales": _r(gastos_operacionales),
        "ebitda": _r(ebitda),
        "ebitda_pct": _r(_ratio(ebitda, ventas), 6),
        "depreciacion": _r(depreciacion),
        "ebit": _r(ebit),
        "ebit_pct": _r(_ratio(ebit, ventas), 6),
        "resultado_financiero": _r(resultado_financiero),
        "ebt": _r(ebt),
        "impuesto": _r(impuesto),
        "utilidad_neta": _r(utilidad_neta),
        "utilidad_neta_pct": _r(_ratio(utilidad_neta, ventas), 6),
        # Balance
        "caja_bancos": _r(caja),
        "depositos_plazo": _r(depositos_plazo),
        "disponible_cp": _r(caja + depositos_plazo),
        "cuentas_por_cobrar": _r(cuentas_por_cobrar),
        "inventario": _r(inventario),
        "cuentas_por_pagar": _r(cuentas_por_pagar),
        "nof_clp": _r(nof_clp),
        "nof": _r(_ratio(nof_clp, ventas), 6),
        "activo_corriente": _r(activo_corriente),
        "pasivo_corriente": _r(pasivo_corriente),
        "capital_trabajo": _r(activo_corriente - pasivo_corriente),
        "razon_corriente": _r(_ratio(activo_corriente, pasivo_corriente), 4),
        "caja_cxp": _r(_ratio(caja, cuentas_por_pagar), 4),
        "caja_nof": _r(_ratio(caja, nof_clp), 4),
        "activo_total": _r(_valor(saldos, "activo_total")),
        "pasivo_total": _r(_valor(saldos, "pasivo_total")),
        "patrimonio": _r(_valor(saldos, "patrimonio")),
        "control_cuadratura": _r(_valor(saldos, "control")),
        # Flujo de caja
        "flujo_operacional": _r(flujo_operacional),
        "flujo_inversion": _r(flujo_inversion),
        "flujo_financiamiento": _r(flujo_financiamiento),
        "variacion_efectivo": _r(variacion_efectivo),
        "saldo_inicial_efectivo": _r(saldo_inicial),
        "saldo_final_efectivo": _r(saldo_final),
        "flujo_libre_caja": _r(flujo_libre_caja),
        "dio": _r(dio, 2),
        "dso": _r(dso, 2),
        "dpo": _r(dpo, 2),
        "cce": _r(cce, 2),
        "notas": notas,
    }
    return metricas


# ---------------------------------------------------------------------------
# Validaciones de cuadratura
# ---------------------------------------------------------------------------

def validar_periodo(saldos: Dict[Tuple[str, str], float]) -> Dict[str, Any]:
    """Verifica que los totales informados cuadren con sus componentes."""
    controles: List[Dict[str, Any]] = []

    # Tolerancia de ±5 CLP: los CSV traen cada cuenta redondeada a peso entero,
    # por lo que un total puede diferir en 1-3 CLP de la suma de sus partes.
    def control(nombre: str, esperado: Optional[float], obtenido: Optional[float],
                tolerancia: float = 5.0) -> None:
        if esperado is None or obtenido is None:
            return
        diferencia = obtenido - esperado
        controles.append(
            {
                "control": nombre,
                "ok": abs(diferencia) <= tolerancia,
                "esperado": round(esperado, 2),
                "obtenido": round(obtenido, 2),
                "diferencia": round(diferencia, 2),
            }
        )

    v = lambda clave: saldos.get(CTA[clave])

    control(
        "Ventas 400000 = suma de líneas 411000-419200",
        v("ventas"),
        _suma(saldos, "EERR", CODIGOS_VENTAS_DETALLE),
    )
    control(
        "Margen 519999 = Ventas + Costo variable 500000",
        v("margen"),
        (v("ventas") or 0.0) + (v("costo_variable") or 0.0),
    )
    control(
        "EBITDA 539999 = Margen - Costos fijos - Gastos operacionales",
        v("ebitda"),
        (v("margen") or 0.0) + (v("costos_fijos") or 0.0) + (v("gastos_op") or 0.0),
    )
    control(
        "EBIT 549999 = EBITDA - Depreciación 540000",
        v("ebit"),
        (v("ebitda") or 0.0) + (v("depreciacion") or 0.0),
    )
    control(
        "EBT 559999 = EBIT + Resultado financiero 550000",
        v("ebt"),
        (v("ebit") or 0.0) + (v("res_financiero") or 0.0),
    )
    control(
        "Utilidad neta 569999 = EBT + Impuesto 560000",
        v("utilidad_neta"),
        (v("ebt") or 0.0) + (v("impuesto") or 0.0),
    )
    control(
        "Activo corriente 100000 = suma de cuentas corrientes",
        v("activo_corriente"),
        _suma(saldos, "Balance", CODIGOS_ACTIVO_CORRIENTE),
    )
    control(
        "Pasivo corriente 200000 = suma de cuentas corrientes",
        v("pasivo_corriente"),
        _suma(saldos, "Balance", CODIGOS_PASIVO_CORRIENTE),
    )
    control(
        "Activo total 199999 = Pasivo 299999 + Patrimonio 399999",
        v("activo_total"),
        None if v("pasivo_total") is None or v("patrimonio") is None
        else v("pasivo_total") + v("patrimonio"),
    )
    control(
        "Control de cuadratura 999999 = 0",
        0.0,
        v("control"),
    )
    control(
        "Saldo final de efectivo 659999 = Caja y bancos 111000",
        v("caja"),
        v("saldo_final"),
    )

    fallidos = [c for c in controles if not c["ok"]]
    return {
        "ok": not fallidos,
        "controles": len(controles),
        "fallidos": len(fallidos),
        "detalle": controles,
    }


# ---------------------------------------------------------------------------
# Tarjetas KPI, lineas de desviacion y alertas
# ---------------------------------------------------------------------------

def tarjeta(
    kpi_id: str,
    titulo: str,
    subtitulo: str,
    valor: Optional[float],
    comparativo: Optional[float],
    unidad: str,
    mejor_si: str,
    valor_pct: Optional[float] = None,
    comparativo_pct: Optional[float] = None,
) -> Dict[str, Any]:
    """Construye el contrato de datos de una tarjeta KPI."""
    delta = None if valor is None or comparativo is None else valor - comparativo
    delta_pct = None
    if delta is not None and comparativo not in (None, 0):
        delta_pct = delta / abs(comparativo) * 100.0

    favorable: Optional[bool] = None
    if delta is not None and abs(delta) > 1e-9:
        favorable = delta > 0 if mejor_si == "mayor" else delta < 0

    # Los ratios (NOF) conservan 6 decimales; los montos se redondean a 2.
    decimales = 6 if unidad == "RATIO" else 2
    datos: Dict[str, Any] = {
        "id": kpi_id,
        "titulo": titulo,
        "subtitulo": subtitulo,
        "unidad": unidad,
        "valor": _r(valor, decimales),
        "comparativo": _r(comparativo, decimales),
        "delta": _r(delta, decimales),
        "delta_pct": _r(delta_pct, 2),
        "favorable": favorable,
    }
    if valor_pct is not None:
        datos["valor_pct"] = _r(valor_pct, 6)
        datos["comparativo_pct"] = _r(comparativo_pct, 6)
        if valor_pct is not None and comparativo_pct is not None:
            datos["delta_pp"] = _r((valor_pct - comparativo_pct) * 100.0, 2)
    return datos


def construir_kpis(actual: Dict[str, Any], comparativo: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Las 7 tarjetas del tablero: Ventas, Margen, EBITDA, EBIT, Caja,
    Flujo Libre de Caja y Ciclo de Conversión de Efectivo (CCE).

    La tarjeta de Caja incorpora además la cobertura de cuentas por pagar y el
    flujo operacional del mes para que funcione como un mini análisis de caja.
    """
    caja = tarjeta(
        "caja", "Caja y Bancos", "Liquidez disponible",
        actual.get("caja_bancos"), comparativo.get("caja_bancos"), "CLP", "mayor",
    )
    caja["cobertura_cxp"] = _r(actual.get("caja_cxp"), 2)
    caja["flujo_operacional"] = _r(actual.get("flujo_operacional"))
    caja["cuentas_por_pagar"] = _r(actual.get("cuentas_por_pagar"))

    flujo_libre = tarjeta(
        "flujo_libre_caja", "Flujo Libre de Caja",
        "Flujo operacional + flujo de inversión",
        actual.get("flujo_libre_caja"), comparativo.get("flujo_libre_caja"),
        "CLP", "mayor",
    )
    flujo_libre["flujo_operacional"] = _r(actual.get("flujo_operacional"))
    flujo_libre["flujo_inversion"] = _r(actual.get("flujo_inversion"))

    cce = tarjeta(
        "cce", "Ciclo de Conversión de Efectivo",
        "DIO + DSO − DPO (días)",
        actual.get("cce"), comparativo.get("cce"), "DIAS", "menor",
    )
    cce["dio"] = _r(actual.get("dio"), 2)
    cce["dso"] = _r(actual.get("dso"), 2)
    cce["dpo"] = _r(actual.get("dpo"), 2)

    return [
        tarjeta(
            "ventas", "Ventas Totales", "Ingresos operativos netos",
            actual.get("ventas"), comparativo.get("ventas"), "CLP", "mayor",
        ),
        tarjeta(
            "margen_contribucion", "Margen de Contribución", "Utilidad después de costos variables",
            actual.get("margen_contribucion"), comparativo.get("margen_contribucion"),
            "CLP", "mayor",
            actual.get("margen_contribucion_pct"), comparativo.get("margen_contribucion_pct"),
        ),
        tarjeta(
            "ebitda", "EBITDA", "Resultado antes de depreciación",
            actual.get("ebitda"), comparativo.get("ebitda"), "CLP", "mayor",
            actual.get("ebitda_pct"), comparativo.get("ebitda_pct"),
        ),
        tarjeta(
            "ebit", "EBIT", "Resultado operacional",
            actual.get("ebit"), comparativo.get("ebit"), "CLP", "mayor",
            actual.get("ebit_pct"), comparativo.get("ebit_pct"),
        ),
        caja,
        flujo_libre,
        cce,
    ]


def construir_lineas(actual: Dict[str, Any], comparativo: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Tabla de desviaciones sobre las líneas de gestión relevantes."""
    lineas: List[Dict[str, Any]] = []
    for clave, nombre, tipo, mejor_si in LINEAS_GESTION:
        valor = actual.get(clave)
        referencia = comparativo.get(clave)
        if valor is None or referencia is None:
            continue
        diferencia = valor - referencia
        variacion_pct = (
            diferencia / abs(referencia) * 100.0 if abs(referencia) > 1e-9 else None
        )
        favorable: Optional[bool] = None
        if abs(diferencia) > 1e-9:
            favorable = diferencia > 0 if mejor_si == "mayor" else diferencia < 0
        decimales = 6 if tipo == "ratio" else 2
        lineas.append(
            {
                "clave": clave,
                "cuenta": nombre,
                "tipo": tipo,
                "mejor_si": mejor_si,
                "actual": _r(valor, decimales),
                "comparativo": _r(referencia, decimales),
                "diferencia": _r(diferencia, decimales),
                "variacion_pct": _r(variacion_pct, 1),
                "favorable": favorable,
            }
        )
    return lineas


def top_desviaciones(lineas: List[Dict[str, Any]], cantidad: int = 5) -> List[Dict[str, Any]]:
    """Las N partidas con mayor desviación absoluta.

    Excluye el ratio NOF y los subtotales de resultado (Margen, EBITDA, EBIT,
    Resultado financiero, Utilidad): esos son el *efecto* y ya se muestran en
    las tarjetas KPI; la tabla debe mostrar las partidas que lo *explican*.
    """
    candidatas = [
        linea for linea in lineas
        if linea["clave"] != "nof" and linea["tipo"] != "resultado"
    ]
    ordenadas = sorted(candidatas, key=lambda linea: abs(linea["diferencia"]), reverse=True)
    return ordenadas[:cantidad]


def _alerta(nivel: str, tipo: str, mensaje: str, metrica: str,
            valor: Optional[float] = None) -> Dict[str, Any]:
    return {
        "nivel": nivel,
        "tipo": tipo,
        "mensaje": mensaje,
        "metrica": metrica,
        "valor": _r(valor, 4),
    }


def alertas_liquidez(datos: Dict[str, Any], etiqueta: str) -> List[Dict[str, Any]]:
    """Reglas de liquidez sobre el mes real analizado."""
    alertas: List[Dict[str, Any]] = []

    razon = datos.get("razon_corriente")
    if razon is not None:
        if razon < UMBRAL_RAZON_CRITICA:
            alertas.append(_alerta(
                "critico", "Liquidez",
                f"Razón corriente {fmt_ratio(razon, 2)} en {etiqueta}: el activo "
                f"corriente no cubre el pasivo corriente "
                f"(umbral {fmt_ratio(UMBRAL_RAZON_CRITICA, 2)}).",
                "razon_corriente", razon,
            ))
        elif razon < UMBRAL_RAZON_ALERTA:
            alertas.append(_alerta(
                "advertencia", "Liquidez",
                f"Razón corriente {fmt_ratio(razon, 2)} en {etiqueta}, bajo el rango "
                f"objetivo de {fmt_ratio(UMBRAL_RAZON_ALERTA, 2)}.",
                "razon_corriente", razon,
            ))

    caja_cxp = datos.get("caja_cxp")
    if caja_cxp is not None:
        if caja_cxp < UMBRAL_CAJA_CXP_CRITICO:
            alertas.append(_alerta(
                "critico", "Liquidez",
                f"Caja cubre solo {fmt_ratio(caja_cxp, 2)} las cuentas por pagar en "
                f"{etiqueta} (mínimo {fmt_ratio(UMBRAL_CAJA_CXP_CRITICO, 2)}).",
                "caja_cxp", caja_cxp,
            ))
        elif caja_cxp < UMBRAL_CAJA_CXP_ALERTA:
            alertas.append(_alerta(
                "advertencia", "Liquidez",
                f"Caja cubre {fmt_ratio(caja_cxp, 2)} las cuentas por pagar en "
                f"{etiqueta}; se recomienda mantener al menos "
                f"{fmt_ratio(UMBRAL_CAJA_CXP_ALERTA, 2)}.",
                "caja_cxp", caja_cxp,
            ))

    flujo = datos.get("flujo_operacional")
    if flujo is not None and flujo < 0:
        alertas.append(_alerta(
            "critico", "Liquidez",
            f"Flujo operacional negativo en {etiqueta} ({fmt_clp(flujo)}): "
            "la operación consume caja.",
            "flujo_operacional", flujo,
        ))

    variacion = datos.get("variacion_efectivo")
    if variacion is not None and variacion < 0:
        alertas.append(_alerta(
            "advertencia", "Liquidez",
            f"Variación neta de efectivo negativa en {etiqueta} ({fmt_clp(variacion)}).",
            "variacion_efectivo", variacion,
        ))

    if not alertas:
        cobertura = datos.get("caja_cxp")
        razon_txt = fmt_ratio(datos.get("razon_corriente"), 2)
        texto = f"Liquidez suficiente en {etiqueta}: razón corriente {razon_txt}"
        if cobertura is not None:
            texto += (
                f" y caja que cubre {fmt_ratio(cobertura, 2)} las cuentas por pagar."
            )
        alertas.append(_alerta("ok", "Liquidez", texto, "razon_corriente",
                               datos.get("razon_corriente")))
    return alertas


def alertas_vs_presupuesto(real: Dict[str, Any], ppto: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Desvíos relevantes del real contra el presupuesto del mes."""
    alertas: List[Dict[str, Any]] = []
    chequeos = (
        ("ventas", "Ventas", UMBRAL_DESV_VENTAS),
        ("ebitda", "EBITDA", UMBRAL_DESV_EBITDA),
        ("caja_bancos", "Caja y bancos", UMBRAL_DESV_CAJA),
    )
    for clave, nombre, umbral in chequeos:
        valor = real.get(clave)
        referencia = ppto.get(clave)
        if not referencia:
            continue
        desvio = (valor - referencia) / abs(referencia) * 100.0
        if desvio < umbral:
            alertas.append(_alerta(
                "advertencia" if desvio > umbral * 1.5 else "critico",
                "Presupuesto",
                f"{nombre} {fmt_variacion_pct(desvio)} vs presupuesto, bajo el "
                f"umbral de {fmt_variacion_pct(umbral, 0)}.",
                clave, desvio,
            ))

    nof_real, nof_ppto = real.get("nof"), ppto.get("nof")
    if nof_real is not None and nof_ppto:
        alza = (nof_real - nof_ppto) / abs(nof_ppto) * 100.0
        if alza > UMBRAL_ALZA_NOF:
            alertas.append(_alerta(
                "advertencia", "Capital de trabajo",
                f"NOF/Ventas {fmt_variacion_pct(alza)} sobre presupuesto: mayor "
                "necesidad de capital de trabajo.",
                "nof", nof_real,
            ))
    return alertas


def alertas_evolucion(actual: Dict[str, Any], comparativo: Dict[str, Any],
                      etiqueta: str) -> List[Dict[str, Any]]:
    """Caídas relevantes contra el mes anterior o el mismo mes del año anterior."""
    alertas: List[Dict[str, Any]] = []
    chequeos = (
        ("ventas", "Ventas", UMBRAL_CAIDA_VENTAS),
        ("ebitda", "EBITDA", UMBRAL_CAIDA_EBITDA),
        ("caja_bancos", "Caja y bancos", UMBRAL_CAIDA_CAJA),
    )
    for clave, nombre, umbral in chequeos:
        valor = actual.get(clave)
        referencia = comparativo.get(clave)
        if not referencia:
            continue
        variacion = (valor - referencia) / abs(referencia) * 100.0
        if variacion <= umbral:
            alertas.append(_alerta(
                "advertencia", "Evolución",
                f"{nombre} cae {fmt_variacion_pct(variacion)} respecto de {etiqueta}.",
                clave, variacion,
            ))
    return alertas


# ---------------------------------------------------------------------------
# Construccion de las comparaciones
# ---------------------------------------------------------------------------

CUENTAS_EXCLUIDAS = {"571000", "572000", "573000", "574000"}


def construir_catalogo(datos_periodo: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    """Catálogo de cuentas (sin las cuentas de márgenes % excluidas)."""
    catalogo: Dict[str, List[Dict[str, Any]]] = {estado: [] for estado in ESTADOS_VALIDOS}
    for clave in datos_periodo["orden"]:
        estado, codigo = clave
        if estado not in catalogo or codigo in CUENTAS_EXCLUIDAS:
            continue
        info = datos_periodo["cuentas"].get(clave, {})
        catalogo[estado].append(
            {
                "codigo": codigo,
                "cuenta": info.get("cuenta", ""),
                "nivel": info.get("nivel", ""),
                "tipo": info.get("tipo", ""),
                "naturaleza": info.get("naturaleza", ""),
                "grupo": info.get("grupo", ""),
                "unidad": info.get("unidad", ""),
                "es_total": info.get("nivel") in ("Total", "Subtotal", "KPI"),
            }
        )
    return catalogo


def construir_detalle_series(
    datos_actual: Optional[Dict[str, Any]],
    datos_comparativo: Optional[Dict[str, Any]],
    catalogo: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, List[List[Optional[float]]]]:
    """Valores [actual, comparativo, variación %] alineados al catálogo.

    Se guardan como listas (no como objetos) para mantener el JSON pequeño
    cuando el HTML incluye los 24 períodos.
    """
    saldos_actual = (datos_actual or {}).get("saldos", {})
    saldos_comparativo = (datos_comparativo or {}).get("saldos", {})

    detalle: Dict[str, List[List[Optional[float]]]] = {}
    for estado, cuentas in catalogo.items():
        filas: List[List[Optional[float]]] = []
        for cuenta in cuentas:
            clave = (estado, cuenta["codigo"])
            actual = saldos_actual.get(clave)
            comparativo = saldos_comparativo.get(clave)
            variacion: Optional[float] = None
            if actual is not None and comparativo is not None and abs(comparativo) > 1e-9:
                variacion = (actual - comparativo) / abs(comparativo) * 100.0
            filas.append([_r(actual), _r(comparativo), _r(variacion, 1)])
        detalle[estado] = filas
    return detalle


def construir_comparacion(
    comparacion_id: str,
    titulo: str,
    subtitulo: str,
    periodo_actual: str,
    etiqueta_actual: str,
    datos_actual: Dict[str, Any],
    tendencia: str,
    catalogo: Dict[str, List[Dict[str, Any]]],
    periodo_comparativo: Optional[str] = None,
    etiqueta_comparativa: Optional[str] = None,
    datos_comparativo: Optional[Dict[str, Any]] = None,
    datos_actual_periodo: Optional[Dict[str, Any]] = None,
    datos_comparativo_periodo: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Arma el bloque completo de una pestaña del dashboard."""
    if datos_comparativo is None:
        return {
            "id": comparacion_id,
            "titulo": titulo,
            "subtitulo": subtitulo,
            "disponible": False,
            "motivo": f"No hay datos para el período comparativo ({periodo_comparativo}).",
            "periodo_actual": periodo_actual,
            "etiqueta_actual": etiqueta_actual,
            "periodo_comparativo": periodo_comparativo,
            "periodo_comparativo_etiqueta": etiqueta_comparativa,
            "tendencia": tendencia,
            "kpis": [],
            "top_desviaciones": [],
            "detalle": {},
            "alertas": [],
        }

    kpis = construir_kpis(datos_actual, datos_comparativo)
    lineas = construir_lineas(datos_actual, datos_comparativo)

    alertas: List[Dict[str, Any]] = []
    alertas.extend(alertas_liquidez(datos_actual, etiqueta_actual))
    if tendencia == "presupuesto":
        alertas.extend(alertas_vs_presupuesto(datos_actual, datos_comparativo))
    else:
        alertas.extend(alertas_evolucion(datos_actual, datos_comparativo,
                                         etiqueta_comparativa or tendencia))

    return {
        "id": comparacion_id,
        "titulo": titulo,
        "subtitulo": subtitulo,
        "disponible": True,
        "periodo_actual": periodo_actual,
        "etiqueta_actual": etiqueta_actual,
        "periodo_comparativo": periodo_comparativo,
        "periodo_comparativo_etiqueta": etiqueta_comparativa,
        "tendencia": tendencia,
        "kpis": kpis,
        "top_desviaciones": top_desviaciones(lineas),
        "detalle": construir_detalle_series(
            datos_actual_periodo, datos_comparativo_periodo, catalogo
        ),
        "alertas": alertas,
    }


# ---------------------------------------------------------------------------
# Carga del dataset
# ---------------------------------------------------------------------------

def desplazar_mes(periodo: str, meses: int) -> str:
    """Desplaza un 'YYYY-MM' en N meses (negativo = hacia atrás)."""
    anio, mes = (int(parte) for parte in periodo.split("-"))
    indice = anio * 12 + (mes - 1) + meses
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}"


def etiqueta_mes(periodo: str) -> str:
    """'2026-09' -> 'sep-2026'."""
    nombres = ("ene", "feb", "mar", "abr", "may", "jun",
               "jul", "ago", "sep", "oct", "nov", "dic")
    anio, mes = (int(parte) for parte in periodo.split("-"))
    return f"{nombres[mes - 1]}-{anio}"


def cargar_escenario(
    carpeta: Path, escenario: str
) -> Tuple[List[str], Dict[str, Dict[str, Any]], Dict[str, str]]:
    """Carga todos los CSV de un escenario.

    Devuelve (periodos_ordenados, datos_por_periodo, empresa_por_periodo),
    donde datos_por_periodo[periodo] tiene las claves saldos / cuentas / orden.
    """
    archivos = sorted(carpeta.glob(f"EEFF_{escenario}_*.csv"))
    if not archivos:
        raise FileNotFoundError(
            f"No se encontraron archivos EEFF_{escenario}_*.csv en {carpeta}"
        )

    datos_por_periodo: Dict[str, Dict[str, Any]] = {}
    meta_por_periodo: Dict[str, str] = {}

    for ruta in archivos:
        coincidencia = PATRON_ARCHIVO.match(ruta.name)
        if not coincidencia:
            advertir(f"{ruta.name}: nombre fuera del patrón esperado; se omite.")
            continue

        periodo_archivo = coincidencia.group(2)
        metadatos = leer_metadatos(ruta)
        if metadatos.get("Periodo") and metadatos["Periodo"] != periodo_archivo:
            advertir(
                f"{ruta.name}: el Periodo de metadatos ({metadatos['Periodo']}) "
                f"no coincide con el nombre del archivo ({periodo_archivo})."
            )
        if metadatos.get("Escenario") and metadatos["Escenario"].upper() != escenario:
            advertir(
                f"{ruta.name}: el Escenario de metadatos ({metadatos['Escenario']}) "
                f"no coincide con el esperado ({escenario})."
            )

        try:
            df = leer_eeff(ruta)
        except ValueError as error:
            advertir(str(error))
            continue

        if df.empty:
            advertir(f"{ruta.name}: sin filas válidas; se omite.")
            continue

        if periodo_archivo in datos_por_periodo:
            advertir(f"{periodo_archivo}: archivo duplicado para {escenario}; "
                     f"se conserva {ruta.name}.")
        datos_por_periodo[periodo_archivo] = extraer_datos(df, ruta)
        meta_por_periodo[periodo_archivo] = metadatos.get("Empresa", "")

    periodos = sorted(datos_por_periodo)
    return periodos, datos_por_periodo, meta_por_periodo


def verificar_continuidad_caja(escenario: str, periodos: List[str],
                               datos: Dict[str, Dict[str, Any]],
                               tolerancia: float = 5.0) -> None:
    """Control entre meses: el saldo inicial de efectivo del flujo de un mes
    debe ser igual a la Caja y bancos del balance del mes anterior."""
    for anterior, actual in zip(periodos, periodos[1:]):
        if desplazar_mes(actual, -1) != anterior:
            continue
        inicial = datos[actual]["saldos"].get(CTA["saldo_inicial"])
        caja_previa = datos[anterior]["saldos"].get(CTA["caja"])
        if inicial is None or caja_previa is None:
            continue
        if abs(inicial - caja_previa) > tolerancia:
            advertir(
                f"Continuidad de caja ({escenario} {actual}): saldo inicial "
                f"{fmt_clp(inicial)} ≠ caja de {anterior} {fmt_clp(caja_previa)}."
            )


def elegir_comparativo(
    periodos: List[str], objetivo: str, descripcion: str
) -> Optional[str]:
    """Elige el período comparativo; si falta, usa el más cercano anterior."""
    if objetivo in periodos:
        return objetivo

    anteriores = [periodo for periodo in periodos if periodo < objetivo]
    if anteriores:
        elegido = anteriores[-1]
        advertir(
            f"Falta {objetivo} para {descripcion}; se usa el período más cercano "
            f"disponible ({elegido})."
        )
        return elegido

    advertir(f"No hay período disponible para {descripcion} ({objetivo}).")
    return None


# ---------------------------------------------------------------------------
# Programa principal
# ---------------------------------------------------------------------------

def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Procesa los EEFF mensuales y genera datos_procesados.json."
    )
    parser.add_argument(
        "--eeff", type=Path, default=CARPETA_EEFF_DEFECTO,
        help=f"Carpeta con los CSV (por defecto: {CARPETA_EEFF_DEFECTO})",
    )
    parser.add_argument(
        "--salida", type=Path, default=None,
        help="Ruta del JSON de salida (por defecto: <eeff>/datos_procesados.json)",
    )
    parser.add_argument(
        "--periodo", type=str, default=None,
        help="Mes de análisis 'YYYY-MM' (por defecto: el más reciente disponible)",
    )
    parser.add_argument(
        "--silencioso", action="store_true",
        help="No imprime el resumen por consola.",
    )
    return parser.parse_args(argv)


def construir_salida(periodo_actual: str, carpeta: Path) -> Dict[str, Any]:
    """Construye el diccionario completo (todos los períodos) que se serializa a JSON."""
    ADVERTENCIAS.clear()

    periodos_real, datos_real, empresas = cargar_escenario(carpeta, "REAL")
    periodos_ppto, datos_ppto, _ = cargar_escenario(carpeta, "PRESUPUESTO")

    if not periodos_real:
        raise ValueError("No se pudo cargar ningún período Real válido.")

    for nombre, periodos_esc, datos_esc in (
        ("real", periodos_real, datos_real),
        ("presupuesto", periodos_ppto, datos_ppto),
    ):
        verificar_continuidad_caja(nombre, periodos_esc, datos_esc)

    if periodo_actual not in datos_real:
        raise ValueError(
            f"El período {periodo_actual} no existe en los datos Real. "
            f"Disponibles: {', '.join(periodos_real)}"
        )

    # Métricas de la serie completa (Real y Presupuesto).
    # El mes anterior alimenta los promedios del ciclo de conversión de efectivo.
    metricas_real: Dict[str, Dict[str, Any]] = {}
    for periodo in periodos_real:
        saldos_previos = (
            datos_real.get(desplazar_mes(periodo, -1)) or {}
        ).get("saldos")
        metricas_real[periodo] = extraer_metricas(
            datos_real[periodo]["saldos"], saldos_previos, DIAS_MES,
        )
    metricas_ppto: Dict[str, Dict[str, Any]] = {}
    for periodo in periodos_ppto:
        saldos_previos = (
            datos_ppto.get(desplazar_mes(periodo, -1)) or {}
        ).get("saldos")
        metricas_ppto[periodo] = extraer_metricas(
            datos_ppto[periodo]["saldos"], saldos_previos, DIAS_MES,
        )

    # Catálogo único de cuentas (sin las cuentas de márgenes %).
    catalogo = construir_catalogo(datos_real[periodo_actual])
    periodos_disponibles = list(periodos_real)

    # Vista completa de cada período: 3 comparaciones + detalle alineado.
    vistas: Dict[str, Dict[str, Any]] = {}
    for periodo in periodos_real:
        etiqueta_actual = f"Real {etiqueta_mes(periodo)}"
        ppto = periodo if periodo in datos_ppto else None
        anterior = desplazar_mes(periodo, -1)
        anterior = anterior if anterior in datos_real else None
        ano_anterior = desplazar_mes(periodo, -12)
        ano_anterior = ano_anterior if ano_anterior in datos_real else None

        comparaciones: Dict[str, Dict[str, Any]] = {}
        comparaciones["real_vs_presupuesto"] = construir_comparacion(
            "real_vs_presupuesto",
            "Real vs Presupuesto",
            f"Desempeño del mes {etiqueta_mes(periodo)} contra el presupuesto aprobado",
            periodo,
            etiqueta_actual,
            metricas_real[periodo],
            "presupuesto",
            catalogo,
            ppto,
            f"Presupuesto {etiqueta_mes(ppto)}" if ppto else None,
            metricas_ppto.get(ppto) if ppto else None,
            datos_real[periodo],
            datos_ppto.get(ppto) if ppto else None,
        )
        comparaciones["mes_actual_vs_anterior"] = construir_comparacion(
            "mes_actual_vs_anterior",
            "Mes Actual vs Mes Anterior",
            f"Evolución de {etiqueta_mes(periodo)} frente a "
            f"{etiqueta_mes(anterior) if anterior else 's/d'}",
            periodo,
            etiqueta_actual,
            metricas_real[periodo],
            "mes_anterior",
            catalogo,
            anterior,
            f"Real {etiqueta_mes(anterior)}" if anterior else None,
            metricas_real.get(anterior) if anterior else None,
            datos_real[periodo],
            datos_real.get(anterior) if anterior else None,
        )
        comparaciones["mes_actual_vs_ano_anterior"] = construir_comparacion(
            "mes_actual_vs_ano_anterior",
            "Mes Actual vs Mismo Mes Año Anterior",
            f"Variación interanual de {etiqueta_mes(periodo)}",
            periodo,
            etiqueta_actual,
            metricas_real[periodo],
            "ano_anterior",
            catalogo,
            ano_anterior,
            f"Real {etiqueta_mes(ano_anterior)}" if ano_anterior else None,
            metricas_real.get(ano_anterior) if ano_anterior else None,
            datos_real[periodo],
            datos_real.get(ano_anterior) if ano_anterior else None,
        )

        vistas[periodo] = {
            "periodo": periodo,
            "etiqueta": etiqueta_mes(periodo),
            "periodo_presupuesto": ppto,
            "comparaciones": comparaciones,
        }

    # Comparativos del período por defecto (para validaciones y metadatos).
    periodo_anterior = desplazar_mes(periodo_actual, -1)
    periodo_anterior = periodo_anterior if periodo_anterior in datos_real else None
    periodo_ano_anterior = desplazar_mes(periodo_actual, -12)
    periodo_ano_anterior = (
        periodo_ano_anterior if periodo_ano_anterior in datos_real else None
    )
    periodo_ppto = periodo_actual if periodo_actual in datos_ppto else None

    # Validaciones de cuadratura de los períodos del mes por defecto.
    validaciones: Dict[str, Any] = {}
    fuentes = (
        (periodo_actual, "real", datos_real[periodo_actual]["saldos"]),
        (periodo_actual, "presupuesto",
         datos_ppto[periodo_actual]["saldos"] if periodo_actual in datos_ppto else None),
        (periodo_anterior, "real",
         datos_real[periodo_anterior]["saldos"] if periodo_anterior else None),
        (periodo_ano_anterior, "real",
         datos_real[periodo_ano_anterior]["saldos"] if periodo_ano_anterior else None),
    )
    for periodo, escenario, saldos in fuentes:
        if not periodo or saldos is None:
            continue
        clave = f"{periodo}|{escenario}"
        resultado = validar_periodo(saldos)
        validaciones[clave] = resultado
        if not resultado["ok"]:
            advertir(
                f"Cuadratura: {resultado['fallidos']} control(es) fallidos en "
                f"{periodo} ({escenario})."
            )

    # Serie histórica compacta para gráficos de tendencia.
    campos_serie = (
        "ventas", "margen_contribucion", "margen_contribucion_pct",
        "ebitda", "ebitda_pct", "utilidad_neta", "caja_bancos", "nof",
        "nof_clp", "flujo_operacional", "flujo_libre_caja",
        "dio", "dso", "dpo", "cce",
    )
    serie_real = [
        {"periodo": periodo, **{campo: metricas_real[periodo].get(campo) for campo in campos_serie}}
        for periodo in periodos_real
    ]
    serie_ppto = [
        {"periodo": periodo, **{campo: metricas_ppto[periodo].get(campo) for campo in campos_serie}}
        for periodo in periodos_ppto
    ]

    periodos_por_anio: Dict[str, List[str]] = {}
    for periodo in periodos_disponibles:
        anio, mes = periodo.split("-")
        periodos_por_anio.setdefault(anio, []).append(mes)

    return {
        "meta": {
            "version": VERSION,
            "generado_en": datetime.now().astimezone().isoformat(timespec="seconds"),
            "empresa": empresas.get(periodo_actual, ""),
            "moneda": "CLP",
            "periodo_actual": periodo_actual,
            "etiqueta_actual": etiqueta_mes(periodo_actual),
            "periodo_anterior": periodo_anterior,
            "periodo_ano_anterior": periodo_ano_anterior,
            "periodo_presupuesto": periodo_ppto,
            "periodos_disponibles": periodos_disponibles,
            "periodos_por_anio": periodos_por_anio,
            "archivos_procesados": {
                "real": len(periodos_real),
                "presupuesto": len(periodos_ppto),
                "total": len(periodos_real) + len(periodos_ppto),
            },
            "advertencias": list(ADVERTENCIAS),
            "nota_formato": (
                "Los montos están en CLP; los porcentajes y ratios se expresan como "
                "fracción (0.42 = 42 %)."
            ),
        },
        "validaciones": validaciones,
        "series": {"real": serie_real, "presupuesto": serie_ppto},
        "catalogo_cuentas": catalogo,
        "periodos": vistas,
    }


def imprimir_resumen(datos: Dict[str, Any], ruta_salida: Path) -> None:
    meta = datos["meta"]
    print("=" * 78)
    print("PROCESAMIENTO EEFF — DASHBOARD DIRECTORIO")
    print("=" * 78)
    print(f"Empresa            : {meta['empresa'] or 's/d'}")
    print(f"Período analizado  : {meta['periodo_actual']} ({meta['etiqueta_actual']})")
    print(f"Comparativo mes    : {meta['periodo_anterior'] or 's/d'}")
    print(f"Comparativo año    : {meta['periodo_ano_anterior'] or 's/d'}")
    print(f"Archivos leídos    : {meta['archivos_procesados']['total']} "
          f"({meta['archivos_procesados']['real']} Real / "
          f"{meta['archivos_procesados']['presupuesto']} Presupuesto)")
    disponibles = meta["periodos_disponibles"]
    print(f"Períodos cargados  : {len(disponibles)} "
          f"({disponibles[0]} a {disponibles[-1]})")

    vista = datos["periodos"][meta["periodo_actual"]]
    for clave, comparacion in vista["comparaciones"].items():
        print("-" * 78)
        print(f"[{comparacion['titulo']}]")
        if not comparacion["disponible"]:
            print(f"  Sin datos: {comparacion['motivo']}")
            continue

        etiqueta_cmp = comparacion["periodo_comparativo_etiqueta"] or "s/d"
        for kpi in comparacion["kpis"]:
            if kpi["unidad"] == "RATIO":
                principal = fmt_ratio(kpi["valor"])
                referencia = fmt_ratio(kpi["comparativo"])
            elif kpi["unidad"] == "PCT":
                principal = _miles(kpi["valor"], 1) + "%"
                referencia = _miles(kpi["comparativo"], 1) + "%"
            elif kpi["unidad"] == "DIAS":
                principal = fmt_dias(kpi["valor"])
                referencia = fmt_dias(kpi["comparativo"])
            else:
                principal = fmt_clp(kpi["valor"])
                referencia = fmt_clp(kpi["comparativo"])

            detalle = ""
            if kpi.get("valor_pct") is not None:
                detalle = fmt_pct(kpi["valor_pct"])

            delta = kpi["delta_pct"]
            if delta is None:
                variacion, flecha = "s/d", ""
            else:
                variacion = ("+" if delta > 0 else "") + _miles(delta, 1) + "%"
                flecha = "▲" if delta > 0 else "▼" if delta < 0 else "="

            print(f"  {kpi['titulo']:<22}{principal:>18} {detalle:<9} vs "
                  f"{referencia:>18}  {variacion:>9} {flecha}   ({etiqueta_cmp})")

        niveles = {"critico": 0, "advertencia": 0, "ok": 0}
        for alerta in comparacion["alertas"]:
            niveles[alerta["nivel"]] = niveles.get(alerta["nivel"], 0) + 1
        print(f"  Alertas: {niveles['critico']} críticas, {niveles['advertencia']} "
              f"advertencias, {niveles['ok']} informativas")

    print("-" * 78)
    fallidas = [f"{clave}: {valor['fallidos']}"
                for clave, valor in datos["validaciones"].items() if not valor["ok"]]
    print(f"Validaciones       : {len(datos['validaciones'])} períodos; "
          f"{'todas OK' if not fallidas else 'con fallas -> ' + '; '.join(fallidas)}")
    advertencias = meta["advertencias"]
    if advertencias:
        print(f"Advertencias       : {len(advertencias)}")
        for advertencia in advertencias[:10]:
            print(f"  - {advertencia}")
        if len(advertencias) > 10:
            print(f"  ... y {len(advertencias) - 10} más (ver JSON).")
    else:
        print("Advertencias       : ninguna")

    tamano_kb = ruta_salida.stat().st_size / 1024 if ruta_salida.exists() else 0
    print("-" * 78)
    print(f"[OK] JSON generado: {ruta_salida}  ({tamano_kb:.1f} KB)")
    print("=" * 78)


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = parsear_argumentos(argv)
    carpeta = argumentos.eeff.expanduser().resolve()
    ruta_salida = (argumentos.salida or (carpeta / JSON_DEFECTO.name)).expanduser().resolve()

    if not carpeta.is_dir():
        print(f"[ERROR] No existe la carpeta de EEFF: {carpeta}", file=sys.stderr)
        return 1

    # Período por defecto: el mes más reciente con datos Real.
    if argumentos.periodo:
        periodo_actual = argumentos.periodo
        if not re.fullmatch(r"\d{4}-\d{2}", periodo_actual):
            print("[ERROR] --periodo debe tener formato YYYY-MM.", file=sys.stderr)
            return 1
    else:
        disponibles = sorted(
            coincidencia.group(2)
            for ruta in carpeta.glob("EEFF_REAL_*.csv")
            if (coincidencia := PATRON_ARCHIVO.match(ruta.name))
        )
        if not disponibles:
            print(f"[ERROR] No hay archivos EEFF_REAL_*.csv en {carpeta}", file=sys.stderr)
            return 1
        periodo_actual = disponibles[-1]

    try:
        datos = construir_salida(periodo_actual, carpeta)
    except (ValueError, FileNotFoundError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1

    # Escritura atómica: se escribe un temporal y se reemplaza al final.
    ruta_salida.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta_salida.with_name(ruta_salida.name + ".tmp")
    with temporal.open("w", encoding="utf-8", newline="\n") as archivo:
        json.dump(datos, archivo, ensure_ascii=False, indent=2, allow_nan=False)
        archivo.write("\n")
    temporal.replace(ruta_salida)

    if not argumentos.silencioso:
        imprimir_resumen(datos, ruta_salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
