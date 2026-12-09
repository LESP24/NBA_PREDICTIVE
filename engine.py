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

import bajas_marcador
import contexto
import defensa_posicion
import parametros as P
import viaje
import apuestas
import etiquetas
import marcador_v2
import radar
from calibracion import (estado_k, evaluar_linea as evaluar_estres, minutos_extra_calibrado, minutos_extra_sombra,
                         p_over_mezcla, peso_modelo as peso_modelo_calibrado)
import efecto_bajas
from edge_model import (escalera_multiplicadores, evaluar_lados, evaluar_linea, evaluar_umbral,
                        media_implicita, phi, probabilidades, quitar_vig)
from fetch_data import (get_defensa_posicion, get_gamelog_extendido, get_juegos_recientes_equipo,
                        get_onoff_equipo, get_player_id, get_team_roster)
from injury_report import (cargar_limites, cargar_reporte, check_injury_status,
                           lesionados_del_roster, peso_volumen)
from lineas_draftea import cargar_normalizado as cargar_draftea
from lineas_draftea import cargar_partidos, normalizar_umbrales
from odds_api import obtener_lineas_partido
from projection import contar_juegos_fuera, proyectar_jugador
from team_metrics import (contexto_liga, etiquetas_contexto, evaluar_debilidad_defensiva,
                          evaluar_defensa_equipo, perfil_equipo, proyectar_marcador, reajustar_proyeccion)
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
                 minutos_lib=0.0, tiros_lib=0.0, extras=None):
    """Fila para el registro de TODAS las líneas analizadas (con o sin pick)."""
    p_o, p_u, _ = probabilidades(proy["media"], proy["sigma"], casino["linea"], dist)
    prob_modelo_over = p_o / (p_o + p_u) if (p_o + p_u) > 0 else None
    try:
        prob_justa_over = quitar_vig(casino.get("over"), casino.get("under"))[0]
    except (ValueError, TypeError):
        prob_justa_over = None
    linea = {
        "fecha": juego["fecha"], "away": juego["awayAlias"], "home": juego["homeAlias"],
        "equipo": equipo, "jugador": nombre, "jugador_id": pid, "mercado": mercado,
        "linea": casino["linea"], "precio_over": casino.get("over"), "precio_under": casino.get("under"),
        "proyeccion": proy["media"], "sigma": proy["sigma"], "minutos_proy": proy["minutos_proy"],
        "prob_modelo_over": prob_modelo_over, "prob_justa_over": prob_justa_over,
        "flags": " | ".join(proy["flags"]) if proy["flags"] else None,
        "companeros_out": n_out, "ajuste_bajas": int(bool(_ajusta_bajas())),
        "version": _version_codigo() + ("+cal" if P.USAR_CALIBRACION else ""), "tipo_juego": tipo,
        "es_pick": 1 if pick else 0, "direccion_pick": pick["direccion"] if pick else None,
        "minutos_liberados": round(minutos_lib, 1), "tiros_liberados": round(tiros_lib, 1),
        # la prueba de estrés solo existe si la línea tiene pick (necesita un lado elegido)
        "min_estres": pick.get("min_estres") if pick else None,
        "p_estres": pick.get("p_estres") if pick else None,
        "p_calibrada": pick.get("p_calibrada") if pick else None,
        "minutos_extra": proy.get("minutos_extra"), "extra_puntos": proy.get("extra_puntos"),
    }
    linea.update({
        "spread_vegas": proy.get("spread_vegas"), "total_vegas": proy.get("total_vegas"),
        "min_estres_menos": pick.get("min_estres_menos") if pick else None,
        "p_estres_menos": pick.get("p_estres_menos") if pick else None,
        "prob_paliza": proy.get("p_paliza") or None,
        "ajuste_escenario_min": proy.get("ajuste_escenario_min") or None,
        "minutos_extra_sombra": proy.get("minutos_extra_sombra"),
        "extra_puntos_sombra": proy.get("extra_puntos_sombra"),
    })
    if extras is not None:      # modo sombra (efecto de bajas, factores): solo si algún interruptor está encendido
        linea.update(extras)
    return linea


def _p_over_mezcla(proy_j, mercado, linea_ef):
    """P(OVER) como mezcla normal/paliza (cambio 7) o None si el escenario ponderado no aplica a este jugador."""
    p_pal = proy_j.get("p_paliza") or 0.0
    if p_pal > 0 and proy_j.get("minutos_paliza") and proy_j.get("minutos_proy"):
        return p_over_mezcla(mercado, linea_ef, proy_j["media"], proy_j["sigma"],
                             proy_j["minutos_proy"], proy_j["minutos_paliza"], p_pal)
    return None


