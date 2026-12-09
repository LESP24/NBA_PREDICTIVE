"""
main_engine guarda SIEMPRE las líneas analizadas (registrar_lineas), aunque el usuario
responda 'n' a guardar los picks. Todo con mocks: no toca picks.db ni la red.
"""
import sys
sys.path.insert(0, '.')
import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

import main_engine

JUEGO = {'awayAlias': 'GSW', 'homeAlias': 'LAL'}


def correr(res, respuestas, lineas_efecto=None):
    """Corre main() con mocks. respuestas = textos que 'teclea' el usuario, en orden."""
    reg_lineas = mock.Mock(return_value=len(res.get('lineas', [])), side_effect=lineas_efecto)
    reg_picks = mock.Mock(return_value=len(res.get('picks', [])))
    salida = io.StringIO()
    with mock.patch.object(sys, 'argv', ['main_engine.py', '2026-01-10']), \
         mock.patch.object(main_engine, 'get_daily_games', return_value=[JUEGO]), \
         mock.patch.object(main_engine, 'cargar_reporte', return_value=({}, None)), \
         mock.patch.object(main_engine, 'resumen_resoluciones', return_value=[]), \
         mock.patch.object(main_engine, 'analizar_partido', return_value=res), \
         mock.patch.object(main_engine, 'a_texto', return_value='TEXTO'), \
         mock.patch.object(main_engine, 'registrar_lineas', reg_lineas, create=True), \
         mock.patch.object(main_engine, 'registrar_picks', reg_picks), \
         mock.patch.object(main_engine, 'registrar_partido', create=True), \
         mock.patch.object(main_engine, 'estimar_cierre', return_value=(0, 0)), \
         mock.patch.multiple(main_engine.P, OPORT_CONTEXTO=False), \
         mock.patch('calibrar_k.regenerar_si_corresponde', return_value=('vigente', '')), \
         mock.patch('builtins.input', side_effect=respuestas), \
         redirect_stdout(salida):
        main_engine.main()
    return reg_lineas, reg_picks, salida.getvalue()


RES = {'picks': [{'x': 1}], 'picks_partido': [], 'lineas': [{'a': 1}, {'b': 2}]}


class TestMainGuardaLineas(unittest.TestCase):
    def test_guarda_lineas_aunque_el_usuario_diga_no_a_los_picks(self):
        reg_lineas, reg_picks, _ = correr(dict(RES), ['1', '', 'n'])
        reg_lineas.assert_called_once()
        reg_picks.assert_not_called()

    def test_guarda_lineas_y_picks_cuando_el_usuario_acepta(self):
        reg_lineas, reg_picks, _ = correr(dict(RES), ['1', '', 's'])
        reg_lineas.assert_called_once()
        reg_picks.assert_called_once()

    def test_guarda_lineas_aunque_no_haya_picks(self):
        res = {'picks': [], 'picks_partido': [], 'lineas': [{'a': 1}]}
        reg_lineas, reg_picks, _ = correr(res, ['1', ''])
        reg_lineas.assert_called_once()
        reg_picks.assert_not_called()

    def test_avisa_cuantas_lineas_guardo(self):
        _, _, salida = correr(dict(RES), ['1', '', 'n'])
        self.assertIn('2 líneas', salida)

    def test_si_falla_el_registro_de_lineas_no_se_cae_y_avisa(self):
        reg_lineas, reg_picks, salida = correr(dict(RES), ['1', '', 's'],
                                               lineas_efecto=RuntimeError('disco lleno'))
        self.assertIn('disco lleno', salida)
        reg_picks.assert_called_once()     # los picks se siguen ofreciendo y guardando


if __name__ == '__main__':
    unittest.main()