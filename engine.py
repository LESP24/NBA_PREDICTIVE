"""
Motor de análisis. analizar_partido() devuelve un dict con todo el resultado y NO imprime
nada: la consola (main_engine.py) y Telegram (telegram_bot.py) solo lo formatean.

ETAPA 3: en vez de elegir un solo mercado por partido (escenarios excluyentes), evalúa
TODOS los mercados de TODOS los jugadores con línea y ordena las jugadas por valor.
El contexto del partido (ritmo, defensa) entra por z-scores en la proyección y como etiquetas.

ETAPA 5: tipo de juego (regular / play-in / playoffs) y lesiones de equipo (marcador, total,
spread y defensa del rival), cada uno detrás de un interruptor en parametros.py.
"""
import logging
import os
import subprocess
from functools import lru_cache

import pandas as pd

import contexto
import defensa_posicion
import parametros as P
import viaje
from edge_model import (escalera_multiplicadores, evaluar_lados, evaluar_linea, evaluar_umbral,
                        phi, probabilidades, quitar_vig)
from fetch_data import (get_defensa_posicion, get_gamelog_extendido, get_juegos_recientes_equipo,
                        get_onoff_equipo, get_player_id, get_team_roster)
from injury_report import (cargar_limites, cargar_reporte, check_injury_status,
                           lesionados_del_roster, peso_volumen)
from lineas_draftea import cargar_normalizado as cargar_draftea
from lineas_draftea import cargar_partidos, normalizar_umbrales
from odds_api import obtener_lineas_partido
from projection import contar_juegos_fuera, proyectar_jugador
from team_metrics import (contexto_liga, etiquetas_contexto, evaluar_debilidad_defensiva,
                          evaluar_defensa_equipo, proyectar_marcador)
from utils import normalizar_nombre

log = logging.getLogger(__name__)


def _fga_reciente(df, n=10):
    """Promedio de tiros intentados en los últimos n partidos jugados."""
    jugados = df[df["MIN"] > 0] if not df.empty else df
    if jugados.empty:
        return 0.0
    return float(jugados.head(n)["FGA"].mean())


def _min_reciente(df, n=10):
    """Promedio de MIN de los últimos n partidos jugados con MIN > 0."""
    jugados = df[df["MIN"] > 0] if not df.empty else df
    if jugados.empty:
        return 0.0
    return float(jugados.head(n)["MIN"].mean())


@lru_cache(maxsize=1)
def _version_codigo():
    """Hash corto del commit actual; agrega '+local' si hay cambios sin confirmar en archivos con
    seguimiento (los archivos nuevos sin seguimiento no cuentan). 'desconocida' si git no responde."""
    carpeta = os.path.dirname(os.path.abspath(__file__))
    try:
        h = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=carpeta, capture_output=True,
                           text=True, timeout=5, check=True).stdout.strip()
        sucio = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=carpeta,
                               capture_output=True, text=True, timeout=5, check=True).stdout.strip()
    except Exception:
        return "desconocida"
    if not h:
        return "desconocida"
    return h + ("+local" if sucio else "")


def _armar_linea(juego, equipo, nombre, pid, mercado, casino, proy, dist, n_out, pick, tipo,
                 minutos_lib=0.0, tiros_lib=0.0):
    """Fila para el registro de TODAS las líneas analizadas (con o sin pick)."""
    p_o, p_u, _ = probabilidades(proy["media"], proy["sigma"], casino["linea"], dist)
    prob_modelo_over = p_o / (p_o + p_u) if (p_o + p_u) > 0 else None
    try:
        prob_justa_over = quitar_vig(casino.get("over"), casino.get("under"))[0]
    except (ValueError, TypeError):
        prob_justa_over = None
    return {
        "fecha": juego["fecha"], "away": juego["awayAlias"], "home": juego["homeAlias"],
        "equipo": equipo, "jugador": nombre, "jugador_id": pid, "mercado": mercado,
        "linea": casino["linea"], "precio_over": casino.get("over"), "precio_under": casino.get("under"),
        "proyeccion": proy["media"], "sigma": proy["sigma"], "minutos_proy": proy["minutos_proy"],
        "prob_modelo_over": prob_modelo_over, "prob_justa_over": prob_justa_over,
        "flags": " | ".join(proy["flags"]) if proy["flags"] else None,
        "companeros_out": n_out, "ajuste_bajas": int(bool(P.AJUSTAR_MINUTOS_POR_BAJAS)),
        "version": _version_codigo(), "tipo_juego": tipo,
        "es_pick": 1 if pick else 0, "direccion_pick": pick["direccion"] if pick else None,
        "minutos_liberados": round(minutos_lib, 1), "tiros_liberados": round(tiros_lib, 1),
    }


