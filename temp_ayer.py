import random
import sqlite3
import sys

if len(sys.argv) < 2:
    sys.exit("Uso: python temp_ayer.py AAAA-MM-DD")
fecha = sys.argv[1]

con = sqlite3.connect("picks.db")
filas = con.execute(
    "SELECT away, home, jugador, mercado, linea, valor_real, prob_modelo_over, "
    "prob_justa_over, es_pick, direccion_pick, minutos_proy, minutos_real, flags "
    "FROM lineas WHERE fecha = ?", (fecha,)).fetchall()

pend = sum(1 for f in filas if f[5] is None and f[11] is None)
no_jugo = sum(1 for f in filas if f[11] == 0)
res = [f for f in filas if f[5] is not None and f[5] != f[4]
       and f[6] is not None and f[7] is not None]
partidos = sorted({(f[0], f[1]) for f in res})
print("FECHA", fecha)
print("lineas", len(filas), "| pendientes", pend, "| no jugaron", no_jugo,
      "| con resultado (sin push)", len(res), "| partidos", len(partidos))
if pend:
    print("AVISO: hay lineas pendientes; corre pick_log.py resultados cuando la NBA publique.")
if not res:
    sys.exit()

# 1) Picks: lo declarado contra lo real
n = g = 0
decl = mer = 0.0
for f in res:
    if f[8] != 1:
        continue
    over = f[9] == "OVER"
    pm = f[6] if over else 1 - f[6]
    pj = f[7] if over else 1 - f[7]
    n += 1
    g += 1 if (f[5] > f[4]) == over else 0
    decl += 0.5 * pm + 0.5 * pj
    mer += pj
print("\n1) PICKS (lineas de casino)")
if n:
    print("   n", n, "| ganados", g, "| acierto %", round(100 * g / n, 1))
    print("   prob final declarada %", round(100 * decl / n, 1),
          "| prob mercado %", round(100 * mer / n, 1))
    print("   ventaja declarada (pts)", round(100 * (decl - mer) / n, 1),
          "| ventaja real (pts)", round(100 * (g - mer) / n, 1))

# 2) Peso del modelo: Brier y peso optimo (todas las lineas)
print("\n2) PESO DEL MODELO (todas las lineas con resultado)")
for w in (0, 0.25, 0.5, 1):
    b = sum(((w * f[6] + (1 - w) * f[7]) - (1.0 if f[5] > f[4] else 0.0)) ** 2
            for f in res) / len(res)
    print("   peso", w, "-> Brier", round(b, 4))


def w_opt(sel):
    sxy = sxx = 0.0
    for f in sel:
        x = f[6] - f[7]
        d = (1.0 if f[5] > f[4] else 0.0) - f[7]
        sxy += x * d
        sxx += x * x
    return sxy / sxx if sxx else float("nan")


por_partido = {}
for f in res:
    por_partido.setdefault((f[0], f[1]), []).append(f)
G = list(por_partido.values())
random.seed(1)
bs = sorted(w_opt([f for g_ in (random.choice(G) for _ in G) for f in g_]) for _ in range(3000))
print("   peso optimo", round(w_opt(res), 3),
      "| IC95% por partido [", round(bs[75], 2), ",", round(bs[2925], 2), "]")

# 3) Minutos: error donde no hay flags que reduzcan minutos
tags = ("Riesgo de blowout", "Back-to-back", "Propenso a faltas", "Regreso de lesi")
vistos = {}
for f in filas:
    if f[11] and f[11] > 0 and f[10] is not None:
        vistos[(f[2], f[0], f[1])] = (f[11] - f[10], f[12] or "")
sin = [d for d, fl in vistos.values() if not any(t in fl for t in tags)]
print("\n3) MINUTOS (real - proyectado)")
if sin:
    print("   sin flags: n", len(sin), "| media", round(sum(sin) / len(sin), 2))