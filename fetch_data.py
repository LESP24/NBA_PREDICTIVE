import logging
import os
import time
from functools import lru_cache

import pandas as pd
from nba_api.stats.static import players
from nba_api.stats.endpoints import playergamelog, commonteamroster

import parametros as P
from utils import normalizar_nombre, fecha_a_season, season_anterior  # noqa: F401 (re-exportados)

log = logging.getLogger(__name__)
CACHE_DIR = os.getenv("CACHE_DIR", ".cache")
TIPO_REGULAR = "Regular Season"
TIPO_PLAYOFFS = "Playoffs"


# ---------------------------------------------------------------------------
# JUGADORES
# ---------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _indice_jugadores():
    return {normalizar_nombre(p["full_name"]): p["id"] for p in players.get_active_players()}


def get_player_id(player_name):
    player_id = _indice_jugadores().get(normalizar_nombre(player_name))
    if player_id:
        return player_id

    # Respaldo: rookies o jugadores que aún no estén en la lista activa
    encontrados = players.find_players_by_full_name(player_name)
    if len(encontrados) == 1:
        return encontrados[0]["id"]
    return None


# ---------------------------------------------------------------------------
# GAME LOGS (memoria + disco; temporada actual y anterior)
# ---------------------------------------------------------------------------
@lru_cache(maxsize=512)
def _descargar_gamelog(player_id, season, ttl_horas, season_type=TIPO_REGULAR):
    """
    ttl_horas=0 fuerza descarga fresca (se usa para leer resultados reales).
    season_type: 'Regular Season' (por defecto) o 'Playoffs'.
    """
    sufijo = "" if season_type == TIPO_REGULAR else f"_{season_type.replace(' ', '')}"
    ruta = os.path.join(CACHE_DIR, f"gamelog_{player_id}_{season}{sufijo}.pkl")

    if ttl_horas > 0 and os.path.exists(ruta):
        if time.time() - os.path.getmtime(ruta) < ttl_horas * 3600:
            try:
                return pd.read_pickle(ruta)
            except Exception:
                pass  # caché corrupta: se vuelve a descargar

    gamelog = playergamelog.PlayerGameLog(player_id=player_id, season=season,
                                          season_type_all_star=season_type, timeout=30)
    df = gamelog.get_data_frames()[0]
    time.sleep(0.6)  # proteger la API de nba_api

    if not df.empty:
        df["GAME_DATE"] = pd.to_datetime(df["GAME_DATE"])
        df["MIN"] = pd.to_numeric(df["MIN"], errors="coerce").fillna(0)
        df = df.sort_values("GAME_DATE", ascending=False).reset_index(drop=True)

    os.makedirs(CACHE_DIR, exist_ok=True)
    df.to_pickle(ruta)
    return df


def get_gamelog_playoffs(player_id, season):
    """Game log de playoffs de una temporada (vacío si el jugador no jugó playoffs)."""
    try:
        return _descargar_gamelog(player_id, season, P.TTL_GAMELOG_ANTERIOR_HORAS, TIPO_PLAYOFFS)
    except Exception as e:
        log.warning("Error descargando playoffs de %s (%s): %s", player_id, season, e)
        return pd.DataFrame()


def get_gamelog_extendido(player_id, fecha_referencia, season, incluir_playoffs=False):
    """
    Partidos ANTERIORES a fecha_referencia (sin datos futuros), más reciente primero.
    Si la temporada actual tiene pocos partidos se completa con la anterior, lo que
    resuelve el inicio de temporada. Devuelve un DataFrame vacío si no hay datos.
    incluir_playoffs: suma los juegos de playoffs ya jugados de la temporada (para series en curso).
    """
    partes = []
    try:
        partes.append(_descargar_gamelog(player_id, season, P.TTL_GAMELOG_HORAS))
        if incluir_playoffs:
            partes.append(_descargar_gamelog(player_id, season, P.TTL_GAMELOG_HORAS, TIPO_PLAYOFFS))
        if len(partes[0]) < P.VENTANA_PARTIDOS:
            partes.append(_descargar_gamelog(player_id, season_anterior(season),
                                             P.TTL_GAMELOG_ANTERIOR_HORAS))
    except Exception as e:
        log.warning("Error descargando game log de %s: %s", player_id, e)

    partes = [d for d in partes if not d.empty]
    if not partes:
        return pd.DataFrame()

    df = pd.concat(partes, ignore_index=True)
    df = df[df["GAME_DATE"] < pd.to_datetime(fecha_referencia)]
    return df.sort_values("GAME_DATE", ascending=False).reset_index(drop=True)


