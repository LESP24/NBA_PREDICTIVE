"""
Fase 1: la prueba de estrés solo se MUESTRA. Los picks y el parlay no cambian.
Todo con mocks: no toca picks.db ni consume créditos de The Odds API.
"""
import sys
sys.path.insert(0, '.')
import unittest
from unittest import mock

import calibracion as C
import engine
import formato
from test_solo_over import correr
from sin_calibracion import sin_calibracion
import parametros as P

# Estas pruebas usan los pesos manuales de calibracion.py: un calibracion_k.json real (calibrar_k.py --guardar)
# no debe cambiarles el resultado. El k calibrado tiene sus pruebas en test_edge_encogido.py.
_SIN_K = mock.patch.multiple(P, USAR_K_CALIBRADO=False, FILTRO_EDGE_EXCESIVO=False, ESTRES_BIDIRECCIONAL=False,
                             UNA_APUESTA_POR_JUGADOR=False, UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False,
                             AJUSTE_MIN_ESCENARIO=False, GUARDAR_ETIQUETAS_RIVAL=False, SOMBRA_EXTRAS_UNDER=False, RADAR_CONTEXTO=False)


def setUpModule():
    _SIN_K.start()


def tearDownModule():
    _SIN_K.stop()



def _cand(direccion, p_modelo_lado, p_justa_lado):
    p_fin = 0.5 * p_modelo_lado + 0.5 * p_justa_lado   # PESO_MODELO = 0.50 del motor
    return {"direccion": direccion, "precio": 1.91, "prob_modelo": p_modelo_lado,
            "prob_justa": p_justa_lado, "prob_final": p_fin, "edge": p_fin - p_justa_lado,
            "ev": 0.0, "kelly": 0.0, "calidad": 0.0}


PROY = {"media": 4.73, "sigma": 2.0, "minutos_proy": 25.4}


class TestEstresDe(unittest.TestCase):

    def test_control_under_asistencias(self):
        # p_modelo_over 0.32 y p_justa_over 0.40 -> el cand trae las del lado UNDER (0.68 y 0.60)
        r = engine._estres_de(_cand("UNDER", 0.68, 0.60), "player_assists", 6.5, PROY)
        self.assertAlmostEqual(r["p_calibrada"], 0.612, places=3)
        # 0.601: distribución de conteo, la misma que usa el motor (0.582 era la aproximación normal)
        self.assertAlmostEqual(r["p_estres"], 0.601, places=3)
        self.assertAlmostEqual(r["min_estres"], 32.4, places=1)
        self.assertEqual(r["motivos_filtro"], [])

    def test_over_pasa_las_probabilidades_tal_cual(self):
        r = engine._estres_de(_cand("OVER", 0.58, 0.52), "player_rebounds", 5.5, PROY)
        directo = C.evaluar_linea("player_rebounds", "OVER", 5.5, 4.73, 2.0, 25.4, 0.58, 0.52, edge_motor_pp=3.0)
        self.assertAlmostEqual(r["p_calibrada"], directo["p_final"], places=9)
        self.assertAlmostEqual(r["p_estres"], directo["p_estres"], places=9)

    def test_edge_del_motor_dispara_motivo(self):
        r = engine._estres_de(_cand("UNDER", 0.90, 0.60), "player_assists", 6.5, PROY)   # edge 15pp
        self.assertTrue(any("edge" in m for m in r["motivos_filtro"]))

    def test_none_sin_minutos(self):
        for minutos in (None, 0, 0.0):
            r = engine._estres_de(_cand("UNDER", 0.68, 0.60), "player_assists", 6.5,
                                  {**PROY, "minutos_proy": minutos})
            self.assertEqual(set(r), set(engine.CAMPOS_ESTRES))
            self.assertTrue(all(v is None for v in r.values()), minutos)

    def test_none_sin_prob_justa(self):
        cand = _cand("OVER", 0.60, 0.50)
        cand["prob_justa"] = None
        r = engine._estres_de(cand, "player_points", 20.5, PROY)
        self.assertTrue(all(v is None for v in r.values()))


def _quitar(p):
    return {k: v for k, v in p.items() if k not in engine.CAMPOS_ESTRES and k not in engine.CAMPOS_NUEVOS_PICK}


def _parlay(res):
    return {f: ([(p["jugador"], p["mercado"], p["direccion"], p["linea"]) for p in pl["piernas"]],
                pl["prob_conjunta"]) for f, pl in res["parlays"].items()}


