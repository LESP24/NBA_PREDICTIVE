"""Punto 6: perfil por equipo en pantalla (puestos 1-30) y factores del modelo en modo sombra."""
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import defensa_posicion as DP  # noqa: E402
import formato  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
import team_metrics as TMX  # noqa: E402
import test_modelo as TM  # noqa: E402,F401  (instala los stubs de nba_api)
import engine  # noqa: E402
from sin_calibracion import sin_calibracion  # noqa: E402
from test_solo_over import (CTX, FECHA, IDS, JUEGO, METRICAS, ROSTERS, _casino, hacer_df)  # noqa: E402
from utils import normalizar_nombre  # noqa: E402


def _tablas(n=30):
    ids = list(range(1, n + 1))
    av = pd.DataFrame({"TEAM_ID": ids, "GP": [20] * n,
                       "DEF_RATING": [100.0 + i for i in ids],      # equipo 1 = mejor defensa
                       "OFF_RATING": [130.0 - i for i in ids],      # equipo 1 = mejor ataque
                       "PACE": [95.0 + i * 0.1 for i in ids]})      # equipo n = más rápido
    op = pd.DataFrame({"TEAM_ID": ids, "GP": [20] * n,
                       "OPP_FGM": [40.0 + i for i in ids], "OPP_FGA": [90.0] * n,
                       "OPP_FG3M": [10.0 + i * 0.1 for i in ids], "OPP_FG3A": [30.0] * n,
                       "OPP_REB": [40.0 + i * 0.1 for i in ids]})
    return av, op


class TestPerfilEquipo(unittest.TestCase):
    def setUp(self):
        av, op = _tablas()
        for nombre, df in (("_tabla_avanzada", av), ("_tabla_oponente", op)):
            p = mock.patch.object(TMX, nombre, return_value=df)
            p.start()
            self.addCleanup(p.stop)

    def test_puestos(self):
        p1, p30 = TMX.perfil_equipo(1, "2026-27"), TMX.perfil_equipo(30, "2026-27")
        self.assertEqual(p1["n_equipos"], 30)
        self.assertEqual(p1["defensa"][0], 1)                 # menor DEF_RATING = mejor defensa
        self.assertEqual(p30["defensa"][0], 30)
        self.assertEqual(p1["ataque"][0], 1)                  # mayor OFF_RATING = mejor ataque
        self.assertEqual(p30["ritmo"][0], 1)                  # mayor PACE = más rápido
        self.assertEqual(p30["triples_permitidos"][0], 1)     # 1 = el que MÁS permite
        self.assertEqual(p1["rebotes_permitidos"][0], 30)
        self.assertEqual(p30["dos_permitido"][0], 1)

    def test_columna_que_falta_se_omite(self):
        av, op = _tablas()
        with mock.patch.object(TMX, "_tabla_oponente", return_value=op.drop(columns=["OPP_REB"])):
            p = TMX.perfil_equipo(5, "2026-27")
        self.assertNotIn("rebotes_permitidos", p)
        self.assertIn("triples_permitidos", p)

    def test_equipo_inexistente(self):
        p = TMX.perfil_equipo(999, "2026-27")
        self.assertIsNone(p)

    def test_sin_tablas(self):
        with mock.patch.object(TMX, "_con_respaldo", side_effect=RuntimeError("sin red")):
            self.assertIsNone(TMX.perfil_equipo(1, "2026-27"))


class TestResumenPosiciones(unittest.TestCase):
    @staticmethod
    def _datos(minutos=3000.0):
        def pos(pts, reb, ast):
            return {"MIN": minutos, "PTS": pts, "REB": reb, "AST": ast}
        liga = {"G": pos(1000, 300, 400), "F": pos(1000, 400, 200), "C": pos(1000, 600, 100)}
        rival = {"G": pos(1100, 330, 440), "F": pos(900, 360, 180), "C": pos(1000, 600, 100)}
        return {"rival": rival, "liga": liga}

    def test_porcentajes(self):
        r = DP.resumen_posiciones(self._datos())
        self.assertAlmostEqual(r["G"], 10.0, places=1)
        self.assertAlmostEqual(r["F"], -10.0, places=1)
        self.assertAlmostEqual(r["C"], 0.0, places=1)

    def test_muestra_chica_no_aparece(self):
        self.assertEqual(DP.resumen_posiciones(self._datos(minutos=P.DPOS_MIN_MINUTOS - 1)), {})


