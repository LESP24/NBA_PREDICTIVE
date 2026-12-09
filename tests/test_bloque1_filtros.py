"""Bloque 1: edge excesivo, puntos OVER, k automático y una sola apuesta por jugador / equipo+dirección+mercado."""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402  (instala los stubs de nba_api)

import apuestas  # noqa: E402
import calibrar_k  # noqa: E402
import calibracion as C  # noqa: E402
import engine  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402


def _eval(direccion="OVER", p_modelo_over=0.60, p_justa_over=0.50, mercado="player_assists"):
    return C.evaluar_linea(mercado, direccion, 5.5, 5.6, 2.0, 30.0, p_modelo_over, p_justa_over)


class TestEdgeExcesivo(unittest.TestCase):
    def test_edge_crudo_en_20pp_o_mas_se_descarta(self):
        r = _eval("OVER", 0.70, 0.50)                      # 20pp exactos
        self.assertIn("edge_excesivo", r["codigos"])
        self.assertFalse(r["aprobado"])
        self.assertAlmostEqual(r["edge_crudo_pp"], 20.0, places=6)

    def test_edge_crudo_menor_no_se_descarta(self):
        self.assertNotIn("edge_excesivo", _eval("OVER", 0.65, 0.50)["codigos"])

    def test_se_mide_del_lado_jugado(self):
        # UNDER: modelo 0.25 de OVER = 0.75 de UNDER contra mercado 0.50 -> 25pp del lado UNDER
        r = _eval("UNDER", 0.25, 0.50)
        self.assertAlmostEqual(r["edge_crudo_pp"], 25.0, places=6)
        self.assertIn("edge_excesivo", r["codigos"])
        # un modelo que contradice al mercado en el otro lado no cuenta como edge a favor
        self.assertLess(_eval("UNDER", 0.80, 0.50)["edge_crudo_pp"], 0)

    def test_usa_la_probabilidad_cruda_no_la_mezclada(self):
        with mock.patch.object(C, "peso_modelo", return_value=0.0):      # k = 0: p_final = mercado
            r = _eval("OVER", 0.75, 0.50)
        self.assertAlmostEqual(r["p_final"], 0.50, places=6)
        self.assertIn("edge_excesivo", r["codigos"])      # igual se descarta: mira el modelo crudo

    def test_interruptor_apaga_el_filtro(self):
        with mock.patch.object(P, "FILTRO_EDGE_EXCESIVO", False):
            self.assertNotIn("edge_excesivo", _eval("OVER", 0.80, 0.50)["codigos"])

    def test_umbral_viene_de_parametros(self):
        with mock.patch.object(P, "EDGE_CRUDO_MAX_PP", 30.0):
            self.assertNotIn("edge_excesivo", _eval("OVER", 0.75, 0.50)["codigos"])


class TestPuntosOver(unittest.TestCase):
    def test_puntos_over_descartado_por_defecto(self):
        r = _eval("OVER", 0.58, 0.52, mercado="player_points")
        self.assertIn("puntos_over", r["codigos"])
        self.assertFalse(r["aprobado"])

    def test_puntos_under_no_se_toca(self):
        self.assertNotIn("puntos_over", _eval("UNDER", 0.42, 0.48, mercado="player_points")["codigos"])

    def test_interruptor(self):
        with mock.patch.object(P, "DESCARTAR_PUNTOS_OVER", False):
            self.assertNotIn("puntos_over", _eval("OVER", 0.58, 0.52, mercado="player_points")["codigos"])


def _pick(jugador, equipo="BOS", direccion="OVER", mercado="player_rebounds", p=0.60, fuente="Oficial", **kw):
    return {"jugador": jugador, "jugador_norm": jugador.lower(), "equipo": equipo, "direccion": direccion,
            "mercado": mercado, "mercado_nombre": mercado, "linea": 5.5, "fuente": fuente, "p_estres": p,
            "prob_final": p, **kw}


