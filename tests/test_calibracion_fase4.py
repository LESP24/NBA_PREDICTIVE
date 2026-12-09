"""
Fase 4: correcciones del diagnóstico dentro del motor, detrás de parametros.USAR_CALIBRACION.
Con USAR_CALIBRACION = False todo sale idéntico a la Fase 3 (golden_fase3.json).
Todo con mocks y bases temporales: no toca picks.db real.
"""
import sys
sys.path.insert(0, '.')
import json
import os
import unittest
from unittest import mock

import calibracion as C
import engine
import formato
import parametros as P
from projection import proyectar_jugador
from test_estres_fase2 import _correr_con_baja
from test_solo_over import (CTX, FECHA, IDS, JUEGO, METRICAS, ROSTERS, _casino, correr, hacer_df)
from utils import normalizar_nombre
from sin_calibracion import sin_red

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'golden_fase3.json')
REPORTE_BAJA = {normalizar_nombre('Home Big'): 'OUT'}
IGNORAR = {'version',    # depende del commit de git de cada máquina
           # campos nuevos de los bloques 1-5 (con sus interruptores apagados solo traen None/vacío)
           'alternativas', 'codigos_filtro', 'codigos_descarte', 'edge_crudo_pp', 'spread_vegas', 'total_vegas',
           'min_estres_menos', 'p_estres_menos', 'prob_paliza', 'ajuste_escenario_min', 'minutos_extra_sombra',
           'extra_puntos_sombra', 'radar'}


def _normal(obj):
    return json.loads(json.dumps(obj, default=str))


def _limpio(x):
    """Redondea floats a 5 decimales y quita lo que depende de la máquina, para comparar con el golden."""
    if isinstance(x, dict):
        return {k: _limpio(v) for k, v in x.items() if k not in IGNORAR}
    if isinstance(x, list):
        return [_limpio(v) for v in x]
    if isinstance(x, float):
        return round(x, 5)
    return x


class TestSinCalibracionIdenticoALaFase3(unittest.TestCase):
    """USAR_CALIBRACION = False: mismas jugadas, mismas líneas registradas, mismo texto."""

    @classmethod
    def setUpClass(cls):
        with open(GOLDEN, encoding='utf-8') as f:
            cls.golden = json.load(f)

    def setUp(self):
        # Esos escenarios llaman a get_juegos_recientes_equipo (red). Se simula para que el texto de los
        # avisos no dependa de la máquina ni de la conexión.
        p = mock.patch.object(engine, 'get_juegos_recientes_equipo', return_value=[])
        p.start()
        self.addCleanup(p.stop)
        # la foto es de la escalera vieja: el interruptor nuevo apagado deja el motor idéntico
        for interruptor in ('ESCALERA_ALINEADA', 'EFECTO_BAJAS_SOMBRA', 'PERFIL_EQUIPOS_EN_PANTALLA',
                            'FACTORES_SOMBRA', 'DVP_SOMBRA', 'JUGADAS_SEGURAS', 'REGISTRAR_PARTIDOS', 'MARCADOR_CON_BAJAS',
                            'EDGE_SOBRE_P_FINAL', 'DRAFTEA_VS_MERCADO', 'USAR_K_CALIBRADO',
                            # mejoras de los bloques 1-5: apagadas, el motor queda idéntico a la foto
                            'FILTRO_EDGE_EXCESIVO', 'ESTRES_BIDIRECCIONAL', 'UNA_APUESTA_POR_JUGADOR',
                            'UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO', 'AJUSTE_MIN_ESCENARIO',
                            'GUARDAR_ETIQUETAS_RIVAL', 'SOMBRA_EXTRAS_UNDER', 'ESTRES_UNDER_CON_EXTRAS', 'RADAR_CONTEXTO'):
            p2 = mock.patch.object(P, interruptor, False)
            p2.start()
            self.addCleanup(p2.stop)

    def _comparar(self, nombre, res):
        esperado = self.golden[nombre]
        self.assertEqual(_limpio(_normal(res)), _limpio(esperado['res']), nombre)
        # la etiqueta "con valor" (Fase 4) es solo de pantalla y no depende del interruptor: es lo único
        # que cambia el texto respecto a la Fase 3 (tiene sus propias pruebas más abajo)
        texto = formato.a_texto(res).replace(' | 💰 con valor', '')
        self.assertEqual(texto, esperado['texto'], nombre)

    def test_el_interruptor_viene_encendido(self):
        # confirmado por el usuario: la calibracion queda encendida en parametros.py
        self.assertTrue(P.USAR_CALIBRACION)

    def test_escenario_base_sin_filtro(self):
        with mock.patch.object(P, 'USAR_CALIBRACION', False), mock.patch.object(P, 'FILTRAR_POR_ESTRES', False):
            self._comparar('base_sin_filtro', correr((), stl=1.0, blk=0.5))

    def test_escenario_base_con_filtro(self):
        with mock.patch.object(P, 'USAR_CALIBRACION', False), mock.patch.object(P, 'FILTRAR_POR_ESTRES', True):
            self._comparar('base_con_filtro', correr((), stl=1.0, blk=0.5))

    def test_escenario_con_baja_y_ajuste_apagado(self):
        with mock.patch.object(P, 'USAR_CALIBRACION', False), mock.patch.object(P, 'FILTRAR_POR_ESTRES', False), \
             mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', False):
            self._comparar('bajas_ajuste_off', _correr_con_baja(REPORTE_BAJA))

    def test_escenario_con_baja_y_ajuste_encendido(self):
        with mock.patch.object(P, 'USAR_CALIBRACION', False), mock.patch.object(P, 'FILTRAR_POR_ESTRES', False), \
             mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', True):
            self._comparar('bajas_ajuste_on', _correr_con_baja(REPORTE_BAJA))


