"""
Pruebas de descanso/viaje/altitud, defensa por posición y su integración en el motor. Sin red.
"""
import os
import unittest
from unittest import mock

import pandas as pd

import test_modelo as TM            # instala los stubs de nba_api y el sys.path
import defensa_posicion as DP
import engine
import fetch_data
import formato
import parametros as P
import projection
import team_metrics
import viaje
import test_contexto as TC
from utils import normalizar_nombre
from sin_calibracion import sin_calibracion

FECHA = "2026-11-10"


def juego(dias_antes, rival, es_local):
    return {"fecha": pd.Timestamp(FECHA) - pd.Timedelta(days=dias_antes), "rival": rival, "es_local": es_local}


class TestViaje(unittest.TestCase):
    def test_distancia(self):
        self.assertTrue(4000 < viaje.distancia_km("LAL", "BOS") < 4300)
        self.assertEqual(viaje.distancia_km("LAL", "LAL"), 0.0)
        self.assertEqual(viaje.distancia_km("LAL", "XXX"), 0.0)

    def test_hay_30_arenas(self):
        self.assertEqual(len(viaje.ARENAS), 30)

    def test_sin_partidos_previos_no_penaliza(self):
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", [], [], FECHA)
        self.assertEqual((r["LAL"]["perdida"], r["GSW"]["perdida"]), (0.0, 0.0))
        self.assertEqual(r["LAL"]["notas"], [])

    def test_back_to_back_en_casa(self):
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", [juego(1, "BOS", True)], [], FECHA)
        self.assertEqual(r["LAL"]["perdida"], P.B2B_EQUIPO_PUNTOS)
        self.assertIn("back-to-back", r["LAL"]["notas"])
        self.assertEqual(r["GSW"]["perdida"], 0.0)

    def test_tres_en_cuatro(self):
        previos = [juego(3, "BOS", True), juego(2, "MIA", True)]        # descansó 1 día: no es b2b
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", previos, [], FECHA)
        self.assertEqual(r["LAL"]["perdida"], P.TRES_EN_CUATRO_PUNTOS)

    def test_viaje_largo_con_tope(self):
        # LAL jugó hace 2 días en Boston y hoy es local: ~4170 km, tope de viaje
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", [juego(2, "BOS", False)], [], FECHA)
        self.assertEqual(r["LAL"]["perdida"], P.VIAJE_TOPE)
        self.assertTrue(any("km" in n for n in r["LAL"]["notas"]))

    def test_viaje_corto_no_penaliza(self):
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", [juego(2, "LAC", False)], [], FECHA)   # ~20 km
        self.assertEqual(r["LAL"]["perdida"], 0.0)

    def test_altitud_solo_al_visitante(self):
        r = viaje.evaluar_descanso_viaje("DEN", "GSW", [], [], FECHA)
        self.assertEqual(r["DEN"]["perdida"], 0.0)
        self.assertAlmostEqual(r["GSW"]["perdida"], P.ALTITUD_PUNTOS_POR_KM * 1.609, places=2)
        self.assertTrue(any("altitud" in n for n in r["GSW"]["notas"]))
        # un visitante que juega en altura (Utah) no sufre en Denver
        self.assertEqual(viaje.evaluar_descanso_viaje("DEN", "UTA", [], [], FECHA)["UTA"]["perdida"], 0.0)

    def test_ventaja_de_descanso(self):
        local = [juego(4, "BOS", True)]            # 3 días libres
        visita = [juego(2, "LAC", True)]           # 1 día libre
        r = viaje.evaluar_descanso_viaje("LAL", "GSW", local, visita, FECHA)
        self.assertEqual(r["GSW"]["perdida"], P.VENTAJA_DESCANSO_PUNTOS)
        self.assertEqual(r["LAL"]["perdida"], 0.0)

    def test_tope_por_equipo(self):
        # visitante GSW en Denver: b2b + 3 en 4 + viaje desde Boston + altitud supera el tope
        previos = [juego(1, "BOS", False), juego(2, "BOS", False)]
        r = viaje.evaluar_descanso_viaje("DEN", "GSW", [], previos, FECHA)
        self.assertEqual(r["GSW"]["perdida"], P.DESCANSO_TOPE_EQUIPO)

    def test_parsear_juegos_de_la_nba(self):
        df = pd.DataFrame({"GAME_DATE": ["2026-11-09", "2026-11-07", "2026-11-10", "2026-11-12"],
                           "MATCHUP": ["LAL vs. GSW", "LAL @ BOS", "LAL vs. MIA", "LAL @ DEN"]})
        r = fetch_data._parsear_juegos(df, FECHA)
        self.assertEqual([(j["rival"], j["es_local"]) for j in r], [("GSW", True), ("BOS", False)])
        self.assertEqual(fetch_data._parsear_juegos(pd.DataFrame(), FECHA), [])


