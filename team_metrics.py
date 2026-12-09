import logging
from functools import lru_cache

from nba_api.stats.endpoints import leaguedashteamstats

import parametros as P
from utils import season_anterior

log = logging.getLogger(__name__)

HOME_COURT_ADVANTAGE = 2.5   # puntos de margen a favor del local
COLCHON_TOTAL = 4.0
COLCHON_SPREAD = 3.0


# ---------------------------------------------------------------------------
# TABLAS DE LA LIGA (una sola descarga por temporada) con respaldo al año anterior
# ---------------------------------------------------------------------------
@lru_cache(maxsize=4)
def _tabla_avanzada(season):
    stats = leaguedashteamstats.LeagueDashTeamStats(
        measure_type_detailed_defense="Advanced", season=season, timeout=30)
    return stats.get_data_frames()[0]


@lru_cache(maxsize=4)
def _tabla_oponente(season):
    stats = leaguedashteamstats.LeagueDashTeamStats(
        season=season, measure_type_detailed_defense="Opponent",
        per_mode_detailed="PerGame", timeout=30)
    return stats.get_data_frames()[0]


def _con_respaldo(fabrica, season):
    """Si el equipo apenas jugó (inicio de temporada) o la descarga falla, usa la temporada anterior."""
    try:
        df = fabrica(season)
        if not df.empty and df["GP"].max() >= P.MIN_PARTIDOS_EQUIPO:
            return df
    except Exception as e:
        log.warning("Tabla %s no disponible para %s: %s", fabrica.__name__, season, e)
    return fabrica(season_anterior(season))


def evaluar_defensa_equipo(team_id, team_alias, season):
    """Devuelve (def_rating, off_rating, pace) o (None, None, None)."""
    try:
        df = _con_respaldo(_tabla_avanzada, season)
        fila = df[df["TEAM_ID"] == team_id]
        if fila.empty:
            return None, None, None
        return (float(fila["DEF_RATING"].iloc[0]),
                float(fila["OFF_RATING"].iloc[0]),
                float(fila["PACE"].iloc[0]))
    except Exception as e:
        log.warning("Error al extraer métricas del equipo %s: %s", team_alias, e)
        return None, None, None


def contexto_liga(season):
    """Medias y desviaciones de la liga, para comparar con z-scores en vez de umbrales fijos."""
    try:
        df = _con_respaldo(_tabla_avanzada, season)
        if df.empty:
            return None
        return {
            "def_media": float(df["DEF_RATING"].mean()),
            "def_std": float(df["DEF_RATING"].std()),
            "off_media": float(df["OFF_RATING"].mean()),
            "pace_media": float(df["PACE"].mean()),
            "pace_std": float(df["PACE"].std()),
        }
    except Exception as e:
        log.warning("Error al calcular el contexto de la liga: %s", e)
        return None


def etiquetas_contexto(alias_defensa, def_rating, pace_juego, ctx):
    """Etiquetas descriptivas (no filtros) con z-scores relativos a la liga."""
    etiquetas = []
    if ctx["def_std"] > 0:
        z_def = (def_rating - ctx["def_media"]) / ctx["def_std"]
        if z_def >= 1:
            etiquetas.append(f"Defensa de {alias_defensa} débil (z={z_def:+.1f})")
        elif z_def <= -1:
            etiquetas.append(f"Defensa de {alias_defensa} élite (z={z_def:+.1f})")
    if pace_juego is not None and ctx["pace_std"] > 0:
        z_pace = (pace_juego - ctx["pace_media"]) / ctx["pace_std"]
        if z_pace >= 1:
            etiquetas.append(f"Ritmo del partido alto (z={z_pace:+.1f})")
        elif z_pace <= -1:
            etiquetas.append(f"Ritmo del partido lento (z={z_pace:+.1f})")
    return etiquetas


# ---------------------------------------------------------------------------
# PROYECCIÓN DEL PARTIDO (devuelve datos, no imprime)
# ---------------------------------------------------------------------------
def _valores(total, margen_local, linea_total_vegas, spread_vegas):
    """Etiquetas de valor contra Vegas (con los colchones). (valor_total, valor_spread)."""
    valor_total = None
    if linea_total_vegas:
        if total > linea_total_vegas + COLCHON_TOTAL:
            valor_total = "OVER"
        elif total < linea_total_vegas - COLCHON_TOTAL:
            valor_total = "UNDER"

    valor_spread = None
    if spread_vegas is not None:
        diferencia = margen_local - (-spread_vegas)
        if diferencia > COLCHON_SPREAD:
            valor_spread = "LOCAL"
        elif diferencia < -COLCHON_SPREAD:
            valor_spread = "VISITANTE"
    return valor_total, valor_spread


