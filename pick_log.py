"""
ETAPA 4 - Registro de picks y backtest.

    python pick_log.py resultados [YYYY-MM-DD]   # llena resultados reales de picks, líneas y marcadores pendientes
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
import shutil
import sqlite3
import sys
from datetime import date

import etiquetas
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
# Prueba de estrés (calibracion.py) y extras de minutos/puntos que entraron a la proyección.
# min_estres/p_estres/p_calibrada solo se llenan en jugadas con pick; minutos_extra y extra_puntos
# distinguen casino de Draftea cuando AJUSTAR_MINUTOS_POR_BAJAS está apagado.
CAMPOS_FASE2 = ("min_estres", "p_estres", "p_calibrada", "minutos_extra", "extra_puntos")
# Efecto de las bajas por jugador, en modo sombra (efecto_bajas.py): solo en `lineas`
CAMPOS_BAJAS = ("bajas_extra", "bajas_n_sin")
# Factores del modelo en modo sombra (parametros.FACTORES_SOMBRA): solo en `lineas`
CAMPOS_FACTORES = ("f_def", "f_pace", "f_pos")

# Datos para medir (bloques 3 y 5). Los picks viejos quedan con estas columnas vacías (NULL); NULL en `estado`
# significa "oficial" (todo lo registrado antes de estos cambios fue un pick oficial).
#   estado: oficial | descartada_edge | descartada_puntos_over | descartada_estres | alternativa | radar
CAMPOS_PICK_NUEVOS = {
    "estado": "TEXT", "motivo_descarte": "TEXT", "reemplazada_por": "TEXT", "razon_pick": "TEXT",
    "spread_vegas": "REAL", "total_vegas": "REAL", "etiqueta_colchon": "TEXT", "colchon_sigmas": "REAL",
    "min_estres_menos": "REAL", "p_estres_menos": "REAL", "prob_paliza": "REAL", "ajuste_escenario_min": "REAL",
    "minutos_extra_sombra": "REAL", "extra_puntos_sombra": "REAL",
    "f_b2b": "INTEGER", "f_hot_streak": "INTEGER", "f_blowout": "INTEGER", "f_min_bajas": "REAL",
    "dvp_pos": "TEXT", "dvp_permite_pct": "REAL", "zona_2p_pct": "REAL", "zona_3p_pct": "REAL",
    "rival_ritmo": "REAL", "rival_ritmo_rank": "INTEGER", "rival_3p_perm": "REAL", "rival_3p_rank": "INTEGER",
    "rival_reb_perm": "REAL", "rival_reb_rank": "INTEGER",
    "rival_ast_perm_rank": "INTEGER", "rival_ft_perm_rank": "INTEGER", "rival_3pa_perm_rank": "INTEGER",
    "rival_oreb_perm_rank": "INTEGER", "rival_tov_prop_rank": "INTEGER", "score_radar": "REAL",
    "defensor_especifico": "TEXT",      # punto 12: queda vacío a propósito (no implementado)
    "hueco_no_descontado": "INTEGER",   # punto 13: solo se llena cuando existe línea de cierre
}
CAMPOS_LINEA_NUEVOS = {k: "REAL" for k in ("spread_vegas", "total_vegas", "min_estres_menos", "p_estres_menos",
                                           "prob_paliza", "ajuste_escenario_min", "minutos_extra_sombra",
                                           "extra_puntos_sombra")}
ESTADOS_NO_OFICIALES = ("descartada_edge", "descartada_puntos_over", "descartada_estres", "alternativa", "radar")

# Columnas añadidas después de la primera versión: se agregan a bases de datos existentes sin perder datos
COLUMNAS_NUEVAS = {"tipo_juego": "TEXT", "factores": "TEXT",
                   "minutos_proy": "REAL", "flags": "TEXT", "ajuste_bajas": "INTEGER", "companeros_out": "INTEGER",
                   **dict.fromkeys(CAMPOS_FASE2, "REAL"), **CAMPOS_PICK_NUEVOS}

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
# Un renglón por partido: marcador/margen/total proyectados, spread y total de Vegas y, cuando termina,
# el marcador final (pick_log.py resultados). Se mide con evaluar_partidos.py.
# Ajuste del marcador por bajas (bajas_marcador.py): los campos pts_local, total, etc. guardan el marcador FINAL
# (con ajuste si ajuste_marcador = 1) y los *_base el marcador SIN ajuste, para compararlos con evaluar_partidos.py.
CAMPOS_PARTIDO_AJUSTE = {"pts_local_base": "REAL", "pts_visitante_base": "REAL", "margen_base": "REAL",
                         "total_base": "REAL", "baja_pts_local": "REAL", "baja_pts_visitante": "REAL",
                         "bono_local": "REAL", "bono_visitante": "REAL", "ajuste_marcador": "INTEGER"}
SCHEMA_PARTIDOS = """
CREATE TABLE IF NOT EXISTS partidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado TEXT DEFAULT CURRENT_TIMESTAMP,
    fecha TEXT NOT NULL, away TEXT NOT NULL, home TEXT NOT NULL,
    pts_local REAL, pts_visitante REAL, margen_local REAL, total REAL,
    linea_total REAL, spread_local REAL,
    valor_total TEXT, valor_spread TEXT,
    bajas_local INTEGER, bajas_visitante INTEGER, ajuste_lesiones INTEGER,
    pts_local_real REAL, pts_visitante_real REAL,
    UNIQUE (fecha, away, home)
)
"""
CAMPOS_PARTIDO = ("fecha", "away", "home", "pts_local", "pts_visitante", "margen_local", "total",
                  "linea_total", "spread_local", "valor_total", "valor_spread",
                  "bajas_local", "bajas_visitante", "ajuste_lesiones") + tuple(CAMPOS_PARTIDO_AJUSTE)

# Columnas agregadas después de crear la tabla: se añaden solas a un picks.db existente
COLUMNAS_NUEVAS_LINEAS = {"minutos_liberados": "REAL", "tiros_liberados": "REAL",
                          **dict.fromkeys(CAMPOS_FASE2, "REAL"), **dict.fromkeys(CAMPOS_BAJAS, "REAL"),
                          **dict.fromkeys(CAMPOS_FACTORES, "REAL"), **CAMPOS_LINEA_NUEVOS}
CAMPOS_LINEA = ("fecha", "away", "home", "equipo", "jugador", "jugador_id", "mercado", "linea",
                "precio_over", "precio_under", "proyeccion", "sigma", "minutos_proy",
                "prob_modelo_over", "prob_justa_over", "flags", "companeros_out", "ajuste_bajas",
                "version", "tipo_juego", "es_pick", "direccion_pick",
                "minutos_liberados", "tiros_liberados") + CAMPOS_FASE2 + CAMPOS_BAJAS + CAMPOS_FACTORES \
    + tuple(CAMPOS_LINEA_NUEVOS)

FACTORES_RESUMEN = ("lesiones_equipo", "onoff", "descanso_viaje", "defensa_posicion")

CAMPOS_PICK = ("fecha", "away", "home", "equipo", "jugador", "jugador_id", "mercado", "direccion",
               "fuente", "linea", "precio", "proyeccion", "sigma", "prob_modelo", "prob_justa",
               "prob_final", "edge", "ev")


# Oportunidades por contexto de jugador (oportunidades_contexto.py). Tabla aparte: no son picks y no deben mezclarse con
# los resúmenes. Se guardan TAMBIÉN las que no se marcaron (pasaron los filtros duros) para validar sin sesgo de selección.
SCHEMA_OPORTUNIDADES = """
CREATE TABLE IF NOT EXISTS oportunidades_contexto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    creado TEXT DEFAULT CURRENT_TIMESTAMP,
    fecha TEXT NOT NULL, away TEXT, home TEXT, equipo TEXT,
    jugador TEXT NOT NULL, jugador_id INTEGER, mercado TEXT NOT NULL,
    lado TEXT NOT NULL,                 -- over | under
    fuente TEXT,                        -- casino | draftea
    linea REAL, precio REAL,            -- precio = la cuota (mismo nombre que en picks)
    minutos_proy REAL, minutos_real REAL,
    usage_base REAL, usage_cambio REAL, usage_n INTEGER, usage_estimado INTEGER, mult_usage REAL, mult_rival REAL,
    proy_base REAL, proy_ajustada REAL, proy_final REAL, k REAL,
    colchon REAL, pct_sobre_linea REAL, n_juegos_10 INTEGER,
    marcada INTEGER, principal INTEGER, escenario TEXT, razones TEXT, defensor_rival TEXT,
    faltas36 REAL, inicios_10 INTEGER, titular INTEGER,
    valor_real REAL, resultado TEXT     -- WIN | LOSS | PUSH | NJ (no jugó)
)
"""
# Columnas con el nombre que ya existe en picks/lineas: linea, precio (la cuota), minutos_proy, minutos_real, valor_real, resultado.
# Las demás son nuevas. Si una tabla `oportunidades_contexto` ya existía con otros nombres, se agregan las que falten (solo ALTER TABLE).
COLUMNAS_OPORTUNIDADES = {
    "precio": "REAL", "minutos_proy": "REAL", "minutos_real": "REAL", "valor_real": "REAL",
    "usage_base": "REAL", "usage_cambio": "REAL", "usage_n": "INTEGER", "usage_estimado": "INTEGER",
    "mult_usage": "REAL", "mult_rival": "REAL", "proy_base": "REAL", "proy_ajustada": "REAL", "proy_final": "REAL", "k": "REAL",
    "colchon": "REAL", "pct_sobre_linea": "REAL", "n_juegos_10": "INTEGER", "marcada": "INTEGER", "principal": "INTEGER",
    "escenario": "TEXT", "razones": "TEXT", "defensor_rival": "TEXT", "faltas36": "REAL", "inicios_10": "INTEGER", "titular": "INTEGER",
    "resultado": "TEXT"}
# Resultados finales de cada partido: marcador (pts_local_real y pts_visitante_real ya existían), pérdidas y tiros libres intentados
CAMPOS_PARTIDO_REAL = {"tov_local_real": "REAL", "tov_visitante_real": "REAL", "fta_local_real": "REAL", "fta_visitante_real": "REAL"}

VISTA_PICKS_MINUTOS = """
CREATE VIEW IF NOT EXISTS v_picks_minutos AS
SELECT p.*, l.minutos_real AS minutos_real,
       CASE WHEN l.minutos_real IS NOT NULL AND p.minutos_proy IS NOT NULL
            THEN l.minutos_real - p.minutos_proy END AS error_minutos
