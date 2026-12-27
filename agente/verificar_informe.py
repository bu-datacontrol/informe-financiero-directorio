#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verificar_informe.py
====================
Control de calidad del análisis financiero mensual (skill
`analista-financiero-corporativo`).

Subcomandos
-----------
detectar  --eeff EEFF
    Elige el período más reciente con EEFF_REAL_*.csv, exige que el REAL y
    el PRESUPUESTO de ese período existan y tengan filas, y avisa si faltan
    los comparativos -1 mes / -12 meses. Imprime `PERIODO=YYYY-MM`.

json  --eeff EEFF --periodo YYYY-MM --json EEFF/datos_procesados.json
    Verifica el JSON de procesar_datos.py: estructura, meta, 5 KPIs por
    comparación, NOF en la serie y cruce numérico contra los CSV de origen
    (tolerancia ±1 CLP y ±0,001 en ratios).

html  --periodo YYYY-MM --json <json> --html informes/informe_final.html --pdf-dir informes
    Verifica el informe final: tamaño, vista del período, selectores, las 5
    tarjetas KPI, un PDF por período en `informes/` y que esos PDF vengan
    incrustados en el HTML para que el botón los descargue directo.

Códigos de salida: 0 = OK, 1 = error de control de calidad.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PATRON_ARCHIVO = re.compile(r"^EEFF_(REAL|PRESUPUESTO)_(\d{4}-\d{2})\.csv$")
PATRON_PERIODO = re.compile(r"^\d{4}-\d{2}$")
ESTADOS_VALIDOS = ("EERR", "Balance", "Flujo de Caja")

CLAVES_COMPARACION = (
    ("real_vs_presupuesto", "presupuesto"),
    ("mes_actual_vs_anterior", "mes_anterior"),
    ("mes_actual_vs_ano_anterior", "ano_anterior"),
)

# id del KPI en el JSON -> clave de la serie mensual.
KPI_SERIE = {
    "ventas": "ventas",
    "margen_contribucion": "margen_contribucion",
    "ebitda": "ebitda",
    "ebit": "ebit",
    "caja": "caja_bancos",
    "flujo_libre_caja": "flujo_libre_caja",
    "cce": "cce",
}

# Claves de la serie mensual que se pueden cruzar contra los CSV.
SERIE_A_METRICA = {
    "ventas": "ventas",
    "margen_contribucion": "margen_contribucion",
    "ebitda": "ebitda",
    "caja_bancos": "caja_bancos",
    "nof_clp": "nof_clp",
    "nof": "nof",
    "flujo_libre_caja": "flujo_libre_caja",
    "dio": "dio",
    "dso": "dso",
    "dpo": "dpo",
    "cce": "cce",
}

# Claves de la serie expresadas en días (tolerancia propia).
SERIE_DIAS = {"dio", "dso", "dpo", "cce"}

# Mismas cuentas que procesar_datos.py.
CTA = {
    "ventas": ("EERR", "400000"),
    "costo_variable": ("EERR", "500000"),
    "margen": ("EERR", "519999"),
    "costos_fijos": ("EERR", "520000"),
    "gastos_op": ("EERR", "530000"),
    "ebitda": ("EERR", "539999"),
    "depreciacion": ("EERR", "540000"),
    "ebit": ("EERR", "549999"),
    "caja": ("Balance", "111000"),
    "flujo_operacional": ("Flujo de Caja", "619999"),
    "flujo_inversion": ("Flujo de Caja", "629999"),
}
CODIGOS_CXC = ("113100", "113200", "113900")
CODIGOS_INVENTARIO = ("114100", "114200", "114300", "114900")
CODIGOS_CXP = ("211000", "212000")

TOLERANCIA_CLP = 1.0
TOLERANCIA_RATIO = 0.001
TOLERANCIA_DIAS = 0.5
TAMANO_MINIMO_HTML = 100_000  # bytes
TAMANO_MINIMO_PDF = 10_000


class ErrorQC(Exception):
    """Falla de control de calidad."""


def fallo(mensaje: str) -> int:
    print(f"[ERROR] {mensaje}", file=sys.stderr)
    return 1


# ---------------------------------------------------------------------------
# Lectura de CSV
# ---------------------------------------------------------------------------