def get_resultado_jugador(player_id, fecha, columna):
    """Valor real de una estadística en el partido de 'fecha'. None si no jugó / no hay dato."""
    season = fecha_a_season(fecha)
    fecha = pd.to_datetime(fecha)
    for tipo in (TIPO_REGULAR, TIPO_PLAYOFFS):   # el partido puede ser de temporada regular o playoffs
        df = _descargar_gamelog(player_id, season, 0, tipo)
        if df.empty:
            continue
        fila = df[df["GAME_DATE"] == fecha]
        if not fila.empty:
            columnas = [columna] if isinstance(columna, str) else list(columna)   # combinados: se suman
            return float(fila.iloc[0][columnas].sum())
    return None


def get_player_advanced_metrics(player_id, fecha_referencia, season):
    """Perfil de los últimos 5 juegos con todas las variables del Punto 1 de tus requisitos."""
    df = get_gamelog_extendido(player_id, fecha_referencia, season)
    df = df[df["MIN"] > 0]
    if len(df) < 5:
        return False

    ultimos_5 = df.head(5)
    return {
        "puntos": round(ultimos_5["PTS"].mean(), 1),
        "rebotes": round(ultimos_5["REB"].mean(), 1),
        "asistencias": round(ultimos_5["AST"].mean(), 1),
        "minutos": round(ultimos_5["MIN"].mean(), 1),
        "triples": round(ultimos_5["FG3M"].mean(), 1),
        "perdidas": round(ultimos_5["TOV"].mean(), 1),
        "bloqueos": round(ultimos_5["BLK"].mean(), 1),
        "robos": round(ultimos_5["STL"].mean(), 1),
        "faltas": round(ultimos_5["PF"].mean(), 1),
    }