def armar_parlay(picks):
    """
    Parlay conservador: máx. MAX_PIERNAS_PARLAY piernas, una por jugador y un máximo por equipo
    (las piernas del mismo equipo suelen estar correlacionadas). La probabilidad conjunta
    asume independencia, así que es una estimación optimista.
    """
    elegidos, jugadores, por_equipo = [], set(), {}
    for p in sorted(picks, key=lambda x: x.get("calidad") or 0, reverse=True):
        if p["jugador_norm"] in jugadores:
            continue
        if por_equipo.get(p["equipo"], 0) >= P.MAX_PIERNAS_POR_EQUIPO:
            continue
        elegidos.append(p)
        jugadores.add(p["jugador_norm"])
        por_equipo[p["equipo"]] = por_equipo.get(p["equipo"], 0) + 1
        if len(elegidos) == P.MAX_PIERNAS_PARLAY:
            break

    if len(elegidos) < 2:
        return None

    prob = 1.0
    for p in elegidos:
        prob *= p["prob_final"]
    return {"piernas": elegidos, "prob_conjunta": prob}


def _armar_pick(juego, equipo, nombre, clave, pid, mercado, fuente, linea, cand, proy):
    return {
        "fecha": juego["fecha"], "away": juego["awayAlias"], "home": juego["homeAlias"],
        "equipo": equipo, "jugador": nombre, "jugador_norm": clave, "jugador_id": pid,
        "mercado": mercado, "mercado_nombre": P.MERCADOS[mercado]["nombre"],
        "fuente": fuente, "direccion": cand["direccion"], "linea": linea, "precio": cand["precio"],
        "proyeccion": proy["media"], "sigma": proy["sigma"],
        "prob_modelo": cand["prob_modelo"], "prob_justa": cand["prob_justa"],
        "prob_final": cand["prob_final"], "edge": cand["edge"], "ev": cand["ev"],
        "kelly": cand["kelly"], "calidad": cand["calidad"],
        "minutos_proy": proy["minutos_proy"], "is_hot_streak": proy["is_hot_streak"],
        "flags": proy["flags"], "escalera": [],
    }


def _pick_partido(away, home, fecha, mercado, cand, linea, proyeccion, sigma):
    return {
        "fecha": fecha, "away": away, "home": home, "equipo": "-",
        "jugador": f"{away}@{home}", "jugador_id": None,
        "mercado": mercado, "mercado_nombre": P.MERCADOS_PARTIDO[mercado],
        "fuente": "Draftea", "direccion": cand["direccion"], "linea": linea, "precio": cand["precio"],
        "proyeccion": round(proyeccion, 1), "sigma": sigma,
        "prob_modelo": cand["prob_modelo"], "prob_justa": cand["prob_justa"],
        "prob_final": cand["prob_final"], "edge": cand["edge"], "ev": cand["ev"],
        "kelly": cand["kelly"], "calidad": cand["calidad"],
    }


