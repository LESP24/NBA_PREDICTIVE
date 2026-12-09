"""OPORTUNIDADES POR CONTEXTO DE JUGADOR (todo se calcula solo con nba_api; el JSON/CSV es una corrección opcional).

Busca overs (y unders, si Draftea ofrece el lado "menos") de TITULARES cuyo rol sube por las bajas del equipo: minutos altos y
estables, usage al alza sin los ausentes, forma reciente sobre la línea y rival débil contra su posición. NO son picks: se muestran
aparte, se guardan en la tabla `oportunidades_contexto` (incluidas las que pasaron los filtros duros y no se marcaron, para validar
sin sesgo de selección) y se validan con `validar()` / `python main_engine.py calificar`.

Un paso, una función (se prueban por separado):
  1 datos        obtener_datos()  <- calcular_b2b, calcular_titular, calcular_usage, faltas_por36, rango_minutos, ultimos10
  2 filtros      filtrar()
  3 proyección   proyectar()  (ritmo_min, mult_usage, mult_rival)
  3b criterio    criterio_over(), criterio_under(), verificar_lado_menos()
  4 salida       texto()
  5 registro     registrar()
  6 calificación calificar() <- rellenar_resultados(), guardar_resultados_partidos(); informe: texto_validacion(validar())

Calculado solo: min_proy (del motor), rango_min y ultimos10 (game log + calendario del equipo, 0 si no jugó), b2b (calendario),
titular (posición de inicio en los box scores recientes), usage_base y usage sin ausentes (game log con y sin cada ausente de hoy).
Correcciones opcionales (contexto_jugadores.json/.csv, con la fecha de hoy; prioridad sobre lo calculado): titular, usage_base,
usage_sin_ausentes, posicion, min_proy, b2b, defensor_rival (este último solo se guarda).

Usage por 36 min = 36 * (FGA + 0.44*FTA + TOV) / min. cambio_usage = usage sin el ausente - usage con él, solo con >= 8 juegos en
cada grupo, encogido con n/(n+10) (n = el menor de los dos grupos); si no se llega, el cambio es 0.

AJUSTE POR RIVAL: `mult_rival()` es un SUSTITUTO de cruce_debilidades.ajustar() (ese archivo no está en el proyecto y no lo creé
para no pisar el tuyo): beta * "permite vs la liga" con tope de +-8%.
"""
import csv
import json
import math
import os
import time
from datetime import date, timedelta

import numpy as np
import pandas as pd

import calibracion as C
import parametros as P
import pick_log
from defensa_posicion import posicion_primaria, resumen_posiciones
from utils import normalizar_nombre

MERCADO_COLUMNA = {"player_points": "PTS", "player_rebounds": "REB", "player_assists": "AST"}
MERCADO_TEXTO = {"player_points": "puntos", "player_rebounds": "rebotes", "player_assists": "asistencias"}


# ================================================================================ entradas opcionales (corrección manual)
def _bool(v):
    if isinstance(v, bool) or v is None:
        return v
    return str(v).strip().lower() in ("1", "true", "si", "sí", "s", "yes", "y", "x")


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def cargar_contexto(ruta=None, fecha=None):
    """({nombre_normalizado: {campos}}, avisos). OPCIONAL: sin archivo devuelve ({}, []) y todo se calcula. JSON ({"fecha",
    "jugadores": {...}}) o CSV. Si el archivo es de otra fecha se ignora ENTERO (no debe corregir un día con datos de otro)."""
    ruta = ruta or P.OPORT_ARCHIVO
    if not os.path.exists(ruta):
        return {}, []
    try:
        if ruta.lower().endswith(".csv"):
            with open(ruta, encoding="utf-8-sig", newline="") as f:
                filas = list(csv.DictReader(f))
            fecha_archivo = next((r.get("fecha") for r in filas if r.get("fecha")), None)
            jugadores = {r["jugador"]: r for r in filas if r.get("jugador")}
        else:
            with open(ruta, encoding="utf-8") as f:
                datos = json.load(f)
            fecha_archivo, jugadores = datos.get("fecha"), datos.get("jugadores") or {}
    except (OSError, ValueError, KeyError, AttributeError) as e:
        return {}, [f"No se pudo leer {ruta} ({type(e).__name__}): se ignoran las correcciones manuales."]
    if fecha and fecha_archivo and str(fecha_archivo) != str(fecha):
        return {}, [f"{ruta} es del {fecha_archivo}, no del {fecha}: se ignoran las correcciones manuales."]
    salida = {}
    for nombre, d in jugadores.items():
        if nombre.startswith("_") or not isinstance(d, dict):
            continue
        salida[normalizar_nombre(nombre)] = {
            "titular": _bool(d.get("titular")), "usage_base": _num(d.get("usage_base")),
            "usage_sin_ausentes": _num(d.get("usage_sin_ausentes")), "posicion": (d.get("posicion") or None),
            "min_proy": _num(d.get("min_proy")), "b2b": _bool(d.get("b2b")), "defensor_rival": (d.get("defensor_rival") or None)}
    return salida, []


# ================================================================================ acceso a nba_api (con la caché del proyecto)
class FetchReal:
    """Todo lo que el módulo lee de nba_api. Importa tarde para no exigir nba_api al importar el módulo."""

    def gamelog(self, pid, fecha, season):
        from fetch_data import get_gamelog_extendido
        return get_gamelog_extendido(pid, fecha, season)

    def juegos_equipo(self, team_id, fecha, season, n=10):
        from fetch_data import get_juegos_recientes_equipo
        return get_juegos_recientes_equipo(team_id, fecha, season, max_juegos=n)

    def roster(self, team_id, season):
        from fetch_data import get_team_roster
        return get_team_roster(team_id, season)

    def dvp(self, rival_id, season):
        from fetch_data import get_defensa_posicion
        return get_defensa_posicion(rival_id, season)

    def player_id(self, nombre):
        from fetch_data import get_player_id
        return get_player_id(nombre)

    def titulares(self, game_id):
        """Conjunto de player_id que iniciaron ese partido (posición de inicio en el box score), con caché permanente (un partido
        terminado no cambia). None si no se pudo leer. Intenta BoxScoreTraditionalV3 y luego V2; los nombres de columna salen de lo
        que conozco de nba_api y NO pude verificarlos sin red: si no se reconocen, devuelve None y el jugador se omite con aviso."""
        cache_dir = os.getenv("CACHE_DIR", ".cache")
        ruta = os.path.join(cache_dir, f"titulares_{game_id}.json")
        if os.path.exists(ruta):
            try:
                with open(ruta, encoding="utf-8") as f:
                    return set(json.load(f))
            except (OSError, ValueError):
                pass
        ids = None
        for version in ("v3", "v2"):
            try:
                if version == "v3":
                    from nba_api.stats.endpoints import boxscoretraditionalv3
                    df = boxscoretraditionalv3.BoxScoreTraditionalV3(game_id=game_id, timeout=30).get_data_frames()[0]
                else:
                    from nba_api.stats.endpoints import boxscoretraditionalv2
                    df = boxscoretraditionalv2.BoxScoreTraditionalV2(game_id=game_id, timeout=30).get_data_frames()[0]
                time.sleep(0.6)
                ids = inicios_desde_df(df)
            except Exception:       # noqa: BLE001 - se prueba la siguiente versión del endpoint
                continue
            if ids:
                break
        if not ids:
            return None
        os.makedirs(cache_dir, exist_ok=True)
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(sorted(ids), f)
        return ids

    def resultados_dia(self, fecha, season):
        """Marcador, pérdidas y tiros libres intentados de cada partido de ese día (una sola llamada: LeagueGameLog por equipo)."""
        from nba_api.stats.endpoints import leaguegamelog
        d = pd.Timestamp(fecha).strftime("%m/%d/%Y")
        df = leaguegamelog.LeagueGameLog(season=season, season_type_all_star="Regular Season", player_or_team_abbreviation="T",
                                         date_from_nullable=d, date_to_nullable=d, timeout=60).get_data_frames()[0]
        return parsear_resultados_dia(df, fecha)


