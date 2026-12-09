"""Bloque 2: ajuste de minutos por escenario, estrés en ambas direcciones, escenario de paliza ponderado y
minutos_extra / extra_puntos también para Under."""
import os
import sys
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402

import calibracion as C  # noqa: E402
import engine  # noqa: E402
import parametros as P  # noqa: E402
from projection import proyectar_jugador  # noqa: E402

FECHA = "2025-12-01"


def _df(minutos=30.0):
    fechas = pd.date_range(end="2025-11-28", periods=8, freq="3D")[::-1]
    return pd.DataFrame({
        "GAME_DATE": fechas,
        "MATCHUP": ["LAL @ BOS", "LAL vs. MIA", "LAL @ GSW", "LAL vs. BOS", "LAL @ MIA", "LAL vs. GSW", "LAL @ BOS", "LAL vs. MIA"],
        "MIN": [minutos] * 8, "PF": [2] * 8, "PTS": [20.0, 22.0, 18.0, 25.0, 19.0, 21.0, 17.0, 24.0],
        "REB": [8, 9, 7, 8, 6, 9, 7, 8], "AST": [4, 5, 3, 4, 6, 5, 3, 4], "FG3M": [1, 2, 0, 3, 1, 2, 1, 0]})


def _proy(mercado="player_points", minutos=30.0, **kw):
    return proyectar_jugador(_df(minutos), mercado, FECHA, "BOS", True, **kw)


class TestAjusteMinutosEscenario(unittest.TestCase):
    def test_partido_parejo_suma_la_fraccion_de_lo_observado(self):
        esperado = P.MIN_PAREJO_OBSERVADO * P.MIN_ESCENARIO_ENCOGIMIENTO
        self.assertAlmostEqual(C.ajuste_minutos_escenario(3.0, 30.0, 0.0), esperado)

    def test_no_cuenta_dos_veces_el_mas_n_min_por_bajas(self):
        base = P.MIN_PAREJO_OBSERVADO * P.MIN_ESCENARIO_ENCOGIMIENTO
        self.assertAlmostEqual(C.ajuste_minutos_escenario(3.0, 30.0, 0.2), base - 0.2)
        self.assertEqual(C.ajuste_minutos_escenario(3.0, 30.0, 2.6), 0.0)      # el bono por bajas ya cubre el factor

    def test_spread_alto_resta_solo_a_titulares(self):
        esperado = P.MIN_SPREAD_ALTO_TITULAR_OBSERVADO * P.MIN_ESCENARIO_ENCOGIMIENTO
        self.assertAlmostEqual(C.ajuste_minutos_escenario(10.0, 32.0, 0.0), esperado)
        self.assertEqual(C.ajuste_minutos_escenario(10.0, 18.0, 0.0), 0.0)

    def test_sin_spread_de_vegas_no_hay_ajuste(self):
        self.assertEqual(C.ajuste_minutos_escenario(None, 32.0, 0.0), 0.0)

    def test_con_paliza_ponderada_no_se_aplica_el_factor_de_spread_alto(self):
        with mock.patch.object(P, "BLOWOUT_PONDERADO", True):
            self.assertEqual(C.ajuste_minutos_escenario(10.0, 32.0, 0.0), 0.0)
            self.assertGreater(C.ajuste_minutos_escenario(3.0, 32.0, 0.0), 0.0)     # el de parejo sigue

    def test_interruptor(self):
        with mock.patch.object(P, "AJUSTE_MIN_ESCENARIO", False):
            self.assertEqual(C.ajuste_minutos_escenario(3.0, 30.0, 0.0), 0.0)

    def test_proyeccion_parejo_sube_y_spread_alto_baja_los_minutos(self):
        sin = _proy(spread_abs=3.0)
        parejo = _proy(spread_abs=3.0, spread_vegas=3.0)
        alto_sin = _proy(spread_abs=11.0)
        alto = _proy(spread_abs=11.0, spread_vegas=11.0)
        self.assertGreater(parejo["minutos_proy"], sin["minutos_proy"])
        self.assertLess(alto["minutos_proy"], alto_sin["minutos_proy"])
        self.assertAlmostEqual(parejo["ajuste_escenario_min"], 0.5, places=2)
        self.assertTrue(any("PROVISIONAL" in f for f in alto["flags"]))

    def test_la_proyeccion_sin_spread_de_vegas_queda_igual(self):
        a, b = _proy(spread_abs=3.0), _proy(spread_abs=3.0, spread_vegas=None)
        self.assertEqual(a["minutos_proy"], b["minutos_proy"])
        self.assertEqual(a["ajuste_escenario_min"], 0.0)

    def test_en_proyeccion_el_bono_por_bajas_absorbe_el_factor_de_parejo(self):
        con_bajas = _proy(spread_abs=3.0, minutos_extra=2.6)
        con_ambos = _proy(spread_abs=3.0, minutos_extra=2.6, spread_vegas=3.0)
        self.assertEqual(con_bajas["minutos_proy"], con_ambos["minutos_proy"])


