"""
Diagnóstico de calibración sobre picks.db (solo lectura): p_calibrada, precio, modelo vs casino, CLV, minutos y partidos.

    python reporte_calibracion.py [--db ruta_a_picks.db]
"""
import argparse
import contextlib
import math
import sqlite3
import sys
from pathlib import Path

import calibracion as C
import parametros as P
import pick_log
from reporte_db import esquema, existe, n as contar, stats, tabla_ascii

TRAMOS_P = [(0.0, 0.50, "<50"), (0.50, 0.52, "50-52"), (0.52, 0.55, "52-55"), (0.55, 0.58, "55-58"),
            (0.58, 0.61, "58-61"), (0.61, 1.01, "61+")]
TRAMOS_PRECIO = [(0.0, 1.65 + 1e-9, "baja (≤1.65)"), (1.65 + 1e-9, 1.85 + 1e-9, "media (1.66-1.85)"),
                 (1.85 + 1e-9, 99.0, "alta (>1.85)")]


def pct(x, f="{:.1%}"):
    return "—" if x is None else f.format(x)


def media(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def ganados(filas):
    return [f for f in filas if f["resultado"] in ("WIN", "LOSS")]


def y_de(f):
    return 1.0 if f["resultado"] == "WIN" else 0.0


def roi(filas):
    g = [f for f in filas if f["precio"]]
    return sum((f["precio"] - 1.0) if y_de(f) else -1.0 for f in g) / len(g) if g else None


def resumen_grupo(nombre, filas):
    g = ganados(filas)
    return [nombre, len(filas), len(g), pct(media(y_de(f) for f in g)) if g else "—", pct(roi(g), "{:+.1%}")]


def motivos_historicos(f):
    """Por qué el filtro nuevo habría descartado un pick del historial (cambios 1 y 2), usando solo lo que ya traía."""
    m = []
    if (P.FILTRO_EDGE_EXCESIVO and f["prob_modelo"] is not None and f["prob_justa"] is not None
            and C.edge_excesivo((f["prob_modelo"] - f["prob_justa"]) * 100.0)):
        m.append("edge_excesivo")
    if P.DESCARTAR_PUNTOS_OVER and f["mercado"] == "player_points" and f["direccion"] == "OVER":
        m.append("puntos_over")
    return m


def seccion_descartes(filas, ruta_csv=None):
    """Sección 9: qué picks del historial habrían quedado descartados por los cambios 1 y 2, con su acierto y ROI real."""
    L = ["\n=== 9. PICKS DEL HISTORIAL QUE HABRÍAN QUEDADO DESCARTADOS (cambios 1 y 2) ==="]
    jug = [f for f in filas if f["jugador_id"] is not None and f["mercado"] in P.MERCADOS]
    con_m = [(f, motivos_historicos(f)) for f in jug]
    solo_edge = [f for f, m in con_m if m == ["edge_excesivo"]]
    solo_po = [f for f, m in con_m if m == ["puntos_over"]]
    ambos = [f for f, m in con_m if len(m) == 2]
    union = [f for f, m in con_m if m]
    resto = [f for f, m in con_m if not m]
    todos_edge = [f for f, m in con_m if "edge_excesivo" in m]
    todos_po = [f for f, m in con_m if "puntos_over" in m]
    L.append(f"  Edge crudo = prob_modelo - prob_justa del lado jugado; umbral EDGE_CRUDO_MAX_PP = {P.EDGE_CRUDO_MAX_PP:g}pp "
             f"(FILTRO_EDGE_EXCESIVO = {P.FILTRO_EDGE_EXCESIVO}, DESCARTAR_PUNTOS_OVER = {P.DESCARTAR_PUNTOS_OVER}).")
    L.append(tabla_ascii([resumen_grupo("1. edge excesivo (total)", todos_edge),
                          resumen_grupo("2. puntos OVER (total)", todos_po),
                          resumen_grupo("   solo edge", solo_edge), resumen_grupo("   solo puntos OVER", solo_po),
                          resumen_grupo("   ambos (se solapan)", ambos),
                          resumen_grupo("DESCARTADOS (unión)", union),
                          resumen_grupo("SE QUEDAN", resto),
                          resumen_grupo("todos los picks de jugador", jug)],
                         ["grupo", "picks", "con resultado", "acierto", "ROI"]))
    # referencia: ¿y si el umbral fuera 10pp crudos tal cual?
    diez = [f for f in jug if f["prob_modelo"] is not None and f["prob_justa"] is not None
            and (f["prob_modelo"] - f["prob_justa"]) * 100.0 >= 10.0]
    L.append(f"  Referencia: con 10pp crudos tal cual se descartarían {len(diez)} de {len(jug)} picks "
             f"({pct(len(diez) / len(jug)) if jug else '—'}): acierto {pct(media(y_de(f) for f in ganados(diez)))}, "
             f"ROI {pct(roi(ganados(diez)), '{:+.1%}')}.")
    L.append("  Por mercado y lado dentro de los descartados:")
    cab = ["mercado", "lado", "picks", "con resultado", "acierto", "ROI"]
    claves = sorted({(f["mercado"], f["direccion"]) for f in union})
    L.append(tabla_ascii([[m, d] + resumen_grupo("", [f for f in union if (f["mercado"], f["direccion"]) == (m, d)])[1:]
                          for m, d in claves], cab) if claves else "  (ninguno)")
    if ruta_csv:
        import csv
        with open(ruta_csv, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "fecha", "away", "home", "jugador", "mercado", "direccion", "linea", "precio",
                        "prob_modelo", "prob_justa", "edge_crudo_pp", "motivos", "resultado"])
            for f, m in sorted(con_m, key=lambda x: (x[0]["fecha"], x[0]["id"])):
                if m:
                    w.writerow([f["id"], f["fecha"], f["away"], f["home"], f["jugador"], f["mercado"], f["direccion"],
                                f["linea"], f["precio"], f["prob_modelo"], f["prob_justa"],
                                round((f["prob_modelo"] - f["prob_justa"]) * 100.0, 1) if f["prob_modelo"] is not None
                                and f["prob_justa"] is not None else "", "+".join(m), f["resultado"]])
        L.append(f"  Lista completa de los {len(union)} descartados: {ruta_csv}")
    return "\n".join(L)


