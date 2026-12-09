"""
Pruebas de MERCADOS_SOLO_OVER: no se juegan UNDER de robos ni de bloqueos.
Todo con mocks: no toca picks.db ni consume créditos de The Odds API.
"""
import sys
sys.path.insert(0, '.')
import unittest
from unittest import mock

import pandas as pd

import engine
import parametros as P
from utils import normalizar_nombre
from sin_calibracion import sin_calibracion, sin_red

FECHA = '2026-01-10'
JUEGO = {'awayId': 1, 'awayAlias': 'GSW', 'homeId': 2, 'homeAlias': 'LAL', 'status': '7:30 pm'}

JUGADORES = {  # nombre: (id, equipo)
    'Home Star':   (101, 2),
    'Home Scorer': (102, 2),
    'Home Big':    (103, 2),
    'Away Guard':  (201, 1),
    'Away Wing':   (202, 1),
}
IDS = {normalizar_nombre(n): pid for n, (pid, _) in JUGADORES.items()}
ROSTERS = {eq: [{'nombre': n, 'estatus': 'ACTIVE'} for n, (_, e) in JUGADORES.items() if e == eq]
           for eq in (1, 2)}
METRICAS = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}
CTX = {'def_media': 115.0, 'def_std': 3.0, 'off_media': 115.0, 'pace_media': 100.0,
       'pace_std': 1.5, 'min_mult_titular': 1.04, 'min_mult_banca': 0.90,
       'minutos_max': 43.0, 'ritmo_mult': 0.985, 'blowout_mult': 0.7,
       'sigma_mult': 1.0, 'etiqueta': 'regular'}


def hacer_df(n=40, pts=20.0, reb=8.0, ast=5.0, minutos=30.0, fga=15.0, pf=2.0,
             fecha_juego=FECHA, dias_ultimo=3, stl=1.0, blk=0.5):
    """Game log sintético; stl y blk son robos y bloqueos POR PARTIDO."""
    ultimo = pd.to_datetime(fecha_juego) - pd.Timedelta(days=dias_ultimo)
    fechas = [ultimo - pd.Timedelta(days=2 * i) for i in range(n)]
    rivales = ['GSW' if i % 2 == 0 else 'BOS' for i in range(n)]
    return pd.DataFrame({
        'GAME_DATE': fechas,
        'MATCHUP': [f'LAL vs. {r}' if i % 3 else f'LAL @ {r}' for i, r in enumerate(rivales)],
        'MIN': [minutos] * n, 'PTS': [pts] * n, 'REB': [reb] * n, 'AST': [ast] * n,
        'FG3M': [2.0] * n, 'STL': [stl] * n, 'BLK': [blk] * n,
        'FGA': [fga] * n, 'PF': [pf] * n,
    })


def _casino(linea):
    return {'linea': linea, 'over': 1.91, 'under': 1.91, 'n_casas': 4, 'n_casas_total': 5}


def lineas_casino():
    return {
        'Home Scorer': {'porcentaje_absorcion': 0.15, 'mercados': {
            'player_points': _casino(19.5),
            'player_steals': _casino(1.5),
            'player_blocks': _casino(1.0),
        }},
        'Home Big': {'porcentaje_absorcion': 0.15, 'mercados': {
            'player_rebounds': _casino(12.5),
        }},
    }


def draftea_default():
    return {
        'Home Scorer': {'player_points': [{'linea': 19.5, 'precio': 1.80}]},
        'Home Big': {'player_rebounds': [{'linea': 12.5, 'precio': 1.80}]},
        'Home Star': {'player_steals': [{'linea': 0.5, 'precio': 1.90}],
                      'player_blocks': [{'linea': 0.0, 'precio': 1.90}]},
        'Away Guard': {'player_assists': [{'linea': 7.5, 'precio': 1.90}]},
    }


