"""Marcador del partido reconstruido desde el registro de partidos de la liga (LeagueGameLog, una sola llamada).

Con una fila por equipo y partido (puntos, tiros, rebotes ofensivos, pérdidas, tiros libres) se calculan localmente, SIN
mirar el futuro, los ratings ofensivo/defensivo, el ritmo y los Four Factors que tenía cada equipo en cada fecha.
Eso permite (a) probar variantes del marcador contra lo que pasó de verdad (backtest_marcador.py) y (b) usar una de
ellas en el motor (parametros.MARCADOR_VARIANTE), con respaldo al método de siempre si algo falla.

Variantes (todas usan solo partidos ANTERIORES a la fecha; el partido de hoy nunca entra):
  actual                     temporada completa, pesos iguales (réplica del motor, con ratings propios)
  reciente                   forma reciente: peso exponencial con vida media MARCADOR_HALF_LIFE_JUEGOS
  reciente_regresion         + regresión a la media (MARCADOR_PRIOR_JUEGOS partidos "promedio" de peso)
  reciente_regresion_capado  + margen limitado a MARCADOR_CAP_MARGEN (aproxima quitar el garbage time; es un
                             proxy: el registro por partido no trae jugada a jugada)
Solo en el backtest (control y prueba de cruces de estilo):
  nivel                      la anterior + nivel/localía aprendidos (solo sesgo, sin estilo)
  cruces                     nivel + Four Factors y frecuencia de triples cruzados (eFG, TOV, OREB, FT, 3PA), con
                             regresión ridge reentrenada solo con partidos previos
"""
import os
import time

import numpy as np
import pandas as pd

import parametros as P

try:
    from team_metrics import HOME_COURT_ADVANTAGE
except Exception:       # noqa: BLE001 - team_metrics importa nba_api; aquí no hace falta
    HOME_COURT_ADVANTAGE = 2.5

COLUMNAS = ["GAME_ID", "TEAM_ID", "GAME_DATE", "MATCHUP", "PTS", "FGM", "FGA", "FG3M", "FG3A", "FTA", "OREB", "DREB", "TOV"]
FEATURES_ESTILO = ("efg", "tov", "oreb", "ft", "tpa")

VARIANTES = {
    "actual": dict(half_life=None, prior=0.0, cap=None),
    "reciente": dict(half_life="HL", prior=0.0, cap=None),
    "reciente_regresion": dict(half_life="HL", prior="PR", cap=None),
    "reciente_regresion_capado": dict(half_life="HL", prior="PR", cap="CAP"),
}


def config(variante):
    """Configuración numérica de una variante (lee los parámetros en el momento de usarla)."""
    c = VARIANTES[variante]
    res = {"half_life": c["half_life"], "prior": c["prior"], "cap": c["cap"]}
    if res["half_life"] == "HL":
        res["half_life"] = P.MARCADOR_HALF_LIFE_JUEGOS
    if res["prior"] == "PR":
        res["prior"] = P.MARCADOR_PRIOR_JUEGOS
    if res["cap"] == "CAP":
        res["cap"] = P.MARCADOR_CAP_MARGEN
    return res