def _datos(extra_pts_g=1.0, minutos_g=2000.0):
    """Liga: 0.5 por minuto en todo. Rival: igual salvo los puntos permitidos a G (x extra_pts_g)."""
    def tabla(minutos, mult_pts):
        return {"MIN": minutos, "PTS": 0.5 * minutos * mult_pts, "REB": 0.2 * minutos,
                "AST": 0.15 * minutos, "FG3M": 0.06 * minutos, "STL": 0.03 * minutos, "BLK": 0.02 * minutos}
    return {"rival": {"G": tabla(minutos_g, extra_pts_g), "F": tabla(2000.0, 1.0), "C": tabla(2000.0, 1.0)},
            "liga": {"G": tabla(10000.0, 1.0), "F": tabla(10000.0, 1.0), "C": tabla(10000.0, 1.0)}}


class TestDefensaPosicion(unittest.TestCase):
    PTS = ["PTS"]

    def test_posicion_primaria(self):
        self.assertEqual(DP.posicion_primaria("G-F"), "G")
        self.assertEqual(DP.posicion_primaria("c-f"), "C")
        self.assertEqual(DP.posicion_primaria("Forward"), "F")
        self.assertIsNone(DP.posicion_primaria(""))
        self.assertIsNone(DP.posicion_primaria(None))
        self.assertIsNone(DP.posicion_primaria("X"))

    def test_rival_promedio_no_ajusta(self):
        f, det = DP.factor_posicion(_datos(1.0), "G", self.PTS, "player_points")
        self.assertAlmostEqual(f, 1.0, places=9)

    def test_rival_que_regala_puntos_a_guards_sube_la_proyeccion(self):
        f, det = DP.factor_posicion(_datos(1.10), "G", self.PTS, "player_points")
        self.assertGreater(f, 1.01)
        self.assertLessEqual(f, 1.0 + P.DPOS_TOPE)
        self.assertGreater(det["extra"], 0)

    def test_rival_que_defiende_bien_a_guards_baja_la_proyeccion(self):
        f, _ = DP.factor_posicion(_datos(0.90), "G", self.PTS, "player_points")
        self.assertLess(f, 0.99)
        self.assertGreaterEqual(f, 1.0 - P.DPOS_TOPE)

    def test_no_cuenta_dos_veces_la_defensa_general(self):
        # un rival que defiende 10% mejor a TODAS las posiciones: eso ya está en DEF_RATING, aquí no hay extra
        datos = _datos(1.0)
        for pos in datos["rival"]:
            datos["rival"][pos]["PTS"] *= 0.90
        f, _ = DP.factor_posicion(datos, "G", self.PTS, "player_points")
        self.assertAlmostEqual(f, 1.0, places=9)

    def test_tope(self):
        f, _ = DP.factor_posicion(_datos(1.60, minutos_g=6000.0), "G", self.PTS, "player_points")
        self.assertAlmostEqual(f, 1.0 + P.DPOS_TOPE, places=9)

    def test_muestra_pequena_sin_ajuste(self):
        f, det = DP.factor_posicion(_datos(1.30, minutos_g=P.DPOS_MIN_MINUTOS - 1), "G", self.PTS, "player_points")
        self.assertEqual((f, det), (1.0, None))

    def test_mas_muestra_mas_peso(self):
        poca, _ = DP.factor_posicion(_datos(1.10, minutos_g=400.0), "G", self.PTS, "player_points")
        mucha, _ = DP.factor_posicion(_datos(1.10, minutos_g=4000.0), "G", self.PTS, "player_points")
        self.assertGreater(mucha, poca)

    def test_mercado_sin_sensibilidad_o_sin_posicion(self):
        d = _datos(1.30)
        self.assertEqual(DP.factor_posicion(d, "G", ["STL"], "player_steals"), (1.0, None))
        self.assertEqual(DP.factor_posicion(d, None, self.PTS, "player_points"), (1.0, None))
        self.assertEqual(DP.factor_posicion(None, "G", self.PTS, "player_points"), (1.0, None))

    def test_projection_aplica_el_factor_y_lo_anota(self):
        df = TM.hacer_df()
        base = projection.proyectar_jugador(df, "player_points", "2026-01-10", "XXX", True)
        con = projection.proyectar_jugador(df, "player_points", "2026-01-10", "XXX", True, pos_factor=1.03)
        self.assertAlmostEqual(con["media"] / base["media"], 1.03, places=2)
        self.assertTrue(any("Defensa vs posición: +3%" in f for f in con["flags"]))
        self.assertFalse(any("posición" in f for f in base["flags"]))