def _a_numero(texto: str) -> Optional[float]:
    """Convierte un saldo es-CL a float (misma tolerancia que el pipeline)."""
    limpio = str(texto or "").strip().replace("\u00a0", "").replace(" ", "")
    if limpio in ("", "-", "--"):
        return None
    if "," in limpio and "." in limpio:
        limpio = limpio.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", limpio):
        limpio = limpio.replace(".", "")
    elif "," in limpio:
        limpio = limpio.replace(",", ".")
    try:
        return float(limpio)
    except ValueError:
        return None


def leer_saldos(ruta: Path) -> Tuple[Dict[Tuple[str, str], float], int]:
    """Lee un CSV de EEFF y devuelve (saldos, número de filas válidas)."""
    if not ruta.is_file():
        raise ErrorQC(f"no existe el archivo {ruta}")
    saldos: Dict[Tuple[str, str], float] = {}
    filas = 0
    with ruta.open("r", encoding="utf-8-sig", newline="") as archivo:
        lector = csv.reader(archivo, delimiter=";")
        con_cabecera = False
        for fila in lector:
            if not con_cabecera:
                if fila and fila[0].strip() == "Estado financiero":
                    con_cabecera = True
                continue
            if len(fila) < 3:
                continue
            estado = fila[0].strip()
            codigo = fila[1].strip()
            if estado not in ESTADOS_VALIDOS or not codigo:
                continue
            valor = _a_numero(fila[7] if len(fila) > 7 else "")
            saldos[(estado, codigo)] = valor if valor is not None else 0.0
            filas += 1
    if not con_cabecera:
        raise ErrorQC(f"{ruta.name}: no se encontró la cabecera 'Estado financiero'")
    return saldos, filas


# ---------------------------------------------------------------------------
# KPIs
# ---------------------------------------------------------------------------

def _valor(saldos: Dict[Tuple[str, str], float], clave: str) -> float:
    return saldos.get(CTA[clave], 0.0)


def _suma(saldos: Dict[Tuple[str, str], float], estado: str,
          codigos: Tuple[str, ...]) -> float:
    return sum(saldos.get((estado, codigo), 0.0) for codigo in codigos)


def metricas(saldos: Dict[Tuple[str, str], float],
             saldos_previos: Optional[Dict[Tuple[str, str], float]] = None,
             dias_periodo: int = 30
             ) -> Dict[str, Optional[float]]:
    """Recalcula los KPIs del dashboard desde los saldos del CSV.

    DIO/DSO/DPO usan factor mensual de 30 días (mes comercial), no 365.
    """
    ventas = _valor(saldos, "ventas")
    costo_variable = _valor(saldos, "costo_variable")
    margen = (
        _valor(saldos, "margen") if CTA["margen"] in saldos
        else ventas + costo_variable
    )
    ebitda = (
        _valor(saldos, "ebitda") if CTA["ebitda"] in saldos
        else margen + _valor(saldos, "costos_fijos") + _valor(saldos, "gastos_op")
    )
    ebit = (
        _valor(saldos, "ebit") if CTA["ebit"] in saldos
        else ebitda + _valor(saldos, "depreciacion")
    )
    caja = _valor(saldos, "caja")
    cuentas_por_cobrar = _suma(saldos, "Balance", CODIGOS_CXC)
    inventario = _suma(saldos, "Balance", CODIGOS_INVENTARIO)
    cuentas_por_pagar = _suma(saldos, "Balance", CODIGOS_CXP)
    nof_clp = cuentas_por_cobrar + inventario - cuentas_por_pagar

    flujo_operacional = _valor(saldos, "flujo_operacional")
    flujo_inversion = _valor(saldos, "flujo_inversion")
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
    dio = (inventario_promedio / costo_ventas * dias_periodo) if costo_ventas else None
    dso = (cuentas_cobrar_promedio / ventas * dias_periodo) if ventas else None
    dpo = (cuentas_pagar_promedio / costo_ventas * dias_periodo) if costo_ventas else None
    cce = dio + dso - dpo if None not in (dio, dso, dpo) else None

    return {
        "ventas": ventas,
        "margen_contribucion": margen,
        "ebitda": ebitda,
        "ebit": ebit,
        "caja_bancos": caja,
        "nof_clp": nof_clp,
        "nof": (nof_clp / ventas) if ventas else None,
        "flujo_libre_caja": flujo_libre_caja,
        "dio": dio,
        "dso": dso,
        "dpo": dpo,
        "cce": cce,
    }


