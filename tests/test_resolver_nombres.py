"""
Pruebas de la resolucion de nombres abreviados del reporte de lesiones.
Todo con archivo temporal y lista de jugadores activos simulada: no toca el
lesiones_del_dia.json real ni usa red.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import injury_report
from utils import normalizar_nombre

ARCHIVO_REAL = os.path.abspath(injury_report.ARCHIVO)

JUGADORES = [
    "Brandin Podziemski", "T.J. McConnell", "Dereck Lively II", "Jimmy Butler III",
    "Caleb Martin", "Cody Martin", "Tyrese Martin", "Jett Howard",
]


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


class TestResolverNombres(unittest.TestCase):

    def setUp(self):
        # Se registra primero para que se ejecute al final (los cleanups van en orden inverso).
        huella_antes = _huella(ARCHIVO_REAL)
        self.addCleanup(lambda: self.assertEqual(
            _huella(ARCHIVO_REAL), huella_antes,
            "la prueba modifico el lesiones_del_dia.json real"))

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = os.path.join(tmp.name, "lesiones_prueba.json")
        parche = mock.patch.object(injury_report, "ARCHIVO", self.ruta)
        parche.start()
        self.addCleanup(parche.stop)

    def escribir(self, reportes):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({"actualizado": "2026-10-28 09:00", "reportes": reportes, "minutos": {}}, f)

    def cargar(self, activos=JUGADORES):
        with mock.patch.object(injury_report, "_obtener_mapa_activos", return_value=_mapa(activos)):
            return injury_report.cargar_reporte()

    def test_nombres_completos_igual_que_antes(self):
        reportes = {"Brandin Podziemski": "OUT", "T.J. McConnell": "QUESTIONABLE", "Noah Penda": "OUT"}
        self.escribir(reportes)
        reporte, actualizado = self.cargar()
        self.assertEqual(reporte, {normalizar_nombre(n): e for n, e in reportes.items()})
        self.assertEqual(actualizado, "2026-10-28 09:00")

    def test_abreviado_unico_se_resuelve(self):
        self.escribir({"B. Podziemski": "QUESTIONABLE"})
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"brandin podziemski": "QUESTIONABLE"})
        self.assertEqual(injury_report.check_injury_status("Brandin Podziemski", reporte), "QUESTIONABLE")
        self.assertEqual(
            injury_report.lesionados_del_roster([{"nombre": "Brandin Podziemski"}], reporte),
            [("Brandin Podziemski", "QUESTIONABLE")])

    def test_iniciales_y_sufijos(self):
        self.escribir({"T. McConnell": "OUT", "D. Lively": "OUT", "J. Butler": "QUESTIONABLE"})
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"tj mcconnell": "OUT", "dereck lively": "OUT",
                                   "jimmy butler": "QUESTIONABLE"})

    def test_ambiguo_no_se_aplica_ni_deja_clave_none(self):
        self.escribir({"C. Martin": "OUT"})
        reporte, _ = self.cargar()
        self.assertNotIn(None, reporte)
        self.assertEqual(reporte, {"c martin": "OUT"})
        for completo in ("Caleb Martin", "Cody Martin", "Tyrese Martin"):
            self.assertEqual(injury_report.check_injury_status(completo, reporte), "ACTIVE")
        resoluciones = injury_report.resumen_resoluciones()
        self.assertEqual(len(resoluciones), 1)
        _nombre, _estatus, estado, _clave, _resuelto, candidatos = resoluciones[0]
        self.assertEqual(estado, "AMBIGUO")
        self.assertCountEqual(candidatos, ["caleb martin", "cody martin"])

    def test_sin_coincidencia_conserva_la_clave(self):
        self.escribir({"T. Biberovic": "OUT"})
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"t biberovic": "OUT"})
        self.assertEqual(injury_report.resumen_resoluciones()[0][2], "SIN_COINCIDENCIA")

    def test_lista_de_activos_vacia(self):
        reportes = {"B. Podziemski": "OUT", "Coby White": "QUESTIONABLE"}
        self.escribir(reportes)
        reporte, _ = self.cargar([])
        self.assertEqual(reporte, {normalizar_nombre(n): e for n, e in reportes.items()})
        self.assertTrue(all(r[2] == "SIN_LISTA" for r in injury_report.resumen_resoluciones()))

    def test_duplicados_se_queda_el_estatus_mas_grave(self):
        casos = (
            {"J. Howard": "QUESTIONABLE", "Jett Howard": "OUT"},
            {"Jett Howard": "QUESTIONABLE", "J. Howard": "OUT"},
            {"J. Howard": "OUT", "Jett Howard": "QUESTIONABLE"},
        )
        for reportes in casos:
            with self.subTest(reportes=reportes):
                self.escribir(reportes)
                reporte, _ = self.cargar()
                self.assertEqual(reporte, {"jett howard": "OUT"})

    def test_archivo_inexistente_vacio_o_danado(self):
        self.assertEqual(self.cargar(), ({}, None))
        for contenido in (b"", b"esto no es json", b"\xe1\xe9 no es utf8"):
            with self.subTest(contenido=contenido):
                with open(self.ruta, "wb") as f:
                    f.write(contenido)
                self.assertEqual(self.cargar(), ({}, None))


if __name__ == "__main__":
    unittest.main()