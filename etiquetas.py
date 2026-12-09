"""Etiquetas por pick (bloques 3 y 5). SOLO describen: ninguna cambia una probabilidad (regla 14).

Las columnas que salen de aquí van a `picks`; la lista `razon_pick` junta las etiquetas "con nombre" que luego
cuenta reglas_etiquetas.py. Una etiqueta "a_favor" significa que la debilidad del rival empuja en la dirección del pick
(OVER con rival que permite de más, UNDER con rival que permite de menos); "en_contra" es lo opuesto.

Defensor específico (punto 12): NO está implementado. La columna `defensor_especifico` existe vacía a propósito; para
llenarla haría falta saber quién defiende a quién (emparejamientos), dato que hoy no se descarga.
"""
import json
import re

import parametros as P
from defensa_posicion import resumen_posiciones

MERCADOS_ZONA = ("player_threes", "player_points")


def etiqueta_colchon(direccion, linea, media, sigma):
    """('colchon_alto' | 'colchon_medio' | 'sin_colchon', sigmas de colchón) a favor del lado jugado."""
    if not sigma or sigma <= 0 or media is None or linea is None:
        return None, None
    d = (media - linea) if direccion == "OVER" else (linea - media)
    s = d / sigma
    if s >= P.COLCHON_ETIQ_ALTO_SIGMAS:
        return "colchon_alto", round(s, 3)
    if s >= P.COLCHON_ETIQ_MEDIO_SIGMAS:
        return "colchon_medio", round(s, 3)
    return "sin_colchon", round(s, 3)


def contexto_rival(res, eq, dvp):
    """Lo que ya calculó el motor sobre el RIVAL de `eq` (dict de equipo del bucle de analizar_partido)."""
    ataque = (res.get("equipos") or {}).get(eq["alias"]) or {}
    return {"perfil": (res.get("perfil_equipos") or {}).get(eq["rival"]) or {},
            "zonas_txt": ataque.get("dvp") or "", "zonas": ataque.get("dvp_stats") or {}, "dvp": dvp}


def _rank(perfil, clave):
    v = perfil.get(clave)
    return (v[0], v[1]) if isinstance(v, (tuple, list)) and len(v) == 2 else (None, None)


def _a_favor(direccion, alto):
    """alto=True: el rival da de más. Devuelve 'a_favor' / 'en_contra'."""
    return "a_favor" if (direccion == "OVER") == bool(alto) else "en_contra"