# --------------------------------------------------------------------------------------------- datos
def preparar(juegos):
    """Registro de partidos (una fila por equipo y partido) -> tabla con el rival del mismo partido al lado y las
    estadísticas derivadas. Descarta partidos que no tengan las dos filas."""
    faltan = [c for c in COLUMNAS if c not in juegos.columns]
    if faltan:
        raise ValueError(f"al registro de partidos le faltan columnas: {faltan}")
    d = juegos[COLUMNAS + (["MIN"] if "MIN" in juegos.columns else [])].copy()
    d["GAME_DATE"] = pd.to_datetime(d["GAME_DATE"])
    d["TEAM_ID"] = d["TEAM_ID"].astype(int)
    d["local"] = d["MATCHUP"].str.contains("vs.", regex=False)
    d["poss_prop"] = d["FGA"] - d["OREB"] + d["TOV"] + 0.44 * d["FTA"]
    num = ["TEAM_ID", "PTS", "FGM", "FGA", "FG3M", "FG3A", "FTA", "OREB", "DREB", "TOV", "poss_prop"]
    rival = d[["GAME_ID"] + num].rename(columns={c: c + "_o" for c in num})
    m = d.merge(rival, on="GAME_ID")
    m = m[m["TEAM_ID"] != m["TEAM_ID_o"]]
    m = m[m.groupby("GAME_ID")["TEAM_ID"].transform("count") == 2].copy()
    m["poss"] = (m["poss_prop"] + m["poss_prop_o"]) / 2.0
    minutos = (m["MIN"] / 5.0) if "MIN" in m.columns else 48.0
    m["pace"] = 48.0 * m["poss"] / minutos
    m["pts"], m["pts_o"] = m["PTS"].astype(float), m["PTS_o"].astype(float)
    # estilo propio (ataque) y lo que permite su defensa (= el ataque del rival en ese mismo partido)
    m["efg"] = (m["FGM"] + 0.5 * m["FG3M"]) / m["FGA"]
    m["tov"] = m["TOV"] / m["poss_prop"]
    m["oreb"] = m["OREB"] / (m["OREB"] + m["DREB_o"])
    m["ft"] = m["FTA"] / m["FGA"]
    m["tpa"] = m["FG3A"] / m["FGA"]
    m["efg_perm"] = (m["FGM_o"] + 0.5 * m["FG3M_o"]) / m["FGA_o"]
    m["tov_perm"] = m["TOV_o"] / m["poss_prop_o"]
    m["oreb_perm"] = m["OREB_o"] / (m["OREB_o"] + m["DREB"])
    m["ft_perm"] = m["FTA_o"] / m["FGA_o"]
    m["tpa_perm"] = m["FG3A_o"] / m["FGA_o"]
    return m.sort_values(["GAME_DATE", "GAME_ID", "TEAM_ID"]).reset_index(drop=True)


def _limitar_margen(pts, pts_o, cap):
    """Mantiene el total del partido pero limita el margen a +-cap (proxy de quitar el garbage time)."""
    if cap is None:
        return pts, pts_o
    margen = pts - pts_o
    exceso = np.maximum(np.abs(margen) - cap, 0.0) * np.sign(margen)
    return pts - exceso / 2.0, pts_o + exceso / 2.0


class Historial:
    """Lo que sabía cada equipo antes de una fecha. Siempre fechas estrictamente anteriores: sin datos futuros."""

    def __init__(self, partidos, cap=None):
        m = partidos.copy()
        pts, pts_o = _limitar_margen(m["pts"].values, m["pts_o"].values, cap)
        m["off"] = 100.0 * pts / m["poss"]
        m["def"] = 100.0 * pts_o / m["poss"]
        self.m = m
        self.por_equipo = {t: g.reset_index(drop=True) for t, g in m.groupby("TEAM_ID")}
        self._fechas = {t: g["GAME_DATE"].values for t, g in self.por_equipo.items()}
        self._liga = {}

    def n_previos(self, equipo, fecha):
        if equipo not in self._fechas:
            return 0
        return int(np.searchsorted(self._fechas[equipo], np.datetime64(pd.Timestamp(fecha)), side="left"))

    def liga(self, fecha, columnas):
        """Medias de la liga con partidos anteriores a `fecha`."""
        clave = (pd.Timestamp(fecha), tuple(columnas))
        if clave not in self._liga:
            previos = self.m[self.m["GAME_DATE"] < pd.Timestamp(fecha)]
            self._liga[clave] = {c: float(previos[c].mean()) if len(previos) else float("nan") for c in columnas}
        return self._liga[clave]

    def valor(self, equipo, fecha, col, half_life, prior, media_liga):
        n = self.n_previos(equipo, fecha)
        if n == 0:
            return media_liga
        x = self.por_equipo[equipo][col].values[:n]
        w = (0.5 ** (np.arange(n)[::-1] / float(half_life))) if half_life else np.ones(n)
        return float((np.dot(w, x) + prior * media_liga) / (w.sum() + prior))


def _marcador(pace_l, pace_v, off_l, off_v, def_l, def_v, hca=None):
    """Misma fórmula que team_metrics.proyectar_marcador (sin lesiones): eficiencia = promedio entre el ataque propio y
    la defensa del rival; ritmo = promedio de los dos; la localía se reparte como margen."""
    hca = HOME_COURT_ADVANTAGE if hca is None else hca
    pace = (pace_l + pace_v) / 2.0
    pts_l = pace * ((off_l + def_v) / 2.0) / 100.0 + hca / 2.0
    pts_v = pace * ((off_v + def_l) / 2.0) / 100.0 - hca / 2.0
    return pts_l, pts_v


