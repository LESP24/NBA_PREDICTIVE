"""
Pruebas de res["lineas"]: el motor devuelve TODAS las líneas de casino que analizó (con o sin pick),
con lo necesario para comparar la proyección contra la línea. Todo con mocks.
"""
import sys
sys.path.insert(0, '.')
import unittest
from unittest import mock

import pandas as pd

import engine
import parametros as P
from utils import normalizar_nombre
from sin_calibracion import sin_calibracion

FECHA = '2026-01-10'
JUEGO = {'awayId': 1, 'awayAlias': 'GSW', 'homeId': 2, 'homeAlias': 'LAL', 'status': '7:30 pm'}
JUGADORES = {'Home Scorer': (102, 2), 'Home Big': (103, 2), 'Away Guard': (201, 1)}
IDS = {normalizar_nombre(n): pid for n, (pid, _) in JUGADORES.items()}
ROSTERS = {eq: [{'nombre': n, 'estatus': 'ACTIVE'} for n, (_, e) in JUGADORES.items() if e == eq]
           for eq in (1, 2)}
METRICAS = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}
CTX = {'def_media': 115.0, 'def_std': 3.0, 'off_media': 115.0, 'pace_media': 100.0,
       'pace_std': 1.5, 'min_mult_titular': 1.04, 'min_mult_banca': 0.90,
       'minutos_max': 43.0, 'ritmo_mult': 0.985, 'blowout_mult': 0.7,
       'sigma_mult': 1.0, 'etiqueta': 'regular'}


def hacer_df(n=40, pts=20.0, reb=8.0, ast=5.0, minutos=30.0, stl=1.0, blk=0.5):
    ultimo = pd.to_datetime(FECHA) - pd.Timedelta(days=3)
    fechas = [ultimo - pd.Timedelta(days=2 * i) for i in range(n)]
    return pd.DataFrame({
        'GAME_DATE': fechas,
        'MATCHUP': [f'LAL vs. {"GSW" if i % 2 == 0 else "BOS"}' for i in range(n)],
        'MIN': [minutos] * n, 'PTS': [pts] * n, 'REB': [reb] * n, 'AST': [ast] * n,
        'FG3M': [2.0] * n, 'STL': [stl] * n, 'BLK': [blk] * n, 'FGA': [15.0] * n, 'PF': [2.0] * n,
    })


def _casino(linea, over=1.91, under=1.91):
    return {'linea': linea, 'over': over, 'under': under, 'n_casas': 4, 'n_casas_total': 5}


