"""
Pruebas sin red: usan datos sintéticos y reemplazan las llamadas a nba_api / The Odds API.

    python -m unittest discover -s tests -v
"""
import math
import os
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _instalar_stubs_nba_api():
    """Si nba_api no está instalado, se simula para poder importar los módulos."""
    try:
        import nba_api  # noqa: F401
        return
    except ImportError:
        pass

    class _Players:
        def get_active_players(self):
            return []

        def find_players_by_full_name(self, nombre):
            return []

    nba_api = types.ModuleType("nba_api")
    stats = types.ModuleType("nba_api.stats")
    static = types.ModuleType("nba_api.stats.static")
    endpoints = types.ModuleType("nba_api.stats.endpoints")
    static.players = _Players()
    for nombre in ("playergamelog", "commonteamroster", "leaguedashteamstats", "scoreboardv3"):
        setattr(endpoints, nombre, types.SimpleNamespace())
    sys.modules.update({"nba_api": nba_api, "nba_api.stats": stats,
                        "nba_api.stats.static": static, "nba_api.stats.endpoints": endpoints})


_instalar_stubs_nba_api()

import parametros as P                      # noqa: E402
import edge_model as E                      # noqa: E402
import projection as PR                     # noqa: E402
import pick_log                             # noqa: E402
import odds_api                             # noqa: E402
import team_metrics                         # noqa: E402
import formato                              # noqa: E402
import capturar                             # noqa: E402
import backtest                             # noqa: E402
import injury_report                        # noqa: E402
import lineas_draftea                       # noqa: E402
import engine                               # noqa: E402
from utils import normalizar_nombre         # noqa: E402
from sin_calibracion import sin_calibracion  # noqa: E402


# ---------------------------------------------------------------------------
# Datos sintéticos
# ---------------------------------------------------------------------------
def hacer_df(n=40, pts=20.0, reb=8.0, ast=5.0, minutos=30.0, fga=15.0, pf=2.0,
             fecha_juego="2026-01-10", dias_ultimo=3, pts_por_rival=None):
    """Game log sintético, más reciente primero. Rivales alternan GSW / BOS."""
    ultimo = pd.to_datetime(fecha_juego) - pd.Timedelta(days=dias_ultimo)
    fechas = [ultimo - pd.Timedelta(days=2 * i) for i in range(n)]
    rivales = ["GSW" if i % 2 == 0 else "BOS" for i in range(n)]
    pts_lista = [(pts_por_rival or {}).get(r, pts) for r in rivales]
    return pd.DataFrame({
        "GAME_DATE": fechas,
        "MATCHUP": [f"LAL vs. {r}" if i % 3 else f"LAL @ {r}" for i, r in enumerate(rivales)],
        "MIN": [minutos] * n, "PTS": pts_lista, "REB": [reb] * n, "AST": [ast] * n,
        "FG3M": [2.0] * n, "STL": [1.0] * n, "BLK": [0.5] * n,
        "FGA": [fga] * n, "PF": [pf] * n,
    })


# ---------------------------------------------------------------------------
class TestEdgeModel(unittest.TestCase):
    def test_probabilidades_suman_uno_con_linea_media(self):
        for dist in ("normal", "conteo"):
            o, u, push = E.probabilidades(24.0, 6.0, 24.5, dist)
            self.assertAlmostEqual(o + u + push, 1.0, places=9)
            self.assertAlmostEqual(push, 0.0, places=9)

    def test_linea_entera_tiene_push(self):
        o, u, push = E.probabilidades(8.0, 3.0, 8.0, "conteo")
        self.assertGreater(push, 0.05)
        self.assertAlmostEqual(o + u + push, 1.0, places=9)

    def test_mas_media_mas_over(self):
        bajo = E.probabilidades(20, 6, 22.5, "normal")[0]
        alto = E.probabilidades(26, 6, 22.5, "normal")[0]
        self.assertGreater(alto, bajo)

    def test_poisson_conocido(self):
        # P(X<=2) con media 2 = e^-2 (1 + 2 + 2)
        self.assertAlmostEqual(E._cdf_conteo(2, 2.0, 2.0), math.exp(-2) * 5, places=6)

    def test_binomial_negativa_normalizada_y_media(self):
        media, var = 5.0, 12.0
        self.assertAlmostEqual(E._cdf_conteo(200, media, var), 1.0, places=6)
        # la media implícita de la pmf debe ser 'media'
        esperado = sum(1 - E._cdf_conteo(k, media, var) for k in range(0, 200))  # E[X] = sum_{k>=0} P(X > k)
        self.assertAlmostEqual(esperado, media, places=3)

    def test_quitar_vig(self):
        o, u = E.quitar_vig(1.91, 1.91)
        self.assertAlmostEqual(o, 0.5)
        self.assertAlmostEqual(o + u, 1.0)
        o, u = E.quitar_vig(1.50, 2.60)
        self.assertGreater(o, u)
        self.assertAlmostEqual(o + u, 1.0)

    def test_prob_equilibrio(self):
        self.assertAlmostEqual(E.prob_equilibrio(3.0, 2), 0.57735, places=4)

    def test_kelly_no_negativo(self):
        self.assertEqual(E.kelly(0.4, 1.91, 0.25), 0.0)
        self.assertGreater(E.kelly(0.65, 1.91, 0.25), 0.0)

    def test_evaluar_linea_con_precio_detecta_over(self):
        cand = E.evaluar_linea(media=30, sigma=6, linea=22.5, distribucion="normal",
                               precio_over=1.91, precio_under=1.91)
        self.assertEqual(cand["direccion"], "OVER")
        self.assertGreaterEqual(cand["edge"], P.EDGE_MIN)
        self.assertGreater(cand["ev"], 0)
        # la prob. final queda entre la justa y la del modelo (encogida hacia el mercado)
        self.assertGreater(cand["prob_final"], cand["prob_justa"])
        self.assertLess(cand["prob_final"], cand["prob_modelo"])

    def test_evaluar_linea_detecta_under(self):
        cand = E.evaluar_linea(15, 5, 22.5, "normal", 1.91, 1.91)
        self.assertEqual(cand["direccion"], "UNDER")

    def test_sin_valor_si_proyeccion_cerca_de_la_linea(self):
        self.assertIsNone(E.evaluar_linea(22.5, 6, 22.5, "normal", 1.91, 1.91))

    def test_sin_valor_si_el_mercado_ya_lo_pone_caro(self):
        # el modelo ve ventaja, pero la cuota del over es muy baja (mercado de acuerdo)
        self.assertIsNone(E.evaluar_linea(24.5, 6, 22.5, "normal", 1.25, 4.0))

    def test_evaluar_lados(self):
        cand = E.evaluar_lados({"A": 0.8, "B": 0.2}, {"A": 1.91, "B": 1.91})
        self.assertEqual(cand["direccion"], "A")
        self.assertIsNone(E.evaluar_lados({"A": 0.5, "B": 0.5}, {"A": 1.91, "B": 1.91}))

    def test_evaluar_umbral_de_un_lado(self):
        cand = E.evaluar_umbral(0.75, 1.89)
        self.assertEqual(cand["direccion"], "OVER")
        self.assertGreaterEqual(cand["edge"], P.EDGE_MIN)
        self.assertGreater(cand["ev"], 0)
        self.assertIsNone(E.evaluar_umbral(0.55, 1.89))      # no supera el equilibrio con margen
        self.assertIsNone(E.evaluar_umbral(0.90, 1.0))       # multiplicador inválido
        self.assertIsNone(E.evaluar_umbral(0.90, None))

    def test_media_implicita_reproduce_la_probabilidad(self):
        for dist, sigma, linea in (("normal", 7.0, 24.5), ("conteo", 3.2, 8.5)):
            for p in (0.35, 0.5, 0.7):
                mu = E.media_implicita(p, sigma, linea, dist)
                self.assertAlmostEqual(E.probabilidades(mu, sigma, linea, dist)[0], p, places=4)

    def test_escalera_over_baja_la_linea_hacia_el_lado_seguro(self):
        filas = E.escalera_multiplicadores(27.0, 7.5, 24.5, "normal", 0.50)        # paso = 2 puntos
        self.assertEqual([f["umbral"] for f in filas], [16.5, 18.5, 20.5, 22.5, 24.5, 26.5])
        mult = [f["mult_min"] for f in filas]
        self.assertEqual(mult, sorted(mult))                    # más alto el umbral, más debe pagar
        en_linea = filas[4]
        self.assertAlmostEqual(en_linea["p_mercado"], 0.50, places=3)    # anclada al casino en su línea
        self.assertGreater(en_linea["p_modelo"], 0.5)                    # el modelo ve más probable el over
        self.assertAlmostEqual(en_linea["mult_min"], (1 + P.EV_OBJETIVO_ESCALERA) / en_linea["p_final"], places=6)
        self.assertGreater(filas[0]["p_final"], 0.85)                    # 16.5+ es muy probable

    def test_escalera_under_sube_la_linea_hacia_el_lado_seguro(self):
        filas = E.escalera_multiplicadores(22.0, 7.5, 24.5, "normal", 0.50, lado="UNDER")
        self.assertEqual([f["umbral"] for f in filas], [32.5, 30.5, 28.5, 26.5, 24.5, 22.5])
        self.assertEqual({f["lado"] for f in filas}, {"UNDER"})
        mult = [f["mult_min"] for f in filas]
        self.assertEqual(mult, sorted(mult))                    # más cerca de la proyección, más debe pagar
        self.assertAlmostEqual(filas[4]["p_mercado"], 0.50, places=3)
        self.assertGreater(filas[4]["p_modelo"], 0.5)           # el modelo ve más probable el under

    def test_escalera_paso_pequeno_en_conteos_y_lineas_enteras(self):
        over = E.escalera_multiplicadores(9.5, 3.4, 8.0, "conteo", 0.50)        # over 8 == over 8.5, paso 1
        self.assertEqual([f["umbral"] for f in over], [4.5, 5.5, 6.5, 7.5, 8.5, 9.5])
        under = E.escalera_multiplicadores(6.5, 3.4, 8.0, "conteo", 0.50, lado="UNDER")   # under 8 == under 7.5
        self.assertEqual(under[4]["umbral"], 7.5)
        self.assertTrue(all(f["mult_min"] > 1 for f in over + under))
        cortos = E.escalera_multiplicadores(1.2, 1.1, 0.5, "conteo", 0.5)
        self.assertTrue(all(f["umbral"] > 0 for f in cortos))

    def test_sin_precio_exige_umbral_alto(self):
        self.assertIsNone(E.evaluar_linea(23, 6, 22.5, "normal"))
        cand = E.evaluar_linea(32, 6, 22.5, "normal")
        self.assertEqual(cand["direccion"], "OVER")
        self.assertIsNone(cand["precio"])
        self.assertGreaterEqual(cand["prob_final"], P.PROB_MIN_DRAFTEA)


