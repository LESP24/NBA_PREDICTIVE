"""Punto 4: efecto de las bajas por jugador, en modo sombra (efecto_bajas.py + columnas de `lineas`)."""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import efecto_bajas as EB  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)
import engine  # noqa: E402
from sin_calibracion import sin_calibracion, sin_red  # noqa: E402
from test_solo_over import (CTX, FECHA, IDS, JUEGO, METRICAS, ROSTERS, _casino, hacer_df)  # noqa: E402
from utils import normalizar_nombre  # noqa: E402

INICIO = pd.Timestamp("2025-09-01")
BASE = pd.Timestamp("2026-01-09")


def _df(valores, minutos=30.0, col="PTS", dias=None, comp_juega=None):
    """Game log sintético: valores[i] es la estadística del partido i (i = 0 el más reciente)."""
    dias = dias or [2 * i for i in range(len(valores))]
    return pd.DataFrame({"GAME_DATE": [BASE - pd.Timedelta(days=d) for d in dias],
                         "MIN": [minutos] * len(valores), col: [float(v) for v in valores]})


def _par(n_con, n_sin, con=20.0, sin=26.0, min_comp=30.0):
    """Jugador y compañero: el compañero juega los primeros n_con partidos y falta en los n_sin últimos."""
    jug = _df([con] * n_con + [sin] * n_sin)
    comp = _df([10.0] * n_con, minutos=min_comp)
    return jug, comp


class TestEfectoCompanero(unittest.TestCase):
    def test_efecto_y_encogimiento(self):
        jug, comp = _par(12, 8)
        e = EB.efecto_companero(jug, comp, ["PTS"], INICIO)
        self.assertEqual((e["n_con"], e["n_sin"]), (12, 8))
        self.assertAlmostEqual(e["tasa_con"], 20 / 30)
        self.assertAlmostEqual(e["tasa_sin"], 26 / 30)
        self.assertAlmostEqual(e["delta"], 0.2)
        self.assertAlmostEqual(e["delta_enc"], 0.2 * 8 / (8 + P.BAJAS_ENCOGIMIENTO))

    def test_pocos_partidos_sin_encogen_mas(self):
        e3 = EB.efecto_companero(*_par(12, 3), ["PTS"], INICIO)
        e12 = EB.efecto_companero(*_par(12, 12), ["PTS"], INICIO)
        self.assertLess(e3["delta_enc"], e12["delta_enc"])
        self.assertAlmostEqual(e3["delta_enc"] / e3["delta"], 3 / (3 + P.BAJAS_ENCOGIMIENTO))

    def test_sin_muestra_suficiente(self):
        self.assertIsNone(EB.efecto_companero(*_par(12, P.BAJAS_MIN_SIN - 1), ["PTS"], INICIO))
        self.assertIsNone(EB.efecto_companero(*_par(P.BAJAS_MIN_CON - 1, 8), ["PTS"], INICIO))
        self.assertIsNone(EB.efecto_companero(_df([20.0] * 10), _df([5.0] * 10), ["PTS"], INICIO))  # nunca falta

    def test_companero_con_pocos_minutos_no_cuenta_ni_con_ni_sin(self):
        jug, comp = _par(12, 8)
        comp.loc[comp.index[:4], "MIN"] = 3.0          # 4 partidos de 3 min: ni "con" ni "sin"
        e = EB.efecto_companero(jug, comp, ["PTS"], INICIO)
        self.assertEqual((e["n_con"], e["n_sin"]), (8, 8))

    def test_ignora_la_temporada_anterior(self):
        jug, comp = _par(12, 8)
        viejos = _df([40.0] * 6, dias=[300 + i for i in range(6)])     # antes del inicio de temporada
        e = EB.efecto_companero(pd.concat([jug, viejos], ignore_index=True), comp, ["PTS"], INICIO)
        self.assertEqual(e["n_sin"], 8)

    def test_combinados_suman_columnas(self):
        jug, comp = _par(12, 8)
        jug["REB"] = 5.0
        e = EB.efecto_companero(jug, comp, ["PTS", "REB"], INICIO)
        self.assertAlmostEqual(e["tasa_con"], 25 / 30)

    def test_companero_sin_game_log(self):
        jug, _ = _par(12, 8)
        self.assertIsNone(EB.efecto_companero(jug, pd.DataFrame(), ["PTS"], INICIO))   # nunca "con": sin base