class TestPicksIdenticos(unittest.TestCase):
    """Con y sin los campos de estrés, el motor produce los mismos picks y parlay."""

    @classmethod
    def setUpClass(cls):
        with sin_calibracion():
            cls.con = correr((), stl=1.0, blk=0.5)
            vacio = dict.fromkeys(engine.CAMPOS_ESTRES)
            with mock.patch.object(engine, "_estres_de", return_value=vacio):
                cls.sin = correr((), stl=1.0, blk=0.5)

    def test_hay_picks_y_traen_los_campos(self):
        self.assertTrue(self.con["picks"])
        casino = [p for p in self.con["picks"] if p["fuente"] == "Oficial"]
        self.assertTrue(casino)
        for p in casino:
            self.assertTrue(set(engine.CAMPOS_ESTRES) <= set(p))
            self.assertIsNotNone(p["p_estres"])
            self.assertIsInstance(p["motivos_filtro"], list)

    def test_mismos_picks_en_el_mismo_orden(self):
        self.assertEqual([_quitar(p) for p in self.con["picks"]], [_quitar(p) for p in self.sin["picks"]])

    def test_mismo_parlay(self):
        self.assertEqual(_parlay(self.con), _parlay(self.sin))

    def test_mismas_lineas_registradas_salvo_los_campos_de_estres(self):
        # desde la Fase 2 las líneas con pick guardan min_estres/p_estres/p_calibrada
        ignorar = ("min_estres", "p_estres", "p_calibrada")
        quitar = lambda l: {k: v for k, v in l.items() if k not in ignorar}
        self.assertEqual([quitar(l) for l in self.con["lineas"]], [quitar(l) for l in self.sin["lineas"]])


class TestFormato(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.res = correr((), stl=1.0, blk=0.5)

    def test_muestra_estres_bajo_la_jugada(self):
        texto = formato.a_texto(self.res)
        self.assertIn("↳ Estrés:", texto)
        self.assertIn("calibrada", texto)
        self.assertIn("cuota mínima", texto)

    def test_ejemplo_de_formato(self):
        p = {"p_estres": 0.582, "min_estres": 32.4, "p_calibrada": 0.612, "motivos_filtro": []}
        self.assertEqual(formato._linea_estres(p),
                         "\n    ↳ Estrés: 32 min → 58% | calibrada 61% | cuota mínima 1.63x")

    def test_motivos_en_linea_aparte(self):
        p = {"p_estres": 0.50, "min_estres": 30.0, "p_calibrada": 0.60, "motivos_filtro": ["motivo A", "motivo B"]}
        self.assertTrue(formato._linea_estres(p).endswith("\n    ↳ ⚠️ motivo A; motivo B"))

    def test_sin_campos_o_en_none_el_texto_no_cambia(self):
        res_none = {**self.res, "picks": [{**p, **dict.fromkeys(engine.CAMPOS_ESTRES)} for p in self.res["picks"]]}
        res_sin = {**self.res, "picks": [_quitar(p) for p in self.res["picks"]]}
        t_none, t_sin = formato.a_texto(res_none), formato.a_texto(res_sin)
        self.assertEqual(t_none, t_sin)
        self.assertNotIn("Estrés", t_sin)

    def test_sin_calibrada_solo_muestra_estres(self):
        p = {"p_estres": 0.58, "min_estres": 32.0, "p_calibrada": None, "motivos_filtro": []}
        self.assertEqual(formato._linea_estres(p), "\n    ↳ Estrés: 32 min → 58%")


class TestMercadoMinimoConTolerancia(unittest.TestCase):
    def test_ancla_draftea_190_no_es_menor_que_50(self):
        # (1/1.90)*(1-0.05) = 0.49999999999999994 por punto flotante: es 50%, no "menos de 50%"
        p_justa = (1.0 / 1.90) * (1.0 - 0.05)
        self.assertLess(p_justa, 0.5)
        r = C.evaluar_linea("player_rebounds", "OVER", 5.5, 6.0, 2.0, 28.0, 0.55, p_justa)
        self.assertFalse(any("el mercado da solo" in m for m in r["motivos"]))

    def test_mercado_realmente_bajo_sigue_marcandose(self):
        r = C.evaluar_linea("player_rebounds", "OVER", 5.5, 6.0, 2.0, 28.0, 0.55, 0.48)
        self.assertTrue(any("el mercado da solo" in m for m in r["motivos"]))


if __name__ == "__main__":
    unittest.main()