class TestEstresBidireccional(unittest.TestCase):
    def test_menos_minutos_baja_la_prob_de_un_over_y_sube_la_de_un_under(self):
        o_base = C.prob_modelo_lado("player_rebounds", "OVER", 7.5, 8.5, 3.0)
        o_menos, m = C.prob_estres_menos("player_rebounds", "OVER", 7.5, 8.5, 3.0, 30.0)
        u_menos, _ = C.prob_estres_menos("player_rebounds", "UNDER", 7.5, 8.5, 3.0, 30.0)
        u_base = C.prob_modelo_lado("player_rebounds", "UNDER", 7.5, 8.5, 3.0)
        self.assertLess(o_menos, o_base)
        self.assertGreater(u_menos, u_base)
        self.assertLess(m, 30.0)
        self.assertGreaterEqual(m, P.ESTRES_MINUTOS_PISO)

    def test_minutos_de_estres_menos_vienen_de_parametros(self):
        with mock.patch.object(P, "ESTRES_MINUTOS_MENOS", [(0, 99, -4.0)]):
            self.assertAlmostEqual(C.minutos_estres_menos(30.0), 26.0)

    def _over(self):
        # el OVER aguanta más minutos pero NO menos minutos
        return C.evaluar_linea("player_rebounds", "OVER", 7.5, 8.2, 3.0, 30.0, 0.64, 0.58)

    def test_un_over_debe_aguantar_menos_minutos(self):
        r = self._over()
        self.assertGreater(r["p_estres"], r["p_estres_menos"])
        self.assertEqual(r["p_estres_adverso"], r["p_estres_menos"])
        self.assertEqual(r["min_estres_adverso"], r["min_estres_menos"])
        if r["p_estres_menos"] < C.P_ESTRES_MIN:
            self.assertIn("estres_menos", r["codigos"])

    def test_un_under_debe_aguantar_mas_minutos(self):
        r = C.evaluar_linea("player_rebounds", "UNDER", 8.5, 7.6, 3.0, 30.0, 0.36, 0.42)
        self.assertEqual(r["p_estres_adverso"], r["p_estres"])
        self.assertEqual(r["min_estres_adverso"], r["min_estres"])
        self.assertIn("p_estres_menos", r)       # se guardan los dos lados igual

    def test_sin_el_interruptor_se_usa_siempre_mas_minutos(self):
        with mock.patch.object(P, "ESTRES_BIDIRECCIONAL", False):
            r = self._over()
        self.assertEqual(r["p_estres_adverso"], r["p_estres"])
        self.assertNotIn("estres_menos", r["codigos"])

    def test_under_de_puntos_suma_los_extra_puntos_en_el_estres(self):
        sin = C.evaluar_linea("player_points", "UNDER", 21.5, 19.0, 6.0, 30.0, 0.36, 0.42)
        con = C.evaluar_linea("player_points", "UNDER", 21.5, 19.0, 6.0, 30.0, 0.36, 0.42, extra_puntos=3.0)
        self.assertLess(con["p_estres"], sin["p_estres"])
        # un OVER no se castiga con los extra puntos (le ayudan)
        o1 = C.evaluar_linea("player_points", "OVER", 17.5, 19.0, 6.0, 30.0, 0.62, 0.55)
        o2 = C.evaluar_linea("player_points", "OVER", 17.5, 19.0, 6.0, 30.0, 0.62, 0.55, extra_puntos=3.0)
        self.assertEqual(o1["p_estres"], o2["p_estres"])
        with mock.patch.object(P, "ESTRES_UNDER_CON_EXTRAS", False):
            apagado = C.evaluar_linea("player_points", "UNDER", 21.5, 19.0, 6.0, 30.0, 0.36, 0.42, extra_puntos=3.0)
        self.assertEqual(apagado["p_estres"], sin["p_estres"])

    def test_los_dos_lados_llegan_al_pick_y_al_orden(self):
        cand = {"direccion": "OVER", "prob_modelo": 0.64, "prob_justa": 0.58, "prob_final": 0.60, "precio": 1.7}
        proy = {"minutos_proy": 30.0, "media": 8.2, "sigma": 3.0}
        out = engine._estres_de(cand, "player_rebounds", 7.5, proy, sigma_ya_escalada=False)
        for k in ("min_estres", "p_estres", "min_estres_menos", "p_estres_menos", "min_estres_adverso", "p_estres_adverso"):
            self.assertIn(k, out)
        self.assertEqual(engine._p_orden({**out}), out["p_estres_adverso"])


