import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT mercado, linea, valor_real, prob_justa_over, es_pick "
    "FROM lineas WHERE valor_real IS NOT NULL"
).fetchall()


def resumen(titulo, sel):
    sel = [f for f in sel if f[2] != f[1]]
    n = len(sel)
    if n == 0:
        print(titulo, "| n = 0")
        return
    over = sum(1 for f in sel if f[2] > f[1])
    pj = [f[3] for f in sel if f[3] is not None]
    justo = round(100 * sum(pj) / len(pj), 1) if pj else "n/d"
    print(titulo, "| n", n, "| OVER real %", round(100 * over / n, 1),
          "| UNDER real %", round(100 * (n - over) / n, 1),
          "| OVER justo medio %", justo)


resumen("todas", filas)
resumen("solo picks", [f for f in filas if f[4] == 1])
resumen("sin pick", [f for f in filas if f[4] != 1])
for m in sorted({f[0] for f in filas}):
    resumen(m, [f for f in filas if f[0] == m])