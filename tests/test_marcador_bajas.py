"""Ajuste del marcador, total y spread por bajas: módulo puro, motor, pantalla, registro y validación."""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import pandas as pd  # noqa: E402

import bajas_marcador as BM  # noqa: E402
import evaluar_partidos as EP  # noqa: E402
import formato  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
import team_metrics  # noqa: E402
from sin_calibracion import sin_red  # noqa: E402
from test_aviso_sin_ajuste_bajas import _analizar  # noqa: E402
from utils import normalizar_nombre  # noqa: E402

FECHA = "2025-12-01"


def _df(pts=20.0, ast=5.0, minutos=32.0, stl=1.0, blk=0.5, n=8, ultimo="2025-11-28"):
    fechas = pd.date_range(end=ultimo, periods=n, freq="2D")[::-1]
    return pd.DataFrame({"GAME_DATE": fechas, "MIN": [minutos] * n, "PTS": [pts] * n, "AST": [ast] * n,
                         "STL": [stl] * n, "BLK": [blk] * n, "FGA": [15.0] * n})


CFG = dict(BAJAS_MARC_REEMPLAZO=0.75, BAJAS_MARC_PESO_AST=0.0, BAJAS_MARC_TOPE_JUGADOR=7.0,
           BAJAS_MARC_TOPE_EQUIPO=10.0, BAJAS_MARC_BONO_RIVAL=1.0, BAJAS_MARC_TOPE_BONO_RIVAL=2.0,
           BAJAS_MARC_DIAS_MAX=14, BAJAS_MARC_DEF_STOCKS_MIN=2.0, BAJAS_MARC_MIN_ROTACION=20.0)


class TestModuloPuro(unittest.TestCase):
    def setUp(self):
        p = mock.patch.multiple(P, **CFG)
        p.start()
        self.addCleanup(p.stop)

    def test_out_pierde_la_parte_no_reemplazada(self):
        a = BM.ajuste_equipo([("A", "OUT", _df(pts=20.0), "G")], FECHA)
        self.assertAlmostEqual(a["perdida_propia"], 20.0 * 0.25)

    def test_questionable_cuenta_la_mitad(self):
        out = BM.ajuste_equipo([("A", "OUT", _df(), "G")], FECHA)["perdida_propia"]
        q = BM.ajuste_equipo([("A", "QUESTIONABLE", _df(), "G")], FECHA)["perdida_propia"]
        self.assertAlmostEqual(q, out * 0.5)
        with mock.patch.object(P, "BAJAS_MARC_PESO_ESTATUS", {"OUT": 1.0, "QUESTIONABLE": 0.25}):
            q2 = BM.ajuste_equipo([("A", "QUESTIONABLE", _df(), "G")], FECHA)["perdida_propia"]
        self.assertAlmostEqual(q2, out * 0.25)

    def test_estatus_sin_peso_no_cuenta(self):
        a = BM.ajuste_equipo([("A", "ACTIVE", _df(), "G"), ("B", "OTRO", _df(), "G")], FECHA)
        self.assertEqual(a["perdida_propia"], 0.0)
        self.assertEqual(a["detalle"], [])

    def test_factor_de_reemplazo_configurable(self):
        with mock.patch.object(P, "BAJAS_MARC_REEMPLAZO", 0.5):
            self.assertAlmostEqual(BM.ajuste_equipo([("A", "OUT", _df(pts=20.0), "G")], FECHA)["perdida_propia"],
                                   7.0)       # 20 * 0.5 = 10, topado por jugador a 7
        with mock.patch.object(P, "BAJAS_MARC_REEMPLAZO", 1.0):
            self.assertEqual(BM.ajuste_equipo([("A", "OUT", _df(), "G")], FECHA)["perdida_propia"], 0.0)

    def test_tope_por_jugador_y_por_equipo(self):
        estrella = _df(pts=40.0)                          # 40 * 0.25 = 10 > tope jugador 7
        self.assertEqual(BM.ajuste_equipo([("A", "OUT", estrella, "G")], FECHA)["perdida_propia"], 7.0)
        tres = [(n, "OUT", estrella, "G") for n in "ABC"]  # 21 sin tope de equipo
        a = BM.ajuste_equipo(tres, FECHA)
        self.assertEqual(a["perdida_propia"], 10.0)
        self.assertEqual(a["perdida_propia_sin_tope"], 21.0)

    def test_ausencia_larga_ya_esta_en_los_ratings(self):
        a = BM.ajuste_equipo([("A", "OUT", _df(ultimo="2025-10-01"), "G")], FECHA)
        self.assertEqual(a["perdida_propia"], 0.0)
        self.assertIn("ya está en los ratings", a["ignorados"][0]["motivo"])

    def test_sin_historial_se_avisa_y_no_resta(self):
        a = BM.ajuste_equipo([("A", "OUT", _df(n=2), "G"), ("B", "OUT", None, "G")], FECHA)
        self.assertEqual(a["perdida_propia"], 0.0)
        self.assertEqual(len(a["ignorados"]), 2)

    def test_bono_al_rival_por_defensor_o_pivote(self):
        self.assertEqual(BM.ajuste_equipo([("A", "OUT", _df(stl=1.0, blk=0.5), "G")], FECHA)["bono_rival"], 0.0)
        self.assertEqual(BM.ajuste_equipo([("A", "OUT", _df(stl=1.0, blk=1.5), "G")], FECHA)["bono_rival"], 1.0)
        self.assertEqual(BM.ajuste_equipo([("A", "OUT", _df(), "C")], FECHA)["bono_rival"], 1.0)     # pívot
        self.assertEqual(BM.ajuste_equipo([("A", "OUT", _df(minutos=10.0), "C")], FECHA)["bono_rival"], 0.0)
        tres = [(n, "OUT", _df(), "C") for n in "ABC"]
        self.assertEqual(BM.ajuste_equipo(tres, FECHA)["bono_rival"], 2.0)                          # tope
        q = BM.ajuste_equipo([("A", "QUESTIONABLE", _df(), "C")], FECHA)["bono_rival"]
        self.assertEqual(q, 0.5)

    def test_asistencias_suman_si_se_configura(self):
        base = BM.ajuste_equipo([("A", "OUT", _df(pts=10.0, ast=8.0), "G")], FECHA)["perdida_propia"]
        with mock.patch.object(P, "BAJAS_MARC_PESO_AST", 1.0):
            con = BM.ajuste_equipo([("A", "OUT", _df(pts=10.0, ast=8.0), "G")], FECHA)["perdida_propia"]
        self.assertAlmostEqual(con - base, 8.0 * 0.25)

    def test_detalle_ordenado_por_impacto(self):
        a = BM.ajuste_equipo([("Chico", "OUT", _df(pts=8.0), "G"), ("Grande", "OUT", _df(pts=28.0), "G")], FECHA)
        self.assertEqual([d["jugador"] for d in a["detalle"]], ["Grande", "Chico"])