def evaluar_partido_draftea(away, home, fecha, proy, datos):
    """
    Evalúa ganador, spread y total con los multiplicadores de Draftea.
    Probabilidades con una normal alrededor de la proyección (SIGMA_MARGEN / SIGMA_TOTAL) y
    mezcladas con la probabilidad justa del mercado, como en las jugadas de jugadores.
    """
    picks = []
    m, total = proy["margen_local"], proy["total"]

    try:
        g = datos.get("gana")
        if g:
            p_local = phi(m / P.SIGMA_MARGEN)
            cand = evaluar_lados({"VISITANTE": 1.0 - p_local, "LOCAL": p_local},
                                 {"VISITANTE": g["visitante"], "LOCAL": g["local"]})
            if cand:
                picks.append(_pick_partido(away, home, fecha, "game_ml", cand, 0.0, m, P.SIGMA_MARGEN))

        sp = datos.get("spread")
        if sp:
            sv = sp["linea_visitante"]
            # el visitante cubre si el margen del local queda por debajo de la línea del visitante
            p_vis = phi((sv - m) / P.SIGMA_MARGEN)
            cand = evaluar_lados({"VISITANTE": p_vis, "LOCAL": 1.0 - p_vis},
                                 {"VISITANTE": sp["visitante"], "LOCAL": sp["local"]})
            if cand:
                linea = sv if cand["direccion"] == "VISITANTE" else -sv
                picks.append(_pick_partido(away, home, fecha, "game_spread", cand, linea, m, P.SIGMA_MARGEN))

        t = datos.get("total")
        if t:
            p_over = 1.0 - phi((t["linea"] - total) / P.SIGMA_TOTAL)
            cand = evaluar_lados({"OVER": p_over, "UNDER": 1.0 - p_over},
                                 {"OVER": t["over"], "UNDER": t["under"]})
            if cand:
                picks.append(_pick_partido(away, home, fecha, "game_total", cand, t["linea"], total, P.SIGMA_TOTAL))
    except (KeyError, TypeError, ValueError) as e:
        log.warning("Líneas de partido de Draftea mal formadas: %s", e)

    return picks


