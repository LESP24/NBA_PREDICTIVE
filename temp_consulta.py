"""Consulta de solo lectura sobre picks.db (temporal)."""
import sqlite3

conn = sqlite3.connect("file:picks.db?mode=ro", uri=True)
conn.row_factory = sqlite3.Row

BASE = "resultado IN ('WIN','LOSS')"


def tabla(titulo, sql):
    print("\n== " + titulo)
    filas = conn.execute(sql).fetchall()
    if not filas:
        print("(sin filas)")
        return
    print(" | ".join(filas[0].keys()))
    for f in filas:
        print(" | ".join("" if v is None else str(v) for v in tuple(f)))


tabla("A. Por direccion", f"""
SELECT direccion, COUNT(*) n, SUM(resultado='WIN') g,
       ROUND(100.0*SUM(resultado='WIN')/COUNT(*),1) acierto,
       ROUND(AVG(prob_final),3) prob_pred
FROM picks WHERE {BASE} GROUP BY direccion""")

tabla("B. Por mercado y direccion", f"""
SELECT mercado, direccion, COUNT(*) n,
       ROUND(100.0*SUM(resultado='WIN')/COUNT(*),1) acierto,
       ROUND(AVG(prob_final),3) prob_pred
FROM picks WHERE {BASE} GROUP BY mercado, direccion ORDER BY mercado, direccion""")

tabla("C. Por cuartil de edge (1 = menor edge, 4 = mayor)", f"""
WITH t AS (SELECT *, NTILE(4) OVER (ORDER BY edge) q
           FROM picks WHERE {BASE} AND edge IS NOT NULL)
SELECT q, COUNT(*) n, ROUND(MIN(edge),3) edge_min, ROUND(MAX(edge),3) edge_max,
       ROUND(100.0*SUM(resultado='WIN')/COUNT(*),1) acierto,
       ROUND(AVG(prob_final),3) prob_pred
FROM t GROUP BY q ORDER BY q""")

tabla("D. Por fuente", f"""
SELECT fuente, COUNT(*) n,
       ROUND(100.0*SUM(resultado='WIN')/COUNT(*),1) acierto,
       ROUND(AVG(prob_final),3) prob_pred
FROM picks WHERE {BASE} GROUP BY fuente""")

tabla("E. Por fecha", f"""
SELECT fecha, COUNT(*) n, SUM(resultado='WIN') g,
       ROUND(100.0*SUM(resultado='WIN')/COUNT(*),1) acierto
FROM picks WHERE {BASE} GROUP BY fecha ORDER BY fecha""")

tabla("F. Picks del 2026-11-05", """
SELECT jugador, mercado, direccion, linea, ROUND(proyeccion,2) proy,
       ROUND(minutos_proy,1) min_proy, valor_real, resultado
FROM picks WHERE fecha='2026-11-05' ORDER BY jugador, mercado""")