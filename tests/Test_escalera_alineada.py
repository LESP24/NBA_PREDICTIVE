"""Punto 3: la escalera de Draftea usa la probabilidad calibrada y muestra equilibrio y con margen."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import calibracion as C  # noqa: E402
import edge_model as E  # noqa: E402
import formato  # noqa: E402
import parametros as P  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)
from test_solo_over import correr  # noqa: E402
from sin_calibracion import sin_calibracion  # noqa: E402

# Estas pruebas usan los pesos manuales de calibracion.py: un calibracion_k.json real (calibrar_k.py --guardar)
# no debe cambiarles el resultado. El k calibrado tiene sus pruebas en test_edge_encogido.py.
_SIN_K = mock.patch.object(P, "USAR_K_CALIBRADO", False)


def setUpModule():
    _SIN_K.start()


def tearDownModule():
    _SIN_K.stop()



class TestEscaleraEdge(unittest.TestCase):
    ARGS = (27.0, 7.5, 24.5, "normal", 0.50)

    def test_sin_argumentos_nuevos_queda_igual(self):
        filas = E.escalera_multiplicadores(*self.ARGS)
        self.assertTrue(filas)
        for f in filas:
            self.assertNotIn("mult_equilibrio", f)
            self.assertAlmostEqual(f["p_final"], P.PESO_MODELO * f["p_modelo"] + (1 - P.PESO_MODELO) * f["p_mercado"])
            self.assertAlmostEqual(f["mult_min"], (1 + P.EV_OBJETIVO_ESCALERA) / f["p_final"])

    def test_peso_calibrado_y_equilibrio(self):
        w = C.peso_modelo("player_points")
        filas = E.escalera_multiplicadores(*self.ARGS, peso_modelo=w, con_equilibrio=True)
        for f in filas:
            self.assertAlmostEqual(f["p_final"], w * f["p_modelo"] + (1 - w) * f["p_mercado"])
            self.assertAlmostEqual(f["mult_equilibrio"], 1.0 / f["p_final"])
            self.assertAlmostEqual(f["mult_min"], (1 + P.EV_OBJETIVO_ESCALERA) * f["mult_equilibrio"])
            self.assertGreater(f["mult_min"], f["mult_equilibrio"])

    def test_p_final_coincide_con_la_mezcla_del_filtro(self):
        # en la linea del casino (paso 0) la prob. de la escalera == la que usa calibracion.evaluar_linea
        w = C.peso_modelo("player_assists")
        f0 = next(f for f in E.escalera_multiplicadores(*self.ARGS, pasos=(0,), peso_modelo=w))
        esperado = C.p_final_mezclada("player_assists", f0["p_modelo"], f0["p_mercado"])
        self.assertAlmostEqual(f0["p_final"], esperado)

    def test_peso_modelo_por_mercado(self):
        self.assertEqual(C.peso_modelo("player_assists"), 0.15)
        self.assertEqual(C.peso_modelo("player_points"), C.PESO_MODELO_DEFECTO)


class TestEscaleraFormato(unittest.TestCase):
    def _pick(self, fila):
        return {"jugador": "J", "mercado_nombre": "Puntos", "direccion": "OVER", "linea": 20.5, "proyeccion": 21.0,
                "minutos_proy": 30.0, "prob_final": 0.55, "ev": None, "flags": [], "escalera": [fila]}

    def test_formato_nuevo(self):
        fila = {"umbral": 19.5, "lado": "OVER", "p_modelo": 0.6, "p_mercado": 0.5, "p_final": 0.55,
                "mult_min": 1.91, "mult_equilibrio": 1.82}
        texto = formato._linea_pick(self._pick(fila))
        self.assertIn("En Draftea debería pagar al menos", texto)
        self.assertIn("19.5+ (55%, casinos 50%) → equilibrio 1.82x, con margen 1.91x", texto)

    def test_formato_viejo_sin_cambios(self):
        fila = {"umbral": 19.5, "lado": "OVER", "p_modelo": 0.6, "p_mercado": 0.5, "p_final": 0.55, "mult_min": 1.91}
        self.assertIn("19.5+ (55%) → 1.91x", formato._linea_pick(self._pick(fila)))


class TestEscaleraEnElMotor(unittest.TestCase):
    def _escaleras(self, valor):
        with sin_calibracion(), mock.patch.object(P, "ESCALERA_ALINEADA", valor):
            res = correr((), stl=1.0, blk=0.5)
        return [p for p in res["picks"] if p.get("escalera")]

    def test_interruptor_encendido(self):
        picks = self._escaleras(True)
        self.assertTrue(picks)
        for p in picks:
            w = C.peso_modelo(p["mercado"]) if "mercado" in p else None
            for f in p["escalera"]:
                self.assertIn("mult_equilibrio", f)
                self.assertAlmostEqual(f["mult_equilibrio"], 1.0 / f["p_final"])
            if w is not None:
                f0 = p["escalera"][0]
                self.assertAlmostEqual(f0["p_final"], w * f0["p_modelo"] + (1 - w) * f0["p_mercado"])

    def test_interruptor_apagado(self):
        picks = self._escaleras(False)
        self.assertTrue(picks)
        for p in picks:
            for f in p["escalera"]:
                self.assertNotIn("mult_equilibrio", f)


if __name__ == "__main__":
    unittest.main()