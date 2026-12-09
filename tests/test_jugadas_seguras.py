"""Bloque JUGADAS CON COLCHÓN: proyección bien por encima de la línea real del casino, con cuota normal."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import formato  # noqa: E402
import parametros as P  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)
from sin_calibracion import sin_calibracion  # noqa: E402
from test_perfil_y_factores import OFF, _correr  # noqa: E402
from test_solo_over import _casino  # noqa: E402

MERCADOS = {"player_rebounds": _casino(2.5), "player_points": _casino(9.5),
            "player_steals": _casino(0.5), "player_assists": _casino(1.5)}


def _res(**interruptores):
    with sin_calibracion():
        return _correr(mercados=MERCADOS, **{**OFF, "JUGADAS_SEGURAS": True, **interruptores})


class TestColchon(unittest.TestCase):
    def test_cumplen_las_condiciones(self):
        seguras = _res().get("seguras", [])
        self.assertTrue(seguras)
        for s in seguras:
            self.assertGreaterEqual(s["colchon_sigmas"], P.COLCHON_SIGMAS_MIN)
            self.assertGreaterEqual(s["colchon"] / max(s["linea"], 0.5), P.COLCHON_REL_MIN)
            self.assertGreaterEqual(s["p_modelo"], P.SEGURA_PROB_MODELO_MIN)
            self.assertGreaterEqual(s["cuota"], P.SEGURA_CUOTA_MIN)       # cuota normal, nada de 1.05x
            esperado = s["proyeccion"] - s["linea"] if s["lado"] == "OVER" else s["linea"] - s["proyeccion"]
            self.assertAlmostEqual(s["colchon"], esperado)
        self.assertEqual([s["colchon_sigmas"] for s in seguras],
                         sorted((s["colchon_sigmas"] for s in seguras), reverse=True))

    def test_solo_over_en_robos(self):
        for s in _res().get("seguras", []):
            if s["mercado_nombre"] in P.MERCADOS_SOLO_OVER:
                self.assertEqual(s["lado"], "OVER")

    def test_pocos_minutos_no_entran(self):
        with mock.patch.object(P, "SEGURA_MIN_MINUTOS", 99.0):
            self.assertFalse(_res().get("seguras"))

    def test_mas_colchon_exigido_deja_menos(self):
        base = _res().get("seguras", [])
        with mock.patch.object(P, "COLCHON_SIGMAS_MIN", 1.5):
            exigente = _res().get("seguras", [])
        self.assertLessEqual(len(exigente), len(base))
        with mock.patch.object(P, "COLCHON_SIGMAS_MIN", 99.0):
            self.assertFalse(_res().get("seguras"))

    def test_cuota_baja_no_entra(self):
        with mock.patch.object(P, "SEGURA_CUOTA_MIN", 99.0):
            self.assertFalse(_res().get("seguras"))

    def test_apagado_no_hay_bloque(self):
        res = _res(JUGADAS_SEGURAS=False)
        self.assertNotIn("seguras", res)
        self.assertNotIn("💪", formato.a_texto(res))

    def test_aparece_en_pantalla(self):
        texto = formato.a_texto(_res())
        self.assertIn("💪 JUGADAS CON COLCHÓN", texto)
        self.assertIn("colchón", texto)


class TestFormatoColchon(unittest.TestCase):
    def _s(self, i, lado="OVER"):
        return {"jugador": f"J{i}", "equipo": "LAL", "mercado_nombre": "Rebotes", "lado": lado, "linea": 6.5,
                "proyeccion": 9.6, "colchon": 3.1, "colchon_sigmas": 1.2, "cuota": 1.85,
                "p_modelo": 0.78, "p_mercado": 0.52, "p_final": 0.55}

    def test_texto_over_y_under(self):
        texto = "\n".join(formato._lineas_seguras({"seguras": [self._s(1), self._s(2, "UNDER")]}))
        self.assertIn("Rebotes más de 6.5 | proy 9.6 (colchón +3.1 = 1.2σ) | cuota 1.85 | modelo 78%, casinos 52%",
                      texto)
        self.assertIn("Rebotes menos de 6.5", texto)

    def test_limite_de_mostradas(self):
        seguras = [self._s(i) for i in range(P.SEGURAS_MAX_MOSTRAR + 3)]
        L = formato._lineas_seguras({"seguras": seguras})
        self.assertEqual(len(L), 1 + P.SEGURAS_MAX_MOSTRAR + 1)
        self.assertIn("… y 3 más", L[-1])

    def test_vacio(self):
        self.assertEqual(formato._lineas_seguras({}), [])
        self.assertEqual(formato._lineas_seguras({"seguras": []}), [])


if __name__ == "__main__":
    unittest.main()