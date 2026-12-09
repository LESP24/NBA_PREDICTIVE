"""
Aviso informativo: marcador, total y spread sin ajuste por bajas (USAR_LESIONES_EQUIPO apagado).
"""
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import unittest
from unittest import mock

import parametros as P
import engine as ENG
from utils import normalizar_nombre
from test_ajuste_bajas import _df, _lineas_falsas, FECHA
from sin_calibracion import sin_red


def _analizar(reporte):
    dfs = {101: _df(), 102: _df()}
    ids = {normalizar_nombre("Home Star"): 101, normalizar_nombre("Away Guard"): 102}
    rosters = {1: [{"nombre": "Home Star", "estatus": "ACTIVE"}],
               2: [{"nombre": "Away Guard", "estatus": "ACTIVE"}]}
    metricas = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}
    ctx = {"def_media": 115.0, "def_std": 3.0, "off_media": 115.0, "pace_media": 100.0,
           "pace_std": 1.5, "ritmo_mult": 1.0, "sigma_mult": 1.0, "min_mult_titular": 1.0,
           "min_mult_banca": 1.0, "minutos_max": 42.0, "blowout_mult": 1.0, "etiqueta": ""}
    parches = [
        sin_red(),
        mock.patch.object(ENG, "obtener_lineas_partido", return_value=_lineas_falsas()),
        mock.patch.object(ENG, "contexto_liga", return_value=ctx),
        mock.patch.object(ENG, "evaluar_defensa_equipo", side_effect=lambda i, a, s: metricas[i]),
        mock.patch.object(ENG, "evaluar_debilidad_defensiva",
                          return_value=("PERIMETRO DEBIL", {"2p_pct": 55.0, "3p_pct": 38.0})),
        mock.patch.object(ENG, "get_team_roster", side_effect=lambda i, season=None: rosters[i]),
        mock.patch.object(ENG, "get_player_id", side_effect=lambda n: ids.get(normalizar_nombre(n))),
        mock.patch.object(ENG, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]),
        mock.patch.object(ENG, "cargar_limites", return_value={}),
        mock.patch.object(ENG, "cargar_partidos", return_value={}),
        mock.patch.object(ENG, "cargar_reporte", return_value=(reporte, "2025-11-30 20:00")),
        mock.patch.object(ENG, "cargar_draftea",
                          return_value={normalizar_nombre("Away Guard"): {"player_points": 19.5}}),
    ]
    for p in parches:
        p.start()
    try:
        juego = {"awayId": 1, "awayAlias": "GSW", "homeId": 2, "homeAlias": "LAL", "status": "7:30 pm"}
        return ENG.analizar_partido(juego, FECHA, "2025-26")
    finally:
        for p in parches:
            p.stop()


@sin_red()
class TestAvisoSinAjusteBajas(unittest.TestCase):
    def test_avisa_si_hay_bajas_y_el_interruptor_esta_apagado(self):
        with mock.patch.object(P, "USAR_LESIONES_EQUIPO", False), mock.patch.object(P, "MARCADOR_CON_BAJAS", False):
            res = _analizar({normalizar_nombre("Home Star"): "OUT"})
        avisos = [a for a in res["avisos"] if "SIN ajuste por bajas" in a]
        self.assertEqual(len(avisos), 1)
        self.assertIn("GSW: 1", avisos[0])

    def test_no_avisa_si_no_hay_bajas(self):
        with mock.patch.object(P, "USAR_LESIONES_EQUIPO", False), mock.patch.object(P, "MARCADOR_CON_BAJAS", False):
            res = _analizar({})
        self.assertEqual(len([a for a in res["avisos"] if "SIN ajuste por bajas" in a]), 0)


if __name__ == "__main__":
    unittest.main()