class TestFormatoPerfil(unittest.TestCase):
    def test_marcas_y_posiciones(self):
        perfil = {"n_equipos": 30, "defensa": (2, 105.0), "ataque": (15, 112.0), "ritmo": (28, 96.0),
                  "triples_permitidos": (27, 11.0), "rebotes_permitidos": (3, 45.0),
                  "dvp_pos": {"G": 7.0, "F": -6.0, "C": 1.0}}
        texto = "\n".join(formato._lineas_perfil({"perfil_equipos": {"MIN": perfil}}))
        self.assertIn("🧬 PERFIL DE EQUIPOS", texto)
        self.assertIn("defensa #2 ✅", texto)                 # puesto alto en defensa: fortaleza
        self.assertIn("ataque #15 |", texto)                  # a medio camino: sin marca
        self.assertIn("ritmo #28 |", texto)                   # el ritmo no se juzga
        self.assertIn("triples permitidos #27 ✅", texto)      # permite pocos: fortaleza
        self.assertIn("rebotes permitidos #3 ⚠️", texto)       # permite muchos: debilidad
        self.assertIn("G +7% ⚠️, F -6% ✅, C +1%", texto)

    def test_sin_perfil_no_agrega_nada(self):
        self.assertEqual(formato._lineas_perfil({}), [])
        self.assertEqual(formato._lineas_perfil({"perfil_equipos": {}}), [])


def _datos_dvp(factor):
    def pos(pts):
        return {"MIN": 4000.0, "PTS": pts, "REB": 400.0, "AST": 300.0}
    return {"rival": {"G": pos(1000 * factor), "F": pos(1000), "C": pos(1000)},
            "liga": {"G": pos(1000), "F": pos(1000), "C": pos(1000)}}


def _correr(mercados=None, **interruptores):
    mercados = mercados or {"player_points": _casino(19.5), "player_rebounds": _casino(7.5)}
    lineas = {"Home Scorer": {"mercados": mercados}}
    dfs = {101: hacer_df(), 102: hacer_df(pts=22.0), 103: hacer_df(), 201: hacer_df(), 202: hacer_df()}
    roster_pos = {eq: [dict(j, posicion="G") for j in js] for eq, js in ROSTERS.items()}
    tablas = _tablas()
    with mock.patch.multiple(P, **interruptores), \
         mock.patch.object(engine, "obtener_lineas_partido", return_value=(lineas, {})), \
         mock.patch.object(engine, "contexto_liga", return_value=CTX), \
         mock.patch.object(engine, "evaluar_defensa_equipo", side_effect=lambda i, a, s: METRICAS[i]), \
         mock.patch.object(engine, "evaluar_debilidad_defensiva",
                           return_value=("PERIMETRO DEBIL", {"2p_pct": 55.0, "3p_pct": 38.0})), \
         mock.patch.object(engine, "perfil_equipo", side_effect=lambda tid, s: TMX.perfil_equipo(tid, s)), \
         mock.patch.object(TMX, "_tabla_avanzada", return_value=tablas[0]), \
         mock.patch.object(TMX, "_tabla_oponente", return_value=tablas[1]), \
         mock.patch.object(engine, "get_defensa_posicion", return_value=_datos_dvp(1.15)), \
         mock.patch.object(engine, "get_team_roster", side_effect=lambda i, season=None: roster_pos[i]), \
         mock.patch.object(engine, "get_player_id", side_effect=lambda n: IDS.get(normalizar_nombre(n))), \
         mock.patch.object(engine, "get_gamelog_extendido", side_effect=lambda pid, f, s: dfs[pid]), \
         mock.patch.object(engine, "cargar_limites", return_value={}), \
         mock.patch.object(engine, "cargar_partidos", return_value={}), \
         mock.patch.object(engine, "cargar_reporte", return_value=({}, "2026-01-09 20:00")), \
         mock.patch.object(engine, "cargar_draftea", return_value={}):
        return engine.analizar_partido(JUEGO, FECHA, "2025-26")


OFF = dict(PERFIL_EQUIPOS_EN_PANTALLA=False, FACTORES_SOMBRA=False, DVP_SOMBRA=False,
           EFECTO_BAJAS_SOMBRA=False, USAR_DEFENSA_POSICION=False)


