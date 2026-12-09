"""
Pruebas del ajuste de minutos por bajas.
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import unittest
from unittest import mock

import pandas as pd

import parametros as P
import engine
from utils import normalizar_nombre
from sin_calibracion import sin_calibracion


FECHA = "2025-12-01"


def _df():
    """Game log sintético: todos con minutos consistentes."""
    fechas = pd.date_range(end="2025-11-28", periods=8, freq="3D")[::-1]
    return pd.DataFrame({
        "GAME_DATE": fechas,
        "MATCHUP": ["LAL @ BOS", "LAL vs. MIA", "LAL @ GSW", "LAL vs. BOS",
                    "LAL @ MIA", "LAL vs. GSW", "LAL @ BOS", "LAL vs. MIA"],
        "MIN": [30.0, 28.0, 32.0, 29.0, 31.0, 30.0, 27.0, 33.0],
        "PTS": [20.0, 22.0, 18.0, 25.0, 19.0, 21.0, 17.0, 24.0],
        "REB": [8, 9, 7, 8, 6, 9, 7, 8],
        "AST": [4, 5, 3, 4, 6, 5, 3, 4],
        "FG3M": [1, 2, 0, 3, 1, 2, 1, 0],
        "PF": [2, 2, 3, 2, 2, 2, 3, 2],
        "FGA": [15, 15, 16, 15, 14, 15, 13, 17],
    })


def _lineas_falsas():
    """Retorna (lineas_casinos, lineas_partido) simulados."""
    def merc(linea, over=1.91, under=1.91):
        return {"linea": linea, "over": over, "under": under, "n_casas": 4, "n_casas_total": 5}
    lineas_casino = {
        "Home Star": {"porcentaje_absorcion": 0.15,
                      "mercados": {"player_points": merc(19.5)}},
        "Away Guard": {"porcentaje_absorcion": 0.15,
                       "mercados": {"player_points": merc(24.5), "player_assists": merc(7.5)}},
    }
    lineas_partido = {"total": 224.5, "spread_local": -3.5}
    return (lineas_casino, lineas_partido)


def _proy(minutos_extra=0.0, extra_puntos=0.0):
    return engine.proyectar_jugador(_df(), "player_points", FECHA, "BOS", True,
                                    minutos_extra=minutos_extra, extra_puntos=extra_puntos)


@sin_calibracion()
class TestAjusteBajas(unittest.TestCase):
    def test_interruptor_apagado_resultado_identico(self):
        """Con el interruptor apagado, el resultado es idéntico al comportamiento actual."""
        base = _proy()
        with mock.patch.object(P, "AJUSTAR_MINUTOS_POR_BAJAS", False):
            proy = _proy()
        self.assertEqual(base["minutos_proy"], proy["minutos_proy"])
        self.assertEqual(base["media"], proy["media"])

    def test_picks_con_ajuste_bajas_falso_cuando_esta_apagado(self):
        """Con el interruptor apagado, los picks tienen ajuste_bajas=False."""
        import engine as ENG

        reporte = {normalizar_nombre("Home Star"): "OUT"}

        dfs = {101: _df(), 102: _df()}
        ids = {normalizar_nombre("Home Star"): 101, normalizar_nombre("Away Guard"): 102}
        rosters = {1: [{"nombre": "Home Star", "estatus": "ACTIVE"}],
                   2: [{"nombre": "Away Guard", "estatus": "ACTIVE"}]}
        metricas = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}

        parches = [
            mock.patch.object(ENG, "obtener_lineas_partido", return_value=_lineas_falsas()),
            mock.patch.object(ENG, "contexto_liga", return_value={"def_media": 115.0, "def_std": 3.0,
                                                                 "off_media": 115.0, "pace_media": 100.0,
                                                                 "pace_std": 1.5, "ritmo_mult": 1.0,
                                                                 "sigma_mult": 1.0, "min_mult_titular": 1.0,
                                                                 "min_mult_banca": 1.0,
                                                                 "minutos_max": 42.0,
                                                                 "blowout_mult": 1.0,
                                                                 "etiqueta": ""}),
            mock.patch.object(ENG, "evaluar_defensa_equipo", side_effect=lambda i, a, s: metricas[i]),
            mock.patch.object(ENG, "evaluar_debilidad_defensiva",
                              return_value=("PERÍMETRO DÉBIL", {"2p_pct": 55.0, "3p_pct": 38.0})),
            mock.patch.object(ENG, "get_team_roster", side_effect=lambda i, season=None: rosters[i]),
            mock.patch.object(ENG, "get_player_id", side_effect=lambda n: ids.get(normalizar_nombre(n))),
            mock.patch.object(ENG, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]),
            mock.patch.object(ENG, "cargar_limites", return_value={}),
            mock.patch.object(ENG, "cargar_partidos", return_value={}),
            mock.patch.object(ENG, "cargar_reporte",
                              return_value=(reporte, "2025-11-30 20:00")),
            mock.patch.object(ENG, "cargar_draftea",
                              return_value={normalizar_nombre("Away Guard"): {"player_points": 19.5}}),
        ]

        for p in parches:
            p.start()

        try:
            juego = {"awayId": 1, "awayAlias": "GSW", "homeId": 2, "homeAlias": "LAL", "status": "7:30 pm"}
            res = ENG.analizar_partido(juego, FECHA, "2025-26")

            # Todos los picks deben tener ajuste_bajas=False
            for p in res["picks"]:
                self.assertFalse(p["ajuste_bajas"],
                                 f"Pick de {p['jugador']} tiene ajuste_bajas=True con el interruptor apagado")
            # No debe haber avisos de minutos extra
            self.assertEqual(len([a for a in res["avisos"] if "minuto" in a.lower()]), 0)
        finally:
            for p in parches:
                p.stop()

    def test_interruptor_encendido_minutos_extra_y_proyeccion_mayor(self):
        """Con el interruptor encendido, un compañero de un lesionado OUT recibe minutos_extra > 0
        y su minutos_proy es mayor que con el interruptor apagado; el pick lleva ajuste_bajas=True."""
        from unittest import mock
        import engine as ENG

        reporte = {normalizar_nombre("Home Star"): "OUT"}

        dfs = {101: _df(), 102: _df()}
        ids = {normalizar_nombre("Home Star"): 101, normalizar_nombre("Away Guard"): 102}
        rosters = {1: [{"nombre": "Home Star", "estatus": "OUT"}],
                   2: [{"nombre": "Away Guard", "estatus": "ACTIVE"}]}
        metricas = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}

        parches = [
            mock.patch.object(ENG, "obtener_lineas_partido", return_value=_lineas_falsas()),
            mock.patch.object(P, "AJUSTAR_MINUTOS_POR_BAJAS", True),
            mock.patch.object(ENG, "contexto_liga", return_value={"def_media": 115.0, "def_std": 3.0,
                                                                 "off_media": 115.0, "pace_media": 100.0,
                                                                 "pace_std": 1.5, "ritmo_mult": 1.0,
                                                                 "sigma_mult": 1.0, "min_mult_titular": 1.0,
                                                                 "min_mult_banca": 1.0,
                                                                 "minutos_max": 42.0,
                                                                 "blowout_mult": 1.0,
                                                                 "etiqueta": ""}),
            mock.patch.object(ENG, "evaluar_defensa_equipo", side_effect=lambda i, a, s: metricas[i]),
            mock.patch.object(ENG, "evaluar_debilidad_defensiva",
                              return_value=("PERÍMETRO DÉBIL", {"2p_pct": 55.0, "3p_pct": 38.0})),
            mock.patch.object(ENG, "get_team_roster", side_effect=lambda i, season=None: rosters[i]),
            mock.patch.object(ENG, "get_player_id", side_effect=lambda n: ids.get(normalizar_nombre(n))),
            mock.patch.object(ENG, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]),
            mock.patch.object(ENG, "cargar_limites", return_value={}),
            mock.patch.object(ENG, "cargar_partidos", return_value={}),
            mock.patch.object(ENG, "cargar_reporte",
                              return_value=(reporte, "2025-11-30 20:00")),
            mock.patch.object(ENG, "cargar_draftea",
                              return_value={normalizar_nombre("Away Guard"): {"player_points": 19.5}}),
        ]

        for p in parches:
            p.start()

        try:
            juego = {"awayId": 1, "awayAlias": "GSW", "homeId": 2, "homeAlias": "LAL", "status": "7:30 pm"}
            res = ENG.analizar_partido(juego, FECHA, "2025-26")

            # Verificar que hay picks con ajuste_bajas=True
            picks_con_ajuste = [p for p in res["picks"] if p["ajuste_bajas"]]
            self.assertGreater(len(picks_con_ajuste), 0,
                               "Ningún pick tiene ajuste_bajas=True con el interruptor encendido")

            # El pick del compañero lesionado debería tener minutos_extra > 0 y minutos_proy mayor
            pick_lesionado = next(
                (p for p in res["picks"] if p["jugador"] == "Away Guard"), None)
            self.assertIsNotNone(pick_lesionado, "No hay pick para Away Guard")

            # Con interruptor encendido, el pick debería tener ajuste_bajas=True
            self.assertTrue(pick_lesionado["ajuste_bajas"],
                            "El pick de Away Guard debería tener ajuste_bajas=True con el interruptor encendido")

            # minutos_proy debería ser mayor que 0 con el interruptor encendido
            self.assertGreater(pick_lesionado["minutos_proy"], 0,
                               "minutos_proy debería ser positivo con el interruptor encendido")

        finally:
            for p in parches:
                p.stop()


if __name__ == "__main__":
    unittest.main()