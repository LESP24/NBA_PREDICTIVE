"""
Calibra cuánto confiar en el modelo frente al mercado (k) con las LÍNEAS guardadas en picks.db. Solo lectura.

    python calibrar_k.py [--db ruta_a_picks.db] [--min-lineas 100] [--guardar]

Probabilidad final = p_mercado + k * (p_modelo - p_mercado), con k de 0 a 1 en pasos de 0.1.
Para cada mercado y para el conjunto se muestra el Brier de cada k (menor = mejor) y se elige el k que lo
minimiza (si hay empate, el más chico). Un k por mercado solo si ese mercado tiene al menos --min-lineas
líneas con resultado; si no, se usa el k global; y si ni el global llega al mínimo, no se calibra nada y el
motor sigue con los pesos manuales de calibracion.py (y lo avisa).
Con --guardar escribe calibracion_k.json, que calibracion.peso_modelo() lee (parametros.USAR_K_CALIBRADO).
Líneas con resultado = tienen valor_real y no empataron con la línea (push). Incluye todo el historial: las
guardadas con USAR_CALIBRACION (versión "+cal") y las anteriores.
"""
import argparse
import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path

import parametros as P
import pick_log

KS = tuple(round(i / 10, 1) for i in range(11))
MIN_LINEAS = 100


def abrir_solo_lectura(ruta):
    return sqlite3.connect(Path(ruta).resolve().as_uri() + "?mode=ro", uri=True)


def cargar_lineas(conn):
    """[(mercado, p_modelo_over, p_mercado_over, over_real 0/1, version)] de las líneas con resultado."""
    conn.row_factory = sqlite3.Row
    filas = conn.execute(
        """SELECT mercado, prob_modelo_over, prob_justa_over, valor_real, linea, version FROM lineas
           WHERE valor_real IS NOT NULL AND prob_modelo_over IS NOT NULL AND prob_justa_over IS NOT NULL""").fetchall()
    return [(f["mercado"], f["prob_modelo_over"], f["prob_justa_over"],
             1.0 if f["valor_real"] > f["linea"] else 0.0, f["version"] or "")
            for f in filas if f["valor_real"] != f["linea"]]


def brier_por_k(datos, ks=KS):
    """datos: lista de (p_modelo, p_mercado, y). Devuelve {k: Brier}."""
    if not datos:
        return {k: None for k in ks}
    return {k: sum((pj + k * (pm - pj) - y) ** 2 for pm, pj, y in datos) / len(datos) for k in ks}


def mejor_k(briers):
    """k de menor Brier (empate: el más chico)."""
    validos = {k: b for k, b in briers.items() if b is not None}
    return min(validos, key=lambda k: (round(validos[k], 12), k)) if validos else None


def calibrar(filas, min_lineas=MIN_LINEAS):
    """filas: salida de cargar_lineas. Devuelve el resultado completo (briers, k elegido y de dónde sale)."""
    todos = [(pm, pj, y) for _, pm, pj, y, _ in filas]
    b_global = brier_por_k(todos)
    g = {"n": len(todos), "briers": b_global, "k_optimo": mejor_k(b_global)}
    g["suficiente"] = g["n"] >= min_lineas
    r = {"n": len(todos), "min_lineas": min_lineas, "global": g, "mercados": {},
         "n_cal": sum(1 for f in filas if f[4].endswith("+cal"))}
    for m in sorted({f[0] for f in filas}):
        datos = [(pm, pj, y) for mm, pm, pj, y, _ in filas if mm == m]
        b = brier_por_k(datos)
        suficiente = len(datos) >= min_lineas
        k_opt = mejor_k(b)
        if suficiente:
            usa, k = "mercado", k_opt
        elif g["suficiente"]:
            usa, k = "global", g["k_optimo"]
        else:
            usa, k = "ninguno", None
        r["mercados"][m] = {"n": len(datos), "briers": b, "k_optimo": k_opt, "suficiente": suficiente,
                            "usa": usa, "k": k, "brier_mercado": b[0.0], "brier_modelo": b[1.0]}
    return r


def a_json(r, n_picks=None):
    """Lo mínimo que lee el motor. n_picks_resueltos: picks oficiales resueltos al generarlo (sirve para saber cuándo
    regenerar el archivo)."""
    return {"generado": datetime.now().isoformat(timespec="seconds"), "n_lineas": r["n"],
            "n_picks_resueltos": n_picks, "min_lineas": r["min_lineas"],
            "global": {"k": r["global"]["k_optimo"] if r["global"]["suficiente"] else None, "n": r["global"]["n"]},
            "mercados": {m: {"k": d["k"], "n": d["n"], "usa": d["usa"]} for m, d in r["mercados"].items()}}


def ruta_json():
    return Path(__file__).resolve().parent / P.K_ARCHIVO


def contar_picks_resueltos(conn):
    """Picks OFICIALES con resultado (WIN/LOSS/PUSH). Descartadas y alternativas no cuentan."""
    try:
        return conn.execute(f"SELECT COUNT(*) FROM picks WHERE resultado IN ('WIN','LOSS','PUSH') "
                            f"AND {pick_log.filtro_oficial(conn)}").fetchone()[0]
    except sqlite3.OperationalError:
        return 0


def _escribir_json(ruta, datos):
    """Escritura atómica: si algo falla a medias, el archivo anterior queda intacto."""
    tmp = Path(str(ruta) + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, ruta)