class TestExtraPorBajas(unittest.TestCase):
    def test_multiplica_por_minutos_y_suma_companeros(self):
        jug, comp = _par(12, 8)
        uno = EB.extra_por_bajas(jug, [comp], ["PTS"], 30.0, 22.0, INICIO)
        dos = EB.extra_por_bajas(jug, [comp, comp], ["PTS"], 30.0, 22.0, INICIO)
        self.assertAlmostEqual(uno[0], 0.1 * 30.0)
        self.assertEqual(uno[1], 8)
        self.assertAlmostEqual(dos[0], 0.2 * 30.0 if 0.2 * 30.0 <= 0.3 * 22.0 else 0.3 * 22.0)

    def test_tope_relativo(self):
        jug, comp = _par(12, 12, con=10.0, sin=40.0)
        extra, _ = EB.extra_por_bajas(jug, [comp], ["PTS"], 30.0, 20.0, INICIO)
        self.assertAlmostEqual(extra, P.BAJAS_EFECTO_MAX_REL * 20.0)

    def test_efecto_negativo(self):
        jug, comp = _par(12, 12, con=26.0, sin=20.0)
        extra, _ = EB.extra_por_bajas(jug, [comp], ["PTS"], 30.0, 22.0, INICIO)
        self.assertLess(extra, 0)

    def test_ninguno_con_muestra(self):
        jug, _ = _par(12, 8)
        self.assertIsNone(EB.extra_por_bajas(jug, [], ["PTS"], 30.0, 22.0, INICIO))
        self.assertIsNone(EB.extra_por_bajas(jug, [pd.DataFrame()], ["PTS"], 30.0, 22.0, INICIO))


def _correr(sombra, reporte=None):
    """Home Big (103) está OUT y solo jugó los partidos pares; Home Scorer (102) anota más cuando él falta."""
    reporte = {normalizar_nombre("Home Big"): "OUT"} if reporte is None else reporte
    lineas = {"Home Scorer": {"mercados": {"player_points": _casino(19.5), "player_steals": _casino(1.5)}}}
    scorer = hacer_df(pts=20.0)
    scorer["PTS"] = [20.0 if i % 2 == 0 else 26.0 for i in range(len(scorer))]
    grande = hacer_df().iloc[::2].reset_index(drop=True)                 # juega 1 de cada 2 partidos de Scorer
    dfs = {101: hacer_df(), 102: scorer, 103: grande, 201: hacer_df(), 202: hacer_df()}
    with mock.patch.object(P, "EFECTO_BAJAS_SOMBRA", sombra), \
         sin_red(), mock.patch.object(engine, "obtener_lineas_partido", return_value=(lineas, {})), \
         mock.patch.object(engine, "contexto_liga", return_value=CTX), \
         mock.patch.object(engine, "evaluar_defensa_equipo", side_effect=lambda i, a, s: METRICAS[i]), \
         mock.patch.object(engine, "evaluar_debilidad_defensiva",
                           return_value=("PERIMETRO DEBIL", {"2p_pct": 55.0, "3p_pct": 38.0})), \
         mock.patch.object(engine, "get_team_roster", side_effect=lambda i, season=None: ROSTERS[i]), \
         mock.patch.object(engine, "get_player_id", side_effect=lambda n: IDS.get(normalizar_nombre(n))), \
         mock.patch.object(engine, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]), \
         mock.patch.object(engine, "cargar_limites", return_value={}), \
         mock.patch.object(engine, "cargar_partidos", return_value={}), \
         mock.patch.object(engine, "cargar_reporte", return_value=(reporte, "2026-01-09 20:00")), \
         mock.patch.object(engine, "cargar_draftea", return_value={}):
        return engine.analizar_partido(JUEGO, FECHA, "2025-26")


