"""
ETAPA 4 - Registro de picks y backtest.

    python pick_log.py resultados [YYYY-MM-DD]   # llena resultados reales de picks pendientes
    python pick_log.py cierre [YYYY-MM-DD]       # guarda la línea de cierre (correr cerca del tip-off)
    python pick_log.py resumen                   # acierto, ROI, calibración y CLV

Cada análisis guarda las jugadas que el modelo marcó; "resultados" las compara con lo que
pasó de verdad. Sin cientos de picks registrados, cualquier métrica es ruido.

Cada jugada guarda además el tipo de juego (regular / play-in / playoffs) y los factores
que estaban activos (interruptores de parametros.py y notas del pick), para poder evaluar
después si un factor realmente ayuda.
"""
import json
import os
import sqlite3
import sys
from datetime import date

import parametros as P
from utils import normalizar_nombre

DB_PATH = os.getenv("PICKS_DB", "picks.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS picks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado TEXT DEFAULT CURRENT_TIMESTAMP,
    fecha TEXT NOT NULL,
    away TEXT, home TEXT, equipo TEXT,
    jugador TEXT NOT NULL, jugador_id INTEGER,
    mercado TEXT NOT NULL, direccion TEXT NOT NULL, fuente TEXT NOT NULL,
    linea REAL NOT NULL, precio REAL,
    proyeccion REAL, sigma REAL,
    prob_modelo REAL, prob_justa REAL, prob_final REAL, edge REAL, ev REAL,
    resultado TEXT, valor_real REAL,
    linea_cierre REAL, clv REAL,
    tipo_juego TEXT, factores TEXT,
    minutos_proy REAL, flags TEXT, ajuste_bajas INTEGER, companeros_out INTEGER
)
"""
# Columnas añadidas después de la primera versión: se agregan a bases de datos existentes sin perder datos
COLUMNAS_NUEVAS = {"tipo_juego": "TEXT", "factores": "TEXT",
                   "minutos_proy": "REAL", "flags": "TEXT", "ajuste_bajas": "INTEGER", "companeros_out": "INTEGER"}

# Todas las líneas analizadas (no solo los picks): permite comparar modelo vs línea sin sesgo de selección
SCHEMA_LINEAS = """
CREATE TABLE IF NOT EXISTS lineas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado TEXT DEFAULT CURRENT_TIMESTAMP,
    fecha TEXT NOT NULL,
    away TEXT, home TEXT, equipo TEXT,
    jugador TEXT NOT NULL, jugador_id INTEGER,
    mercado TEXT NOT NULL, linea REAL NOT NULL,
    precio_over REAL, precio_under REAL,
    proyeccion REAL, sigma REAL, minutos_proy REAL,
    prob_modelo_over REAL, prob_justa_over REAL,
    flags TEXT, companeros_out INTEGER, ajuste_bajas INTEGER,
    version TEXT, tipo_juego TEXT,
    es_pick INTEGER, direccion_pick TEXT,
    valor_real REAL, minutos_real REAL,
    minutos_liberados REAL, tiros_liberados REAL
)
"""
# Columnas agregadas después de crear la tabla: se añaden solas a un picks.db existente
COLUMNAS_NUEVAS_LINEAS = {"minutos_liberados": "REAL", "tiros_liberados": "REAL"}
CAMPOS_LINEA = ("fecha", "away", "home", "equipo", "jugador", "jugador_id", "mercado", "linea",
                "precio_over", "precio_under", "proyeccion", "sigma", "minutos_proy",
                "prob_modelo_over", "prob_justa_over", "flags", "companeros_out", "ajuste_bajas",
                "version", "tipo_juego", "es_pick", "direccion_pick",
                "minutos_liberados", "tiros_liberados")

FACTORES_RESUMEN = ("lesiones_equipo", "onoff", "descanso_viaje", "defensa_posicion")

CAMPOS_PICK = ("fecha", "away", "home", "equipo", "jugador", "jugador_id", "mercado", "direccion",
               "fuente", "linea", "precio", "proyeccion", "sigma", "prob_modelo", "prob_justa",
               "prob_final", "edge", "ev")


def _migrar(conn):
    """Agrega las columnas nuevas a un picks.db antiguo (conserva todos tus registros)."""
    existentes = {r["name"] for r in conn.execute("PRAGMA table_info(picks)").fetchall()}
    for nombre, tipo in COLUMNAS_NUEVAS.items():
        if nombre not in existentes:
            conn.execute(f"ALTER TABLE picks ADD COLUMN {nombre} {tipo}")
    existentes_l = {r["name"] for r in conn.execute("PRAGMA table_info(lineas)").fetchall()}
    for nombre, tipo in COLUMNAS_NUEVAS_LINEAS.items():
        if existentes_l and nombre not in existentes_l:   # solo si la tabla lineas existe
            conn.execute(f"ALTER TABLE lineas ADD COLUMN {nombre} {tipo}")
    conn.commit()


def _conectar():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    conn.execute(SCHEMA_LINEAS)
    _migrar(conn)
    return conn


# ---------------------------------------------------------------------------
# REGISTRO
# ---------------------------------------------------------------------------
def registrar_picks(res):
    """
    Guarda los picks de un análisis. El último análisis de un partido reemplaza al anterior
    mientras no tenga resultados (así lo que queda es la versión más cercana al tip-off).
    """
    picks = list(res["picks"]) + list(res.get("picks_partido", []))
    tipo = res.get("tipo_juego") or "regular"
    globales = list(res.get("factores_activos", []))

    filas = []
    for p in picks:
        fila = {k: p.get(k) for k in CAMPOS_PICK}
        fila["minutos_proy"] = p.get("minutos_proy")
        fila["flags"] = " | ".join(p.get("flags", [])) if p.get("flags") else None
        fila["ajuste_bajas"] = p.get("ajuste_bajas")
        fila["companeros_out"] = p.get("companeros_out")
        fila["tipo_juego"] = tipo
        fila["factores"] = json.dumps(globales + list(p.get("flags") or []), ensure_ascii=False)
        filas.append(fila)

    conn = _conectar()
    with conn:
        conn.execute("DELETE FROM picks WHERE fecha=? AND away=? AND home=? AND resultado IS NULL",
                     (res["fecha"], res["away"], res["home"]))
        conn.executemany(
            """INSERT INTO picks (fecha, away, home, equipo, jugador, jugador_id, mercado, direccion,
                                  fuente, linea, precio, proyeccion, sigma, prob_modelo, prob_justa,
                                  prob_final, edge, ev, tipo_juego, factores,
                                  minutos_proy, flags, ajuste_bajas, companeros_out)
               VALUES (:fecha, :away, :home, :equipo, :jugador, :jugador_id, :mercado, :direccion,
                       :fuente, :linea, :precio, :proyeccion, :sigma, :prob_modelo, :prob_justa,
                       :prob_final, :edge, :ev, :tipo_juego, :factores,
                      :minutos_proy, :flags, :ajuste_bajas, :companeros_out)""",
            filas)
    conn.close()
    return len(filas)


def registrar_lineas(res):
    """
    Guarda TODAS las líneas analizadas de un partido (res["lineas"]), con o sin pick.
    Reemplaza la versión anterior del mismo partido mientras no tenga resultado
    (valor_real y minutos_real vacíos; un jugador que no jugó queda con minutos_real = 0).
    Devuelve cuántas filas guardó.
    """
    lineas = list(res.get("lineas") or [])
    if not lineas:
        return 0
    filas = [{k: l.get(k) for k in CAMPOS_LINEA} for l in lineas]
    conn = _conectar()
    with conn:
        conn.execute("DELETE FROM lineas WHERE fecha=? AND away=? AND home=? "
                     "AND valor_real IS NULL AND minutos_real IS NULL",
                     (res["fecha"], res["away"], res["home"]))
        conn.executemany(
            """INSERT INTO lineas (fecha, away, home, equipo, jugador, jugador_id, mercado, linea,
                                   precio_over, precio_under, proyeccion, sigma, minutos_proy,
                                   prob_modelo_over, prob_justa_over, flags, companeros_out, ajuste_bajas,
                                   version, tipo_juego, es_pick, direccion_pick,
                                   minutos_liberados, tiros_liberados)
               VALUES (:fecha, :away, :home, :equipo, :jugador, :jugador_id, :mercado, :linea,
                       :precio_over, :precio_under, :proyeccion, :sigma, :minutos_proy,
                       :prob_modelo_over, :prob_justa_over, :flags, :companeros_out, :ajuste_bajas,
                       :version, :tipo_juego, :es_pick, :direccion_pick,
                       :minutos_liberados, :tiros_liberados)""",
            filas)
    conn.close()
    return len(filas)


# ---------------------------------------------------------------------------
# RESULTADOS REALES
# ---------------------------------------------------------------------------
def _resolver(direccion, linea, valor):
    if valor == linea:
        return "PUSH"
    gana_over = valor > linea
    return "WIN" if gana_over == (direccion == "OVER") else "LOSS"


def _resolver_partido(mercado, direccion, linea, away_pts, home_pts):
    """Devuelve (resultado, valor_real) de una jugada de partido con el marcador final."""
    if mercado == "game_total":
        total = away_pts + home_pts
        return _resolver(direccion, linea, total), float(total)

    margen_lado = (away_pts - home_pts) if direccion == "VISITANTE" else (home_pts - away_pts)
    if mercado == "game_ml":
        resultado = "WIN" if margen_lado > 0 else ("PUSH" if margen_lado == 0 else "LOSS")
    else:   # game_spread: 'linea' es la del lado elegido (MIN -2.5 => -2.5)
        v = margen_lado + linea
        resultado = "WIN" if v > 0 else ("PUSH" if v == 0 else "LOSS")
    return resultado, float(margen_lado)


def actualizar_resultados(fecha=None):
    """Llena resultado y valor_real de picks pendientes de partidos ya jugados. Devuelve cuántos."""
    from daily_schedule import get_final_scores    # imports tardíos: solo se necesitan aquí
    from fetch_data import get_resultado_jugador

    hoy = str(date.today())
    conn = _conectar()
    if fecha:
        filas = conn.execute("SELECT * FROM picks WHERE resultado IS NULL AND fecha=?", (fecha,)).fetchall()
    else:
        filas = conn.execute("SELECT * FROM picks WHERE resultado IS NULL AND fecha<?", (hoy,)).fetchall()

    cache, marcadores, actualizados = {}, {}, 0
    with conn:
        for f in filas:
            if f["mercado"] in P.MERCADOS_PARTIDO:
                if f["fecha"] not in marcadores:
                    try:
                        marcadores[f["fecha"]] = get_final_scores(f["fecha"])
                    except Exception:
                        marcadores[f["fecha"]] = {}
                final = marcadores[f["fecha"]].get(f"{f['away']}@{f['home']}")
                if final is None:
                    continue   # aún no termina (o no hay dato): se deja pendiente, no se anula
                resultado, valor = _resolver_partido(f["mercado"], f["direccion"], f["linea"], *final)
                conn.execute("UPDATE picks SET resultado=?, valor_real=? WHERE id=?", (resultado, valor, f["id"]))
                actualizados += 1
                continue

            col = tuple(P.MERCADOS[f["mercado"]]["cols"])
            clave = (f["jugador_id"], f["fecha"], col)
            if clave not in cache:
                try:
                    cache[clave] = get_resultado_jugador(f["jugador_id"], f["fecha"], col)
                except Exception:
                    cache[clave] = "ERROR"
            valor = cache[clave]
            if valor == "ERROR":
                continue

            if valor is None:
                if f["fecha"] >= hoy:
                    continue   # el partido aún no se juega o no hay dato
                conn.execute("UPDATE picks SET resultado='VOID' WHERE id=?", (f["id"],))
            else:
                resultado = _resolver(f["direccion"], f["linea"], valor)
                conn.execute("UPDATE picks SET resultado=?, valor_real=? WHERE id=?",
                             (resultado, valor, f["id"]))
            actualizados += 1
    conn.close()
    return actualizados


def actualizar_resultados_lineas(fecha=None):
    """
    Llena valor_real y minutos_real de las líneas pendientes de partidos ya jugados.
    Si el jugador no jugó queda minutos_real = 0 y valor_real vacío (no cuenta en comparaciones).
    Si la consulta falla, la fila sigue pendiente. Devuelve cuántas líneas se resolvieron.
    """
    from fetch_data import get_resultado_jugador    # import tardío: solo se necesita aquí

    hoy = str(date.today())
    conn = _conectar()
    pendiente = "valor_real IS NULL AND minutos_real IS NULL"
    if fecha:
        filas = conn.execute(f"SELECT * FROM lineas WHERE {pendiente} AND fecha=?", (fecha,)).fetchall()
    else:
        filas = conn.execute(f"SELECT * FROM lineas WHERE {pendiente} AND fecha<?", (hoy,)).fetchall()

    cache_min, cache_val, actualizados = {}, {}, 0
    with conn:
        for f in filas:
            clave_min = (f["jugador_id"], f["fecha"])
            if clave_min not in cache_min:
                try:
                    cache_min[clave_min] = get_resultado_jugador(f["jugador_id"], f["fecha"], "MIN")
                except Exception:
                    cache_min[clave_min] = "ERROR"
            minutos = cache_min[clave_min]
            if minutos == "ERROR":
                continue

            if minutos is None or minutos <= 0:
                if f["fecha"] >= hoy:
                    continue   # el partido aún no se juega o no hay dato
                conn.execute("UPDATE lineas SET minutos_real=0 WHERE id=?", (f["id"],))
                actualizados += 1
                continue

            col = tuple(P.MERCADOS[f["mercado"]]["cols"])
            clave_val = (f["jugador_id"], f["fecha"], col)
            if clave_val not in cache_val:
                try:
                    cache_val[clave_val] = get_resultado_jugador(f["jugador_id"], f["fecha"], col)
                except Exception:
                    cache_val[clave_val] = "ERROR"
            valor = cache_val[clave_val]
            if valor == "ERROR" or valor is None:
                continue
            conn.execute("UPDATE lineas SET valor_real=?, minutos_real=? WHERE id=?",
                         (valor, float(minutos), f["id"]))
            actualizados += 1
    conn.close()
    return actualizados


# ---------------------------------------------------------------------------
# CLV (línea de cierre)
# ---------------------------------------------------------------------------
def actualizar_cierres(fecha=None):
    """
    Guarda la línea de cierre de los picks 'Oficial'. CLV positivo = tu línea fue mejor que
    la de cierre. Correr poco antes del partido; cuesta créditos de The Odds API por partido.
    """
    from odds_api import obtener_lineas_partido

    fecha = fecha or str(date.today())
    conn = _conectar()
    partidos = conn.execute(
        "SELECT DISTINCT away, home FROM picks WHERE fecha=? AND fuente='Oficial' AND linea_cierre IS NULL",
        (fecha,)).fetchall()

    actualizados = 0
    for p in partidos:
        lineas, _ = obtener_lineas_partido(p["away"], p["home"])
        lineas_norm = {normalizar_nombre(n): d for n, d in lineas.items()}
        filas = conn.execute(
            "SELECT * FROM picks WHERE fecha=? AND away=? AND home=? AND fuente='Oficial'",
            (fecha, p["away"], p["home"])).fetchall()
        with conn:
            for f in filas:
                cierre = lineas_norm.get(normalizar_nombre(f["jugador"]), {}).get("mercados", {}).get(f["mercado"])
                if not cierre:
                    continue
                clv = (cierre["linea"] - f["linea"]) if f["direccion"] == "OVER" else (f["linea"] - cierre["linea"])
                conn.execute("UPDATE picks SET linea_cierre=?, clv=? WHERE id=?",
                             (cierre["linea"], clv, f["id"]))
                actualizados += 1
    conn.close()
    return actualizados


# ---------------------------------------------------------------------------
# RESUMEN
# ---------------------------------------------------------------------------
def _bloque(filas):
    gan = sum(1 for f in filas if f["resultado"] == "WIN")
    per = sum(1 for f in filas if f["resultado"] == "LOSS")
    push = sum(1 for f in filas if f["resultado"] == "PUSH")
    decididos = gan + per
    acierto = gan / decididos if decididos else None
    return gan, per, push, acierto


def _factores_de(fila):
    try:
        return json.loads(fila["factores"]) if fila["factores"] else []
    except (json.JSONDecodeError, TypeError):
        return []


def resumen_texto():
    conn = _conectar()
    total = conn.execute("SELECT COUNT(*) c FROM picks").fetchone()["c"]
    resueltos = conn.execute("SELECT * FROM picks WHERE resultado IN ('WIN','LOSS','PUSH')").fetchall()
    pendientes = conn.execute("SELECT COUNT(*) c FROM picks WHERE resultado IS NULL").fetchone()["c"]
    conn.close()

    L = ["📊 RESUMEN DEL REGISTRO DE PICKS",
         f"Total: {total} | Resueltos: {len(resueltos)} | Pendientes: {pendientes}"]
    if not resueltos:
        L.append("Aún no hay picks resueltos. Corre 'resultados' después de los partidos.")
        return "\n".join(L)

    for fuente in ("Oficial", "Draftea"):
        filas = [f for f in resueltos if f["fuente"] == fuente]
        if not filas:
            continue
        gan, per, push, acierto = _bloque(filas)
        prob_media = sum(f["prob_final"] for f in filas) / len(filas)
        L.append(f"\n— {fuente}: {gan}G-{per}P-{push}E | "
                 f"acierto {acierto * 100:.1f}% vs prob. predicha {prob_media * 100:.1f}%"
                 if acierto is not None else f"\n— {fuente}: sin picks decididos")

        con_precio = [f for f in filas if f["precio"] and f["resultado"] != "PUSH"]
        if con_precio:
            beneficio = sum((f["precio"] - 1) if f["resultado"] == "WIN" else -1 for f in con_precio)
            L.append(f"  ROI (1u plano): {beneficio / len(con_precio) * 100:+.1f}% sobre {len(con_precio)} picks")

        decididos = [f for f in filas if f["resultado"] in ("WIN", "LOSS")]
        if decididos:
            brier = sum((f["prob_final"] - (1 if f["resultado"] == "WIN" else 0)) ** 2
                        for f in decididos) / len(decididos)
            L.append(f"  Brier: {brier:.3f} (0.25 = tirar una moneda; menor es mejor)")

        clvs = [f["clv"] for f in filas if f["clv"] is not None]
        if clvs:
            L.append(f"  CLV promedio: {sum(clvs) / len(clvs):+.2f} pts de línea ({len(clvs)} picks)")

    L.append("\nPor mercado (acierto):")
    nombres = {**{k: v["nombre"] for k, v in P.MERCADOS.items()}, **P.MERCADOS_PARTIDO}
    for mercado, nombre in nombres.items():
        gan, per, _, acierto = _bloque([f for f in resueltos if f["mercado"] == mercado])
        if gan + per:
            L.append(f"  {nombre}: {acierto * 100:.0f}% ({gan}G-{per}P)")

    # Por tipo de juego (solo si hay más de un tipo; los registros antiguos cuentan como regular)
    tipos = {(f["tipo_juego"] or "regular") for f in resueltos}
    if len(tipos) > 1:
        L.append("\nPor tipo de juego (acierto vs prob. predicha):")
        for tipo in sorted(tipos):
            filas = [f for f in resueltos if (f["tipo_juego"] or "regular") == tipo
                     and f["resultado"] in ("WIN", "LOSS")]
            if filas:
                gan, per, _, acierto = _bloque(filas)
                pred = sum(f["prob_final"] for f in filas) / len(filas)
                L.append(f"  {tipo}: {acierto * 100:.0f}% vs {pred * 100:.0f}% ({gan}G-{per}P)")

    # Por factor activo: ¿los picks con lesiones de equipo / on/off / contexto aciertan como se predice?
    factores = {}
    for f in resueltos:
        if f["resultado"] not in ("WIN", "LOSS"):
            continue
        for nombre in _factores_de(f):
            if nombre in FACTORES_RESUMEN or nombre.startswith("tipo_juego:"):
                factores.setdefault(nombre, []).append(f)
    if factores:
        L.append("\nPor factor activo (acierto vs prob. predicha):")
        for nombre, filas in sorted(factores.items()):
            gan, per, _, acierto = _bloque(filas)
            pred = sum(f["prob_final"] for f in filas) / len(filas)
            L.append(f"  {nombre}: {acierto * 100:.0f}% vs {pred * 100:.0f}% (n={len(filas)})")

    L.append("\nCalibración (prob. predicha → acierto real):")
    tramos = [(0.50, 0.55), (0.55, 0.60), (0.60, 0.65), (0.65, 1.01)]
    for lo, hi in tramos:
        filas = [f for f in resueltos if lo <= f["prob_final"] < hi and f["resultado"] in ("WIN", "LOSS")]
        if filas:
            real = sum(1 for f in filas if f["resultado"] == "WIN") / len(filas)
            pred = sum(f["prob_final"] for f in filas) / len(filas)
            L.append(f"  {lo * 100:.0f}-{min(hi, 1) * 100:.0f}%: predicho {pred * 100:.0f}% → real {real * 100:.0f}% (n={len(filas)})")

    if len(resueltos) < 100:
        L.append(f"\n⚠️ Solo {len(resueltos)} picks resueltos: la muestra es pequeña. "
                 "No ajustes parámetros con menos de ~100–200.")
    return "\n".join(L)


if __name__ == "__main__":
    comando = sys.argv[1] if len(sys.argv) > 1 else "resumen"
    fecha_arg = sys.argv[2] if len(sys.argv) > 2 else None

    if comando == "resultados":
        print(f"Resultados actualizados: {actualizar_resultados(fecha_arg)}")
        print(f"Líneas con resultado: {actualizar_resultados_lineas(fecha_arg)}")
    elif comando == "cierre":
        print(f"Líneas de cierre guardadas: {actualizar_cierres(fecha_arg)}")
    elif comando == "resumen":
        print(resumen_texto())
    else:
        print("Uso: python pick_log.py [resultados|cierre|resumen] [YYYY-MM-DD]")