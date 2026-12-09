"""
Radiografía de picks.db (solo lectura): esquemas, filas recientes, columnas que existen y agregados.

    python reporte_db.py [--db ruta_a_picks.db]

No modifica nada. Pega la salida completa para revisarla.
"""
import argparse
import contextlib
import sqlite3
import sys
from pathlib import Path

import pick_log

# concepto pedido -> columnas candidatas en picks (ninguna encontrada = "NO EXISTE")
CONCEPTOS = [
    ("Mercado y lado (Over/Under)", ["mercado", "direccion"]),
    ("Línea y cuota del casino", ["linea", "precio", "fuente"]),
    ("Prob. modelo / calibrada / casino", ["prob_modelo", "prob_final", "p_calibrada", "prob_justa"]),
    ("Minutos proyectados", ["minutos_proy"]),
    ("Minutos reales", ["minutos_real"]),
    ("+3 min por bajas / bajas", ["minutos_extra", "ajuste_bajas", "companeros_out", "flags"]),
    ("Back-to-back, hot streak, blowout", ["flags", "factores"]),
    ("Resultado y valor real", ["resultado", "valor_real"]),
    ("Fecha, partido y equipo", ["fecha", "away", "home", "equipo", "jugador"]),
    ("Etiqueta de colchón", ["etiqueta_colchon", "colchon", "colchon_sigmas", "seguras"]),
    ("Prueba de estrés", ["min_estres", "p_estres"]),
    ("Línea de cierre / CLV", ["linea_cierre", "clv"]),
]


def esquema(conn, tabla):
    return [(r[1], r[2]) for r in conn.execute(f"PRAGMA table_info({tabla})")]


def existe(conn, tabla):
    return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabla,)).fetchone())


def n(conn, sql, *a):
    return conn.execute(sql, a).fetchone()[0]


def tabla_ascii(filas, cab):
    anchos = [max(len(str(x)) for x in col) for col in zip(cab, *filas)] if filas else [len(c) for c in cab]
    lin = lambda f: "  " + " ".join(str(x).rjust(w) if i else str(x).ljust(w) for i, (x, w) in enumerate(zip(f, anchos)))
    return "\n".join([lin(cab)] + [lin(f) for f in filas])


def stats(filas):
    """filas: dicts con resultado WIN/LOSS, precio, prob_final, prob_justa. -> (n, acierto, roi, brier_final, brier_mercado)"""
    g = [f for f in filas if f["resultado"] in ("WIN", "LOSS")]
    if not g:
        return 0, None, None, None, None
    y = [1.0 if f["resultado"] == "WIN" else 0.0 for f in g]
    con_precio = [(f, yy) for f, yy in zip(g, y) if f["precio"]]
    roi = (sum((f["precio"] - 1.0) if yy else -1.0 for f, yy in con_precio) / len(con_precio)) if con_precio else None
    bf = [(f["prob_final"] - yy) ** 2 for f, yy in zip(g, y) if f["prob_final"] is not None]
    bm = [(f["prob_justa"] - yy) ** 2 for f, yy in zip(g, y) if f["prob_justa"] is not None]
    return (len(g), sum(y) / len(g), roi, sum(bf) / len(bf) if bf else None, sum(bm) / len(bm) if bm else None)