class TestReajuste(unittest.TestCase):
    def _base(self):
        return team_metrics.proyectar_marcador(100.0, 100.0, 115.0, 115.0, 115.0, 115.0,
                                               linea_total_vegas=230.0, spread_vegas=-3.0)

    def test_signos(self):
        b = self._base()
        r = team_metrics.reajustar_proyeccion(b, perdida_local=4.0, perdida_visitante=1.0,
                                              bono_local=0.5, bono_visitante=1.0)
        self.assertAlmostEqual(r["pts_local"], b["pts_local"] - 4.0 + 0.5, places=1)
        self.assertAlmostEqual(r["pts_visitante"], b["pts_visitante"] - 1.0 + 1.0, places=1)
        self.assertAlmostEqual(r["total"], b["total"] - 4.0 + 0.5 - 1.0 + 1.0, places=1)
        self.assertAlmostEqual(r["margen_local"], b["margen_local"] + (-4.0 + 0.5) - (-1.0 + 1.0), places=1)
        self.assertEqual(r["sin_ajuste"]["pts_local"], b["pts_local"])
        self.assertEqual(r["sin_ajuste"]["total"], b["total"])

    def test_sin_bajas_no_cambia_nada(self):
        b = self._base()
        r = team_metrics.reajustar_proyeccion(b)
        for k in ("pts_local", "pts_visitante", "total", "margen_local", "valor_total", "valor_spread"):
            self.assertEqual(r[k], b[k])

    def test_recalcula_las_etiquetas_de_valor(self):
        b = self._base()
        self.assertIsNone(b["valor_spread"])
        r = team_metrics.reajustar_proyeccion(b, perdida_local=8.0)       # el local cae 8: vale el visitante
        self.assertEqual(r["valor_spread"], "VISITANTE")