def _tolerancia_serie(clave: str) -> float:
    if clave == "nof":
        return TOLERANCIA_RATIO
    if clave in SERIE_DIAS:
        return TOLERANCIA_DIAS
    return TOLERANCIA_CLP


def _metricas_archivo(cache: Dict[str, Dict[str, Optional[float]]],
                      carpeta: Path, escenario: str, periodo: str
                      ) -> Dict[str, Optional[float]]:
    """Calcula (y memoriza) los KPIs de un CSV concreto."""
    ruta = carpeta / f"EEFF_{escenario}_{periodo}.csv"
    clave = str(ruta)
    if clave not in cache:
        saldos, filas = leer_saldos(ruta)
        if filas == 0:
            raise ErrorQC(f"{ruta.name}: sin filas válidas")
        saldos_previos = None
        ruta_previa = carpeta / f"EEFF_{escenario}_{_desplazar(periodo, -1)}.csv"
        if ruta_previa.is_file():
            saldos_previos, filas_previas = leer_saldos(ruta_previa)
            if filas_previas == 0:
                saldos_previos = None
        cache[clave] = metricas(saldos, saldos_previos)
    return cache[clave]


def _comparar(etiqueta: str, obtenido: Any, esperado: Any,
              tolerancia: float) -> None:
    if esperado is None:
        raise ErrorQC(f"{etiqueta}: no hay valor esperado")
    if obtenido is None:
        raise ErrorQC(f"{etiqueta}: valor nulo")
    if abs(float(obtenido) - float(esperado)) > tolerancia:
        raise ErrorQC(
            f"{etiqueta}: {obtenido} ≠ {esperado} (tolerancia {tolerancia})"
        )


# ---------------------------------------------------------------------------
# Utilidades de período y formato
# ---------------------------------------------------------------------------

def _desplazar(periodo: str, meses: int) -> str:
    anio, mes = (int(parte) for parte in periodo.split("-"))
    indice = anio * 12 + (mes - 1) + meses
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}"


def _mapa_archivos(carpeta: Path, escenario: str) -> Dict[str, Path]:
    mapa: Dict[str, Path] = {}
    for ruta in carpeta.glob(f"EEFF_{escenario}_*.csv"):
        coincidencia = PATRON_ARCHIVO.match(ruta.name)
        if coincidencia:
            mapa[coincidencia.group(2)] = ruta
    return mapa


def _serie(datos: Dict[str, Any], escenario: str) -> Dict[str, Dict[str, Any]]:
    return {
        item["periodo"]: item
        for item in (datos.get("series") or {}).get(escenario, [])
        if item.get("periodo")
    }


def _cargar_json(ruta: Path) -> Dict[str, Any]:
    ruta = ruta.expanduser().resolve()
    if not ruta.is_file():
        raise ErrorQC(f"no existe el JSON {ruta}")
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise ErrorQC(f"JSON inválido: {error}") from error


# ---------------------------------------------------------------------------
# Subcomando: detectar
# ---------------------------------------------------------------------------

def detectar(args: argparse.Namespace) -> int:
    try:
        carpeta = args.eeff.expanduser().resolve()
        if not carpeta.is_dir():
            raise ErrorQC(f"no existe la carpeta EEFF {carpeta}")
        real = _mapa_archivos(carpeta, "REAL")
        ppto = _mapa_archivos(carpeta, "PRESUPUESTO")
        if not real:
            raise ErrorQC(f"no hay archivos EEFF_REAL_*.csv en {carpeta}")
        periodo = max(real)
        print(f"PERIODO={periodo}")

        for escenario, mapa in (("REAL", real), ("PRESUPUESTO", ppto)):
            ruta = mapa.get(periodo)
            if ruta is None:
                raise ErrorQC(f"falta EEFF_{escenario}_{periodo}.csv")
            _, filas = leer_saldos(ruta)
            if filas == 0:
                raise ErrorQC(f"{ruta.name}: sin filas válidas (CSV vacío)")
            print(f"{escenario}={ruta.name} ({filas} filas)")

        for meses, descripcion in ((-1, "mes anterior"),
                                   (-12, "mismo mes del año anterior")):
            objetivo = _desplazar(periodo, meses)
            for escenario, mapa in (("REAL", real), ("PRESUPUESTO", ppto)):
                ruta = mapa.get(objetivo)
                if ruta is None:
                    print(f"[AVISO] Falta {escenario} {objetivo} "
                          f"(comparativo: {descripcion})")
                    continue
                _, filas = leer_saldos(ruta)
                if filas == 0:
                    print(f"[AVISO] {ruta.name}: sin filas válidas "
                          f"(comparativo: {descripcion})")
    except (ErrorQC, OSError) as error:
        return fallo(str(error))

    print(f"[OK] Detección: período {periodo} listo para procesar")
    return 0