def fmt(s):
    p = lambda x, f: "—" if x is None else f.format(x)
    return [s[0], p(s[1], "{:.1%}"), p(s[2], "{:+.1%}"), p(s[3], "{:.4f}"), p(s[4], "{:.4f}")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=pick_log.DB_PATH)
    ap.add_argument("--salida", help="archivo de texto (UTF-8) donde guardar el reporte, en vez de la pantalla")
    a = ap.parse_args()
    conn = sqlite3.connect(Path(a.db).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if a.salida:      # escribe el archivo directo en UTF-8 (con > de PowerShell se corrompen los acentos)
            with open(a.salida, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
                _reporte(conn, a)
            print(f"Reporte guardado en {a.salida}")
        else:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            _reporte(conn, a)
    finally:
        conn.close()


def _reporte(conn, a):
    print(f"BASE: {a.db}")

    print("\n=== 1. TABLA picks: esquema ===")
    cols_picks = esquema(conn, "picks")
    for c, t in cols_picks:
        print(f"  {c:<18} {t}")

    print("\n=== 2. picks: 5 filas más recientes ===")
    for r in conn.execute("SELECT * FROM picks ORDER BY id DESC LIMIT 5"):
        print("  " + " | ".join(f"{k}={v}" for k, v in dict(r).items()))
        print()

    print("=== 3. picks: conteos ===")
    total = n(conn, "SELECT COUNT(*) FROM picks")
    print(f"  total: {total}")
    for r in conn.execute("SELECT COALESCE(resultado,'(sin resultado)') r, COUNT(*) c FROM picks GROUP BY 1"):
        print(f"  resultado {r['r']}: {r['c']}")
    print(f"  con resultado cargado (WIN/LOSS): {n(conn, 'SELECT COUNT(*) FROM picks WHERE resultado IN (?,?)', 'WIN', 'LOSS')}")
    print("  por fuente:", dict(conn.execute("SELECT fuente, COUNT(*) FROM picks GROUP BY 1").fetchall()))
    print("  fechas:", tuple(conn.execute("SELECT MIN(fecha), MAX(fecha) FROM picks").fetchone()))

    print("\n=== 4. ¿Existen las columnas que pediste? (en picks) ===")
    nombres = {c for c, _ in cols_picks}
    for concepto, cands in CONCEPTOS:
        hay = [c for c in cands if c in nombres]
        falta = [c for c in cands if c not in nombres]
        print(f"  {concepto}: " + (", ".join(hay) if hay else "NO EXISTE")
              + (f"   (no existen: {', '.join(falta)})" if hay and falta else ""))
    print("  Nota: back-to-back, hot streak, blowout y '+N min por bajas' no son columnas propias: van como texto en `flags`.")

    for tabla in ("lineas", "partidos"):
        print(f"\n=== 5. TABLA {tabla}: esquema ===")
        if not existe(conn, tabla):
            print("  NO EXISTE en esta base (se crea al correr el motor con la versión nueva).")
            continue
        for c, t in esquema(conn, tabla):
            print(f"  {c:<20} {t}")
        print(f"  filas: {n(conn, f'SELECT COUNT(*) FROM {tabla}')}")
    if existe(conn, "lineas"):
        cl = {c for c, _ in esquema(conn, "lineas")}
        ap_ci = [c for c in cl if "cierre" in c or "apertura" in c or "closing" in c or "open" in c]
        print("  ¿lineas guarda apertura y cierre?:", ", ".join(ap_ci) if ap_ci else
              "NO: guarda una sola línea por corrida (la del momento de correr el motor), sin apertura ni cierre")
        print(f"  lineas con resultado (valor_real): {n(conn, 'SELECT COUNT(*) FROM lineas WHERE valor_real IS NOT NULL')}")
    if existe(conn, "partidos"):
        cp = {c for c, _ in esquema(conn, "partidos")}
        pedido = [("marcador proyectado SIN bajas", ["pts_local_base", "pts_visitante_base", "total_base", "margen_base"]),
                  ("marcador proyectado CON bajas", ["pts_local", "pts_visitante", "total", "margen_local", "ajuste_marcador"]),
                  ("total y spread de Vegas", ["linea_total", "spread_local"]),
                  ("marcador real", ["pts_local_real", "pts_visitante_real"])]
        for nom, cands in pedido:
            hay = [c for c in cands if c in cp]
            print(f"  partidos · {nom}: " + (", ".join(hay) if hay else "NO EXISTE"))
        print(f"  partidos con ajuste por bajas guardado: "
              f"{n(conn, 'SELECT COUNT(*) FROM partidos WHERE ajuste_marcador = 1') if 'ajuste_marcador' in cp else 0}"
              f" | con marcador real: {n(conn, 'SELECT COUNT(*) FROM partidos WHERE pts_local_real IS NOT NULL')}")

    print("\n=== 6. AGREGADOS (solo picks con resultado WIN/LOSS; ROI = ganancia por unidad apostada al precio guardado) ===")
    filas = [dict(r) for r in conn.execute(f"SELECT * FROM picks WHERE {pick_log.filtro_oficial(conn)}")]
    cab = ["", "n", "acierto", "ROI", "Brier final", "Brier mercado"]
    print("\n  Brier final = prob_final del pick; Brier mercado = prob_justa (casino). Menor = mejor.")
    print("\n  Mercado x lado:")
    grupos = sorted({(f["mercado"], f["direccion"]) for f in filas})
    print(tabla_ascii([[f"{m} {d}"] + fmt(stats([f for f in filas if (f["mercado"], f["direccion"]) == (m, d)]))
                       for m, d in grupos] + [["TOTAL"] + fmt(stats(filas))], cab))

    def tramo(f):
        if f["edge"] is None:
            return "sin edge"
        e = f["edge"] * 100.0
        return "<0pp" if e < 0 else "0-5pp" if e < 5 else "5-10pp" if e < 10 else "10pp o más"
    print("\n  Por tramo de edge (edge guardado del motor):")
    orden = ["<0pp", "0-5pp", "5-10pp", "10pp o más", "sin edge"]
    print(tabla_ascii([[t] + fmt(stats([f for f in filas if tramo(f) == t])) for t in orden
                       if any(tramo(f) == t for f in filas)], cab))

    def con_bajas(f):
        return "min por bajas" in (f["flags"] or "") or (f.get("minutos_extra") or 0) >= 1
    print("\n  Con y sin '+N min por bajas':")
    print(tabla_ascii([["con +min por bajas"] + fmt(stats([f for f in filas if con_bajas(f)])),
                       ["sin +min por bajas"] + fmt(stats([f for f in filas if not con_bajas(f)]))], cab))
    print("\n  (acierto y ROI con pocas jugadas son ruido: ~100+ por fila antes de sacar conclusiones)")


if __name__ == "__main__":
    main()