class TestMotor(unittest.TestCase):
    def setUp(self):
        p = mock.patch.multiple(P, USAR_LESIONES_EQUIPO=False, **CFG)
        p.start()
        self.addCleanup(p.stop)

    def _res(self, encendido, reporte):
        with mock.patch.object(P, "MARCADOR_CON_BAJAS", encendido):
            return _analizar(reporte)

    def test_con_baja_el_marcador_se_ajusta_y_guarda_el_original(self):
        sin = self._res(False, {normalizar_nombre("Home Star"): "OUT"})["proyeccion"]
        con = self._res(True, {normalizar_nombre("Home Star"): "OUT"})["proyeccion"]
        self.assertNotIn("sin_ajuste", sin)
        self.assertEqual(con["sin_ajuste"]["pts_local"], sin["pts_local"])
        self.assertEqual(con["sin_ajuste"]["total"], sin["total"])
        # Home Star está en el roster del equipo 1 (visitante GSW)
        self.assertLess(con["pts_visitante"], sin["pts_visitante"])
        self.assertLess(con["total"], sin["total"])
        self.assertEqual(con["ajuste_bajas"]["GSW"]["detalle"][0]["jugador"], "Home Star")

    def test_sin_bajas_queda_igual(self):
        sin = self._res(False, {})["proyeccion"]
        con = self._res(True, {})["proyeccion"]
        for k in ("pts_local", "pts_visitante", "total", "margen_local"):
            self.assertEqual(con[k], sin[k])

    def test_los_props_no_cambian(self):
        a = self._res(False, {normalizar_nombre("Home Star"): "OUT"})
        b = self._res(True, {normalizar_nombre("Home Star"): "OUT"})
        clave = lambda r: [(p["jugador"], p["mercado"], p["direccion"], p["proyeccion"], p["ev"]) for p in r["picks"]]
        self.assertEqual(clave(a), clave(b))
        self.assertEqual([(l["jugador"], l["mercado"], l["proyeccion"]) for l in a.get("lineas", [])],
                         [(l["jugador"], l["mercado"], l["proyeccion"]) for l in b.get("lineas", [])])

    def test_no_se_cuenta_dos_veces_con_el_ajuste_viejo(self):
        with mock.patch.object(P, "USAR_LESIONES_EQUIPO", True):
            r = self._res(True, {normalizar_nombre("Home Star"): "OUT"})
        self.assertNotIn("sin_ajuste", r["proyeccion"])

    def test_pantalla_muestra_sin_y_con(self):
        r = self._res(True, {normalizar_nombre("Home Star"): "OUT"})
        texto = formato.a_texto(r)
        self.assertIn("Sin ajuste por bajas:", texto)
        self.assertIn("Marcador CON BAJAS:", texto)
        self.assertIn("Home Star OUT -", texto)
        self.assertNotIn("SIN ajuste por bajas (", texto)      # el aviso viejo ya no aplica

    def test_apagado_la_pantalla_es_la_de_siempre(self):
        texto = formato.a_texto(self._res(False, {normalizar_nombre("Home Star"): "OUT"}))
        self.assertNotIn("CON BAJAS", texto)
        self.assertIn("SIN ajuste por bajas", texto)


