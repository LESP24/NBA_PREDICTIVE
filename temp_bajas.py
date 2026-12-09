import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT linea, proyeccion, sigma, valor_real, minutos_liberados "
    "FROM lineas WHERE valor_real IS NOT NULL AND proyeccion IS NOT NULL "
    "AND sigma > 0 AND minutos_liberados IS NOT NULL"
).fetchall()

grupos = {"alto (60+)": [], "bajo (<60)": []}
for lin, proy, sig, real, lib in filas:
    clave = "alto (60+)" if lib >= 60 else "bajo (<60)"
    grupos[clave].append(((real - proy) / sig, (real - lin) / sig,
                          abs(real - proy) / sig, abs(real - lin) / sig))

print("(grupo, n, media (real-proy)/sigma, media (real-linea)/sigma, MAE modelo, MAE linea)")
for nombre, g in grupos.items():
    n = len(g)
    if n == 0:
        print(nombre, "n = 0")
        continue
    print(nombre, n, *[round(sum(x[i] for x in g) / n, 3) for i in range(4)])