def regenerar_si_corresponde(db=None, ruta=None, forzar=False):
    """Regenera calibracion_k.json cuando hay K_PICKS_NUEVOS_PARA_REGENERAR picks resueltos nuevos desde la última vez
    (o si el archivo no existe). Nunca levanta una excepción: el motor no debe caerse por esto.
    Devuelve (estado, texto) con estado: regenerado | vigente | sin_muestra | apagado | error."""
    if not P.USAR_K_CALIBRADO or not (P.K_AUTO_REGENERAR or forzar):
        return "apagado", ""
    ruta = Path(ruta) if ruta else ruta_json()
    db = db or pick_log.DB_PATH
    try:
        if not os.path.exists(db):
            return "sin_muestra", "No hay picks.db todavía: el motor usa los pesos manuales."
        conn = abrir_solo_lectura(db)
        try:
            n_picks = contar_picks_resueltos(conn)
            previo = None
            if ruta.exists():
                try:
                    previo = json.loads(ruta.read_text(encoding="utf-8")).get("n_picks_resueltos")
                except (OSError, ValueError, AttributeError):
                    previo = None
            if not forzar and ruta.exists() and previo is not None and n_picks - previo < P.K_PICKS_NUEVOS_PARA_REGENERAR:
                return "vigente", (f"calibracion_k.json vigente: {n_picks - previo} de "
                                   f"{P.K_PICKS_NUEVOS_PARA_REGENERAR} picks nuevos desde que se generó.")
            try:
                filas = cargar_lineas(conn)
            except sqlite3.OperationalError:
                filas = []
        finally:
            conn.close()
        r = calibrar(filas, P.K_MIN_LINEAS_MERCADO)
        if r["n"] == 0:
            return "sin_muestra", "Aún no hay líneas con resultado: el motor usa los pesos manuales."
        _escribir_json(ruta, a_json(r, n_picks))
        return "regenerado", (f"calibracion_k.json regenerado con {r['n']} líneas y {n_picks} picks resueltos "
                              f"(mínimo {P.K_MIN_LINEAS_MERCADO} líneas por mercado; si no llega se usa el k global).")
    except Exception as e:       # noqa: BLE001 - nunca romper el arranque del motor
        return "error", f"No se pudo regenerar calibracion_k.json ({type(e).__name__}): se sigue con el archivo actual."


def texto(r):
    if r["n"] == 0:
        return "No hay líneas con resultado en picks.db. Corre: python pick_log.py resultados <fecha>"
    nombres = {}
    try:
        import parametros as P
        nombres = {m: v["nombre"] for m, v in P.MERCADOS.items()}
    except Exception:
        pass
    L = [f"LÍNEAS CON RESULTADO: {r['n']} ({r['n_cal']} guardadas con la calibración actual, "
         f"{r['n'] - r['n_cal']} anteriores)",
         "p_final = p_mercado + k * (p_modelo - p_mercado)   |   Brier por k (menor = mejor; k=0 es solo mercado, "
         "k=1 solo modelo)", ""]
    cab = f"{'':<18}{'n':>6} " + " ".join(f"{k:>6.1f}" for k in KS) + "   k elegido"
    L.append(cab)
    filas = [("GLOBAL", r["global"])] + [(nombres.get(m, m), d) for m, d in r["mercados"].items()]
    for nombre, d in filas:
        mejor = d["k_optimo"]
        celdas = " ".join(f"{d['briers'][k]:>6.4f}" + ("*" if k == mejor else " ") if d["briers"][k] is not None
                          else f"{'—':>7}" for k in KS)
        if nombre == "GLOBAL":
            decision = f"{mejor:.1f}" if d["suficiente"] else "sin muestra"
        else:
            decision = "sin muestra" if d["k"] is None else f"{d['k']:.1f} ({'propio' if d['usa'] == 'mercado' else 'global'})"
        L.append(f"{nombre:<18}{d['n']:>6} {celdas}  {decision}".rstrip())
    L.append("(* = k de menor Brier en esa fila)")
    L.append("")
    L.append(f"MUESTRA (mínimo {r['min_lineas']} líneas para un k propio por mercado):")
    for m, d in r["mercados"].items():
        estado = "k propio" if d["suficiente"] else (f"insuficiente: falta{'n' if r['min_lineas'] - d['n'] != 1 else ''} "
                                                      f"{r['min_lineas'] - d['n']}; usa {d['usa']}")
        L.append(f"  {nombres.get(m, m):<16} {d['n']:>5} líneas → {estado}")
    if not r["global"]["suficiente"]:
        L.append(f"⚠️ Ni el conjunto llega a {r['min_lineas']} líneas: no se calibra y el motor sigue con los pesos manuales.")
    else:
        L.append("Lectura: si el k elegido es ~0 el mercado le gana al modelo en esa fila; si es ~1 el modelo "
                 "no aporta error extra. Diferencias de Brier de milésimas con pocas líneas son ruido.")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Calibra k (peso del modelo vs mercado) con picks.db.")
    ap.add_argument("--db", default=pick_log.DB_PATH)
    ap.add_argument("--min-lineas", type=int, default=P.K_MIN_LINEAS_MERCADO,
                    help="líneas mínimas por mercado para darle k propio (parametros.K_MIN_LINEAS_MERCADO)")
    ap.add_argument("--guardar", action="store_true", help="escribe calibracion_k.json para el motor")
    args = ap.parse_args()
    conn = abrir_solo_lectura(args.db)
    try:
        filas = cargar_lineas(conn)
    except sqlite3.OperationalError:       # picks.db sin tabla `lineas`
        filas = []
    n_picks = contar_picks_resueltos(conn)
    conn.close()
    r = calibrar(filas, args.min_lineas)
    print(texto(r))
    if args.guardar:
        if r["n"] == 0:
            print("\nNo se guardó nada: no hay líneas con resultado.")
        else:
            ruta = ruta_json()
            _escribir_json(ruta, a_json(r, n_picks))
            print(f"\nGuardado en {ruta}")


if __name__ == "__main__":
    main()