# ---------------------------------------------------------------------------
@sin_calibracion()
class TestProyeccion(unittest.TestCase):
    FECHA = "2026-01-10"

    def proyectar(self, df=None, **kw):
        args = dict(df=df if df is not None else hacer_df(), mercado="player_points",
                    fecha=self.FECHA, rival="XXX", es_local=True)
        args.update(kw)
        return PR.proyectar_jugador(**args)

    def test_jugador_constante(self):
        r = self.proyectar()
        # 20 pts en 30 min, +1% por localía
        self.assertAlmostEqual(r["media"], 20.2, delta=0.1)
        self.assertEqual(r["minutos_proy"], 30.0)
        self.assertAlmostEqual(r["sigma"], P.SIGMA_PISO_REL * r["media"], delta=0.05)

    def test_localia(self):
        self.assertGreater(self.proyectar(es_local=True)["media"], self.proyectar(es_local=False)["media"])

    def test_back_to_back_baja_minutos_y_media(self):
        normal = self.proyectar()
        b2b = self.proyectar(df=hacer_df(dias_ultimo=1))
        self.assertTrue(b2b["back_to_back"])
        self.assertLess(b2b["minutos_proy"], normal["minutos_proy"])
        self.assertLess(b2b["media"], normal["media"])

    def test_defensa_debil_sube_puntos_pero_no_rebotes(self):
        base = self.proyectar(def_factor=1.0)["media"]
        debil = self.proyectar(def_factor=1.10)["media"]
        self.assertGreater(debil, base)
        reb_base = self.proyectar(mercado="player_rebounds", def_factor=1.0)["media"]
        reb_debil = self.proyectar(mercado="player_rebounds", def_factor=1.10)["media"]
        self.assertAlmostEqual(reb_base, reb_debil, places=6)

    def test_ritmo(self):
        self.assertGreater(self.proyectar(pace_factor=1.05)["media"], self.proyectar()["media"])

    def test_blowout_solo_penaliza_a_titulares(self):
        titular = self.proyectar(spread_abs=16, es_favorito=True)
        self.assertLess(titular["minutos_proy"], 30.0)
        underdog = self.proyectar(spread_abs=16, es_favorito=False)
        self.assertGreater(underdog["minutos_proy"], titular["minutos_proy"])
        suplente = self.proyectar(df=hacer_df(minutos=15, pf=1.0), spread_abs=16, es_favorito=True)
        self.assertEqual(suplente["minutos_proy"], 15.0)

    def test_flag_de_faltas(self):
        r = self.proyectar(df=hacer_df(pf=5.0))   # 6 faltas por 36 min
        self.assertTrue(r["minutes_restriction_flag"])
        self.assertLess(r["minutos_proy"], 30.0)
        self.assertFalse(self.proyectar()["minutes_restriction_flag"])

    def test_volumen_extra_solo_en_puntos(self):
        base = self.proyectar()["media"]
        self.assertAlmostEqual(self.proyectar(extra_puntos=3.0)["media"], base + 3.0, places=6)
        reb = self.proyectar(mercado="player_rebounds")["media"]
        self.assertAlmostEqual(self.proyectar(mercado="player_rebounds", extra_puntos=3.0)["media"], reb, places=6)

    def test_h2h_acotado_y_encogido(self):
        df = hacer_df(pts_por_rival={"GSW": 30.0, "BOS": 20.0})
        contra_gsw = self.proyectar(df=df, rival="GSW")["media"]
        contra_otro = self.proyectar(df=df, rival="XXX")["media"]
        self.assertAlmostEqual(contra_gsw / contra_otro, 1 + P.H2H_TOPE, places=3)

    def test_h2h_requiere_muestra_minima(self):
        df = hacer_df(pts_por_rival={"GSW": 30.0, "BOS": 20.0})
        a = self.proyectar(df=df, rival="XXX")["media"]
        b = self.proyectar(df=df, rival="ZZZ")["media"]
        self.assertAlmostEqual(a, b, places=6)

    def test_combinados_suman_las_estadisticas(self):
        pra = self.proyectar(mercado="player_points_rebounds_assists")["media"]
        pa = self.proyectar(mercado="player_points_assists")["media"]
        ra = self.proyectar(mercado="player_rebounds_assists")["media"]
        self.assertAlmostEqual(pra, (20 + 8 + 5) * 1.01, delta=0.4)
        self.assertAlmostEqual(pa, (20 + 5) * 1.01, delta=0.4)
        self.assertAlmostEqual(ra, (8 + 5) * 1.01, delta=0.4)

    def test_volumen_liberado_solo_en_combinados_con_puntos(self):
        for mercado, suma in (("player_points_rebounds_assists", True), ("player_points_assists", True),
                              ("player_rebounds_assists", False)):
            base = self.proyectar(mercado=mercado)["media"]
            extra = self.proyectar(mercado=mercado, extra_puntos=3.0)["media"]
            self.assertAlmostEqual(extra - base, 3.0 if suma else 0.0, places=6)

    def test_limite_de_minutos(self):
        libre = self.proyectar()
        r = self.proyectar(minutos_max=16)
        self.assertEqual(r["minutos_proy"], 16.0)
        self.assertAlmostEqual(r["media"], libre["media"] * 16 / 30, delta=0.1)
        self.assertTrue(any("Límite de minutos" in f for f in r["flags"]))
        # un límite por encima de lo proyectado no cambia nada
        self.assertEqual(self.proyectar(minutos_max=40)["media"], libre["media"])

    def test_muestra_insuficiente(self):
        self.assertIsNone(self.proyectar(df=hacer_df(n=3)))

    def test_hot_streak(self):
        df = hacer_df()
        df.loc[:4, "PTS"] = 30.0   # últimos 5 muy por encima
        self.assertTrue(self.proyectar(df=df)["is_hot_streak"])
        self.assertFalse(self.proyectar()["is_hot_streak"])

    def test_forma_reciente_pesa_mas(self):
        df = hacer_df()
        df.loc[:9, "PTS"] = 30.0
        self.assertGreater(self.proyectar(df=df)["media"], 20.2 + 2)

    def test_conteo_tiene_sobredispersion_minima(self):
        r = self.proyectar(mercado="player_rebounds")
        self.assertGreaterEqual(r["sigma"] ** 2, r["media"] * P.SOBREDISPERSION_MIN - 0.05)  # tolerancia de redondeo