def reajustar_proyeccion(proy, perdida_local=0.0, perdida_visitante=0.0, bono_local=0.0, bono_visitante=0.0):
    """
    Marcador ya proyectado + ajuste por bajas. perdida_* = puntos que pierde cada equipo por sus lesionados;
    bono_* = puntos que gana ESE equipo porque al rival le falta un defensor clave o pívot.
    Devuelve una copia con el marcador ajustado y, en "sin_ajuste", el marcador original.
    """
    d_l, d_v = bono_local - perdida_local, bono_visitante - perdida_visitante     # cambio de puntos de cada equipo
    pts_l, pts_v = proy["pts_local"] + d_l, proy["pts_visitante"] + d_v
    total, margen = proy["total"] + d_l + d_v, proy["margen_local"] + d_l - d_v     # sin bajas: idéntico al original
    valor_total, valor_spread = _valores(total, margen, proy.get("linea_total"), proy.get("spread_local"))
    nuevo = dict(proy)
    nuevo.update({"pts_local": round(pts_l, 1), "pts_visitante": round(pts_v, 1), "total": round(total, 1),
                  "margen_local": round(margen, 1), "valor_total": valor_total, "valor_spread": valor_spread})
    nuevo["sin_ajuste"] = {k: proy.get(k) for k in ("pts_local", "pts_visitante", "total", "margen_local",
                                                    "valor_total", "valor_spread")}
    return nuevo


def proyectar_marcador(pace_local, pace_visitante,
                       off_rating_local, off_rating_visitante,
                       def_rating_local, def_rating_visitante,
                       linea_total_vegas=None, spread_vegas=None,
                       perdida_local=0.0, perdida_visitante=0.0, pace_mult=1.0):
    """
    local/visitante deben ser los equipos REALES del partido.
    spread_vegas: línea del LOCAL (negativo = local favorito), como la da The Odds API.
    perdida_*: puntos de margen que pierde cada equipo por lesionados (contexto.perdida_por_lesiones).
    pace_mult: multiplicador de ritmo por tipo de juego (1.0 = sin cambio).
    """
    eficiencia_local = (off_rating_local + def_rating_visitante) / 2
    eficiencia_visitante = (off_rating_visitante + def_rating_local) / 2
    pace_base = (pace_local + pace_visitante) / 2
    pace_promedio = pace_base * pace_mult

    pts_local = pace_promedio * eficiencia_local / 100
    pts_visitante = pace_promedio * eficiencia_visitante / 100

    # Localía: +2.5 de MARGEN repartido, para no inflar el total
    pts_local += HOME_COURT_ADVANTAGE / 2
    pts_visitante -= HOME_COURT_ADVANTAGE / 2

    # Lesiones: cada equipo pierde puntos propios y el rival gana los restantes (defensa peor)
    fo = P.LESION_FRAC_OFENSIVA
    pts_local += -perdida_local * fo + perdida_visitante * (1 - fo)
    pts_visitante += -perdida_visitante * fo + perdida_local * (1 - fo)

    total = pts_local + pts_visitante
    margen_local = pts_local - pts_visitante

    valor_total, valor_spread = _valores(total, margen_local, linea_total_vegas, spread_vegas)

    return {
        "pts_local": round(pts_local, 1),
        "pts_visitante": round(pts_visitante, 1),
        "total": round(total, 1),
        "margen_local": round(margen_local, 1),
        "pace_juego": round(pace_base, 1),   # sin el multiplicador: las etiquetas comparan contra la liga
        "linea_total": linea_total_vegas,
        "spread_local": spread_vegas,
        "valor_total": valor_total,
        "valor_spread": valor_spread,
    }