def correr(filtro, stl, blk, lineas=None, draftea=None, pts_scorer=22.0, reb_big=12.0):
    """Corre analizar_partido con MERCADOS_SOLO_OVER = filtro y todo mockeado."""
    lineas = lineas_casino() if lineas is None else lineas
    draftea = draftea_default() if draftea is None else draftea
    dfs = {
        101: hacer_df(pts=25.0, stl=stl, blk=blk),
        102: hacer_df(pts=pts_scorer, stl=stl, blk=blk),
        103: hacer_df(reb=reb_big, stl=stl, blk=blk),
        201: hacer_df(stl=stl, blk=blk),
        202: hacer_df(stl=stl, blk=blk),
    }
    original = P.MERCADOS_SOLO_OVER
    P.MERCADOS_SOLO_OVER = filtro
    try:
        with sin_red(), mock.patch.object(engine, 'obtener_lineas_partido', return_value=(lineas, {})), \
             mock.patch.object(engine, 'contexto_liga', return_value=CTX), \
             mock.patch.object(engine, 'evaluar_defensa_equipo', side_effect=lambda i, a, s: METRICAS[i]), \
             mock.patch.object(engine, 'evaluar_debilidad_defensiva',
                               return_value=('PERIMETRO DEBIL', {'2p_pct': 55.0, '3p_pct': 38.0})), \
             mock.patch.object(engine, 'get_team_roster', side_effect=lambda i, season=None: ROSTERS[i]), \
             mock.patch.object(engine, 'get_player_id', side_effect=lambda n: IDS.get(normalizar_nombre(n))), \
             mock.patch.object(engine, 'get_gamelog_extendido', side_effect=lambda pid, f, s: dfs[pid]), \
             mock.patch.object(engine, 'cargar_limites', return_value={}), \
             mock.patch.object(engine, 'cargar_partidos', return_value={}), \
             mock.patch.object(engine, 'cargar_reporte', return_value=({}, '2026-01-09 20:00')), \
             mock.patch.object(engine, 'cargar_draftea',
                               return_value={normalizar_nombre(k): v for k, v in draftea.items()}):
            return engine.analizar_partido(JUEGO, FECHA, '2025-26')
    finally:
        P.MERCADOS_SOLO_OVER = original


@sin_calibracion()
class TestSoloOver(unittest.TestCase):

    @staticmethod
    def _under(res, mercado):
        return [p for p in res['picks'] if p['direccion'] == 'UNDER' and p['mercado'] == mercado]

    def test_sin_filtro_aparecen_under_de_robos_y_bloqueos(self):
        """Prueba que el escenario es válido: sin filtro, el motor SÍ genera esos UNDER."""
        res = correr((), stl=0.2, blk=0.1)
        self.assertTrue(self._under(res, 'player_steals'), "sin filtro debería haber UNDER de robos")
        self.assertTrue(self._under(res, 'player_blocks'), "sin filtro debería haber UNDER de bloqueos")

    def test_con_filtro_no_aparecen_under_de_robos_ni_bloqueos(self):
        """Mismos datos que la prueba anterior, con el filtro puesto."""
        res = correr(('Robos', 'Bloqueos'), stl=0.2, blk=0.1)
        self.assertTrue(res['picks'], "la corrida no generó ningún pick: la prueba sería vacía")
        self.assertEqual(self._under(res, 'player_steals'), [])
        self.assertEqual(self._under(res, 'player_blocks'), [])

    def test_over_de_robos_y_bloqueos_no_cambia_con_el_filtro(self):
        """El OVER es idéntico (fuente, mercado, línea y probabilidad) con y sin filtro."""
        def overs(res):
            filas = [(p['fuente'], p['mercado'], p['linea'], p.get('prob_final'))
                     for p in res['picks']
                     if p['direccion'] == 'OVER' and p['mercado'] in ('player_steals', 'player_blocks')]
            return sorted(filas, key=str)

        sin = overs(correr((), stl=1.0, blk=0.5))
        con = overs(correr(('Robos', 'Bloqueos'), stl=1.0, blk=0.5))
        self.assertTrue([f for f in sin if f[1] == 'player_steals'], "debería haber OVER de robos")
        self.assertTrue([f for f in sin if f[1] == 'player_blocks'], "debería haber OVER de bloqueos")
        self.assertEqual(sin, con)

    def test_under_de_puntos_y_rebotes_se_conservan_con_el_filtro(self):
        lineas = {
            'Home Scorer': {'porcentaje_absorcion': 0.15, 'mercados': {'player_points': _casino(30.0)}},
            'Home Big': {'porcentaje_absorcion': 0.15, 'mercados': {'player_rebounds': _casino(15.0)}},
        }
        res = correr(('Robos', 'Bloqueos'), stl=1.0, blk=0.5, lineas=lineas, draftea={},
                     pts_scorer=25.0, reb_big=8.0)
        self.assertTrue(self._under(res, 'player_points'), "UNDER de puntos debería conservarse")
        self.assertTrue(self._under(res, 'player_rebounds'), "UNDER de rebotes debería conservarse")


if __name__ == '__main__':
    unittest.main()