"""Reglas de entrada de las etiquetas (bloque 4) y reporte por etiqueta (punto 20). SOLO INFORMA: nada cambia solo.

    python reglas_etiquetas.py [--db picks.db] [--desde AAAA-MM-DD] [--hasta AAAA-MM-DD]

Una etiqueta (razon_pick) solo podría empezar a mover una probabilidad si cumple TODO esto:
  14. al menos ETIQ_MIN_PICKS (50) picks con esa etiqueta;
  15. ROI positivo, y que se sostenga en dos periodos separados por fecha (cada uno con ETIQ_MIN_PICKS_PERIODO picks);
  16. una variable nueva a la vez: si varias cumplen, solo la de mejor ROI "puede entrar"; las demás esperan;
  17. si mejora el acierto pero no el ROI, no entra.
Acierto = WIN / (WIN + LOSS); los PUSH no cuentan. ROI = ganancia por unidad apostada con la cuota registrada.
Solo cuentan picks OFICIALES con resultado (las descartadas y alternativas se muestran aparte, para validar filtros).
"""
import argparse
import sqlite3
from pathlib import Path

import etiquetas
import parametros as P
import pick_log


def stats(filas):
    """{n, wins, acierto, roi, n_roi}. n = WIN+LOSS. ROI solo con las filas que tienen cuota."""
    dec = [f for f in filas if f["resultado"] in ("WIN", "LOSS")]
    wins = sum(1 for f in dec if f["resultado"] == "WIN")
    con_precio = [f for f in dec if f.get("precio")]
    roi = (sum((f["precio"] - 1.0) if f["resultado"] == "WIN" else -1.0 for f in con_precio) / len(con_precio)
           if con_precio else None)
    return {"n": len(dec), "wins": wins, "acierto": wins / len(dec) if dec else None, "roi": roi,
            "n_roi": len(con_precio)}


def cargar(conn, desde=None, hasta=None):
    """(oficiales resueltos, no oficiales resueltos) como dicts."""
    conn.row_factory = sqlite3.Row
    sql = "SELECT * FROM picks WHERE resultado IN ('WIN','LOSS','PUSH')"
    params = []
    if desde:
        sql, params = sql + " AND fecha>=?", params + [desde]
    if hasta:
        sql, params = sql + " AND fecha<=?", params + [hasta]
    try:
        filas = [dict(r) for r in conn.execute(sql, params)]
    except sqlite3.OperationalError:
        return [], []
    oficial = [f for f in filas if f.get("estado") in (None, "oficial")]
    otras = [f for f in filas if f.get("estado") not in (None, "oficial")]
    return oficial, otras


def evaluar_etiquetas(oficiales):
    """Una fila por etiqueta con sus números y el veredicto de cada regla. Devuelve (base, lista)."""
    base = stats(oficiales)
    por_tag = {}
    for f in oficiales:
        for t in set(etiquetas.etiquetas_de_razon(f.get("razon_pick"))):
            por_tag.setdefault(t, []).append(f)
    filas = []
    for tag, grupo in por_tag.items():
        grupo = sorted(grupo, key=lambda f: (f["fecha"], f.get("id") or 0))
        mitad = len(grupo) // 2
        p1, p2 = stats(grupo[:mitad]), stats(grupo[mitad:])
        s = stats(grupo)
        r14 = s["n"] >= P.ETIQ_MIN_PICKS
        periodos_ok = min(p1["n"], p2["n"]) >= P.ETIQ_MIN_PICKS_PERIODO
        r15 = bool(periodos_ok and s["roi"] is not None and s["roi"] > 0
                   and p1["roi"] is not None and p1["roi"] > 0 and p2["roi"] is not None and p2["roi"] > 0)
        mejora_acierto = (s["acierto"] is not None and base["acierto"] is not None and s["acierto"] > base["acierto"])
        r17 = not (mejora_acierto and (s["roi"] is None or s["roi"] <= 0))
        if not r14:
            motivo = f"muestra insuficiente ({s['n']} < {P.ETIQ_MIN_PICKS} picks)"
        elif not r17:
            motivo = "mejora el acierto pero no el ROI: no entra (regla 17)"
        elif not periodos_ok:
            motivo = f"faltan picks en los dos periodos (mínimo {P.ETIQ_MIN_PICKS_PERIODO} en cada uno)"
        elif not r15:
            motivo = "ROI no positivo en el total o en alguno de los dos periodos (regla 15)"
        else:
            motivo = "cumple 14, 15 y 17"
        filas.append({"etiqueta": tag, **s, "n_p1": p1["n"], "roi_p1": p1["roi"], "n_p2": p2["n"], "roi_p2": p2["roi"],
                      "cumple_14": r14, "cumple_15": r15, "cumple_17": r17,
                      "califica": r14 and r15 and r17, "veredicto": motivo})
    # regla 16: una variable nueva a la vez
    candidatas = sorted((f for f in filas if f["califica"]), key=lambda f: (-(f["roi"] or 0), -f["n"]))
    for i, f in enumerate(candidatas):
        f["veredicto"] = ("PUEDE ENTRAR (la única de esta ronda: una variable nueva a la vez)" if i == 0
                          else "cumple, pero espera su turno (regla 16: una variable nueva a la vez)")
        f["califica"] = (i == 0)
    filas.sort(key=lambda f: (-f["n"], f["etiqueta"]))
    return base, filas