# ---------------------------------------------------------------------------
class TestMarcador(unittest.TestCase):
    def test_localia_no_infla_el_total(self):
        r = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115)
        self.assertAlmostEqual(r["margen_local"], team_metrics.HOME_COURT_ADVANTAGE, places=1)
        self.assertAlmostEqual(r["total"], 230.0, places=1)

    def test_valor_en_total_y_spread(self):
        r = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115, linea_total_vegas=220, spread_vegas=-1.0)
        self.assertEqual(r["valor_total"], "OVER")
        self.assertEqual(r["valor_spread"], None)       # 2.5 vs 1.0: dentro del colchón
        r = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115, spread_vegas=-8.0)
        self.assertEqual(r["valor_spread"], "VISITANTE")  # Vegas pide mucho más al local
        r = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115, spread_vegas=3.0)
        self.assertEqual(r["valor_spread"], "LOCAL")


# ---------------------------------------------------------------------------
class TestOdds(unittest.TestCase):
    def respuesta_falsa(self, url, params):
        if url.endswith("/events"):
            return [{"id": "ev1", "home_team": "Los Angeles Lakers", "away_team": "Golden State Warriors"}]

        def prop(jugador, punto, over, under):
            return [{"name": "Over", "description": jugador, "point": punto, "price": over},
                    {"name": "Under", "description": jugador, "point": punto, "price": under}]

        return {"bookmakers": [
            {"markets": [
                {"key": "player_points", "outcomes": prop("Luka Dončić", 28.5, 1.90, 1.90)},
                {"key": "totals", "outcomes": [{"name": "Over", "point": 224.5}, {"name": "Under", "point": 224.5}]},
                {"key": "spreads", "outcomes": [{"name": "Los Angeles Lakers", "point": -3.5},
                                                {"name": "Golden State Warriors", "point": 3.5}]}]},
            {"markets": [
                {"key": "player_points", "outcomes": prop("Luka Dončić", 28.5, 1.95, 1.85)},
                {"key": "totals", "outcomes": [{"name": "Over", "point": 225.5}]}]},
            {"markets": [
                {"key": "player_points", "outcomes": prop("Luka Dončić", 29.5, 1.80, 2.00)},
                {"key": "totals", "outcomes": [{"name": "Over", "point": 224.5}]}]},
        ]}

    def test_parseo(self):
        with mock.patch.object(odds_api, "_get", side_effect=self.respuesta_falsa):
            jugadores, partido = odds_api.obtener_lineas_partido("GSW", "LAL")
        datos = jugadores["Luka Dončić"]["mercados"]["player_points"]
        self.assertEqual(datos["linea"], 28.5)           # línea de consenso realmente publicada
        self.assertEqual(datos["n_casas"], 2)            # solo las que publican 28.5
        self.assertEqual(datos["n_casas_total"], 3)
        self.assertAlmostEqual(datos["over"], 1.925)
        self.assertAlmostEqual(datos["under"], 1.875)
        self.assertEqual(partido["total"], 224.5)
        self.assertEqual(partido["spread_local"], -3.5)

    def test_partido_inexistente(self):
        with mock.patch.object(odds_api, "_get", side_effect=self.respuesta_falsa):
            self.assertEqual(odds_api.obtener_lineas_partido("BOS", "LAL"), ({}, {}))

    def test_alias_sin_mapa(self):
        with mock.patch.object(odds_api, "_get", side_effect=self.respuesta_falsa):
            self.assertEqual(odds_api.obtener_lineas_partido("XXX", "LAL"), ({}, {}))

    def test_falla_de_api(self):
        with mock.patch.object(odds_api, "_get", return_value=None):
            self.assertEqual(odds_api.obtener_lineas_partido("GSW", "LAL"), ({}, {}))


# ---------------------------------------------------------------------------
class TestNombres(unittest.TestCase):
    def test_normalizacion(self):
        self.assertEqual(normalizar_nombre("Luka Dončić"), normalizar_nombre("Luka Doncic"))
        self.assertEqual(normalizar_nombre("Jaren Jackson Jr."), normalizar_nombre("Jaren Jackson"))
        self.assertEqual(normalizar_nombre("Shai Gilgeous-Alexander"), "shai gilgeous alexander")


# ---------------------------------------------------------------------------
# Motor completo con datos falsos
# ---------------------------------------------------------------------------
FECHA_PARTIDO = "2026-01-10"
JUEGO = {"awayId": 1, "awayAlias": "GSW", "homeId": 2, "homeAlias": "LAL", "status": "7:30 pm"}

# nombre -> (id, equipo_id, kwargs del game log)
JUGADORES = {
    "Home Star":    (101, 2, dict(pts=30.0, fga=22.0)),
    "Home Scorer":  (102, 2, dict(pts=25.0, fga=17.0)),
    "Home Big":     (103, 2, dict(pts=12.0, reb=12.0, fga=8.0)),
    "Away Guard":   (201, 1, dict(pts=24.0, fga=18.0, ast=9.0)),
    "Away Wing":    (202, 1, dict(pts=15.0, fga=11.0)),
}


