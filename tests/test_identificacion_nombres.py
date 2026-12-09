"""
Pruebas: identificación de jugadores sin importar cómo se escriba el nombre.

- Variantes de escritura se resuelven solas (EXACTO / RESUELTO).
- Apellido solo y erratas NUNCA se aplican solas: quedan SIN_COINCIDENCIA,
  pero con los candidatos en la lista para que el aviso los muestre.

No toca el JSON real ni usa red.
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
    "Naji Marshall", "Caleb Martin", "Cody Martin",
    "Jimmy Butler III", "T.J. McConnell", "Jett Howard",
]
MAPA = {normalizar_nombre(n): n for n in JUGADORES}


def resolver(texto):
    return injury_report._resolver_estado_nombre(texto, MAPA)


def _huella(ruta):
    if not os.path.exists(ruta):
        return None
    return (os.path.getsize(ruta), os.path.getmtime(ruta))


class TestIdentificacionNombres(unittest.TestCase):

    def test_variantes_de_escritura_dan_exacto(self):
        casos = {
            "naji marshall": "Naji Marshall",
            "NAJI  MARSHALL": "Naji Marshall",
            "Nají Marshall": "Naji Marshall",
            "Marshall, Naji": "Naji Marshall",
            "Jimmy Butler": "Jimmy Butler III",
            "Jimmy Butler III": "Jimmy Butler III",
            "Jimmy Butler, III": "Jimmy Butler III",
            "TJ McConnell": "T.J. McConnell",
            "T.J. McConnell": "T.J. McConnell",
        }
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                estado, clave, _, _ = resolver(texto)
                self.assertEqual(estado, "EXACTO")
                self.assertEqual(clave, normalizar_nombre(esperado))

    def test_inicial_mas_apellido_unico_da_resuelto(self):
        for texto in ("N. Marshall", "N.Marshall", "n marshall"):
            with self.subTest(texto=texto):
                estado, clave, _, _ = resolver(texto)
                self.assertEqual(estado, "RESUELTO")
                self.assertEqual(clave, "naji marshall")

    def test_inicial_ambigua_da_ambiguo(self):
        estado, _, _, candidatos = resolver("C. Martin")
        self.assertEqual(estado, "AMBIGUO")
        self.assertEqual(sorted(candidatos), ["caleb martin", "cody martin"])

    def test_apellido_solo_sugiere_pero_no_resuelve(self):
        estado, _, _, candidatos = resolver("Marshall")
        self.assertEqual(estado, "SIN_COINCIDENCIA")
        self.assertIn("naji marshall", candidatos)

    def test_errata_sugiere_pero_no_resuelve(self):
        estado, _, _, candidatos = resolver("Naji Marshal")
        self.assertEqual(estado, "SIN_COINCIDENCIA")
        self.assertIn("naji marshall", candidatos)

    def test_nombre_sin_parecido_no_tiene_candidatos(self):
        estado, _, _, candidatos = resolver("Zzz Qqq")
        self.assertEqual(estado, "SIN_COINCIDENCIA")
        self.assertEqual(candidatos, [])

    def test_sugerencia_no_cambia_la_clave(self):
        """Guarda: una sugerencia jamás sustituye la clave del jugador."""
        for texto in ("Marshall", "Naji Marshal"):
            with self.subTest(texto=texto):
                estado, clave, _, _ = resolver(texto)
                self.assertEqual(estado, "SIN_COINCIDENCIA")
                self.assertEqual(clave, normalizar_nombre(texto))

    def test_cargar_reporte_no_aplica_la_sugerencia(self):
        """Guarda: {"Marshall": "OUT"} no marca OUT a Naji Marshall."""
        huella_antes = _huella(ARCHIVO_REAL)
        self.addCleanup(lambda: self.assertEqual(
            _huella(ARCHIVO_REAL), huella_antes,
            "la prueba modificó el lesiones_del_dia.json real"))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ruta = os.path.join(tmp.name, "lesiones_prueba.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"actualizado": None, "reportes": {"Marshall": "OUT"},
                       "minutos": {}}, f)
        with mock.patch.object(injury_report, "ARCHIVO", ruta), \
             mock.patch.object(injury_report, "_obtener_mapa_activos",
                               return_value=MAPA):
            reporte, _ = injury_report.cargar_reporte()
        self.assertNotIn("naji marshall", reporte)


if __name__ == "__main__":
    unittest.main()