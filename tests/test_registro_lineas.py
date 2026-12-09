"""
Pruebas del registro de TODAS las líneas analizadas (tabla 'lineas'), no solo de los picks.
Usan una base temporal: no tocan picks.db real.
"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pick_log
from pick_log import registrar_lineas


def _linea(jugador="Jugador A", mercado="player_points", linea=20.5, es_pick=0, **extra):
    d = {
        "fecha": "2026-11-20", "away": "BOS", "home": "NYK", "equipo": "NYK",
        "jugador": jugador, "jugador_id": 1, "mercado": mercado, "linea": linea,
        "precio_over": 1.90, "precio_under": 1.90,
        "proyeccion": 22.0, "sigma": 6.0, "minutos_proy": 31.5,
        "prob_modelo_over": 0.62, "prob_justa_over": 0.50,
        "flags": "Back-to-back", "companeros_out": 1, "ajuste_bajas": 0,
        "version": "abc1234", "tipo_juego": "regular",
        "es_pick": es_pick, "direccion_pick": "OVER" if es_pick else None,
    }
    d.update(extra)
    return d


class TestRegistroLineas(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp

    def tearDown(self):
        pick_log.DB_PATH = self.orig
        if os.path.exists(self.tmp):
            os.unlink(self.tmp)

    def _filas(self):
        conn = sqlite3.connect(self.tmp)
        conn.row_factory = sqlite3.Row
        filas = conn.execute("SELECT * FROM lineas ORDER BY id").fetchall()
        conn.close()
        return filas

    def _res(self, lineas):
        return {"fecha": "2026-11-20", "away": "BOS", "home": "NYK", "lineas": lineas}

    def test_guarda_todas_las_lineas_no_solo_los_picks(self):
        n = registrar_lineas(self._res([_linea("A", es_pick=1), _linea("B", es_pick=0), _linea("C", es_pick=0)]))
        self.assertEqual(n, 3)
        filas = self._filas()
        self.assertEqual(len(filas), 3)
        self.assertEqual(sum(f["es_pick"] for f in filas), 1)

    def test_guarda_los_campos_necesarios_para_comparar_con_la_linea(self):
        registrar_lineas(self._res([_linea("A")]))
        f = self._filas()[0]
        for campo in ("linea", "precio_over", "precio_under", "proyeccion", "sigma", "minutos_proy",
                      "prob_modelo_over", "prob_justa_over", "flags", "companeros_out", "version"):
            self.assertIsNotNone(f[campo], campo)
        self.assertIsNone(f["valor_real"])
        self.assertIsNone(f["minutos_real"])

    def test_reanalizar_reemplaza_la_version_anterior_sin_resultado(self):
        registrar_lineas(self._res([_linea("A", proyeccion=22.0), _linea("B")]))
        registrar_lineas(self._res([_linea("A", proyeccion=19.0)]))
        filas = self._filas()
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]["proyeccion"], 19.0)

    def test_no_borra_filas_que_ya_tienen_resultado(self):
        registrar_lineas(self._res([_linea("A")]))
        conn = sqlite3.connect(self.tmp)
        conn.execute("UPDATE lineas SET valor_real = 25, minutos_real = 33.0")
        conn.commit()
        conn.close()
        registrar_lineas(self._res([_linea("A")]))
        self.assertEqual(len(self._filas()), 2)

    def test_sin_clave_lineas_no_falla_y_guarda_cero(self):
        n = registrar_lineas({"fecha": "2026-11-20", "away": "BOS", "home": "NYK"})
        self.assertEqual(n, 0)

    def test_no_rompe_la_tabla_picks(self):
        registrar_lineas(self._res([_linea("A")]))
        conn = sqlite3.connect(self.tmp)
        tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        conn.close()
        self.assertIn("picks", tablas)
        self.assertIn("lineas", tablas)


if __name__ == "__main__":
    unittest.main()