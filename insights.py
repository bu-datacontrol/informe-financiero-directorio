#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
insights.py
===========
Conclusiones y recomendaciones del informe, para el PDF de gerencia.

Son las mismas reglas de la hoja INSIGHTS de `plantilla_tablero.html`: la
ventana es de los últimos 3 meses y se compara contra el presupuesto o, si
falta, contra el año anterior. Si se cambia una regla en un lado, hay que
cambiarla en el otro.

No usa IA: cada conclusión sale de una regla con umbral explícito.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional

from comun import MENOS, desplazar_periodo, miles

ROLES = {
    "CAJA": ("B111000",),
    "OAF": ("B112000",),
    "CXC": ("B113100", "B113200", "B113900"),
    "INV": ("B114100", "B114200", "B114300", "B114900"),
    "CXP": ("B211000", "B212000"),
    "LPA": ("B123100", "B123200"),
    "DCP": ("B218000",),
    "DLP": ("B310000", "B311000"),
    "GF": ("E551000",),
    "IFN": ("E552000",),
    "LG": ("E521000", "E522000", "E523000", "E524000"),
}
SUMABLES = ("VENTAS", "CMV", "MB", "EBITDA", "EBIT", "EBT", "GF", "LG", "IFN", "DET",
            "VA", "VB", "VC", "CA", "CB", "CC")


def _red(valor: float, decimales: int) -> str:
    paso = Decimal(1).scaleb(-decimales)
    return miles(float(Decimal(repr(valor)).quantize(paso, ROUND_HALF_UP)), decimales)


def monto(valor: float) -> str:
    absoluto = abs(valor)
    if absoluto < 0.5:
        return "$0"
    texto = (f"${_red(absoluto / 1e3, 0)} mil" if absoluto < 999_500
             else f"${_red(absoluto / 1e6, 1)} M")
    return (MENOS if valor < 0 else "") + texto


def _pct(valor: float, decimales: int = 1) -> str:
    return (MENOS if valor < 0 else "") + _red(abs(valor) * 100, decimales) + "%"


def _pp(valor: float) -> str:
    return ("+" if valor > 0 else MENOS if valor < 0 else "") + _red(abs(valor) * 100, 1) + " pp"


def _div(a: float, b: float) -> Optional[float]:
    return a / b if b else None


class _Datos:
    def __init__(self, incrustado: Dict[str, Any]) -> None:
        self.d = incrustado["d"]
        self.cuentas = incrustado["c"]

    def rubro(self, mes: Dict[str, int], nombre: str) -> float:
        return sum(mes[c["c"]] for c in self.cuentas if c["r"] == nombre)

    def mes(self, clave: str, periodo: str) -> Dict[str, float]:
        m = self.d[clave][periodo]
        o: Dict[str, float] = {}
        ingresos = sum(
            m[c["c"]] * (1 if c["n"].lower().startswith(("ventas", "ingresos", "otros ingresos")) else -1)
            for c in self.cuentas if c["r"] == "Ingresos"
        )
        financiero = sum(
            m[c["c"]] * (1 if c["n"].lower().startswith(("ventas", "ingresos", "otros ingresos")) else -1)
            for c in self.cuentas if c["r"] == "Resultado financiero"
        )
        o["VENTAS"] = ingresos
        o["CMV"] = self.rubro(m, "Costos variables")
        o["MB"] = ingresos - o["CMV"]
        o["EBITDA"] = o["MB"] - self.rubro(m, "Costos fijos y gastos operacionales")
        o["DEP"] = self.rubro(m, "Depreciación")
        o["EBIT"] = o["EBITDA"] - o["DEP"]
        o["EBT"] = o["EBIT"] + financiero
        o["IMP"] = self.rubro(m, "Impuestos")
        o["DET"] = sum(m[c["c"]] for c in self.cuentas
                       if c["r"] == "Resultado financiero" and "deterioro" in c["n"].lower())
        for rol, codigos in ROLES.items():
            o[rol] = sum(m[k] for k in codigos)
        for i, linea in enumerate("ABC", start=1):
            o["V" + linea], o["C" + linea] = m[f"E41{i}000"], m[f"E51{i}000"]
        anterior = self.d[clave].get(desplazar_periodo(periodo, -1))
        for rol in ("CXC", "INV"):
            previo = sum(anterior[k] for k in ROLES[rol]) if anterior else o[rol]
            o["m" + rol] = (o[rol] + previo) / 2
        o["DF"] = o["DCP"] + o["DLP"]
        return o

    def flujo(self, periodo: str) -> Optional[Dict[str, float]]:
        """Solo lo que usan las reglas: flujo operativo, inversión, deuda y variación."""
        previo = desplazar_periodo(periodo, -1)
        if previo not in self.d["R"]:
            return None
        a, b, o = self.d["R"][periodo], self.d["R"][previo], self.mes("R", periodo)

        def delta(rubros, excluir=(), solo=None) -> float:
            fuera = {k for rol in excluir for k in ROLES[rol]}
            return sum(a[c["c"]] - b[c["c"]] for c in self.cuentas
                       if c["r"] in rubros and c["c"] not in fuera
                       and (solo is None or c["c"] in ROLES[solo]))

        tasa = o["IMP"] / o["EBT"] if o["EBT"] > 0 and o["IMP"] > 0 else 0.27
        activo, largo = ("Activo Corriente",), ("Activo No Corriente",)
        pasivo = ("Pasivo Corriente", "Pasivo No Corriente")
        nof = (-delta(activo, ("CAJA", "OAF")) - delta(largo, solo="LPA")
               + delta(pasivo, ("DCP", "DLP")))
        return {
            "FCO": o["EBIT"] * (1 - tasa) + o["DEP"] + nof,
            "CAPEX": -(delta(largo, ("LPA",)) + o["DEP"] + o["DET"]),
            "DCP": delta(pasivo, solo="DCP"),
            "DLP": delta(pasivo, solo="DLP"),
            "VAR": sum(a[k] - b[k] for k in ROLES["CAJA"]),
        }


