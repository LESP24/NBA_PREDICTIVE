"""
Pruebas 3b-4a:
- cargar_reporte(): un estatus que no es texto (null, número, lista) avisa con
  logging.warning y esa entrada se omite; no lanza AttributeError.
- set_injury_status(): acepta los alias DOUBTFUL -> OUT y PROBABLE -> ACTIVE.

Usa un archivo temporal y una lista de activos falsa. No toca el JSON real ni usa red.
"""
import json
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import injury_report
from utils import normalizar_nombre

ARCHIVO_REAL = os.path.abspath(injury_report.ARCHIVO)
MARCA = "estatus no es texto"
CENTINELA = "centinela-prueba"

JUGADORES = ["Naji Marshall", "Caleb Martin", "Cody Martin", "Jett Howard"]


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


class BaseTemporal(unittest.TestCase):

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

    def cargar_y_capturar(self):
        """Devuelve (resultado, mensajes_de_warning_sin_centinela)."""
        with self.assertLogs(level="WARNING") as cm:
            logging.warning(CENTINELA)  # evita fallo de assertLogs sin logs
            resultado = injury_report.cargar_reporte()
        mensajes = [r.getMessage() for r in cm.records
                    if r.getMessage() != CENTINELA]
        return resultado, mensajes


class TestEstatusNoTexto(BaseTemporal):

    def test_no_texto_avisa_y_se_omite(self):
        for malo in (None, 5, ["OUT"], {"a": 1}):
            with self.subTest(estatus=malo):
                self.escribir({"Naji Marshall": malo, "Caleb Martin": "OUT"})
                (reporte, _), mensajes = self.cargar_y_capturar()
                self.assertTrue(
                    any(MARCA in m for m in mensajes),
                    f"Se esperaba aviso '{MARCA}'. Mensajes: {mensajes}")
                self.assertEqual(reporte, {"caleb martin": "OUT"})

    def test_sin_lista_de_activos_tambien_omite(self):
        self.activos = []
        self.escribir({"Naji Marshall": None, "Caleb Martin": "OUT"})
        (reporte, _), mensajes = self.cargar_y_capturar()
        self.assertTrue(any(MARCA in m for m in mensajes),
                        f"Se esperaba aviso '{MARCA}'. Mensajes: {mensajes}")
        self.assertEqual(reporte, {"caleb martin": "OUT"})
        self.assertEqual([r[0] for r in injury_report.resumen_resoluciones()],
                         ["Caleb Martin"])

    def test_texto_valido_no_avisa(self):
        """Guarda: espacios, minúsculas y alias siguen funcionando sin aviso."""
        self.escribir({"Caleb Martin": " out ", "Naji Marshall": "DOUBTFUL"})
        (reporte, _), mensajes = self.cargar_y_capturar()
        self.assertFalse(any(MARCA in m for m in mensajes),
                         f"No se esperaba aviso. Mensajes: {mensajes}")
        self.assertEqual(reporte, {"caleb martin": "OUT",
                                   "naji marshall": "OUT"})


class TestAliasEnSetInjuryStatus(BaseTemporal):

    def test_doubtful_se_guarda_como_out(self):
        self.escribir({})
        injury_report.set_injury_status("Naji Marshall", "DOUBTFUL")
        self.assertEqual(injury_report.listar_reporte(),
                         {"Naji Marshall": "OUT"})

    def test_alias_en_minusculas(self):
        self.escribir({})
        injury_report.set_injury_status("Naji Marshall", "doubtful")
        self.assertEqual(injury_report.listar_reporte(),
                         {"Naji Marshall": "OUT"})

    def test_probable_quita_la_entrada(self):
        self.escribir({"Naji Marshall": "OUT"})
        injury_report.set_injury_status("Naji Marshall", "PROBABLE")
        self.assertEqual(injury_report.listar_reporte(), {})

    def test_estatus_invalido_sigue_fallando_sin_tocar_el_archivo(self):
        """Guarda: un estatus desconocido lanza ValueError y no cambia nada."""
        self.escribir({"Caleb Martin": "OUT"})
        with self.assertRaises(ValueError):
            injury_report.set_injury_status("Naji Marshall", "GTD")
        self.assertEqual(injury_report.listar_reporte(),
                         {"Caleb Martin": "OUT"})


if __name__ == "__main__":
    unittest.main()