FROM picks p
LEFT JOIN lineas l ON l.fecha = p.fecha AND l.away = p.away AND l.home = p.home
                  AND l.jugador_id = p.jugador_id AND l.mercado = p.mercado
"""


def filtro_oficial(conn, alias=""):
    """Condición SQL que deja solo los picks oficiales (descartados y alternativas se guardan para medir, pero no
    cuentan en los resúmenes). NULL en `estado` = oficial. Funciona también con bases sin la columna."""
    a = f"{alias}." if alias else ""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(picks)").fetchall()}
    return f"({a}estado IS NULL OR {a}estado = 'oficial')" if "estado" in cols else "1=1"


def _respaldar(conn):
    """Copia picks.db.bak_AAAAMMDD antes de agregar columnas (una por día; no pisa una copia existente)."""
    if not P.RESPALDAR_DB_ANTES_DE_MIGRAR or DB_PATH == ":memory:" or not os.path.exists(DB_PATH):
        return None
    destino = f"{DB_PATH}.bak_{date.today():%Y%m%d}"
    if os.path.exists(destino):
        return destino
    with sqlite3.connect(destino) as bak:
        conn.backup(bak)
    bak.close()
    return destino


def _rellenar_banderas(conn):
    """Llena SOLO las columnas nuevas f_* y razon_pick de filas viejas, leyendo el texto de `flags` (que se conserva
    intacto). No toca ninguna columna existente y se puede correr varias veces: solo actúa donde las f_* están vacías."""
    filas = conn.execute("SELECT id, flags FROM picks WHERE flags IS NOT NULL AND f_b2b IS NULL "
                         "AND f_hot_streak IS NULL AND f_blowout IS NULL AND f_min_bajas IS NULL").fetchall()
    for f in filas:
        b = etiquetas.banderas_desde_texto(f["flags"])
        conn.execute("UPDATE picks SET f_b2b=?, f_hot_streak=?, f_blowout=?, f_min_bajas=?, "
                     "razon_pick=COALESCE(razon_pick, ?) WHERE id=?",
                     (b["f_b2b"], b["f_hot_streak"], b["f_blowout"], b["f_min_bajas"],
                      json.dumps(etiquetas.razon_desde_banderas(b), ensure_ascii=False), f["id"]))
    return len(filas)


def _migrar(conn):
    """Agrega las columnas nuevas a un picks.db antiguo (conserva todos tus registros). Solo ALTER TABLE ADD COLUMN:
    se puede correr dos veces sin error. Antes de agregar la primera columna hace una copia del archivo."""
    existentes = {r["name"] for r in conn.execute("PRAGMA table_info(picks)").fetchall()}
    existentes_l0 = {r["name"] for r in conn.execute("PRAGMA table_info(lineas)").fetchall()}
    existentes_p0 = {r["name"] for r in conn.execute("PRAGMA table_info(partidos)").fetchall()}
    existentes_o0 = {r["name"] for r in conn.execute("PRAGMA table_info(oportunidades_contexto)").fetchall()}
    faltan = ([n for n in COLUMNAS_NUEVAS if n not in existentes]
              + [n for n in COLUMNAS_NUEVAS_LINEAS if existentes_l0 and n not in existentes_l0]
              + [n for n in CAMPOS_PARTIDO_REAL if existentes_p0 and n not in existentes_p0])
    hay_datos = (conn.execute("SELECT COUNT(*) FROM picks").fetchone()[0] > 0
                 or (bool(existentes_l0) and conn.execute("SELECT COUNT(*) FROM lineas").fetchone()[0] > 0))
    if faltan and hay_datos:
        _respaldar(conn)
    for nombre, tipo in COLUMNAS_NUEVAS.items():
        if nombre not in existentes:
            conn.execute(f"ALTER TABLE picks ADD COLUMN {nombre} {tipo}")
    existentes_p = {r["name"] for r in conn.execute("PRAGMA table_info(partidos)").fetchall()}
    for nombre, tipo in {**CAMPOS_PARTIDO_AJUSTE, **CAMPOS_PARTIDO_REAL}.items():
        if existentes_p and nombre not in existentes_p:
            conn.execute(f"ALTER TABLE partidos ADD COLUMN {nombre} {tipo}")
    # una tabla de oportunidades de una versión anterior puede traer otros nombres: se agregan los que falten (nada se borra)
    for nombre, tipo in COLUMNAS_OPORTUNIDADES.items():
        if existentes_o0 and nombre not in existentes_o0:
            conn.execute(f"ALTER TABLE oportunidades_contexto ADD COLUMN {nombre} {tipo}")
    existentes_l = {r["name"] for r in conn.execute("PRAGMA table_info(lineas)").fetchall()}
    for nombre, tipo in COLUMNAS_NUEVAS_LINEAS.items():
        if existentes_l and nombre not in existentes_l:   # solo si la tabla lineas existe
            conn.execute(f"ALTER TABLE lineas ADD COLUMN {nombre} {tipo}")
    if P.RELLENAR_BANDERAS_AL_MIGRAR:
        _rellenar_banderas(conn)
    if existentes_l or conn.execute("SELECT name FROM sqlite_master WHERE name='lineas'").fetchone():
        conn.execute(VISTA_PICKS_MINUTOS)      # unión picks + minutos_real de lineas (no modifica ninguna tabla)
    conn.commit()


def _conectar():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    conn.execute(SCHEMA_LINEAS)
    conn.execute(SCHEMA_PARTIDOS)
    conn.execute(SCHEMA_OPORTUNIDADES)
    _migrar(conn)
    return conn


# ---------------------------------------------------------------------------
# REGISTRO
# ---------------------------------------------------------------------------
def estado_descartado(p):
    """Estado con el que se guarda un pick descartado, según el primer motivo que lo sacó."""
    codigos = p.get("codigos_descarte") or []
    if "edge_excesivo" in codigos:
        return "descartada_edge"
    if "puntos_over" in codigos:
        return "descartada_puntos_over"
    return "descartada_estres"


def registrar_picks(res):
    """
    Guarda los picks de un análisis. El último análisis de un partido reemplaza al anterior
    mientras no tenga resultados (así lo que queda es la versión más cercana al tip-off).
    """
    picks = [(p, "oficial", None) for p in list(res["picks"]) + list(res.get("picks_partido", []))]
    # descartados y alternativas también se guardan (con su resultado posterior) para medir si el filtro acierta
    picks += [(p, estado_descartado(p), "; ".join(p.get("motivos_descarte") or [])) for p in res.get("descartados") or []]
    picks += [(p, "alternativa", p.get("motivo_alternativa")) for p in res.get("alternativas") or []]
    picks += [(p, "radar", p.get("senales_texto")) for p in res.get("radar") or []]
    tipo = res.get("tipo_juego") or "regular"
    globales = list(res.get("factores_activos", []))

    filas = []
    for p, estado, motivo in picks:
        fila = {k: p.get(k) for k in CAMPOS_PICK}
        fila["estado"], fila["motivo_descarte"] = estado, motivo
        for k in CAMPOS_PICK_NUEVOS:
            if k not in fila:
                fila[k] = p.get(k)
        if "flags" in p and fila.get("f_b2b") is None:      # banderas como columnas aunque no se calcularan etiquetas
            b = etiquetas.banderas_desde_texto(" | ".join(p.get("flags") or []))
            fila.update(b)
            if fila.get("razon_pick") is None:
                fila["razon_pick"] = json.dumps(etiquetas.razon_desde_banderas(b), ensure_ascii=False)
        fila["minutos_proy"] = p.get("minutos_proy")
        fila["flags"] = " | ".join(p.get("flags", [])) if p.get("flags") else None
        fila["ajuste_bajas"] = p.get("ajuste_bajas")
        fila["companeros_out"] = p.get("companeros_out")
        for k in CAMPOS_FASE2:
            fila[k] = p.get(k)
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
                                  minutos_proy, flags, ajuste_bajas, companeros_out,
                                  min_estres, p_estres, p_calibrada, minutos_extra, extra_puntos,
                                  """ + ", ".join(CAMPOS_PICK_NUEVOS) + """)
               VALUES (:fecha, :away, :home, :equipo, :jugador, :jugador_id, :mercado, :direccion,
                       :fuente, :linea, :precio, :proyeccion, :sigma, :prob_modelo, :prob_justa,
                       :prob_final, :edge, :ev, :tipo_juego, :factores,
                      :minutos_proy, :flags, :ajuste_bajas, :companeros_out,
                       :min_estres, :p_estres, :p_calibrada, :minutos_extra, :extra_puntos,
                       """ + ", ".join(":" + k for k in CAMPOS_PICK_NUEVOS) + """)""",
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
                                   minutos_liberados, tiros_liberados,
                                   min_estres, p_estres, p_calibrada, minutos_extra, extra_puntos,
                                   bajas_extra, bajas_n_sin, f_def, f_pace, f_pos,
                                   """ + ", ".join(CAMPOS_LINEA_NUEVOS) + """)
               VALUES (:fecha, :away, :home, :equipo, :jugador, :jugador_id, :mercado, :linea,
                       :precio_over, :precio_under, :proyeccion, :sigma, :minutos_proy,
                       :prob_modelo_over, :prob_justa_over, :flags, :companeros_out, :ajuste_bajas,
                       :version, :tipo_juego, :es_pick, :direccion_pick,
                       :minutos_liberados, :tiros_liberados,
                       :min_estres, :p_estres, :p_calibrada, :minutos_extra, :extra_puntos,
                       :bajas_extra, :bajas_n_sin, :f_def, :f_pace, :f_pos,
                       """ + ", ".join(":" + k for k in CAMPOS_LINEA_NUEVOS) + """)""",
            filas)
    conn.close()
    return len(filas)


def registrar_partido(res):
    """
    Guarda el marcador proyectado del partido (res["proyeccion"]) junto al spread y total de Vegas.
    Si el partido ya está guardado se actualiza la proyección mientras no tenga marcador final.
    Devuelve 1 si guardó algo y 0 si no había proyección.
    """
    proy = res.get("proyeccion")
    if not proy:
        return 0
    bajas = res.get("n_bajas") or {}
    fila = {
        "fecha": res["fecha"], "away": res["away"], "home": res["home"],
        "pts_local": proy.get("pts_local"), "pts_visitante": proy.get("pts_visitante"),
        "margen_local": proy.get("margen_local"), "total": proy.get("total"),
        "linea_total": proy.get("linea_total"), "spread_local": proy.get("spread_local"),
        "valor_total": proy.get("valor_total"), "valor_spread": proy.get("valor_spread"),
        "bajas_local": bajas.get(res["home"]), "bajas_visitante": bajas.get(res["away"]),
        "ajuste_lesiones": int(bool(P.USAR_LESIONES_EQUIPO)),
    }
    sin = proy.get("sin_ajuste")          # presente solo si el marcador lleva el ajuste por bajas
    base = sin or proy
    aj = proy.get("ajuste_bajas") or {}
    aj_h, aj_a = aj.get(res["home"]) or {}, aj.get(res["away"]) or {}
    fila.update({
        "pts_local_base": base.get("pts_local"), "pts_visitante_base": base.get("pts_visitante"),
        "margen_base": base.get("margen_local"), "total_base": base.get("total"),
        "baja_pts_local": aj_h.get("perdida_propia") if sin else None,
        "baja_pts_visitante": aj_a.get("perdida_propia") if sin else None,
        "bono_local": aj_a.get("bono_rival") if sin else None,       # lo que gana el local por los ausentes del visitante
        "bono_visitante": aj_h.get("bono_rival") if sin else None,
        "ajuste_marcador": 1 if sin else 0,
    })
    columnas = ", ".join(CAMPOS_PARTIDO)
    valores = ", ".join(f":{k}" for k in CAMPOS_PARTIDO)
    cambios = ", ".join(f"{k}=excluded.{k}" for k in CAMPOS_PARTIDO if k not in ("fecha", "away", "home"))
    conn = _conectar()
    with conn:
        conn.execute(f"""INSERT INTO partidos ({columnas}) VALUES ({valores})
                         ON CONFLICT (fecha, away, home) DO UPDATE SET {cambios}
                         WHERE partidos.pts_local_real IS NULL""", fila)
    conn.close()
    return 1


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


def actualizar_resultados_partidos(fecha=None):
    """Llena el marcador final de los partidos guardados que ya terminaron. Devuelve cuántos."""
    from daily_schedule import get_final_scores    # import tardío: solo se necesita aquí

    hoy = str(date.today())
    conn = _conectar()
    if fecha:
        filas = conn.execute("SELECT * FROM partidos WHERE pts_local_real IS NULL AND fecha=?", (fecha,)).fetchall()
    else:
        filas = conn.execute("SELECT * FROM partidos WHERE pts_local_real IS NULL AND fecha<?", (hoy,)).fetchall()
    marcadores, actualizados = {}, 0
    with conn:
        for f in filas:
            if f["fecha"] not in marcadores:
                try:
                    marcadores[f["fecha"]] = get_final_scores(f["fecha"])
                except Exception:       # sin red o partido sin datos: queda pendiente
                    marcadores[f["fecha"]] = {}
            final = marcadores[f["fecha"]].get(f"{f['away']}@{f['home']}")
            if final is None:
                continue
            conn.execute("UPDATE partidos SET pts_visitante_real=?, pts_local_real=? WHERE id=?",
                         (final[0], final[1], f["id"]))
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
    return _guardar_cierres(conn, fecha, partidos, obtener_lineas_partido)


def estimar_cierre(fecha=None):
    """(partidos, créditos) que costaría guardar la línea actual de los picks de `fecha` que aún no tienen cierre y
    cuyo resultado sigue pendiente. Es solo una cuenta: no consulta la API."""
    from odds_api import creditos_por_partido

    fecha = fecha or str(date.today())
    conn = _conectar()
    n = conn.execute("SELECT COUNT(*) FROM (SELECT DISTINCT away, home FROM picks WHERE fecha=? AND fuente='Oficial' "
                     "AND linea_cierre IS NULL AND resultado IS NULL)", (fecha,)).fetchone()[0]
    conn.close()
    return n, n * creditos_por_partido()


def _guardar_cierres(conn, fecha, partidos, obtener_lineas_partido):
    """Guarda linea_cierre y clv de todos los picks 'Oficial' de esos partidos (también descartados y alternativas:
    la consulta cuesta lo mismo y sirve para medir) y calcula la etiqueta hueco_no_descontado."""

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
                hueco = etiquetas.hueco_no_descontado(f["direccion"], f["linea"], cierre["linea"], f["dvp_permite_pct"])
                conn.execute("UPDATE picks SET linea_cierre=?, clv=?, hueco_no_descontado=? WHERE id=?",
                             (cierre["linea"], clv, hueco, f["id"]))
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
    of = filtro_oficial(conn)
    total = conn.execute(f"SELECT COUNT(*) c FROM picks WHERE {of}").fetchone()["c"]
    resueltos = conn.execute(f"SELECT * FROM picks WHERE {of} AND resultado IN ('WIN','LOSS','PUSH')").fetchall()
    pendientes = conn.execute(f"SELECT COUNT(*) c FROM picks WHERE {of} AND resultado IS NULL").fetchone()["c"]
    aparte = conn.execute(f"SELECT COUNT(*) c FROM picks WHERE NOT {of}").fetchone()["c"]
    conn.close()

    L = ["📊 RESUMEN DEL REGISTRO DE PICKS",
         f"Total: {total} | Resueltos: {len(resueltos)} | Pendientes: {pendientes}"]
    if aparte:
        L.append(f"(+{aparte} descartadas/alternativas guardadas aparte para medir; no cuentan aquí)")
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
        print(f"Partidos con marcador final: {actualizar_resultados_partidos(fecha_arg)}")
    elif comando == "cierre":
        print(f"Líneas de cierre guardadas: {actualizar_cierres(fecha_arg)}")
    elif comando == "resumen":
        print(resumen_texto())
    else:
        print("Uso: python pick_log.py [resultados|cierre|resumen] [YYYY-MM-DD]")