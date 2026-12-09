"""
Fase 3: el filtro de la prueba de estrés decide qué jugadas son oficiales, ordena por p_estres,
muestra las descartadas con su motivo y arma el parlay solo con las aprobadas.
Todo con mocks y bases temporales: no toca picks.db real.
"""
import sys
sys.path.insert(0, '.')
import hashlib
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import engine
import filtro_sobre_db
import formato
import parametros as P
import pick_log
from test_solo_over import _casino, correr


# Estas pruebas miden el filtro de estrés con el edge de siempre: los interruptores del edge encogido, de la
# comparación con Draftea y del k calibrado tienen sus propias pruebas (test_edge_encogido.py).
_SIN_EDGE_ENCOGIDO = mock.patch.multiple(P, EDGE_SOBRE_P_FINAL=False, DRAFTEA_VS_MERCADO=False,
                                         USAR_K_CALIBRADO=False, FILTRO_EDGE_EXCESIVO=False,
                                         ESTRES_BIDIRECCIONAL=False, UNA_APUESTA_POR_JUGADOR=False,
                                         UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False,
                                         AJUSTE_MIN_ESCENARIO=False, GUARDAR_ETIQUETAS_RIVAL=False,
                                         SOMBRA_EXTRAS_UNDER=False, RADAR_CONTEXTO=False)


def setUpModule():
    _SIN_EDGE_ENCOGIDO.start()


def tearDownModule():
    _SIN_EDGE_ENCOGIDO.stop()


def _con_filtro(**kw):
    with mock.patch.object(P, 'FILTRAR_POR_ESTRES', True):
        return correr(**kw)


def _sin_filtro(**kw):
    with mock.patch.object(P, 'FILTRAR_POR_ESTRES', False):
        return correr(**kw)


def _clave(p):
    return (p['fuente'], p['jugador'], p['mercado'], p['direccion'], p['linea'])


def _sin_motivo(p):
    return {k: v for k, v in p.items() if k not in ('motivos_descarte', 'codigos_descarte')}


ESCENARIO = dict(filtro=(), stl=1.0, blk=0.5)


class TestFiltroEnElMotor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.on = _con_filtro(**ESCENARIO)
        cls.off = _sin_filtro(**ESCENARIO)

    def test_el_escenario_tiene_aprobadas_y_descartadas(self):
        self.assertTrue(self.on['picks'])
        self.assertTrue(self.on['descartados'])

    def test_aprobadas_mas_descartadas_son_los_picks_de_antes(self):
        antes = sorted(self.off['picks'], key=_clave)
        ahora = sorted(self.on['picks'] + [_sin_motivo(p) for p in self.on['descartados']], key=_clave)
        self.assertEqual(antes, ahora)

    def test_las_aprobadas_pasan_todos_los_filtros(self):
        for p in self.on['picks']:
            self.assertIsNotNone(p['p_estres'])
            self.assertEqual(p['motivos_filtro'], [])
            self.assertFalse(p['mercado'] == 'player_points' and p['direccion'] == 'OVER')

    def test_las_descartadas_traen_motivos(self):
        for p in self.on['descartados']:
            self.assertTrue(p['motivos_descarte'])

    def test_ordenadas_por_p_estres_dentro_de_cada_fuente(self):
        for fuente in ('Draftea', 'Oficial'):
            ps = [p['p_estres'] for p in self.on['picks'] if p['fuente'] == fuente]
            self.assertEqual(ps, sorted(ps, reverse=True))

    def test_el_parlay_solo_usa_aprobadas(self):
        aprobadas = {_clave(p) for p in self.on['picks']}
        for parlay in self.on['parlays'].values():
            for pierna in parlay['piernas']:
                self.assertIn(_clave(pierna), aprobadas)

    def test_apagado_se_comporta_como_antes(self):
        self.assertEqual(self.off['descartados'], [])
        for fuente in ('Draftea', 'Oficial'):
            cal = [p['calidad'] for p in self.off['picks'] if p['fuente'] == fuente]
            self.assertEqual(cal, sorted(cal, reverse=True))
        self.assertNotIn('DESCARTADAS', formato.a_texto(self.off))