def seccion_sesgo(conn):
    """Sección 10: sesgo de la proyección por mercado y lado que favorece el modelo (líneas con resultado). Solo
    números: RESTAR_SESGO_MERCADO_LADO sigue apagado hasta que los revises."""
    L = ["\n=== 10. SESGO POR MERCADO Y LADO (solo números; no se aplica) ==="]
    if not existe(conn, "lineas"):
        return "\n".join(L + ["  no existe la tabla lineas"])
    conn.row_factory = sqlite3.Row
    ls = [dict(r) for r in conn.execute("SELECT mercado, linea, proyeccion, valor_real, precio_over, precio_under "
                                        "FROM lineas WHERE valor_real IS NOT NULL AND proyeccion IS NOT NULL")]
    ls = [x for x in ls if x["valor_real"] != x["linea"]]
    cab = ["mercado", "lado del modelo", "n", "proy - real (media)", "acierto del lado", "ya sin sesgo?"]
    filas = []
    for m in sorted({x["mercado"] for x in ls}):
        for lado in ("OVER", "UNDER"):
            g = [x for x in ls if x["mercado"] == m and ((x["proyeccion"] > x["linea"]) == (lado == "OVER"))]
            if not g:
                continue
            sesgo = media(x["proyeccion"] - x["valor_real"] for x in g)
            ac = media(1.0 if ((x["valor_real"] > x["linea"]) == (lado == "OVER")) else 0.0 for x in g)
            filas.append([m, lado, len(g), f"{sesgo:+.2f}", pct(ac), "sí" if abs(sesgo) < 0.15 else "restaría " + f"{sesgo:+.2f}"])
    L.append("  proy - real > 0 = el modelo proyecta de MÁS; lo que se restaría sería ese sesgo. Líneas, no picks: sin sesgo de selección.")
    L.append(tabla_ascii(filas, cab) if filas else "  (sin líneas con resultado)")
    return "\n".join(L)