def _datos_medicion(proy_j):
    """Campos de medición que acompañan al pick (columnas nuevas de picks): sombra de extras y escenarios."""
    return {"minutos_extra_sombra": proy_j.get("minutos_extra_sombra"),
            "extra_puntos_sombra": proy_j.get("extra_puntos_sombra"),
            "prob_paliza": proy_j.get("p_paliza") or None,
            "ajuste_escenario_min": proy_j.get("ajuste_escenario_min") or None}


def _sombra_extras(proy_j, mercado, n_out, extra):
    """Cambio 21: minutos_extra y extra_puntos se calculan y guardan también para los Under (y para puntos), sin
    aplicarlos a la proyección. Solo entran a la prueba de estrés de los Under (ESTRES_UNDER_CON_EXTRAS)."""
    if not P.SOMBRA_EXTRAS_UNDER:
        return
    proy_j["minutos_extra_sombra"] = minutos_extra_sombra(n_out)
    proy_j["extra_puntos_sombra"] = round(extra, 2) if "PTS" in P.MERCADOS[mercado]["cols"] else 0.0


def _bajas_sombra(df_jugador, dfs_out, mercado, proy, inicio_temporada):
    """Campos de `lineas` del efecto de las bajas (modo sombra). Valores None si no hay muestra o el
    mercado no está en BAJAS_MERCADOS. No toca la proyección."""
    vacio = {"bajas_extra": None, "bajas_n_sin": None}
    if not dfs_out or mercado not in P.BAJAS_MERCADOS:
        return vacio
    r = efecto_bajas.extra_por_bajas(df_jugador, dfs_out, P.MERCADOS[mercado]["cols"],
                                     proy["minutos_proy"], proy["media"], inicio_temporada)
    return vacio if r is None else {"bajas_extra": r[0], "bajas_n_sin": r[1]}


def _jugada_segura(nombre, equipo, mercado, casino, proy, dist):
    """Jugada con COLCHÓN sobre la línea real del casino (la cuota normal, no un umbral regalado): la proyección
    supera la línea por >= COLCHON_SIGMAS_MIN sigmas y >= COLCHON_REL_MIN de la línea, el modelo da >=
    SEGURA_PROB_MODELO_MIN y la cuota paga >= SEGURA_CUOTA_MIN. Devuelve la de mayor colchón de los dos lados, o None."""
    if proy["minutos_proy"] < P.SEGURA_MIN_MINUTOS or any(f.startswith("Regreso de lesión") for f in proy["flags"]):
        return None
    try:
        p_justa_over = quitar_vig(casino.get("over"), casino.get("under"))[0]
    except (ValueError, TypeError):
        return None
    nombre_mercado = P.MERCADOS[mercado]["nombre"]
    lados = ("OVER",) if nombre_mercado in P.MERCADOS_SOLO_OVER else ("OVER", "UNDER")
    linea, media, sigma = casino["linea"], proy["media"], max(proy["sigma"], 1e-6)
    p_over, p_under = probabilidades(media, sigma, linea, dist)[:2]
    w = peso_modelo_calibrado(mercado)
    mejor = None
    for lado in lados:
        cuota = casino.get(lado.lower())
        if not cuota or cuota < P.SEGURA_CUOTA_MIN:
            continue
        colchon = (media - linea) if lado == "OVER" else (linea - media)
        p_modelo = p_over if lado == "OVER" else p_under
        if (colchon / sigma < P.COLCHON_SIGMAS_MIN or colchon / max(linea, 0.5) < P.COLCHON_REL_MIN
                or p_modelo < P.SEGURA_PROB_MODELO_MIN):
            continue
        p_mercado = p_justa_over if lado == "OVER" else 1.0 - p_justa_over
        cand = {"lado": lado, "cuota": cuota, "colchon": colchon, "colchon_sigmas": colchon / sigma,
                "p_modelo": p_modelo, "p_mercado": p_mercado, "p_final": p_mercado + w * (p_modelo - p_mercado)}
        if mejor is None or cand["colchon_sigmas"] > mejor["colchon_sigmas"]:
            mejor = cand
    if mejor is None:
        return None
    return {"jugador": nombre, "equipo": equipo, "mercado": mercado, "mercado_nombre": nombre_mercado,
            "linea": linea, "proyeccion": media, "minutos_proy": proy["minutos_proy"],
            "flags": list(proy["flags"]), **mejor}


