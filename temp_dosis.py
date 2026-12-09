import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT linea, proyeccion, sigma, valor_real "
    "FROM lineas WHERE valor_real IS NOT NULL "
    "AND proyeccion IS NOT NULL AND sigma IS NOT NULL AND sigma > 0"
).fetchall()

datos = []
for lin, proy, sig, real in filas:
    if real == lin or proy == lin:
        continue
    z = abs(proy - lin) / sig
    acierto = (real > lin) == (proy > lin)
    datos.append((z, acierto))

datos.sort()
n = len(datos)
tercio = n // 3
grupos = [
    ("bajo", datos[:tercio]),
    ("medio", datos[tercio:2 * tercio]),
    ("alto", datos[2 * tercio:]),
]
print("n total", n)
for nombre, g in grupos:
    k = sum(1 for _, a in g if a)
    print(nombre, "| n", len(g), "| z", round(g[0][0], 2), "a",
          round(g[-1][0], 2), "| acierto %", round(100 * k / len(g), 1))