def seccion_minutos_escenario(conn, n_muestra=12):
    """Sección 11: antes/después del ajuste de minutos por escenario en una muestra de jugador-partido."""
    L = ["\n=== 11. AJUSTE DE MINUTOS POR ESCENARIO: antes / después (PROVISIONAL) ==="]
    if not existe(conn, "lineas") or not existe(conn, "partidos"):
        return "\n".join(L + ["  faltan las tablas lineas o partidos"])
    conn.row_factory = sqlite3.Row
    ps = {(r["fecha"], r["away"], r["home"]): r["spread_local"] for r in conn.execute("SELECT * FROM partidos")}
    vistos, U = set(), []
    for r in conn.execute("SELECT * FROM lineas WHERE minutos_real IS NOT NULL AND minutos_real > 0 "
                          "AND minutos_proy IS NOT NULL"):
        r = dict(r)
        clave = (r["fecha"], r["jugador"])
        sp = ps.get((r["fecha"], r["away"], r["home"]))
        if clave in vistos or sp is None:
            continue
        vistos.add(clave)
        extra = r.get("minutos_extra") or 0.0
        aj = C.ajuste_minutos_escenario(abs(sp), r["minutos_proy"], extra)
        U.append({**r, "spread": sp, "ajuste": aj, "despues": r["minutos_proy"] + aj})
    L.append(f"  AJUSTE_MIN_ESCENARIO = {P.AJUSTE_MIN_ESCENARIO} | BLOWOUT_PONDERADO = {P.BLOWOUT_PONDERADO} | "
             f"parejo {P.MIN_PAREJO_OBSERVADO:+.2f} y spread alto (titular) {P.MIN_SPREAD_ALTO_TITULAR_OBSERVADO:+.2f} "
             f"observados x {P.MIN_ESCENARIO_ENCOGIMIENTO:g}")
    if not U:
        return "\n".join(L + ["  (ningún jugador-partido cruzado con spread todavía)"])
    err0 = media(abs(u["minutos_real"] - u["minutos_proy"]) for u in U)
    err1 = media(abs(u["minutos_real"] - u["despues"]) for u in U)
    sesgo0 = media(u["minutos_real"] - u["minutos_proy"] for u in U)
    sesgo1 = media(u["minutos_real"] - u["despues"] for u in U)
    L.append(f"  {len(U)} jugador-partido con spread de Vegas. Error absoluto medio: antes {err0:.2f} -> después {err1:.2f} min | "
             f"sesgo (real - proy): antes {sesgo0:+.2f} -> después {sesgo1:+.2f}. "
             "OJO: los factores salen de estos mismos datos (dentro de muestra); no es una validación.")
    muestra = sorted(U, key=lambda u: -abs(u["ajuste"]))[:n_muestra]
    L.append(tabla_ascii([[u["jugador"], u["fecha"], f"{u['spread']:+.1f}", f"{u['minutos_proy']:.1f}", f"{u['ajuste']:+.2f}",
                           f"{u['despues']:.1f}", f"{u['minutos_real']:.0f}"] for u in muestra],
                         ["jugador", "fecha", "spread local", "min antes", "ajuste", "min después", "min reales"]))
    return "\n".join(L)


def tabla_tramos(filas, campo, tramos, extra_precio=False):
    """Por tramo de `campo`: n, p media, acierto, ROI (y precio medio / prob. implícita de la cuota)."""
    cab = ["tramo", "n", f"{campo} media", "acierto", "ROI"] + (["1/precio medio"] if extra_precio else [])
    out = []
    for lo, hi, nombre in tramos:
        g = [f for f in filas if f[campo] is not None and lo <= f[campo] < hi]
        if not g:
            continue
        fila = [nombre, len(g), pct(media(f[campo] for f in g)), pct(media(y_de(f) for f in g)),
                pct(roi(g), "{:+.1%}")]
        if extra_precio:
            fila.append(pct(media(1.0 / f["precio"] for f in g if f["precio"])))
        out.append(fila)
    return tabla_ascii(out, cab) if out else "  (sin datos)"


def brier(filas, campo):
    g = [f for f in filas if f[campo] is not None]
    return sum((f[campo] - y_de(f)) ** 2 for f in g) / len(g) if g else None