def razon_minutos_playoffs(player_ids, seasons, min_juegos_playoffs=4):
    """
    Para calibrar CONTEXTO_TIPO['playoffs']: razón (minutos por partido en playoffs) /
    (minutos por partido en temporada regular) por jugador y temporada.
    Devuelve {"detalle": [{player_id, season, min_reg, min_po, razon}], "mediana": float | None}.
    Descarga 2 historiales por jugador y temporada (usa caché): úsalo con pocos jugadores.
    """
    detalle = []
    for pid in player_ids:
        for season in seasons:
            try:
                reg = _descargar_gamelog(pid, season, P.TTL_GAMELOG_ANTERIOR_HORAS, TIPO_REGULAR)
                po = _descargar_gamelog(pid, season, P.TTL_GAMELOG_ANTERIOR_HORAS, TIPO_PLAYOFFS)
            except Exception as e:
                log.warning("Sin datos de %s (%s): %s", pid, season, e)
                continue
            reg, po = reg[reg["MIN"] > 0], po[po["MIN"] > 0]
            if len(po) < min_juegos_playoffs or reg.empty:
                continue
            detalle.append({"player_id": pid, "season": season, "min_reg": float(reg["MIN"].mean()),
                            "min_po": float(po["MIN"].mean()),
                            "razon": float(po["MIN"].mean() / reg["MIN"].mean())})
    razones = sorted(d["razon"] for d in detalle)
    mediana = razones[len(razones) // 2] if razones else None
    return {"detalle": detalle, "mediana": mediana}


# ---------------------------------------------------------------------------
# ON/OFF (impacto de cada jugador en el rating neto de su equipo)
# ---------------------------------------------------------------------------
def _parsear_onoff(df):
    """
    df: filas de TeamPlayerOnOffSummary con VS_PLAYER_ID, COURT_STATUS ('On'/'Off'), MIN, NET_RATING.
    Devuelve {player_id: {"min": minutos_en_cancha, "diff": net_on - net_off}}.
    """
    if df is None or df.empty:
        return {}
    salida = {}
    for pid, g in df.groupby("VS_PLAYER_ID"):
        on, off = g[g["COURT_STATUS"] == "On"], g[g["COURT_STATUS"] == "Off"]
        if on.empty or off.empty:
            continue
        salida[int(pid)] = {"min": float(on["MIN"].iloc[0]),
                            "diff": float(on["NET_RATING"].iloc[0] - off["NET_RATING"].iloc[0])}
    return salida


@lru_cache(maxsize=64)
def _descargar_onoff(team_id, season, ttl_horas):
    ruta = os.path.join(CACHE_DIR, f"onoff_{team_id}_{season}.pkl")
    if ttl_horas > 0 and os.path.exists(ruta):
        if time.time() - os.path.getmtime(ruta) < ttl_horas * 3600:
            try:
                return pd.read_pickle(ruta)
            except Exception:
                pass

    from nba_api.stats.endpoints import teamplayeronoffsummary   # import tardío: solo si se usa on/off
    ep = teamplayeronoffsummary.TeamPlayerOnOffSummary(
        team_id=team_id, season=season, measure_type_detailed_defense="Advanced",
        per_mode_detailed="Totals", timeout=30)
    tablas = [d for d in ep.get_data_frames() if "VS_PLAYER_ID" in d.columns]
    df = pd.concat(tablas, ignore_index=True) if tablas else pd.DataFrame()
    time.sleep(0.6)

    os.makedirs(CACHE_DIR, exist_ok=True)
    df.to_pickle(ruta)
    return df


def get_onoff_equipo(team_id, season):
    """
    {player_id: {"min", "diff"}} del equipo. Si la temporada actual aún no tiene datos
    se usa la anterior. Verifica con datos reales antes de activar USAR_ONOFF.
    """
    datos = _parsear_onoff(_descargar_onoff(team_id, season, P.TTL_ONOFF_HORAS))
    if not datos:
        datos = _parsear_onoff(_descargar_onoff(team_id, season_anterior(season),
                                                P.TTL_GAMELOG_ANTERIOR_HORAS))
    return datos


# ---------------------------------------------------------------------------
# CALENDARIO DEL EQUIPO (descanso y viaje)
# ---------------------------------------------------------------------------
def _parsear_juegos(df, fecha_referencia, max_juegos=8):
    """
    df: filas de LeagueGameFinder (GAME_DATE, MATCHUP 'LAL vs. GSW' = local, 'LAL @ GSW' = visitante).
    Devuelve [{'fecha', 'rival', 'es_local'}] de los partidos ANTERIORES a fecha_referencia, recientes primero.
    """
    if df is None or df.empty:
        return []
    ref = pd.to_datetime(fecha_referencia).normalize()
    salida = []
    for _, fila in df.iterrows():
        fecha = pd.to_datetime(fila["GAME_DATE"]).normalize()
        if fecha >= ref:
            continue
        matchup = str(fila["MATCHUP"])
        salida.append({"fecha": fecha, "rival": matchup.split()[-1], "es_local": "vs." in matchup})
    salida.sort(key=lambda j: j["fecha"], reverse=True)
    return salida[:max_juegos]


@lru_cache(maxsize=128)
def _descargar_calendario(team_id, season, season_type, ttl_horas):
    ruta = os.path.join(CACHE_DIR, f"calendario_{team_id}_{season}_{season_type.replace(' ', '')}.pkl")
    if ttl_horas > 0 and os.path.exists(ruta):
        if time.time() - os.path.getmtime(ruta) < ttl_horas * 3600:
            try:
                return pd.read_pickle(ruta)
            except Exception:
                pass

    from nba_api.stats.endpoints import leaguegamefinder   # import tardío: solo si se usa descanso/viaje
    ep = leaguegamefinder.LeagueGameFinder(team_id_nullable=team_id, season_nullable=season,
                                           season_type_nullable=season_type, timeout=30)
    df = ep.get_data_frames()[0]
    time.sleep(0.6)
    os.makedirs(CACHE_DIR, exist_ok=True)
    df.to_pickle(ruta)
    return df


def get_juegos_recientes_equipo(team_id, fecha_referencia, season, incluir_playoffs=False, max_juegos=8):
    """Últimos partidos del equipo anteriores a la fecha (temporada regular y, si se pide, playoffs)."""
    tipos = [TIPO_REGULAR] + ([TIPO_PLAYOFFS] if incluir_playoffs else [])
    tablas = [_descargar_calendario(team_id, season, t, P.TTL_CALENDARIO_HORAS) for t in tipos]
    tablas = [t for t in tablas if t is not None and not t.empty]
    if not tablas:
        return []
    return _parsear_juegos(pd.concat(tablas, ignore_index=True), fecha_referencia, max_juegos=max_juegos)


# ---------------------------------------------------------------------------
# DEFENSA POR POSICIÓN (totales que permite un rival a cada posición)
# ---------------------------------------------------------------------------
COLS_DPOS = ("MIN", "PTS", "REB", "AST", "FG3M", "STL", "BLK")


def _sumar_columnas(df):
    """Totales de las columnas que usa defensa_posicion.factor_posicion."""
    if df is None or df.empty:
        return {c: 0.0 for c in COLS_DPOS}
    return {c: float(pd.to_numeric(df[c], errors="coerce").fillna(0).sum()) if c in df.columns else 0.0
            for c in COLS_DPOS}


@lru_cache(maxsize=256)
def _descargar_dvp(season, rival_id, posicion, ttl_horas):
    """rival_id=0: toda la liga (referencia). Devuelve {col: total} de los jugadores de esa posición."""
    ruta = os.path.join(CACHE_DIR, f"dvp_{season}_{rival_id}_{posicion}.pkl")
    if ttl_horas > 0 and os.path.exists(ruta):
        if time.time() - os.path.getmtime(ruta) < ttl_horas * 3600:
            try:
                return pd.read_pickle(ruta)
            except Exception:
                pass

    from nba_api.stats.endpoints import leaguedashplayerstats   # import tardío
    ep = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season, opponent_team_id=rival_id, player_position_abbreviation_nullable=posicion,
        per_mode_detailed="Totals", timeout=30)
    datos = _sumar_columnas(ep.get_data_frames()[0])
    time.sleep(0.6)
    os.makedirs(CACHE_DIR, exist_ok=True)
    pd.to_pickle(datos, ruta)
    return datos


def get_defensa_posicion(rival_id, season):
    """
    {"rival": {pos: totales}, "liga": {pos: totales}} para G / F / C.
    Son 6 llamadas por rival la primera vez (+3 de referencia de la liga, compartidas); luego caché de 24 h.
    """
    from defensa_posicion import POSICIONES
    rival = {pos: _descargar_dvp(season, rival_id, pos, P.TTL_DVP_HORAS) for pos in POSICIONES}
    liga = {pos: _descargar_dvp(season, 0, pos, P.TTL_DVP_HORAS) for pos in POSICIONES}
    return {"rival": rival, "liga": liga}


# ---------------------------------------------------------------------------
# ROSTER
# ---------------------------------------------------------------------------
def get_team_roster(team_id, season=None):
    """Roster real de un equipo desde la NBA (las líneas vienen de odds_api.py). Incluye la posición."""
    roster = commonteamroster.CommonTeamRoster(team_id=team_id, season=season, timeout=30)
    df = roster.get_data_frames()[0]
    return [{"nombre": fila["PLAYER"], "estatus": "ACTIVE", "posicion": str(fila.get("POSITION") or "")}
            for _, fila in df.iterrows()]