class TestFuncionesDeCalibracion(unittest.TestCase):
    def test_minutos_extra_segun_companeros_fuera(self):
        for n, esperado in ((0, 0.7), (1, 2.6), (2, 3.4), (5, 3.4), (None, 0.7)):
            self.assertEqual(C.minutos_extra_calibrado('player_assists', n), esperado, n)

    def test_mercados_fuera_de_la_lista_no_reciben_minutos(self):
        for m in ('player_points', 'player_steals', 'player_points_rebounds_assists'):
            self.assertEqual(C.minutos_extra_calibrado(m, 2), 0.0, m)
        for m in ('player_assists', 'player_rebounds', 'player_threes', 'player_blocks'):
            self.assertGreater(C.minutos_extra_calibrado(m, 0), 0.0, m)

    def test_sigma_ya_escalada_no_se_escala_dos_veces(self):
        sigma = 3.5   # varianza > media: en el modelo de conteo solo así la sigma cambia la probabilidad
        sin = C.prob_estres('player_rebounds', 'UNDER', 6.5, 6.0, sigma, 30.0)
        con = C.prob_estres('player_rebounds', 'UNDER', 6.5, 6.0, sigma * C.ESCALA_SIGMA['player_rebounds'], 30.0,
                            sigma_ya_escalada=True)
        self.assertAlmostEqual(sin[0], con[0], places=9)
        doble = C.prob_estres('player_rebounds', 'UNDER', 6.5, 6.0, sigma * C.ESCALA_SIGMA['player_rebounds'], 30.0)
        self.assertNotAlmostEqual(sin[0], doble[0], places=4)


def _proy(**kw):
    minutos = kw.pop('minutos', 34.0)
    mercado = kw.pop('mercado', 'player_assists')
    return proyectar_jugador(hacer_df(minutos=minutos), mercado, FECHA, 'GSW', True, **kw)


def _con(valor, **kw):
    with mock.patch.object(P, 'USAR_CALIBRACION', valor):
        return _proy(**kw)


class TestProyeccionConCalibracion(unittest.TestCase):
    def test_sigma_se_escala_por_mercado(self):
        for mercado, escala in (('player_points', 1.11), ('player_rebounds', 1.08)):
            off, on = _con(False, mercado=mercado), _con(True, mercado=mercado)
            self.assertAlmostEqual(on['sigma'] / off['sigma'], escala, delta=0.02, msg=mercado)
        off, on = _con(False, mercado='player_assists'), _con(True, mercado='player_assists')   # sin escala
        self.assertEqual(off['sigma'], on['sigma'])

    def test_blowout_se_reduce_a_la_mitad(self):
        kw = dict(spread_abs=20.0, es_favorito=True)
        off, on = _con(False, **kw), _con(True, **kw)
        self.assertIn('Riesgo de blowout (-12% min)', off['flags'])
        self.assertIn('Riesgo de blowout (-6% min)', on['flags'])
        self.assertGreater(on['minutos_proy'], off['minutos_proy'])

    def test_tope_de_minutos_no_recorta_a_quien_ya_proyecta_mas(self):
        base = _con(False, minutos=39.0)['minutos_proy']
        self.assertGreater(base, P.MINUTOS_TOPE_JUGADOR)
        off = _con(False, minutos=39.0, minutos_extra=2.0)
        on = _con(True, minutos=39.0, minutos_extra=2.0)
        self.assertLess(off['minutos_proy'], base)         # comportamiento anterior: lo recortaba
        self.assertEqual(on['minutos_proy'], base)         # con la calibración nunca baja
        self.assertEqual(on['minutos_extra'], 0.0)

    def test_minutos_extra_suben_la_media(self):
        sin, con = _con(True), _con(True, minutos_extra=2.6)
        self.assertGreater(con['media'], sin['media'])
        self.assertAlmostEqual(con['minutos_extra'], 2.6, delta=0.01)


def _correr(reporte, casino_lineas, aj_bajas=False, calibracion=True):
    lineas = {'Home Scorer': {'mercados': casino_lineas}}
    dfs = {101: hacer_df(), 102: hacer_df(pts=22.0), 103: hacer_df(), 201: hacer_df(), 202: hacer_df()}
    with mock.patch.object(P, 'USAR_CALIBRACION', calibracion), \
         mock.patch.object(P, 'AJUSTAR_MINUTOS_POR_BAJAS', aj_bajas), \
         sin_red(), mock.patch.object(engine, 'obtener_lineas_partido', return_value=(lineas, {})), \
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


