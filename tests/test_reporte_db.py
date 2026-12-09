"""reporte_db.py y reporte_calibracion.py: corren de punta a punta sobre una base temporal y no la modifican."""
import contextlib
import hashlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import pick_log  # noqa: E402
import reporte_calibracion  # noqa: E402
import reporte_db  # noqa: E402


class TestReportes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        os.unlink(tmp.name)
        self.ruta = tmp.name
        self.addCleanup(self._borrar)
        with mock.patch.object(pick_log, "DB_PATH", self.ruta):
            conn = pick_log._conectar()
            for i, (res, precio, pm, pj) in enumerate([("WIN", 1.60, 0.62, 0.58), ("LOSS", 1.90, 0.66, 0.53),
                                                        ("WIN", 1.90, 0.70, 0.51), ("VOID", 1.80, 0.60, 0.55)]):
                conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, linea,"
                             " precio, prob_modelo, prob_justa, prob_final, edge, ev, resultado, p_calibrada, flags,"
                             " minutos_extra) VALUES ('2026-11-20','A','B','B',?,'player_points','OVER','Oficial',20.5,"
                             "?,?,?,?,0.05,0.02,?,?,?,?)",
                             (f"J{i}", precio, pm, pj, (pm + pj) / 2, res, pj + 0.01, "+3 min por bajas" if i == 0 else "",
                              3.0 if i == 0 else 0.0))
            conn.execute("INSERT INTO lineas (fecha, away, home, jugador, mercado, linea, minutos_proy, minutos_real, flags)"
                         " VALUES ('2026-11-20','A','B','J0','player_points',20.5,30.0,33.0,'Riesgo de blowout (-5% min)')")
            conn.commit()
            conn.close()

    def _borrar(self):
        try:
            if os.path.exists(self.ruta):
                os.unlink(self.ruta)
        except PermissionError:      # Windows: si algo aún tiene la base abierta, no es motivo para fallar la prueba
            pass

    def _huella(self):
        with open(self.ruta, "rb") as f:
            return hashlib.md5(f.read()).hexdigest()

    def _correr(self, modulo):
        antes = self._huella()
        salida = io.StringIO()
        with mock.patch.object(sys, "argv", ["x", "--db", self.ruta]), contextlib.redirect_stdout(salida):
            modulo.main()
        self.assertEqual(antes, self._huella())     # solo lectura
        return salida.getvalue()

    def test_reporte_db(self):
        t = self._correr(reporte_db)
        self.assertIn("total: 4", t)
        self.assertIn("con resultado cargado (WIN/LOSS): 3", t)
        self.assertIn("Minutos reales: NO EXISTE", t)
        self.assertIn("Etiqueta de colchón: etiqueta_colchon, colchon_sigmas", t)   # columnas nuevas (bloque 5)
        self.assertIn("player_points OVER", t)
        self.assertIn("con +min por bajas", t)

    def test_reporte_calibracion(self):
        t = self._correr(reporte_calibracion)
        for s in ("USAR_CALIBRACION", "RENDIMIENTO POR p_calibrada", "RENDIMIENTO POR precio", "casino (prob_justa)",
                  "modelo (prob_modelo)", "picks con linea_cierre: 0 de 4", "filas con minutos_real: 1 de 1",
                  "TABLA partidos"):
            self.assertIn(s, t)

    def test_salida_a_archivo_en_utf8(self):
        destino = self.ruta + ".txt"
        self.addCleanup(lambda: os.path.exists(destino) and os.unlink(destino))
        with mock.patch.object(sys, "argv", ["x", "--db", self.ruta, "--salida", destino]), \
                contextlib.redirect_stdout(io.StringIO()):
            reporte_calibracion.main()
        with open(destino, encoding="utf-8") as f:
            texto = f.read()
        self.assertIn("≈", texto)                      # caracteres que cp1252 no puede escribir
        self.assertIn("RENDIMIENTO POR precio", texto)

    def test_la_base_queda_cerrada(self):
        """En Windows un archivo abierto no se puede borrar: el reporte debe cerrar su conexión."""
        self._correr(reporte_db)
        os.unlink(self.ruta)
        self.assertFalse(os.path.exists(self.ruta))

    def test_acierto_y_roi_a_mano(self):
        filas = [{"resultado": "WIN", "precio": 1.6, "prob_final": 0.6, "prob_justa": 0.5},
                 {"resultado": "LOSS", "precio": 1.9, "prob_final": 0.6, "prob_justa": 0.5}]
        n, acierto, roi, bf, bm = reporte_db.stats(filas)
        self.assertEqual(n, 2)
        self.assertAlmostEqual(acierto, 0.5)
        self.assertAlmostEqual(roi, (0.6 - 1.0) / 2)
        self.assertAlmostEqual(bf, ((0.6 - 1) ** 2 + 0.6 ** 2) / 2)
        self.assertAlmostEqual(bm, 0.25)


if __name__ == "__main__":
    unittest.main()