# ---------------------------------------------------------------------------
@sin_calibracion()
class TestMotorViajePosicion(unittest.TestCase):
    def aplicar(self, **kw):
        return TC.TestMotorContexto.aplicar(self, **kw)

    def test_descanso_viaje_baja_el_margen_del_local(self):
        juego_ = self.aplicar()
        previos = {2: [{"fecha": pd.Timestamp(TM.FECHA_PARTIDO) - pd.Timedelta(days=1), "rival": "BOS",
                        "es_local": True}], 1: []}
        base = team_metrics.proyectar_marcador(101.0, 99.0, 116.0, 114.0, 118.0, 112.0)["margen_local"]
        with mock.patch.object(P, "USAR_DESCANSO_VIAJE", True), \
                mock.patch.object(engine, "get_juegos_recientes_equipo",
                                  side_effect=lambda tid, f, s, incluir_playoffs=False: previos[tid]):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertAlmostEqual(res["proyeccion"]["margen_local"], base - P.B2B_EQUIPO_PUNTOS, places=1)
        self.assertEqual(res["impacto_viaje"]["LAL"]["perdida"], P.B2B_EQUIPO_PUNTOS)
        self.assertIn("descanso_viaje", res["factores_activos"])
        self.assertIn("DESCANSO Y VIAJE", formato.a_texto(res))

    def test_descanso_viaje_apagado_no_cambia_nada(self):
        juego_ = self.aplicar()
        base = team_metrics.proyectar_marcador(101.0, 99.0, 116.0, 114.0, 118.0, 112.0)["margen_local"]
        with mock.patch.object(P, "USAR_DESCANSO_VIAJE", False):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertAlmostEqual(res["proyeccion"]["margen_local"], base, places=1)
        self.assertEqual(res["impacto_viaje"], {})
        self.assertNotIn("DESCANSO Y VIAJE", formato.a_texto(res))

    def test_fallo_de_la_nba_en_viaje_no_rompe_el_analisis(self):
        juego_ = self.aplicar()
        with mock.patch.object(P, "USAR_DESCANSO_VIAJE", True), \
                mock.patch.object(engine, "get_juegos_recientes_equipo", side_effect=RuntimeError("bloqueado")):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertIsNotNone(res["proyeccion"])
        self.assertTrue(any("descanso y viaje" in a for a in res["avisos"]))

    def test_defensa_por_posicion_en_el_motor(self):
        juego_ = self.aplicar()
        nombres = list(TM.JUGADORES)
        rosters = {eq: [{"nombre": n, "estatus": "ACTIVE", "posicion": "G-F"}
                        for n in nombres if TM.JUGADORES[n][1] == eq] for eq in (1, 2)}
        with mock.patch.object(P, "USAR_DEFENSA_POSICION", True), \
                mock.patch.object(engine, "get_team_roster", side_effect=lambda i, season=None: rosters[i]), \
                mock.patch.object(engine, "get_defensa_posicion", return_value=_datos(1.15, minutos_g=4000.0)):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertIn("defensa_posicion", res["factores_activos"])
        pick = next(p for p in res["picks"] if p["jugador"] == "Home Scorer" and p["mercado"] == "player_points")
        self.assertTrue(any("Defensa vs posición" in f for f in pick["flags"]))

    def test_sin_posicion_en_el_roster_no_ajusta(self):
        juego_ = self.aplicar()
        with mock.patch.object(P, "USAR_DEFENSA_POSICION", True), \
                mock.patch.object(engine, "get_defensa_posicion", return_value=_datos(1.15, minutos_g=4000.0)):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertNotIn("defensa_posicion", res["factores_activos"])

    def test_fallo_de_la_nba_en_posicion_no_rompe_el_analisis(self):
        juego_ = self.aplicar()
        with mock.patch.object(P, "USAR_DEFENSA_POSICION", True), \
                mock.patch.object(engine, "get_defensa_posicion", side_effect=RuntimeError("bloqueado")):
            res = engine.analizar_partido(juego_, TM.FECHA_PARTIDO, "2025-26")
        self.assertTrue(res["picks"])
        self.assertTrue(any("posición" in a for a in res["avisos"]))


class TestCalendarioYRoster(unittest.TestCase):
    def test_sumar_columnas(self):
        df = pd.DataFrame({"MIN": [100.0, 50.0], "PTS": [40.0, 20.0], "REB": [10.0, 5.0]})
        r = fetch_data._sumar_columnas(df)
        self.assertEqual((r["MIN"], r["PTS"], r["REB"], r["AST"]), (150.0, 60.0, 15.0, 0.0))
        self.assertEqual(fetch_data._sumar_columnas(pd.DataFrame())["MIN"], 0.0)


if __name__ == "__main__":
    unittest.main()