def inicios_desde_df(df):
    """Box score por jugador (V3: personId + position; V2: PLAYER_ID + START_POSITION) -> {player_id de quienes iniciaron}. Los
    titulares traen posición de inicio; la banca la trae vacía. Devuelve set() si las columnas no se reconocen."""
    if df is None or len(df) == 0:
        return set()
    col_id = next((c for c in ("personId", "PLAYER_ID") if c in df.columns), None)
    col_pos = next((c for c in ("position", "startPosition", "START_POSITION") if c in df.columns), None)
    if not col_id or not col_pos:
        return set()
    return {int(r[col_id]) for _, r in df.iterrows() if str(r[col_pos]).strip() not in ("", "None", "nan", "NaN")}


def parsear_resultados_dia(df, fecha):
    """LeagueGameLog (una fila por equipo y partido) -> [{fecha, away, home, pts_local, pts_visitante, tov_*, fta_*}]."""
    if df is None or len(df) == 0:
        return []
    out = []
    for gid, g in df.groupby("GAME_ID"):
        if len(g) != 2:
            continue
        local = g[g["MATCHUP"].str.contains("vs.", regex=False)]
        visita = g[g["MATCHUP"].str.contains("@", regex=False)]
        if len(local) != 1 or len(visita) != 1:
            continue
        l, v = local.iloc[0], visita.iloc[0]
        out.append({"fecha": str(pd.Timestamp(fecha).date()), "home": l["TEAM_ABBREVIATION"], "away": v["TEAM_ABBREVIATION"],
                    "pts_local": float(l["PTS"]), "pts_visitante": float(v["PTS"]),
                    "tov_local": float(l["TOV"]), "tov_visitante": float(v["TOV"]),
                    "fta_local": float(l["FTA"]), "fta_visitante": float(v["FTA"])})
    return out


# ================================================================================ PASO 1: DATOS
def _col_game_id(df):
    return next((c for c in ("Game_ID", "GAME_ID") if c in df.columns), None)


def ultimos10(gl, juegos_equipo):
    """Últimos 10 juegos DEL EQUIPO (recientes primero) con las estadísticas del jugador; 0 en los que no jugó.
    [{fecha, jugo, min, game_id, PTS, REB, AST, FGA, FTA, TOV, PF}]"""
    por_fecha = {}
    if gl is not None and len(gl):
        for _, r in gl.iterrows():
            por_fecha[pd.Timestamp(r["GAME_DATE"]).normalize()] = r
    col_id = _col_game_id(gl) if gl is not None and len(gl) else None
    filas = []
    for j in juegos_equipo[:10]:
        f = pd.Timestamp(j["fecha"]).normalize()
        r = por_fecha.get(f)
        minutos = float(r["MIN"]) if r is not None and pd.notna(r["MIN"]) else 0.0
        jugo = r is not None and minutos > 0

        def v(c):
            return float(r[c]) if jugo and c in r.index and pd.notna(r[c]) else 0.0
        filas.append({"fecha": f, "jugo": bool(jugo), "min": minutos if jugo else 0.0,
                      "game_id": (str(r[col_id]) if jugo and col_id else None),
                      **{c: v(c) for c in ("PTS", "REB", "AST", "FGA", "FTA", "TOV", "PF")}})
    return filas


def rango_minutos(u10):
    """(mínimo, máximo) de minutos de los juegos JUGADOS de los últimos 10 (las ausencias se cuentan aparte)."""
    jugados = [x["min"] for x in u10 if x["jugo"]]
    return (min(jugados), max(jugados)) if jugados else (0.0, 0.0)


def calcular_b2b(calendario, fecha):
    """True si el equipo jugó ayer (calendario de nba_api)."""
    ayer = pd.Timestamp(fecha).normalize() - pd.Timedelta(days=1)
    return any(pd.Timestamp(j["fecha"]).normalize() == ayer for j in calendario)


