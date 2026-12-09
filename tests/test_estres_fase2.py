"""
Fase 2: guardar en picks.db la prueba de estrés y los extras de minutos/puntos, para poder medirlos.
Todo con bases temporales y mocks: no toca picks.db real.
"""
import sys
sys.path.insert(0, '.')
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import engine
import parametros as P
import pick_log
from projection import proyectar_jugador
from test_solo_over import (CTX, IDS, JUEGO, METRICAS, FECHA, ROSTERS, _casino, correr, hacer_df)
from utils import normalizar_nombre
from sin_calibracion import sin_calibracion, sin_red

NUEVAS = pick_log.CAMPOS_FASE2


def _columnas(db, tabla):
    conn = sqlite3.connect(db)
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")]
    conn.close()
    return cols


class BaseTemporal(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp

    def tearDown(self):
        pick_log.DB_PATH = self.orig
        if os.path.exists(self.tmp):
            os.unlink(self.tmp)

    def filas(self, tabla, where="1=1"):
        conn = sqlite3.connect(self.tmp)
        conn.row_factory = sqlite3.Row
        out = conn.execute(f"SELECT * FROM {tabla} WHERE {where} ORDER BY id").fetchall()
        conn.close()
        return out


class TestMigracion(BaseTemporal):
    def _base_vieja(self):
        """Base como la de antes de la Fase 2: tablas sin las columnas nuevas y con filas."""
        conn = sqlite3.connect(self.tmp)
        conn.execute(pick_log.SCHEMA)
        conn.execute(pick_log.SCHEMA_LINEAS)
        conn.execute("INSERT INTO picks (fecha, jugador, mercado, direccion, fuente, linea, prob_final, resultado) "
                     "VALUES ('2026-11-20', 'Viejo', 'player_points', 'UNDER', 'Oficial', 20.5, 0.61, 'WIN')")
        conn.execute("INSERT INTO lineas (fecha, jugador, mercado, linea, proyeccion) "
                     "VALUES ('2026-11-20', 'Viejo', 'player_points', 20.5, 19.0)")
        conn.commit()
        conn.close()

    def test_la_base_vieja_no_tiene_las_columnas(self):
        self._base_vieja()
        for tabla in ("picks", "lineas"):
            self.assertFalse(set(NUEVAS) & set(_columnas(self.tmp, tabla)))

    def test_agrega_las_columnas_sin_tocar_las_filas_viejas(self):
        self._base_vieja()
        pick_log._conectar().close()
        for tabla in ("picks", "lineas"):
            self.assertTrue(set(NUEVAS) <= set(_columnas(self.tmp, tabla)), tabla)
        p = self.filas("picks")
        self.assertEqual(len(p), 1)
        self.assertEqual((p[0]["id"], p[0]["jugador"], p[0]["prob_final"], p[0]["resultado"]), (1, "Viejo", 0.61, "WIN"))
        self.assertTrue(all(p[0][c] is None for c in NUEVAS))
        l = self.filas("lineas")
        self.assertEqual((len(l), l[0]["id"], l[0]["proyeccion"]), (1, 1, 19.0))
        self.assertTrue(all(l[0][c] is None for c in NUEVAS))

    def test_es_idempotente(self):
        self._base_vieja()
        pick_log._conectar().close()
        antes = {t: _columnas(self.tmp, t) for t in ("picks", "lineas")}
        pick_log._conectar().close()
        pick_log._conectar().close()
        self.assertEqual(antes, {t: _columnas(self.tmp, t) for t in ("picks", "lineas")})
        self.assertEqual(len(self.filas("picks")), 1)

    def test_base_nueva_tambien_las_tiene(self):
        pick_log._conectar().close()
        for tabla in ("picks", "lineas"):
            self.assertTrue(set(NUEVAS) <= set(_columnas(self.tmp, tabla)))


class TestRegistro(BaseTemporal):
    @classmethod
    def setUpClass(cls):
        with sin_calibracion():
            cls.res = correr((), stl=1.0, blk=0.5)

    def test_picks_guardan_estres_y_extras(self):
        pick_log.registrar_picks(self.res)
        filas = self.filas("picks")
        self.assertEqual(len(filas), len(self.res["picks"]))
        casino = [p for p in self.res["picks"] if p["fuente"] == "Oficial"]
        self.assertTrue(casino)
        for p in casino:
            f = next(x for x in filas if (x["jugador"], x["mercado"], x["fuente"]) ==
                     (p["jugador"], p["mercado"], p["fuente"]))
            for campo in NUEVAS:
                self.assertAlmostEqual(f[campo], p[campo], places=9, msg=campo)
            self.assertIsNotNone(f["p_estres"])

    def test_picks_de_partido_quedan_en_null(self):
        res = {**self.res, "picks": [], "picks_partido": [{
            "fecha": FECHA, "away": "GSW", "home": "LAL", "equipo": "-", "jugador": "GSW@LAL",
            "jugador_id": None, "mercado": "game_total", "direccion": "OVER", "fuente": "Draftea",
            "linea": 220.5, "precio": 1.9, "proyeccion": 224.0, "sigma": 18.0, "prob_modelo": 0.6,
            "prob_justa": 0.5, "prob_final": 0.55, "edge": 0.05, "ev": 0.04}]}
        pick_log.registrar_picks(res)
        f = self.filas("picks")[0]
        self.assertTrue(all(f[c] is None for c in NUEVAS))

    def test_lineas_con_pick_guardan_estres_y_sin_pick_quedan_en_null(self):
        pick_log.registrar_lineas(self.res)
        filas = self.filas("lineas")
        self.assertEqual(len(filas), len(self.res["lineas"]))
        con_pick = [f for f in filas if f["es_pick"] == 1]
        sin_pick = [f for f in filas if f["es_pick"] == 0]
        self.assertTrue(con_pick and sin_pick)
        for f in con_pick:
            self.assertIsNotNone(f["min_estres"])
            self.assertIsNotNone(f["p_estres"])
            self.assertIsNotNone(f["p_calibrada"])
        for f in sin_pick:
            self.assertTrue(f["min_estres"] is None and f["p_estres"] is None and f["p_calibrada"] is None)
        for f in filas:   # los extras se guardan en todas las líneas
            self.assertIsNotNone(f["minutos_extra"])
            self.assertIsNotNone(f["extra_puntos"])


class TestExtrasEnProyeccion(unittest.TestCase):
    def _proy(self, mercado="player_points", minutos=30.0, **kw):
        return proyectar_jugador(hacer_df(minutos=minutos), mercado, FECHA, "GSW", True, **kw)

    def test_sin_extras_vale_cero(self):
        r = self._proy()
        self.assertEqual((r["minutos_extra"], r["extra_puntos"]), (0.0, 0.0))

    def test_minutos_extra_aplicados(self):
        base, con = self._proy(), self._proy(minutos_extra=3.0)
        self.assertAlmostEqual(con["minutos_extra"], con["minutos_proy"] - base["minutos_proy"], delta=0.11)
        self.assertGreater(con["minutos_extra"], 2.0)

    def test_minutos_extra_respeta_el_tope(self):
        r = self._proy(minutos=36.5, minutos_extra=5.0)
        self.assertLessEqual(r["minutos_proy"], P.MINUTOS_TOPE_JUGADOR)
        self.assertLess(r["minutos_extra"], 5.0)

    def test_extra_puntos_solo_en_mercados_con_puntos(self):
        self.assertEqual(self._proy("player_points", extra_puntos=2.0)["extra_puntos"], 2.0)
        self.assertEqual(self._proy("player_points_assists", extra_puntos=2.0)["extra_puntos"], 2.0)
        self.assertEqual(self._proy("player_rebounds", extra_puntos=2.0)["extra_puntos"], 0.0)


def _correr_con_baja(reporte):
    """Home Big está fuera; Home Scorer tiene línea de casino y de Draftea de puntos."""
    lineas = {'Home Scorer': {'mercados': {'player_points': _casino(19.5)}}}
    draftea = {normalizar_nombre('Home Scorer'): {'player_points': [{'linea': 19.5, 'precio': 1.80}]}}
    dfs = {101: hacer_df(), 102: hacer_df(pts=22.0), 103: hacer_df(), 201: hacer_df(), 202: hacer_df()}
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
         mock.patch.object(engine, 'cargar_draftea', return_value=draftea):
        return engine.analizar_partido(JUEGO, FECHA, '2025-26')


@sin_calibracion()
class TestCasinoVsDraftea(BaseTemporal):
    REPORTE = {normalizar_nombre('Home Big'): 'OUT'}

    def _por_fuente(self, res, fuente):
        picks = [p for p in res['picks'] if p['fuente'] == fuente and p['jugador'] == 'Home Scorer']
        self.assertEqual(len(picks), 1, fuente)
        return picks[0]

    def test_bandera_apagada_draftea_recibe_puntos_y_casino_nada(self):
        with mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', False):
            res = _correr_con_baja(self.REPORTE)
        casino, draftea = self._por_fuente(res, 'Oficial'), self._por_fuente(res, 'Draftea')
        self.assertEqual((casino['minutos_extra'], casino['extra_puntos']), (0.0, 0.0))
        self.assertEqual(draftea['minutos_extra'], 0.0)
        self.assertGreater(draftea['extra_puntos'], 0.0)

    def test_bandera_encendida_ambos_reciben_minutos_y_ninguno_puntos(self):
        with mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', True):
            res = _correr_con_baja(self.REPORTE)
        for fuente in ('Oficial', 'Draftea'):
            p = self._por_fuente(res, fuente)
            self.assertGreater(p['minutos_extra'], 0.0, fuente)
            self.assertEqual(p['extra_puntos'], 0.0, fuente)

    def test_se_guardan_en_la_base(self):
        with mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', False):
            res = _correr_con_baja(self.REPORTE)
        pick_log.registrar_picks(res)
        pick_log.registrar_lineas(res)
        d = self.filas("picks", "fuente='Draftea'")[0]
        c = self.filas("picks", "fuente='Oficial'")[0]
        self.assertGreater(d["extra_puntos"], 0.0)
        self.assertEqual(c["extra_puntos"], 0.0)
        self.assertEqual(self.filas("lineas")[0]["extra_puntos"], 0.0)   # las líneas son solo de casino


if __name__ == "__main__":
    unittest.main()