def _puesto(df, columna, equipo_id, mayor_es_1):
    """(puesto 1..N, valor) del equipo en esa columna; None si falta la columna o el equipo."""
    if columna not in df.columns:
        return None
    fila = df[df["TEAM_ID"] == equipo_id]
    if fila.empty:
        return None
    puestos = df[columna].rank(method="min", ascending=not mayor_es_1)
    return int(puestos[fila.index[0]]), float(fila[columna].iloc[0])


def perfil_equipo(equipo_id, season):
    """Puestos 1-30 del equipo (1 = mejor defensa / mejor ataque / más rápido / permite MÁS), con las tablas
    que el motor ya descarga. Devuelve {clave: (puesto, valor)} (solo las que existen) o None si no hay tablas.
    Claves: defensa, ataque, ritmo, triples_permitidos, rebotes_permitidos, dos_permitido."""
    try:
        av = _con_respaldo(_tabla_avanzada, season)
        op = _con_respaldo(_tabla_oponente, season)
    except Exception as e:
        log.warning("Perfil de equipo no disponible: %s", e)
        return None
    perfil = {"n_equipos": int(len(av))}
    pedidos = (("defensa", av, "DEF_RATING", False), ("ataque", av, "OFF_RATING", True),
               ("ritmo", av, "PACE", True),
               ("triples_permitidos", op, "OPP_FG3M", True), ("rebotes_permitidos", op, "OPP_REB", True),
               # rankings extra del radar de contexto: salen de las mismas dos tablas que ya se descargan (si falta
               # una columna, _puesto devuelve None y esa clave simplemente no aparece)
               ("asistencias_permitidas", op, "OPP_AST", True), ("tiros_libres_permitidos", op, "OPP_FTA", True),
               ("triples_intentados_permitidos", op, "OPP_FG3A", True),
               ("reb_ofensivos_permitidos", op, "OPP_OREB", True),
               ("perdidas_propias", av, "TM_TOV_PCT", True))
    for clave, df, columna, mayor_es_1 in pedidos:
        r = _puesto(df, columna, equipo_id, mayor_es_1)
        if r:
            perfil[clave] = r
    if {"OPP_FGM", "OPP_FG3M", "OPP_FGA", "OPP_FG3A"} <= set(op.columns):
        d = op.copy()
        d["_2P_PCT"] = (d["OPP_FGM"] - d["OPP_FG3M"]) / (d["OPP_FGA"] - d["OPP_FG3A"])
        r = _puesto(d, "_2P_PCT", equipo_id, True)
        if r:
            perfil["dos_permitido"] = (r[0], round(r[1] * 100, 1))
    return perfil if len(perfil) > 1 else None


def evaluar_debilidad_defensiva(equipo_id, season):
    """Clasifica si el rival es débil en el interior (tiros de 2) o en el perímetro (triples)."""
    try:
        df = _con_respaldo(_tabla_oponente, season)
        equipo_df = df[df["TEAM_ID"] == equipo_id]
        if equipo_df.empty:
            return None, None

        opp_3p_pct = equipo_df["OPP_FG3_PCT"].values[0]
        opp_2pm = equipo_df["OPP_FGM"].values[0] - equipo_df["OPP_FG3M"].values[0]
        opp_2pa = equipo_df["OPP_FGA"].values[0] - equipo_df["OPP_FG3A"].values[0]
        opp_2p_pct = opp_2pm / opp_2pa if opp_2pa > 0 else 0

        liga_3p_pct = df["OPP_FG3_PCT"].mean()
        liga_2p_pct = ((df["OPP_FGM"] - df["OPP_FG3M"]) / (df["OPP_FGA"] - df["OPP_FG3A"])).mean()

        interior = opp_2p_pct > liga_2p_pct * 1.05
        perimetro = opp_3p_pct > liga_3p_pct * 1.05

        if interior and perimetro:
            perfil = "COLAPSO TOTAL (atacar con todo)"
        elif interior:
            perfil = "INTERIOR ABIERTO (priorizar alas-pívots y centros)"
        elif perimetro:
            perfil = "PERÍMETRO DÉBIL (priorizar bases y escoltas tiradores)"
        else:
            perfil = "SIN DEBILIDAD CLARA (no hay un hueco evidente en 2P ni en 3P)"

        return perfil, {"2p_pct": round(opp_2p_pct * 100, 1), "3p_pct": round(opp_3p_pct * 100, 1)}

    except Exception as e:
        log.warning("Error al obtener métricas de zona: %s", e)
        return None, None