class TestUnaApuesta(unittest.TestCase):
    def test_un_pick_por_jugador_se_queda_el_de_mejor_estres(self):
        a = _pick("Ana", mercado="player_points", p=0.58)
        b = _pick("Ana", mercado="player_rebounds", p=0.66)
        c = _pick("Bea", equipo="MIA", p=0.60)
        principales, alternativas = apuestas.consolidar([a, b, c])
        self.assertEqual([p["jugador"] for p in principales], ["Ana", "Bea"])
        self.assertEqual(principales[0]["mercado"], "player_rebounds")
        self.assertEqual(len(alternativas), 1)
        self.assertEqual(alternativas[0]["motivo_alternativa"], "otra apuesta del mismo jugador")

    def test_mismo_equipo_direccion_y_mercado_es_una_apuesta(self):
        a, b, c = _pick("Ana", p=0.70), _pick("Bea", p=0.64), _pick("Cris", p=0.61)
        principales, alternativas = apuestas.consolidar([a, b, c])
        self.assertEqual([p["jugador"] for p in principales], ["Ana"])
        self.assertEqual({x["jugador"] for x in alternativas}, {"Bea", "Cris"})
        self.assertTrue(all("Ana" in x["reemplazada_por"] for x in alternativas))

    def test_distinta_direccion_o_mercado_o_equipo_no_se_agrupa(self):
        picks = [_pick("Ana"), _pick("Bea", direccion="UNDER"), _pick("Cris", mercado="player_assists"),
                 _pick("Dani", equipo="MIA")]
        principales, alternativas = apuestas.consolidar(picks)
        self.assertEqual(len(principales), 4)
        self.assertEqual(alternativas, [])

    def test_draftea_y_casino_son_apuestas_distintas(self):
        principales, _ = apuestas.consolidar([_pick("Ana", fuente="Oficial"), _pick("Ana", fuente="Draftea")])
        self.assertEqual(len(principales), 2)

    def test_usa_el_escenario_adverso(self):
        a = _pick("Ana", p=0.70, p_estres_adverso=0.56)
        b = _pick("Ana", mercado="player_assists", p=0.60, p_estres_adverso=0.62)
        principales, _ = apuestas.consolidar([a, b])
        self.assertEqual(principales[0]["mercado"], "player_assists")

    def test_interruptores(self):
        picks = [_pick("Ana"), _pick("Bea")]
        with mock.patch.multiple(P, UNA_APUESTA_POR_JUGADOR=False, UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False):
            principales, alternativas = apuestas.consolidar(picks)
        self.assertEqual((len(principales), alternativas), (2, []))
        with mock.patch.multiple(P, UNA_APUESTA_POR_JUGADOR=True, UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False):
            principales, _ = apuestas.consolidar([_pick("Ana", p=0.7), _pick("Ana", mercado="player_assists", p=0.6),
                                                  _pick("Bea")])
        self.assertEqual(len(principales), 2)

    def test_el_parlay_no_mezcla_props_del_mismo_equipo_direccion_y_mercado(self):
        picks = [_pick("Ana", p=0.70), _pick("Bea", p=0.69), _pick("Cris", equipo="MIA", p=0.68),
                 _pick("Dani", equipo="MIA", direccion="UNDER", p=0.67)]
        with mock.patch.object(P, "MAX_PIERNAS_POR_EQUIPO", 5):
            parlay = engine.armar_parlay(picks, orden="p_estres")
        grupos = [(p["equipo"], p["direccion"], p["mercado"]) for p in parlay["piernas"]]
        self.assertEqual(len(grupos), len(set(grupos)))
        self.assertNotIn("Bea", [p["jugador"] for p in parlay["piernas"]])


def _leer_json(ruta):
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def _db_con_lineas(ruta, n_picks_resueltos, lineas_por_mercado):
    """picks.db mínimo con líneas resueltas (modelo igual de bueno que el mercado) y picks resueltos."""
    os.environ["PICKS_DB"] = ruta
    pick_log.DB_PATH = ruta
    conn = pick_log._conectar()
    with conn:
        for m, n in lineas_por_mercado.items():
            for i in range(n):
                conn.execute("INSERT INTO lineas (fecha, away, home, equipo, jugador, jugador_id, mercado, linea, "
                             "prob_modelo_over, prob_justa_over, valor_real, version) "
                             "VALUES ('2026-11-01','AAA','BBB','AAA','J',1,?,10.5,?,?,?, 'x')",
                             (m, 0.5, 0.5, 12.0 if i % 2 else 8.0))
        for i in range(n_picks_resueltos):
            conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, linea, "
                         "resultado) VALUES ('2026-11-01','AAA','BBB','AAA','J','player_points','OVER','Oficial',"
                         "10.5,'WIN')")
    conn.close()


