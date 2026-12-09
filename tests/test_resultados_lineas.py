"""
actualizar_resultados_lineas: llena valor_real y minutos_real de la tabla 'lineas'.
Todo con mocks de get_resultado_jugador y base temporal: sin red, sin tocar picks.db.
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import fetch_data
import pick_log
from pick_log import actualizar_resultados_lineas, registrar_lineas

PASADO = "2026-01-10"


def _linea(jugador="Jugador A", pid=1, mercado="player_points", fecha=PASADO, **extra):
    d = {
        "fecha": fecha, "away": "BOS", "home": "NYK", "equipo": "NYK",
        "jugador": jugador, "jugador_id": pid, "mercado": mercado, "linea": 20.5,
        "precio_over": 1.90, "precio_under": 1.90, "proyeccion": 22.0, "sigma": 6.0,
        "minutos_proy": 31.5, "prob_modelo_over": 0.62, "prob_justa_over": 0.50,
        "flags": None, "companeros_out": 0, "ajuste_bajas": 0, "version": "abc1234",
        "tipo_juego": "regular", "es_pick": 0, "direccion_pick": None,
    }
    d.update(extra)
    return d


def _fake(valores):
    """valores: {(pid, columna): numero | None}. columna es 'MIN' o la tupla de columnas del mercado."""
    def f(pid, fecha, col):
        clave = (pid, col if isinstance(col, str) else tuple(col))
        v = valores[clave]
        if isinstance(v, Exception):
            raise v
        return v
    return f


class TestResultadosLineas(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp

    def tearDown(self):
        pick_log.DB_PATH = self.orig
        if os.path.exists(self.tmp):
            os.unlink(self.tmp)

    def _guardar(self, lineas, fecha=PASADO):
        registrar_lineas({"fecha": fecha, "away": "BOS", "home": "NYK", "lineas": lineas})

    def _filas(self):
        conn = sqlite3.connect(self.tmp)
        conn.row_factory = sqlite3.Row
        r = conn.execute("SELECT * FROM lineas ORDER BY id").fetchall()
        conn.close()
        return r

    def _correr(self, valores, fecha=None):
        with mock.patch.object(fetch_data, "get_resultado_jugador", side_effect=_fake(valores)):
            return actualizar_resultados_lineas(fecha)

    def test_llena_valor_y_minutos_reales(self):
        self._guardar([_linea("A", 1)])
        n = self._correr({(1, ("PTS",)): 27.0, (1, "MIN"): 33.5})
        self.assertEqual(n, 1)
        f = self._filas()[0]
        self.assertEqual(f["valor_real"], 27.0)
        self.assertEqual(f["minutos_real"], 33.5)

    def test_usa_las_columnas_del_mercado(self):
        self._guardar([_linea("A", 1, mercado="player_rebounds")])
        self._correr({(1, ("REB",)): 9.0, (1, "MIN"): 30.0})
        self.assertEqual(self._filas()[0]["valor_real"], 9.0)

    def test_si_no_jugo_guarda_cero_minutos_y_deja_valor_vacio(self):
        self._guardar([_linea("A", 1)])
        n = self._correr({(1, ("PTS",)): None, (1, "MIN"): None})
        self.assertEqual(n, 1)
        f = self._filas()[0]
        self.assertIsNone(f["valor_real"])
        self.assertEqual(f["minutos_real"], 0)

    def test_si_jugo_cero_minutos_cuenta_como_no_jugo(self):
        self._guardar([_linea("A", 1)])
        self._correr({(1, ("PTS",)): 0.0, (1, "MIN"): 0.0})
        f = self._filas()[0]
        self.assertIsNone(f["valor_real"])
        self.assertEqual(f["minutos_real"], 0)

    def test_no_reprocesa_lo_ya_resuelto(self):
        self._guardar([_linea("A", 1), _linea("B", 2)])
        self._correr({(1, ("PTS",)): 27.0, (1, "MIN"): 33.5, (2, ("PTS",)): None, (2, "MIN"): None})
        self.assertEqual(self._correr({}), 0)      # {} haría fallar con KeyError si volviera a consultar

    def test_si_la_consulta_falla_la_fila_sigue_pendiente_y_no_se_cae(self):
        self._guardar([_linea("A", 1)])
        n = self._correr({(1, ("PTS",)): RuntimeError("sin red"), (1, "MIN"): RuntimeError("sin red")})
        self.assertEqual(n, 0)
        f = self._filas()[0]
        self.assertIsNone(f["valor_real"])
        self.assertIsNone(f["minutos_real"])

    def test_partido_de_hoy_sin_fecha_explicita_queda_pendiente(self):
        hoy = str(date.today())
        self._guardar([_linea("A", 1, fecha=hoy)], fecha=hoy)
        self.assertEqual(self._correr({}), 0)

    def test_con_fecha_explicita_solo_toca_esa_fecha(self):
        self._guardar([_linea("A", 1, fecha=PASADO)], fecha=PASADO)
        self._guardar([_linea("B", 2, fecha="2026-01-11")], fecha="2026-01-11")
        n = self._correr({(1, ("PTS",)): 20.0, (1, "MIN"): 30.0}, fecha=PASADO)
        self.assertEqual(n, 1)
        self.assertIsNone(self._filas()[1]["minutos_real"])

    def test_reanalizar_no_borra_una_linea_de_jugador_que_no_jugo(self):
        self._guardar([_linea("A", 1)])
        self._correr({(1, ("PTS",)): None, (1, "MIN"): None})
        self._guardar([_linea("A", 1)])
        self.assertEqual(len(self._filas()), 2)


if __name__ == "__main__":
    unittest.main()