@sin_calibracion()
class TestMotorPerfilYFactores(unittest.TestCase):
    @staticmethod
    def _linea(res, mercado):
        return next(l for l in res["lineas"] if l["jugador"] == "Home Scorer" and l["mercado"] == mercado)

    def test_perfil_en_pantalla(self):
        res = _correr(**{**OFF, "PERFIL_EQUIPOS_EN_PANTALLA": True, "DVP_SOMBRA": True})
        self.assertEqual(set(res["perfil_equipos"]), {"GSW", "LAL"})
        for alias, perfil in res["perfil_equipos"].items():
            self.assertIn("defensa", perfil)
            self.assertIn("dvp_pos", perfil)
            self.assertEqual(set(perfil["dvp_pos"]), {"G", "F", "C"})
        self.assertIn("🧬 PERFIL DE EQUIPOS", formato.a_texto(res))

    def test_apagado_no_hay_perfil(self):
        res = _correr(**OFF)
        self.assertNotIn("perfil_equipos", res)
        self.assertNotIn("🧬 PERFIL DE EQUIPOS", formato.a_texto(res))

    def test_factores_se_guardan(self):
        res = _correr(**{**OFF, "FACTORES_SOMBRA": True, "DVP_SOMBRA": True})
        pts = self._linea(res, "player_points")
        def_factor = METRICAS[1][0] / CTX["def_media"]        # Home Scorer juega en casa contra el visitante (id 1)
        self.assertAlmostEqual(pts["f_def"], 1.0 + P.DEF_SENSIBILIDAD["player_points"] * (def_factor - 1.0), places=3)
        self.assertGreater(pts["f_pace"], 0)
        self.assertIsNotNone(pts["f_pos"])
        self.assertGreater(pts["f_pos"], 1.0)                  # el rival permite +15% a los G
        reb = self._linea(res, "player_rebounds")
        self.assertEqual(reb["f_def"], 1.0)                    # sin sensibilidad del rebote a la defensa

    def test_sin_dvp_f_pos_vacio(self):
        res = _correr(**{**OFF, "FACTORES_SOMBRA": True})
        self.assertIsNone(self._linea(res, "player_points")["f_pos"])

    def test_sombra_no_cambia_proyecciones_ni_picks(self):
        sombra = _correr(**{**OFF, "FACTORES_SOMBRA": True, "DVP_SOMBRA": True, "PERFIL_EQUIPOS_EN_PANTALLA": True})
        base = _correr(**OFF)
        quitar = lambda l: {k: v for k, v in l.items() if k not in pick_log.CAMPOS_FACTORES}
        self.assertEqual([quitar(l) for l in sombra["lineas"]], [quitar(l) for l in base["lineas"]])
        self.assertEqual(sombra["picks"], base["picks"])
        self.assertNotIn("defensa_posicion", sombra["factores_activos"])

    def test_aplicar_defensa_posicion_si_cambia_la_proyeccion(self):
        base = _correr(**OFF)
        activo = _correr(**{**OFF, "USAR_DEFENSA_POSICION": True})
        self.assertGreater(self._linea(activo, "player_points")["proyeccion"],
                           self._linea(base, "player_points")["proyeccion"])

    def test_interruptores_apagados_no_agregan_campos(self):
        for l in _correr(**OFF)["lineas"]:
            for k in pick_log.CAMPOS_FACTORES:
                self.assertNotIn(k, l)


class TestRegistroFactores(unittest.TestCase):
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

    def test_guarda_los_factores(self):
        with sin_calibracion():
            res = _correr(**{**OFF, "FACTORES_SOMBRA": True, "DVP_SOMBRA": True})
        pick_log.registrar_lineas(res)
        f = next(r for r in self._filas() if r["mercado"] == "player_points")
        self.assertIsNotNone(f["f_def"])
        self.assertIsNotNone(f["f_pace"])
        self.assertGreater(f["f_pos"], 1.0)

    def test_base_vieja_se_migra(self):
        conn = sqlite3.connect(self.tmp)
        conn.execute(pick_log.SCHEMA)
        conn.execute(pick_log.SCHEMA_LINEAS)
        conn.execute("INSERT INTO lineas (fecha, jugador, mercado, linea) VALUES ('2026-11-20', 'Viejo', 'player_points', 20.5)")
        conn.commit()
        conn.close()
        pick_log._conectar().close()
        fila = self._filas()[0]
        for k in pick_log.CAMPOS_FACTORES:
            self.assertIn(k, fila)
            self.assertIsNone(fila[k])


if __name__ == "__main__":
    unittest.main()