class TestKAutomatico(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "picks.db")
        self.json = os.path.join(self.dir.name, "calibracion_k.json")
        self._db_anterior = pick_log.DB_PATH
        self.addCleanup(lambda: setattr(pick_log, "DB_PATH", self._db_anterior))
        p = mock.patch.multiple(P, USAR_K_CALIBRADO=True, K_AUTO_REGENERAR=True, K_PICKS_NUEVOS_PARA_REGENERAR=100,
                                K_MIN_LINEAS_MERCADO=300, RESPALDAR_DB_ANTES_DE_MIGRAR=False)
        p.start()
        self.addCleanup(p.stop)

    def test_sin_archivo_lo_genera_y_luego_queda_vigente(self):
        _db_con_lineas(self.db, 10, {"player_points": 320, "player_steals": 60})
        estado, _ = calibrar_k.regenerar_si_corresponde(self.db, self.json)
        self.assertEqual(estado, "regenerado")
        datos = _leer_json(self.json)
        self.assertEqual(datos["n_picks_resueltos"], 10)
        self.assertEqual(calibrar_k.regenerar_si_corresponde(self.db, self.json)[0], "vigente")

    def test_regenera_con_100_picks_nuevos_y_no_antes(self):
        _db_con_lineas(self.db, 10, {"player_points": 320})
        calibrar_k.regenerar_si_corresponde(self.db, self.json)
        conn = sqlite3.connect(self.db)
        with conn:
            for _ in range(99):
                conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, "
                             "linea, resultado) VALUES ('2026-11-02','A','B','A','J','player_points','OVER','Oficial',1,'LOSS')")
        self.assertEqual(calibrar_k.regenerar_si_corresponde(self.db, self.json)[0], "vigente")
        with conn:
            conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, linea, "
                         "resultado) VALUES ('2026-11-02','A','B','A','J','player_points','OVER','Oficial',1,'WIN')")
        conn.close()
        self.assertEqual(calibrar_k.regenerar_si_corresponde(self.db, self.json)[0], "regenerado")
        self.assertEqual(_leer_json(self.json)["n_picks_resueltos"], 110)

    def test_las_descartadas_y_alternativas_no_cuentan_como_picks_resueltos(self):
        _db_con_lineas(self.db, 5, {"player_points": 320})
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, linea, "
                         "resultado, estado) VALUES ('2026-11-02','A','B','A','J','player_points','OVER','Oficial',1,'WIN','descartada_edge')")
        conn.close()
        calibrar_k.regenerar_si_corresponde(self.db, self.json)
        self.assertEqual(_leer_json(self.json)["n_picks_resueltos"], 5)

    def test_mercado_con_pocas_lineas_usa_el_k_global(self):
        _db_con_lineas(self.db, 1, {"player_points": 320, "player_steals": 160})
        calibrar_k.regenerar_si_corresponde(self.db, self.json)
        m = _leer_json(self.json)["mercados"]
        self.assertEqual(m["player_steals"]["usa"], "global")      # 160 < 300 líneas
        self.assertEqual(m["player_points"]["usa"], "mercado")

    def test_k_siempre_entre_0_y_1(self):
        with mock.patch.object(C, "_cargar_k", return_value={"global": {"k": 7.0}, "mercados": {"player_points": {"k": -3.0}}}):
            self.assertEqual(C.k_calibrado("player_points"), 0.0)
            self.assertEqual(C.k_calibrado("player_assists"), 1.0)

    def test_sin_muestra_no_escribe_nada(self):
        _db_con_lineas(self.db, 0, {})
        self.assertEqual(calibrar_k.regenerar_si_corresponde(self.db, self.json)[0], "sin_muestra")
        self.assertFalse(os.path.exists(self.json))

    def test_apagado_no_hace_nada(self):
        _db_con_lineas(self.db, 0, {"player_points": 320})
        with mock.patch.object(P, "K_AUTO_REGENERAR", False):
            self.assertEqual(calibrar_k.regenerar_si_corresponde(self.db, self.json)[0], "apagado")
        self.assertFalse(os.path.exists(self.json))

    def test_un_error_no_rompe_el_arranque(self):
        estado, _ = calibrar_k.regenerar_si_corresponde(os.path.join(self.dir.name, "no_existe", "x.db"), self.json)
        self.assertIn(estado, ("sin_muestra", "error"))

    def test_descripcion_dice_si_usa_archivo_o_pesos_manuales(self):
        with mock.patch.object(C, "_cargar_k", return_value=None):
            self.assertIn("MANUALES", C.descripcion_k())
        datos = {"generado": "2026-12-01T10:00:00", "n_lineas": 900, "global": {"k": 0.1, "n": 900},
                 "mercados": {"player_points": {"k": 0.1, "n": 320, "usa": "mercado"},
                              "player_steals": {"k": 0.1, "n": 60, "usa": "global"}}}
        with mock.patch.object(C, "_cargar_k", return_value=datos):
            d = C.descripcion_k()
        self.assertIn("ARCHIVO", d)
        self.assertIn("steals 0.10*", d)


if __name__ == "__main__":
    unittest.main()