def etiquetar(pick, proy_j, mercado, posicion, ctx, spread_vegas, total_vegas):
    """Campos nuevos del pick (columnas de la tabla picks) más `razon_pick` (lista de etiquetas)."""
    razon, c = [], {}
    d = pick["direccion"]
    c["spread_vegas"], c["total_vegas"] = spread_vegas, total_vegas

    et, sig = etiqueta_colchon(d, pick["linea"], pick["proyeccion"], pick.get("sigma"))
    c["etiqueta_colchon"], c["colchon_sigmas"] = et, sig
    if et and et != "sin_colchon":
        razon.append(et)

    # banderas del proyector como columnas (el texto original de flags se conserva)
    flags = proy_j.get("flags") or []
    c["f_b2b"] = int(any("back-to-back" in f.lower() for f in flags))
    c["f_hot_streak"] = int(bool(proy_j.get("is_hot_streak")))
    c["f_blowout"] = int(any(f.startswith("Riesgo de blowout") for f in flags))
    c["f_min_bajas"] = round(float(proy_j.get("minutos_extra") or 0.0), 2)
    for col, nombre in (("f_b2b", "back_to_back"), ("f_hot_streak", "hot_streak"), ("f_blowout", "blowout")):
        if c[col]:
            razon.append(nombre)
    if c["f_min_bajas"] > 0:
        razon.append("min_por_bajas")

    # 8. defensa por posición: valor "permite vs la liga" de la posición del jugador y de ESTE mercado
    c["dvp_pos"], c["dvp_permite_pct"] = posicion, None
    if ctx.get("dvp") and posicion and P.MERCADOS.get(mercado):
        pct = resumen_posiciones(ctx["dvp"], P.MERCADOS[mercado]["cols"]).get(posicion)
        c["dvp_permite_pct"] = pct
        if pct is not None and abs(pct) >= P.ETIQ_DVP_PCT:
            razon.append("dvp_" + _a_favor(d, pct > 0))

    # 9. zonas de tiro permitidas: solo triples y puntos
    c["zona_2p_pct"] = c["zona_3p_pct"] = None
    if mercado in MERCADOS_ZONA and ctx.get("zonas"):
        c["zona_2p_pct"], c["zona_3p_pct"] = ctx["zonas"].get("2p_pct"), ctx["zonas"].get("3p_pct")
        txt = ctx.get("zonas_txt") or ""
        abierta = ((mercado == "player_threes" and ("PERÍMETRO" in txt or "COLAPSO" in txt))
                   or (mercado == "player_points" and ("INTERIOR" in txt or "PERÍMETRO" in txt or "COLAPSO" in txt)))
        if abierta:
            razon.append("zona_" + _a_favor(d, True))

    # 10. esquema del rival: ritmo, 3P permitido, rebotes permitidos y su puesto (1 = más rápido / permite MÁS)
    per = ctx.get("perfil") or {}
    for clave, col_v, col_r in (("ritmo", "rival_ritmo", "rival_ritmo_rank"),
                                ("triples_permitidos", "rival_3p_perm", "rival_3p_rank"),
                                ("rebotes_permitidos", "rival_reb_perm", "rival_reb_rank")):
        puesto, valor = _rank(per, clave)
        c[col_v], c[col_r] = valor, puesto
    n = per.get("n_equipos") or 30
    marca = P.ETIQ_RANK_MARCA

    def extremo(puesto):
        return None if puesto is None else (True if puesto <= marca else (False if puesto > n - marca else None))
    cols_mercado = set(P.MERCADOS.get(mercado, {}).get("cols", ()))
    for rank_col, nombre, aplica in (("rival_ritmo_rank", "esquema_ritmo", True),
                                     ("rival_3p_rank", "esquema_3p", "FG3M" in cols_mercado),
                                     ("rival_reb_rank", "esquema_reb", "REB" in cols_mercado)):
        alto = extremo(c[rank_col])
        if aplica and alto is not None:
            razon.append(f"{nombre}_{_a_favor(d, alto)}")

    # rankings extra (radar de contexto): puesto 1 = el que MÁS permite / más pérdidas propias
    extra = (("rival_ast_perm_rank", "asistencias_permitidas", "esquema_ast", "AST" in cols_mercado),
             ("rival_ft_perm_rank", "tiros_libres_permitidos", "esquema_ft", mercado == "player_points"),
             ("rival_3pa_perm_rank", "triples_intentados_permitidos", "esquema_3pa", "FG3M" in cols_mercado),
             ("rival_oreb_perm_rank", "reb_ofensivos_permitidos", "esquema_oreb", "REB" in cols_mercado),
             ("rival_tov_prop_rank", "perdidas_propias", "esquema_robos", mercado == "player_steals"))
    for col_r, clave, nombre, aplica in extra:
        puesto, _valor = _rank(per, clave)
        c[col_r] = puesto
        alto = extremo(puesto)
        if aplica and alto is not None:
            razon.append(f"{nombre}_{_a_favor(d, alto)}")

    c["defensor_especifico"] = None        # punto 12: no implementado a propósito (ver docstring)
    c["razon_pick"] = json.dumps(razon, ensure_ascii=False)
    return c


def etiquetas_de_razon(texto):
    """Lista de etiquetas guardada en picks.razon_pick (JSON); [] si falta o está mal formada."""
    try:
        v = json.loads(texto) if texto else []
        return [str(x) for x in v] if isinstance(v, list) else []
    except (ValueError, TypeError):
        return []


def banderas_desde_texto(flags_texto):
    """Reconstruye las banderas-columna desde el texto de flags (solo para llenar columnas NUEVAS de filas viejas)."""
    t = flags_texto or ""
    b2b = int("back-to-back" in t.lower())
    hot = int("hot streak" in t.lower())
    blow = int("Riesgo de blowout" in t)
    m = re.search(r"\+(\d+(?:\.\d+)?)\s*min por bajas", t)
    return {"f_b2b": b2b, "f_hot_streak": hot, "f_blowout": blow, "f_min_bajas": float(m.group(1)) if m else 0.0}


def razon_desde_banderas(b):
    razon = [n for col, n in (("f_b2b", "back_to_back"), ("f_hot_streak", "hot_streak"), ("f_blowout", "blowout"))
             if b.get(col)]
    if (b.get("f_min_bajas") or 0) > 0:
        razon.append("min_por_bajas")
    return razon


def hueco_no_descontado(direccion, linea_registro, linea_cierre, dvp_permite_pct):
    """Debilidad del rival a favor del pick y la línea NO se movió hacia ella. Necesita línea de cierre: sin ella,
    None (campo vacío). 1 = hueco no descontado, 0 = no."""
    if linea_cierre is None or linea_registro is None or dvp_permite_pct is None:
        return None
    a_favor = (dvp_permite_pct >= P.HUECO_DEBILIDAD_PCT) if direccion == "OVER" else (dvp_permite_pct <= -P.HUECO_DEBILIDAD_PCT)
    if not a_favor:
        return 0
    # movimiento de la línea en la dirección del pick: una línea que SUBE descuenta debilidad para un OVER (y para
    # el UNDER es al revés)
    mov = (linea_cierre - linea_registro) if direccion == "OVER" else (linea_registro - linea_cierre)
    return int(mov <= P.HUECO_MOVIMIENTO_MAX)