def analizar(incrustado: Dict[str, Any], periodo: str, ventana: int = 3) -> Dict[str, Any]:
    """Devuelve {meses, referencia, puente, lectura, insights} del período."""
    datos = _Datos(incrustado)
    real, ppto = datos.d["R"], datos.d["P"]
    meses = [q for q in (desplazar_periodo(periodo, -i) for i in range(ventana - 1, -1, -1))
             if q in real]
    n = len(meses)

    def sumar(filas: List[Dict[str, float]]) -> Dict[str, float]:
        total = dict(filas[-1])
        for k in SUMABLES:
            total[k] = sum(f[k] for f in filas)
        return total

    a = sumar([datos.mes("R", q) for q in meses])
    u = datos.mes("R", meses[-1])
    con_ppto = all(q in ppto for q in meses)
    con_ano = not con_ppto and all(desplazar_periodo(q, -12) in real for q in meses)
    filas_ref = ([datos.mes("P", q) for q in meses] if con_ppto
                 else [datos.mes("R", desplazar_periodo(q, -12)) for q in meses] if con_ano
                 else [])
    rn = "el presupuesto" if con_ppto else "el año anterior"
    rd, rl = "d" + rn, rn.replace("el ", "")
    por = "promedio al mes" if n > 1 else "este mes"
    lista: List[Dict[str, Any]] = []
    puente: List[Dict[str, Any]] = []

    def al_mes(v: float) -> str:
        return monto(v / n)

    def agregar(titulo: str, evidencia: str, recomendacion: str, valor: str,
                unidad: str, anual: float) -> None:
        lista.append({"titulo": titulo, "evidencia": evidencia,
                      "recomendacion": recomendacion, "valor": valor,
                      "unidad": unidad, "orden": anual})

    b: Optional[Dict[str, float]] = None
    if filas_ref:
        b, ub = sumar(filas_ref), filas_ref[-1]
        c, cb = a["CMV"] / a["VENTAS"], b["CMV"] / b["VENTAS"]
        gop, gopb = (x["MB"] - x["EBITDA"] - x["LG"] for x in (a, b))
        efectos = [
            ("Volumen de venta", (a["VENTAS"] - b["VENTAS"]) * (1 - cb), "la menor venta"),
            ("Costo variable %", -a["VENTAS"] * (c - cb),
             "el costo variable, que consume más de cada peso vendido"),
            ("Costos fijos", -(a["LG"] - b["LG"]), "el costo fijo de producción"),
            ("Gastos operac.", -(gop - gopb), "el gasto operacional"),
        ]
        puente = ([{"n": f"EBITDA {'ppto.' if con_ppto else 'año ant.'}", "v": b["EBITDA"], "total": True}]
                  + [{"n": e[0], "v": e[1], "total": False} for e in efectos]
                  + [{"n": "EBITDA real", "v": a["EBITDA"], "total": True}])
        iv, ic = -efectos[0][1], -efectos[1][1]
        lineas = sorted(
            ((x, a["C" + x] / a["V" + x], b["C" + x] / b["V" + x],
              (a["C" + x] / a["V" + x] - b["C" + x] / b["V" + x]) * a["V" + x]) for x in "ABC"),
            key=lambda z: -z[3])
        peor = lineas[0] if lineas[0][3] > 0 else None
        if ic > a["VENTAS"] * 0.003:
            texto = (f"Consume <b>{_pct(c)}</b> de cada peso vendido, contra {_pct(cb)} {rd}: "
                     f"{_pp(c - cb)}. ")
            if iv > b["VENTAS"] * 0.003 and ic > iv:
                texto += f"Pesa más que la menor venta ({al_mes(iv)} al mes). "
            elif iv < -b["VENTAS"] * 0.003:
                cierre = "no alcanza a compensarlo" if ic > -iv else "parte se pierde aquí"
                texto += f"La mayor venta aportó {al_mes(-iv)} al mes, pero {cierre}. "
            if peor:
                texto += (f"La línea que más empeora es la <b>{peor[0]}</b>: su costo directo pasa "
                          f"de {_pct(peor[2])} a {_pct(peor[1])} de su venta.")
            agregar("El costo variable se come el margen", texto,
                    (f"Partir por la línea {peor[0]}: separar" if peor else "Separar")
                    + " precio de compra, mezcla de productos y descuentos. Cada punto recuperado "
                      f"vale {monto(a['VENTAS'] / n * 0.01)} al mes.",
                    MENOS + al_mes(ic), f"de EBITDA, {por}", ic / n * 12)
        if iv > b["VENTAS"] * 0.003:
            texto = (f"Las ventas llegan a <b>{_pct(a['VENTAS'] / b['VENTAS'])}</b> de lo "
                     f"{'presupuestado' if con_ppto else 'vendido el año anterior'}: faltan "
                     f"{al_mes(b['VENTAS'] - a['VENTAS'])} al mes.")
            if n > 1:
                texto += (f" En el período pasan de {monto(datos.mes('R', meses[0])['VENTAS'])} "
                          f"a {monto(u['VENTAS'])}.")
            agregar(f"La venta está bajo {rn}", texto,
                    "Identificar qué clientes y productos explican la brecha antes de bajar precios: "
                    "con el costo actual, un descuento general agravaría el problema de margen.",
                    MENOS + al_mes(iv), f"de EBITDA, {por}", iv / n * 12)
        for efecto, nombre, accion in (
            (efectos[2], "costo fijo de producción",
             "Revisar remuneraciones, mantención y servicios de planta: qué es permanente y qué es de una vez."),
            (efectos[3], "gasto operacional",
             "Revisar qué partidas son recurrentes y congelar las que no se relacionan con la venta."),
        ):
            exceso = -efecto[1]
            if exceso > a["VENTAS"] * 0.003:
                agregar(f"El {nombre} supera lo esperado",
                        f"Está {al_mes(exceso)} al mes sobre {rn}.", accion,
                        MENOS + al_mes(exceso), f"de EBITDA, {por}", exceso / n * 12)
        dso, dsob = (x["mCXC"] / x["VENTAS"] * 30 for x in (u, ub))
        dio, diob = (x["mINV"] / x["CMV"] * 30 for x in (u, ub))
        if dso - dsob > 1 or dio - diob > 1:
            atrapada = (max(0.0, dso - dsob) * u["VENTAS"] + max(0.0, dio - diob) * u["CMV"]) / 30
            agregar("Hay caja atrapada en clientes e inventarios",
                    f"Se cobra en <b>{_red(dso, 1)} días</b> ({rl}: {_red(dsob, 1)} días) y el inventario "
                    f"dura <b>{_red(dio, 1)} días</b> ({rl}: {_red(diob, 1)} días).",
                    "Partir por los clientes vencidos de mayor monto y por los productos de baja rotación. "
                    f"Bajar un día de cobro libera {monto(u['VENTAS'] / 30)}.",
                    monto(atrapada), "de caja, por una vez, si se vuelve a esos días", atrapada)

    costo = _div(a["GF"] / n, a["DF"])
    rinde = _div(a["IFN"] / n, u["OAF"])
    ambos = min(u["OAF"], u["DCP"])
    if costo is not None and rinde is not None and costo > rinde and ambos > a["VENTAS"] / n * 0.1:
        pierde = (costo - rinde) * ambos
        if pierde > a["VENTAS"] / n * 0.001:
            agregar("La deuda cuesta más de lo que rinden las inversiones",
                    f"La deuda cuesta cerca de <b>{_pct(costo, 2)}</b> mensual y los otros activos "
                    f"financieros ({monto(u['OAF'])}) rinden <b>{_pct(rinde, 2)}</b>. Mantener ambos a la "
                    "vez pierde la diferencia.",
                    "Confirmar qué son esos activos y si son líquidos. Si lo son, evaluar prepagar deuda de "
                    f"corto plazo ({monto(u['DCP'])}), revisando antes las comisiones de prepago.",
                    monto(pierde), "de ahorro posible al mes", pierde * 12)

    alza = (a["GF"] - b["GF"]) / n if b else 0.0
    cobertura = _div(a["EBIT"], a["GF"])
    if cobertura is not None and (cobertura < 4 or alza > a["VENTAS"] / n * 0.001):
        agregar("Los intereses presionan el resultado",
                f"Los costos financieros se llevan <b>{_pct(a['GF'] / a['EBIT'])}</b> del EBIT"
                + (f", contra {_pct(b['GF'] / b['EBIT'])} {rd}" if b else "")
                + f". La deuda de corto plazo es {_pct(u['DCP'] / u['DF'])} del total.",
                "Negociar el traspaso de deuda de corto a largo plazo y no financiar capital de trabajo "
                "permanente con deuda de corto plazo.",
                MENOS + monto(alza) if alza > 0 else _red(cobertura, 2) + "x",
                f"de resultado al mes contra {rn}" if alza > 0 else "cobertura de intereses",
                max(0.0, alza) * 12)

    flujos = [f for f in (datos.flujo(q) for q in meses) if f]
    if flujos:
        variacion = sum(f["VAR"] for f in flujos) / len(flujos)
        operativo = sum(f["FCO"] for f in flujos) / len(flujos)
        if variacion < -u["CAJA"] * 0.01:
            genera = operativo > 0
            agregar("La caja baja aunque la operación genera" if genera else "La operación no genera caja",
                    f"La operación {'genera' if genera else 'consume'} {monto(abs(operativo))} al mes"
                    f"{' y aun así la' if genera else ': la'} caja cae {monto(-variacion)}. A este ritmo, "
                    f"el efectivo actual ({monto(u['CAJA'])}) dura <b>{_red(u['CAJA'] / -variacion, 1)} "
                    "meses</b>.",
                    "Fijar una caja mínima y proyectar el flujo por semana. Revisar primero las salidas de "
                    "inversión, que se pueden postergar.",
                    MENOS + monto(-variacion), f"de caja, {por}", -variacion * 12)
        inversion, corta, larga = (sum(f[k] for f in flujos) for k in ("CAPEX", "DCP", "DLP"))
        inversion = -inversion
        if inversion > 0 and corta > a["VENTAS"] / n * 0.03 and larga <= inversion * 0.1:
            cambio = ("bajó " + monto(-larga) if larga < -1e5
                      else "subió solo " + monto(larga) if larga > 1e5 else "casi no cambió")
            agregar("Se financia inversión de largo plazo con deuda corta",
                    f"{'En el período' if n > 1 else 'En el mes'} se invirtieron <b>{monto(inversion)}</b> en "
                    f"activo fijo e intangibles, la deuda de corto plazo subió <b>{monto(corta)}</b> y la de "
                    f"largo plazo {cambio}.",
                    "Negociar un crédito a largo plazo que calce con la vida útil de lo comprado. Mientras "
                    "tanto, postergar la inversión no comprometida.",
                    monto(corta), "más de deuda que vence dentro de un año", corta)

    cobertura_ventas = u["CAJA"] / (a["VENTAS"] / n)
    rinde_caja = _div(a["IFN"] / n, u["CAJA"] + u["OAF"])
    if (cobertura_ventas > 1 and u["CAJA"] > u["DF"] > 0
            and costo is not None and rinde_caja is not None and costo > rinde_caja):
        ahorro = (costo - rinde_caja) * u["DF"]
        agregar("Hay más caja de la que la operación necesita",
                f"La caja ({monto(u['CAJA'])}) equivale a <b>{_red(cobertura_ventas, 1)} meses de venta</b> "
                f"y supera la deuda financiera ({monto(u['DF'])}). Esa deuda cuesta {_pct(costo, 2)} mensual "
                f"y la caja rinde {_pct(rinde_caja, 2)}."
                + (" Es una tasa alta: conviene confirmar qué incluye el gasto por intereses."
                   if costo > 0.015 else ""),
                "Que el Directorio defina una caja mínima y el destino del excedente: prepagar deuda, "
                "invertirlo o distribuirlo. Revisar antes las comisiones de prepago.",
                monto(ahorro), "de ahorro posible al mes si se prepaga la deuda", ahorro * 12)

    if a["DET"] > 0:
        agregar("Hay un deterioro que distorsiona el resultado",
                f"El período incluye <b>{monto(a['DET'])}</b> de deterioro. Sin él, el resultado antes de "
                f"impuesto sería {monto(a['EBT'] + a['DET'])} en vez de {monto(a['EBT'])}.",
                "Informar el resultado con y sin deterioro, y confirmar qué activo se rebajó y si puede "
                "repetirse.", monto(a["DET"]), "no mueve caja", a["DET"])

    lista.sort(key=lambda z: -z["orden"])
    return {"meses": meses, "referencia": rn if b else "", "puente": puente,
            "insights": lista[:9]}