@sin_calibracion()
class TestEfectoEnElMotor(unittest.TestCase):
    @staticmethod
    def _linea(res, mercado):
        return next(l for l in res["lineas"] if l["jugador"] == "Home Scorer" and l["mercado"] == mercado)

    def test_se_guarda_en_la_linea_de_puntos(self):
        res = _correr(True)
        l = self._linea(res, "player_points")
        self.assertGreater(l["bajas_extra"], 0)
        self.assertLessEqual(l["bajas_extra"], P.BAJAS_EFECTO_MAX_REL * l["proyeccion"] + 1e-9)
        self.assertEqual(l["bajas_n_sin"], 20)

    def test_mercado_fuera_de_la_lista_queda_vacio(self):
        l = self._linea(_correr(True), "player_steals")
        self.assertIsNone(l["bajas_extra"])
        self.assertIsNone(l["bajas_n_sin"])

    def test_sin_bajas_no_hay_valor(self):
        l = self._linea(_correr(True, reporte={}), "player_points")
        self.assertIsNone(l["bajas_extra"])

    def test_no_cambia_proyecciones_ni_picks(self):
        con, sin = _correr(True), _correr(False)
        quitar = lambda l: {k: v for k, v in l.items() if k not in pick_log.CAMPOS_BAJAS}
        self.assertEqual([quitar(l) for l in con["lineas"]], [quitar(l) for l in sin["lineas"]])
        self.assertEqual(con["picks"], sin["picks"])

    def test_interruptor_apagado_no_agrega_campos(self):
        for l in _correr(False)["lineas"]:
            self.assertNotIn("bajas_extra", l)
            self.assertNotIn("bajas_n_sin", l)


@sin_red()
class TestRegistroEnLaBase(unittest.TestCase):
    def setUp(self):
        fd, self.tmp = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.orig = pick_log.DB_PATH
        pick_log.DB_PATH = self.tmp
        self.addCleanup(lambda: (setattr(pick_log, "DB_PATH", self.orig),
                                 os.path.exists(self.tmp) and os.unlink(self.tmp)))

    def _filas(self):
        conn = sqlite3.connect(self.tmp)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM lineas")]
        finally:
            conn.close()

    def test_registra_las_columnas(self):
        res = _correr(True)
        with sin_calibracion():
            self.assertGreater(pick_log.registrar_lineas(res), 0)
        f = next(r for r in self._filas() if r["jugador"] == "Home Scorer" and r["mercado"] == "player_points")
        self.assertGreater(f["bajas_extra"], 0)
        self.assertEqual(f["bajas_n_sin"], 20)

    def test_interruptor_apagado_guarda_null(self):
        pick_log.registrar_lineas(_correr(False))
        self.assertTrue(all(r["bajas_extra"] is None and r["bajas_n_sin"] is None for r in self._filas()))

    def test_migra_una_base_vieja_sin_perder_filas(self):
        conn = sqlite3.connect(self.tmp)
        conn.execute(pick_log.SCHEMA)
        conn.execute(pick_log.SCHEMA_LINEAS)
        conn.execute("INSERT INTO lineas (fecha, jugador, mercado, linea, proyeccion) "
                     "VALUES ('2026-11-20', 'Viejo', 'player_points', 20.5, 19.0)")
        conn.commit()
        conn.close()
        pick_log._conectar().close()
        filas = self._filas()
        self.assertEqual(len(filas), 1)
        self.assertEqual((filas[0]["jugador"], filas[0]["proyeccion"]), ("Viejo", 19.0))
        self.assertIn("bajas_extra", filas[0])
        self.assertIn("bajas_n_sin", filas[0])
        self.assertIsNone(filas[0]["bajas_extra"])


if __name__ == "__main__":
    unittest.main()