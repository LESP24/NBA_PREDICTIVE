"""
Mide el modelo sobre las LINEAS guardadas con resultado (no solo sobre los picks): mucha más muestra. Solo lectura.

    python evaluar_lineas.py 2026-11-25 [--hasta 2026-11-25] [--db ruta_a_picks.db]

Por mercado compara, contra lo que pasó de verdad:
  - P(OVER) del modelo y del mercado frente al % de OVER real (¿está sesgado?)
  - Brier del modelo, del modelo "corregido" (minutos extra + sigma de calibracion.py) y del mercado (menor = mejor)
  - error medio de la proyeccion (real - proyectado) y de los minutos
Las lineas guardadas con USAR_CALIBRACION (version termina en +cal) ya vienen corregidas: se muestran aparte y
no se les vuelve a aplicar la correccion.
"""
import argparse
import math
import sqlite3
from pathlib import Path

import calibracion as C
import parametros as P
import pick_log
from edge_model import probabilidades


def abrir_solo_lectura(ruta):
    return sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)


def _p_over(mercado, mu, sigma, linea):
    po, pu, _ = probabilidades(mu, sigma, linea, P.MERCADOS[mercado]["dist"])
    total = po + pu
    return po / total if total > 0 else 0.5


def p_over_corregida(r):
    """Réplica de minutos extra + sigma de USAR_CALIBRACION (no incluye el recorte por blowout)."""
    bono = C.minutos_extra_calibrado(r["mercado"], r["companeros_out"])
    razon = (r["minutos_proy"] + bono) / r["minutos_proy"]
    sigma = C.sigma_ajustada(r["mercado"], r["sigma"]) * math.sqrt(razon)
    return _p_over(r["mercado"], r["proyeccion"] * razon, sigma, r["linea"])


def _media(xs):
    return sum(xs) / len(xs) if xs else None


def resumir(filas, con_correccion):
    """Estadísticas de un grupo de líneas (las que empatan con la línea, push, no cuentan para OVER/UNDER)."""
    util = [r for r in filas if r["valor_real"] != r["linea"]]
    if not util:
        return None
    y = [1.0 if r["valor_real"] > r["linea"] else 0.0 for r in util]
    pm = [r["prob_modelo_over"] for r in util]
    pj = [r["prob_justa_over"] for r in util]
    brier = lambda ps: _media([(p - o) ** 2 for p, o in zip(ps, y)])
    out = {"n": len(util), "over_real": _media(y), "p_modelo": _media(pm), "p_mercado": _media(pj),
           "brier_modelo": brier(pm), "brier_mercado": brier(pj),
           "err_proy": _media([r["valor_real"] - r["proyeccion"] for r in util]),
           "err_min": _media([r["minutos_real"] - r["minutos_proy"] for r in util
                              if r["minutos_real"] is not None and r["minutos_proy"]]),
           "p_corregida": None, "brier_corregida": None}
    if con_correccion:
        pc = [p_over_corregida(r) for r in util]
        out["p_corregida"], out["brier_corregida"] = _media(pc), brier(pc)
    return out


def evaluar(desde, hasta=None, ruta=None):
    conn = abrir_solo_lectura(ruta or pick_log.DB_PATH)
    conn.row_factory = sqlite3.Row
    filas = conn.execute(
        "SELECT * FROM lineas WHERE fecha BETWEEN ? AND ? AND valor_real IS NOT NULL AND minutos_proy > 0 "
        "AND sigma IS NOT NULL AND proyeccion IS NOT NULL AND prob_modelo_over IS NOT NULL "
        "AND prob_justa_over IS NOT NULL", (desde, hasta or desde)).fetchall()
    conn.close()
    filas = [r for r in filas if r["mercado"] in P.MERCADOS]
    es_cal = lambda r: (r["version"] or "").endswith("+cal")
    grupos = {"sin_calibracion": [r for r in filas if not es_cal(r)], "con_calibracion": [r for r in filas if es_cal(r)]}
    res = {}
    for nombre, g in grupos.items():
        res[nombre] = {"TOTAL": resumir(g, nombre == "sin_calibracion")}
        for m in sorted({r["mercado"] for r in g}):
            res[nombre][m] = resumir([r for r in g if r["mercado"] == m], nombre == "sin_calibracion")
    return res


def _f(x, fmt):
    return "   s/d" if x is None else format(x, fmt)


def imprimir(res, titulo):
    print(f"\n{titulo}")
    print(f"{'mercado':26}{'n':>5} {'OVER real':>9} {'P modelo':>9} {'corregida':>9} {'P merc.':>8} |"
          f" {'Brier mod':>9} {'corregida':>9} {'mercado':>8} | {'err proy':>8} {'err min':>7}")
    for m, r in res.items():
        if r is None:
            continue
        print(f"{m:26}{r['n']:>5} {r['over_real'] * 100:>8.1f}% {r['p_modelo'] * 100:>8.1f}% "
              f"{_f(None if r['p_corregida'] is None else r['p_corregida'] * 100, '8.1f'):>8}% "
              f"{r['p_mercado'] * 100:>7.1f}% | {r['brier_modelo']:>9.4f} {_f(r['brier_corregida'], '9.4f'):>9} "
              f"{r['brier_mercado']:>8.4f} | {_f(r['err_proy'], '+8.2f'):>8} {_f(r['err_min'], '+7.1f'):>7}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("desde")
    ap.add_argument("--hasta")
    ap.add_argument("--db")
    a = ap.parse_args()
    r = evaluar(a.desde, a.hasta, a.db)
    imprimir(r["sin_calibracion"], f"Líneas SIN calibración ({a.desde} a {a.hasta or a.desde}): la columna 'corregida' es una réplica")
    if r["con_calibracion"]["TOTAL"]:
        imprimir(r["con_calibracion"], "Líneas CON calibración (+cal): el modelo ya viene corregido")
    print("\nBrier: menor es mejor. Si 'mercado' es menor que 'modelo' y 'corregida', el mercado sigue ganando.")