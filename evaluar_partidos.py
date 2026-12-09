"""
Mide el marcador proyectado contra Vegas y contra lo que pasó de verdad. Solo lectura.

    python evaluar_partidos.py [--desde 2026-11-20] [--hasta 2026-11-30] [--db ruta_a_picks.db]

Usa los partidos guardados con marcador final (python pick_log.py resultados <fecha>). Responde:
  - ¿Quién se equivoca menos en el margen: el modelo o Vegas?
  - Spread: cuando el modelo discrepa de Vegas por X puntos o más y se juega ese lado, ¿cuánto acierta?
    (a -110 se necesita 52.4% para no perder).
  - Total: lo mismo con el over/under.
  - Ganador: ¿acierta el modelo? ¿y el favorito de Vegas?
  - Partidos con muchas bajas frente al resto.
  - AJUSTE POR BAJAS: con los partidos guardados con el ajuste (bajas_marcador.py) compara el marcador SIN y CON
    ajuste contra lo que pasó: error medio del total y del margen (spread) y % de acierto del ganador, separando
    partidos con 0-1 bajas, 2-3 y 4 o más. No usa las líneas de Vegas para nada (solo mide).
Con menos de ~100 partidos todo esto es ruido: sirve para ir viendo, no para decidir.
"""
import argparse
import sqlite3
from pathlib import Path

import pick_log

UMBRALES_SPREAD = (0.0, 2.0, 3.0, 4.0, 5.0)
UMBRALES_TOTAL = (0.0, 2.0, 4.0)
PAGO_110 = 100.0 / 110.0          # ganancia por unidad apostada a -110
BAJAS_MUCHAS = 4                  # bajas sumadas de los dos equipos para llamarlo "muchas bajas"
GRUPOS_BAJAS = (("0-1 bajas", 0, 1), ("2-3 bajas", 2, 3), (f"{BAJAS_MUCHAS}+ bajas", BAJAS_MUCHAS, 10 ** 6))
MIN_PARTIDOS_AJUSTE = 30          # con menos partidos con ajuste no se concluye nada


def abrir_solo_lectura(ruta):
    return sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)


def _resumen(resultados):
    """resultados: lista de 'W' / 'L' / 'P'. Devuelve dict con conteos, % y ROI a -110."""
    w, l, p = (resultados.count(x) for x in ("W", "L", "P"))
    jugados = w + l
    return {"n": len(resultados), "w": w, "l": l, "p": p,
            "pct": w / jugados if jugados else None,
            "roi": (w * PAGO_110 - l) / jugados if jugados else None}


def _lado_spread(f, umbral):
    """'W'/'L'/'P' de jugar el lado que prefiere el modelo contra el spread, o None si no se juega."""
    if f["spread_local"] is None or f["margen_local"] is None:
        return None
    vegas = -f["spread_local"]                       # margen esperado del local según Vegas
    dif = f["margen_local"] - vegas
    if dif == 0 or abs(dif) < umbral:
        return None
    real = f["pts_local_real"] - f["pts_visitante_real"]
    cubre_local = real - vegas                       # > 0: el local cubre
    if cubre_local == 0:
        return "P"
    return "W" if (cubre_local > 0) == (dif > 0) else "L"


def _lado_total(f, umbral):
    if f["linea_total"] is None or f["total"] is None:
        return None
    dif = f["total"] - f["linea_total"]
    if dif == 0 or abs(dif) < umbral:
        return None
    real = f["pts_local_real"] + f["pts_visitante_real"]
    if real == f["linea_total"]:
        return "P"
    return "W" if (real > f["linea_total"]) == (dif > 0) else "L"