def _p_mercado_over(casino, sigma, linea_ef, dist):
    """Probabilidad de los casinos (sin vig) de superar `linea_ef`, desplazando la distribución como la escalera.
    Es confiable cerca de la línea del casino y una aproximación lejos de ella. None si no se puede calcular."""
    try:
        p_justa_over = quitar_vig(casino.get("over"), casino.get("under"))[0]
        base = float(casino["linea"])
        if base.is_integer():
            base += 0.5
        mu = media_implicita(p_justa_over, sigma, base, dist)
        return probabilidades(mu, sigma, linea_ef, dist)[0]
    except (ValueError, TypeError, KeyError, ZeroDivisionError):
        return None


def _anotar_draftea_valor(acum, c, equipo, mercado, u, linea_ef, casino, proy_j, p_modelo, p_mercado, k):
    """Guarda (el mejor por jugador y mercado) el umbral de Draftea cuyo pago supera el pago justo calculado
    con la probabilidad de los casinos, aunque el modelo no vea edge."""
    precio = float(u["precio"])
    ev_mercado = p_mercado * precio - 1.0
    if ev_mercado <= P.DRAFTEA_VALOR_MIN_EV or precio < P.DRAFTEA_VALOR_PAGO_MIN:
        return
    p_final = p_mercado + k * (p_modelo - p_mercado)
    fila = {"jugador": c["nombre"], "equipo": equipo, "mercado": mercado,
            "mercado_nombre": P.MERCADOS[mercado]["nombre"], "umbral": u["linea"], "precio": precio,
            "p_modelo": p_modelo, "p_mercado": p_mercado, "p_final": p_final,
            "pago_justo": 1.0 / p_mercado, "ev_mercado": ev_mercado, "ev_final": p_final * precio - 1.0,
            "linea_casino": casino["linea"], "proyeccion": proy_j["media"], "minutos_proy": proy_j["minutos_proy"]}
    clave = (c["clave"], mercado)
    if clave not in acum or ev_mercado > acum[clave]["ev_mercado"]:
        acum[clave] = fila


def _extras_sombra(df_jugador, dfs_out, mercado, proy, inicio_temporada, def_factor, pace_factor, f_pos):
    """Campos de `lineas` en modo sombra: efecto de las bajas y factores del modelo. None si ambos
    interruptores están apagados (la línea queda exactamente como antes)."""
    extras = {}
    if P.EFECTO_BAJAS_SOMBRA:
        extras.update(_bajas_sombra(df_jugador, dfs_out, mercado, proy, inicio_temporada))
    if P.FACTORES_SOMBRA:
        extras.update({"f_def": round(1.0 + P.DEF_SENSIBILIDAD.get(mercado, 0.0) * (def_factor - 1.0), 4),
                       "f_pace": round(pace_factor, 4),
                       "f_pos": None if f_pos is None else round(f_pos, 4)})
    return extras or None


def _supuestos_minutos(p):
    """Supuestos de minutos compartidos de los que depende una jugada: dos compañeros con el mismo
    supuesto (blowout, redistribución por bajas) ganan o pierden juntos."""
    supuestos = set()
    for f in p.get("flags") or []:
        if f.startswith("Riesgo de blowout"):
            supuestos.add("blowout")
    if (p.get("minutos_extra") or 0) >= 1 or any("min por bajas" in f for f in p.get("flags") or []):
        supuestos.add("bajas")
    return supuestos


def armar_parlay(picks, orden="calidad", excluir_supuestos_minutos=False):
    """
    Parlay conservador: máx. MAX_PIERNAS_PARLAY piernas, una por jugador y un máximo por equipo
    (las piernas del mismo equipo suelen estar correlacionadas). La probabilidad conjunta
    asume independencia, así que es una estimación optimista.
    orden: campo por el que se eligen las piernas (de mayor a menor).
    excluir_supuestos_minutos: no mezcla dos jugadas del mismo equipo que dependan del mismo supuesto de minutos.
    """
    elegidos, jugadores, por_equipo, usados = [], set(), {}, set()
    def _valor(x):
        if orden == "p_estres" and x.get("p_estres_adverso") is not None:
            return x["p_estres_adverso"]       # OVER: estrés de menos minutos; UNDER: de más minutos
        return x.get(orden) or 0
    grupos = set()
    for p in sorted(picks, key=_valor, reverse=True):
        if p["jugador_norm"] in jugadores:
            continue
        grupo = (p.get("equipo"), p.get("direccion"), p.get("mercado"))
        if P.UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO and grupo in grupos:
            continue            # mismo equipo, dirección y mercado: cuenta como una sola apuesta
        if por_equipo.get(p["equipo"], 0) >= P.MAX_PIERNAS_POR_EQUIPO:
            continue
        claves = {(p["equipo"], s) for s in _supuestos_minutos(p)} if excluir_supuestos_minutos else set()
        if claves & usados:
            continue
        usados |= claves
        grupos.add(grupo)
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
        "minutos_extra": proy.get("minutos_extra"), "extra_puntos": proy.get("extra_puntos"),
        "flags": proy["flags"], "escalera": [],
    }