def correr(filtro=('Robos', 'Bloqueos')):
    # Home Scorer: 22 pts proyectados vs línea 19.5 (hay pick); Home Big: 12 reb vs 12.5 (sin pick)
    lineas = {
        'Home Scorer': {'mercados': {'player_points': _casino(19.5), 'player_steals': _casino(1.5)}},
        'Home Big': {'mercados': {'player_rebounds': _casino(12.5)}},
    }
    draftea = {'Home Scorer': {'player_points': [{'linea': 19.5, 'precio': 1.80}]}}
    dfs = {102: hacer_df(pts=22.0, stl=0.2), 103: hacer_df(reb=12.0), 201: hacer_df()}
    original = P.MERCADOS_SOLO_OVER
    P.MERCADOS_SOLO_OVER = filtro
    try:
        with mock.patch.object(engine, 'obtener_lineas_partido', return_value=(lineas, {})), \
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
class TestLineasEngine(unittest.TestCase):
    def test_devuelve_todas_las_lineas_de_casino_analizadas(self):
        res = correr()
        self.assertEqual(len(res['lineas']), 3)   # 3 líneas de casino; la de Draftea no cuenta

    def test_es_pick_coincide_con_los_picks_oficiales(self):
        res = correr()
        oficiales = [p for p in res['picks'] if p['fuente'] == 'Oficial']
        self.assertTrue(oficiales, "la corrida no generó picks: prueba vacía")
        self.assertEqual(sum(l['es_pick'] for l in res['lineas']), len(oficiales))
        self.assertGreater(len(res['lineas']), len(oficiales), "debe haber líneas sin pick")

    def test_direccion_pick_coincide_con_el_pick(self):
        res = correr()
        pick = next(p for p in res['picks'] if p['fuente'] == 'Oficial' and p['mercado'] == 'player_points')
        linea = next(l for l in res['lineas'] if l['mercado'] == 'player_points')
        self.assertEqual(linea['es_pick'], 1)
        self.assertEqual(linea['direccion_pick'], pick['direccion'])

    def test_linea_sin_pick_guarda_la_proyeccion_igual(self):
        res = correr()
        linea = next(l for l in res['lineas'] if l['mercado'] == 'player_rebounds')
        self.assertEqual(linea['es_pick'], 0)
        self.assertIsNone(linea['direccion_pick'])
        self.assertAlmostEqual(linea['proyeccion'], 12.0, delta=1.0)
        self.assertEqual(linea['linea'], 12.5)

    def test_campos_para_comparar_contra_la_linea(self):
        res = correr()
        for l in res['lineas']:
            self.assertEqual(l['precio_over'], 1.91)
            self.assertEqual(l['precio_under'], 1.91)
            self.assertAlmostEqual(l['prob_justa_over'], 0.5, places=6)
            self.assertTrue(0.0 < l['prob_modelo_over'] < 1.0)
            for campo in ('proyeccion', 'sigma', 'minutos_proy', 'equipo', 'jugador', 'jugador_id',
                          'fecha', 'away', 'home', 'tipo_juego', 'companeros_out', 'ajuste_bajas'):
                self.assertIsNotNone(l[campo], campo)
            self.assertTrue(l['version'])

    def test_pick_descartado_por_solo_over_igual_queda_registrado(self):
        res = correr(filtro=('Robos', 'Bloqueos'))     # UNDER de robos se descarta como pick
        l = next(x for x in res['lineas'] if x['mercado'] == 'player_steals')
        self.assertEqual(l['es_pick'], 0)
        res2 = correr(filtro=())
        l2 = next(x for x in res2['lineas'] if x['mercado'] == 'player_steals')
        self.assertEqual(l2['es_pick'], 1)

    def test_lineas_se_guardan_con_registrar_lineas(self):
        import os, tempfile
        import pick_log
        fd, tmp = tempfile.mkstemp(suffix='.db'); os.close(fd)
        orig = pick_log.DB_PATH; pick_log.DB_PATH = tmp
        try:
            self.assertEqual(pick_log.registrar_lineas(correr()), 3)
        finally:
            pick_log.DB_PATH = orig
            os.unlink(tmp)


class TestVersionCodigo(unittest.TestCase):
    def setUp(self):
        engine._version_codigo.cache_clear()

    def tearDown(self):
        engine._version_codigo.cache_clear()

    def _git(self, salidas):
        def fake(cmd, **kw):
            m = mock.Mock(); m.stdout = salidas[cmd[1]]; return m
        return mock.patch.object(engine.subprocess, 'run', side_effect=fake)

    def test_hash_limpio(self):
        with self._git({'rev-parse': 'abc1234\n', 'status': ''}):
            self.assertEqual(engine._version_codigo(), 'abc1234')

    def test_con_cambios_sin_confirmar_agrega_local(self):
        with self._git({'rev-parse': 'abc1234\n', 'status': ' M engine.py\n'}):
            self.assertEqual(engine._version_codigo(), 'abc1234+local')

    def test_sin_git_devuelve_desconocida(self):
        with mock.patch.object(engine.subprocess, 'run', side_effect=FileNotFoundError):
            self.assertEqual(engine._version_codigo(), 'desconocida')


if __name__ == '__main__':
    unittest.main()