def _media(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else None


def evaluar(filas):
    """filas: lista de dicts de la tabla partidos con marcador final. Devuelve un dict con todas las métricas."""
    filas = [f for f in filas if f["pts_local_real"] is not None and f["pts_visitante_real"] is not None
             and f["margen_local"] is not None]
    r = {"n": len(filas)}
    reales = {id(f): f["pts_local_real"] - f["pts_visitante_real"] for f in filas}

    con_spread = [f for f in filas if f["spread_local"] is not None]
    r["n_spread"] = len(con_spread)
    r["mae_modelo"] = _media(abs(f["margen_local"] - reales[id(f)]) for f in con_spread)     # mismos partidos
    r["mae_vegas"] = _media(abs(-f["spread_local"] - reales[id(f)]) for f in con_spread)

    r["spread"] = {u: _resumen([x for x in (_lado_spread(f, u) for f in con_spread) if x]) for u in UMBRALES_SPREAD}
    con_total = [f for f in filas if f["linea_total"] is not None and f["total"] is not None]
    r["n_total"] = len(con_total)
    r["total"] = {u: _resumen([x for x in (_lado_total(f, u) for f in con_total) if x]) for u in UMBRALES_TOTAL}
    r["mae_total_modelo"] = _media(abs(f["total"] - (f["pts_local_real"] + f["pts_visitante_real"])) for f in con_total)
    r["mae_total_vegas"] = _media(abs(f["linea_total"] - (f["pts_local_real"] + f["pts_visitante_real"]))
                                  for f in con_total)

    sin_empate = [f for f in filas if reales[id(f)] != 0 and f["margen_local"] != 0]
    r["ganador_modelo"] = (_media(1.0 if (f["margen_local"] > 0) == (reales[id(f)] > 0) else 0.0
                                  for f in sin_empate), len(sin_empate))
    vegas_fav = [f for f in sin_empate if f["spread_local"] not in (None, 0)]
    r["ganador_vegas"] = (_media(1.0 if (f["spread_local"] < 0) == (reales[id(f)] > 0) else 0.0 for f in vegas_fav),
                          len(vegas_fav))

    grupos = {"muchas": [], "pocas": []}
    for f in con_spread:
        if f["bajas_local"] is None or f["bajas_visitante"] is None:
            continue
        clave = "muchas" if f["bajas_local"] + f["bajas_visitante"] >= BAJAS_MUCHAS else "pocas"
        grupos[clave].append(f)
    r["por_bajas"] = {k: {"n": len(v),
                          "mae_modelo": _media(abs(f["margen_local"] - reales[id(f)]) for f in v),
                          "mae_vegas": _media(abs(-f["spread_local"] - reales[id(f)]) for f in v),
                          "spread": _resumen([x for x in (_lado_spread(f, 0.0) for f in v) if x])}
                      for k, v in grupos.items()}
    return r


def _errores(f, sufijo):
    """(error del total, error del margen, acierto del ganador o None) del marcador `sufijo` ('' final / '_base')."""
    if sufijo == "_base":
        total, margen = f["total_base"], f["margen_base"]
    else:
        total, margen = f["total"], f["margen_local"]
    real_total = f["pts_local_real"] + f["pts_visitante_real"]
    real_margen = f["pts_local_real"] - f["pts_visitante_real"]
    gano = None if (margen == 0 or real_margen == 0) else float((margen > 0) == (real_margen > 0))
    return total - real_total, margen - real_margen, gano


def evaluar_ajuste(filas):
    """
    Compara marcador sin ajuste (columnas *_base) y con ajuste por bajas (columnas finales) en los partidos
    guardados con ajuste_marcador = 1 y marcador final. Devuelve {grupo: {n, sin, con}} con
    mae_total, mae_margen, sesgo_total, ganador (% y n). Los partidos guardados antes del ajuste no cuentan.
    """
    filas = [f for f in filas if f.get("ajuste_marcador") == 1 and f["pts_local_real"] is not None
             and f["pts_visitante_real"] is not None and f.get("total_base") is not None
             and f.get("margen_base") is not None and f["total"] is not None and f["margen_local"] is not None]
    salida = {"n": len(filas), "grupos": {}}
    for nombre, lo, hi in (("Todos", 0, 10 ** 6),) + GRUPOS_BAJAS:
        g = [f for f in filas if f["bajas_local"] is not None and f["bajas_visitante"] is not None
             and lo <= f["bajas_local"] + f["bajas_visitante"] <= hi] if nombre != "Todos" else filas
        d = {"n": len(g)}
        for etiqueta, sufijo in (("sin", "_base"), ("con", "")):
            er = [_errores(f, sufijo) for f in g]
            gan = [e[2] for e in er if e[2] is not None]
            d[etiqueta] = {"mae_total": _media(abs(e[0]) for e in er), "mae_margen": _media(abs(e[1]) for e in er),
                           "sesgo_total": _media(e[0] for e in er), "ganador": _media(gan), "n_ganador": len(gan)}
        d["pts_restados"] = _media((f["baja_pts_local"] or 0) + (f["baja_pts_visitante"] or 0) for f in g)
        salida["grupos"][nombre] = d
    return salida


def texto_ajuste(a, n_total_guardados=None):
    L = ["\nAJUSTE POR BAJAS EN EL MARCADOR (sin ajuste vs con ajuste; error medio en puntos, menor = mejor)"]
    if a["n"] == 0:
        L.append("  Aún no hay partidos con ajuste y marcador final. Corre el motor, y al día siguiente:")
        L.append("    python pick_log.py resultados <fecha>")
        return "\n".join(L)
    if a["n"] < MIN_PARTIDOS_AJUSTE:
        L.append(f"⚠️ Solo {a['n']} partidos con ajuste (< {MIN_PARTIDOS_AJUSTE}): NO concluyas nada, es ruido.")
    L.append(f"  Partidos con ajuste y resultado: {a['n']}")
    for nombre, d in a["grupos"].items():
        if d["n"] == 0:
            L.append(f"  {nombre}: sin partidos")
            continue
        s, c = d["sin"], d["con"]
        L.append(f"  {nombre} ({d['n']} partidos, el ajuste resta {_n(d['pts_restados'])} pts en promedio)")
        L.append(f"    Total: error sin {_n(s['mae_total'])} → con {_n(c['mae_total'])} "
                 f"| sesgo (+ = proyecta de más) sin {_n(s['sesgo_total'])} → con {_n(c['sesgo_total'])}")
        L.append(f"    Margen/spread: error sin {_n(s['mae_margen'])} → con {_n(c['mae_margen'])}")
        L.append(f"    Ganador: sin {_p(s['ganador'])} → con {_p(c['ganador'])} ({c['n_ganador']} partidos)")
    if a["n"] >= MIN_PARTIDOS_AJUSTE and any(g["n"] < MIN_PARTIDOS_AJUSTE for g in a["grupos"].values() if g["n"]):
        L.append(f"  ⚠️ Los grupos con menos de {MIN_PARTIDOS_AJUSTE} partidos siguen siendo ruido aunque el total no lo sea.")
    return "\n".join(L)


def _p(x):
    return "—" if x is None else f"{x * 100:.1f}%"


def _n(x):
    return "—" if x is None else f"{x:.1f}"


def _linea_lados(titulo, d):
    pct = f"{_p(d['pct'])} de acierto" if d["pct"] is not None else "sin datos"
    roi = f", ROI {d['roi'] * 100:+.1f}%" if d["roi"] is not None else ""
    return f"  {titulo}: {d['w']}-{d['l']}" + (f"-{d['p']}" if d["p"] else "") + f" ({pct}{roi})"


def texto(r):
    if r["n"] == 0:
        return ("No hay partidos con marcador final. Corre el motor, y al día siguiente:\n"
                "  python pick_log.py resultados <fecha>")
    L = [f"PARTIDOS CON RESULTADO: {r['n']}  (con spread de Vegas: {r['n_spread']}, con total: {r['n_total']})"]
    if r["n"] < 100:
        L.append("⚠️ Menos de 100 partidos: es ruido, sirve para ir viendo la tendencia, no para decidir.")
    L.append("\nMARGEN (error medio en puntos, menor = mejor)")
    L.append(f"  Modelo {_n(r['mae_modelo'])} | Vegas {_n(r['mae_vegas'])}")
    L.append("\nSPREAD: jugar el lado del modelo cuando discrepa de Vegas por X puntos o más (a -110 hace falta 52.4%)")
    for u, d in r["spread"].items():
        L.append(_linea_lados(f"≥ {u:g} pts", d))
    L.append("\nTOTAL (puntos del partido)")
    L.append(f"  Error medio: modelo {_n(r['mae_total_modelo'])} | Vegas {_n(r['mae_total_vegas'])}")
    for u, d in r["total"].items():
        L.append(_linea_lados(f"≥ {u:g} pts", d))
    L.append("\nGANADOR")
    gm, gv = r["ganador_modelo"], r["ganador_vegas"]
    L.append(f"  Modelo acierta {_p(gm[0])} ({gm[1]} partidos) | favorito de Vegas {_p(gv[0])} ({gv[1]} partidos)")
    L.append(f"\nPOR BAJAS (≥ {BAJAS_MUCHAS} bajas sumadas entre los dos equipos)")
    for clave, titulo in (("muchas", "Con muchas bajas"), ("pocas", "Con pocas bajas")):
        d = r["por_bajas"][clave]
        L.append(f"  {titulo} ({d['n']} partidos): error modelo {_n(d['mae_modelo'])} | Vegas {_n(d['mae_vegas'])}")
        if d["spread"]["n"]:
            L.append(_linea_lados("  spread, cualquier discrepancia", d["spread"]))
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Mide el marcador proyectado contra Vegas.")
    ap.add_argument("--desde")
    ap.add_argument("--hasta")
    ap.add_argument("--db", default=pick_log.DB_PATH)
    args = ap.parse_args()
    conn = abrir_solo_lectura(args.db)
    conn.row_factory = sqlite3.Row
    sql, params = "SELECT * FROM partidos WHERE pts_local_real IS NOT NULL", []
    if args.desde:
        sql, params = sql + " AND fecha>=?", params + [args.desde]
    if args.hasta:
        sql, params = sql + " AND fecha<=?", params + [args.hasta]
    try:
        filas = [dict(f) for f in conn.execute(sql, params)]
    except sqlite3.OperationalError:       # picks.db anterior a la tabla `partidos`
        filas = []
    finally:
        conn.close()
    print(texto(evaluar(filas)))
    print(texto_ajuste(evaluar_ajuste(filas)))
    # Reporte automático por etiqueta (acierto, ROI y n; "muestra insuficiente" por debajo de 50 picks)
    try:
        import reglas_etiquetas
        print("\n" + reglas_etiquetas.texto_desde_db(args.db, args.desde, args.hasta))
    except Exception as e:      # el reporte de partidos no debe fallar por esto
        print(f"\n⚠️ No se pudo armar el reporte por etiqueta ({type(e).__name__}).")


if __name__ == "__main__":
    main()