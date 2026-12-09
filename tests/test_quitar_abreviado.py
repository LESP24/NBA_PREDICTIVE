"""
Pruebas: set_injury_status() también borra la entrada abreviada vieja
("N. Marshall") cuando se actualiza o se quita al jugador, sin importar
cómo se escriba el nombre ("Naji Marshall" o "Marshall, Naji").

Usa un archivo temporal y una lista de activos falsa. No toca el JSON real ni usa red.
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
    "Naji Marshall", "Caleb Martin", "Cody Martin", "Jett Howard",
]


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


class TestQuitarAbreviado(unittest.TestCase):

    def setUp(self):
        huella_antes = _huella(ARCHIVO_REAL)
        self.addCleanup(lambda: self.assertEqual(
            _huella(ARCHIVO_REAL), huella_antes,
            "la prueba modificó el lesiones_del_dia.json real"))

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ruta = os.path.join(tmp.name, "lesiones_prueba.json")
        self.assertNotEqual(os.path.abspath(self.ruta), ARCHIVO_REAL)

        p_archivo = mock.patch.object(injury_report, "ARCHIVO", self.ruta)
        p_archivo.start()
        self.addCleanup(p_archivo.stop)

        self.activos = JUGADORES
        p_mapa = mock.patch.object(
            injury_report, "_obtener_mapa_activos",
            side_effect=lambda: _mapa(self.activos))
        p_mapa.start()
        self.addCleanup(p_mapa.stop)

    def escribir(self, reportes):
        with open(self.ruta, "w", encoding="utf-8") as f:
            json.dump({"actualizado": None, "reportes": reportes,
                       "minutos": {}}, f, ensure_ascii=False)

    def test_active_borra_nombre_completo_y_abreviado(self):
        self.escribir({"Naji Marshall": "OUT", "N. Marshall": "OUT"})
        injury_report.set_injury_status("Naji Marshall", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_cambio_de_estatus_reemplaza_abreviado_viejo(self):
        self.escribir({"N. Marshall": "OUT"})
        injury_report.set_injury_status("Naji Marshall", "QUESTIONABLE")
        self.assertEqual(injury_report.listar_reporte(),
                         {"Naji Marshall": "QUESTIONABLE"})

    def test_nombre_con_coma_borra_entrada_completa(self):
        self.escribir({"Naji Marshall": "OUT"})
        injury_report.set_injury_status("Marshall, Naji", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_nombre_con_coma_borra_entrada_abreviada(self):
        self.escribir({"N. Marshall": "OUT"})
        injury_report.set_injury_status("Marshall, Naji", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_abreviado_ambiguo_no_se_borra(self):
        self.escribir({"Caleb Martin": "OUT", "C. Martin": "OUT"})
        injury_report.set_injury_status("Caleb Martin", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {"C. Martin": "OUT"})

    def test_abreviado_de_otro_jugador_no_se_borra(self):
        self.escribir({"Naji Marshall": "OUT", "N. Bittle": "OUT"})
        injury_report.set_injury_status("Naji Marshall", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {"N. Bittle": "OUT"})

    def test_sin_lista_de_activos_no_borra_abreviados(self):
        self.activos = []
        self.escribir({"Naji Marshall": "OUT", "N. Marshall": "OUT"})
        injury_report.set_injury_status("Naji Marshall", "ACTIVE")
        self.assertEqual(injury_report.listar_reporte(), {"N. Marshall": "OUT"})


if __name__ == "__main__":
    unittest.main()