def calcular_titular(pid, u10, fetch):
    """(titular|None, inicios, juegos_con_dato): titular si inició en >= OPORT_TITULAR_MIN_INICIOS de los juegos jugados de los
    últimos 10, según los box scores. None si no se pudo leer (menos de la mitad de los juegos con dato)."""
    jugados = [x for x in u10 if x["jugo"]]
    inicios = []
    for x in jugados:
        try:
            ini = fetch.titulares(x["game_id"]) if x["game_id"] else None
        except Exception:       # noqa: BLE001
            ini = None
        if ini is not None:
            inicios.append(pid in ini)
    if not inicios or len(inicios) < max(1, len(jugados) // 2):
        return None, 0, len(inicios)
    return sum(inicios) / len(inicios) >= P.OPORT_TITULAR_MIN_INICIOS - 1e-9, sum(inicios), len(inicios)


def faltas_por36(u10):
    """Faltas por 36 minutos en los juegos jugados de los últimos 10 (None sin minutos)."""
    jugados = [x for x in u10 if x["jugo"]]
    minutos = sum(x["min"] for x in jugados)
    return 36.0 * sum(x["PF"] for x in jugados) / minutos if minutos > 0 else None


def usage36(df):
    """Usage por 36 min = 36 * (FGA + 0.44*FTA + TOV) / min."""
    minutos = float(df["MIN"].astype(float).sum())
    if minutos <= 0:
        return None
    return 36.0 * float((df["FGA"].astype(float) + 0.44 * df["FTA"].astype(float) + df["TOV"].astype(float)).sum()) / minutos


def _temporada_estricta(gl, season):
    jugados = gl[gl["MIN"].astype(float) > 0]
    try:
        return jugados[jugados["GAME_DATE"] >= pd.Timestamp(f"{int(season[:4])}-09-01")]
    except (ValueError, TypeError):
        return jugados


def calcular_usage(gl, gls_ausentes, season):
    """Usage base (por 36) y cambio de usage sin los ausentes de hoy. Para cada ausente: usage del jugador en los juegos SIN él menos
    CON él (temporada en curso), solo con >= OPORT_USAGE_MIN_JUEGOS en cada grupo, encogido con n/(n+10) (n = el menor grupo).
    Varios ausentes se combinan con OPORT_USAGE_COMBINAR. Sin muestra suficiente el cambio es 0.
    Devuelve {base, cambio, n, estimado, detalle:[{ausente, n_con, n_sin, delta, encogido}]}."""
    temp = _temporada_estricta(gl, season) if gl is not None and len(gl) else gl
    if temp is None or len(temp) == 0:
        return {"base": None, "cambio": 0.0, "n": 0, "estimado": False, "detalle": []}
    base = usage36(temp)
    fechas_jugador = pd.to_datetime(temp["GAME_DATE"]).dt.normalize()
    cambios, detalle = [], []
    for nombre, gl_a in (gls_ausentes or {}).items():
        if gl_a is None or len(gl_a) == 0:
            detalle.append({"ausente": nombre, "n_con": 0, "n_sin": 0, "delta": None, "encogido": None})
            continue
        jugo_a = set(pd.to_datetime(gl_a[gl_a["MIN"].astype(float) > 0]["GAME_DATE"]).dt.normalize())
        mask = fechas_jugador.isin(jugo_a)
        con, sin = temp[mask.values], temp[~mask.values]
        n_c, n_s = len(con), len(sin)
        if n_c < P.OPORT_USAGE_MIN_JUEGOS or n_s < P.OPORT_USAGE_MIN_JUEGOS:
            detalle.append({"ausente": nombre, "n_con": n_c, "n_sin": n_s, "delta": None, "encogido": None})
            continue
        delta = usage36(sin) - usage36(con)
        n = min(n_c, n_s)
        encogido = delta * n / (n + P.OPORT_USAGE_SHRINK_N)
        cambios.append((encogido, n))
        detalle.append({"ausente": nombre, "n_con": n_c, "n_sin": n_s, "delta": delta, "encogido": encogido})
    if not cambios:
        return {"base": base, "cambio": 0.0, "n": 0, "estimado": False, "detalle": detalle}
    if P.OPORT_USAGE_COMBINAR == "suma":
        cambio = sum(c for c, _ in cambios)
    else:
        cambio = max((c for c, _ in cambios), key=abs)
    return {"base": base, "cambio": float(cambio), "n": min(n for _, n in cambios), "estimado": True, "detalle": detalle}


def _filas_temporada(gl, season):
    """Partidos jugados de la temporada en curso (o todo lo disponible si hay menos de 8)."""
    jugados = gl[gl["MIN"].astype(float) > 0]
    try:
        actuales = jugados[jugados["GAME_DATE"] >= pd.Timestamp(f"{int(season[:4])}-09-01")]
        if len(actuales) >= 8:
            return actuales
    except (ValueError, TypeError):
        pass
    return jugados


def ritmo_min(gl, u10, columna, season):
    """Promedio por minuto de la temporada mezclado con el de los últimos 10 juegos JUGADOS; peso de la forma reciente n/(n+10).
    El promedio de temporada incluye esos 10 juegos salvo OPORT_TEMPORADA_INCLUYE_ULTIMOS10 = False.
    Devuelve (ritmo_mezclado, ritmo_temporada, ritmo_reciente, n)."""
    temp = _filas_temporada(gl, season)
    if not P.OPORT_TEMPORADA_INCLUYE_ULTIMOS10:
        ventana = {x["fecha"] for x in u10}
        temp = temp[~pd.to_datetime(temp["GAME_DATE"]).dt.normalize().isin(ventana)]
    minutos = float(temp["MIN"].astype(float).sum())
    ritmo_t = float(temp[columna].astype(float).sum()) / minutos if minutos > 0 else None
    jugados = [x for x in u10 if x["jugo"]]
    n = len(jugados)
    min_r = sum(x["min"] for x in jugados)
    ritmo_r = sum(x[columna] for x in jugados) / min_r if min_r > 0 else None
    if ritmo_t is None and ritmo_r is None:
        return None, None, None, n
    if ritmo_t is None:
        return ritmo_r, ritmo_t, ritmo_r, n
    if ritmo_r is None:
        return ritmo_t, ritmo_t, ritmo_r, n
    w = n / (n + float(P.OPORT_PESO_RECIENTE_N))
    return (1 - w) * ritmo_t + w * ritmo_r, ritmo_t, ritmo_r, n


def obtener_datos(linea_motor, equipo_id, ausentes, ctx, fetch, fecha, season):
    """Paso 1 para UN jugador. Devuelve (datos, None) o (None, motivo). Todo lo que no esté en la corrección manual se calcula con
    nba_api; si algo falla se devuelve el motivo y el jugador se omite (el resto sigue)."""
    pid, nombre = linea_motor["jugador_id"], linea_motor["jugador"]
    min_proy = ctx.get("min_proy") or linea_motor.get("minutos_proy")
    if min_proy is None:
        return None, "sin minutos proyectados"
    try:
        gl = fetch.gamelog(pid, fecha, season)
        cal = fetch.juegos_equipo(equipo_id, fecha, season, 10)
    except Exception as e:      # noqa: BLE001
        return None, f"sin datos de nba_api ({type(e).__name__})"
    if gl is None or len(gl) == 0:
        return None, "sin game log"
    if not cal or len(cal) < 10:
        return None, "sin calendario completo del equipo: no se pueden contar las ausencias"
    u10 = ultimos10(gl, cal)
    jugados = [x for x in u10 if x["jugo"]]
    # titular: corrección manual > box scores
    if ctx.get("titular") is not None:
        titular, inicios, n_ini = bool(ctx["titular"]), None, None
    else:
        titular, inicios, n_ini = calcular_titular(pid, u10, fetch)
    b2b = ctx["b2b"] if ctx.get("b2b") is not None else calcular_b2b(cal, fecha)
    # usage: corrección manual (base y sin ausentes) > calculado con y sin cada ausente de hoy
    gls_aus, avisos = {}, []
    for nombre_a in ausentes:
        try:
            pid_a = fetch.player_id(nombre_a)
            gls_aus[nombre_a] = fetch.gamelog(pid_a, fecha, season) if pid_a else None
        except Exception as e:      # noqa: BLE001
            gls_aus[nombre_a] = None
            avisos.append(f"{nombre}: sin game log de {nombre_a} ({type(e).__name__}); no cuenta para el usage.")
    uso = calcular_usage(gl, gls_aus, season)
    if ctx.get("usage_base") is not None:
        uso["base"] = ctx["usage_base"]
        if ctx.get("usage_sin_ausentes") is not None:
            uso.update(cambio=ctx["usage_sin_ausentes"] - ctx["usage_base"], estimado=True, n=None)
    return {"nombre": nombre, "pid": pid, "min_proy": float(min_proy), "gl": gl, "u10": u10, "jugados": jugados,
            "ausencias": sum(1 for x in u10 if not x["jugo"]), "rango_min": rango_minutos(u10), "titular": titular,
            "inicios": inicios, "n_inicios": n_ini, "b2b": bool(b2b), "uso": uso, "faltas36": faltas_por36(u10),
            "avisos": avisos}, None


# ================================================================================ PASO 2: FILTROS DUROS
def filtrar(datos, lado):
    """Motivo de descarte (str) o None si pasa. Overs: titular con 28+ min, < 4 ausencias en los últimos 10, sin back-to-back y
    rango de minutos estrecho. Unders: titular con 28+ min y < 4 ausencias (el cansancio no los descarta: es razón a favor; el
    mínimo de minutos tampoco). El cuestionable se trata antes, con dos escenarios."""
    if not datos["jugados"]:
        return "no jugó ninguno de los últimos 10"
    if datos["titular"] is None:
        return "no se pudo leer quién inició en los box scores recientes"
    if not (datos["titular"] and datos["min_proy"] >= P.OPORT_MIN_PROY):
        return f"no es titular con {P.OPORT_MIN_PROY:g}+ min proyectados (min_proy {datos['min_proy']:.0f})"
    if datos["ausencias"] >= P.OPORT_MAX_AUSENCIAS_10:
        return f"faltó a {datos['ausencias']} de los últimos 10"
    if lado == "over":
        if datos["b2b"]:
            return "back-to-back"
        if datos["rango_min"][0] < datos["min_proy"] - P.OPORT_RANGO_MIN_TOLERANCIA:
            return (f"rango de minutos amplio: mínimo {datos['rango_min'][0]:.0f} está "
                    f"{datos['min_proy'] - datos['rango_min'][0]:.0f} min por debajo de min_proy")
    return None


# ================================================================================ PASO 3: PROYECCIÓN
def mult_usage(usage_base, cambio):
    """(multiplicador, cambio efectivo). Sin base válida: (1.0, 0.0). proy_base * (1 + 0.5 * cambio / usage_base)."""
    lo, hi = P.OPORT_USAGE_VALIDO
    cambio = cambio or 0.0
    if usage_base is None or not (lo <= usage_base <= hi):
        return 1.0, 0.0
    return 1.0 + P.OPORT_USAGE_FACTOR * cambio / usage_base, cambio


def mult_rival(permite_pct, mercado=None, posicion=None):
    """SUSTITUTO de cruce_debilidades.ajustar(): beta * "permite vs la liga" (en %) de la posición, limitado a +-OPORT_TOPE_RIVAL.
    No toca minutos. Sin dato: 1.0."""
    if permite_pct is None:
        return 1.0
    t = P.OPORT_TOPE_RIVAL
    return 1.0 + max(-t, min(t, P.OPORT_BETA_RIVAL * permite_pct / 100.0))


def proyectar(datos, mercado, permite_pct):
    """Paso 3: ritmo_min -> proy_base -> ajuste por usage -> ajuste por rival (sin tocar minutos) -> proy_final con el k del mercado.
    Devuelve None si no hay ritmo."""
    columna = MERCADO_COLUMNA[mercado]
    ritmo, r_t, r_r, n = ritmo_min(datos["gl"], datos["u10"], columna, datos["_season"])
    if ritmo is None:
        return None
    proy_base = ritmo * datos["min_proy"]
    mu, cambio = mult_usage(datos["uso"]["base"], datos["uso"]["cambio"])
    mr = mult_rival(permite_pct, mercado, datos.get("posicion"))
    return {"proy_base": proy_base, "mult_usage": mu, "usage_cambio": cambio, "mult_rival": mr,
            "proy_ajustada": proy_base * mu * mr, "k": C.peso_modelo(mercado), "n10": n, "permite_pct": permite_pct}


def etiqueta_k(k):
    if k is None or k < P.OPORT_K_SIN_RESPALDO:
        return "sin respaldo del modelo"
    if k < P.OPORT_K_DEBIL:
        return f"respaldo débil del modelo (k={k:.2f})"
    if k < P.OPORT_K_MODERADO:
        return f"respaldo moderado del modelo (k={k:.2f})"
    return f"respaldo fuerte del modelo (k={k:.2f})"


def supera(valor, linea, fuente):
    """Draftea paga con "N+" (mayor o igual); el casino con línea .5 (estrictamente mayor)."""
    return valor >= linea if fuente == "draftea" else valor > linea


def resolver(lado, fuente, linea, real):
    if real is None:
        return None
    empate = "PUSH" if fuente != "draftea" and real == linea else "LOSS"
    if lado == "over":
        return "WIN" if supera(real, linea, fuente) else empate
    return "WIN" if real < linea else empate


# ================================================================================ PASO 3b: CRITERIO DE SALIDA
def pct_sobre(datos, columna, linea, fuente):
    jugados = datos["jugados"]
    n_sobre = sum(1 for x in jugados if supera(x[columna], linea, fuente))
    return n_sobre / len(jugados), n_sobre


def criterio_over(proy_ajustada, linea, pct):
    """Marcar solo si proy_ajustada - linea >= 15% de la línea y superó la línea en >= 60% de los juegos jugados de los últimos 10."""
    return ((proy_ajustada - linea) >= P.OPORT_COLCHON_MIN_REL * linea - 1e-9) and pct >= P.OPORT_PCT_SOBRE_MIN - 1e-9


def verificar_lado_menos(valor_draftea, linea):
    """Comprobación del lado "menos" en Draftea para ESE jugador, prop y línea: los datos de Draftea deben traer su precio (clave
    "menos" > 1) en la misma línea. Devuelve (ok, precio, motivo). Sin evidencia no se marca ningún under."""
    from lineas_draftea import normalizar_umbrales  # noqa: F401  (formato de los umbrales)
    items = valor_draftea if isinstance(valor_draftea, list) else ([valor_draftea] if isinstance(valor_draftea, dict) else [])
    for it in items:
        if isinstance(it, dict) and "linea" in it:
            try:
                if abs(float(it["linea"]) - linea) < 1e-9:
                    precio = _num(it.get("menos", it.get("precio_menos")))
                    if precio and precio > 1.0:
                        return True, precio, None
                    return False, None, "los datos de Draftea no traen el precio del lado 'menos' para esta línea"
            except (TypeError, ValueError):
                continue
    return False, None, "no se puede comprobar el lado 'menos' en Draftea"


def criterio_under(datos, linea, pct, spread, suplente_riesgo):
    """Under: se marca solo si cumple (b) y al menos una de (a) o (d). (a) riesgo de minutos: |spread| > 8, suplente de la misma
    posición con > 15 min proyectados, o faltas por 36 > 4.0 en los últimos 10. (b) superó la línea en < 40% de los últimos 10
    jugados. (d) el usage no sube lo suficiente (< +1.0 por 36; solo cuenta si se pudo estimar). (c), el defensor, ya no filtra.
    Devuelve (marcada, razones)."""
    razones = []
    if spread is not None and abs(spread) > P.OPORT_UNDER_SPREAD_ALTO:
        razones.append("a:spread")
    if suplente_riesgo:
        razones.append("a:suplente")
    f36 = datos.get("faltas36")
    if f36 is not None and f36 > P.OPORT_UNDER_FALTAS_36:
        razones.append("a:faltas")
    uso = datos["uso"]
    if uso["cambio"] < P.OPORT_UNDER_USAGE_MIN and (uso["estimado"] or not P.OPORT_UNDER_D_REQUIERE_DATO):
        razones.append("d:usage")
    b = pct < P.OPORT_UNDER_PCT_SOBRE_MAX - 1e-9
    marcada = b and any(r[0] in "ad" for r in razones)
    if not b:
        razones.insert(0, "sin (b)")
    return marcada, razones


# ================================================================================ ORQUESTACIÓN (une los pasos 1-3b)
def analizar(res, juego, fecha, season, fetch=None, contexto=None, reporte=None, draftea=None, avisos_extra=None):
    """Oportunidades de un partido. `res` es lo que devuelve engine.analizar_partido. No modifica `res`. Si nba_api falla o un
    jugador no tiene datos, ese jugador se omite con un aviso y se sigue con el resto."""
    fetch = fetch or FetchReal()
    avisos = list(avisos_extra or [])
    if contexto is None:
        contexto, av = cargar_contexto(fecha=fecha)
        avisos += av
    if reporte is None:
        try:
            from injury_report import cargar_reporte
            reporte = cargar_reporte()[0]
        except Exception:       # noqa: BLE001
            reporte = {}
            avisos.append("No se pudo leer el reporte de lesiones: no se pueden detectar cuestionables.")
    if draftea is None:
        try:
            from lineas_draftea import cargar_normalizado
            draftea = cargar_normalizado()
        except Exception:       # noqa: BLE001
            draftea = {}
    out = {"fecha": fecha, "overs": [], "unders": [], "filas": [], "descartados": [], "cuestionables": [], "avisos": avisos,
           "under_estado": None, "mercados": list(P.OPORT_MERCADOS), "omitidos": []}
    ids = {juego["homeAlias"]: juego["homeId"], juego["awayAlias"]: juego["awayId"]}
    rival = {juego["homeAlias"]: juego["awayAlias"], juego["awayAlias"]: juego["homeAlias"]}
    mercados = [m for m in P.OPORT_MERCADOS if m in MERCADO_COLUMNA]
    lineas = [l for l in (res.get("lineas") or []) if l["mercado"] in mercados]
    if not lineas:
        return out
    if not P.OPORT_UNDER_ACTIVO:
        out["under_estado"] = "modo under apagado (OPORT_UNDER_ACTIVO = False)"
    rosters, dvps = {}, {}

    def roster_de(alias):
        if alias not in rosters:
            try:
                rosters[alias] = {normalizar_nombre(r["nombre"]): posicion_primaria(r.get("posicion")) for r in fetch.roster(ids[alias], season)}
            except Exception:       # noqa: BLE001
                rosters[alias] = None
        return rosters[alias]

    def dvp_de(alias_rival):
        if alias_rival not in dvps:
            try:
                dvps[alias_rival] = fetch.dvp(ids[alias_rival], season)
            except Exception:       # noqa: BLE001
                dvps[alias_rival] = None
        return dvps[alias_rival]

    min_proy_equipo = {}
    for l in res.get("lineas") or []:
        min_proy_equipo.setdefault(l["equipo"], {})[normalizar_nombre(l["jugador"])] = l.get("minutos_proy")
    por_jugador = {}
    for l in lineas:
        por_jugador.setdefault((l["jugador_id"], l["equipo"], l["jugador"]), []).append(l)

    def descartar(nombre, motivo):
        if (nombre, motivo) not in out["descartados"]:
            out["descartados"].append((nombre, motivo))

    for (pid, equipo, nombre), lins in por_jugador.items():
        clave = normalizar_nombre(nombre)
        ctx = contexto.get(clave, {})
        ausentes = [l["jugador"] for l in (res.get("lesiones") or []) if l.get("equipo") == equipo and l.get("estatus") == "OUT"
                    and normalizar_nombre(l["jugador"]) != clave]
        datos, motivo = obtener_datos(lins[0], ids[equipo], ausentes, ctx, fetch, fecha, season)
        if datos is None:
            out["omitidos"].append((nombre, motivo))
            descartar(nombre, motivo)
            avisos.append(f"{nombre}: omitido ({motivo}).")
            continue
        datos["_season"] = season
        avisos += datos["avisos"]
        pos = ctx.get("posicion") or (roster_de(equipo) or {}).get(clave)
        pos = posicion_primaria(pos) if pos else None
        datos["posicion"] = pos
        spread = lins[0].get("spread_vegas")
        # cuestionable: dos escenarios (juega / no juega) y nunca se marca
        if reporte.get(clave) == "QUESTIONABLE":
            for mercado in mercados:
                p = proyectar(datos, mercado, _permite(dvp_de(rival[equipo]), pos, mercado))
                if p:
                    out["cuestionables"].append({"jugador": nombre, "mercado": mercado, "min_proy": datos["min_proy"],
                                                 "escenario_juega": p["proy_ajustada"],
                                                 "lineas": [x["linea"] for x in _lineas_del_jugador(lins, draftea.get(clave), mercado)]})
            continue
        lados = ["over"] + (["under"] if P.OPORT_UNDER_ACTIVO else [])
        for mercado in mercados:
            columna = MERCADO_COLUMNA[mercado]
            permite = _permite(dvp_de(rival[equipo]), pos, mercado)
            proy = proyectar(datos, mercado, permite)
            if proy is None:
                descartar(nombre, "sin ritmo por minuto")
                continue
            todas = _lineas_del_jugador(lins, draftea.get(clave), mercado)
            for lado in lados:
                motivo = filtrar(datos, lado)
                if motivo:
                    descartar(nombre, motivo)
                    continue
                filas = _filas_del_lado(lado, datos, proy, mercado, columna, todas, spread, equipo, clave, min_proy_equipo, roster_de, pos,
                                        ctx, juego, fecha, pid, nombre)
                if not filas:
                    continue
                marcadas = [f for f in filas if f["marcada"]]
                principal = (max(marcadas, key=lambda f: f["colchon"] if lado == "over" else -f["colchon"]) if marcadas
                             else next((f for f in filas if f["fuente"] == "casino"), filas[0]))
                principal["principal"] = 1
                out["filas"] += filas
                if principal["marcada"]:
                    (out["overs"] if lado == "over" else out["unders"]).append(principal)
    if P.OPORT_UNDER_ACTIVO and not out["unders"] and not any(f["lado"] == "under" for f in out["filas"]):
        out["under_estado"] = ("no se marcó ningún under: Draftea no ofrece el lado 'menos' verificable en tus datos para estos "
                               "jugadores (hace falta la clave 'menos' en draftea_lines.json)")
    out["overs"].sort(key=lambda f: -f["colchon"] / f["linea"])
    out["unders"].sort(key=lambda f: f["colchon"] / f["linea"])
    return out


def _permite(dvp, pos, mercado):
    if dvp and pos:
        return resumen_posiciones(dvp, (MERCADO_COLUMNA[mercado],)).get(pos)
    return None


def _lineas_del_jugador(lineas_casino, draftea_jugador, mercado):
    """Líneas disponibles: [{fuente, linea, over, under, valor_draftea}]. El casino da over y under; Draftea solo "N+"."""
    out = []
    for l in lineas_casino:
        if l["mercado"] == mercado:
            out.append({"fuente": "casino", "linea": float(l["linea"]), "over": l.get("precio_over"), "under": l.get("precio_under")})
    from lineas_draftea import normalizar_umbrales
    valor = (draftea_jugador or {}).get(mercado)
    for u in normalizar_umbrales(valor):
        out.append({"fuente": "draftea", "linea": float(u["linea"]), "over": u.get("precio"), "under": None, "_valor": valor})
    return out


def _filas_del_lado(lado, datos, proy, mercado, columna, todas, spread, equipo, clave, min_proy_equipo, roster_de, pos, ctx, juego,
                    fecha, pid, nombre):
    filas = []
    for ln in todas:
        if lado == "under":
            if ln["fuente"] != "draftea":
                continue          # el under se evalúa contra la línea de Draftea (regla (b))
            ok, precio_menos, motivo = verificar_lado_menos(ln["_valor"], ln["linea"])
            if not ok:
                continue          # sin comprobación del lado "menos" no se marca (ni se guarda) ningún under
        pct, n_sobre = pct_sobre(datos, columna, ln["linea"], ln["fuente"])
        colchon = proy["proy_ajustada"] - ln["linea"]
        razones = []
        if lado == "over":
            marcada, cuota = criterio_over(proy["proy_ajustada"], ln["linea"], pct), ln["over"]
        else:
            bench = [n2 for n2, m2 in (min_proy_equipo.get(equipo) or {}).items()
                     if n2 != clave and m2 and P.OPORT_UNDER_SUPLENTE_MIN < m2 < P.OPORT_MIN_PROY and pos
                     and (roster_de(equipo) or {}).get(n2) == pos]
            marcada, razones = criterio_under(datos, ln["linea"], pct, spread, bool(bench))
            cuota = precio_menos
            if marcada and colchon > 0:
                razones.append("AVISO:proyeccion_sobre_linea")
        filas.append({
            "fecha": fecha, "away": juego["awayAlias"], "home": juego["homeAlias"], "equipo": equipo, "jugador": nombre,
            "jugador_id": pid, "mercado": mercado, "lado": lado, "fuente": ln["fuente"], "linea": ln["linea"], "precio": cuota,
            "minutos_proy": datos["min_proy"], "minutos_real": None, "usage_base": datos["uso"]["base"],
            "usage_cambio": proy["usage_cambio"], "usage_n": datos["uso"]["n"], "usage_estimado": int(bool(datos["uso"]["estimado"])),
            "mult_usage": proy["mult_usage"], "mult_rival": proy["mult_rival"], "proy_base": proy["proy_base"],
            "proy_ajustada": proy["proy_ajustada"], "proy_final": ln["linea"] + proy["k"] * (proy["proy_ajustada"] - ln["linea"]),
            "k": proy["k"], "colchon": colchon, "pct_sobre_linea": pct, "n_juegos_10": proy["n10"], "marcada": int(marcada),
            "principal": 0, "escenario": "normal", "razones": ", ".join(razones) or None, "defensor_rival": ctx.get("defensor_rival"),
            "faltas36": datos.get("faltas36"), "inicios_10": datos.get("inicios"), "titular": (None if datos["titular"] is None else int(datos["titular"])),
            "valor_real": None, "resultado": None, "_n_sobre": n_sobre, "_permite": proy["permite_pct"]})
    return filas


# ================================================================================ PASO 4: SALIDA
RAZONES_TEXTO = {
    "a:spread": "(a) riesgo de minutos: spread de Vegas alto",
    "a:suplente": "(a) riesgo de minutos: suplente de su posición con minutos proyectados",
    "a:faltas": "(a) riesgo de minutos: faltas por 36 min por encima del umbral",
    "d:usage": "(d) el usage no sube lo suficiente para compensar el volumen",
    "AVISO:proyeccion_sobre_linea": "⚠️ tu propia proyección está POR ENCIMA de la línea",
}


def _linea_texto(f):
    mercado = MERCADO_TEXTO.get(f["mercado"], f["mercado"])
    signo = "más de" if f["lado"] == "over" else "menos de"
    if f.get("usage_base") is None:
        usage = "sin dato de usage"
    elif f.get("usage_estimado"):
        n = f" n={f['usage_n']}" if f.get("usage_n") else ""
        usage = f"usage {f['usage_cambio']:+.1f} por 36 (base {f['usage_base']:.1f}{n})"
    else:
        usage = f"usage sin muestra suficiente: cambio 0 (base {f['usage_base']:.1f})"
    cuota = f"{f['precio']:.2f}" if f.get("precio") else "s/cuota"
    colchon = f["colchon"] if f["lado"] == "over" else -f["colchon"]
    t = (f"• {f['jugador']} ({f['equipo']}) | {mercado} {signo} {f['linea']:g} ({f['fuente']}) | proy {f['proy_ajustada']:.1f} "
         f"(final {f['proy_final']:.1f}) | colchón {colchon:+.1f} | {f['minutos_proy']:.0f} min | {usage} | "
         f"rival x{f['mult_rival']:.3f} | sobre la línea {f['pct_sobre_linea']:.0%} ({f['_n_sobre']}/{f['n_juegos_10']}) | cuota {cuota}"
         f" | {etiqueta_k(f['k'])}")
    if f["lado"] == "under" and f.get("razones"):
        legible = "; ".join(RAZONES_TEXTO.get(r.strip(), r.strip()) for r in f["razones"].split(","))
        t += f"\n    ↳ razones: {legible}" + (f" | defensor rival (solo informativo): {f['defensor_rival']}" if f.get("defensor_rival") else "")
    return t


def texto(op):
    """Paso 4. Sin ninguna oportunidad imprime 'sin oportunidades hoy'."""
    if not op or not op.get("mercados"):
        return ""
    L = ["", "🎯 OPORTUNIDADES POR CONTEXTO DE JUGADOR (no son picks: rol que sube por las bajas; se guardan para validar)"]
    if not (op["overs"] or op["unders"]):
        L.append("  sin oportunidades hoy")
    for f in op["overs"]:
        L.append(_linea_texto(f))
    if op["unders"]:
        L.append("  UNDERS:")
        L += [_linea_texto(f) for f in op["unders"]]
    for c in op["cuestionables"]:
        L.append(f"⚠️ {c['jugador']} es CUESTIONABLE: dos escenarios. Si juega ({c['min_proy']:.0f} min): proy {c['escenario_juega']:.1f} "
                 f"contra línea(s) {', '.join(f'{x:g}' for x in c['lineas']) or '—'}. Si no juega: no hay jugada. NO se marca.")
    if op.get("under_estado"):
        L.append(f"  ℹ️ {op['under_estado']}")
    if op["descartados"]:
        L.append("  Descartados por filtros duros: " + "; ".join(f"{n} ({m})" for n, m in op["descartados"][:12])
                 + (f"; y {len(op['descartados']) - 12} más" if len(op["descartados"]) > 12 else ""))
    for a in dict.fromkeys(op["avisos"]):
        L.append(f"  ⚠️ {a}")
    L.append(f"  Ajuste por rival: sustituto con beta {P.OPORT_BETA_RIVAL:g} y tope ±{P.OPORT_TOPE_RIVAL:.0%} (falta cruce_debilidades.py). "
             f"Ningún peso cambia con menos de {P.OPORT_MIN_FILAS_VALIDAR} filas por tipo de prop.")
    return "\n".join(L)


# ================================================================================ PASO 5: REGISTRO
COLUMNAS_REGISTRO = ("fecha", "away", "home", "equipo", "jugador", "jugador_id", "mercado", "lado", "fuente", "linea", "precio",
                     "minutos_proy", "minutos_real", "usage_base", "usage_cambio", "usage_n", "usage_estimado", "mult_usage",
                     "mult_rival", "proy_base", "proy_ajustada", "proy_final", "k", "colchon", "pct_sobre_linea", "n_juegos_10",
                     "marcada", "principal", "escenario", "razones", "defensor_rival", "faltas36", "inicios_10", "titular",
                     "valor_real", "resultado")


def registrar(op):
    """Guarda las filas del análisis. Un nuevo análisis del mismo partido reemplaza lo pendiente (sin resultado)."""
    if not op or not op.get("filas"):
        return 0
    f0 = op["filas"][0]
    conn = pick_log._conectar()
    with conn:
        conn.execute("DELETE FROM oportunidades_contexto WHERE fecha=? AND away=? AND home=? AND valor_real IS NULL",
                     (f0["fecha"], f0["away"], f0["home"]))
        conn.executemany(
            f"INSERT INTO oportunidades_contexto ({', '.join(COLUMNAS_REGISTRO)}) VALUES ({', '.join(':' + c for c in COLUMNAS_REGISTRO)})",
            [{c: f.get(c) for c in COLUMNAS_REGISTRO} for f in op["filas"]])
    conn.close()
    return len(op["filas"])


# ================================================================================ PASO 6: CALIFICACIÓN
def _season_de(fecha):
    f = pd.Timestamp(fecha)
    inicio = f.year if f.month >= 9 else f.year - 1
    return f"{inicio}-{str(inicio + 1)[2:]}"


def rellenar_resultados(hoy=None, fetch=None):
    """Rellena `valor_real`, `minutos_real` y `resultado` de días anteriores con nba_api (game log). Sin fila en el game log: si ya hay
    partidos posteriores del jugador o pasaron OPORT_DIAS_PARA_NJ días, se da por NJ (no jugó: no cuenta como acierto ni fallo); si
    no, queda pendiente. Devuelve el número de filas rellenadas."""
    fetch = fetch or FetchReal()
    hoy = pd.Timestamp(hoy or date.today()).normalize()
    conn = pick_log._conectar()
    pend = [dict(r) for r in conn.execute("SELECT * FROM oportunidades_contexto WHERE valor_real IS NULL AND fecha < ?", (str(hoy.date()),))]
    n, cache = 0, {}
    for r in pend:
        f = pd.Timestamp(r["fecha"]).normalize()
        clave = (r["jugador_id"], r["fecha"])
        if clave not in cache:
            try:
                cache[clave] = fetch.gamelog(r["jugador_id"], str((f + timedelta(days=1)).date()), _season_de(f))
            except Exception:       # noqa: BLE001
                cache[clave] = None
        gl = cache[clave]
        if gl is None:
            continue
        fila = gl[pd.to_datetime(gl["GAME_DATE"]).dt.normalize() == f] if len(gl) else gl
        columna = MERCADO_COLUMNA.get(r["mercado"])
        if len(fila) and columna:
            real, minutos = float(fila.iloc[0][columna]), float(fila.iloc[0]["MIN"])
            resultado, minutos_real = ("NJ" if minutos <= 0 else resolver(r["lado"], r["fuente"], r["linea"], real)), minutos
        else:
            hay_posteriores = len(gl) and (pd.to_datetime(gl["GAME_DATE"]) > f).any()
            if not (hay_posteriores or (hoy - f).days >= P.OPORT_DIAS_PARA_NJ):
                continue
            real, minutos_real, resultado = 0.0, 0.0, "NJ"
        with conn:
            conn.execute("UPDATE oportunidades_contexto SET valor_real=?, minutos_real=?, resultado=? WHERE id=?",
                         (real, minutos_real, resultado, r["id"]))
        n += 1
    conn.close()
    return n


def guardar_resultados_partidos(juegos):
    """Guarda marcador final, pérdidas y tiros libres intentados en la tabla `partidos` (columnas existentes pts_*_real y las nuevas
    tov_*_real / fta_*_real, creadas con ALTER TABLE). Solo actualiza partidos ya registrados por el motor.
    Devuelve (actualizados, [(away, home) sin registro])."""
    conn = pick_log._conectar()
    ok, sin = 0, []
    with conn:
        for j in juegos:
            cur = conn.execute(
                "UPDATE partidos SET pts_local_real=?, pts_visitante_real=?, tov_local_real=?, tov_visitante_real=?, "
                "fta_local_real=?, fta_visitante_real=? WHERE fecha=? AND away=? AND home=?",
                (j["pts_local"], j["pts_visitante"], j["tov_local"], j["tov_visitante"], j["fta_local"], j["fta_visitante"],
                 j["fecha"], j["away"], j["home"]))
            if cur.rowcount:
                ok += 1
            else:
                sin.append((j["away"], j["home"]))
    conn.close()
    return ok, sin


def calificar(fecha=None, fetch=None, hoy=None):
    """`python main_engine.py calificar [AAAA-MM-DD]`: descarga los resultados del día anterior (o de `fecha`), rellena valor_real y
    minutos_real de TODAS las jugadas pendientes, las califica (WIN/LOSS/PUSH/NJ), guarda marcador final, pérdidas y tiros libres de cada
    partido y arma el informe. Si nba_api falla en un paso, lo avisa y sigue con el siguiente."""
    fetch = fetch or FetchReal()
    hoy = pd.Timestamp(hoy or date.today()).normalize()
    fecha = fecha or str((hoy - pd.Timedelta(days=1)).date())
    out = {"fecha": fecha, "avisos": [], "partidos_guardados": 0, "partidos_sin_registro": [], "jugadas": 0, "partidos_descargados": 0}
    try:
        juegos = fetch.resultados_dia(fecha, _season_de(fecha))
        out["partidos_descargados"] = len(juegos)
        out["partidos_guardados"], out["partidos_sin_registro"] = guardar_resultados_partidos(juegos)
    except Exception as e:      # noqa: BLE001
        out["avisos"].append(f"No se pudieron descargar o guardar los resultados de los partidos ({type(e).__name__}).")
    try:
        out["jugadas"] = rellenar_resultados(hoy=hoy, fetch=fetch)
    except Exception as e:      # noqa: BLE001
        out["avisos"].append(f"No se pudieron calificar las jugadas ({type(e).__name__}).")
    try:
        out["informe"] = texto_validacion(validar())
    except Exception as e:      # noqa: BLE001
        out["informe"] = ""
        out["avisos"].append(f"No se pudo armar el informe ({type(e).__name__}).")
    return out


def texto_calificacion(c):
    L = [f"✅ CALIFICACIÓN DEL {c['fecha']}",
         f"  Partidos con resultado descargado: {c['partidos_descargados']} | guardados en `partidos` (marcador, pérdidas, tiros libres): "
         f"{c['partidos_guardados']}"
         + (f" | sin registro del motor: {', '.join(f'{a}@{h}' for a, h in c['partidos_sin_registro'])}" if c["partidos_sin_registro"] else ""),
         f"  Jugadas rellenadas y calificadas: {c['jugadas']}"]
    L += [f"  ⚠️ {a}" for a in c["avisos"]]
    if c.get("informe"):
        L += ["", c["informe"]]
    return "\n".join(L)


# ================================================================================ VALIDACIÓN (informe de `calificar`)
def _pendiente(x, y):
    """Pendiente OLS de y sobre x con su error estándar. (None, None) si x casi no varía."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    n = len(x)
    sxx = float(((x - x.mean()) ** 2).sum()) if n else 0.0
    if n < 3 or sxx < 1e-9:
        return None, None
    b = float(((x - x.mean()) * (y - y.mean())).sum() / sxx)
    resid = y - (y.mean() + b * (x - x.mean()))
    return b, math.sqrt(float((resid ** 2).sum()) / (n - 2) / sxx)


def validar(conn=None):
    """Validación por tipo de prop (mercado x lado) con una fila por jugador-partido-prop (principal = 1) con resultado y SIN NJ.
    (a) aciertos de las marcadas, (b) error de minutos (minutos_real - minutos_proy), (c) pendiente del ajuste de usage y del de
    rival: 1 = bien, 0 = no aporta, negativa = empeora. No recomienda cambiar un peso con menos de OPORT_MIN_FILAS_VALIDAR filas."""
    cerrar = conn is None
    conn = conn or pick_log._conectar()
    filas = [dict(r) for r in conn.execute("SELECT * FROM oportunidades_contexto WHERE principal=1 AND resultado IS NOT NULL")]
    pendientes = conn.execute("SELECT COUNT(*) FROM oportunidades_contexto WHERE principal=1 AND resultado IS NULL").fetchone()[0]
    if cerrar:
        conn.close()
    jug = [f for f in filas if f["resultado"] != "NJ"]
    grupos = {}
    for f in jug:
        grupos.setdefault((f["mercado"], f["lado"]), []).append(f)
    res = {"pendientes": pendientes, "nj": len(filas) - len(jug), "n": len(jug), "tipos": {}}
    for (mercado, lado), g in sorted(grupos.items()):
        dec = [f for f in g if f["marcada"] and f["resultado"] in ("WIN", "LOSS")]
        wins = sum(1 for f in dec if f["resultado"] == "WIN")
        con_cuota = [f for f in dec if f["precio"]]
        roi = (sum((f["precio"] - 1) if f["resultado"] == "WIN" else -1 for f in con_cuota) / len(con_cuota)) if con_cuota else None
        e_min = [f["minutos_real"] - f["minutos_proy"] for f in g if f["minutos_real"] is not None and f["minutos_real"] > 0]
        xu = [f["proy_base"] * (f["mult_usage"] - 1) for f in g]
        yu = [f["valor_real"] - f["proy_base"] for f in g]
        proy_u = [f["proy_base"] * f["mult_usage"] for f in g]
        xr = [pu * (f["mult_rival"] - 1) for pu, f in zip(proy_u, g)]
        yr = [f["valor_real"] - pu for pu, f in zip(proy_u, g)]
        res["tipos"][(mercado, lado)] = {
            "filas": len(g), "marcadas": len(dec), "aciertos": wins, "pct": wins / len(dec) if dec else None, "roi": roi,
            "min_error_medio": float(np.mean(e_min)) if e_min else None,
            "min_mae": float(np.mean(np.abs(e_min))) if e_min else None, "n_min": len(e_min),
            "pend_usage": _pendiente(xu, yu), "pend_rival": _pendiente(xr, yr), "suficiente": len(g) >= P.OPORT_MIN_FILAS_VALIDAR}
    return res


def texto_validacion(v):
    L = ["📊 VALIDACIÓN DE OPORTUNIDADES POR CONTEXTO "
         f"({v['n']} filas con resultado, {v['nj']} no jugaron, {v['pendientes']} pendientes)"]
    if not v["tipos"]:
        L.append("  Aún no hay filas con resultado: se rellenan con `python main_engine.py calificar`.")
        return "\n".join(L)

    def pt(p):
        return "n/d" if p[0] is None else f"{p[0]:+.2f} ± {p[1]:.2f}"
    for (mercado, lado), t in v["tipos"].items():
        L.append(f"\n{MERCADO_TEXTO.get(mercado, mercado)} · {lado}  ({t['filas']} filas; {t['marcadas']} marcadas)")
        L.append("  (a) aciertos de las marcadas: " + ("n/d" if t["pct"] is None else f"{t['aciertos']}/{t['marcadas']} = {t['pct']:.0%}")
                 + ("" if t["roi"] is None else f" | ROI si se jugaran solas {t['roi']:+.0%}"))
        L.append("  (b) error de minutos (real - proy): " + ("n/d" if t["min_error_medio"] is None
                 else f"{t['min_error_medio']:+.1f} medio, {t['min_mae']:.1f} absoluto (n={t['n_min']})"))
        L.append(f"  (c) pendiente del ajuste de usage {pt(t['pend_usage'])} | del ajuste de rival {pt(t['pend_rival'])}  (1 = bien, 0 = no aporta)")
        L.append("  " + ("Muestra suficiente para evaluar los pesos." if t["suficiente"] else
                          f"Muestra insuficiente ({t['filas']} < {P.OPORT_MIN_FILAS_VALIDAR}): NO se sugiere cambiar ningún peso."))
    return "\n".join(L)