class TestPalizaPonderada(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(P, "BLOWOUT_PONDERADO", True)
        p.start()
        self.addCleanup(p.stop)

    def test_tiene_cola_minima_aun_con_spread_chico(self):
        self.assertGreaterEqual(C.prob_paliza(2.5), P.BLOWOUT_PROB_MIN)      # BOS@DAL: spread 2.5, ganó por 24

    def test_crece_con_el_spread_y_tiene_tope(self):
        ps = [C.prob_paliza(s) for s in (0, 5, 10, 15, 25)]
        self.assertEqual(ps, sorted(ps))
        self.assertLessEqual(C.prob_paliza(40), P.BLOWOUT_PROB_MAX)

    def test_sin_spread_o_apagado_es_cero(self):
        self.assertEqual(C.prob_paliza(None), 0.0)
        with mock.patch.object(P, "BLOWOUT_PONDERADO", False):
            self.assertEqual(C.prob_paliza(12.0), 0.0)

    def test_titular_pierde_minutos_y_banca_gana(self):
        self.assertLess(C.minutos_paliza(32.0, 32.0), 32.0)
        self.assertGreater(C.minutos_paliza(10.0, 10.0), 10.0)
        self.assertEqual(C.minutos_paliza(24.0, 24.0), 24.0)

    def test_la_mezcla_queda_entre_los_dos_escenarios(self):
        normal = C.p_over_mezcla("player_points", 20.5, 22.0, 6.0, 32.0, 32.0, 0.0)
        paliza = C.p_over_mezcla("player_points", 20.5, 22.0, 6.0, 32.0, 25.0, 1.0)
        mezcla = C.p_over_mezcla("player_points", 20.5, 22.0, 6.0, 32.0, 25.0, 0.3)
        self.assertLess(paliza, normal)
        self.assertGreater(mezcla, paliza)
        self.assertLess(mezcla, normal)
        self.assertAlmostEqual(mezcla, 0.7 * normal + 0.3 * paliza, places=9)

    def test_proyeccion_con_paliza_reemplaza_el_recorte_lineal(self):
        lineal = _proy(minutos=34.0, spread_abs=14.0)
        pond = _proy(minutos=34.0, spread_abs=14.0, spread_vegas=14.0)
        self.assertTrue(any(f.startswith("Riesgo de blowout (-") for f in lineal["flags"]))
        self.assertFalse(any(f.startswith("Riesgo de blowout (-") for f in pond["flags"]))
        self.assertTrue(any("ponderado" in f for f in pond["flags"]))
        self.assertGreater(pond["minutos_proy"], lineal["minutos_proy"])       # sin el recorte lineal
        self.assertGreater(pond["p_paliza"], 0)
        self.assertLess(pond["minutos_paliza"], pond["minutos_proy"])

    def test_motor_usa_la_mezcla_solo_si_aplica(self):
        self.assertIsNone(engine._p_over_mezcla({"p_paliza": 0.0}, "player_points", 20.5))
        r = engine._p_over_mezcla({"p_paliza": 0.2, "minutos_paliza": 25.0, "minutos_proy": 32.0, "media": 22.0, "sigma": 6.0},
                                  "player_points", 20.5)
        self.assertTrue(0 < r < 1)


class TestExtrasParaUnder(unittest.TestCase):
    def test_sombra_se_guarda_aunque_no_se_aplique(self):
        proy = {}
        engine._sombra_extras(proy, "player_points", 2, 3.2)
        self.assertEqual(proy["minutos_extra_sombra"], C.MINUTOS_EXTRA_POR_BAJAS[2])      # puntos NO recibe minutos reales
        self.assertEqual(proy["extra_puntos_sombra"], 3.2)
        self.assertEqual(C.minutos_extra_calibrado("player_points", 2), 0.0)

    def test_mercado_sin_puntos_guarda_cero_en_extra_puntos(self):
        proy = {}
        engine._sombra_extras(proy, "player_rebounds", 0, 3.2)
        self.assertEqual(proy["extra_puntos_sombra"], 0.0)

    def test_interruptor(self):
        proy = {}
        with mock.patch.object(P, "SOMBRA_EXTRAS_UNDER", False):
            engine._sombra_extras(proy, "player_points", 1, 2.0)
        self.assertEqual(proy, {})

    def test_la_tabla_de_minutos_por_bajas_no_cambio(self):
        self.assertEqual(C.MINUTOS_EXTRA_POR_BAJAS, {0: 0.7, 1: 2.6, 2: 3.4})


if __name__ == "__main__":
    unittest.main()