CAMPOS_ESTRES = ("min_estres", "p_estres", "p_calibrada", "motivos_filtro")
# campos que la prueba de estrés agrega a un pick cuando evalúa (escenario adverso, códigos del filtro, edge crudo)
CAMPOS_ESTRES_EXTRA = ("min_estres_menos", "p_estres_menos", "min_estres_adverso", "p_estres_adverso",
                       "codigos_filtro", "edge_crudo_pp")
# campos de medición/etiquetas que no existían antes de los bloques 1-5
CAMPOS_NUEVOS_PICK = CAMPOS_ESTRES_EXTRA + (
    "minutos_extra_sombra", "extra_puntos_sombra", "prob_paliza", "ajuste_escenario_min", "spread_vegas", "total_vegas",
    "etiqueta_colchon", "colchon_sigmas", "f_b2b", "f_hot_streak", "f_blowout", "f_min_bajas", "dvp_pos",
    "dvp_permite_pct", "zona_2p_pct", "zona_3p_pct", "rival_ritmo", "rival_ritmo_rank", "rival_3p_perm",
    "rival_3p_rank", "rival_reb_perm", "rival_reb_rank", "defensor_especifico", "razon_pick",
    "rival_ast_perm_rank", "rival_ft_perm_rank", "rival_3pa_perm_rank", "rival_oreb_perm_rank", "rival_tov_prop_rank",
    "score_radar")


def _ajusta_bajas():
    """AJUSTAR_MINUTOS_POR_BAJAS vigente: con USAR_CALIBRACION se ignora, porque los minutos extra
    ya salen de calibracion.py (sumar los dos contaría las bajas dos veces)."""
    return bool(P.AJUSTAR_MINUTOS_POR_BAJAS) and not P.USAR_CALIBRACION


def _minutos_extra(minutos_extra_de, clave, mercado, n_out):
    """Minutos extra que se le pasan a proyectar_jugador."""
    if P.USAR_CALIBRACION:
        return minutos_extra_calibrado(mercado, n_out)
    return minutos_extra_de.get(clave, 0.0)


def _estres_de(cand, mercado, linea, proy_j, sigma_ya_escalada=None):
    """Prueba de estrés de minutos (calibracion.py) para un pick de jugador. Solo informa: no cambia
    qué picks salen. cand trae probabilidades del LADO elegido; calibracion usa las de OVER.
    Devuelve CAMPOS_ESTRES en None si falta minutos_proy o la probabilidad justa del mercado
    (líneas de Draftea sin cuota no tienen mercado contra quién comparar)."""
    vacio = dict.fromkeys(CAMPOS_ESTRES)
    min_proy = proy_j.get("minutos_proy")
    if not min_proy or min_proy <= 0 or cand.get("prob_justa") is None:
        return vacio
    if sigma_ya_escalada is None:
        sigma_ya_escalada = P.USAR_CALIBRACION   # con la calibración, la sigma del motor ya trae ESCALA_SIGMA
    es_over = cand["direccion"] == "OVER"
    p_modelo_over = cand["prob_modelo"] if es_over else 1.0 - cand["prob_modelo"]
    p_justa_over = cand["prob_justa"] if es_over else 1.0 - cand["prob_justa"]
    # edge del motor contra la probabilidad justa (en Draftea con cuota, el ancla): misma definición en ambas fuentes
    edge_pp = (cand["prob_final"] - cand["prob_justa"]) * 100.0
    r = evaluar_estres(mercado, cand["direccion"], linea, proy_j["media"], proy_j["sigma"], min_proy,
                       p_modelo_over, p_justa_over, edge_motor_pp=edge_pp, sigma_ya_escalada=sigma_ya_escalada,
                       extra_puntos=proy_j.get("extra_puntos_sombra") or 0.0)
    salida = {"min_estres": r["min_estres"], "p_estres": r["p_estres"],
              "p_calibrada": r["p_final"], "motivos_filtro": r["motivos"]}
    if P.ESTRES_BIDIRECCIONAL:
        salida.update({"min_estres_menos": r["min_estres_menos"], "p_estres_menos": r["p_estres_menos"],
                       "min_estres_adverso": r["min_estres_adverso"], "p_estres_adverso": r["p_estres_adverso"]})
    salida.update({"codigos_filtro": r["codigos"], "edge_crudo_pp": r["edge_crudo_pp"]})
    return salida


