import sqlite3

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT mercado, linea, proyeccion, minutos_proy, valor_real, "
    "minutos_real, es_pick, direccion_pick "
    "FROM lineas WHERE valor_real IS NOT NULL AND minutos_real > 0 "
    "AND minutos_proy > 0"
).fetchall()


def media(xs):
    return sum(xs) / len(xs) if xs else None


def pendiente(xs, ys):
    mx = media(xs)
    my = media(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return sxy / sxx if sxx > 0 else None


def fmt(x):
    return "n/d" if x is None else str(round(x, 2))


print("Lineas:", len(filas))
print()
print("Por mercado con n >= 20")
print("(n, MAE modelo, MAE con minutos reales, MAE linea, pend. modelo, pend. con minutos reales)")
mercados = {}
for f in filas:
    mercados.setdefault(f[0], []).append(f)
for mer in sorted(mercados):
    fs = mercados[mer]
    if len(fs) < 20:
        continue
    orac = [f[2] * f[5] / f[3] for f in fs]
    mae_mod = media([abs(f[4] - f[2]) for f in fs])
    mae_ora = media([abs(f[4] - o) for f, o in zip(fs, orac)])
    mae_lin = media([abs(f[4] - f[1]) for f in fs])
    ys = [f[4] - f[1] for f in fs]
    p_mod = pendiente([f[2] - f[1] for f in fs], ys)
    p_ora = pendiente([o - f[1] for f, o in zip(fs, orac)], ys)
    print("  ", mer, len(fs), fmt(mae_mod), fmt(mae_ora), fmt(mae_lin),
          fmt(p_mod), fmt(p_ora))

print()
print("Picks: con minutos reales, cuantos picks seguiria apoyando la proyeccion")
total = gan = sig = sig_gan = 0
for mer, lin, proy, minp, real, minr, es_pick, dire in filas:
    if not es_pick or real == lin:
        continue
    over = str(dire).upper().startswith("O")
    gano = (real > lin) if over else (real < lin)
    orac = proy * minr / minp
    apoya = (orac > lin) if over else (orac < lin)
    total += 1
    gan += 1 if gano else 0
    if apoya:
        sig += 1
        sig_gan += 1 if gano else 0
print("   picks", total, "| ganados", gan)
print("   que seguiria apoyando con minutos reales:", sig, "| ganados", sig_gan)