# Consulta de SOLO LECTURA: minutos reales vs proyectados, y su relacion con las bajas del equipo.
# Uso desde la carpeta del proyecto:   python temp_minutos.py 2026-11-19
import sqlite3
import sys

FECHA = sys.argv[1] if len(sys.argv) > 1 else "2026-11-17"
c = sqlite3.connect("file:picks.db?mode=ro", uri=True)

print("1) Lineas con resultado en toda la tabla")
print(c.execute("""
    SELECT COUNT(*), SUM(minutos_real = 0), ROUND(MIN(minutos_real), 1), ROUND(MAX(minutos_real), 1)
    FROM lineas WHERE minutos_real IS NOT NULL""").fetchone())
print("   (total, jugadores con 0 minutos, minimo, maximo)")

print(f"\n2) Por equipo, fecha {FECHA}")
print("   (equipo, jugadores, minutos liberados por bajas, dif media min real-proy, cuantos jugaron mas)")
for f in c.execute("""
    SELECT equipo, COUNT(*), ROUND(AVG(libres), 1), ROUND(AVG(dif), 1), SUM(dif > 0)
    FROM (SELECT equipo, jugador, AVG(minutos_real) - AVG(minutos_proy) AS dif,
                 AVG(minutos_liberados) AS libres
          FROM lineas WHERE fecha = ? AND minutos_real > 0
          GROUP BY equipo, jugador)
    GROUP BY equipo""", (FECHA,)):
    print("  ", f)

print(f"\n3) Por jugador, fecha {FECHA}")
print("   (equipo, jugador, min proyectados, min reales, diferencia)")
for f in c.execute("""
    SELECT equipo, jugador, ROUND(AVG(minutos_proy), 1), ROUND(AVG(minutos_real), 1),
           ROUND(AVG(minutos_real) - AVG(minutos_proy), 1) AS dif
    FROM lineas WHERE fecha = ? AND minutos_real > 0
    GROUP BY equipo, jugador ORDER BY equipo, dif DESC""", (FECHA,)):
    print("  ", f)

print(f"\n4) Back-to-back, fecha {FECHA}: cuantos jugadores de cada equipo traen el flag")
print("   (equipo, jugadores analizados, jugadores con flag Back-to-back)")
for f in c.execute("""
    SELECT equipo, COUNT(DISTINCT jugador),
           COUNT(DISTINCT CASE WHEN flags LIKE '%Back-to-back%' THEN jugador END)
    FROM lineas WHERE fecha = ? GROUP BY equipo""", (FECHA,)):
    print("  ", f)