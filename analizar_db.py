"""Diagnostico de picks.db: donde falla el motor.
Uso: python analizar_db.py [ruta_db]   (por defecto picks.db)
Solo lee la base; no modifica nada.
"""
import sqlite3
import sys
import math
from collections import defaultdict

DB = sys.argv[1] if len(sys.argv) > 1 else "picks.db"
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row


def q(sql, args=()):
    return [dict(r) for r in con.execute(sql, args)]


def titulo(t):
    print("\n" + "=" * 70)
    print(t)
    print("=" * 70)


def pct(a, b):
    return f"{100 * a / b:5.1f}%" if b else "   n/a"


def media(xs):
    return sum(xs) / len(xs) if xs else float("nan")


def desv(xs):
    if len(xs) < 2:
        return float("nan")
    m = media(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


# ---------------------------------------------------------------- picks
print("Valores distintos de picks.resultado:",
      q("SELECT resultado, COUNT(*) AS n FROM picks GROUP BY resultado"))
GANA = {"g", "w", "win", "won", "gano", "ganó", "ganado", "ganada", "ganar", "acierto", "1", "1.0", "true", "✅"}
PIERDE = {"p", "l", "loss", "lost", "perdio", "perdió", "perdido", "perdida", "perder", "fallo", "falló", "0", "0.0", "false", "❌"}
picks = []
try:   # descartadas y alternativas (estado) se guardan para medir pero no cuentan como picks jugados
    _filas = q("SELECT * FROM picks WHERE resultado IS NOT NULL AND (estado IS NULL OR estado='oficial')")
except sqlite3.OperationalError:      # base anterior a la columna estado
    _filas = q("SELECT * FROM picks WHERE resultado IS NOT NULL")
for r in _filas:
    res = str(r["resultado"]).strip().lower()
    if res in GANA:
        r["gano"] = 1
    elif res in PIERDE:
        r["gano"] = 0
    else:
        continue  # empates / pendientes / valores raros fuera
    picks.append(r)
if not picks:
    print("AVISO: ningun valor de 'resultado' fue reconocido; pegame la linea de arriba.")


def roi(grupo):
    tot = 0.0
    n = 0
    for p in grupo:
        if p["precio"] is None:
            continue
        tot += (p["precio"] - 1) if p["gano"] else -1
        n += 1
    return tot / n * 100 if n else float("nan")


def fila(nombre, grupo):
    n = len(grupo)
    g = sum(p["gano"] for p in grupo)
    pf = [p["prob_final"] for p in grupo if p["prob_final"] is not None]
    pred = media(pf) * 100 if pf else float("nan")
    print(f"{nombre:<28} n={n:<4} acierto {pct(g, n)}  predicho {pred:5.1f}%  ROI {roi(grupo):6.1f}%")


titulo(f"1) PICKS RESUELTOS: {len(picks)}  (fuente/prob_final del motor)")
fila("TOTAL", picks)
for fte in sorted({p["fuente"] for p in picks}):
    fila(f"fuente={fte}", [p for p in picks if p["fuente"] == fte])

titulo("2) CALIBRACION (prob_final -> acierto real)")
bins = [(0, .55), (.55, .60), (.60, .65), (.65, .70), (.70, 1.01)]
for lo, hi in bins:
    fila(f"{int(lo*100)}-{int(min(hi,1)*100)}%",
         [p for p in picks if p["prob_final"] is not None and lo <= p["prob_final"] < hi])

titulo("3) MERCADO x DIRECCION")
grupos = defaultdict(list)
for p in picks:
    grupos[(p["mercado"], p["direccion"])].append(p)
for k in sorted(grupos):
    fila(f"{k[0]} {k[1]}", grupos[k])

titulo("4) POR TRAMO DE EDGE (edge en puntos si viene en 0-1, se multiplica por 100)")
def edge_pp(p):
    e = p["edge"]
    if e is None:
        return None
    return e * 100 if abs(e) < 1 else e
tramos = [(0, 5), (5, 8), (8, 12), (12, 20), (20, 999)]
for lo, hi in tramos:
    fila(f"edge {lo}-{hi}pp",
         [p for p in picks if edge_pp(p) is not None and lo <= edge_pp(p) < hi])

titulo("5) UNDER: distancia de la linea al promedio en desviaciones (z = (linea-proy)/sigma)")
print("Si z alto no mejora el acierto, la sigma del motor no refleja la varianza real.")
for dirc in ("UNDER", "OVER"):
    sub = [p for p in picks if str(p["direccion"]).upper() == dirc
           and p["sigma"] and p["proyeccion"] is not None]
    for lo, hi in [(-9, .5), (.5, .8), (.8, 1.1), (1.1, 9)]:
        g = []
        for p in sub:
            z = (p["linea"] - p["proyeccion"]) / p["sigma"]
            if dirc == "OVER":
                z = -z
            if lo <= z < hi:
                g.append(p)
        if g:
            fila(f"{dirc} z {lo}..{hi}", g)

titulo("6) CON/SIN AJUSTE POR BAJAS y companeros_out")
fila("ajuste_bajas=1", [p for p in picks if p["ajuste_bajas"] == 1])
fila("ajuste_bajas=0/None", [p for p in picks if not p["ajuste_bajas"]])
for n in (0, 1, 2, 3):
    fila(f"companeros_out={n}" + ("+" if n == 3 else ""),
         [p for p in picks if p["companeros_out"] is not None
          and (p["companeros_out"] == n if n < 3 else p["companeros_out"] >= 3)])

titulo("7) FLAGS en picks")
for nombre, clave in [("Back-to-back", "back-to-back"), ("Riesgo de blowout", "blowout"),
                      ("Hot streak", "hot streak"), ("Regreso de lesion", "regreso"),
                      ("Propenso a faltas", "faltas")]:
    con_f = [p for p in picks if p["flags"] and clave in str(p["flags"]).lower()]
    sin_f = [p for p in picks if not (p["flags"] and clave in str(p["flags"]).lower())]
    fila(f"con {nombre}", con_f)
    fila(f"sin {nombre}", sin_f)

# --------------------------------------------------------------- lineas
filas = q("""SELECT * FROM lineas
             WHERE valor_real IS NOT NULL AND minutos_real IS NOT NULL""")

titulo(f"8) ERROR DE MINUTOS (real - proyectado), lineas con resultado: {len(filas)}")
vistos = {}
for r in filas:  # un registro por jugador-dia
    k = (r["fecha"], r["jugador"])
    if k not in vistos and r["minutos_proy"] and r["minutos_real"] and r["minutos_real"] > 0:
        vistos[k] = r
jug = list(vistos.values())
print(f"jugadores-dia con minutos: {len(jug)}")


def fila_min(nombre, g):
    d = [r["minutos_real"] - r["minutos_proy"] for r in g]
    if not d:
        print(f"{nombre:<30} n=0")
        return
    mas8 = sum(1 for x in d if x >= 8)
    menos5 = sum(1 for x in d if x <= -5)
    print(f"{nombre:<30} n={len(d):<4} media {media(d):+5.1f}  sd {desv(d):4.1f}  "
          f">=+8: {pct(mas8, len(d))}  <=-5: {pct(menos5, len(d))}")


fila_min("TODOS", jug)
for lo, hi, nom in [(0, 15, "proy <15"), (15, 22, "proy 15-22"), (22, 30, "proy 22-30"), (30, 99, "proy 30+")]:
    fila_min(nom, [r for r in jug if lo <= r["minutos_proy"] < hi])
for lo, hi in [(0, 0), (1, 1), (2, 2), (3, 99)]:
    fila_min(f"companeros_out {lo}" + ("+" if hi == 99 else ""),
             [r for r in jug if r["companeros_out"] is not None and lo <= r["companeros_out"] <= hi])
mins_lib = [r for r in jug if r.get("minutos_liberados") is not None]
for lo, hi in [(0, 1), (1, 15), (15, 30), (30, 999)]:
    fila_min(f"min liberados {lo}-{hi}", [r for r in mins_lib if lo <= r["minutos_liberados"] < hi])
for nombre, clave in [("flag Back-to-back", "back-to-back"), ("flag blowout", "blowout")]:
    fila_min("con " + nombre, [r for r in jug if r["flags"] and clave in str(r["flags"]).lower()])
    fila_min("sin " + nombre, [r for r in jug if not (r["flags"] and clave in str(r["flags"]).lower())])

# ------------------------------------------- modelo vs mercado (todas las lineas)
titulo("9) MODELO vs MERCADO en TODAS las lineas (sin sesgo de seleccion)")
datos = []
for r in filas:
    if r["prob_modelo_over"] is None or r["prob_justa_over"] is None:
        continue
    if r["valor_real"] == r["linea"]:
        continue
    y = 1 if r["valor_real"] > r["linea"] else 0
    datos.append((r["mercado"], r["prob_modelo_over"], r["prob_justa_over"], y))


def brier(rows, w):
    return media([((pm * w + pj * (1 - w)) - y) ** 2 for _, pm, pj, y in rows])


print(f"lineas usadas: {len(datos)}")
if datos:
    print("peso del modelo (0 = solo mercado, 1 = solo modelo) -> Brier:")
    for w in (0, .1, .2, .3, .5, .75, 1.0):
        print(f"  w={w:<5} Brier {brier(datos, w):.4f}")
    mejor = min((w / 100 for w in range(0, 101, 5)), key=lambda w: brier(datos, w))
    print(f"peso optimo global ~ {mejor:.2f}")
    print("\npor mercado (peso optimo y n):")
    por_m = defaultdict(list)
    for d in datos:
        por_m[d[0]].append(d)
    for m, rows in sorted(por_m.items()):
        if len(rows) >= 30:
            w = min((x / 100 for x in range(0, 101, 5)), key=lambda x: brier(rows, x))
            print(f"  {m:<20} n={len(rows):<4} peso optimo {w:.2f}  Brier mercado {brier(rows,0):.4f}  modelo {brier(rows,1):.4f}")

    print("\nsesgo OVER/UNDER del modelo: prob. media de OVER vs frecuencia real de OVER")
    for m, rows in sorted(por_m.items()):
        if len(rows) >= 30:
            print(f"  {m:<20} modelo {media([r[1] for r in rows])*100:5.1f}%  mercado {media([r[2] for r in rows])*100:5.1f}%  real {media([r[3] for r in rows])*100:5.1f}%")

# ------------------------------------------- error de la proyeccion por mercado
titulo("10) ERROR DE LA PROYECCION (valor_real - proyeccion) por mercado")
por_m = defaultdict(list)
for r in filas:
    if r["proyeccion"] is not None:
        por_m[r["mercado"]].append((r["valor_real"] - r["proyeccion"], r["sigma"]))
for m, v in sorted(por_m.items()):
    errs = [e for e, _ in v]
    sg = [s for _, s in v if s]
    print(f"{m:<20} n={len(v):<4} sesgo medio {media(errs):+5.2f}  sd real {desv(errs):5.2f}  sigma del motor (media) {media(sg):5.2f}")
print("\nSi 'sd real' > sigma del motor, el motor subestima la varianza y exagera sus probabilidades.")