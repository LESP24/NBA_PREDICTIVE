"""k calibrado con picks.db, edge sobre la probabilidad encogida y comparación de Draftea con el mercado."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import calibracion as C  # noqa: E402
import calibrar_k as CK  # noqa: E402
import edge_model as EM  # noqa: E402
import formato  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
from sin_calibracion import sin_calibracion  # noqa: E402
from test_solo_over import _casino, correr, draftea_default  # noqa: E402


# --------------------------------------------------------------------------- calibrar_k
def _filas(mercado, n, sesgo_modelo, ruido=0.0):
    """n líneas: el mercado acierta su probabilidad; el modelo = mercado + sesgo_modelo (ruido si ruido > 0)."""
    filas = []
    for i in range(n):
        pj = 0.40 + 0.2 * ((i * 7) % 10) / 10.0           # 0.40 .. 0.58
        y = 1.0 if ((i * 37) % 100) / 100.0 < pj else 0.0   # resultado que respeta pj en promedio
        filas.append((mercado, min(0.99, max(0.01, pj + sesgo_modelo * (1 if i % 2 else -1) * (1 + ruido))), pj, y, ""))
    return filas


class TestCalibrarK(unittest.TestCase):
    def test_brier_por_k_extremos(self):
        datos = [(0.9, 0.5, 1.0), (0.1, 0.5, 0.0)]            # modelo perfecto, mercado indeciso
        b = CK.brier_por_k(datos)
        self.assertAlmostEqual(b[0.0], 0.25)
        self.assertAlmostEqual(b[1.0], 0.01)
        self.assertEqual(CK.mejor_k(b), 1.0)
        self.assertEqual(len(b), 11)

    def test_mercado_perfecto_da_k_cero(self):
        datos = [(0.1, 0.9, 1.0), (0.9, 0.1, 0.0)] * 5        # el modelo se equivoca siempre, el mercado acierta
        self.assertEqual(CK.mejor_k(CK.brier_por_k(datos)), 0.0)

    def test_empate_elige_el_k_mas_chico(self):
        datos = [(0.7, 0.7, 1.0), (0.3, 0.3, 0.0)]            # modelo = mercado: todos los k valen igual
        self.assertEqual(CK.mejor_k(CK.brier_por_k(datos)), 0.0)

    def test_k_propio_global_o_ninguno_segun_la_muestra(self):
        filas = _filas("player_points", 120, 0.0) + _filas("player_blocks", 30, 0.0)
        r = CK.calibrar(filas, min_lineas=100)
        self.assertEqual(r["mercados"]["player_points"]["usa"], "mercado")
        self.assertEqual(r["mercados"]["player_blocks"]["usa"], "global")
        self.assertEqual(r["mercados"]["player_blocks"]["k"], r["global"]["k_optimo"])
        r = CK.calibrar(filas[:50], min_lineas=100)
        self.assertFalse(r["global"]["suficiente"])
        self.assertEqual(r["mercados"]["player_points"]["usa"], "ninguno")
        self.assertIsNone(r["mercados"]["player_points"]["k"])
        self.assertIn("Ni el conjunto llega", CK.texto(r))

    def test_json_solo_trae_k_donde_hay_muestra(self):
        r = CK.calibrar(_filas("player_points", 40, 0.0), min_lineas=100)
        j = CK.a_json(r)
        self.assertIsNone(j["global"]["k"])
        self.assertIsNone(j["mercados"]["player_points"]["k"])

    def test_texto_muestra_brier_de_cada_k_y_la_muestra(self):
        t = CK.texto(CK.calibrar(_filas("player_points", 120, 0.05) + _filas("player_blocks", 30, 0.05)))
        for k in ("0.0", "0.5", "1.0"):
            self.assertIn(k, t)
        self.assertIn("120", t)
        self.assertIn("insuficiente: faltan 70", t)

    def test_lee_la_base_y_excluye_pushes_y_sin_resultado(self):
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        tmp.close()
        os.unlink(tmp.name)
        self.addCleanup(lambda: os.path.exists(tmp.name) and os.unlink(tmp.name))
        with mock.patch.object(pick_log, "DB_PATH", tmp.name):
            conn = pick_log._conectar()
            for valor, linea in ((10.0, 9.5), (9.0, 9.5), (9.5, 9.5), (None, 9.5)):
                conn.execute("INSERT INTO lineas (fecha, jugador, mercado, linea, prob_modelo_over, prob_justa_over,"
                             " valor_real, version) VALUES ('2026-11-20','J','player_points',?,0.6,0.5,?,'v+cal')",
                             (linea, valor))
            conn.commit()
            conn.close()
        c = CK.abrir_solo_lectura(tmp.name)
        filas = CK.cargar_lineas(c)
        c.close()
        self.assertEqual(len(filas), 2)                         # sin push (9.5 vs 9.5) y sin valor_real vacío
        self.assertEqual(sorted(f[3] for f in filas), [0.0, 1.0])


# --------------------------------------------------------------------------- calibracion.peso_modelo
class TestLeerK(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w", encoding="utf-8")
        self.tmp.close()
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))
        for p in (mock.patch.object(P, "K_ARCHIVO", self.tmp.name), mock.patch.object(P, "USAR_K_CALIBRADO", True)):
            p.start()
            self.addCleanup(p.stop)

    def _escribir(self, datos, mtime=None):
        with open(self.tmp.name, "w", encoding="utf-8") as f:
            f.write(datos if isinstance(datos, str) else json.dumps(datos))
        if mtime:
            os.utime(self.tmp.name, (mtime, mtime))

    def test_k_propio_global_y_manual(self):
        self._escribir({"n_lineas": 500, "min_lineas": 100, "global": {"k": 0.2, "n": 500},
                        "mercados": {"player_points": {"k": 0.0, "n": 200, "usa": "mercado"},
                                     "player_blocks": {"k": None, "n": 20, "usa": "ninguno"}}}, 1000)
        self.assertEqual(C.peso_modelo("player_points"), 0.0)       # propio, aunque sea 0
        self.assertEqual(C.peso_modelo("player_blocks"), 0.2)       # sin k propio: el global
        self.assertEqual(C.peso_modelo("player_threes"), 0.2)       # mercado que no está en el archivo: global
        self.assertEqual(C.estado_k()[0], "ok")

    def test_sin_muestra_usa_los_pesos_manuales_y_avisa(self):
        self._escribir({"n_lineas": 40, "min_lineas": 100, "global": {"k": None, "n": 40},
                        "mercados": {"player_assists": {"k": None, "n": 40, "usa": "ninguno"}}}, 2000)
        self.assertEqual(C.peso_modelo("player_assists"), C.PESO_MODELO["player_assists"])
        self.assertEqual(C.peso_modelo("player_points"), C.PESO_MODELO_DEFECTO)
        estado, msg = C.estado_k()
        self.assertEqual(estado, "sin_muestra")
        self.assertIn("40 líneas", msg)

    def test_sin_archivo_o_archivo_roto(self):
        os.unlink(self.tmp.name)
        self.assertEqual(C.peso_modelo("player_assists"), C.PESO_MODELO["player_assists"])
        self.assertEqual(C.estado_k()[0], "sin_archivo")
        self._escribir("esto no es json", 3000)
        self.assertEqual(C.peso_modelo("player_points"), C.PESO_MODELO_DEFECTO)
        self.assertEqual(C.estado_k()[0], "sin_archivo")

    def test_interruptor_apagado_ignora_el_archivo(self):
        self._escribir({"global": {"k": 0.9, "n": 500}, "mercados": {}}, 4000)
        self.assertEqual(C.peso_modelo("player_points"), 0.9)
        with mock.patch.object(P, "USAR_K_CALIBRADO", False):
            self.assertEqual(C.peso_modelo("player_points"), C.PESO_MODELO_DEFECTO)
            self.assertEqual(C.estado_k()[0], "apagado")

    def test_recarga_si_cambia_el_archivo(self):
        self._escribir({"global": {"k": 0.3, "n": 500}, "mercados": {}}, 5000)
        self.assertEqual(C.peso_modelo("player_points"), 0.3)
        self._escribir({"global": {"k": 0.6, "n": 500}, "mercados": {}}, 6000)
        self.assertEqual(C.peso_modelo("player_points"), 0.6)


# --------------------------------------------------------------------------- edge_model
class TestEdgeConPeso(unittest.TestCase):
    MODELO = {"OVER": 0.62, "UNDER": 0.38}
    PRECIOS = {"OVER": 1.91, "UNDER": 1.91}

    def test_por_defecto_es_lo_de_siempre(self):
        self.assertEqual(EM.evaluar_lados(self.MODELO, self.PRECIOS),
                         EM.evaluar_lados(self.MODELO, self.PRECIOS, peso_modelo=P.PESO_MODELO, edge_min=P.EDGE_MIN))

    def test_peso_chico_no_pasa_el_filtro_de_edge(self):
        self.assertIsNotNone(EM.evaluar_lados(self.MODELO, self.PRECIOS))                  # 50/50: edge crudo +6pp
        self.assertIsNone(EM.evaluar_lados(self.MODELO, self.PRECIOS, peso_modelo=0.05))   # encogido: +0.6pp

    def test_el_edge_sale_de_la_probabilidad_encogida(self):
        c = EM.evaluar_lados(self.MODELO, self.PRECIOS, peso_modelo=0.5, edge_min=0.0)
        self.assertAlmostEqual(c["prob_final"], c["prob_justa"] + 0.5 * (c["prob_modelo"] - c["prob_justa"]))
        self.assertAlmostEqual(c["edge"], c["prob_final"] - c["prob_justa"])

    def test_umbral_con_p_mercado_reemplaza_al_ancla(self):
        c = EM.evaluar_umbral(0.7, 1.90, p_mercado=0.60, peso_modelo=0.5, edge_min=0.0)
        self.assertAlmostEqual(c["prob_justa"], 0.60)
        self.assertAlmostEqual(c["prob_final"], 0.65)
        # con k = 0 la probabilidad es la del mercado: a 1.90x (implícita 52.6%) un 50% no tiene edge
        self.assertIsNone(EM.evaluar_umbral(0.7, 1.90, p_mercado=0.50, peso_modelo=0.0, edge_min=0.0))


# --------------------------------------------------------------------------- motor
class _MotorBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".json", delete=False)
        self.tmp.close()
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))
        p = mock.patch.object(P, "K_ARCHIVO", self.tmp.name)
        p.start()
        self.addCleanup(p.stop)

    def k(self, valor):
        with open(self.tmp.name, "w", encoding="utf-8") as f:
            json.dump({"n_lineas": 500, "min_lineas": 100, "global": {"k": valor, "n": 500}, "mercados": {}}, f)
        os.utime(self.tmp.name, (os.path.getmtime(self.tmp.name) + 10, os.path.getmtime(self.tmp.name) + 10))

    def correr(self, edge_final=True, draftea=None, **kw):
        with sin_calibracion(), mock.patch.multiple(P, USAR_K_CALIBRADO=True, EDGE_SOBRE_P_FINAL=edge_final,
                                                    DRAFTEA_VS_MERCADO=True):
            return correr((), stl=1.0, blk=0.5, draftea=draftea, **kw)


class TestEdgeFinalEnElMotor(_MotorBase):
    def test_con_k_cero_el_modelo_no_genera_jugadas_de_casino(self):
        self.k(0.0)
        self.assertEqual([p for p in self.correr()["picks"] if p["fuente"] == "Oficial"], [])

    def test_sin_el_interruptor_el_edge_es_el_crudo(self):
        self.k(0.0)
        self.assertTrue([p for p in self.correr(edge_final=False)["picks"] if p["fuente"] == "Oficial"])

    def test_con_k_alto_las_jugadas_traen_p_final_y_edge_encogidos(self):
        self.k(0.8)
        picks = [p for p in self.correr()["picks"] if p["fuente"] == "Oficial"]
        self.assertTrue(picks)
        for p in picks:
            self.assertAlmostEqual(p["prob_final"], p["prob_justa"] + 0.8 * (p["prob_modelo"] - p["prob_justa"]))
            self.assertAlmostEqual(p["edge"], p["prob_final"] - p["prob_justa"])
            self.assertGreaterEqual(p["edge"], P.EDGE_MIN_FINAL - 1e-9)

    def test_la_salida_muestra_modelo_mercado_final_y_edge(self):
        self.k(0.8)
        texto = formato.a_texto(self.correr())
        self.assertRegex(texto, r"modelo \d+% \| mercado \d+% \| final \d+% \| cuota \d\.\d\d \| edge [+-]\d+\.\dpp")

    def test_sin_archivo_k_avisa(self):
        os.unlink(self.tmp.name)
        res = self.correr()
        self.assertTrue(any("calibracion_k.json" in a for a in res["avisos"]))


class TestDrafteaVsMercado(_MotorBase):
    def _draftea(self, precio, linea=19.5, mercado="player_points"):
        d = draftea_default()
        d["Home Scorer"] = {mercado: [{"linea": linea, "precio": precio}]}
        return d

    def test_destaca_cuando_draftea_paga_mas_que_el_justo_aunque_el_modelo_no_vea_edge(self):
        self.k(0.0)
        res = self.correr(draftea=self._draftea(2.10))          # casinos 50% → justo 2.00x; Draftea paga 2.10x
        filas = [f for f in res.get("draftea_valor", []) if f["jugador"] == "Home Scorer"]
        self.assertEqual(len(filas), 1)
        f = filas[0]
        self.assertAlmostEqual(f["p_mercado"], 0.5, places=2)
        self.assertAlmostEqual(f["pago_justo"], 1.0 / f["p_mercado"])
        self.assertAlmostEqual(f["ev_mercado"], f["p_mercado"] * 2.10 - 1.0)
        self.assertGreater(f["ev_mercado"], 0)
        self.assertAlmostEqual(f["p_final"], f["p_mercado"])      # k = 0: el modelo no mueve nada
        self.assertEqual([p for p in res["picks"] if p["fuente"] == "Draftea" and p["jugador"] == "Home Scorer"], [])
        texto = formato.a_texto(res)
        self.assertIn("⭐ DRAFTEA PAGA MÁS QUE EL MERCADO", texto)
        self.assertIn("Draftea paga 2.10x vs justo", texto)

    def test_no_destaca_si_paga_menos_que_el_justo(self):
        self.k(0.0)
        res = self.correr(draftea=self._draftea(1.80))
        self.assertFalse([f for f in res.get("draftea_valor", []) if f["jugador"] == "Home Scorer"])
        self.assertNotIn("⭐", formato.a_texto(res))

    def test_pagos_bajos_no_entran_aunque_superen_el_justo(self):
        self.k(0.0)
        res = self.correr(draftea=self._draftea(1.30, linea=9.5))   # casinos ~97% a 9.5+: justo ~1.03x, paga 1.30x
        self.assertFalse([f for f in res.get("draftea_valor", []) if f["jugador"] == "Home Scorer"])
        with mock.patch.object(P, "DRAFTEA_VALOR_PAGO_MIN", 1.0):
            res = self.correr(draftea=self._draftea(1.30, linea=9.5))
            self.assertTrue([f for f in res.get("draftea_valor", []) if f["jugador"] == "Home Scorer"])

    def test_sin_linea_de_casino_no_hay_comparacion(self):
        self.k(0.0)
        d = draftea_default()
        d["Home Star"] = {"player_points": [{"linea": 19.5, "precio": 2.50}]}    # Home Star no tiene línea de casino
        res = self.correr(draftea=d)
        self.assertFalse([f for f in res.get("draftea_valor", []) if f["jugador"] == "Home Star"])

    def test_apagado_no_hay_bloque(self):
        self.k(0.0)
        with sin_calibracion():
            res = correr((), stl=1.0, blk=0.5, draftea=self._draftea(2.10))
        self.assertNotIn("draftea_valor", res)


if __name__ == "__main__":
    unittest.main()