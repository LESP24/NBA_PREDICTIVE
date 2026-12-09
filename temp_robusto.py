import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT linea, proyeccion, valor_real, direccion_pick "
    "FROM lineas WHERE es_pick = 1 AND valor_real IS NOT NULL"
).fetchall()

grupos = {"robustos": [0, 0], "fragiles": [0, 0]}
for lin, proy, real, dire in filas:
    if real == lin:
        continue
    over = str(dire).upper().startswith("O")
    gano = (real > lin) if over else (real < lin)
    if over:
        robusto = proy * 0.85 > lin
    else:
        robusto = proy * 1.15 < lin
    clave = "robustos" if robusto else "fragiles"
    grupos[clave][0] += 1
    grupos[clave][1] += 1 if gano else 0

for clave, (n, g) in grupos.items():
    pct = round(100 * g / n, 1) if n else None
    print(clave, "n =", n, "| ganados", g, "|", pct, "%")