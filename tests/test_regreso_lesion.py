import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import parametros as P
from projection import contar_juegos_fuera, proyectar_jugador

FECHA = "2025-12-01"
INICIO = pd.Timestamp(2025, 9, 1)


def _df():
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


def _juegos(*fechas):
    return [{"fecha": pd.Timestamp(f), "rival": "BOS", "es_local": True} for f in fechas]


class TestContarJuegosFuera(unittest.TestCase):
    def test_cuenta_los_posteriores_al_ultimo_juego(self):
        eq = _juegos("2025-11-27", "2025-11-25", "2025-11-23", "2025-11-21", "2025-11-19")
        self.assertEqual(contar_juegos_fuera(pd.Timestamp("2025-11-21"), eq, INICIO), 3)

    def test_el_mismo_dia_no_cuenta(self):
        eq = _juegos("2025-11-27", "2025-11-25")
        self.assertEqual(contar_juegos_fuera(pd.Timestamp("2025-11-27"), eq, INICIO), 0)

    def test_ultimo_juego_de_temporada_anterior_da_cero(self):
        eq = _juegos("2025-11-27", "2025-11-25", "2025-11-23", "2025-11-21")
        self.assertEqual(contar_juegos_fuera(pd.Timestamp("2025-06-15"), eq, INICIO), 0)

    def test_lista_vacia_da_cero(self):
        self.assertEqual(contar_juegos_fuera(pd.Timestamp("2025-11-21"), [], INICIO), 0)


class TestFlagRegreso(unittest.TestCase):
    def test_cero_es_identico(self):
        base = _proy()
        con = _proy(juegos_fuera=0)
        self.assertEqual(base["media"], con["media"])
        self.assertEqual(base["minutos_proy"], con["minutos_proy"])
        self.assertEqual(base["flags"], con["flags"])

    def test_flag_al_llegar_al_umbral_sin_cambiar_proyeccion(self):
        base = _proy()
        con = _proy(juegos_fuera=P.REGRESO_JUEGOS_FUERA)
        self.assertTrue(any("Regreso de lesión" in f for f in con["flags"]))
        self.assertEqual(base["media"], con["media"])
        self.assertEqual(base["minutos_proy"], con["minutos_proy"])

    def test_sin_flag_por_debajo_del_umbral(self):
        con = _proy(juegos_fuera=P.REGRESO_JUEGOS_FUERA - 1)
        self.assertFalse(any("Regreso de lesión" in f for f in con["flags"]))

    def test_el_flag_dice_cuantos_juegos(self):
        con = _proy(juegos_fuera=5)
        self.assertTrue(any("Regreso de lesión (5 juegos fuera)" in f for f in con["flags"]))


if __name__ == "__main__":
    unittest.main()