def _p_orden(p):
    """Probabilidad con la que se ordena un pick: la del escenario adverso (OVER: menos minutos; UNDER: más)."""
    return p["p_estres_adverso"] if p.get("p_estres_adverso") is not None else p["p_estres"]


def _filtrar_por_estres(picks):
    """Separa (aprobados, descartados). Un pick sin p_estres (sin probabilidad justa del mercado) no se
    puede validar y se descarta. Los descartados llevan motivos_descarte."""
    aprobados, descartados = [], []
    for p in picks:
        motivos = (list(p["motivos_filtro"]) if p.get("p_estres") is not None
                   else ["sin probabilidad justa del mercado: no se puede validar"])
        if motivos:
            codigos = list(p.get("codigos_filtro") or []) if p.get("p_estres") is not None else ["sin_prob_justa"]
            descartados.append({**p, "motivos_descarte": motivos, "codigos_descarte": codigos})
        else:
            aprobados.append(p)
    return aprobados, descartados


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
        "lesiones": [], "picks": [], "descartados": [], "picks_partido": [], "lineas": [], "draftea_partido_capturado": False,
        "parlays": {}, "avisos": [], "alternativas": [],
        "jugadores_analizados": 0, "reporte_lesiones_actualizado": None,
        "tipo_juego": "regular", "impacto_equipo": {}, "impacto_viaje": {}, "factores_activos": [],
    }

    if P.USAR_CALIBRACION and P.AJUSTAR_MINUTOS_POR_BAJAS:
        res["avisos"].append("USAR_CALIBRACION está activo: AJUSTAR_MINUTOS_POR_BAJAS se ignora "
                             "(los minutos extra salen de calibracion.py).")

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
    if P.MARCADOR_VARIANTE != "actual":
        # variante del marcador (ratings reconstruidos con partidos anteriores a hoy); si falla, sigue el método de siempre
        nuevas, aviso_marcador = marcador_v2.metricas_para_juego(juego, fecha, season)
        if nuevas:
            metricas.update(nuevas)
        if aviso_marcador:
            res["avisos"].append(aviso_marcador)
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

    ajustes_marcador = None
    if not P.USAR_LESIONES_EQUIPO:
        try:
            n_bajas = {alias_de[tid]: sum(1 for _ in lesionados_del_roster(roster_t, reporte))
                       for tid, roster_t in rosters.items()}
            if P.REGISTRAR_PARTIDOS:
                res["n_bajas"] = n_bajas      # para la tabla `partidos` (bajas por equipo)
            if P.MARCADOR_CON_BAJAS and rosters:
                ajustes_marcador = {}
                for tid, roster_t in rosters.items():
                    pos_de = {normalizar_nombre(j["nombre"]): j.get("posicion", "") for j in roster_t}
                    items = []
                    for nombre, est in lesionados_del_roster(roster_t, reporte):
                        pid_j = get_player_id(nombre)
                        if pid_j:
                            items.append((nombre, est, _gl(pid_j), pos_de.get(normalizar_nombre(nombre), "")))
                    ajustes_marcador[tid] = bajas_marcador.ajuste_equipo(items, fecha)
            elif any(n > 0 for n in n_bajas.values()):
                detalle_bajas = ", ".join(f"{a}: {n}" for a, n in n_bajas.items() if n > 0)
                res["avisos"].append(
                    f"Marcador, total y spread SIN ajuste por bajas ({detalle_bajas}). "
                    "No son comparables con líneas de casino, que sí las incorporan.")
        except Exception as e:
            ajustes_marcador = None          # nunca un ajuste a medias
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

    proy_base = proyectar_marcador(
        pace_h, pace_a, off_h, off_a, def_h, def_a,
        linea_total_vegas=lineas_partido.get("total"),
        spread_vegas=lineas_partido.get("spread_local"),
        perdida_local=perdidas[juego["homeId"]] + perdidas_viaje[juego["homeId"]],
        perdida_visitante=perdidas[juego["awayId"]] + perdidas_viaje[juego["awayId"]],
        pace_mult=ctx_t["ritmo_mult"],
    )
    proy = proy_base
    if ajustes_marcador and len(ajustes_marcador) == 2:
        aj_h, aj_a = ajustes_marcador[juego["homeId"]], ajustes_marcador[juego["awayId"]]
        proy = reajustar_proyeccion(proy_base, perdida_local=aj_h["perdida_propia"],
                                    perdida_visitante=aj_a["perdida_propia"],
                                    bono_local=aj_a["bono_rival"], bono_visitante=aj_h["bono_rival"])
        proy["ajuste_bajas"] = {home: aj_h, away: aj_a}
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
    if P.PERFIL_EQUIPOS_EN_PANTALLA:
        try:
            perfiles = {alias: perfil_equipo(tid, season)
                        for alias, tid in ((home, juego["homeId"]), (away, juego["awayId"]))}
            res["perfil_equipos"] = {a: p for a, p in perfiles.items() if p}
        except Exception as e:
            res["avisos"].append(f"No se pudo armar el perfil de equipos ({e}): se omite.")

    # 3. JUGADORES --------------------------------------------------------------
    # los props siguen usando el marcador SIN ajuste por bajas (el ajuste es solo para marcador/total/spread)
    margen_ref = (-proy_base["spread_local"] if proy_base["spread_local"] is not None else proy_base["margen_local"])
    # spread y total REALES de Vegas (None si no hay línea): para guardar y para los escenarios de minutos
    spread_vegas = proy_base["spread_local"]
    total_vegas = lineas_partido.get("total")
    spread_vegas_abs = abs(spread_vegas) if spread_vegas is not None else None
    equipos = [
        {"id": juego["homeId"], "alias": home, "rival": away, "rival_id": juego["awayId"], "es_local": True},
        {"id": juego["awayId"], "alias": away, "rival": home, "rival_id": juego["homeId"], "es_local": False},
    ]
    omitidos = 0
    valor_draftea = {}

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
        if P.USAR_DEFENSA_POSICION or P.DVP_SOMBRA:
            try:
                dvp = get_defensa_posicion(eq["rival_id"], season)
            except Exception as e:
                res["avisos"].append(f"Defensa por posición de {eq['rival']} no disponible ({e}): se omite.")
        if dvp and (res.get("perfil_equipos") or {}).get(eq["rival"]):
            res["perfil_equipos"][eq["rival"]]["dvp_pos"] = defensa_posicion.resumen_posiciones(dvp)
        ctx_rival = etiquetas.contexto_rival(res, eq, dvp)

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
        # Modo sombra: game logs de los compañeros OUT para medir cómo rinde cada jugador sin ellos
        dfs_out, inicio_temporada = [], pd.Timestamp(int(season[:4]), 9, 1)
        if P.EFECTO_BAJAS_SOMBRA:
            for nombre, estatus in lesionados:
                if estatus == "OUT":
                    pid_out = get_player_id(nombre)
                    if pid_out:
                        dfs_out.append(_gl(pid_out))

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
        if _ajusta_bajas() and minutos_liberados > 0:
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
                            juegos_fuera=juegos_fuera_de.get(c["clave"], 0), spread_vegas=spread_vegas_abs)
                f_pos_sombra = None
                if dvp:
                    pf, _ = defensa_posicion.factor_posicion(dvp, c["pos"], P.MERCADOS[mercado]["cols"], mercado)
                    f_pos_sombra = pf
                    if P.USAR_DEFENSA_POSICION:      # con DVP_SOMBRA solo se calcula y se guarda, no se aplica
                        base["pos_factor"] = pf
                        if abs(pf - 1.0) >= 0.005 and "defensa_posicion" not in res["factores_activos"]:
                            res["factores_activos"].append("defensa_posicion")

                casino = c["casino"].get(mercado)
                if casino:
                    proy_j = proyectar_jugador(
                        **base,
                        extra_puntos=(0.0 if _ajusta_bajas()
                                      else (extra if P.APLICAR_USO_A_CASINO else 0.0)),
                        minutos_extra=_minutos_extra(minutos_extra_de, c["clave"], mercado, n_out))
                    if proy_j:
                        proy_j["spread_vegas"], proy_j["total_vegas"] = spread_vegas, total_vegas
                        _sombra_extras(proy_j, mercado, n_out, extra)
                        p_mezcla = _p_over_mezcla(proy_j, mercado, casino["linea"])
                        if P.EDGE_SOBRE_P_FINAL:     # edge y filtro sobre la probabilidad encogida, no sobre el 50/50
                            cand = evaluar_linea(proy_j["media"], proy_j["sigma"], casino["linea"], dist,
                                                 casino.get("over"), casino.get("under"),
                                                 peso_modelo=peso_modelo_calibrado(mercado), edge_min=P.EDGE_MIN_FINAL,
                                                 p_over_modelo=p_mezcla)
                        else:
                            cand = evaluar_linea(proy_j["media"], proy_j["sigma"], casino["linea"], dist,
                                                 casino.get("over"), casino.get("under"), p_over_modelo=p_mezcla)
                        pick_casino = None
                        if cand:
                            pick = _armar_pick(juego, eq["alias"], c["nombre"], c["clave"], c["pid"],
                                               mercado, "Oficial", casino["linea"], cand, proy_j)
                            if cand["prob_justa"] is not None:
                                # multiplicador mínimo que debería pagar Draftea en cada umbral cercano
                                p_justa_over = (cand["prob_justa"] if cand["direccion"] == "OVER"
                                                else 1.0 - cand["prob_justa"])
                                alineada = ({"peso_modelo": peso_modelo_calibrado(mercado), "con_equilibrio": True}
                                            if P.ESCALERA_ALINEADA else {})
                                pick["escalera"] = escalera_multiplicadores(
                                    proy_j["media"], proy_j["sigma"], casino["linea"], dist,
                                    p_justa_over, lado=cand["direccion"], **alineada)
                            pick["ajuste_bajas"] = bool(_ajusta_bajas())
                            pick["companeros_out"] = n_out
                            pick.update(_estres_de(cand, mercado, casino["linea"], proy_j))
                            pick.update(_datos_medicion(proy_j))
                            if P.GUARDAR_ETIQUETAS_RIVAL:
                                pick.update(etiquetas.etiquetar(pick, proy_j, mercado, c["pos"], ctx_rival,
                                                                spread_vegas, total_vegas))
                            # DESCARTA UNDER en mercados solo OVER (robos y bloqueos)
                            mercado_nombre = P.MERCADOS.get(mercado, {}).get("nombre", "")
                            if not (mercado_nombre in P.MERCADOS_SOLO_OVER and pick["direccion"] == "UNDER"):
                                res["picks"].append(pick)
                                pick_casino = pick
                        res["lineas"].append(_armar_linea(juego, eq["alias"], c["nombre"], c["pid"], mercado,
                                                          casino, proy_j, dist, n_out, pick_casino, tipo,
                                                          minutos_liberados, tiros_liberados,
                                                          extras=_extras_sombra(
                                                              c["df"], dfs_out, mercado, proy_j, inicio_temporada,
                                                              def_factor, pace_factor, f_pos_sombra)))
                        if P.RADAR_CONTEXTO:
                            p_mod_over = _p_over_mezcla(proy_j, mercado, casino["linea"])
                            if p_mod_over is None:
                                p_o, p_u, _ = probabilidades(proy_j["media"], proy_j["sigma"], casino["linea"], dist)
                                p_mod_over = p_o / (p_o + p_u) if (p_o + p_u) > 0 else None
                            try:
                                p_just_over = quitar_vig(casino.get("over"), casino.get("under"))[0]
                            except (ValueError, TypeError):
                                p_just_over = None
                            cand_radar = radar.evaluar(
                                juego, eq["alias"], c, mercado, casino, proy_j, p_mod_over, p_just_over, ctx_rival,
                                spread_vegas, total_vegas,
                                lambda cd: _estres_de(cd, mercado, casino["linea"], proy_j))
                            if cand_radar:
                                res.setdefault("radar_candidatos", []).append(cand_radar)
                        if P.JUGADAS_SEGURAS:
                            segura = _jugada_segura(c["nombre"], eq["alias"], mercado, casino, proy_j, dist)
                            if segura:
                                res.setdefault("seguras", []).append(segura)

                umbrales = normalizar_umbrales(c["draftea"].get(mercado))
                if umbrales:
                    proy_j = proyectar_jugador(**base, extra_puntos=0.0 if _ajusta_bajas() else extra,
                                               minutos_extra=_minutos_extra(minutos_extra_de, c["clave"], mercado, n_out))
                    if proy_j:
                        proy_j["spread_vegas"], proy_j["total_vegas"] = spread_vegas, total_vegas
                        _sombra_extras(proy_j, mercado, n_out, extra)
                        mejor = None   # entre varios umbrales del mismo mercado se queda el de mayor EV
                        for u in umbrales:
                            if u["precio"]:
                                # Draftea paga si es MAYOR O IGUAL: "N+" entero equivale a "mayor que N-0.5"
                                linea_ef = u["linea"] - 0.5 if float(u["linea"]).is_integer() else u["linea"]
                                p_mez = _p_over_mezcla(proy_j, mercado, linea_ef)
                                p_over = (p_mez if p_mez is not None
                                          else probabilidades(proy_j["media"], proy_j["sigma"], linea_ef, dist)[0])
                                p_mer = (_p_mercado_over(casino, proy_j["sigma"], linea_ef, dist)
                                         if casino and (P.EDGE_SOBRE_P_FINAL or P.DRAFTEA_VS_MERCADO) else None)
                                if P.EDGE_SOBRE_P_FINAL:
                                    cand = evaluar_umbral(p_over, u["precio"], p_mercado=p_mer,
                                                          peso_modelo=peso_modelo_calibrado(mercado),
                                                          edge_min=P.EDGE_MIN_FINAL)
                                else:
                                    cand = evaluar_umbral(p_over, u["precio"])
                                if P.DRAFTEA_VS_MERCADO and p_mer:
                                    _anotar_draftea_valor(valor_draftea, c, eq["alias"], mercado, u, linea_ef, casino,
                                                          proy_j, p_over, p_mer, peso_modelo_calibrado(mercado))
                            else:
                                linea_ef = u["linea"]
                                cand = evaluar_linea(proy_j["media"], proy_j["sigma"], linea_ef, dist)
                            if cand and (mejor is None or cand["calidad"] > mejor[0]["calidad"]):
                                mejor = (cand, linea_ef)
                        if mejor:
                            pick = _armar_pick(
                                juego, eq["alias"], c["nombre"], c["clave"], c["pid"],
                                mercado, "Draftea", mejor[1], mejor[0], proy_j)
                            pick["ajuste_bajas"] = bool(_ajusta_bajas())
                            pick["companeros_out"] = n_out
                            pick.update(_estres_de(mejor[0], mercado, mejor[1], proy_j))
                            pick.update(_datos_medicion(proy_j))
                            if P.GUARDAR_ETIQUETAS_RIVAL:
                                pick.update(etiquetas.etiquetar(pick, proy_j, mercado, c["pos"], ctx_rival,
                                                                spread_vegas, total_vegas))
                            # DESCARTA UNDER en mercados solo OVER (robos y bloqueos)
                            mercado_nombre = P.MERCADOS.get(mercado, {}).get("nombre", "")
                            if not (mercado_nombre in P.MERCADOS_SOLO_OVER and pick["direccion"] == "UNDER"):
                                res["picks"].append(pick)

    if valor_draftea:
        res["draftea_valor"] = sorted(valor_draftea.values(), key=lambda f: -f["ev_mercado"])
    if P.EDGE_SOBRE_P_FINAL or P.DRAFTEA_VS_MERCADO or P.ESCALERA_ALINEADA:
        estado, aviso_k = estado_k()
        if aviso_k:
            res["avisos"].append(aviso_k)
    if res.get("seguras"):
        res["seguras"].sort(key=lambda s: -s["colchon_sigmas"])
    if omitidos:
        res["avisos"].append(f"{omitidos} jugadores omitidos por no encontrarse su ID o su historial.")
    if res["lesiones"] and lineas_casinos:
        res["avisos"].append(
            "Los casinos ya suelen incorporar lesiones conocidas: el volumen liberado "
            "solo se aplica a las líneas de Draftea.")

    # 4. FILTRO, ORDEN Y PARLAYS ----------------------------------------------------
    if P.FILTRAR_POR_ESTRES:
        res["picks"], res["descartados"] = _filtrar_por_estres(res["picks"])
        res["picks"].sort(key=lambda p: (p["fuente"], -_p_orden(p)))
        res["descartados"].sort(key=lambda p: (p["fuente"], -(_p_orden(p) if p.get("p_estres") is not None else 0)))
    else:
        res["picks"].sort(key=lambda p: (p["fuente"], -(p.get("calidad") or 0)))
    # una sola apuesta por jugador / por equipo+dirección+mercado; el resto queda como alternativas visibles
    res["picks"], res["alternativas"] = apuestas.consolidar(res["picks"])
    res["radar"] = radar.armar(res.pop("radar_candidatos", []), res["picks"]) if P.RADAR_CONTEXTO else []
    for fuente in ("Draftea", "Oficial"):
        parlay = armar_parlay([p for p in res["picks"] if p["fuente"] == fuente],
                              orden="p_estres" if P.FILTRAR_POR_ESTRES else "calidad",
                              excluir_supuestos_minutos=P.FILTRAR_POR_ESTRES)
        if parlay:
            res["parlays"][fuente] = parlay

    return res