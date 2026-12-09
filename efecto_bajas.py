"""Efecto de la ausencia de un compañero en el rendimiento de un jugador (modo sombra).

Compara la tasa por minuto del jugador en los partidos de la temporada CON el compañero (jugó
BAJAS_MIN_JUEGA minutos o más) y SIN él (no aparece en su game log o no jugó), y encoge la diferencia
según cuántos partidos "sin" hay: con muestra chica el efecto se acerca a cero.

Es matemática pura sobre DataFrames de game log (GAME_DATE, MIN y las columnas del mercado): no usa red.
Los partidos se emparejan por fecha (un jugador juega a lo más un partido por día).
Solo se usa la temporada actual: antes de ella el compañero pudo estar en otro equipo.
"""
import pandas as pd

import parametros as P


def _fechas(df):
    return pd.to_datetime(df["GAME_DATE"]).dt.normalize()


def efecto_companero(df_jugador, df_companero, cols, inicio_temporada):
    """Efecto por minuto de que falte UN compañero, o None si no hay muestra suficiente.

    cols: columnas del mercado (se suman, como en los combinados).
    Devuelve dict con n_con, n_sin, tasa_con, tasa_sin, delta (sin encoger) y delta_enc (encogido).
    """
    if df_jugador is None or df_jugador.empty or df_companero is None:
        return None
    jug = df_jugador[(df_jugador["MIN"] > 0) & (_fechas(df_jugador) >= pd.Timestamp(inicio_temporada))]
    if jug.empty:
        return None
    fechas_jug = _fechas(jug)

    if df_companero.empty:
        juega, aparece = set(), set()
    else:
        f_comp = _fechas(df_companero)
        juega = set(f_comp[df_companero["MIN"] >= P.BAJAS_MIN_JUEGA])
        aparece = set(f_comp[df_companero["MIN"] > 0])

    con = jug[fechas_jug.isin(juega)]
    sin = jug[~fechas_jug.isin(aparece)]       # ni un minuto: ausente (los partidos con pocos minutos se descartan)
    n_con, n_sin = len(con), len(sin)
    if n_con < P.BAJAS_MIN_CON or n_sin < P.BAJAS_MIN_SIN:
        return None

    cols = [cols] if isinstance(cols, str) else list(cols)
    min_con, min_sin = float(con["MIN"].sum()), float(sin["MIN"].sum())
    if min_con <= 0 or min_sin <= 0:
        return None
    tasa_con = float(con[cols].sum(axis=1).sum()) / min_con
    tasa_sin = float(sin[cols].sum(axis=1).sum()) / min_sin
    delta = tasa_sin - tasa_con
    delta_enc = delta * n_sin / (n_sin + P.BAJAS_ENCOGIMIENTO)
    return {"n_con": n_con, "n_sin": n_sin, "tasa_con": tasa_con, "tasa_sin": tasa_sin,
            "delta": delta, "delta_enc": delta_enc}


def extra_por_bajas(df_jugador, dfs_companeros, cols, minutos_proy, media, inicio_temporada):
    """Unidades del mercado que se sumarían a la proyección por los compañeros ausentes.

    Suma los efectos encogidos de cada compañero (por minuto) x minutos proyectados y lo limita a
    +-BAJAS_EFECTO_MAX_REL de la media. Devuelve (extra, n_sin) con el n_sin del compañero de mayor efecto,
    o None si ninguno tiene muestra suficiente.
    """
    efectos = []
    for df_c in dfs_companeros:
        e = efecto_companero(df_jugador, df_c, cols, inicio_temporada)
        if e is not None:
            efectos.append(e)
    if not efectos:
        return None
    extra = sum(e["delta_enc"] for e in efectos) * float(minutos_proy)
    tope = P.BAJAS_EFECTO_MAX_REL * float(media)
    extra = max(-tope, min(tope, extra))
    principal = max(efectos, key=lambda e: abs(e["delta_enc"]))
    return round(extra, 3), principal["n_sin"]