"""
Aplica el filtro de la prueba de estrés a los picks YA guardados de un día (solo lectura).

    python filtro_sobre_db.py 2026-11-21 [ruta_a_picks.db] [--calibrado]

--calibrado: los picks se guardaron con USAR_CALIBRACION = True (su sigma ya trae ESCALA_SIGMA).

Reconstruye la prueba desde las columnas guardadas (prob_modelo, prob_justa, prob_final, proyeccion, sigma,
minutos_proy) y cuenta cuántos picks pasaban antes (todos) y cuántos pasan ahora. No modifica la base.
"""
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import engine
import parametros as P
import pick_log

CATEGORIAS = (("Puntos OVER", "Puntos OVER"), ("el mercado da solo", "mercado < 50%"),
              ("bajo estres", "estrés < 55%"), ("edge de", "edge > 8pp"),
              ("faltan datos", "faltan datos"))


def abrir_solo_lectura(ruta):
    return sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)


def motivos_de(f, calibrado=False):
    """Motivos por los que un pick guardado no pasaría hoy (lista vacía = aprobado)."""
    if f["mercado"] not in P.MERCADOS or f["minutos_proy"] is None or f["prob_justa"] is None:
        return ["faltan datos guardados para la prueba (minutos o probabilidad justa)"]
    cand = {"direccion": f["direccion"], "prob_modelo": f["prob_modelo"],
            "prob_justa": f["prob_justa"], "prob_final": f["prob_final"]}
    proy = {"media": f["proyeccion"], "sigma": f["sigma"], "minutos_proy": f["minutos_proy"]}
    r = engine._estres_de(cand, f["mercado"], f["linea"], proy, sigma_ya_escalada=calibrado)
    if r["p_estres"] is None:
        return ["faltan datos guardados para la prueba (minutos o probabilidad justa)"]
    return r["motivos_filtro"]


def rendimiento(filas):
    gan = sum(1 for f in filas if f["resultado"] == "WIN")
    per = sum(1 for f in filas if f["resultado"] == "LOSS")
    con_precio = [f for f in filas if f["resultado"] in ("WIN", "LOSS") and f["precio"]]
    roi = (sum((f["precio"] - 1) if f["resultado"] == "WIN" else -1 for f in con_precio) / len(con_precio)
           if con_precio else None)
    return {"n": len(filas), "ganados": gan, "perdidos": per,
            "acierto": gan / (gan + per) if gan + per else None, "roi": roi}


def evaluar_dia(fecha, ruta=None, calibrado=False):
    conn = abrir_solo_lectura(ruta or pick_log.DB_PATH)
    conn.row_factory = sqlite3.Row
    filas = conn.execute(f"SELECT * FROM picks WHERE fecha=? AND fuente IN ('Oficial','Draftea') "
                         f"AND {pick_log.filtro_oficial(conn)}", (fecha,)).fetchall()
    conn.close()
    filas = [f for f in filas if f["mercado"] in P.MERCADOS]   # solo jugadas de jugador
    aprobados, descartados, motivos = [], [], Counter()
    for f in filas:
        m = motivos_de(f, calibrado)
        if m:
            descartados.append(f)
            for texto in m:
                for clave, nombre in CATEGORIAS:
                    if clave in texto:
                        motivos[nombre] += 1
        else:
            aprobados.append(f)
    return {"fecha": fecha, "antes": rendimiento(filas), "ahora": rendimiento(aprobados),
            "descartados": rendimiento(descartados), "motivos": motivos, "aprobados": aprobados}


def _txt(r):
    ac = f"{r['acierto'] * 100:.1f}%" if r["acierto"] is not None else "s/d"
    roi = f"{r['roi'] * 100:+.1f}%" if r["roi"] is not None else "s/d"
    return f"{r['n']} picks | {r['ganados']}G-{r['perdidos']}P | acierto {ac} | ROI {roi}"


if __name__ == "__main__":
    if len([a for a in sys.argv[1:] if not a.startswith("--")]) < 1:
        raise SystemExit("Uso: python filtro_sobre_db.py YYYY-MM-DD [ruta_a_picks.db] [--calibrado]")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    r = evaluar_dia(args[0], args[1] if len(args) > 1 else None, calibrado="--calibrado" in sys.argv)
    print(f"Picks de jugador del {r['fecha']} (solo lectura)")
    print(f"  Antes (todos):          {_txt(r['antes'])}")
    print(f"  Ahora (pasan filtro):   {_txt(r['ahora'])}")
    print(f"  Descartados:            {_txt(r['descartados'])}")
    print("  Motivos de descarte (un pick puede tener varios):")
    for nombre, n in r["motivos"].most_common():
        print(f"    {nombre}: {n}")
    if r["ahora"]["n"] < 30:
        print("  ⚠️ Muestra pequeña: es una referencia, no una prueba.")