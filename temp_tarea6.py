import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT fecha, away, home, equipo, jugador, mercado, linea, "
    "proyeccion, minutos_proy, valor_real, minutos_real, es_pick, "
    "direccion_pick, minutos_liberados "
    "FROM lineas WHERE valor_real IS NOT NULL AND minutos_real > 0"
).fetchall()

partidos = set((f[0], f[1], f[2]) for f in filas)
print("Lineas con resultado:", len(filas), "| partidos:", len(partidos))


def media(xs):
    return sum(xs) / len(xs) if xs else None


def fmt(x):
    return "n/d" if x is None else str(round(x, 2))


# Un registro por jugador y partido (para no contar varias veces los minutos)
jugadores = {}
for (fecha, away, home, equipo, jug, mer, lin, proy, minp, real,
     minr, es_pick, dire, lib) in filas:
    if minp is None:
        continue
    clave = (fecha, equipo, jug)
    d = str(dire).upper() if es_pick else ""
    previo = jugadores.get(clave)
    if previo is not None and previo["dir"]:
        d = previo["dir"]
    jugadores[clave] = {"minp": minp, "minr": minr, "dir": d, "lib": lib}

print()
print("1) Minutos reales menos proyectados, por tipo de pick")
print("   (n jugadores, diferencia media)")
grupos = {"UNDER": [], "OVER": [], "sin pick": []}
for j in jugadores.values():
    if j["dir"].startswith("U"):
        grupos["UNDER"].append(j["minr"] - j["minp"])
    elif j["dir"].startswith("O"):
        grupos["OVER"].append(j["minr"] - j["minp"])
    else:
        grupos["sin pick"].append(j["minr"] - j["minp"])
for nombre, xs in grupos.items():
    print("  ", nombre, len(xs), fmt(media(xs)))

print()
print("2) Minutos reales menos proyectados, por rol y bajas del equipo")
print("   rol por minutos proyectados; bajas = minutos liberados del equipo")
celdas = {}
for j in jugadores.values():
    if j["minp"] >= 28:
        rol = "titular (28+)"
    elif j["minp"] >= 20:
        rol = "medio (20-28)"
    else:
        rol = "banca (<20)"
    if j["lib"] is None:
        bajas = "sin dato"
    elif j["lib"] >= 60:
        bajas = "bajas altas (60+)"
    else:
        bajas = "bajas bajas (<60)"
    celdas.setdefault((rol, bajas), []).append(j["minr"] - j["minp"])
for clave in sorted(celdas):
    xs = celdas[clave]
    print("  ", clave[0], "|", clave[1], "| n", len(xs), "| dif", fmt(media(xs)))

print()
print("3) Error del modelo contra error de la linea, por mercado")
print("   (n, MAE modelo, MAE linea, pendiente de real-linea sobre proy-linea)")
mercados = {}
for fila in filas:
    mercados.setdefault(fila[5], []).append(fila)
for mer in sorted(mercados):
    fs = mercados[mer]
    if len(fs) < 10:
        continue
    mae_mod = media([abs(f[9] - f[7]) for f in fs])
    mae_lin = media([abs(f[9] - f[6]) for f in fs])
    xs = [f[7] - f[6] for f in fs]
    ys = [f[9] - f[6] for f in fs]
    mx = media(xs)
    my = media(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    pend = sxy / sxx if sxx > 0 else None
    print("  ", mer, len(fs), fmt(mae_mod), fmt(mae_lin), fmt(pend))