class TestDrafteaSinMercado(unittest.TestCase):
    def test_umbral_sin_cuota_no_se_puede_validar_y_se_descarta(self):
        res = _con_filtro(filtro=(), stl=1.0, blk=0.5, lineas={}, draftea={'Home Big': {'player_rebounds': [8.5]}})
        self.assertEqual(res['picks'], [])
        self.assertEqual(len(res['descartados']), 1)
        d = res['descartados'][0]
        self.assertEqual(d['fuente'], 'Draftea')
        self.assertIsNone(d['p_estres'])
        self.assertIn('sin probabilidad justa', d['motivos_descarte'][0])


class TestFormato(unittest.TestCase):
    def test_pass_cuando_nada_supera_la_prueba(self):
        # solo puntos OVER: bloqueado por el diagnóstico
        lineas = {'Home Scorer': {'mercados': {'player_points': _casino(19.5)}}}
        res = _con_filtro(filtro=(), stl=1.0, blk=0.5, lineas=lineas, draftea={}, pts_scorer=22.0)
        self.assertEqual(res['picks'], [])
        self.assertTrue(res['descartados'])
        texto = formato.a_texto(res)
        self.assertIn('PASS: ninguna jugada supera la prueba de estrés.', texto)
        self.assertIn('DESCARTADAS POR LA PRUEBA DE ESTRÉS', texto)
        self.assertIn('Puntos OVER', texto)
        self.assertNotIn('Nada cumplió los umbrales', texto)

    def test_sin_pass_si_hay_aprobadas(self):
        res = _con_filtro(**ESCENARIO)
        self.assertTrue(res['picks'])
        texto = formato.a_texto(res)
        self.assertNotIn('PASS:', texto)
        self.assertIn('DESCARTADAS POR LA PRUEBA DE ESTRÉS', texto)

    def test_limite_de_descartadas_mostradas(self):
        res = _con_filtro(**ESCENARIO)
        falsas = [dict(res['descartados'][0]) for _ in range(P.MAX_DESCARTADAS_MOSTRADAS + 4)]
        texto = formato.a_texto({**res, 'descartados': falsas})
        self.assertIn('… y 4 más', texto)

    def test_apagado_conserva_el_mensaje_de_siempre(self):
        lineas = {'Home Scorer': {'mercados': {'player_points': _casino(19.5)}}}
        res = _sin_filtro(filtro=(), stl=1.0, blk=0.5, lineas=lineas, draftea={}, pts_scorer=22.0)
        texto = formato.a_texto(res)
        self.assertNotIn('PASS:', texto)


def _p(nombre, equipo, calidad, p_estres, flags=None, minutos_extra=0.0):
    return {'jugador_norm': nombre, 'equipo': equipo, 'calidad': calidad, 'p_estres': p_estres,
            'prob_final': 0.6, 'flags': flags or [], 'minutos_extra': minutos_extra}


class TestParlay(unittest.TestCase):
    def test_orden_por_p_estres(self):
        picks = [_p('a', 'X', 0.30, 0.56), _p('b', 'Y', 0.20, 0.70), _p('c', 'Z', 0.10, 0.65)]
        with mock.patch.object(P, 'MAX_PIERNAS_PARLAY', 2):
            por_calidad = engine.armar_parlay(picks)
            por_estres = engine.armar_parlay(picks, orden='p_estres')
        self.assertEqual([p['jugador_norm'] for p in por_calidad['piernas']], ['a', 'b'])
        self.assertEqual([p['jugador_norm'] for p in por_estres['piernas']], ['b', 'c'])

    def test_no_mezcla_dos_companeros_con_el_mismo_supuesto_de_blowout(self):
        flags = ['Riesgo de blowout (-6% min)']
        picks = [_p('a', 'X', 0.3, 0.70, flags), _p('b', 'X', 0.2, 0.68, flags), _p('c', 'Y', 0.1, 0.60)]
        con = engine.armar_parlay(picks, orden='p_estres', excluir_supuestos_minutos=True)
        sin = engine.armar_parlay(picks, orden='p_estres')
        self.assertEqual([p['jugador_norm'] for p in con['piernas']], ['a', 'c'])
        self.assertEqual([p['jugador_norm'] for p in sin['piernas']], ['a', 'b', 'c'])

    def test_no_mezcla_dos_companeros_que_dependen_de_la_misma_baja(self):
        picks = [_p('a', 'X', 0.3, 0.70, minutos_extra=3.0), _p('b', 'X', 0.2, 0.68, ['+4 min por bajas']),
                 _p('c', 'Y', 0.1, 0.60)]
        con = engine.armar_parlay(picks, orden='p_estres', excluir_supuestos_minutos=True)
        self.assertEqual([p['jugador_norm'] for p in con['piernas']], ['a', 'c'])

    def test_mismo_supuesto_en_equipos_distintos_si_se_permite(self):
        flags = ['Riesgo de blowout (-6% min)']
        picks = [_p('a', 'X', 0.3, 0.70, flags), _p('b', 'Y', 0.2, 0.68, flags)]
        con = engine.armar_parlay(picks, orden='p_estres', excluir_supuestos_minutos=True)
        self.assertEqual(len(con['piernas']), 2)

    def test_supuestos_distintos_en_el_mismo_equipo_si_se_permiten(self):
        picks = [_p('a', 'X', 0.3, 0.70, ['Riesgo de blowout (-6% min)']), _p('b', 'X', 0.2, 0.68, minutos_extra=3.0)]
        con = engine.armar_parlay(picks, orden='p_estres', excluir_supuestos_minutos=True)
        self.assertEqual(len(con['piernas']), 2)