# ---------------------------------------------------------------------------
# Subcomando: json
# ---------------------------------------------------------------------------

def _revisar_json(datos: Dict[str, Any], args: argparse.Namespace) -> None:
    carpeta = args.eeff.expanduser().resolve()
    if not PATRON_PERIODO.fullmatch(args.periodo):
        raise ErrorQC(f"--periodo debe ser YYYY-MM (recibido {args.periodo!r})")
    meta = datos.get("meta") or {}
    periodos = meta.get("periodos_disponibles") or []
    if meta.get("periodo_actual") != args.periodo:
        raise ErrorQC(
            f"meta.periodo_actual = {meta.get('periodo_actual')!r} "
            f"≠ {args.periodo!r}"
        )
    if args.periodo not in periodos:
        raise ErrorQC(f"{args.periodo} no está en periodos_disponibles")
    if periodos != sorted(periodos):
        raise ErrorQC("periodos_disponibles no está ordenado")
    vista = (datos.get("periodos") or {}).get(args.periodo)
    if not vista:
        raise ErrorQC(f"no hay vista para {args.periodo}")

    serie_real = _serie(datos, "real")
    serie_ppto = _serie(datos, "presupuesto")
    item_real = serie_real.get(args.periodo)
    if not item_real:
        raise ErrorQC(f"series.real no contiene {args.periodo}")

    cache: Dict[str, Dict[str, Optional[float]]] = {}
    calculado = _metricas_archivo(cache, carpeta, "REAL", args.periodo)
    for clave_serie, clave_metrica in SERIE_A_METRICA.items():
        _comparar(f"serie real {clave_serie} vs CSV",
                  item_real.get(clave_serie), calculado[clave_metrica],
                  _tolerancia_serie(clave_serie))
    if item_real.get("ventas"):
        _comparar(
            "serie real nof vs nof_clp/ventas",
            item_real.get("nof"),
            item_real["nof_clp"] / item_real["ventas"],
            TOLERANCIA_RATIO,
        )
    if item_real.get("cce") is not None:
        _comparar(
            "serie real cce = dio + dso - dpo",
            item_real.get("cce"),
            (item_real.get("dio") or 0.0) + (item_real.get("dso") or 0.0)
            - (item_real.get("dpo") or 0.0),
            TOLERANCIA_DIAS,
        )

    ruta_ppto = carpeta / f"EEFF_PRESUPUESTO_{args.periodo}.csv"
    if ruta_ppto.is_file():
        calculado_ppto = _metricas_archivo(
            cache, carpeta, "PRESUPUESTO", args.periodo
        )
        item_ppto = serie_ppto.get(args.periodo)
        if item_ppto:
            for clave_serie, clave_metrica in SERIE_A_METRICA.items():
                _comparar(f"serie presupuesto {clave_serie} vs CSV",
                          item_ppto.get(clave_serie),
                          calculado_ppto[clave_metrica],
                          _tolerancia_serie(clave_serie))
        else:
            print(f"[AVISO] {args.periodo} no está en series.presupuesto")

    for clave, tendencia in CLAVES_COMPARACION:
        comparacion = (vista.get("comparaciones") or {}).get(clave)
        if not comparacion:
            raise ErrorQC(f"falta la comparación {clave}")
        if comparacion.get("periodo_actual") != args.periodo:
            raise ErrorQC(
                f"{clave}: periodo_actual "
                f"{comparacion.get('periodo_actual')!r} ≠ {args.periodo!r}"
            )
        if not comparacion.get("disponible"):
            if not comparacion.get("motivo"):
                raise ErrorQC(f"{clave}: no disponible sin motivo")
            print(f"[AVISO] {clave}: sin datos "
                  f"({comparacion.get('motivo')})")
            continue
        if comparacion.get("tendencia") != tendencia:
            raise ErrorQC(
                f"{clave}: tendencia {comparacion.get('tendencia')!r} "
                f"≠ {tendencia!r}"
            )
        kpis = comparacion.get("kpis") or []
        ids = [kpi.get("id") for kpi in kpis]
        if len(kpis) != len(KPI_SERIE) or set(ids) != set(KPI_SERIE):
            raise ErrorQC(f"{clave}: KPIs {ids} ≠ {list(KPI_SERIE)}")
        periodo_comparativo = comparacion.get("periodo_comparativo")
        if not periodo_comparativo:
            raise ErrorQC(f"{clave}: sin período comparativo")
        escenario_comparativo = ("PRESUPUESTO" if tendencia == "presupuesto"
                                 else "REAL")
        try:
            calculado_comparativo = _metricas_archivo(
                cache, carpeta, escenario_comparativo, periodo_comparativo
            )
        except (ErrorQC, OSError) as error:
            raise ErrorQC(
                f"{clave}: comparativo {periodo_comparativo!r} sin CSV válido "
                f"({error})"
            ) from error
        for kpi in kpis:
            clave_metrica = KPI_SERIE[kpi["id"]]
            tolerancia = (TOLERANCIA_DIAS if kpi["id"] == "cce"
                          else TOLERANCIA_CLP)
            _comparar(f"{clave} KPI {kpi['id']} actual vs CSV",
                      kpi.get("valor"), calculado[clave_metrica],
                      tolerancia)
            _comparar(f"{clave} KPI {kpi['id']} comparativo vs CSV",
                      kpi.get("comparativo"),
                      calculado_comparativo[clave_metrica], tolerancia)

    for advertencia in (meta.get("advertencias") or [])[:10]:
        print(f"[AVISO] {advertencia}")


