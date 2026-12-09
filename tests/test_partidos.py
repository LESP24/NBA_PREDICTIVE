"""Marcador por partido en el registro: guardar, completar con el resultado y medir contra Vegas."""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import evaluar_partidos as EP  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)


def _res(**cambios):
    proy = {"pts_local": 110.5, "pts_visitante": 111.7, "margen_local": -1.2, "total": 222.2,
            "linea_total": 222.5, "spread_local": -2.5, "valor_total": None, "valor_spread": "VISITANTE"}
    proy.update(cambios)
    return {"fecha": "2026-11-25", "away": "MIN", "home": "OKC", "proyeccion": proy,
            "n_bajas": {"OKC": 6, "MIN": 3}}


class BaseDB(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp
        self.addCleanup(lambda: (setattr(pick_log, "DB_PATH", self.orig),
                                 os.path.exists(self.tmp) and os.unlink(self.tmp)))

    def filas(self):
        conn = sqlite3.connect(self.tmp)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM partidos")]
        finally:
            conn.close()


class TestRegistrarPartido(BaseDB):
    def test_guarda_el_marcador_y_las_bajas(self):
        self.assertEqual(pick_log.registrar_partido(_res()), 1)
        f = self.filas()[0]
        self.assertEqual((f["fecha"], f["away"], f["home"]), ("2026-11-25", "MIN", "OKC"))
        self.assertEqual((f["pts_local"], f["pts_visitante"], f["margen_local"]), (110.5, 111.7, -1.2))
        self.assertEqual((f["linea_total"], f["spread_local"], f["valor_spread"]), (222.5, -2.5, "VISITANTE"))
        self.assertEqual((f["bajas_local"], f["bajas_visitante"]), (6, 3))
        self.assertIsNone(f["pts_local_real"])

    def test_sin_proyeccion_no_guarda(self):
        pick_log._conectar().close()       # crea la tabla vacía
        self.assertEqual(pick_log.registrar_partido({"fecha": "2026-11-25", "away": "A", "home": "B"}), 0)
        self.assertEqual(pick_log.registrar_partido({"fecha": "2026-11-25", "away": "A", "home": "B",
                                                     "proyeccion": None}), 0)
        self.assertEqual(self.filas(), [])

    def test_sin_conteo_de_bajas_queda_vacio(self):
        res = _res()
        del res["n_bajas"]
        pick_log.registrar_partido(res)
        self.assertIsNone(self.filas()[0]["bajas_local"])

    def test_correr_dos_veces_actualiza_y_no_duplica(self):
        pick_log.registrar_partido(_res())
        pick_log.registrar_partido(_res(margen_local=-3.0, spread_local=-1.5))
        filas = self.filas()
        self.assertEqual(len(filas), 1)
        self.assertEqual((filas[0]["margen_local"], filas[0]["spread_local"]), (-3.0, -1.5))

    def test_con_resultado_final_ya_no_se_sobrescribe(self):
        pick_log.registrar_partido(_res())
        with mock.patch("daily_schedule.get_final_scores", return_value={"MIN@OKC": (113, 106)}):
            self.assertEqual(pick_log.actualizar_resultados_partidos("2026-11-25"), 1)
        pick_log.registrar_partido(_res(margen_local=9.9))
        f = self.filas()[0]
        self.assertEqual(f["margen_local"], -1.2)
        self.assertEqual((f["pts_visitante_real"], f["pts_local_real"]), (113.0, 106.0))


class TestResultadosPartidos(BaseDB):
    def test_partido_sin_terminar_queda_pendiente(self):
        pick_log.registrar_partido(_res())
        with mock.patch("daily_schedule.get_final_scores", return_value={}):
            self.assertEqual(pick_log.actualizar_resultados_partidos("2026-11-25"), 0)
        self.assertIsNone(self.filas()[0]["pts_local_real"])

    def test_si_falla_la_descarga_queda_pendiente(self):
        pick_log.registrar_partido(_res())
        with mock.patch("daily_schedule.get_final_scores", side_effect=RuntimeError("sin red")):
            self.assertEqual(pick_log.actualizar_resultados_partidos("2026-11-25"), 0)

    def test_base_vieja_sin_tabla_partidos_se_migra(self):
        conn = sqlite3.connect(self.tmp)
        conn.execute(pick_log.SCHEMA)
        conn.commit()
        conn.close()
        pick_log._conectar().close()
        self.assertEqual(self.filas(), [])


def _p(margen, spread, pl, pv, total=None, linea_total=None, bl=None, bv=None):
    return {"margen_local": margen, "spread_local": spread, "pts_local_real": pl, "pts_visitante_real": pv,
            "total": total, "linea_total": linea_total, "bajas_local": bl, "bajas_visitante": bv}


class TestEvaluar(unittest.TestCase):
    def test_el_ejemplo_de_okc_contra_minnesota(self):
        # modelo: MIN por 1.2; Vegas: OKC -2.5 (discrepan 3.7); real: MIN 113 - OKC 106 -> el modelo (MIN) cubre
        r = EP.evaluar([_p(-1.2, -2.5, 106, 113)])
        self.assertEqual((r["spread"][3.0]["w"], r["spread"][3.0]["l"]), (1, 0))
        self.assertEqual(r["spread"][4.0]["n"], 0)                                   # 3.7 no llega a 4
        self.assertAlmostEqual(r["mae_modelo"], abs(-1.2 - (-7)))
        self.assertAlmostEqual(r["mae_vegas"], abs(2.5 - (-7)))                          # Vegas esperaba OKC +2.5
        self.assertEqual(r["ganador_modelo"], (1.0, 1))
        self.assertEqual(r["ganador_vegas"], (0.0, 1))

    def test_spread_gana_pierde_y_empata(self):
        filas = [_p(6.0, -2.0, 110, 100),      # modelo local por 6 vs 2: local cubre (10 > 2): W
                 _p(6.0, -2.0, 101, 100),      # local gana por 1, no cubre 2: L
                 _p(6.0, -2.0, 102, 100),      # gana por exactamente 2: push
                 _p(-5.0, -2.0, 100, 110)]     # modelo prefiere visitante: visitante gana por 10: W
        d = EP.evaluar(filas)["spread"][0.0]
        self.assertEqual((d["w"], d["l"], d["p"]), (2, 1, 1))
        self.assertAlmostEqual(d["pct"], 2 / 3)
        self.assertAlmostEqual(d["roi"], (2 * EP.PAGO_110 - 1) / 3)

    def test_umbral_de_discrepancia(self):
        filas = [_p(0.5, -2.0, 110, 100), _p(6.0, -2.0, 110, 100)]     # Vegas espera local +2: discrepan 1.5 y 4
        r = EP.evaluar(filas)
        self.assertEqual(r["spread"][0.0]["n"], 2)
        self.assertEqual(r["spread"][2.0]["n"], 1)
        self.assertEqual(r["spread"][5.0]["n"], 0)

    def test_totales(self):
        filas = [_p(0, -1, 110, 105, total=230.0, linea_total=222.5),    # modelo over, real 215 -> L
                 _p(0, -1, 120, 115, total=230.0, linea_total=222.5),    # real 235 -> W
                 _p(0, -1, 111, 111, total=230.0, linea_total=222.0)]    # 222 = linea: push
        d = EP.evaluar(filas)["total"][0.0]
        self.assertEqual((d["w"], d["l"], d["p"]), (1, 1, 1))

    def test_partidos_sin_resultado_o_sin_spread_se_ignoran(self):
        r = EP.evaluar([_p(1.0, None, 100, 99), {**_p(1.0, -1.0, None, None)}])
        self.assertEqual(r["n"], 1)
        self.assertEqual(r["n_spread"], 0)
        self.assertIsNone(r["mae_modelo"])

    def test_por_bajas(self):
        filas = [_p(6.0, -2.0, 110, 100, bl=3, bv=2), _p(6.0, -2.0, 101, 100, bl=0, bv=1), _p(6.0, -2.0, 101, 100)]
        r = EP.evaluar(filas)["por_bajas"]
        self.assertEqual((r["muchas"]["n"], r["pocas"]["n"]), (1, 1))      # el que no tiene conteo no entra
        self.assertEqual(r["muchas"]["spread"]["w"], 1)

    def test_texto(self):
        texto = EP.texto(EP.evaluar([_p(-1.2, -2.5, 106, 113, total=222.2, linea_total=222.5, bl=6, bv=3)]))
        self.assertIn("PARTIDOS CON RESULTADO: 1", texto)
        self.assertIn("Menos de 100 partidos", texto)
        self.assertIn("SPREAD", texto)
        self.assertIn("1-0", texto)

    def test_texto_sin_datos(self):
        self.assertIn("pick_log.py resultados", EP.texto(EP.evaluar([])))


class TestLecturaDeLaBase(BaseDB):
    def test_main_lee_la_base_y_no_revienta_sin_tabla(self):
        conn = sqlite3.connect(self.tmp)
        conn.execute("CREATE TABLE otra (x INTEGER)")
        conn.commit()
        conn.close()
        with mock.patch.object(sys, "argv", ["evaluar_partidos.py", "--db", self.tmp]), \
             mock.patch("builtins.print") as imprimir:
            EP.main()
        self.assertIn("No hay partidos con marcador final", imprimir.call_args_list[0][0][0])

    def test_main_con_datos(self):
        pick_log.registrar_partido(_res())
        with mock.patch("daily_schedule.get_final_scores", return_value={"MIN@OKC": (113, 106)}):
            pick_log.actualizar_resultados_partidos("2026-11-25")
        with mock.patch.object(sys, "argv", ["evaluar_partidos.py", "--db", self.tmp]), \
             mock.patch("builtins.print") as imprimir:
            EP.main()
        self.assertIn("PARTIDOS CON RESULTADO: 1", imprimir.call_args_list[0][0][0])


if __name__ == "__main__":
    unittest.main()