def analizar_partido(juego, fecha, season, total_manual=None, progreso=None):
    """
    juego: dict de daily_schedule.get_daily_games (awayId/awayAlias/homeId/homeAlias).
    total_manual: total de Vegas si la API no lo trae.
    progreso: callback opcional(texto) para avisar avances (Telegram).
    """
    def avance(texto):
        if progreso:
            progreso(texto)

    away, home = juego["awayAlias"], juego["homeAlias"]
    juego = {**juego, "fecha": fecha}
    res = {
        "fecha": fecha, "season": season, "away": away, "home": home,
        "lineas_partido": {}, "proyeccion": None, "equipos": {}, "contexto": [],
        "lesiones": [], "picks": [], "picks_partido": [], "lineas": [], "draftea_partido_capturado": False,
        "parlays": {}, "avisos": [],
        "jugadores_analizados": 0, "reporte_lesiones_actualizado": None,
        "tipo_juego": "regular", "impacto_equipo": {}, "impacto_viaje": {}, "factores_activos": [],
    }

    # 0. TIPO DE JUEGO -------------------------------------------------------------
    tipo, origen = contexto.detectar_tipo(juego, fecha)
    ctx_t = contexto.obtener(tipo)
    res["tipo_juego"] = tipo
    notas_ctx = []
    if tipo != "regular":
        notas_ctx.append(f"Tipo de juego: {tipo}")
    if contexto.hay_ajustes(tipo):
        res["factores_activos"].append(f"tipo_juego:{tipo}")
    if origen == "supuesto" and str(fecha)[5:7] in ("04", "05", "06"):
        res["avisos"].append("No se pudo detectar el tipo de juego (se asume regular). Si es play-in o "
                             "playoffs, corre con la variable TIPO_JUEGO=playoffs (o play-in).")

    def _gl(pid):
        """Historial del jugador; en playoffs incluye los juegos de la serie ya jugados."""
        if tipo == "playoffs":
            return get_gamelog_extendido(pid, fecha, season, incluir_playoffs=True)
        return get_gamelog_extendido(pid, fecha, season)

    # 1. LÍNEAS ---------------------------------------------------------------
    avance("Descargando líneas de los casinos…")
    lineas_casinos, lineas_partido = obtener_lineas_partido(away, home)
    if total_manual is not None and lineas_partido.get("total") is None:
        lineas_partido["total"] = total_manual
    res["lineas_partido"] = lineas_partido

    lineas_norm = {normalizar_nombre(n): d for n, d in lineas_casinos.items()}
    draftea_norm = cargar_draftea()

    if not lineas_casinos:
        res["avisos"].append("Sin líneas de casino para este partido (¿aún no publicadas o error de API?).")
    if not lineas_norm and not draftea_norm:
        res["avisos"].append("No hay líneas de jugadores: solo se proyecta el marcador.")

    # 2. MÉTRICAS DE EQUIPO -------------------------------------------------------
    avance("Calculando métricas de equipos…")
    ctx = contexto_liga(season)
    metricas = {
        juego["homeId"]: evaluar_defensa_equipo(juego["homeId"], home, season),
        juego["awayId"]: evaluar_defensa_equipo(juego["awayId"], away, season),
    }
    def_h, off_h, pace_h = metricas[juego["homeId"]]
    def_a, off_a, pace_a = metricas[juego["awayId"]]
    if ctx is None or def_h is None or def_a is None:
        res["avisos"].append("No se pudieron obtener las métricas de los equipos.")
        return res

    # Lesiones: reporte, rosters e impacto en el equipo
    reporte, actualizado = cargar_reporte()
    limites_minutos = cargar_limites()
    res["reporte_lesiones_actualizado"] = actualizado

    alias_de = {juego["homeId"]: home, juego["awayId"]: away}
    rosters, perdidas = {}, {juego["homeId"]: 0.0, juego["awayId"]: 0.0}
    for tid in perdidas:
        try:
            rosters[tid] = get_team_roster(tid, season=season)
        except Exception as e:
            res["avisos"].append(f"No se pudo leer el roster de {alias_de[tid]}: {e}")

    if P.USAR_LESIONES_EQUIPO:
        usa_onoff = False
        for tid, roster_t in rosters.items():
            onoff = None
            if P.USAR_ONOFF:
                try:
                    onoff = get_onoff_equipo(tid, season)
                except Exception as e:
                    res["avisos"].append(f"On/off de {alias_de[tid]} no disponible ({e}): se usa el proxy.")
            items = []
            for nombre, est in lesionados_del_roster(roster_t, reporte):
                pid_j = get_player_id(nombre)
                if pid_j:
                    items.append((nombre, est, _gl(pid_j), pid_j))
            perdida, detalle = contexto.perdida_por_lesiones(items, fecha, onoff)
            perdidas[tid] = perdida
            if detalle:
                usa_onoff = usa_onoff or any(d["metodo"] == "on/off" for d in detalle)
                res["impacto_equipo"][alias_de[tid]] = {"perdida": round(perdida, 1), "detalle": detalle}
                notas_ctx.append(f"Lesiones de {alias_de[tid]}: -{perdida:.1f} pts de margen estimados "
                                 f"({', '.join(d['jugador'] for d in detalle)})")
        if any(v > 0 for v in perdidas.values()):
            res["factores_activos"].append("lesiones_equipo")
            if usa_onoff:
                res["factores_activos"].append("onoff")

    if not P.USAR_LESIONES_EQUIPO:
        try:
            n_bajas = {alias_de[tid]: sum(1 for _ in lesionados_del_roster(roster_t, reporte))
                       for tid, roster_t in rosters.items()}
            if any(n > 0 for n in n_bajas.values()):
                detalle_bajas = ", ".join(f"{a}: {n}" for a, n in n_bajas.items() if n > 0)
                res["avisos"].append(
                    f"Marcador, total y spread SIN ajuste por bajas ({detalle_bajas}). "
                    "No son comparables con líneas de casino, que sí las incorporan.")
        except Exception as e:
            res["avisos"].append(f"No se pudo contar las bajas del equipo ({e}): se omite.")

    # Descanso, viaje y altitud: solo mueven el marcador/total/spread (no la defensa del rival ni los jugadores)
    perdidas_viaje = {juego["homeId"]: 0.0, juego["awayId"]: 0.0}
    if P.USAR_DESCANSO_VIAJE:
        try:
            po = tipo == "playoffs"
            ev = viaje.evaluar_descanso_viaje(
                home, away,
                get_juegos_recientes_equipo(juego["homeId"], fecha, season, incluir_playoffs=po),
                get_juegos_recientes_equipo(juego["awayId"], fecha, season, incluir_playoffs=po), fecha)
            res["impacto_viaje"] = ev
            perdidas_viaje = {juego["homeId"]: ev[home]["perdida"], juego["awayId"]: ev[away]["perdida"]}
            if any(v > 0 for v in perdidas_viaje.values()):
                res["factores_activos"].append("descanso_viaje")
        except Exception as e:
            res["avisos"].append(f"No se pudo calcular descanso y viaje ({e}): se omite.")

    proy = proyectar_marcador(
        pace_h, pace_a, off_h, off_a, def_h, def_a,
        linea_total_vegas=lineas_partido.get("total"),
        spread_vegas=lineas_partido.get("spread_local"),
        perdida_local=perdidas[juego["homeId"]] + perdidas_viaje[juego["homeId"]],
        perdida_visitante=perdidas[juego["awayId"]] + perdidas_viaje[juego["awayId"]],
        pace_mult=ctx_t["ritmo_mult"],
    )
    res["proyeccion"] = proy

    datos_partido = cargar_partidos().get(f"{away}@{home}", {})
    res["draftea_partido_capturado"] = bool(datos_partido)
    res["picks_partido"] = evaluar_partido_draftea(away, home, fecha, proy, datos_partido)

    res["contexto"] = (notas_ctx + etiquetas_contexto(home, def_h, proy["pace_juego"], ctx)
                       + etiquetas_contexto(away, def_a, None, ctx))
    for alias, id_rival in ((home, juego["awayId"]), (away, juego["homeId"])):
        perfil, stats = evaluar_debilidad_defensiva(id_rival, season)
        # el perfil describe la defensa del rival; se guarda bajo el equipo que lo ataca
        res["equipos"][alias] = {"dvp": perfil, "dvp_stats": stats}

    # 3. JUGADORES --------------------------------------------------------------
    margen_ref = (-proy["spread_local"] if proy["spread_local"] is not None else proy["margen_local"])
    equipos = [
        {"id": juego["homeId"], "alias": home, "rival": away, "rival_id": juego["awayId"], "es_local": True},
        {"id": juego["awayId"], "alias": away, "rival": home, "rival_id": juego["homeId"], "es_local": False},
    ]
    omitidos = 0

    for eq in equipos:
        avance(f"Analizando jugadores de {eq['alias']}…")
        def_rival, _, pace_rival = metricas[eq["rival_id"]]
        _, _, pace_propio = metricas[eq["id"]]
        pace_factor = (pace_propio + pace_rival) / (pace_propio + ctx["pace_media"])
        def_factor = def_rival / ctx["def_media"]
        if P.USAR_LESIONES_EQUIPO:   # el rival sin piezas defensivas concede más
            def_factor *= 1.0 + (1.0 - P.LESION_FRAC_OFENSIVA) * perdidas[eq["rival_id"]] / P.PTS_EQUIPO_REF
        es_favorito = (margen_ref > 0) if eq["es_local"] else (margen_ref < 0)

        roster = rosters.get(eq["id"])
        if roster is None:
            continue
        pos_de = {normalizar_nombre(j["nombre"]): defensa_posicion.posicion_primaria(j.get("posicion"))
                  for j in roster}
        dvp = None
        if P.USAR_DEFENSA_POSICION:
            try:
                dvp = get_defensa_posicion(eq["rival_id"], season)
            except Exception as e:
                res["avisos"].append(f"Defensa por posición de {eq['rival']} no disponible ({e}): se omite.")

        # Candidatos: jugadores sanos con al menos una línea
        candidatos, lesionados = [], []
        for j in roster:
            nombre = j["nombre"]
            clave = normalizar_nombre(nombre)
            estatus = check_injury_status(nombre, reporte)

            if estatus != "ACTIVE":
                lesionados.append((nombre, estatus))
                continue

            casino = lineas_norm.get(clave, {}).get("mercados", {})
            draftea = draftea_norm.get(clave, {})
            mercados = [m for m in P.MERCADOS_ACTIVOS if m in casino or m in draftea]
            if not mercados:
                continue

            pid = get_player_id(nombre)
            if not pid:
                omitidos += 1
                continue
            df = _gl(pid)
            if df.empty:
                omitidos += 1
                continue
            candidatos.append({"nombre": nombre, "clave": clave, "pid": pid, "df": df, "pos": pos_de.get(clave),
                               "casino": casino, "draftea": draftea, "mercados": mercados})

        # Volumen liberado por lesionados, repartido según los tiros recientes de los compañeros
        tiros_liberados = 0.0
        minutos_liberados = 0.0
        for nombre, estatus in lesionados:
            pid = get_player_id(nombre)
            if not pid:
                continue
            tiros = _fga_reciente(_gl(pid)) * peso_volumen(estatus)
            if tiros > 0:
                tiros_liberados += tiros
                res["lesiones"].append({"equipo": eq["alias"], "jugador": nombre, "estatus": estatus,
                                        "tiros_liberados": round(tiros, 1)})
            minutos_liberados += _min_reciente(_gl(pid)) * peso_volumen(estatus)
        n_out = sum(1 for _, est in lesionados if est == "OUT")

        fgas = {c["clave"]: _fga_reciente(c["df"]) for c in candidatos}
        total_fga = sum(fgas.values())
        extra_puntos = {}
        if tiros_liberados > 0 and total_fga > 0:
            # Cada jugador absorbe en proporción a su peso en los tiros TOTALES del equipo (sin
            # el lesionado), no solo entre quienes tienen línea: así un roster con pocas líneas
            # no concentra todo el volumen en dos jugadores.
            denominador = max(P.FGA_EQUIPO - tiros_liberados, total_fga)
            extra_puntos = {
                k: min(P.EXTRA_PUNTOS_MAX,
                       tiros_liberados * (v / denominador) * P.ABSORCION_VOLUMEN * P.PUNTOS_POR_TIRO)
                for k, v in fgas.items()}

        minutos_prom = {c["clave"]: _min_reciente(c["df"]) for c in candidatos}
        minutos_extra_de = {}
        if P.AJUSTAR_MINUTOS_POR_BAJAS and minutos_liberados > 0:
            suma_prom = sum(minutos_prom.values())
            if suma_prom > 0:
                for c in candidatos:
                    proporcion = minutos_prom.get(c["clave"], 0) / suma_prom
                    minutos_extra_de[c["clave"]] = minutos_liberados * P.FRACCION_MINUTOS_REPARTIDOS * proporcion

        # Aviso de regreso de lesión: partidos del equipo desde el último juego del jugador (solo informativo)
        juegos_fuera_de = {}
        try:
            juegos_eq = get_juegos_recientes_equipo(eq["id"], fecha, season, incluir_playoffs=(tipo == "playoffs"))
            inicio_temp = pd.Timestamp(int(season[:4]), 9, 1)
            for c in candidatos:
                jugados = c["df"][c["df"]["MIN"] > 0]
                if not jugados.empty:
                    juegos_fuera_de[c["clave"]] = contar_juegos_fuera(
                        jugados["GAME_DATE"].iloc[0], juegos_eq, inicio_temp)
        except Exception as e:
            res["avisos"].append(f"No se pudo calcular el aviso de regreso de lesión de {eq['alias']} ({e}): se omite.")
        # Evaluar TODOS los mercados con línea
        for c in candidatos:
            res["jugadores_analizados"] += 1
            extra = extra_puntos.get(c["clave"], 0.0)

            for mercado in c["mercados"]:
                dist = P.MERCADOS[mercado]["dist"]
                base = dict(df=c["df"], mercado=mercado, fecha=fecha, rival=eq["rival"],
                            es_local=eq["es_local"], pace_factor=pace_factor, def_factor=def_factor,
                            spread_abs=abs(margen_ref), es_favorito=es_favorito,
                            minutos_max=limites_minutos.get(c["clave"]), ctx_tipo=ctx_t,
                            juegos_fuera=juegos_fuera_de.get(c["clave"], 0))
                if dvp:
                    pf, _ = defensa_posicion.factor_posicion(dvp, c["pos"], P.MERCADOS[mercado]["cols"], mercado)
                    base["pos_factor"] = pf
                    if abs(pf - 1.0) >= 0.005 and "defensa_posicion" not in res["factores_activos"]:
                        res["factores_activos"].append("defensa_posicion")

                casino = c["casino"].get(mercado)
                if casino:
                    proy_j = proyectar_jugador(
                        **base,
                        extra_puntos=(0.0 if P.AJUSTAR_MINUTOS_POR_BAJAS
                                      else (extra if P.APLICAR_USO_A_CASINO else 0.0)),
                        minutos_extra=minutos_extra_de.get(c["clave"], 0.0))
                    if proy_j:
                        cand = evaluar_linea(proy_j["media"], proy_j["sigma"], casino["linea"], dist,
                                             casino.get("over"), casino.get("under"))
                        pick_casino = None
                        if cand:
                            pick = _armar_pick(juego, eq["alias"], c["nombre"], c["clave"], c["pid"],
                                               mercado, "Oficial", casino["linea"], cand, proy_j)
                            if cand["prob_justa"] is not None:
                                # multiplicador mínimo que debería pagar Draftea en cada umbral cercano
                                p_justa_over = (cand["prob_justa"] if cand["direccion"] == "OVER"
                                                else 1.0 - cand["prob_justa"])
                                pick["escalera"] = escalera_multiplicadores(
                                    proy_j["media"], proy_j["sigma"], casino["linea"], dist,
                                    p_justa_over, lado=cand["direccion"])
                            pick["ajuste_bajas"] = bool(P.AJUSTAR_MINUTOS_POR_BAJAS)
                            pick["companeros_out"] = n_out
                            # DESCARTA UNDER en mercados solo OVER (robos y bloqueos)
                            mercado_nombre = P.MERCADOS.get(mercado, {}).get("nombre", "")
                            if not (mercado_nombre in P.MERCADOS_SOLO_OVER and pick["direccion"] == "UNDER"):
                                res["picks"].append(pick)
                                pick_casino = pick
                        res["lineas"].append(_armar_linea(juego, eq["alias"], c["nombre"], c["pid"], mercado,
                                                          casino, proy_j, dist, n_out, pick_casino, tipo,
                                                          minutos_liberados, tiros_liberados))

                umbrales = normalizar_umbrales(c["draftea"].get(mercado))
                if umbrales:
                    proy_j = proyectar_jugador(**base, extra_puntos=0.0 if P.AJUSTAR_MINUTOS_POR_BAJAS else extra,
                                               minutos_extra=minutos_extra_de.get(c["clave"], 0.0))
                    if proy_j:
                        mejor = None   # entre varios umbrales del mismo mercado se queda el de mayor EV
                        for u in umbrales:
                            if u["precio"]:
                                # Draftea paga si es MAYOR O IGUAL: "N+" entero equivale a "mayor que N-0.5"
                                linea_ef = u["linea"] - 0.5 if float(u["linea"]).is_integer() else u["linea"]
                                p_over = probabilidades(proy_j["media"], proy_j["sigma"], linea_ef, dist)[0]
                                cand = evaluar_umbral(p_over, u["precio"])
                            else:
                                linea_ef = u["linea"]
                                cand = evaluar_linea(proy_j["media"], proy_j["sigma"], linea_ef, dist)
                            if cand and (mejor is None or cand["calidad"] > mejor[0]["calidad"]):
                                mejor = (cand, linea_ef)
                        if mejor:
                            pick = _armar_pick(
                                juego, eq["alias"], c["nombre"], c["clave"], c["pid"],
                                mercado, "Draftea", mejor[1], mejor[0], proy_j)
                            pick["ajuste_bajas"] = bool(P.AJUSTAR_MINUTOS_POR_BAJAS)
                            pick["companeros_out"] = n_out
                            # DESCARTA UNDER en mercados solo OVER (robos y bloqueos)
                            mercado_nombre = P.MERCADOS.get(mercado, {}).get("nombre", "")
                            if not (mercado_nombre in P.MERCADOS_SOLO_OVER and pick["direccion"] == "UNDER"):
                                res["picks"].append(pick)

    if omitidos:
        res["avisos"].append(f"{omitidos} jugadores omitidos por no encontrarse su ID o su historial.")
    if res["lesiones"] and lineas_casinos:
        res["avisos"].append(
            "Los casinos ya suelen incorporar lesiones conocidas: el volumen liberado "
            "solo se aplica a las líneas de Draftea.")

    # 4. ORDEN Y PARLAYS ------------------------------------------------------------
    res["picks"].sort(key=lambda p: (p["fuente"], -(p.get("calidad") or 0)))
    for fuente in ("Draftea", "Oficial"):
        parlay = armar_parlay([p for p in res["picks"] if p["fuente"] == fuente])
        if parlay:
            res["parlays"][fuente] = parlay

    return res