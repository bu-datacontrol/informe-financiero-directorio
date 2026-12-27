#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
generar_html.py
===============
Genera `informe_final.html` (el tablero interactivo) y un PDF por período.

* La interfaz y los cálculos del tablero están en `plantilla_tablero.html`
  (HTML, CSS y JavaScript en un solo archivo, sin librerías externas).
* Este script lee los CSV de `EEFF/`, toma solo las cuentas de detalle y las
  incrusta en la plantilla como datos de ejemplo. Los subtotales no se copian:
  el tablero los recalcula, y `agente/verificar_informe.py html` comprueba que
  coincidan con los que informa el ERP.
* Los PDF quedan en `informes/`; el tablero enlaza el del mes seleccionado.

Uso
---
    python generar_html.py
    python generar_html.py --sin-pdf
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from procesar_datos import extraer_datos, leer_eeff, leer_metadatos

BASE_DIR = Path(__file__).resolve().parent
DATOS_DEFECTO = BASE_DIR / "EEFF" / "datos_procesados.json"
SALIDA_DEFECTO = BASE_DIR / "informe_final.html"
PLANTILLA = BASE_DIR / "plantilla_tablero.html"
MARCA = "/*DATOS*/null"

# Grupo del CSV -> rubro del tablero.
RUBRO_EERR = {
    "Ingresos": "Ingresos",
    "Costos variables": "Costos variables",
    "Costos fijos": "Costos fijos y gastos operacionales",
    "Gastos operacionales": "Costos fijos y gastos operacionales",
    "Depreciación": "Depreciación",
    "Resultado financiero": "Resultado financiero",
    "Impuestos": "Impuestos",
}
# En el tablero los ingresos y los gastos se guardan en positivo y el signo lo
# da la naturaleza de la cuenta. El CSV trae los gastos en negativo.
ES_INGRESO = re.compile(r"^(ventas|ingresos|otros ingresos)", re.IGNORECASE)


def rubro_balance(codigo: str) -> str:
    if codigo < "2":
        return "Activo Corriente" if codigo < "12" else "Activo No Corriente"
    if codigo < "3":
        return "Pasivo Corriente"
    return "Pasivo No Corriente" if codigo < "4" else "Patrimonio"


def leer_cuentas(carpeta: Path, periodos: List[str]) -> Dict[str, Any]:
    """Lee los CSV y arma {emp, c: [cuentas], d: {R|P: {periodo: {codigo: valor}}}}."""
    cuentas: Dict[str, Dict[str, str]] = {}
    datos: Dict[str, Dict[str, Dict[str, int]]] = {"R": {}, "P": {}}
    empresa = ""
    for clave, escenario in (("R", "REAL"), ("P", "PRESUPUESTO")):
        for periodo in periodos:
            ruta = carpeta / f"EEFF_{escenario}_{periodo}.csv"
            if not ruta.is_file():
                continue
            empresa = empresa or leer_metadatos(ruta).get("Empresa", "")
            leido = extraer_datos(leer_eeff(ruta), ruta)
            mes: Dict[str, int] = {}
            for estado, codigo in leido["orden"]:
                meta = leido["cuentas"][(estado, codigo)]
                if estado == "Flujo de Caja" or meta["tipo"] != "Detalle":
                    continue
                es_eerr = estado == "EERR"
                interno = ("E" if es_eerr else "B") + codigo
                valor = round(leido["saldos"][(estado, codigo)])
                if es_eerr and not ES_INGRESO.match(meta["cuenta"]):
                    valor = -valor
                mes[interno] = valor
                cuentas.setdefault(interno, {
                    "c": interno,
                    "r": RUBRO_EERR[meta["grupo"]] if es_eerr else rubro_balance(codigo),
                    "n": meta["cuenta"],
                })
            datos[clave][periodo] = mes
    return {"emp": empresa, "c": list(cuentas.values()), "d": datos}


def parsear_argumentos(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Genera el tablero interactivo y un PDF por período."
    )
    parser.add_argument("--datos", type=Path, default=DATOS_DEFECTO)
    parser.add_argument("--salida", type=Path, default=SALIDA_DEFECTO)
    parser.add_argument("--sin-pdf", action="store_true", help="No genera los PDF.")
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
    periodos = datos["meta"].get("periodos_disponibles") or []

    plantilla = PLANTILLA.read_text(encoding="utf-8")
    if plantilla.count(MARCA) != 1:
        print(f"[ERROR] {PLANTILLA.name} no tiene la marca {MARCA}.", file=sys.stderr)
        return 1
    incrustado = leer_cuentas(datos_ruta.parent, periodos)

    if not argumentos.sin_pdf:
        try:
            from generar_pdf import construir_pdf
            from insights import analizar

            carpeta_pdf = salida.parent / "informes"
            carpeta_pdf.mkdir(parents=True, exist_ok=True)
            for periodo in periodos:
                (carpeta_pdf / f"informe_directorio_{periodo}.pdf").write_bytes(
                    construir_pdf(datos, periodo, analizar(incrustado, periodo))
                )
        except Exception as error:  # pragma: no cover
            print(f"[ERROR] No se pudieron generar los PDF ({error}).", file=sys.stderr)
            return 1

    # "<" se escapa para que ningún texto de los CSV pueda cerrar el <script>.
    texto = json.dumps(incrustado, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    salida.parent.mkdir(parents=True, exist_ok=True)
    salida.write_text(plantilla.replace(MARCA, "/*DATOS*/" + texto), encoding="utf-8", newline="\n")

    print(f"Empresa  : {incrustado['emp'] or 's/d'}")
    print(f"Meses    : {len(incrustado['d']['R'])} Real y {len(incrustado['d']['P'])} Presupuesto")
    print(f"PDF      : {'no generados' if argumentos.sin_pdf else len(periodos)}")
    print(f"[OK] Tablero generado: {salida} ({salida.stat().st_size / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