def ratings(hist, equipo, fecha, cfg):
    """(def_rating, off_rating, pace) del equipo ANTES de `fecha` con la configuración de la variante."""
    liga = hist.liga(fecha, ("off", "def", "pace"))
    g = lambda col: hist.valor(equipo, fecha, col, cfg["half_life"], cfg["prior"], liga[col])    # noqa: E731
    return g("def"), g("off"), g("pace")


def predecir(hist, local, visitante, fecha, cfg):
    """(pts_local, pts_visitante) de una variante, solo con lo que se sabía antes de `fecha`."""
    d_l, o_l, p_l = ratings(hist, local, fecha, cfg)
    d_v, o_v, p_v = ratings(hist, visitante, fecha, cfg)
    return _marcador(p_l, p_v, o_l, o_v, d_l, d_v)


def _vector_estilo(hist, atacante, defensor, fecha, cfg):
    """Ventajas de estilo del atacante contra el defensor: (propio - liga) + (lo que permite el defensor - liga)."""
    cols = list(FEATURES_ESTILO) + [c + "_perm" for c in FEATURES_ESTILO]
    liga = hist.liga(fecha, cols)
    g = lambda eq, col: hist.valor(eq, fecha, col, cfg["half_life"], cfg["prior"], liga[col])    # noqa: E731
    return np.array([(g(atacante, f) - liga[f]) + (g(defensor, f + "_perm") - liga[f + "_perm"])
                     for f in FEATURES_ESTILO])


def _ridge(X, y, alpha):
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = (X - mu) / sd
    yc = y - y.mean()
    beta = np.linalg.solve(Z.T @ Z + alpha * np.eye(Z.shape[1]), Z.T @ yc)
    return mu, sd, beta, float(y.mean())


# --------------------------------------------------------------------------------------------- backtest
def simular(partidos, min_juegos=None, con_cruces=True, base_v="reciente"):
    """Recorre la temporada en orden y predice cada partido con cada variante usando solo lo anterior.
    `nivel` y `cruces` se montan sobre la variante `base_v` (por defecto `reciente`, la que no comprime los ratings: si la
    base ya está distorsionada, la regresión de estilo solo estaría reparando ese daño y no midiendo estilo).
    Devuelve un DataFrame: una fila por partido con el marcador real y la predicción de cada variante."""
    min_juegos = P.BACKTEST_MIN_JUEGOS if min_juegos is None else min_juegos
    if base_v not in VARIANTES:
        raise ValueError(f"base_v debe ser una de {list(VARIANTES)}")
    hists = {v: Historial(partidos, config(v)["cap"]) for v in VARIANTES}
    cfgs = {v: config(v) for v in VARIANTES}
    juegos = (partidos[partidos["local"]][["GAME_ID", "GAME_DATE", "TEAM_ID", "TEAM_ID_o", "pts", "pts_o"]]
              .rename(columns={"TEAM_ID": "local_id", "TEAM_ID_o": "visit_id", "pts": "real_l", "pts_o": "real_v"})
              .sort_values(["GAME_DATE", "GAME_ID"]))
    filas, pool = [], {"fecha": [], "X": [], "y": [], "local": []}
    modelo = {"fit": None, "fecha": None}
    for j in juegos.itertuples(index=False):
        fecha = j.GAME_DATE
        h0 = hists["actual"]
        if h0.n_previos(j.local_id, fecha) < min_juegos or h0.n_previos(j.visit_id, fecha) < min_juegos:
            continue
        fila = {"fecha": fecha, "local": j.local_id, "visitante": j.visit_id, "real_l": j.real_l, "real_v": j.real_v}
        for v in VARIANTES:
            fila[f"pl_{v}"], fila[f"pv_{v}"] = predecir(hists[v], j.local_id, j.visit_id, fecha, cfgs[v])
        if con_cruces:
            bl, bv = fila[f"pl_{base_v}"], fila[f"pv_{base_v}"]
            xl = _vector_estilo(hists[base_v], j.local_id, j.visit_id, fecha, cfgs[base_v])
            xv = _vector_estilo(hists[base_v], j.visit_id, j.local_id, fecha, cfgs[base_v])
            # reentrenar solo con partidos anteriores a hoy y como mucho cada BACKTEST_REFIT_DIAS días
            if (modelo["fecha"] is None) or ((fecha - modelo["fecha"]).days >= P.BACKTEST_REFIT_DIAS):
                idx = [i for i, f in enumerate(pool["fecha"]) if f < fecha]
                if len(idx) >= P.BACKTEST_MIN_ENTRENAMIENTO:
                    X = np.array([pool["X"][i] for i in idx])
                    y = np.array([pool["y"][i] for i in idx])
                    loc = np.array([pool["local"][i] for i in idx], dtype=float)
                    mu, sd, beta, ymed = _ridge(np.column_stack([X, loc]), y, P.BACKTEST_RIDGE_ALPHA)
                    # control "nivel": solo intercepto + localía (sin estilo)
                    mu_n, sd_n, beta_n, ymed_n = _ridge(loc.reshape(-1, 1), y, 1e-6)
                    modelo.update(fit=(mu, sd, beta, ymed, mu_n, sd_n, beta_n, ymed_n), fecha=fecha)
            if modelo["fit"] is None:
                fila["pl_nivel"], fila["pv_nivel"], fila["pl_cruces"], fila["pv_cruces"] = bl, bv, bl, bv
            else:
                mu, sd, beta, ymed, mu_n, sd_n, beta_n, ymed_n = modelo["fit"]

                def corr(x, es_local):
                    z = (np.append(x, float(es_local)) - mu) / sd
                    zn = (np.array([float(es_local)]) - mu_n) / sd_n
                    return ymed + float(z @ beta), ymed_n + float(zn @ beta_n)
                (cl, nl), (cv, nv) = corr(xl, True), corr(xv, False)
                fila["pl_nivel"], fila["pv_nivel"] = bl + nl, bv + nv
                fila["pl_cruces"], fila["pv_cruces"] = bl + cl, bv + cv
            # el partido de hoy entra al entrenamiento DESPUÉS de predecirlo (y solo se usa con fechas posteriores)
            for x, base, real, es_local in ((xl, bl, j.real_l, True), (xv, bv, j.real_v, False)):
                pool["fecha"].append(fecha)
                pool["X"].append(x)
                pool["y"].append(real - base)
                pool["local"].append(es_local)
        filas.append(fila)
    return pd.DataFrame(filas)