def _p(x):
    return "n/d" if x is None else f"{x * 100:.1f}%"


def _roi(x):
    return "n/d" if x is None else f"{x * 100:+.1f}%"


def _tabla_y_reglas(filas_universo):
    """Tabla por etiqueta + veredicto de las reglas de entrada para un universo de picks resueltos."""
    base, filas = evaluar_etiquetas(filas_universo)
    L = [f"Base: n={base['n']} | acierto {_p(base['acierto'])} | ROI {_roi(base['roi'])}"]
    if not filas:
        L.append("Aún no hay picks resueltos con etiquetas (se llenan al guardar picks con la versión nueva).")
        return L
    L.append(f"{'etiqueta':32} {'n':>5} {'acierto':>8} {'ROI':>8}  nota")
    for f in filas:
        nota = "muestra insuficiente" if f["n"] < P.ETIQ_MIN_PICKS else ""
        L.append(f"{f['etiqueta']:32} {f['n']:>5} {_p(f['acierto']):>8} {_roi(f['roi']):>8}  {nota}")
    L.append("")
    L.append("REGLAS DE ENTRADA (14: n>=%d · 15: ROI>0 en dos periodos · 16: una a la vez · 17: acierto sin ROI no entra)"
             % P.ETIQ_MIN_PICKS)
    for f in filas:
        L.append(f"  {f['etiqueta']}: {f['veredicto']}"
                 + (f" [ROI periodo 1 {_roi(f['roi_p1'])} (n={f['n_p1']}), periodo 2 {_roi(f['roi_p2'])} (n={f['n_p2']})]"
                    if f["n"] >= P.ETIQ_MIN_PICKS else ""))
    return L


def texto(oficiales, otras=()):
    L = ["📊 REPORTE POR ETIQUETA (picks oficiales resueltos; informe, no cambia nada)"]
    L += _tabla_y_reglas(oficiales)
    radar = [f for f in otras if f.get("estado") == "radar"]
    if radar:
        # el radar es el universo de medición cuando el motor casi no produce picks: mismas reglas, otra muestra
        L += ["", "🎯 RADAR DE CONTEXTO (jugadas que sugirió el rival y no se jugaron; mismas reglas, muestra aparte)"]
        L += _tabla_y_reglas(radar)
    grupos = {}
    for f in otras:
        grupos.setdefault(f["estado"], []).append(f)
    if grupos:
        L.append("")
        L.append("DESCARTADAS / ALTERNATIVAS / RADAR (no se jugaron; sirven para validar los filtros)")
        for estado, g in sorted(grupos.items()):
            s = stats(g)
            L.append(f"  {estado}: n={s['n']} | acierto {_p(s['acierto'])} | ROI si se hubieran jugado {_roi(s['roi'])}"
                     + (" | muestra insuficiente" if s["n"] < P.ETIQ_MIN_PICKS else ""))
    return "\n".join(L)


def texto_desde_db(ruta=None, desde=None, hasta=None):
    ruta = ruta or pick_log.DB_PATH
    conn = sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        oficiales, otras = cargar(conn, desde, hasta)
    finally:
        conn.close()
    return texto(oficiales, otras)


def main():
    ap = argparse.ArgumentParser(description="Reporte por etiqueta y reglas de entrada.")
    ap.add_argument("--db", default=pick_log.DB_PATH)
    ap.add_argument("--desde")
    ap.add_argument("--hasta")
    args = ap.parse_args()
    print(texto_desde_db(args.db, args.desde, args.hasta))


if __name__ == "__main__":
    main()
