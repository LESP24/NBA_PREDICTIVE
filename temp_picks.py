import sqlite3
import sys

fecha = sys.argv[1]
con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT away, home, jugador, mercado, direccion_pick, linea, "
    "proyeccion, minutos_proy, valor_real, minutos_real "
    "FROM lineas WHERE fecha = ? AND es_pick = 1 "
    "ORDER BY away, jugador",
    (fecha,),
).fetchall()

if not filas:
    print("Sin picks para esa fecha (o es_pick no se guarda como 1)")

resumen = {}
for away, home, jug, mer, dire, lin, proy, minp, real, minr in filas:
    partido = away + " @ " + home
    g, p = resumen.get(partido, (0, 0))
    if real is None:
        marca = "?"
    else:
        over = str(dire).upper().startswith("O")
        gano = (real > lin) if over else (real < lin)
        marca = "G" if gano else "P"
        if gano:
            g += 1
        else:
            p += 1
    resumen[partido] = (g, p)
    print(partido, "|", jug, "|", mer, dire, lin, "| proy", proy,
          "| real", real, "| min", minp, "->", minr, "|", marca)

print()
for partido, (g, p) in resumen.items():
    print(partido, ": ", g, "ganados,", p, "perdidos")