def lineas_casino_falsas():
    def merc(linea, over=1.91, under=1.91):
        return {"linea": linea, "over": over, "under": under, "n_casas": 4, "n_casas_total": 5}
    return ({
        "Home Scorer": {"porcentaje_absorcion": 0.15, "mercados": {"player_points": merc(19.5)}},
        "Home Big": {"porcentaje_absorcion": 0.15, "mercados": {"player_rebounds": merc(9.5)}},
        "Away Guard": {"porcentaje_absorcion": 0.15,
                       "mercados": {"player_points": merc(24.5), "player_assists": merc(7.5)}},
        "Away Wing": {"porcentaje_absorcion": 0.15, "mercados": {"player_points": merc(15.5)}},
    }, {"total": 224.5, "spread_local": -3.5})


@sin_calibracion()
class TestMotorCompleto(unittest.TestCase):
    def aplicar_parches(self, reporte=None, draftea=None):
        dfs = {pid: hacer_df(fecha_juego=FECHA_PARTIDO, **kw) for _, (pid, _, kw) in JUGADORES.items()}
        ids = {normalizar_nombre(n): pid for n, (pid, _, _) in JUGADORES.items()}
        rosters = {eq: [{"nombre": n, "estatus": "ACTIVE"} for n, (_, e, _) in JUGADORES.items() if e == eq]
                   for eq in (1, 2)}
        metricas = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}   # (def, off, pace)
        ctx = {"def_media": 115.0, "def_std": 3.0, "off_media": 115.0, "pace_media": 100.0, "pace_std": 1.5}

        parches = [
            mock.patch.object(engine, "obtener_lineas_partido", return_value=lineas_casino_falsas()),
            mock.patch.object(engine, "contexto_liga", return_value=ctx),
            mock.patch.object(engine, "evaluar_defensa_equipo", side_effect=lambda i, a, s: metricas[i]),
            mock.patch.object(engine, "evaluar_debilidad_defensiva",
                              return_value=("PERÍMETRO DÉBIL", {"2p_pct": 55.0, "3p_pct": 38.0})),
            mock.patch.object(engine, "get_team_roster", side_effect=lambda i, season=None: rosters[i]),
            mock.patch.object(engine, "get_player_id", side_effect=lambda n: ids.get(normalizar_nombre(n))),
            mock.patch.object(engine, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]),
            mock.patch.object(engine, "cargar_limites", return_value={}),
            mock.patch.object(engine, "cargar_partidos", return_value={}),
            mock.patch.object(engine, "cargar_reporte",
                              return_value=({normalizar_nombre(k): v for k, v in (reporte or {}).items()}, "2026-01-09 20:00")),
            mock.patch.object(engine, "cargar_draftea",
                              return_value={normalizar_nombre(k): v for k, v in (draftea or {}).items()}),
        ]
        for p in parches:
            p.start()
            self.addCleanup(p.stop)

    def test_flujo_completo_encuentra_valor_y_arma_parlay(self):
        self.aplicar_parches()
        res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")

        self.assertIsNotNone(res["proyeccion"])
        self.assertEqual(res["lineas_partido"]["total"], 224.5)
        self.assertGreater(res["jugadores_analizados"], 0)

        picks = {(p["jugador"], p["mercado"]): p for p in res["picks"]}
        # Home Scorer: proyecta ~25 contra línea 19.5 -> OVER claro
        self.assertEqual(picks[("Home Scorer", "player_points")]["direccion"], "OVER")
        # Home Big: 12 reb contra 9.5 -> OVER
        self.assertEqual(picks[("Home Big", "player_rebounds")]["direccion"], "OVER")
        # Away Wing: 15 pts contra 15.5 -> sin valor
        self.assertNotIn(("Away Wing", "player_points"), picks)
        # Todos los picks de casino traen precio, edge y EV positivos
        for p in res["picks"]:
            self.assertEqual(p["fuente"], "Oficial")
            self.assertGreater(p["ev"], 0)
            self.assertGreaterEqual(p["edge"], P.EDGE_MIN)

        parlay = res["parlays"]["Oficial"]
        self.assertLessEqual(len(parlay["piernas"]), P.MAX_PIERNAS_PARLAY)
        nombres = [p["jugador"] for p in parlay["piernas"]]
        self.assertEqual(len(nombres), len(set(nombres)))      # una pierna por jugador
        self.assertGreater(parlay["prob_conjunta"], 0)

        texto = formato.a_texto(res)
        self.assertIn("PARLAY SUGERIDO", texto)
        self.assertIn("Home Scorer", texto)

    def test_evalua_todos_los_mercados_no_solo_uno_por_partido(self):
        self.aplicar_parches()
        res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")
        mercados = {p["mercado"] for p in res["picks"]}
        self.assertGreaterEqual(len(mercados), 2)

    def test_lesion_libera_volumen_solo_para_draftea(self):
        draftea = {"Home Scorer": {"player_points": 19.5}}
        self.aplicar_parches(reporte={"Home Star": "OUT"}, draftea=draftea)
        res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")

        self.assertEqual(len(res["lesiones"]), 1)
        self.assertEqual(res["lesiones"][0]["jugador"], "Home Star")
        self.assertGreater(res["lesiones"][0]["tiros_liberados"], 0)
        # La estrella lesionada no aparece en los picks
        self.assertNotIn("Home Star", {p["jugador"] for p in res["picks"]})

        oficial = next(p for p in res["picks"] if p["jugador"] == "Home Scorer" and p["fuente"] == "Oficial")
        draf = next(p for p in res["picks"] if p["jugador"] == "Home Scorer" and p["fuente"] == "Draftea")
        self.assertGreater(draf["proyeccion"], oficial["proyeccion"])   # el extra solo va a Draftea
        extra = draf["proyeccion"] - oficial["proyeccion"]
        self.assertLessEqual(extra, P.EXTRA_PUNTOS_MAX + 0.01)           # con tope
        self.assertLess(extra, 6.0)                                       # y moderado (antes salían +16)
        self.assertNotIn("Draftea", res["parlays"])   # una sola pierna de Draftea: no hay parlay

    def test_escalera_en_jugadas_over_de_casino(self):
        self.aplicar_parches()
        res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")
        overs = [p for p in res["picks"] if p["fuente"] == "Oficial" and p["direccion"] == "OVER"]
        self.assertTrue(overs)
        for p in overs:
            self.assertEqual(len(p["escalera"]), len(P.ESCALERA_PASOS))
            self.assertTrue(all(e["lado"] == "OVER" for e in p["escalera"]))
        self.assertIn("En Draftea debería pagar al menos", formato.a_texto(res))

    def test_under_de_casino_tambien_lleva_escalera(self):
        self.aplicar_parches()
        with mock.patch.object(engine, "cargar_limites", return_value={"home scorer": 12.0}):
            res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")
        under = next(p for p in res["picks"] if p["jugador"] == "Home Scorer")
        self.assertEqual(under["direccion"], "UNDER")
        self.assertEqual(len(under["escalera"]), len(P.ESCALERA_PASOS))
        self.assertTrue(all(e["lado"] == "UNDER" for e in under["escalera"]))
        texto = formato.a_texto(res)
        self.assertIn("menos de", texto)
        self.assertNotIn("quizá no se pueda ejecutar", texto)

    def analizar_sin_casino(self, draftea=None, partidos=None):
        self.aplicar_parches(draftea=draftea)
        with mock.patch.object(engine, "obtener_lineas_partido", return_value=({}, {})), \
                mock.patch.object(engine, "cargar_partidos", return_value=partidos or {}):
            return engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")

    def test_umbrales_de_draftea_con_multiplicador(self):
        draftea = {"Home Scorer": {"player_points": [{"linea": 19.5, "precio": 1.80},
                                                     {"linea": 22.5, "precio": 2.40}]}}
        res = self.analizar_sin_casino(draftea)
        picks = [p for p in res["picks"] if p["jugador"] == "Home Scorer"]
        self.assertEqual(len(picks), 1)                       # de varios umbrales, solo el mejor
        p = picks[0]
        self.assertEqual((p["fuente"], p["direccion"], p["linea"], p["precio"]), ("Draftea", "OVER", 19.5, 1.80))
        self.assertGreater(p["ev"], 0)
        self.assertIn("cuota 1.80", formato.a_texto(res))

    def test_umbral_entero_se_trata_como_mayor_o_igual(self):
        res = self.analizar_sin_casino({"Home Scorer": {"player_points": [{"linea": 20, "precio": 1.80}]}})
        self.assertEqual(res["picks"][0]["linea"], 19.5)      # "20+" == "mayor que 19.5"

    def test_combinados_pra(self):
        draftea = {"Home Scorer": {"player_points_rebounds_assists": [{"linea": 25.5, "precio": 1.90}]}}
        res = self.analizar_sin_casino(draftea)
        p = res["picks"][0]
        self.assertEqual(p["mercado"], "player_points_rebounds_assists")
        self.assertEqual(p["mercado_nombre"], "Pts+Reb+Ast")
        self.assertEqual(p["direccion"], "OVER")

    def test_formato_viejo_sin_multiplicador_sigue_funcionando(self):
        res = self.analizar_sin_casino({"Home Scorer": {"player_points": 19.5}})
        self.assertIsNone(res["picks"][0]["precio"])

    def test_lineas_de_partido_de_draftea(self):
        partidos = {"GSW@LAL": {"gana": {"visitante": 1.90, "local": 1.95},
                                "spread": {"linea_visitante": -9.5, "visitante": 1.90, "local": 1.90},
                                "total": {"linea": 215.5, "over": 1.90, "under": 1.90}}}
        res = self.analizar_sin_casino(partidos=partidos)
        por_mercado = {p["mercado"]: p for p in res["picks_partido"]}

        self.assertTrue(res["draftea_partido_capturado"])
        self.assertEqual(por_mercado["game_total"]["direccion"], "OVER")      # modelo 230 vs línea 215.5
        self.assertEqual(por_mercado["game_spread"]["direccion"], "LOCAL")    # cubre +9.5
        self.assertEqual(por_mercado["game_spread"]["linea"], 9.5)
        self.assertNotIn("game_ml", por_mercado)                              # sin ventaja
        self.assertIn("JUGADAS DE PARTIDO", formato.a_texto(res))

    def test_lineas_de_partido_mal_formadas_no_rompen(self):
        res = self.analizar_sin_casino(partidos={"GSW@LAL": {"total": {"linea": 215.5}}})
        self.assertEqual(res["picks_partido"], [])

    def test_limite_de_minutos_en_el_motor(self):
        self.aplicar_parches()
        with mock.patch.object(engine, "cargar_limites", return_value={"home scorer": 12.0}):
            res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")
        pick = next(p for p in res["picks"] if p["jugador"] == "Home Scorer")
        self.assertEqual(pick["direccion"], "UNDER")          # con 12 min no llega a 19.5
        self.assertTrue(any("Límite de minutos" in f for f in pick["flags"]))

    def test_questionable_libera_la_mitad_que_out(self):
        self.aplicar_parches(reporte={"Home Star": "OUT"})
        out = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")["lesiones"][0]["tiros_liberados"]
        mock.patch.stopall()
        self.aplicar_parches(reporte={"Home Star": "QUESTIONABLE"})
        q = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")["lesiones"][0]["tiros_liberados"]
        self.assertAlmostEqual(q, out / 2, delta=0.1)

    def test_sin_lineas_solo_proyecta_marcador(self):
        self.aplicar_parches()
        with mock.patch.object(engine, "obtener_lineas_partido", return_value=({}, {})):
            res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26", total_manual=221.5)
        self.assertEqual(res["picks"], [])
        self.assertEqual(res["lineas_partido"]["total"], 221.5)   # el total manual entra como respaldo
        self.assertTrue(any("líneas" in a for a in res["avisos"]))
        self.assertIn("No había líneas", formato.a_texto(res))

    def test_picks_de_draftea_sin_precio(self):
        draftea = {"Home Scorer": {"player_points": 19.5}, "Away Guard": {"player_assists": 6.5}}
        self.aplicar_parches(draftea=draftea)
        with mock.patch.object(engine, "obtener_lineas_partido", return_value=({}, {})):
            res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, "2025-26")
        self.assertTrue(res["picks"])
        for p in res["picks"]:
            self.assertEqual(p["fuente"], "Draftea")
            self.assertIsNone(p["precio"])
            self.assertGreaterEqual(p["prob_final"], P.PROB_MIN_DRAFTEA)


