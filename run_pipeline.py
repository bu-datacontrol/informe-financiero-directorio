#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
run_pipeline.py
===============
Ejecuta el cierre mensual completo, con los mismos 5 pasos que sigue el agente
(ver agente/SKILL.md), en Windows, macOS o Linux:

  1. Detecta el período más reciente en EEFF/ (REAL y PRESUPUESTO deben existir).
  2. Calcula los KPIs  -> EEFF/datos_procesados.json
  3. QC del JSON (estructura + cruce numérico contra los CSV).
  4. Genera el HTML y un PDF por período -> informes/
  5. QC final del HTML y de los PDF; copia el informe a index.html (GitHub Pages).

Si un paso falla, el pipeline se detiene y no publica un informe parcial.

Uso:
    python run_pipeline.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
QC = RAIZ / "agente" / "verificar_informe.py"
JSON = RAIZ / "EEFF" / "datos_procesados.json"
INFORMES = RAIZ / "informes"
HTML = INFORMES / "informe_final.html"


def paso(titulo: str, comando: list[str]) -> str:
    print(f"\n>>> {titulo}")
    resultado = subprocess.run(
        [sys.executable, *comando], cwd=RAIZ, capture_output=True, text=True,
        encoding="utf-8",
    )
    print(resultado.stdout.rstrip())
    if resultado.stderr.strip():
        print(resultado.stderr.rstrip())
    if resultado.returncode != 0:
        print(f"\n[ERROR] Falló el paso: {titulo}. No se publica el informe.")
        sys.exit(resultado.returncode)
    return resultado.stdout


def main() -> None:
    salida = paso("1/5 Detectar período", [str(QC), "detectar", "--eeff", "EEFF"])
    encontrado = re.search(r"PERIODO=(\d{4}-\d{2})", salida)
    if not encontrado:
        print("[ERROR] No se pudo leer el período detectado.")
        sys.exit(1)
    periodo = encontrado.group(1)

    paso("2/5 Calcular KPIs", ["procesar_datos.py", "--periodo", periodo])
    paso("3/5 QC del JSON", [str(QC), "json", "--eeff", "EEFF", "--periodo", periodo,
                             "--json", str(JSON)])

    INFORMES.mkdir(exist_ok=True)
    for viejo in INFORMES.glob("informe_directorio_*.pdf"):
        viejo.unlink()
    paso("4/5 Generar HTML y PDF", ["generar_html.py", "--salida", str(RAIZ / "informe_final.html")])
    shutil.move(str(RAIZ / "informe_final.html"), HTML)

    paso("5/5 QC final", [str(QC), "html", "--periodo", periodo, "--json", str(JSON),
                          "--html", str(HTML), "--pdf-dir", str(INFORMES)])
    shutil.copyfile(HTML, RAIZ / "index.html")
    print(f"\n[OK] Cierre {periodo} listo: index.html + informes/informe_directorio_*.pdf")


if __name__ == "__main__":
    main()