class TestFiltroSobreDb(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix='.db')
        os.close(fd)
        orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp
        try:
            pick_log._conectar().close()
        finally:
            pick_log.DB_PATH = orig
        base = dict(fecha='2026-11-21', jugador='J', fuente='Oficial', precio=1.9)
        filas = [
            # pasa: UNDER asistencias del control del plan
            dict(base, mercado='player_assists', direccion='UNDER', linea=6.5, proyeccion=4.73, sigma=2.0,
                 minutos_proy=25.4, prob_modelo=0.68, prob_justa=0.60, prob_final=0.64, resultado='WIN'),
            # puntos OVER: bloqueado
            dict(base, mercado='player_points', direccion='OVER', linea=19.5, proyeccion=22.0, sigma=6.0,
                 minutos_proy=30.0, prob_modelo=0.60, prob_justa=0.52, prob_final=0.56, resultado='LOSS'),
            # edge del motor de 15pp
            dict(base, mercado='player_assists', direccion='UNDER', linea=6.5, proyeccion=4.73, sigma=2.0,
                 minutos_proy=25.4, prob_modelo=0.90, prob_justa=0.60, prob_final=0.75, resultado='LOSS'),
            # sin minutos guardados
            dict(base, mercado='player_assists', direccion='UNDER', linea=6.5, proyeccion=4.73, sigma=2.0,
                 minutos_proy=None, prob_modelo=0.68, prob_justa=0.60, prob_final=0.64, resultado='WIN'),
            # otro día: no cuenta
            dict(base, fecha='2026-11-20', mercado='player_assists', direccion='UNDER', linea=6.5, proyeccion=4.73,
                 sigma=2.0, minutos_proy=25.4, prob_modelo=0.68, prob_justa=0.60, prob_final=0.64, resultado='WIN'),
        ]
        conn = sqlite3.connect(self.tmp)
        for f in filas:
            conn.execute(f"INSERT INTO picks ({','.join(f)}) VALUES ({','.join('?' * len(f))})", list(f.values()))
        conn.commit()
        conn.close()

    def tearDown(self):
        os.unlink(self.tmp)

    def test_cuenta_antes_y_ahora(self):
        r = filtro_sobre_db.evaluar_dia('2026-11-21', self.tmp)
        self.assertEqual((r['antes']['n'], r['ahora']['n'], r['descartados']['n']), (4, 1, 3))
        self.assertEqual((r['ahora']['ganados'], r['ahora']['perdidos']), (1, 0))
        self.assertAlmostEqual(r['ahora']['roi'], 0.9)
        self.assertEqual(r['motivos']['Puntos OVER'], 1)
        self.assertEqual(r['motivos']['edge > 8pp'], 1)
        self.assertEqual(r['motivos']['faltan datos'], 1)

    def test_es_solo_lectura(self):
        def huella():
            with open(self.tmp, 'rb') as f:
                return hashlib.sha256(f.read()).hexdigest()
        antes = huella()
        filtro_sobre_db.evaluar_dia('2026-11-21', self.tmp)
        self.assertEqual(huella(), antes)
        conn = filtro_sobre_db.abrir_solo_lectura(self.tmp)
        with self.assertRaises(sqlite3.OperationalError):
            conn.execute("DELETE FROM picks")
        conn.close()


if __name__ == '__main__':
    unittest.main()