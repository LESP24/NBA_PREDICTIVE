"""
Cada línea guarda cuántos minutos y tiros dejaron libres los lesionados de SU equipo
(minutos_liberados, tiros_liberados): medida de "bajas" más útil que contar OUT.
Incluye la migración de una tabla 'lineas' creada antes de estas columnas.
"""
import sys
sys.path.insert(0, '.')
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import pandas as pd

import engine
import parametros as P
import pick_log
from utils import normalizar_nombre
from sin_calibracion import sin_red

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


def hacer_df(n=40, pts=20.0, reb=8.0, ast=5.0, minutos=30.0, fga=15.0):
    ultimo = pd.to_datetime(FECHA) - pd.Timedelta(days=3)
    fechas = [ultimo - pd.Timedelta(days=2 * i) for i in range(n)]
    return pd.DataFrame({
        'GAME_DATE': fechas,
        'MATCHUP': [f'LAL vs. {"GSW" if i % 2 == 0 else "BOS"}' for i in range(n)],
        'MIN': [minutos] * n, 'PTS': [pts] * n, 'REB': [reb] * n, 'AST': [ast] * n,
        'FG3M': [2.0] * n, 'STL': [1.0] * n, 'BLK': [0.5] * n, 'FGA': [fga] * n, 'PF': [2.0] * n,
    })


def _casino(linea):
    return {'linea': linea, 'over': 1.91, 'under': 1.91, 'n_casas': 4, 'n_casas_total': 5}


def correr(reporte):
    lineas = {
        'Home Scorer': {'mercados': {'player_points': _casino(19.5)}},
        'Away Guard': {'mercados': {'player_points': _casino(19.5)}},
    }
    dfs = {102: hacer_df(pts=22.0), 103: hacer_df(minutos=30.0, fga=15.0), 201: hacer_df()}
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
         mock.patch.object(engine, 'cargar_reporte', return_value=(reporte, '2026-01-09 20:00')), \
         mock.patch.object(engine, 'cargar_draftea', return_value={}):
        return engine.analizar_partido(JUEGO, FECHA, '2025-26')


@sin_red()
class TestBajasEnLineas(unittest.TestCase):
    def test_con_un_out_en_el_equipo_guarda_sus_minutos_y_tiros(self):
        res = correr({normalizar_nombre('Home Big'): 'OUT'})
        l = next(x for x in res['lineas'] if x['jugador'] == 'Home Scorer')
        self.assertEqual(l['companeros_out'], 1)
        self.assertAlmostEqual(l['minutos_liberados'], 30.0, delta=1.0)
        self.assertAlmostEqual(l['tiros_liberados'], 15.0, delta=1.0)

    def test_la_baja_solo_cuenta_para_su_propio_equipo(self):
        res = correr({normalizar_nombre('Home Big'): 'OUT'})
        l = next(x for x in res['lineas'] if x['jugador'] == 'Away Guard')
        self.assertEqual(l['minutos_liberados'], 0.0)
        self.assertEqual(l['tiros_liberados'], 0.0)

    def test_sin_lesionados_guarda_cero_no_vacio(self):
        res = correr({})
        for l in res['lineas']:
            self.assertEqual(l['minutos_liberados'], 0.0)
            self.assertEqual(l['tiros_liberados'], 0.0)

    def test_questionable_cuenta_la_mitad(self):
        res = correr({normalizar_nombre('Home Big'): 'QUESTIONABLE'})
        l = next(x for x in res['lineas'] if x['jugador'] == 'Home Scorer')
        self.assertAlmostEqual(l['minutos_liberados'], 15.0, delta=1.0)


@sin_red()
class TestRegistroYMigracion(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp

    def tearDown(self):
        pick_log.DB_PATH = self.orig
        os.unlink(self.tmp)

    def _linea(self, **extra):
        d = {'fecha': '2026-11-20', 'away': 'BOS', 'home': 'NYK', 'equipo': 'NYK', 'jugador': 'A',
             'jugador_id': 1, 'mercado': 'player_points', 'linea': 20.5, 'precio_over': 1.9,
             'precio_under': 1.9, 'proyeccion': 22.0, 'sigma': 6.0, 'minutos_proy': 30.0,
             'prob_modelo_over': 0.6, 'prob_justa_over': 0.5, 'flags': None, 'companeros_out': 1,
             'ajuste_bajas': 0, 'version': 'abc', 'tipo_juego': 'regular', 'es_pick': 0,
             'direccion_pick': None, 'minutos_liberados': 33.5, 'tiros_liberados': 14.2}
        d.update(extra)
        return d

    def test_registrar_lineas_guarda_minutos_y_tiros_liberados(self):
        pick_log.registrar_lineas({'fecha': '2026-11-20', 'away': 'BOS', 'home': 'NYK',
                                   'lineas': [self._linea()]})
        c = sqlite3.connect(self.tmp)
        fila = c.execute('SELECT minutos_liberados, tiros_liberados FROM lineas').fetchone()
        c.close()
        self.assertEqual(fila, (33.5, 14.2))

    def test_migra_una_tabla_lineas_antigua_sin_perder_filas(self):
        c = sqlite3.connect(self.tmp)
        c.execute("""CREATE TABLE lineas (id INTEGER PRIMARY KEY AUTOINCREMENT, creado TEXT,
                     fecha TEXT NOT NULL, away TEXT, home TEXT, equipo TEXT, jugador TEXT NOT NULL,
                     jugador_id INTEGER, mercado TEXT NOT NULL, linea REAL NOT NULL, precio_over REAL,
                     precio_under REAL, proyeccion REAL, sigma REAL, minutos_proy REAL,
                     prob_modelo_over REAL, prob_justa_over REAL, flags TEXT, companeros_out INTEGER,
                     ajuste_bajas INTEGER, version TEXT, tipo_juego TEXT, es_pick INTEGER,
                     direccion_pick TEXT, valor_real REAL, minutos_real REAL)""")
        c.execute("INSERT INTO lineas (fecha, jugador, mercado, linea) VALUES ('2026-11-17','Viejo','player_points',10.5)")
        c.commit(); c.close()
        pick_log._conectar().close()
        c = sqlite3.connect(self.tmp)
        cols = {r[1] for r in c.execute('PRAGMA table_info(lineas)')}
        filas = c.execute('SELECT jugador, minutos_liberados FROM lineas').fetchall()
        c.close()
        self.assertIn('minutos_liberados', cols)
        self.assertIn('tiros_liberados', cols)
        self.assertEqual(filas, [('Viejo', None)])


if __name__ == '__main__':
    unittest.main()