ACTIVOS = {normalizar_nombre(n): n for n in
           ["Grant Williams", "Jalen Williams", "Jaylin Williams", "Kon Knueppel", "Luka Dončić",
            "Mikal Bridges", "Miles Bridges", "Shai Gilgeous-Alexander"]}


class TestCapturar(unittest.TestCase):
    def resolver(self, nombre, respuesta="s"):
        with mock.patch.object(capturar, "_jugadores_activos", return_value=ACTIVOS), \
                mock.patch("builtins.input", return_value=respuesta), \
                mock.patch("builtins.print"):
            return capturar.resolver_nombre(nombre)

    def test_nombre_exacto_devuelve_el_oficial_con_acentos(self):
        self.assertEqual(self.resolver("luka doncic"), "Luka Dončić")

    def test_inicial_y_apellido_unico_pide_confirmacion(self):
        self.assertEqual(self.resolver("G Williams"), "Grant Williams")
        self.assertEqual(self.resolver("K Knueppel"), "Kon Knueppel")

    def test_confirmacion_negativa_no_guarda(self):
        self.assertIsNone(self.resolver("G Williams", respuesta="n"))

    def test_ambiguo_no_adivina(self):
        self.assertIsNone(self.resolver("J Williams"))   # Jalen o Jaylin
        self.assertIsNone(self.resolver("Williams"))

    def test_error_de_tipeo_se_sugiere(self):
        self.assertEqual(self.resolver("Kon Knueppell"), "Kon Knueppel")

    def test_desconocido_se_guarda_tal_cual(self):
        self.assertEqual(self.resolver("Fulano Inexistente"), "Fulano Inexistente")

    def test_sin_lista_local_se_guarda_tal_cual(self):
        with mock.patch.object(capturar, "_jugadores_activos", return_value={}):
            self.assertEqual(capturar.resolver_nombre("G Williams"), "G Williams")