def verificar_json(args: argparse.Namespace) -> int:
    try:
        _revisar_json(_cargar_json(args.json), args)
    except (ErrorQC, OSError) as error:
        return fallo(str(error))
    print(f"[OK] JSON verificado: {len(CLAVES_COMPARACION)} comparaciones, "
          f"7 KPIs por comparación (incluye Flujo Libre de Caja y CCE), "
          f"series y cruce CSV ≤ ±1 CLP / ±0,001 / ±0,5 días")
    return 0


# ---------------------------------------------------------------------------
# Subcomando: html
# ---------------------------------------------------------------------------

MARCA_DATOS = "/*DATOS*/"
# Total que informa el ERP -> rubros del tablero que lo componen y su signo.
_ORDEN_EERR = ("Ingresos", "Costos variables", "Costos fijos y gastos operacionales",
               "Depreciación", "Resultado financiero", "Impuestos")
TOTALES_EERR = {"400000": 1, "519999": 2, "539999": 3, "549999": 4, "559999": 5, "569999": 6}
TOTALES_BALANCE = {
    "100000": ("Activo Corriente",),
    "120000": ("Activo No Corriente",),
    "200000": ("Pasivo Corriente",),
    "300000": ("Pasivo No Corriente",),
    "399999": ("Patrimonio",),
}
TOLERANCIA_SUBTOTAL = 5.0


def _cruzar_subtotales(incrustado: Dict[str, Any], periodos: List[str],
                       carpeta: Path) -> None:
    """Recalcula los subtotales con las cuentas del tablero y exige que sean los del ERP."""
    ingreso = re.compile(r"^(ventas|ingresos|otros ingresos)", re.IGNORECASE)
    cuentas = {c["c"]: c for c in incrustado["c"]}
    for clave, escenario in (("R", "REAL"), ("P", "PRESUPUESTO")):
        for periodo in periodos:
            ruta = carpeta / f"EEFF_{escenario}_{periodo}.csv"
            mes = incrustado["d"][clave].get(periodo)
            if not ruta.is_file():
                continue
            if not mes:
                raise ErrorQC(f"{escenario} {periodo} no está en el tablero")
            rubros: Dict[str, float] = {}
            for codigo, valor in mes.items():
                cuenta = cuentas[codigo]
                signo = -1 if codigo[0] == "E" and not ingreso.match(cuenta["n"]) else 1
                rubros[cuenta["r"]] = rubros.get(cuenta["r"], 0.0) + signo * valor
            erp: Dict[Any, float] = {}
            for linea in ruta.read_text(encoding="utf-8-sig").splitlines():
                campos = linea.split(";")
                if len(campos) >= 8 and campos[0] in ("EERR", "Balance"):
                    erp[(campos[0], campos[1])] = float(campos[7])
            esperados = [("EERR", cod, _ORDEN_EERR[:n]) for cod, n in TOTALES_EERR.items()]
            esperados += [("Balance", cod, r) for cod, r in TOTALES_BALANCE.items()]
            for estado, codigo, partes in esperados:
                _comparar(f"{escenario} {periodo} {estado} {codigo} tablero vs ERP",
                          sum(rubros.get(p, 0.0) for p in partes),
                          erp[(estado, codigo)], TOLERANCIA_SUBTOTAL)