def _linea(res, mercado):
    return next(l for l in res['lineas'] if l['jugador'] == 'Home Scorer' and l['mercado'] == mercado)


LINEAS = {'player_points': _casino(19.5), 'player_rebounds': _casino(5.5)}


@sin_red()
class TestMotorConCalibracion(unittest.TestCase):
    def test_un_companero_fuera_suma_2_6_min_solo_en_rebotes(self):
        res = _correr(REPORTE_BAJA, LINEAS)
        self.assertAlmostEqual(_linea(res, 'player_rebounds')['minutos_extra'], 2.6, delta=0.01)
        self.assertEqual(_linea(res, 'player_points')['minutos_extra'], 0.0)

    def test_sin_bajas_suma_0_7_min(self):
        res = _correr({}, LINEAS)
        self.assertAlmostEqual(_linea(res, 'player_rebounds')['minutos_extra'], 0.7, delta=0.01)

    def test_apagado_no_suma_nada(self):
        res = _correr(REPORTE_BAJA, LINEAS, calibracion=False)
        self.assertEqual(_linea(res, 'player_rebounds')['minutos_extra'], 0.0)

    def test_la_calibracion_sube_minutos_y_sigma_en_rebotes(self):
        on = _linea(_correr(REPORTE_BAJA, LINEAS), 'player_rebounds')
        off = _linea(_correr(REPORTE_BAJA, LINEAS, calibracion=False), 'player_rebounds')
        self.assertGreater(on['minutos_proy'], off['minutos_proy'])
        self.assertGreater(on['sigma'], off['sigma'])

    def test_con_calibracion_se_ignora_ajustar_minutos_por_bajas(self):
        res = _correr(REPORTE_BAJA, LINEAS, aj_bajas=True)
        self.assertTrue(any('se ignora' in a for a in res['avisos']))
        self.assertEqual(_linea(res, 'player_rebounds')['ajuste_bajas'], 0)
        # los minutos son los de la calibración (2.6), no los de AJUSTAR_MINUTOS_POR_BAJAS (hasta el tope)
        self.assertAlmostEqual(_linea(res, 'player_rebounds')['minutos_extra'], 2.6, delta=0.01)

    def test_sin_aviso_si_no_chocan(self):
        self.assertFalse(any('se ignora' in a for a in _correr(REPORTE_BAJA, LINEAS)['avisos']))

    def test_las_lineas_calibradas_se_marcan_en_la_version(self):
        self.assertTrue(_linea(_correr(REPORTE_BAJA, LINEAS), 'player_rebounds')['version'].endswith('+cal'))
        self.assertFalse(_linea(_correr(REPORTE_BAJA, LINEAS, calibracion=False),
                                'player_rebounds')['version'].endswith('+cal'))


class TestEstresSinDobleEscala(unittest.TestCase):
    def test_p_estres_igual_con_sigma_sin_escalar_y_calibracion_apagada(self):
        cand = {'direccion': 'UNDER', 'prob_modelo': 0.68, 'prob_justa': 0.60, 'prob_final': 0.64}
        base = {'media': 6.0, 'sigma': 3.5, 'minutos_proy': 30.0}
        escalada = {**base, 'sigma': 3.5 * C.ESCALA_SIGMA['player_rebounds']}
        with mock.patch.object(P, 'USAR_CALIBRACION', False):
            r0 = engine._estres_de(cand, 'player_rebounds', 6.5, base)
        with mock.patch.object(P, 'USAR_CALIBRACION', True):
            r1 = engine._estres_de(cand, 'player_rebounds', 6.5, escalada)
        self.assertAlmostEqual(r0['p_estres'], r1['p_estres'], places=9)
        with mock.patch.object(P, 'USAR_CALIBRACION', False):   # control: sin la corrección se escalaría dos veces
            doble = engine._estres_de(cand, 'player_rebounds', 6.5, escalada)
        self.assertNotAlmostEqual(r0['p_estres'], doble['p_estres'], places=4)


class TestEtiquetaDeValor(unittest.TestCase):
    def _p(self, precio):
        return {'p_estres': 0.60, 'min_estres': 32.0, 'p_calibrada': 0.62, 'motivos_filtro': [], 'precio': precio}

    def test_con_valor_si_la_cuota_supera_la_minima(self):
        self.assertIn('💰 con valor', formato._linea_estres(self._p(1.70)))   # 0.62 x 1.70 > 1

    def test_sin_etiqueta_si_paga_menos_que_la_minima(self):
        self.assertNotIn('con valor', formato._linea_estres(self._p(1.55)))   # 0.62 x 1.55 < 1

    def test_sin_precio_no_hay_etiqueta(self):
        p = self._p(None)
        self.assertNotIn('con valor', formato._linea_estres(p))
        del p['precio']
        self.assertNotIn('con valor', formato._linea_estres(p))


if __name__ == '__main__':
    unittest.main()