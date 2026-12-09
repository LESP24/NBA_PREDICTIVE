import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT fecha, mercado, linea, proyeccion, valor_real, direccion_pick "
    "FROM lineas WHERE es_pick = 1 AND valor_real IS NOT NULL"
).fetchall()


def media(xs):
    return sum(xs) / len(xs) if xs else None


def fmt(x):
    return "n/d" if x is None else str(round(x, 2))


grupos = {}
for fecha, mer, lin, proy, real, dire in filas:
    if real == lin:
        continue
    d = "OVER" if str(dire).upper().startswith("O") else "UNDER"
    gano = (real > lin) if d == "OVER" else (real < lin)
    for clave in ((d, "todos"), (d, mer), (d, fecha)):
        g = grupos.setdefault(clave, {"n": 0, "g": 0, "gap": [], "res": []})
        g["n"] += 1
        g["g"] += 1 if gano else 0
        g["gap"].append(proy - lin)
        g["res"].append(real - lin)

print("(direccion, grupo, n, ganados, acierto %, media proy-linea, media real-linea)")
for clave in sorted(grupos):
    g = grupos[clave]
    if g["n"] < 8:
        continue
    pct = round(100 * g["g"] / g["n"], 1)
    print("  ", clave[0], clave[1], g["n"], g["g"], pct,
          fmt(media(g["gap"])), fmt(media(g["res"])))