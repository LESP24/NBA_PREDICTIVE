"""
Tipo de juego (regular / play-in / playoffs) e impacto de lesiones de equipo.
Todo puro: no descarga nada.
"""
import os

import pandas as pd

import parametros as P
from injury_report import peso_volumen

# El ID de partido de la NBA ("0042500001"): el tercer carácter es el tipo
TIPOS_ID = {"2": "regular", "4": "playoffs", "5": "play-in"}
TIPOS_VALIDOS = ("regular", "play-in", "playoffs")

NEUTRO = {
    "min_mult_titular": 1.0, "min_mult_banca": 1.0, "minutos_max": P.MINUTOS_MAX,
    "ritmo_mult": 1.0, "blowout_mult": 1.0, "sigma_mult": 1.0, "etiqueta": None,
}


def detectar_tipo(juego, fecha=None):
    """Devuelve (tipo, origen); origen: 'forzado', 'id' o 'supuesto' (no se pudo detectar)."""
    forzado = (os.getenv("TIPO_JUEGO") or P.TIPO_JUEGO_FORZADO or "").strip().lower()
    if forzado in TIPOS_VALIDOS:
        return forzado, "forzado"
    for clave in ("gameId", "game_id", "GAME_ID", "id"):
        gid = str(juego.get(clave) or "")
        if len(gid) == 10 and gid.startswith("00") and gid[2] in TIPOS_ID:
            return TIPOS_ID[gid[2]], "id"
    return "regular", "supuesto"


def obtener(tipo):
    """Parámetros efectivos para un tipo de juego (neutros si el interruptor está apagado)."""
    cfg = dict(NEUTRO)
    if P.USAR_CONTEXTO_TIPO_JUEGO:
        cfg.update(P.CONTEXTO_TIPO.get(tipo, {}))
    return cfg


def hay_ajustes(tipo):
    """True si el tipo de juego cambia algo respecto al neutro con la configuración actual."""
    return bool(P.USAR_CONTEXTO_TIPO_JUEGO and P.CONTEXTO_TIPO.get(tipo))


# ---------------------------------------------------------------------------
# IMPACTO DE LESIONADOS EN EL EQUIPO
# ---------------------------------------------------------------------------
_COLS_GMSC = ("PTS", "FGM", "FGA", "FTM", "FTA", "OREB", "DREB", "STL", "AST", "BLK", "PF", "TOV", "MIN")


def _gmsc_por_minuto(df, n=15):
    """(Game Score por minuto, minutos promedio) de los últimos n partidos, o (None, 0)."""
    if df is None or df.empty or not all(c in df.columns for c in _COLS_GMSC):
        return None, 0.0
    j = df[df["MIN"] > 0].head(n)
    if j.empty or j["MIN"].sum() <= 0:
        return None, 0.0
    gs = (j["PTS"] + 0.4 * j["FGM"] - 0.7 * j["FGA"] - 0.4 * (j["FTA"] - j["FTM"])
          + 0.7 * j["OREB"] + 0.3 * j["DREB"] + j["STL"] + 0.7 * j["AST"]
          + 0.7 * j["BLK"] - 0.4 * j["PF"] - j["TOV"])
    return float(gs.sum() / j["MIN"].sum()), float(j["MIN"].mean())


def perdida_por_lesiones(items, fecha, onoff=None):
    """
    items: lista de (nombre, estatus, game_log) o (nombre, estatus, game_log, player_id).
    onoff: {player_id: {"min": minutos_en_cancha, "diff": net_rating_on - net_rating_off}} (opcional).
    Devuelve (puntos de margen perdidos, detalle). Todo encogido y con topes.
    Con USAR_ONOFF y datos disponibles usa on/off; si no, un proxy con Game Score por minuto.
    """
    fecha = pd.to_datetime(fecha)
    total, detalle = 0.0, []
    for it in items:
        nombre, estatus, df = it[0], it[1], it[2]
        pid = it[3] if len(it) > 3 else None
        gs_min, min_prom = _gmsc_por_minuto(df)
        if gs_min is None:
            continue
        if (fecha - pd.to_datetime(df["GAME_DATE"].iloc[0])).days > P.LESION_DIAS_MAX:
            continue   # ausencia larga: los ratings de temporada ya la reflejan en parte

        metodo = "proxy"
        if P.USAR_ONOFF and onoff and pid in onoff:
            d = onoff[pid]
            peso = d["min"] / (d["min"] + P.ONOFF_C)
            perdida = max(0.0, d["diff"]) * peso * (min_prom / 48.0) * P.ONOFF_PESO
            metodo = "on/off"
        else:
            perdida = max(0.0, gs_min - P.GMSC_REEMPLAZO_POR_MIN) * min_prom * P.PESO_LESION
        perdida = min(perdida, P.LESION_TOPE_JUGADOR) * peso_volumen(estatus)
        if perdida >= 0.1:
            total += perdida
            detalle.append({"jugador": nombre, "estatus": estatus,
                            "perdida": round(perdida, 1), "metodo": metodo})
    return min(total, P.LESION_TOPE_EQUIPO), detalle