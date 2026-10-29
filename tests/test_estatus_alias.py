"""
Pruebas del mapa de alias de estatus (DOUBTFUL -> OUT, PROBABLE -> ACTIVE).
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


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


def _mapa(nombres):
    return {normalizar_nombre(n): n for n in nombres}


JUGADORES = [
    "John Doe", "Jane Smith", "Brandin Podziemski", "T.J. McConnell",
    "Dereck Lively II", "Jimmy Butler III", "Caleb Martin",
]


class TestEstatusAlias(unittest.TestCase):

    def setUp(self):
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

    def cargar(self, activos=None):
        if activos is None:
            activos = JUGADORES
        with mock.patch.object(injury_report, "_obtener_mapa_activos", return_value=_mapa(activos)):
            return injury_report.cargar_reporte()

    def test_doubtful_a_out(self):
        """DOUBTFUL debe tratarse como OUT con peso 1.0."""
        reportes = {"John Doe": "DOUBTFUL"}
        self.escribir(reportes)
        reporte, _ = self.cargar()
        # La clave se normaliza; el estatus debe ser OUT
        self.assertEqual(reporte, {"john doe": "OUT"})
        # Verificar peso de volumen
        self.assertEqual(injury_report.peso_volumen("OUT"), 1.0)

    def test_probable_a_active(self):
        """PROBABLE debe tratarse como ACTIVE con peso 0.0."""
        reportes = {"John Doe": "PROBABLE"}
        self.escribir(reportes)
        reporte, _ = self.cargar()
        # El estatus debe ser ACTIVE
        self.assertEqual(reporte, {"john doe": "ACTIVE"})
        # ACTIVE no está en PESO_VOLUMEN, así que retorna 0.0 por defecto
        self.assertEqual(injury_report.peso_volumen("ACTIVE"), 0.0)

    def test_doubtful_con_espacios(self):
        """"doubtful " (minúsculas y espacio) debe normalizarse a OUT."""
        reportes = {"John Doe": "doubtful "}
        self.escribir(reportes)
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"john doe": "OUT"})
        self.assertEqual(injury_report.peso_volumen("OUT"), 1.0)

    def test_questionable_sin_cambio(self):
        """QUESTIONABLE debe permanecer sin cambio."""
        reportes = {"John Doe": "QUESTIONABLE"}
        self.escribir(reportes)
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"john doe": "QUESTIONABLE"})
        self.assertEqual(injury_report.peso_volumen("QUESTIONABLE"), 0.5)

    def test_estatus_desconocido_se_omite(self):
        """Un estatus desconocido se omite del reporte (avisa en el log)."""
        reportes = {"John Doe": "DUDOSO"}
        self.escribir(reportes)
        with self.assertLogs(level="WARNING"):
            reporte, _ = self.cargar()
        self.assertEqual(reporte, {})

    def test_mixto_en_misma_entrada(self):
        """Mezclar DOUBTFUL y PROBABLE en distintas entradas."""
        reportes = {"John Doe": "DOUBTFUL", "Jane Smith": "PROBABLE"}
        self.escribir(reportes)
        reporte, _ = self.cargar()
        self.assertEqual(reporte, {"john doe": "OUT", "jane smith": "ACTIVE"})
        self.assertEqual(injury_report.peso_volumen("OUT"), 1.0)
        self.assertEqual(injury_report.peso_volumen("ACTIVE"), 0.0)


if __name__ == "__main__":
    unittest.main()