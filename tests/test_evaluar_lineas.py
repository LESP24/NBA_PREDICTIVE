"""
evaluar_lineas.py: mide el modelo sobre las líneas guardadas, en solo lectura.
Todo con una base temporal: no toca picks.db real.
"""
import sys
sys.path.insert(0, '.')
import hashlib
import os
import sqlite3
import tempfile
import unittest

import evaluar_lineas as E
import pick_log


def _fila(**kw):
    base = dict(fecha='2026-11-25', jugador='J', mercado='player_assists', linea=4.5, proyeccion=5.0, sigma=2.0,
                minutos_proy=30.0, minutos_real=30.0, prob_modelo_over=0.6, prob_justa_over=0.5, companeros_out=1,
                version='abc', valor_real=6.0)
    base.update(kw)
    return base


class TestEvaluarLineas(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp
        try:
            pick_log._conectar().close()
        finally:
            pick_log.DB_PATH = orig
        filas = [
            _fila(valor_real=6.0, minutos_real=33.0),                              # OVER
            _fila(valor_real=3.0, prob_modelo_over=0.4, minutos_real=27.0),        # UNDER
            _fila(linea=5.0, valor_real=5.0),                                      # push: no cuenta
            _fila(version='abc+cal'),                                              # ya calibrada: grupo aparte
            _fila(fecha='2026-11-24'),                                             # otro día
            _fila(valor_real=None),                                                # sin resultado
        ]
        conn = sqlite3.connect(self.tmp)
        for f in filas:
            conn.execute(f"INSERT INTO lineas ({','.join(f)}) VALUES ({','.join('?' * len(f))})", list(f.values()))
        conn.commit()
        conn.close()

    def tearDown(self):
        os.unlink(self.tmp)

    def test_cuenta_y_mide_sin_calibracion(self):
        t = E.evaluar('2026-11-25', ruta=self.tmp)['sin_calibracion']['TOTAL']
        self.assertEqual(t['n'], 2)                       # el push y los otros días/sin resultado no cuentan
        self.assertAlmostEqual(t['over_real'], 0.5)
        self.assertAlmostEqual(t['p_modelo'], 0.5)
        self.assertAlmostEqual(t['brier_modelo'], 0.16)   # ((0.6-1)^2 + (0.4-0)^2) / 2
        self.assertAlmostEqual(t['brier_mercado'], 0.25)
        self.assertAlmostEqual(t['err_proy'], -0.5)       # (+1 y -2)
        self.assertAlmostEqual(t['err_min'], 0.0)         # (+3 y -3)
        self.assertIsNotNone(t['p_corregida'])

    def test_las_lineas_con_calibracion_van_aparte_y_sin_replica(self):
        c = E.evaluar('2026-11-25', ruta=self.tmp)['con_calibracion']['TOTAL']
        self.assertEqual(c['n'], 1)
        self.assertIsNone(c['p_corregida'])               # ya vienen corregidas: no se corrigen otra vez

    def test_rango_de_fechas(self):
        t = E.evaluar('2026-11-24', '2026-11-25', ruta=self.tmp)['sin_calibracion']['TOTAL']
        self.assertEqual(t['n'], 3)

    def test_la_correccion_sube_el_over_en_asistencias(self):
        r = _fila()
        sin = E._p_over(r['mercado'], r['proyeccion'], r['sigma'], r['linea'])
        self.assertGreater(E.p_over_corregida(r), sin)    # minutos extra con 1 compañero fuera

    def test_puntos_no_reciben_minutos_extra(self):
        r = _fila(mercado='player_points', linea=20.5, proyeccion=20.5, sigma=6.0, companeros_out=2)
        # sin minutos extra y con la sigma mayor, la probabilidad se queda muy cerca de la de partida
        sin = E._p_over(r['mercado'], r['proyeccion'], r['sigma'], r['linea'])
        self.assertLess(abs(E.p_over_corregida(r) - sin), 0.03)

    def test_es_solo_lectura(self):
        def huella():
            with open(self.tmp, 'rb') as f:
                return hashlib.sha256(f.read()).hexdigest()
        antes = huella()
        E.evaluar('2026-11-25', ruta=self.tmp)
        self.assertEqual(huella(), antes)


if __name__ == '__main__':
    unittest.main()