class TestRegistro(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        p = mock.patch.object(pick_log, "DB_PATH", self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

    def _res(self, con_ajuste=True):
        base = {"pts_local": 112.0, "pts_visitante": 108.0, "margen_local": 4.0, "total": 220.0,
                "linea_total": 222.0, "spread_local": -3.5, "valor_total": None, "valor_spread": None}
        proy = dict(base)
        if con_ajuste:
            proy.update({"pts_local": 110.0, "pts_visitante": 108.5, "margen_local": 1.5, "total": 218.5,
                         "sin_ajuste": dict(base),
                         "ajuste_bajas": {"LAL": {"perdida_propia": 2.0, "bono_rival": 0.0},
                                          "GSW": {"perdida_propia": 0.5, "bono_rival": 1.0}}})
        return {"fecha": "2026-11-27", "away": "GSW", "home": "LAL", "proyeccion": proy,
                "n_bajas": {"LAL": 2, "GSW": 1}}

    def _fila(self):
        conn = sqlite3.connect(self.tmp.name)
        conn.row_factory = sqlite3.Row
        f = dict(conn.execute("SELECT * FROM partidos").fetchone())
        conn.close()
        return f

    def test_guarda_final_y_base(self):
        pick_log.registrar_partido(self._res())
        f = self._fila()
        self.assertEqual((f["total"], f["total_base"]), (218.5, 220.0))
        self.assertEqual((f["margen_local"], f["margen_base"]), (1.5, 4.0))
        self.assertEqual((f["pts_local_base"], f["pts_visitante_base"]), (112.0, 108.0))
        self.assertEqual((f["baja_pts_local"], f["baja_pts_visitante"]), (2.0, 0.5))
        self.assertEqual((f["bono_local"], f["bono_visitante"]), (1.0, 0.0))     # el local gana por el defensor del GSW
        self.assertEqual(f["ajuste_marcador"], 1)

    def test_sin_ajuste_queda_marcado(self):
        pick_log.registrar_partido(self._res(con_ajuste=False))
        f = self._fila()
        self.assertEqual(f["ajuste_marcador"], 0)
        self.assertEqual(f["total_base"], f["total"])
        self.assertIsNone(f["baja_pts_local"])

    def test_migra_una_base_anterior(self):
        conn = sqlite3.connect(self.tmp.name)
        conn.execute("""CREATE TABLE partidos (id INTEGER PRIMARY KEY AUTOINCREMENT, creado TEXT, fecha TEXT NOT NULL,
            away TEXT NOT NULL, home TEXT NOT NULL, pts_local REAL, pts_visitante REAL, margen_local REAL, total REAL,
            linea_total REAL, spread_local REAL, valor_total TEXT, valor_spread TEXT, bajas_local INTEGER,
            bajas_visitante INTEGER, ajuste_lesiones INTEGER, pts_local_real REAL, pts_visitante_real REAL,
            UNIQUE (fecha, away, home))""")
        conn.execute("INSERT INTO partidos (fecha, away, home, total) VALUES ('2026-11-20','A','B',210)")
        conn.commit()
        conn.close()
        pick_log.registrar_partido(self._res())
        conn = sqlite3.connect(self.tmp.name)
        n = conn.execute("SELECT COUNT(*) FROM partidos").fetchone()[0]
        cols = {r[1] for r in conn.execute("PRAGMA table_info(partidos)")}
        conn.close()
        self.assertEqual(n, 2)                                   # conserva el partido viejo
        self.assertTrue(set(pick_log.CAMPOS_PARTIDO_AJUSTE) <= cols)


def _fila(total_base, margen_base, total, margen, real_l, real_v, bajas=(0, 0), ajuste=1):
    return {"ajuste_marcador": ajuste, "total_base": total_base, "margen_base": margen_base, "total": total,
            "margen_local": margen, "pts_local_real": real_l, "pts_visitante_real": real_v,
            "bajas_local": bajas[0], "bajas_visitante": bajas[1], "baja_pts_local": 1.0, "baja_pts_visitante": 1.0}


class TestEvaluarAjuste(unittest.TestCase):
    def test_errores_y_grupos(self):
        filas = [
            _fila(230.0, 6.0, 226.0, 3.0, 110, 108, bajas=(0, 1)),   # real total 218, margen 2
            _fila(220.0, -2.0, 216.0, -4.0, 100, 104, bajas=(3, 2)),  # real total 204, margen -4
        ]
        a = EP.evaluar_ajuste(filas)
        self.assertEqual(a["n"], 2)
        g = a["grupos"]["0-1 bajas"]
        self.assertEqual(g["n"], 1)
        self.assertAlmostEqual(g["sin"]["mae_total"], 12.0)
        self.assertAlmostEqual(g["con"]["mae_total"], 8.0)
        self.assertAlmostEqual(g["sin"]["mae_margen"], 4.0)
        self.assertAlmostEqual(g["con"]["mae_margen"], 1.0)
        self.assertAlmostEqual(g["con"]["sesgo_total"], 8.0)
        self.assertEqual(a["grupos"]["4+ bajas"]["n"], 1)
        self.assertEqual(a["grupos"]["2-3 bajas"]["n"], 0)
        self.assertEqual(a["grupos"]["Todos"]["n"], 2)
        self.assertEqual(a["grupos"]["Todos"]["con"]["ganador"], 1.0)

    def test_ganador_sin_y_con(self):
        # el ajuste voltea el favorito: sin ajuste gana el local (+2), con ajuste el visitante (-1); real: visitante
        a = EP.evaluar_ajuste([_fila(220.0, 2.0, 219.0, -1.0, 100, 105)])
        d = a["grupos"]["Todos"]
        self.assertEqual(d["sin"]["ganador"], 0.0)
        self.assertEqual(d["con"]["ganador"], 1.0)

    def test_partidos_sin_ajuste_no_cuentan(self):
        self.assertEqual(EP.evaluar_ajuste([_fila(220.0, 2.0, 220.0, 2.0, 100, 105, ajuste=0)])["n"], 0)
        self.assertEqual(EP.evaluar_ajuste([{**_fila(220.0, 2.0, 219.0, 1.0, 100, 105), "total_base": None}])["n"], 0)

    def test_menos_de_30_avisa_que_no_se_concluya(self):
        a = EP.evaluar_ajuste([_fila(220.0, 2.0, 219.0, 1.0, 100, 105)] * 5)
        self.assertIn("NO concluyas nada", EP.texto_ajuste(a))
        a = EP.evaluar_ajuste([_fila(220.0, 2.0, 219.0, 1.0, 100, 105)] * 31)
        self.assertNotIn("NO concluyas nada", EP.texto_ajuste(a))

    def test_sin_datos_explica_que_hacer(self):
        self.assertIn("pick_log.py resultados", EP.texto_ajuste(EP.evaluar_ajuste([])))


if __name__ == "__main__":
    unittest.main()