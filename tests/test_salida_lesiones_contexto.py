"""Arreglos de salida: bloque NOMBRES DEL REPORTE DE LESIONES siempre informa y CONTEXTO lleva encabezado."""
import logging
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import formato  # noqa: E402
import injury_report  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)
from test_solo_over import correr  # noqa: E402
from sin_calibracion import sin_calibracion  # noqa: E402


def _r(nombre, estado, resuelto=None, cands=()):
    return (nombre, "OUT", estado, nombre.lower(), resuelto or nombre, list(cands))


class TestNombresDelReporte(unittest.TestCase):
    def test_sin_reporte(self):
        self.assertEqual(formato.lineas_nombres_reporte([]), ["  (no hay reporte de lesiones cargado)"])

    def test_todos_exactos_ya_no_queda_vacio(self):
        lineas = formato.lineas_nombres_reporte([_r("A B", "EXACTO"), _r("C D", "EXACTO")])
        self.assertEqual(lineas, ["  2 nombre(s) exacto(s), sin cambios."])

    def test_sin_lista_avisa(self):
        lineas = formato.lineas_nombres_reporte([_r("A B", "SIN_LISTA"), _r("C D", "SIN_LISTA")])
        self.assertEqual(len(lineas), 1)
        self.assertIn("no disponible", lineas[0])
        self.assertIn("2 nombre(s) sin verificar", lineas[0])

    def test_resueltos_y_no_aplicados_se_conservan(self):
        lineas = formato.lineas_nombres_reporte([
            _r("N.Marshall", "RESUELTO", "Naji Marshall"),
            _r("Jaylen", "AMBIGUO", cands=["Jaylen Brown", "Jaylen Wells"]),
            _r("X Y", "EXACTO")])
        texto = "\n".join(lineas)
        self.assertIn("Resueltos:", texto)
        self.assertIn("N.Marshall -> Naji Marshall", texto)
        self.assertIn("No aplicados:", texto)
        self.assertIn("Jaylen (AMBIGUO) - candidatos: Jaylen Brown; Jaylen Wells. ESCRÍBETE CON EL NOMBRE COMPLETO.", texto)
        self.assertIn("1 nombre(s) exacto(s)", texto)


class TestMapaActivos(unittest.TestCase):
    def setUp(self):
        self.orig = injury_report._mapa_activos_cache
        injury_report._mapa_activos_cache = None
        self.addCleanup(lambda: setattr(injury_report, "_mapa_activos_cache", self.orig))

    def test_fallo_avisa_y_no_se_guarda_en_cache(self):
        import nba_api.stats.static as st
        with mock.patch.object(st.players, "get_active_players", side_effect=OSError("sin red"), create=True):
            with self.assertLogs("injury_report", level=logging.WARNING) as cm:
                self.assertEqual(injury_report._obtener_mapa_activos(), {})
        self.assertIn("no disponible", cm.output[0])
        self.assertIsNone(injury_report._mapa_activos_cache)      # el siguiente llamado reintenta

    def test_exito_se_guarda_en_cache(self):
        import nba_api.stats.static as st
        with mock.patch.object(st.players, "get_active_players",
                               return_value=[{"full_name": "Naji Marshall"}], create=True):
            mapa = injury_report._obtener_mapa_activos()
        self.assertEqual(list(mapa.values()), ["Naji Marshall"])
        self.assertIs(injury_report._mapa_activos_cache, mapa)


class TestEncabezadoContexto(unittest.TestCase):
    def _res(self, contexto, dvp):
        with sin_calibracion():
            res = correr((), stl=1.0, blk=0.5)
        res = dict(res)
        res["contexto"] = contexto
        res["equipos"] = {"AAA": {"dvp": "PERÍMETRO DÉBIL" if dvp else None, "dvp_stats": {"2p_pct": 55.0, "3p_pct": 38.0}}}
        return res

    def test_solo_ataque_lleva_encabezado(self):
        texto = formato.a_texto(self._res([], True))
        self.assertIn("🧭 CONTEXTO\n• Ataque de AAA", texto)

    def test_notas_y_ataque_un_solo_encabezado(self):
        texto = formato.a_texto(self._res(["nota uno"], True))
        self.assertEqual(texto.count("🧭 CONTEXTO"), 1)
        self.assertLess(texto.index("• nota uno"), texto.index("• Ataque de AAA"))

    def test_sin_nada_no_hay_encabezado(self):
        self.assertNotIn("🧭 CONTEXTO", formato.a_texto(self._res([], False)))


if __name__ == "__main__":
    unittest.main()