def nombres_variantes(df):
    return [c[3:] for c in df.columns if c.startswith("pl_")]


def _comparar(err_ref, err_var, mitad, rng, alfa):
    """Comparación pareada: delta = cuánto menos se equivoca la variante (>0 = mejor), intervalo bootstrap, mitades."""
    dif = np.abs(err_ref) - np.abs(err_var)
    boot = rng.choice(dif, size=(P.BACKTEST_BOOTSTRAP, len(dif))).mean(axis=1)
    lo, hi = np.quantile(boot, [alfa / 2, 1 - alfa / 2])
    h1, h2 = float(dif[mitad].mean()), float(dif[~mitad].mean())
    if lo > 0 and h1 > 0 and h2 > 0:
        ver = "MEJORA (se sostiene en las dos mitades)"
    elif hi < 0:
        ver = "EMPEORA"
    else:
        ver = "no se distingue"
    return {"delta": float(dif.mean()), "ic": (float(lo), float(hi)), "mitades": (h1, h2), "veredicto": ver}


def evaluar_estilo(df, base="nivel", variante="cruces"):
    """Efecto AISLADO del estilo: `cruces` contra `nivel` (misma base, mismo nivel/localía; solo cambian los Four Factors y
    la frecuencia de triples cruzados). Es UNA comparación planeada, sin corrección por varias variantes."""
    if f"pl_{variante}" not in df.columns:
        return None
    rng = np.random.default_rng(P.BACKTEST_SEMILLA)
    mitad = (df["fecha"] <= df["fecha"].sort_values().iloc[len(df) // 2]).values
    real_tot, real_mar = (df["real_l"] + df["real_v"]).values, (df["real_l"] - df["real_v"]).values
    out = {"base": base, "variante": variante, "n": len(df)}
    for k, real, sg in (("total", real_tot, 1.0), ("margen", real_mar, -1.0)):
        e = {v: (df[f"pl_{v}"] + sg * df[f"pv_{v}"]).values - real for v in (base, variante)}
        out[k] = _comparar(e[base], e[variante], mitad, rng, 1.0 - P.BACKTEST_CONFIANZA)
        out[k]["mae_base"], out[k]["mae_variante"] = float(np.mean(np.abs(e[base]))), float(np.mean(np.abs(e[variante])))
    return out


def barrido_hca(df, variante="actual", valores=(1.0, 1.5, 2.0, 2.5, 3.0)):
    """Error del margen si la ventaja de localía fuera otra. Cambiar la localía mueve el margen exactamente esa diferencia
    y no toca el total, así que no hace falta recalcular nada. Se aplica a una variante SIN nivel entrenado."""
    real = (df["real_l"] - df["real_v"]).values
    pred = (df[f"pl_{variante}"] - df[f"pv_{variante}"]).values
    filas = []
    for h in valores:
        e = pred + (h - HOME_COURT_ADVANTAGE) - real
        filas.append({"hca": h, "mae_margen": float(np.mean(np.abs(e))), "sesgo_margen": float(np.mean(e))})
    return filas


def evaluar(df, referencia="actual"):
    """Error de cada variante y comparación PAREADA contra la referencia (mismos partidos), con intervalo bootstrap
    corregido por el número de variantes y chequeo de que la mejora se sostenga en las dos mitades de la muestra."""
    vs = nombres_variantes(df)
    real_tot, real_mar = (df["real_l"] + df["real_v"]).values, (df["real_l"] - df["real_v"]).values
    err = {}
    for v in vs:
        err[v] = {"total": (df[f"pl_{v}"] + df[f"pv_{v}"]).values - real_tot,
                  "margen": (df[f"pl_{v}"] - df[f"pv_{v}"]).values - real_mar}
    rng = np.random.default_rng(P.BACKTEST_SEMILLA)
    comparaciones = max(1, len(vs) - 1)
    alfa = (1.0 - P.BACKTEST_CONFIANZA) / comparaciones          # Bonferroni
    mitad = df["fecha"] <= df["fecha"].sort_values().iloc[len(df) // 2]
    salida = []
    for v in vs:
        fila = {"variante": v, "n": len(df)}
        for k in ("total", "margen"):
            e = err[v][k]
            fila[f"mae_{k}"], fila[f"sesgo_{k}"] = float(np.mean(np.abs(e))), float(np.mean(e))
            if v == referencia:
                fila.update({f"delta_{k}": 0.0, f"ic_{k}": (0.0, 0.0), f"veredicto_{k}": "referencia"})
                continue
            c = _comparar(err[referencia][k], e, mitad.values, rng, alfa)
            ver = "no se distingue de la actual" if c["veredicto"] == "no se distingue" else c["veredicto"]
            fila.update({f"delta_{k}": c["delta"], f"ic_{k}": c["ic"], f"veredicto_{k}": ver, f"mitades_{k}": c["mitades"]})
        salida.append(fila)
    return salida


def texto(filas, season="", estilo=None, hca=None):
    n = filas[0]["n"] if filas else 0
    L = [f"📐 BACKTEST DEL MARCADOR {season} — {n} partidos, cada uno predicho solo con lo anterior a su fecha",
         "Error absoluto medio en puntos (menor = mejor). 'delta' = cuánto menos se equivoca que la variante 'actual' en "
         "los MISMOS partidos; el intervalo está corregido por comparar varias variantes.", ""]
    L.append(f"{'variante':27} {'MAE total':>9} {'sesgo':>7} {'delta':>7} {'IC':>16}   {'MAE margen':>10} {'sesgo':>7} {'delta':>7} {'IC':>16}")
    for f in filas:
        L.append(f"{f['variante']:27} {f['mae_total']:9.2f} {f['sesgo_total']:+7.2f} {f['delta_total']:+7.2f} "
                 f"{'[%+.2f, %+.2f]' % f['ic_total']:>16}   {f['mae_margen']:10.2f} {f['sesgo_margen']:+7.2f} "
                 f"{f['delta_margen']:+7.2f} {'[%+.2f, %+.2f]' % f['ic_margen']:>16}")
    L.append("")
    L.append("VEREDICTO (una variante entra solo si mejora con intervalo por encima de 0 Y en las dos mitades):")
    for f in filas:
        if f["variante"] == "actual":
            continue
        L.append(f"  {f['variante']}: total -> {f['veredicto_total']} | margen -> {f['veredicto_margen']}")
    if estilo:
        L.append("")
        L.append(f"EFECTO AISLADO DEL ESTILO ({estilo['variante']} contra {estilo['base']}, misma base y mismo nivel/localía; "
                 "una sola comparación planeada):")
        for k in ("total", "margen"):
            e = estilo[k]
            L.append(f"  {k}: MAE {e['mae_base']:.2f} -> {e['mae_variante']:.2f} | delta {e['delta']:+.2f} "
                     f"IC [{e['ic'][0]:+.2f}, {e['ic'][1]:+.2f}] | mitades {e['mitades'][0]:+.2f} / {e['mitades'][1]:+.2f} "
                     f"-> {e['veredicto']}")
    if hca:
        mejor = min(hca, key=lambda f: f["mae_margen"])
        L.append("")
        L.append(f"VENTAJA DE LOCALÍA (variante 'actual'; el motor usa {HOME_COURT_ADVANTAGE:g} pts): error del margen según la localía")
        L.append(f"  {'hca':>5} {'MAE margen':>11} {'sesgo margen':>13}")
        for f in hca:
            marca = "  <- mejor" if f is mejor else ("  <- la del motor" if f["hca"] == HOME_COURT_ADVANTAGE else "")
            L.append(f"  {f['hca']:5.1f} {f['mae_margen']:11.2f} {f['sesgo_margen']:+13.2f}{marca}")
        L.append("  Un sesgo de margen que sigue siendo positivo con la localía del motor significa que proyecta al local por "
                 "encima de lo real. Cambiar la localía solo mueve el margen, no el total.")
    L.append("")
    L.append("Lectura: el ruido natural de un partido NBA ronda 12 pts en margen (MAE ~11-12) y unos 19 en total (MAE ~15); con unos "
             "cientos de partidos una mejora real de 0.3-0.5 pts de MAE es difícil de distinguir y con 1000 partidos una mejora "
             "de 0.15 ya es detectable pero es chica (~1%). 'no se distingue' NO significa que sea igual: significa que faltan "
             "datos. No cambies MARCADOR_VARIANTE sin un 'MEJORA'.")
    return "\n".join(L)


# --------------------------------------------------------------------------------------------- descarga
def _temporada_en_curso(season):
    hoy = pd.Timestamp.today()
    inicio = hoy.year if hoy.month >= 10 else hoy.year - 1
    return season == f"{inicio}-{str(inicio + 1)[2:]}"


def cargar_juegos_liga(season, ruta_csv=None, forzar=False, cache_dir=None):
    """Registro de partidos de la liga (una fila por equipo y partido). Una sola llamada a nba_api (gratuita, sin plan:
    es la API pública de stats.nba.com), con caché en .cache (la temporada en curso se renueva pasado
    BACKTEST_CACHE_HORAS). ruta_csv: usar un archivo guardado en vez de descargar."""
    if ruta_csv:
        return pd.read_csv(ruta_csv)
    cache_dir = cache_dir or os.getenv("CACHE_DIR", ".cache")
    ruta = os.path.join(cache_dir, f"liga_juegos_{season}.pkl")
    if not forzar and os.path.exists(ruta):
        edad_h = (time.time() - os.path.getmtime(ruta)) / 3600.0
        if not _temporada_en_curso(season) or edad_h < P.BACKTEST_CACHE_HORAS:
            return pd.read_pickle(ruta)
    from nba_api.stats.endpoints import leaguegamelog      # import tardío: el módulo funciona sin nba_api
    df = leaguegamelog.LeagueGameLog(season=season, season_type_all_star="Regular Season",
                                     player_or_team_abbreviation="T", timeout=60).get_data_frames()[0]
    os.makedirs(cache_dir, exist_ok=True)
    df.to_pickle(ruta)
    return df


# --------------------------------------------------------------------------------------------- motor
def metricas_para_juego(juego, fecha, season, variante=None, juegos=None):
    """({home_id: (def, off, pace), away_id: (...)}, aviso). Con la variante pedida y solo partidos anteriores a
    `fecha`. Si algo falla devuelve ({}, aviso) y el motor sigue con el método de siempre."""
    variante = variante or P.MARCADOR_VARIANTE
    if variante == "actual":
        return {}, None
    if variante not in VARIANTES:
        return {}, f"MARCADOR_VARIANTE '{variante}' no existe; se usa el método de siempre."
    try:
        crudo = juegos if juegos is not None else cargar_juegos_liga(season)
        hist = Historial(preparar(crudo), config(variante)["cap"])
        out = {}
        for tid in (int(juego["homeId"]), int(juego["awayId"])):
            if hist.n_previos(tid, fecha) < P.BACKTEST_MIN_JUEGOS:
                return {}, ("Marcador variante '%s': un equipo tiene menos de %d partidos previos; se usa el método de "
                            "siempre." % (variante, P.BACKTEST_MIN_JUEGOS))
            out[tid] = ratings(hist, tid, fecha, config(variante))
        return out, f"Marcador calculado con la variante '{variante}' (ratings reconstruidos con partidos anteriores a hoy)."
    except Exception as e:      # noqa: BLE001 - nunca romper el análisis por esto
        return {}, f"No se pudo usar la variante '{variante}' del marcador ({type(e).__name__}); se usa el método de siempre."
