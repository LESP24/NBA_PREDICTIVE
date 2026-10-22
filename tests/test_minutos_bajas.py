import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import parametros as P
from projection import proyectar_jugador

FECHA = "2025-12-01"


def _df():
    # Más reciente primero; todas las fechas son anteriores a FECHA (sin fuga).
    fechas = pd.date_range(end="2025-11-28", periods=8, freq="3D")[::-1]
    return pd.DataFrame({
        "GAME_DATE": fechas,
        "MATCHUP": ["LAL @ BOS", "LAL vs. MIA", "LAL @ GSW", "LAL vs. BOS",
                    "LAL @ MIA", "LAL vs. GSW", "LAL @ BOS", "LAL vs. MIA"],
        "MIN": [30.0, 28.0, 32.0, 29.0, 31.0, 30.0, 27.0, 33.0],
        "PF": [2, 2, 3, 2, 2, 2, 3, 2],
        "PTS": [20.0, 22.0, 18.0, 25.0, 19.0, 21.0, 17.0, 24.0],
        "REB": [8, 9, 7, 8, 6, 9, 7, 8],
        "AST": [4, 5, 3, 4, 6, 5, 3, 4],
        "FG3M": [1, 2, 0, 3, 1, 2, 1, 0],
    })


def _proy(**kw):
    return proyectar_jugador(_df(), "player_points", FECHA, "BOS", True, **kw)


class TestMinutosBajas(unittest.TestCase):
    def test_extra_cero_identico(self):
        base = _proy()
        con_cero = _proy(minutos_extra=0.0)
        self.assertEqual(base["minutos_proy"], con_cero["minutos_proy"])
        self.assertEqual(base["media"], con_cero["media"])
        self.assertEqual(base["flags"], con_cero["flags"])

    def test_extra_positivo_sube_minutos_y_media(self):
        base = _proy()
        con = _proy(minutos_extra=4.0)
        self.assertGreater(con["minutos_proy"], base["minutos_proy"])
        self.assertGreater(con["media"], base["media"])

    def test_tope_se_respeta(self):
        con = _proy(minutos_extra=30.0)
        self.assertLessEqual(con["minutos_proy"], P.MINUTOS_TOPE_JUGADOR)

    def test_flag_solo_si_extra_mayor_o_igual_a_1(self):
        self.assertFalse(any("por bajas" in f for f in _proy(minutos_extra=0.5)["flags"]))
        self.assertTrue(any("+4 min por bajas" in f for f in _proy(minutos_extra=4.0)["flags"]))


if __name__ == "__main__":
    unittest.main()