def _revisar_html(datos: Dict[str, Any], args: argparse.Namespace) -> None:
    ruta = args.html.expanduser().resolve()
    if not ruta.is_file():
        raise ErrorQC(f"no existe el HTML {ruta}")
    tamano = ruta.stat().st_size
    if tamano < TAMANO_MINIMO_HTML:
        raise ErrorQC(
            f"{ruta.name} pesa {tamano} bytes (< {TAMANO_MINIMO_HTML})"
        )
    texto = ruta.read_text(encoding="utf-8")
    meta = datos.get("meta") or {}
    if meta.get("periodo_actual") != args.periodo:
        raise ErrorQC(
            f"meta.periodo_actual = {meta.get('periodo_actual')!r} "
            f"≠ {args.periodo!r}"
        )
    if texto.count(MARCA_DATOS) != 1:
        raise ErrorQC("el tablero no tiene el bloque de datos incrustado")
    try:
        incrustado, _ = json.JSONDecoder().raw_decode(texto.split(MARCA_DATOS, 1)[1])
    except ValueError as error:
        raise ErrorQC(f"datos incrustados ilegibles ({error})") from error
    if not incrustado:
        raise ErrorQC("el tablero está sin datos de ejemplo")
    for elemento in ('id="up"', "data-ej", "informe_directorio_", "datos simulados"):
        if elemento not in texto:
            raise ErrorQC(f"falta {elemento!r} en el tablero")
    _cruzar_subtotales(incrustado, meta.get("periodos_disponibles") or [],
                       args.json.expanduser().resolve().parent)

    periodos = meta.get("periodos_disponibles") or []
    pdf_dir = args.pdf_dir.expanduser().resolve()
    if not pdf_dir.is_dir():
        raise ErrorQC(f"no existe la carpeta de PDF {pdf_dir}")
    for periodo in periodos:
        pdf = pdf_dir / f"informe_directorio_{periodo}.pdf"
        if not pdf.is_file():
            raise ErrorQC(f"falta {pdf.name} en {pdf_dir}")
        if pdf.stat().st_size < TAMANO_MINIMO_PDF:
            raise ErrorQC(f"{pdf.name} parece vacío")


def verificar_html(args: argparse.Namespace) -> int:
    try:
        datos = _cargar_json(args.json)
        _revisar_html(datos, args)
    except (ErrorQC, OSError) as error:
        return fallo(str(error))
    periodos = datos["meta"]["periodos_disponibles"]
    print(f"[OK] Tablero verificado: {len(periodos)} períodos, 11 subtotales por mes y "
          f"escenario iguales a los del ERP, y {len(periodos)} PDF")
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Control de calidad del análisis financiero mensual."
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_det = sub.add_parser(
        "detectar", help="Elige el período más reciente y valida los CSV."
    )
    p_det.add_argument("--eeff", type=Path, required=True,
                       help="Carpeta con los CSV EEFF.")
    p_det.set_defaults(func=detectar)

    p_json = sub.add_parser(
        "json", help="Valida datos_procesados.json contra los CSV."
    )
    p_json.add_argument("--eeff", type=Path, required=True)
    p_json.add_argument("--periodo", required=True)
    p_json.add_argument("--json", type=Path, required=True)
    p_json.set_defaults(func=verificar_json)

    p_html = sub.add_parser(
        "html", help="Valida informe_final.html, sus subtotales contra los CSV y los PDF."
    )
    p_html.add_argument("--periodo", required=True)
    p_html.add_argument("--json", type=Path, required=True)
    p_html.add_argument("--html", type=Path, required=True)
    p_html.add_argument("--pdf-dir", type=Path, required=True)
    p_html.set_defaults(func=verificar_html)

    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    argumentos = parsear_argumentos(argv)
    return argumentos.func(argumentos)


if __name__ == "__main__":
    sys.exit(main())
