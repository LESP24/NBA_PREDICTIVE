import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT prob_modelo_over, prob_justa_over, linea, valor_real, es_pick "
    "FROM lineas WHERE valor_real IS NOT NULL AND minutos_real > 0 "
    "AND prob_modelo_over IS NOT NULL AND prob_justa_over IS NOT NULL"
).fetchall()
filas = [f for f in filas if f[3] != f[2]]


def brier(sub, w):
    total = 0.0
    for pm, pj, lin, real, e in sub:
        p = w * pm + (1 - w) * pj
        y = 1 if real > lin else 0
        total += (p - y) ** 2
    return total / len(sub)


for nombre, sub in [("todas", filas), ("solo picks", [f for f in filas if f[4] == 1])]:
    print(nombre, "n =", len(sub))
    for w in (0, 0.25, 0.5, 0.75, 1):
        print("   peso del modelo", w, "-> Brier", round(brier(sub, w), 4))