class TestReporteLesiones(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)   # que no exista: se crea al guardar
        patcher = mock.patch.object(injury_report, "ARCHIVO", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

    def test_lesiones_y_limites_conviven_y_se_limpian_juntos(self):
        injury_report.set_injury_status("Luka Dončić", "OUT")
        injury_report.set_limite_minutos("Anthony Edwards", 16)
        reporte, _ = injury_report.cargar_reporte()
        self.assertEqual(injury_report.check_injury_status("Luka Doncic", reporte), "OUT")
        self.assertEqual(injury_report.cargar_limites(), {"anthony edwards": 16.0})

        injury_report.set_injury_status("Luka Doncic", "ACTIVE")       # quitar lesión no borra límites
        self.assertEqual(injury_report.listar_reporte(), {})
        self.assertEqual(injury_report.cargar_limites(), {"anthony edwards": 16.0})

        injury_report.set_limite_minutos("anthony edwards", None)
        self.assertEqual(injury_report.cargar_limites(), {})

        injury_report.set_limite_minutos("A B", 20)
        injury_report.set_injury_status("C D", "OUT")
        injury_report.limpiar_reporte()
        self.assertEqual(injury_report.cargar_limites(), {})
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_limite_invalido(self):
        with self.assertRaises(ValueError):
            injury_report.set_limite_minutos("A B", 0)
        with self.assertRaises(ValueError):
            injury_report.set_limite_minutos("A B", 60)

    def test_archivo_viejo_sin_minutos_sigue_funcionando(self):
        with open(self.tmp.name, "w", encoding="utf-8") as f:
            f.write('{"actualizado": "x", "reportes": {"A B": "OUT"}}')
        self.assertEqual(injury_report.cargar_limites(), {})
        self.assertEqual(injury_report.listar_reporte(), {"A B": "OUT"})


def parchar_archivos_draftea(caso):
    d = tempfile.mkdtemp()
    for modulo, nombre, ruta in ((lineas_draftea, "ARCHIVO", f"{d}/l.json"),
                                 (lineas_draftea, "ARCHIVO_PARTIDOS", f"{d}/p.json"),
                                 (injury_report, "ARCHIVO", f"{d}/i.json")):
        p = mock.patch.object(modulo, nombre, ruta)
        p.start()
        caso.addCleanup(p.stop)


class TestLineasDraftea(unittest.TestCase):
    def setUp(self):
        parchar_archivos_draftea(self)

    def test_normalizar_formatos(self):
        n = lineas_draftea.normalizar_umbrales
        self.assertEqual(n(24.5), [{"linea": 24.5, "precio": None}])
        self.assertEqual(n({"linea": 23.5, "precio": 1.89}), [{"linea": 23.5, "precio": 1.89}])
        self.assertEqual([u["linea"] for u in n([{"linea": 24.5, "precio": 2.1}, 19.5])], [19.5, 24.5])
        self.assertEqual(n("basura"), [])
        self.assertEqual(n([{"sin_linea": 1}]), [])

    def test_varios_umbrales_y_actualizacion(self):
        lineas_draftea.guardar_linea("Anthony Edwards", "pra", 23.5, 1.89)
        lineas_draftea.guardar_linea("anthony edwards", "PRA", 24.5, 2.11)
        lineas_draftea.guardar_linea("Anthony Edwards", "pra", 23.5, 1.95)   # actualiza el mismo umbral
        datos = lineas_draftea.cargar()
        self.assertEqual(list(datos), ["Anthony Edwards"])
        umbrales = lineas_draftea.normalizar_umbrales(datos["Anthony Edwards"]["player_points_rebounds_assists"])
        self.assertEqual(umbrales, [{"linea": 23.5, "precio": 1.95}, {"linea": 24.5, "precio": 2.11}])

    def test_validaciones_de_jugador(self):
        with self.assertRaises(ValueError):
            lineas_draftea.guardar_linea("A B", "volteretas", 3)
        with self.assertRaises(ValueError):
            lineas_draftea.guardar_linea("A B", "pra", 23.5, 1.0)

    def test_partidos(self):
        lineas_draftea.guardar_partido("min", "ind", "gana", [1.70, 2.16])
        lineas_draftea.guardar_partido("MIN", "IND", "spread", [-2.5, 1.90, 1.90])
        lineas_draftea.guardar_partido("MIN", "IND", "total", ["237.5", "1.90", "1.90"])
        d = lineas_draftea.cargar_partidos()["MIN@IND"]
        self.assertEqual(d["gana"], {"visitante": 1.70, "local": 2.16})
        self.assertEqual(d["spread"], {"linea_visitante": -2.5, "visitante": 1.90, "local": 1.90})
        self.assertEqual(d["total"], {"linea": 237.5, "over": 1.90, "under": 1.90})

    def test_validaciones_de_partido(self):
        for tipo, valores in (("gana", [1.7]), ("spread", [-2.5, 1.9]), ("total", [237.5, 1.9]),
                              ("total", [237.5, 1.0, 1.9]), ("total", ["a", 1.9, 1.9]), ("raro", [1, 2])):
            with self.assertRaises(ValueError):
                lineas_draftea.guardar_partido("MIN", "IND", tipo, valores)

    def test_limpiar_borra_jugadores_y_partidos(self):
        lineas_draftea.guardar_linea("A B", "puntos", 20.5)
        lineas_draftea.guardar_partido("MIN", "IND", "gana", [1.7, 2.1])
        lineas_draftea.limpiar()
        self.assertEqual(lineas_draftea.cargar(), {})
        self.assertEqual(lineas_draftea.cargar_partidos(), {})


class TestCapturarDraftea(unittest.TestCase):
    def setUp(self):
        parchar_archivos_draftea(self)
        for p in (mock.patch.object(capturar, "_jugadores_activos", return_value={}),
                  mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)

    def test_linea_con_multiplicador_y_coma_decimal(self):
        capturar.cmd_linea(["Anthony Edwards", "pra", "23,5", "1.89"])
        capturar.cmd_linea(["Anthony Davis", "rebotes", "11.5"])
        datos = lineas_draftea.cargar()
        self.assertEqual(datos["Anthony Edwards"]["player_points_rebounds_assists"], [{"linea": 23.5, "precio": 1.89}])
        self.assertEqual(datos["Anthony Davis"]["player_rebounds"], [{"linea": 11.5}])

    def test_linea_invalida(self):
        for args in (["A B", "pra"], ["A B", "pra", "abc"], ["A B", "pra", "23.5", "0.9"], ["A B", "xyz", "23.5"]):
            with self.assertRaises(SystemExit):
                capturar.cmd_linea(args)

    def test_partido(self):
        capturar.cmd_partido(["min", "ind", "total", "237,5", "1.90", "1.90"])
        self.assertEqual(lineas_draftea.cargar_partidos()["MIN@IND"]["total"]["linea"], 237.5)
        for args in (["XXX", "IND", "gana", "1.7", "2.1"], ["MIN", "IND", "raro", "1", "2"], ["MIN", "IND", "gana"]):
            with self.assertRaises(SystemExit):
                capturar.cmd_partido(args)

    def test_ver_muestra_todo_sin_fallar(self):
        capturar.cmd_linea(["Anthony Edwards", "pra", "23.5", "1.89"])
        capturar.cmd_partido(["MIN", "IND", "gana", "1.70", "2.16"])
        capturar.cmd_partido(["MIN", "IND", "spread", "-2.5", "1.90", "1.90"])
        capturar.cmd_partido(["MIN", "IND", "total", "237.5", "1.90", "1.90"])
        injury_report.set_injury_status("Joel Embiid", "OUT")
        injury_report.set_limite_minutos("Anthony Edwards", 16)
        capturar.cmd_ver([])


class TestBot(unittest.TestCase):
    """El bot con un TeleBot falso: se llaman los manejadores directamente."""

    @classmethod
    def setUpClass(cls):
        os.environ["TELEGRAM_TOKEN"] = "123456:TOKEN_DE_PRUEBA"
        try:
            import telebot  # noqa: F401
        except ImportError:
            class _Falso:
                def __init__(self, *a, **k): pass
                def message_handler(self, **k): return lambda f: f
                def register_next_step_handler(self, *a, **k): pass
            sys.modules["telebot"] = types.SimpleNamespace(TeleBot=_Falso)
        import telegram_bot
        cls.tb = telegram_bot

    def setUp(self):
        parchar_archivos_draftea(self)
        self.enviados = []
        outer = self

        class Bot:
            def reply_to(self, m, texto): outer.enviados.append(texto)
            def send_message(self, chat, texto): outer.enviados.append(texto)
        for p in (mock.patch.object(self.tb, "bot", Bot()), mock.patch.object(self.tb, "PERMITIDOS", {42})):
            p.start()
            self.addCleanup(p.stop)

    def msg(self, texto, chat=42):
        return types.SimpleNamespace(text=texto, chat=types.SimpleNamespace(id=chat))

    def test_no_autorizado(self):
        self.tb.cmd_lesion(self.msg("/lesion A B OUT", chat=99))
        self.assertIn("No autorizado", self.enviados[0])
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_lesion_y_minutos(self):
        self.tb.cmd_lesion(self.msg("/lesion Joel Embiid OUT"))
        self.tb.cmd_minutos(self.msg("/minutos Anthony Edwards 16"))
        self.assertEqual(injury_report.listar_reporte(), {"Joel Embiid": "OUT"})
        self.assertEqual(injury_report.listar_limites(), {"Anthony Edwards": 16.0})
        self.tb.cmd_minutos(self.msg("/minutos Anthony Edwards quitar"))
        self.assertEqual(injury_report.listar_limites(), {})
        self.enviados.clear()
        self.tb.cmd_minutos(self.msg("/minutos Anthony Edwards mucho"))
        self.assertIn("🔴", self.enviados[0])

    def test_linea_con_y_sin_multiplicador(self):
        self.tb.cmd_linea(self.msg("/linea Anthony Edwards pra 23.5 1.89"))
        self.tb.cmd_linea(self.msg("/linea Anthony Davis rebotes 11,5"))
        self.tb.cmd_linea(self.msg("/linea Giannis pra 30.5 1.95"))          # nombre de una palabra
        d = lineas_draftea.cargar()
        self.assertEqual(d["Anthony Edwards"]["player_points_rebounds_assists"], [{"linea": 23.5, "precio": 1.89}])
        self.assertEqual(d["Anthony Davis"]["player_rebounds"], [{"linea": 11.5}])
        self.assertEqual(d["Giannis"]["player_points_rebounds_assists"], [{"linea": 30.5, "precio": 1.95}])
        self.enviados.clear()
        self.tb.cmd_linea(self.msg("/linea Anthony Davis robos"))
        self.assertIn("Uso", self.enviados[0])

    def test_partido_y_lineas(self):
        self.tb.cmd_partido(self.msg("/partido MIN IND total 237.5 1.90 1.90"))
        self.assertEqual(lineas_draftea.cargar_partidos()["MIN@IND"]["total"]["linea"], 237.5)
        self.enviados.clear()
        self.tb.cmd_partido(self.msg("/partido XXX IND gana 1.7 2.1"))
        self.assertIn("🔴", self.enviados[0])
        self.enviados.clear()
        self.tb.cmd_lineas(self.msg("/lineas"))
        self.assertIn("MIN@IND total", self.enviados[0])


def logs_sinteticos(seed, media_pts=20.0):
    """Dos temporadas: 2024-25 (previa) y 2025-26 (objetivo), 70 partidos cada una."""
    rng = np.random.default_rng(seed)
    filas = []
    for inicio in ("2024-11-01", "2025-11-01"):
        for i in range(70):
            filas.append({
                "GAME_DATE": pd.Timestamp(inicio) + pd.Timedelta(days=2 * i),
                "MATCHUP": "LAL vs. GSW" if i % 2 else "LAL @ BOS", "MIN": 30.0,
                "PTS": max(0.0, rng.normal(media_pts, 0.3 * media_pts)), "REB": float(rng.poisson(8)),
                "AST": float(rng.poisson(5)), "FG3M": 2.0, "STL": 1.0, "BLK": 0.5, "FGA": 15.0, "PF": 2.0})
    return pd.DataFrame(filas)


class TestBacktest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.filas, cls.calib = [], []
        for seed in range(5):
            backtest.evaluar_jugador(logs_sinteticos(seed, media_pts=15 + seed), "2025-26",
                                     filas=cls.filas, calib=cls.calib)
        cls.df = pd.DataFrame(cls.filas)

    def test_solo_evalua_partidos_de_la_temporada_objetivo(self):
        self.assertGreater(len(self.filas), 0)
        self.assertTrue((self.df["fecha"] >= pd.Timestamp("2025-09-01")).all())
        self.assertEqual(len(self.df), 5 * 70 * len(backtest.MERCADOS_BACKTEST))

    def test_no_usa_datos_futuros(self):
        base = logs_sinteticos(3)
        alterado = base.copy()
        ultimo = alterado["GAME_DATE"].idxmax()
        alterado.loc[ultimo, ["PTS", "REB", "AST"]] = [999.0, 999.0, 999.0]   # el resultado cambia...
        a, _ = backtest.evaluar_jugador(base, "2025-26")
        b, _ = backtest.evaluar_jugador(alterado, "2025-26")
        fecha = base["GAME_DATE"].max()
        pa = {f["mercado"]: f["pred"] for f in a if f["fecha"] == fecha}
        pb = {f["mercado"]: f["pred"] for f in b if f["fecha"] == fecha}
        self.assertEqual(pa, pb)                              # ...pero lo proyectado antes no

    def test_modelo_supera_al_promedio_de_5_en_datos_estables(self):
        d = self.df[self.df["mercado"] == "player_points"]
        self.assertLess((d["pred"] - d["real"]).abs().mean(), (d["base5"] - d["real"]).abs().mean())

    def test_calibracion_razonable(self):
        c = pd.DataFrame(self.calib)
        revisados = 0
        for lo, hi in ((0.1, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 0.9)):
            t = c[(c["p_over"] >= lo) & (c["p_over"] < hi)]
            if len(t) >= 200:
                revisados += 1
                self.assertAlmostEqual(t["p_over"].mean(), t["acierto"].mean(), delta=0.08)
        self.assertGreaterEqual(revisados, 3)

    def test_resumen(self):
        texto = backtest.resumir(self.filas, self.calib)
        for esperado in ("MAE", "Calibración", "Puntos", "Pts+Reb+Ast", "sesgo"):
            self.assertIn(esperado, texto)
        self.assertEqual(backtest.resumir([], []), "Sin datos suficientes para el backtest.")


class TestFormato(unittest.TestCase):
    def test_dividir_mensaje_respeta_limite(self):
        texto = "\n".join(f"línea número {i} " + "x" * 80 for i in range(200))
        partes = formato.dividir_mensaje(texto, limite=1000)
        self.assertTrue(all(len(p) <= 1000 for p in partes))
        self.assertEqual("".join(partes).replace("\n", ""), texto.replace("\n", ""))

    def test_texto_corto_una_sola_parte(self):
        self.assertEqual(len(formato.dividir_mensaje("hola\nmundo")), 1)


# ---------------------------------------------------------------------------
# Registro de picks
# ---------------------------------------------------------------------------
def pick_falso(**kw):
    base = dict(fecha="2026-01-10", away="GSW", home="LAL", equipo="LAL", jugador="Home Scorer",
                jugador_id=102, mercado="player_points", direccion="OVER", fuente="Oficial",
                linea=19.5, precio=1.91, proyeccion=25.0, sigma=7.0, prob_modelo=0.8, prob_justa=0.5,
                prob_final=0.65, edge=0.15, ev=0.24)
    base.update(kw)
    return base


class TestPickLog(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        patcher = mock.patch.object(pick_log, "DB_PATH", self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(os.unlink, self.tmp.name)

    def consultar(self, sql):
        conn = sqlite3.connect(self.tmp.name)
        conn.row_factory = sqlite3.Row
        filas = conn.execute(sql).fetchall()
        conn.close()
        return filas

    def test_resolver(self):
        self.assertEqual(pick_log._resolver("OVER", 19.5, 25), "WIN")
        self.assertEqual(pick_log._resolver("OVER", 19.5, 10), "LOSS")
        self.assertEqual(pick_log._resolver("UNDER", 19.5, 10), "WIN")
        self.assertEqual(pick_log._resolver("UNDER", 19.5, 25), "LOSS")
        self.assertEqual(pick_log._resolver("OVER", 20.0, 20), "PUSH")

    def test_reanalizar_reemplaza_picks_pendientes(self):
        res = {"fecha": "2026-01-10", "away": "GSW", "home": "LAL", "picks": [pick_falso()]}
        pick_log.registrar_picks(res)
        res["picks"] = [pick_falso(jugador="Otro", jugador_id=5), pick_falso(jugador="Otro2", jugador_id=6)]
        pick_log.registrar_picks(res)
        filas = self.consultar("SELECT jugador FROM picks")
        self.assertEqual({f["jugador"] for f in filas}, {"Otro", "Otro2"})

    def test_resultados_y_resumen(self):
        picks = [
            pick_falso(jugador="A", jugador_id=1, linea=20.5),                              # gana (25)
            pick_falso(jugador="B", jugador_id=2, linea=20.5, direccion="UNDER"),           # pierde (25)
            pick_falso(jugador="C", jugador_id=3, linea=25.0),                              # push
            pick_falso(jugador="D", jugador_id=4, fuente="Draftea", precio=None, ev=None, edge=None,
                       prob_justa=None, linea=20.5),                                         # gana
            pick_falso(jugador="E", jugador_id=5, linea=20.5),                              # no jugó -> VOID
        ]
        pick_log.registrar_picks({"fecha": "2026-01-10", "away": "GSW", "home": "LAL", "picks": picks})

        reales = {1: 25.0, 2: 25.0, 3: 25.0, 4: 25.0, 5: None}
        with mock.patch.dict(sys.modules["fetch_data"].__dict__,
                             {"get_resultado_jugador": lambda pid, fecha, col: reales[pid]}):
            self.assertEqual(pick_log.actualizar_resultados(), 5)

        res = {f["jugador"]: f["resultado"] for f in self.consultar("SELECT jugador, resultado FROM picks")}
        self.assertEqual(res, {"A": "WIN", "B": "LOSS", "C": "PUSH", "D": "WIN", "E": "VOID"})

        texto = pick_log.resumen_texto()
        self.assertIn("Oficial: 1G-1P-1E", texto)
        self.assertIn("Draftea: 1G-0P-0E", texto)
        self.assertIn("ROI", texto)
        self.assertIn("Brier", texto)
        self.assertIn("muestra es pequeña", texto)
        # ROI de casino: +0.91 y -1 sobre 2 picks = -4.5%
        self.assertIn("-4.5%", texto)

    def test_jugadas_de_partido_se_guardan_y_resuelven(self):
        def gp(mercado, direccion, linea):
            return pick_falso(jugador="GSW@LAL", jugador_id=None, equipo="-", fuente="Draftea",
                              mercado=mercado, direccion=direccion, linea=linea)
        picks = [gp("game_total", "OVER", 215.5), gp("game_total", "UNDER", 222.0),
                 gp("game_spread", "LOCAL", 9.5), gp("game_spread", "VISITANTE", -2.5),
                 gp("game_ml", "VISITANTE", 0.0)]
        pick_log.registrar_picks({"fecha": "2026-01-10", "away": "GSW", "home": "LAL",
                                  "picks": [], "picks_partido": picks})

        with mock.patch("daily_schedule.get_final_scores", return_value={}):
            self.assertEqual(pick_log.actualizar_resultados(), 0)      # no terminó: queda pendiente
        with mock.patch("daily_schedule.get_final_scores", return_value={"GSW@LAL": (110, 112)}):
            self.assertEqual(pick_log.actualizar_resultados(), 5)

        res = {(f["mercado"], f["direccion"]): (f["resultado"], f["valor_real"])
               for f in self.consultar("SELECT mercado, direccion, resultado, valor_real FROM picks")}
        self.assertEqual(res[("game_total", "OVER")], ("WIN", 222.0))
        self.assertEqual(res[("game_total", "UNDER")], ("PUSH", 222.0))
        self.assertEqual(res[("game_spread", "LOCAL")], ("WIN", 2.0))
        self.assertEqual(res[("game_spread", "VISITANTE")], ("LOSS", -2.0))
        self.assertEqual(res[("game_ml", "VISITANTE")], ("LOSS", -2.0))

        texto = pick_log.resumen_texto()
        for nombre in ("Total", "Spread", "Moneyline"):
            self.assertIn(nombre, texto)

    def test_resumen_vacio(self):
        self.assertIn("Aún no hay picks resueltos", pick_log.resumen_texto())

    def test_partido_futuro_queda_pendiente(self):
        pick_log.registrar_picks({"fecha": "2999-01-01", "away": "GSW", "home": "LAL",
                                  "picks": [pick_falso(fecha="2999-01-01")]})
        with mock.patch.dict(sys.modules["fetch_data"].__dict__,
                             {"get_resultado_jugador": lambda pid, fecha, col: None}):
            self.assertEqual(pick_log.actualizar_resultados("2999-01-01"), 0)
        self.assertIsNone(self.consultar("SELECT resultado FROM picks")[0]["resultado"])

    def test_clv(self):
        pick_log.registrar_picks({"fecha": "2026-01-10", "away": "GSW", "home": "LAL",
                                  "picks": [pick_falso(linea=19.5), pick_falso(jugador="B", jugador_id=2,
                                                                                direccion="UNDER", linea=19.5)]})
        cierre = ({"Home Scorer": {"mercados": {"player_points": {"linea": 21.5}}},
                   "B": {"mercados": {"player_points": {"linea": 21.5}}}}, {})
        with mock.patch.object(odds_api, "obtener_lineas_partido", return_value=cierre):
            self.assertEqual(pick_log.actualizar_cierres("2026-01-10"), 2)
        clv = {f["jugador"]: f["clv"] for f in self.consultar("SELECT jugador, clv FROM picks")}
        self.assertEqual(clv["Home Scorer"], 2.0)     # over a 19.5, cerró 21.5: bien
        self.assertEqual(clv["B"], -2.0)              # under a 19.5, cerró 21.5: mal


if __name__ == "__main__":
    unittest.main()