"""
Pruebas: cargar_reporte() avisa (logging.warning "Archivo de lesiones ...")
cuando el JSON es válido pero no tiene la forma esperada
(clave "reportes" ausente o que no es diccionario).

No toca lesiones_del_dia.json real ni usa red.
"""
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
MARCA = "Archivo de lesiones"
CENTINELA = "centinela-prueba"

JUGADORES = [
    "Brandin Podziemski", "T.J. McConnell", "Dereck Lively II",
    "Jimmy Butler III", "Caleb Martin", "Cody Martin",
    "Tyrese Martin", "Jett Howard",
]


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


class TestAdvertenciaEstructura(unittest.TestCase):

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

        p_mapa = mock.patch.object(
            injury_report, "_obtener_mapa_activos",
            return_value=_mapa(JUGADORES))
        p_mapa.start()
        self.addCleanup(p_mapa.stop)

    def escribir_crudo(self, texto):
        """Escribe el texto tal cual, SIN envolverlo en {'reportes': ...}."""
        with open(self.ruta, "w", encoding="utf-8") as f:
            f.write(texto)

    def cargar_y_capturar(self):
        """Devuelve (resultado, mensajes_de_warning_sin_centinela)."""
        with self.assertLogs(level="WARNING") as cm:
            logging.warning(CENTINELA)  # evita fallo de assertLogs sin logs
            resultado = injury_report.cargar_reporte()
        mensajes = [r.getMessage() for r in cm.records
                    if r.getMessage() != CENTINELA]
        return resultado, mensajes

    def assert_con_aviso(self, texto):
        self.escribir_crudo(texto)
        resultado, mensajes = self.cargar_y_capturar()
        self.assertTrue(
            any(MARCA in m for m in mensajes),
            f"Se esperaba aviso '{MARCA}'. Mensajes: {mensajes}")
        self.assertIsInstance(resultado, tuple)
        self.assertIsInstance(resultado[0], dict)

    def assert_sin_aviso(self):
        resultado, mensajes = self.cargar_y_capturar()
        self.assertFalse(
            any(MARCA in m for m in mensajes),
            f"No se esperaba aviso de estructura. Mensajes: {mensajes}")
        return resultado

    # ---------- CON aviso ----------
    def test_aviso_json_plano_sin_clave_reportes(self):
        self.assert_con_aviso('{"Nombre": "OUT"}')

    def test_aviso_reportes_es_texto(self):
        self.assert_con_aviso('{"reportes": "texto"}')

    def test_aviso_reportes_es_lista(self):
        self.assert_con_aviso('{"reportes": []}')

    def test_aviso_reportes_es_null(self):
        self.assert_con_aviso('{"reportes": null}')

    def test_aviso_raiz_es_lista(self):
        self.assert_con_aviso('["a"]')

    # ---------- SIN aviso ----------
    def test_sin_aviso_archivo_inexistente(self):
        self.assertFalse(os.path.exists(self.ruta))
        self.assert_sin_aviso()

    def test_sin_aviso_json_invalido(self):
        self.escribir_crudo("esto no es json válido")
        self.assert_sin_aviso()

    def test_sin_aviso_archivo_vacio(self):
        self.escribir_crudo("")
        self.assert_sin_aviso()

    def test_sin_aviso_json_correcto(self):
        self.escribir_crudo(
            '{"actualizado": "2026-10-28", '
            '"reportes": {"Caleb Martin": "OUT"}, "minutos": {}}')
        resultado = self.assert_sin_aviso()
        self.assertIsInstance(resultado[0], dict)


if __name__ == "__main__":
    unittest.main()