def logloss(filas, campo):
    g = [f for f in filas if f[campo] is not None]
    return (-sum(math.log(min(max(f[campo], 1e-6), 1 - 1e-6) if y_de(f) else 1 - min(max(f[campo], 1e-6), 1 - 1e-6))
                 for f in g) / len(g)) if g else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=pick_log.DB_PATH)
    ap.add_argument("--salida", help="archivo de texto (UTF-8) donde guardar el reporte, en vez de la pantalla")
    ap.add_argument("--csv-descartes", dest="csv_descartes",
                    help="CSV con la lista completa de picks del historial que se habrían descartado (cambios 1 y 2)")
    a = ap.parse_args()
    conn = sqlite3.connect(Path(a.db).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        if a.salida:      # escribe el archivo directo en UTF-8 (con > de PowerShell se corrompen los acentos)
            with open(a.salida, "w", encoding="utf-8") as f, contextlib.redirect_stdout(f):
                _reporte(conn, a)
            print(f"Reporte guardado en {a.salida}")
        else:
            if hasattr(sys.stdout, "reconfigure"):
                sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            _reporte(conn, a)
    finally:
        conn.close()


def _reporte(conn, a):
    print(f"BASE: {a.db}")

    print("\n=== 2. k EN USO (calibracion.peso_modelo, el que usa el motor ahora) ===")
    print(f"  USAR_CALIBRACION = {P.USAR_CALIBRACION} | USAR_K_CALIBRADO = {P.USAR_K_CALIBRADO} | "
          f"FILTRAR_POR_ESTRES = {P.FILTRAR_POR_ESTRES}")
    estado, msg = C.estado_k()
    print(f"  estado del archivo {P.K_ARCHIVO}: {estado} {msg}")
    print(f"  pesos manuales (si no hay archivo): {C.PESO_MODELO} y {C.PESO_MODELO_DEFECTO} para el resto")
    for m in P.MERCADOS:
        k = C.k_calibrado(m)
        print(f"  {m:<20} k = {C.peso_modelo(m):.2f}  ({'archivo calibrado' if k is not None else 'peso manual'})")

    filas = [dict(r) for r in conn.execute(f"SELECT * FROM picks WHERE {pick_log.filtro_oficial(conn)}")]
    g = ganados(filas)
    print(f"\n(picks con resultado WIN/LOSS: {len(g)} de {len(filas)})")

    print("\n=== 3. RENDIMIENTO POR p_calibrada (prob. calibrada del lado jugado) ===")
    print(tabla_tramos(g, "p_calibrada", TRAMOS_P))
    sin = [f for f in g if f["p_calibrada"] is None]
    print(f"  picks sin p_calibrada (guardados antes de la prueba de estrés): {len(sin)}")

    print("\n=== 4. RENDIMIENTO POR precio (cuota) ===")
    cab = ["cuota", "n", "acierto", "1/cuota media", "acierto - 1/cuota", "ROI"]
    filas_p = []
    for lo, hi, nombre in TRAMOS_PRECIO:
        s = [f for f in g if f["precio"] and lo <= f["precio"] < hi]
        if s:
            imp = media(1.0 / f["precio"] for f in s)
            ac = media(y_de(f) for f in s)
            filas_p.append([nombre, len(s), pct(ac), pct(imp), f"{(ac - imp) * 100:+.1f}pp", pct(roi(s), "{:+.1%}")])
    print("  1/cuota = probabilidad que paga la cuota (con el margen de la casa). Si acierto ≈ 1/cuota, solo pierdes el margen.")
    print(tabla_ascii(filas_p, cab))

    print("\n=== 5. ¿QUIÉN PREDICE MEJOR: casino (prob_justa) o modelo (prob_modelo)? mismos picks ===")
    ambos = [f for f in g if f["prob_justa"] is not None and f["prob_modelo"] is not None]
    print(f"  picks con ambas probabilidades: {len(ambos)}")
    print(tabla_ascii([["casino (prob_justa)", pct(brier(ambos, "prob_justa"), "{:.4f}"), pct(logloss(ambos, "prob_justa"), "{:.4f}")],
                       ["modelo (prob_modelo)", pct(brier(ambos, "prob_modelo"), "{:.4f}"), pct(logloss(ambos, "prob_modelo"), "{:.4f}")],
                       ["final del pick (prob_final)", pct(brier(ambos, "prob_final"), "{:.4f}"), pct(logloss(ambos, "prob_final"), "{:.4f}")],
                       ["calibrada (p_calibrada)", pct(brier([f for f in ambos if f["p_calibrada"] is not None], "p_calibrada"), "{:.4f}"),
                        pct(logloss([f for f in ambos if f["p_calibrada"] is not None], "p_calibrada"), "{:.4f}")]],
                      ["probabilidad", "Brier", "log-loss"]))
    print("  (menor = mejor; son picks que el modelo eligió, no todas las líneas: sesgo de selección)")
    for campo, nombre in (("prob_justa", "casino"), ("prob_modelo", "modelo")):
        print(f"\n  Acierto por tramo de {campo} ({nombre}); si la probabilidad fuera buena, 'acierto' ≈ '{campo} media':")
        print(tabla_tramos(ambos, campo, TRAMOS_P))

    print("\n=== 6. CLV y línea de cierre ===")
    con_cierre = [f for f in filas if f["linea_cierre"] is not None]
    con_clv = [f for f in filas if f["clv"] is not None]
    print(f"  picks con linea_cierre: {len(con_cierre)} de {len(filas)}")
    print(f"  picks con clv: {len(con_clv)} de {len(filas)}")
    if con_clv:
        print(f"  CLV medio: {media(f['clv'] for f in con_clv):+.4f} | con CLV > 0: "
              f"{sum(1 for f in con_clv if f['clv'] > 0)} de {len(con_clv)}")

    print("\n=== 7. lineas.minutos_real vs minutos_proy ===")
    if not existe(conn, "lineas"):
        print("  no existe la tabla lineas")
    else:
        tot = contar(conn, "SELECT COUNT(*) FROM lineas")
        con = contar(conn, "SELECT COUNT(*) FROM lineas WHERE minutos_real IS NOT NULL")
        print(f"  filas con minutos_real: {con} de {tot}")
        L = [dict(r) for r in conn.execute("SELECT * FROM lineas WHERE minutos_real IS NOT NULL AND minutos_proy IS NOT NULL")]

        def fila(nombre, s):
            d = [f["minutos_real"] - f["minutos_proy"] for f in s]
            return [nombre, len(s), f"{media(f['minutos_proy'] for f in s):.1f}", f"{media(f['minutos_real'] for f in s):.1f}",
                    f"{sum(d) / len(d):+.2f}", f"{sum(abs(x) for x in d) / len(d):.2f}"]
        cab = ["", "n", "min proy", "min real", "real - proy", "error abs"]
        print("  Por mercado (real - proy > 0 = el jugador jugó MÁS de lo proyectado):")
        print(tabla_ascii([fila(m, [f for f in L if f["mercado"] == m]) for m in sorted({f["mercado"] for f in L})]
                          + [fila("TODOS", L)], cab))
        print("  Por jugador-partido (una fila por jugador y partido, sin repetir por mercado):")
        vistos, U = set(), []
        for f in L:
            k = (f["fecha"], f["jugador"])
            if k not in vistos:
                vistos.add(k)
                U.append(f)
        print(tabla_ascii([fila("jugador-partido", U)], cab))

        print("\n  Titulares (minutos_proy ≥ 28) según riesgo de blowout:")
        bl = lambda f: "blowout" in (f["flags"] or "").lower()
        tit = [f for f in U if f["minutos_proy"] >= P.BLOWOUT_MIN_TITULAR]
        filas_b = [fila("con flag 'Riesgo de blowout' (spread > 8)", [f for f in tit if bl(f)]) if any(bl(f) for f in tit) else None,
                   fila("sin flag de blowout", [f for f in tit if not bl(f)]) if any(not bl(f) for f in tit) else None]
        print(tabla_ascii([x for x in filas_b if x], cab) if any(filas_b) else "  (sin datos)")
        print("  Nota: el flag aparece cuando el spread supera 8 puntos y el jugador proyecta ≥ 28 min (es lo que usa el motor).")
        if existe(conn, "partidos") and "spread_local" in {c for c, _ in esquema(conn, "partidos")}:
            ps = {(r["fecha"], r["away"], r["home"]): r["spread_local"] for r in conn.execute("SELECT * FROM partidos")}
            ex = [f for f in tit if ps.get((f["fecha"], f["away"], f["home"])) is not None
                  and abs(ps[(f["fecha"], f["away"], f["home"])]) >= 8]
            print("  Con spread real de Vegas ≥ 8 (cruce con la tabla partidos):")
            print(tabla_ascii([fila("titulares, |spread| ≥ 8", ex)], cab) if ex else "  (ningún partido cruzado todavía)")

    print("\n=== 8. TABLA partidos ===")
    if not existe(conn, "partidos"):
        print("  NO EXISTE en esta base")
    else:
        for c, t in esquema(conn, "partidos"):
            print(f"  {c:<20} {t}")
        print(f"  filas: {contar(conn, 'SELECT COUNT(*) FROM partidos')} | con marcador real: "
              f"{contar(conn, 'SELECT COUNT(*) FROM partidos WHERE pts_local_real IS NOT NULL')}")

    print(seccion_descartes(filas, a.csv_descartes))
    print(seccion_sesgo(conn))
    print(seccion_minutos_escenario(conn))


if __name__ == "__main__":
    main()