"""
Pruebas 3b-4b:
- cargar_reporte(): un estatus de texto desconocido ("GTD", "OUTT", "") avisa con
  logging.warning y esa entrada se omite (el jugador cuenta como activo).
- Sin lista de activos, los estatus también se normalizan (alias, mayúsculas).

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
MARCA_DESCONOCIDO = "estatus desconocido"
MARCA_NO_TEXTO = "estatus no es texto"
CENTINELA = "centinela-prueba"

JUGADORES = ["Naji Marshall", "Caleb Martin", "Cody Martin", "Jett Howard"]


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


class TestEstatusDesconocido(unittest.TestCase):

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

    def test_desconocidos_avisan_y_se_omiten(self):
        for malo in ("GTD", "OUTT", "", "   "):
            with self.subTest(estatus=malo):
                self.escribir({"Naji Marshall": malo, "Caleb Martin": "OUT"})
                (reporte, _), mensajes = self.cargar_y_capturar()
                self.assertTrue(
                    any(MARCA_DESCONOCIDO in m for m in mensajes),
                    f"Se esperaba aviso '{MARCA_DESCONOCIDO}'. Mensajes: {mensajes}")
                self.assertEqual(reporte, {"caleb martin": "OUT"})

    def test_sin_lista_normaliza_y_omite(self):
        self.activos = []
        self.escribir({"Naji Marshall": "doubtful", "Caleb Martin": "GTD",
                       "Jett Howard": " out "})
        (reporte, _), mensajes = self.cargar_y_capturar()
        self.assertTrue(
            any(MARCA_DESCONOCIDO in m for m in mensajes),
            f"Se esperaba aviso '{MARCA_DESCONOCIDO}'. Mensajes: {mensajes}")
        self.assertEqual(reporte, {"naji marshall": "OUT",
                                   "jett howard": "OUT"})

    def test_validos_no_avisan(self):
        """Guarda: OUT, QUESTIONABLE, ACTIVE y alias no generan ningún aviso."""
        self.escribir({"Caleb Martin": "OUT", "Naji Marshall": "QUESTIONABLE",
                       "Jett Howard": "ACTIVE", "Cody Martin": "probable"})
        (reporte, _), mensajes = self.cargar_y_capturar()
        self.assertFalse(
            any(MARCA_DESCONOCIDO in m or MARCA_NO_TEXTO in m for m in mensajes),
            f"No se esperaba aviso. Mensajes: {mensajes}")
        self.assertEqual(reporte, {"caleb martin": "OUT",
                                   "naji marshall": "QUESTIONABLE",
                                   "jett howard": "ACTIVE",
                                   "cody martin": "ACTIVE"})

    def test_resoluciones_no_incluyen_omitidos(self):
        self.escribir({"Naji Marshall": "GTD", "Caleb Martin": "OUT"})
        self.cargar_y_capturar()
        self.assertEqual([r[0] for r in injury_report.resumen_resoluciones()],
                         ["Caleb Martin"])


if __name__ == "__main__":
    unittest.main()