"""Oportunidades por contexto de jugador. Un grupo de pruebas por paso: datos, filtros, proyección, criterio de salida, under (con la
comprobación del lado 'menos' de Draftea), salida, registro, calificación (`calificar`) y el comando en main_engine. Todo con datos
falsos: no toca la red ni el picks.db real."""
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from unittest import mock

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402

import calibracion as C  # noqa: E402
import oportunidades_contexto as O  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
from test_bloque3_5_datos import BaseConDB  # noqa: E402

FECHA, SEASON = "2026-12-04", "2026-27"
JUEGO = {"awayAlias": "LAL", "awayId": 10, "homeAlias": "NOP", "homeId": 20, "fecha": FECHA}
HOY = pd.Timestamp(FECHA)
CALENDARIO = [{"fecha": HOY - pd.Timedelta(days=2 * (i + 1)), "rival": "XXX", "es_local": True} for i in range(10)]
CAL_B2B = [{"fecha": HOY - pd.Timedelta(days=1), "rival": "XXX", "es_local": True}] + CALENDARIO[:9]


def fila(fecha, gid, minutos, pts, fga=18.0, fta=5.5, tov=3.0, pf=2.5, reb=7.0, ast=6.0):
    return {"GAME_DATE": fecha, "Game_ID": gid, "MIN": minutos, "PTS": pts, "REB": reb, "AST": ast, "FGA": fga, "FTA": fta, "TOV": tov, "PF": pf}


def gamelog(ultimos, cal=CALENDARIO, previos=22, pts_prev=25.0, min_prev=32.0, pf=2.5, fga_fn=None):
    """Game log (reciente primero). `ultimos`: 10 tuplas (min, pts) o None (no jugó), alineadas con el calendario del equipo."""
    filas = []
    for i, x in enumerate(ultimos):
        if x is not None:
            filas.append(fila(cal[i]["fecha"], f"U{i}", x[0], x[1], pf=pf, fga=fga_fn(i) if fga_fn else 18.0))
    for j in range(previos):
        filas.append(fila(HOY - pd.Timedelta(days=30 + 2 * j), f"P{j}", min_prev, pts_prev, pf=pf, fga=fga_fn(10 + j) if fga_fn else 18.0))
    return pd.DataFrame(filas).sort_values("GAME_DATE", ascending=False).reset_index(drop=True)


def dvp_falso(pct_f=10.0):
    base = {"MIN": 5000.0, "PTS": 1000.0, "REB": 1000.0, "AST": 1000.0}
    f = {"MIN": 5000.0, "PTS": 1000.0 * (1 + pct_f / 100), "REB": 1000.0, "AST": 1000.0}
    return {"rival": {"G": dict(base), "F": f, "C": dict(base)}, "liga": {"G": dict(base), "F": dict(base), "C": dict(base)}}


class FetchFalso:
    """Lo que el módulo lee de nba_api, sin red."""
    def __init__(self, logs=None, calendario=CALENDARIO, roster=None, dvp=None, inicios=None, ids=None, falla_gamelog=False):
        self.logs, self.calendario, self.rosters = logs or {}, calendario, roster or {}
        self.dvp_dato = dvp if dvp is not None else dvp_falso()
        self.inicios, self.ids, self.falla_gamelog = inicios, ids or {}, falla_gamelog
        self.llamadas_titulares = []

    def gamelog(self, pid, fecha, season):
        if self.falla_gamelog:
            raise ConnectionError("sin red")
        return self.logs.get(pid, pd.DataFrame())

    def juegos_equipo(self, team_id, fecha, season, n=10):
        return self.calendario[:n]

    def roster(self, team_id, season):
        return self.rosters.get(team_id, [])

    def dvp(self, rival_id, season):
        return self.dvp_dato

    def player_id(self, nombre):
        return self.ids.get(nombre)

    def titulares(self, game_id):
        self.llamadas_titulares.append(game_id)
        if self.inicios is None:
            return {1}                               # el jugador 1 inicia todos los partidos
        return self.inicios.get(game_id)             # None = no se pudo leer


def linea(nombre="LeBron James", pid=1, equipo="LAL", mercado="player_points", linea_=17.5, minutos=33.0, flags="",
          over=1.85, under=1.95, spread=-4.5):
    return {"jugador": nombre, "jugador_id": pid, "equipo": equipo, "mercado": mercado, "linea": linea_,
            "precio_over": over, "precio_under": under, "minutos_proy": minutos, "flags": flags, "spread_vegas": spread}


ESTRELLA = [(34, 28)] * 10
AUSENTE = {"equipo": "LAL", "jugador": "Anthony Davis", "estatus": "OUT"}


def fga_con_ausente(k):
    """LeBron tira más cuando AD no juega: juegos pares = AD jugó (16 FGA), impares = AD ausente (20 FGA)."""
    return 16.0 if k % 2 == 0 else 20.0


def log_ausente(n_juegos=32):
    """Game log de AD: jugó los juegos pares de la lista [10 recientes + 22 previos]."""
    filas = []
    for k in range(n_juegos):
        if k % 2 == 0:
            f = CALENDARIO[k]["fecha"] if k < 10 else HOY - pd.Timedelta(days=30 + 2 * (k - 10))
            filas.append(fila(f, f"A{k}", 30.0, 20.0))
    return pd.DataFrame(filas).sort_values("GAME_DATE", ascending=False).reset_index(drop=True)


def escenario(ultimos=ESTRELLA, lineas=None, ctx=None, reporte=None, draftea=None, con_ausente=True, cal=CALENDARIO, pf=2.5,
              lesiones=None, **kw):
    ctx = {"lebron james": ctx} if ctx is not None else {}
    logs = {1: gamelog(ultimos, cal=cal, pf=pf, fga_fn=fga_con_ausente if con_ausente else None)}
    ids = {}
    if con_ausente:
        logs[77], ids["Anthony Davis"] = log_ausente(), 77
    kw.setdefault("roster", {10: [{"nombre": "LeBron James", "posicion": "Forward"}]})     # la posición se lee del roster de nba_api
    f = FetchFalso(logs=logs, calendario=cal, ids=ids, **kw)
    res = {"lineas": lineas or [linea()], "lesiones": ([AUSENTE] if con_ausente else []) if lesiones is None else lesiones}
    return O.analizar(res, JUEGO, FECHA, SEASON, fetch=f, contexto=ctx, reporte=reporte or {}, draftea=draftea or {})


# ============================================================================================== PASO 1: DATOS
class TestDatos(unittest.TestCase):
    def test_ultimos10_con_ceros_ids_y_estadisticas(self):
        gl = gamelog([(34, 28)] * 6 + [None] * 4)
        u = O.ultimos10(gl, CALENDARIO)
        self.assertEqual([x["jugo"] for x in u], [True] * 6 + [False] * 4)
        self.assertEqual(u[0]["game_id"], "U0")
        self.assertEqual((u[0]["PTS"], u[0]["FGA"], u[0]["PF"]), (28.0, 18.0, 2.5))
        self.assertEqual((u[7]["min"], u[7]["PTS"], u[7]["game_id"]), (0.0, 0.0, None))      # 0 en los que no jugó

    def test_rango_de_minutos_solo_con_juegos_jugados(self):
        u = O.ultimos10(gamelog([(34, 28), (30, 20), None, (36, 30)] + [(33, 22)] * 6), CALENDARIO)
        self.assertEqual(O.rango_minutos(u), (30.0, 36.0))
        self.assertEqual(O.rango_minutos([{"jugo": False, "min": 0.0}]), (0.0, 0.0))

    def test_b2b_se_calcula_con_el_calendario(self):
        self.assertFalse(O.calcular_b2b(CALENDARIO, FECHA))
        self.assertTrue(O.calcular_b2b(CAL_B2B, FECHA))
        self.assertFalse(O.calcular_b2b([], FECHA))

    def test_titular_se_lee_de_la_posicion_de_inicio_en_los_box_scores(self):
        u = O.ultimos10(gamelog(ESTRELLA), CALENDARIO)
        self.assertEqual(O.calcular_titular(1, u, FetchFalso()), (True, 10, 10))
        seis = {f"U{i}": ({1} if i < 6 else {999}) for i in range(10)}
        self.assertEqual(O.calcular_titular(1, u, FetchFalso(inicios=seis)), (True, 6, 10))        # 60%: titular
        cinco = {f"U{i}": ({1} if i < 5 else {999}) for i in range(10)}
        self.assertEqual(O.calcular_titular(1, u, FetchFalso(inicios=cinco)), (False, 5, 10))      # 50%: no
        self.assertFalse(O.calcular_titular(1, u, FetchFalso(inicios={f"U{i}": {999} for i in range(10)}))[0])

    def test_titular_desconocido_si_no_se_pueden_leer_los_box_scores(self):
        u = O.ultimos10(gamelog(ESTRELLA), CALENDARIO)
        self.assertEqual(O.calcular_titular(1, u, FetchFalso(inicios={}))[0], None)               # todos None
        parcial = {f"U{i}": {1} for i in range(4)}                                                 # solo 4 de 10 con dato (< mitad)
        self.assertIsNone(O.calcular_titular(1, u, FetchFalso(inicios=parcial))[0])

    def test_lectura_de_inicios_del_box_score_v3_y_v2(self):
        v3 = pd.DataFrame({"personId": [1, 2, 3], "position": ["F", "", "G"]})
        v2 = pd.DataFrame({"PLAYER_ID": [1, 2, 3], "START_POSITION": ["F", None, "C"]})
        self.assertEqual(O.inicios_desde_df(v3), {1, 3})
        self.assertEqual(O.inicios_desde_df(v2), {1, 3})
        self.assertEqual(O.inicios_desde_df(pd.DataFrame({"otra": [1]})), set())
        self.assertEqual(O.inicios_desde_df(pd.DataFrame()), set())

    def test_usage_por_36_minutos(self):
        df = pd.DataFrame([{"MIN": 30.0, "FGA": 20.0, "FTA": 5.0, "TOV": 3.0}, {"MIN": 30.0, "FGA": 10.0, "FTA": 10.0, "TOV": 1.0}])
        esperado = 36 * ((20 + 0.44 * 5 + 3) + (10 + 0.44 * 10 + 1)) / 60
        self.assertAlmostEqual(O.usage36(df), esperado)
        self.assertIsNone(O.usage36(df.assign(MIN=0.0)))

    def _gl_usage(self, n_con, n_sin, fga_con=16.0, fga_sin=20.0):
        """Jugador con 33 min fijos; n_con juegos con el compañero y n_sin sin él; devuelve (game log, game log del ausente)."""
        filas_j, filas_a = [], []
        for k in range(n_con + n_sin):
            f = HOY - pd.Timedelta(days=2 + 2 * k)
            con = k < n_con
            filas_j.append(fila(f, f"X{k}", 33.0, 25.0, fga=fga_con if con else fga_sin, fta=5.0, tov=3.0))
            if con:
                filas_a.append(fila(f, f"A{k}", 30.0, 20.0))
        return pd.DataFrame(filas_j), pd.DataFrame(filas_a)

    def test_usage_con_y_sin_el_ausente_encogido_con_el_menor_grupo(self):
        gl, gl_a = self._gl_usage(15, 12)
        uso = O.calcular_usage(gl, {"Anthony Davis": gl_a}, SEASON)
        delta = 36 * ((20 + 0.44 * 5 + 3) - (16 + 0.44 * 5 + 3)) / 33
        self.assertAlmostEqual(uso["detalle"][0]["delta"], delta)
        self.assertAlmostEqual(uso["cambio"], delta * 12 / 22)          # n = el menor grupo = 12 -> 12/(12+10)
        self.assertEqual((uso["n"], uso["estimado"]), (12, True))
        self.assertAlmostEqual(uso["base"], O.usage36(gl))

    def test_con_menos_de_8_juegos_en_un_grupo_el_cambio_es_cero(self):
        gl, gl_a = self._gl_usage(20, 7)
        uso = O.calcular_usage(gl, {"Anthony Davis": gl_a}, SEASON)
        self.assertEqual((uso["cambio"], uso["estimado"], uso["n"]), (0.0, False, 0))
        self.assertIsNone(uso["detalle"][0]["delta"])
        gl, gl_a = self._gl_usage(7, 20)
        self.assertEqual(O.calcular_usage(gl, {"Anthony Davis": gl_a}, SEASON)["cambio"], 0.0)
        gl, gl_a = self._gl_usage(8, 8)                                  # justo 8: ya cuenta
        self.assertTrue(O.calcular_usage(gl, {"Anthony Davis": gl_a}, SEASON)["estimado"])

    def test_sin_ausentes_o_sin_game_log_del_ausente_el_cambio_es_cero(self):
        gl, _ = self._gl_usage(15, 12)
        self.assertEqual(O.calcular_usage(gl, {}, SEASON)["cambio"], 0.0)
        self.assertEqual(O.calcular_usage(gl, {"X": None}, SEASON)["cambio"], 0.0)
        self.assertEqual(O.calcular_usage(pd.DataFrame(), {}, SEASON), {"base": None, "cambio": 0.0, "n": 0, "estimado": False, "detalle": []})

    def test_varios_ausentes_se_combinan_con_max_o_suma(self):
        gl, gl_a = self._gl_usage(15, 12)
        _, gl_b = self._gl_usage(14, 13, fga_con=16.0, fga_sin=20.0)
        uno = O.calcular_usage(gl, {"A": gl_a}, SEASON)["cambio"]
        dos = O.calcular_usage(gl, {"A": gl_a, "B": gl_b}, SEASON)
        self.assertEqual(len(dos["detalle"]), 2)
        self.assertGreaterEqual(abs(dos["cambio"]), abs(uno) - 1e-9)     # "max": el de mayor efecto, nunca más que el mayor
        with mock.patch.object(P, "OPORT_USAGE_COMBINAR", "suma"):
            suma = O.calcular_usage(gl, {"A": gl_a, "B": gl_b}, SEASON)["cambio"]
        self.assertGreater(suma, dos["cambio"])

    def test_faltas_por_36(self):
        u = O.ultimos10(gamelog(ESTRELLA, pf=4.0), CALENDARIO)
        self.assertAlmostEqual(O.faltas_por36(u), 36 * 4.0 / 34.0)
        self.assertIsNone(O.faltas_por36([{"jugo": False, "min": 0.0, "PF": 0.0}]))

    def test_obtener_datos_calcula_todo_solo(self):
        f = FetchFalso(logs={1: gamelog(ESTRELLA, fga_fn=fga_con_ausente), 77: log_ausente()}, ids={"Anthony Davis": 77})
        d, motivo = O.obtener_datos(linea(), 20, ["Anthony Davis"], {}, f, FECHA, SEASON)
        self.assertIsNone(motivo)
        self.assertEqual((d["titular"], d["b2b"], d["ausencias"], d["rango_min"]), (True, False, 0, (34.0, 34.0)))
        self.assertTrue(d["uso"]["estimado"])
        self.assertGreater(d["uso"]["cambio"], 0)

    def test_la_correccion_manual_tiene_prioridad(self):
        f = FetchFalso(logs={1: gamelog(ESTRELLA)}, calendario=CAL_B2B, inicios={})
        d, _ = O.obtener_datos(linea(), 20, [], {"titular": True, "b2b": False, "usage_base": 28.0, "usage_sin_ausentes": 31.5,
                                                  "min_proy": 30.0}, f, FECHA, SEASON)
        self.assertEqual((d["titular"], d["b2b"], d["min_proy"]), (True, False, 30.0))
        self.assertEqual((d["uso"]["base"], d["uso"]["cambio"], d["uso"]["estimado"]), (28.0, 3.5, True))
        self.assertEqual(f.llamadas_titulares, [])                         # con titular manual no se descargan box scores

    def test_fallas_de_nba_api_devuelven_motivo(self):
        d, motivo = O.obtener_datos(linea(), 20, [], {}, FetchFalso(falla_gamelog=True), FECHA, SEASON)
        self.assertIsNone(d)
        self.assertIn("sin datos de nba_api (ConnectionError)", motivo)
        d, motivo = O.obtener_datos(linea(), 20, [], {}, FetchFalso(), FECHA, SEASON)
        self.assertEqual(motivo, "sin game log")
        d, motivo = O.obtener_datos(linea(), 20, [], {}, FetchFalso(logs={1: gamelog(ESTRELLA)}, calendario=CALENDARIO[:7]), FECHA, SEASON)
        self.assertIn("sin calendario completo", motivo)
        d, motivo = O.obtener_datos(linea(minutos=None), 20, [], {}, FetchFalso(logs={1: gamelog(ESTRELLA)}), FECHA, SEASON)
        self.assertEqual(motivo, "sin minutos proyectados")

    def test_un_ausente_sin_game_log_no_tumba_al_jugador(self):
        f = FetchFalso(logs={1: gamelog(ESTRELLA)}, ids={"Anthony Davis": 77})
        d, motivo = O.obtener_datos(linea(), 20, ["Anthony Davis", "Fantasma"], {}, f, FECHA, SEASON)
        self.assertIsNone(motivo)
        self.assertEqual(d["uso"]["cambio"], 0.0)


# ============================================================================================== PASO 2: FILTROS
class TestFiltros(unittest.TestCase):
    def motivos(self, op):
        return " | ".join(m for _, m in op["descartados"])

    def _datos(self, **kw):
        base = {"jugados": [{"jugo": True}], "titular": True, "min_proy": 33.0, "ausencias": 0, "b2b": False, "rango_min": (34.0, 34.0)}
        base.update(kw)
        return base

    def test_filtrar_directo(self):
        self.assertIsNone(O.filtrar(self._datos(), "over"))
        self.assertIn("no es titular", O.filtrar(self._datos(titular=False), "over"))
        self.assertIn("no es titular", O.filtrar(self._datos(min_proy=27.9), "over"))
        self.assertIsNone(O.filtrar(self._datos(min_proy=28.0), "over"))
        self.assertIn("no se pudo leer quién inició", O.filtrar(self._datos(titular=None), "over"))
        self.assertIn("no jugó ninguno", O.filtrar(self._datos(jugados=[]), "over"))
        self.assertIn("faltó a 4", O.filtrar(self._datos(ausencias=4), "over"))
        self.assertIsNone(O.filtrar(self._datos(ausencias=3), "over"))
        self.assertEqual(O.filtrar(self._datos(b2b=True), "over"), "back-to-back")
        self.assertIsNone(O.filtrar(self._datos(b2b=True), "under"))             # el cansancio no descarta un under
        self.assertIn("rango de minutos amplio", O.filtrar(self._datos(rango_min=(24.0, 36.0)), "over"))
        self.assertIsNone(O.filtrar(self._datos(rango_min=(25.0, 36.0)), "over"))     # 8 min por debajo: se tolera
        self.assertIsNone(O.filtrar(self._datos(rango_min=(10.0, 36.0)), "under"))    # el rango no aplica al under

    def test_no_hay_excepcion_por_titular_confirmado(self):
        # antes: "salvo que hoy esté confirmado como titular". Ya no existe: 4 ausencias descartan siempre
        op = escenario([(34, 28)] * 6 + [None] * 4, ctx={"titular": True, "titular_confirmado": True})
        self.assertEqual(op["overs"], [])
        self.assertIn("faltó a 4 de los últimos 10", self.motivos(op))
        self.assertEqual(len(escenario([(34, 28)] * 7 + [None] * 3)["overs"]), 1)

    def test_suplente_o_pocos_minutos_se_descarta(self):
        self.assertIn("no es titular", self.motivos(escenario(lineas=[linea(minutos=26.0)])))
        self.assertIn("no es titular", self.motivos(escenario(inicios={f"U{i}": {999} for i in range(10)})))

    def test_titular_no_legible_se_omite_con_aviso(self):
        op = escenario(inicios={})
        self.assertEqual(op["overs"], [])
        self.assertIn("no se pudo leer quién inició", self.motivos(op))

    def test_cuestionable_corre_dos_escenarios_y_no_se_marca(self):
        op = escenario(reporte={"lebron james": "QUESTIONABLE"})
        self.assertEqual(op["overs"], [])
        self.assertEqual(len(op["cuestionables"]), 1)
        self.assertGreater(op["cuestionables"][0]["escenario_juega"], 17.5)
        t = O.texto(op)
        self.assertIn("CUESTIONABLE", t)
        self.assertIn("Si no juega: no hay jugada", t)

    def test_back_to_back_con_el_calendario(self):
        gl_cal = CAL_B2B
        op = escenario(cal=gl_cal)
        self.assertEqual(op["overs"], [])
        self.assertIn("back-to-back", self.motivos(op))
        self.assertEqual(len(escenario(cal=gl_cal, ctx={"b2b": False})["overs"]), 1)    # la corrección manual manda

    def test_rango_de_minutos_y_ausencias_solo_cuentan_juegos_jugados(self):
        self.assertEqual(escenario([(34, 28)] * 9 + [(24, 20)])["overs"], [])
        self.assertEqual(len(escenario([(34, 28)] * 9 + [(25, 20)])["overs"]), 1)
        self.assertEqual(len(escenario([(34, 28)] * 8 + [None, None])["overs"]), 1)

    def test_umbrales_vienen_de_parametros(self):
        with mock.patch.object(P, "OPORT_MIN_PROY", 25.0):
            self.assertEqual(len(escenario(lineas=[linea(minutos=26.0)])["overs"]), 1)
        with mock.patch.object(P, "OPORT_MAX_AUSENCIAS_10", 5):
            self.assertEqual(len(escenario([(34, 28)] * 6 + [None] * 4)["overs"]), 1)
        with mock.patch.object(P, "OPORT_TITULAR_MIN_INICIOS", 0.4):
            self.assertEqual(len(escenario(inicios={f"U{i}": ({1} if i < 4 else {999}) for i in range(10)})["overs"]), 1)


# ============================================================================================== PASO 3: PROYECCIÓN
class TestProyeccion(unittest.TestCase):
    def test_caso_tipo_lebron_con_todo_calculado_solo(self):
        op = escenario()
        self.assertEqual(len(op["overs"]), 1)
        f = op["overs"][0]
        d, _ = O.obtener_datos(linea(), 20, ["Anthony Davis"], {}, FetchFalso(logs={1: gamelog(ESTRELLA, fga_fn=fga_con_ausente), 77: log_ausente()},
                                                                               ids={"Anthony Davis": 77}), FECHA, SEASON)
        r_temp = (22 * 25.0 + 10 * 28.0) / (22 * 32.0 + 10 * 34.0)     # la temporada INCLUYE los últimos 10 juegos
        ritmo = (r_temp + 28.0 / 34.0) / 2                             # peso de la forma reciente n/(n+10) = 10/20
        self.assertAlmostEqual(f["proy_base"], ritmo * 33.0, places=6)
        self.assertAlmostEqual(f["usage_cambio"], d["uso"]["cambio"])
        self.assertAlmostEqual(f["mult_usage"], 1 + 0.5 * d["uso"]["cambio"] / d["uso"]["base"], places=9)
        self.assertGreater(f["usage_cambio"], 0)
        self.assertEqual((f["usage_estimado"], f["usage_n"]), (1, 16))
        self.assertAlmostEqual(f["mult_rival"], 1.025)                 # beta 0.25 x +10% permitido
        self.assertAlmostEqual(f["proy_ajustada"], f["proy_base"] * f["mult_usage"] * 1.025, places=6)
        self.assertEqual((f["pct_sobre_linea"], f["n_juegos_10"], f["marcada"], f["principal"], f["lado"]), (1.0, 10, 1, 1, "over"))
        self.assertEqual((f["titular"], f["inicios_10"]), (1, 10))

    def test_peso_de_la_forma_reciente_es_n_sobre_n_mas_10(self):
        w = 5 / 15
        with mock.patch.object(P, "OPORT_TEMPORADA_INCLUYE_ULTIMOS10", False):
            f = escenario([(34, 28)] * 5 + [None] * 5, con_ausente=False)["filas"][0] if False else None
        ultimos = [(34, 28)] * 5 + [(34, 28)] * 2 + [None] * 3                      # 7 jugados
        w = 7 / 17
        with mock.patch.object(P, "OPORT_TEMPORADA_INCLUYE_ULTIMOS10", False):
            f = escenario(ultimos, con_ausente=False)["filas"][0]
        self.assertAlmostEqual(f["proy_base"], ((1 - w) * 25.0 / 32.0 + w * 28.0 / 34.0) * 33.0, places=6)
        incluido = escenario(ultimos, con_ausente=False)["filas"][0]                 # literal: la temporada los incluye
        r_temp = (22 * 25.0 + 7 * 28.0) / (22 * 32.0 + 7 * 34.0)
        self.assertAlmostEqual(incluido["proy_base"], ((1 - w) * r_temp + w * 28.0 / 34.0) * 33.0, places=6)
        self.assertGreater(incluido["proy_base"], f["proy_base"])

    def test_ceros_en_los_que_no_jugo_no_distorsionan_el_ritmo(self):
        f = escenario([(34, 28)] * 7 + [None] * 3, con_ausente=False)["filas"][0]
        self.assertEqual(f["n_juegos_10"], 7)
        self.assertEqual(f["pct_sobre_linea"], 1.0)

    def test_sin_muestra_suficiente_de_usage_el_cambio_es_cero(self):
        f = escenario(con_ausente=False)["filas"][0]
        self.assertEqual((f["usage_cambio"], f["mult_usage"], f["usage_estimado"]), (0.0, 1.0, 0))
        self.assertIsNotNone(f["usage_base"])

    def test_proy_final_usa_el_k_del_mercado(self):
        with mock.patch.object(C, "peso_modelo", return_value=0.4):
            f = escenario()["filas"][0]
        self.assertAlmostEqual(f["proy_final"], 17.5 + 0.4 * (f["proy_ajustada"] - 17.5))
        with mock.patch.object(C, "peso_modelo", return_value=0.0):
            f = escenario()["filas"][0]
        self.assertAlmostEqual(f["proy_final"], 17.5)

    def test_usage_fuera_de_rango_no_ajusta(self):
        self.assertEqual(O.mult_usage(None, 3.0), (1.0, 0.0))
        self.assertEqual(O.mult_usage(2.8, 0.3), (1.0, 0.0))
        m, c = O.mult_usage(28.0, 3.5)
        self.assertAlmostEqual(m, 1 + 0.5 * 3.5 / 28.0)
        self.assertEqual(O.mult_usage(28.0, None), (1.0, 0.0))

    def test_ajuste_por_rival_con_beta_025_y_tope(self):
        self.assertAlmostEqual(O.mult_rival(10.0), 1.025)
        self.assertAlmostEqual(O.mult_rival(-10.0), 0.975)
        self.assertAlmostEqual(O.mult_rival(100.0), 1.08)               # tope
        self.assertAlmostEqual(O.mult_rival(-100.0), 0.92)
        self.assertEqual(O.mult_rival(None), 1.0)
        self.assertEqual(P.OPORT_BETA_RIVAL, 0.25)
        with mock.patch.object(P, "OPORT_BETA_RIVAL", 0.5):
            self.assertAlmostEqual(O.mult_rival(10.0), 1.05)
        self.assertEqual(escenario()["filas"][0]["minutos_proy"], 33.0)    # no toca minutos

    def test_etiqueta_de_respaldo_del_modelo(self):
        self.assertEqual(O.etiqueta_k(0.0), "sin respaldo del modelo")
        self.assertIn("débil", O.etiqueta_k(0.1))
        self.assertIn("fuerte", O.etiqueta_k(0.7))
        with mock.patch.object(C, "peso_modelo", return_value=0.0):
            self.assertIn("sin respaldo del modelo", O.texto(escenario()))


# ============================================================================================== PASO 3b: CRITERIO
class TestCriterioDeSalida(unittest.TestCase):
    def test_colchon_minimo_del_15_por_ciento_de_la_linea(self):
        proy = escenario()["filas"][0]["proy_ajustada"]
        self.assertEqual(len(escenario(lineas=[linea(linea_=proy / 1.15)])["overs"]), 1)
        corto = escenario(lineas=[linea(linea_=proy / 1.14)])
        self.assertEqual(corto["overs"], [])
        self.assertEqual(corto["filas"][0]["marcada"], 0)                 # igual se guarda para validar
        self.assertTrue(O.criterio_over(23.0, 20.0, 0.6))
        self.assertFalse(O.criterio_over(22.9, 20.0, 0.6))
        self.assertFalse(O.criterio_over(30.0, 20.0, 0.59))

    def test_exige_60_por_ciento_de_los_juegos_jugados_sobre_la_linea(self):
        seis = [(34, 20)] * 6 + [(34, 14)] * 4
        self.assertEqual(escenario(seis)["filas"][0]["pct_sobre_linea"], 0.6)
        self.assertEqual(len(escenario(seis)["overs"]), 1)
        self.assertEqual(escenario([(34, 20)] * 5 + [(34, 14)] * 5)["overs"], [])

    def test_draftea_mayor_o_igual_y_casino_estrictamente_mayor(self):
        self.assertTrue(O.supera(18.0, 18.0, "draftea"))
        self.assertFalse(O.supera(18.0, 18.0, "casino"))
        self.assertEqual(O.resolver("over", "draftea", 18.0, 18.0), "WIN")
        self.assertEqual(O.resolver("over", "casino", 18.0, 18.0), "PUSH")
        self.assertEqual(O.resolver("under", "casino", 17.5, 17.0), "WIN")
        self.assertEqual(O.resolver("under", "draftea", 18.0, 18.0), "LOSS")
        self.assertIsNone(O.resolver("over", "casino", 17.5, None))

    def test_umbrales_de_draftea_y_una_principal_por_jugador_y_prop(self):
        draftea = {"lebron james": {"player_points": [{"linea": 18.0, "precio": 1.55}, {"linea": 22.0, "precio": 2.10}, {"linea": 40.0, "precio": 9.0}]}}
        op = escenario(draftea=draftea)
        self.assertEqual(sorted((f["fuente"], f["linea"]) for f in op["filas"]),
                         [("casino", 17.5), ("draftea", 18.0), ("draftea", 22.0), ("draftea", 40.0)])
        self.assertEqual(sum(f["principal"] for f in op["filas"]), 1)
        self.assertEqual(op["overs"][0]["linea"], 17.5)
        self.assertEqual(sorted(f["linea"] for f in op["filas"] if f["marcada"]), [17.5, 18.0, 22.0])

    def test_mercados_se_habilitan_por_parametro(self):
        lineas = [linea(), linea(mercado="player_rebounds", linea_=5.5)]
        self.assertEqual({f["mercado"] for f in escenario(lineas=lineas)["filas"]}, {"player_points"})
        with mock.patch.object(P, "OPORT_MERCADOS", ("player_points", "player_rebounds")):
            self.assertEqual({f["mercado"] for f in escenario(lineas=lineas)["filas"]}, {"player_points", "player_rebounds"})


# ============================================================================================== UNDER
BAJO = [(34, 22)] * 3 + [(34, 14)] * 7                                  # superó 17.5 solo 3 de 10 (30%)
DRAFTEA_MENOS = {"lebron james": {"player_points": [{"linea": 18.0, "precio": 1.6, "menos": 2.2}]}}
DRAFTEA_SIN_MENOS = {"lebron james": {"player_points": [{"linea": 18.0, "precio": 1.6}]}}


class TestUnder(unittest.TestCase):
    def under(self, draftea=DRAFTEA_MENOS, **kw):
        return escenario(BAJO, draftea=draftea, **kw)

    def test_comprobacion_del_lado_menos_en_los_datos_de_draftea(self):
        self.assertEqual(O.verificar_lado_menos([{"linea": 18.0, "precio": 1.6, "menos": 2.2}], 18.0), (True, 2.2, None))
        self.assertEqual(O.verificar_lado_menos({"linea": 18.0, "precio_menos": 1.9}, 18.0)[:2], (True, 1.9))
        ok, precio, motivo = O.verificar_lado_menos([{"linea": 18.0, "precio": 1.6}], 18.0)
        self.assertFalse(ok)
        self.assertIn("no traen el precio del lado 'menos'", motivo)
        self.assertFalse(O.verificar_lado_menos([{"linea": 18.0, "menos": 2.2}], 19.0)[0])        # otra línea
        self.assertFalse(O.verificar_lado_menos([{"linea": 18.0, "menos": 0.9}], 18.0)[0])         # precio inválido
        self.assertFalse(O.verificar_lado_menos(None, 18.0)[0])
        self.assertIn("no se puede comprobar", O.verificar_lado_menos(None, 18.0)[2])

    def test_sin_el_lado_menos_en_draftea_no_se_marca_ni_se_guarda_ningun_under(self):
        op = escenario(BAJO, draftea=DRAFTEA_SIN_MENOS)
        self.assertEqual(op["unders"], [])
        self.assertFalse(any(f["lado"] == "under" for f in op["filas"]))
        self.assertIn("Draftea no ofrece el lado 'menos' verificable", op["under_estado"])
        op = escenario(BAJO)                                                      # ni siquiera hay umbrales de Draftea
        self.assertEqual(op["unders"], [])
        self.assertFalse(any(f["lado"] == "under" for f in op["filas"]))

    def test_nunca_se_evalua_un_under_contra_la_linea_del_casino(self):
        op = self.under(draftea=DRAFTEA_MENOS, lineas=[linea(spread=-10.0)])
        self.assertEqual({f["fuente"] for f in op["filas"] if f["lado"] == "under"}, {"draftea"})
        self.assertEqual(op["unders"][0]["linea"], 18.0)
        self.assertEqual(op["unders"][0]["precio"], 2.2)

    def test_b_mas_d_marca_el_under(self):
        op = self.under(ctx={})                          # usage estimado: AD ausente -> sube (>= 1.0); ver siguiente prueba
        # con el usage subiendo, (d) no se cumple; sin a ni d no se marca:
        self.assertEqual(op["unders"], [])
        # sin ausente: no hay muestra -> cambio 0 y (d) exige dato estimado (OPORT_UNDER_D_REQUIERE_DATO)
        self.assertEqual(escenario(BAJO, draftea=DRAFTEA_MENOS, con_ausente=False)["unders"], [])
        with mock.patch.object(P, "OPORT_UNDER_D_REQUIERE_DATO", False):             # versión literal: cambio 0 < +1.0
            u = escenario(BAJO, draftea=DRAFTEA_MENOS, con_ausente=False)["unders"]
        self.assertEqual(len(u), 1)
        self.assertIn("d:usage", u[0]["razones"])

    def test_d_con_usage_estimado_que_no_sube(self):
        lesiones_otro = [{"equipo": "LAL", "jugador": "Anthony Davis", "estatus": "OUT"}]
        f = FetchFalso(logs={1: gamelog(BAJO, fga_fn=lambda k: 18.0), 77: log_ausente()}, ids={"Anthony Davis": 77})
        op = O.analizar({"lineas": [linea()], "lesiones": lesiones_otro}, JUEGO, FECHA, SEASON, fetch=f, contexto={}, reporte={}, draftea=DRAFTEA_MENOS)
        under = [x for x in op["filas"] if x["lado"] == "under"][0]
        self.assertEqual((under["usage_estimado"], round(under["usage_cambio"], 6)), (1, 0.0))   # estimado y sin cambio: (d)
        self.assertEqual(len(op["unders"]), 1)
        self.assertIn("d:usage", op["unders"][0]["razones"])
        self.assertAlmostEqual(op["unders"][0]["pct_sobre_linea"], 0.3)

    def test_cada_razon_a_junto_con_b_basta(self):
        self.assertEqual(len(escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=[linea(spread=-9.0)])["unders"]), 1)       # spread > 8
        self.assertEqual(escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=[linea(spread=-8.0)])["unders"], [])           # 8 no es > 8
        op = escenario(BAJO, draftea=DRAFTEA_MENOS, pf=4.5)                                                           # faltas/36 = 4.77 > 4.0
        self.assertEqual(len(op["unders"]), 1)
        self.assertIn("a:faltas", op["unders"][0]["razones"])
        self.assertEqual(escenario(BAJO, draftea=DRAFTEA_MENOS, pf=3.7)["unders"], [])                                 # 3.92 < 4.0
        bench = [linea(), linea("Suplente Uno", pid=2, minutos=17.0)]
        roster = {10: [{"nombre": "LeBron James", "posicion": "Forward"}, {"nombre": "Suplente Uno", "posicion": "Forward"}]}
        op = escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=bench, roster=roster)
        self.assertEqual(len(op["unders"]), 1)
        self.assertIn("a:suplente", op["unders"][0]["razones"])
        roster_otro = {10: [{"nombre": "LeBron James", "posicion": "Forward"}, {"nombre": "Suplente Uno", "posicion": "Guard"}]}
        self.assertEqual(escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=bench, roster=roster_otro)["unders"], [])

    def test_el_umbral_de_faltas_viene_de_parametros(self):
        with mock.patch.object(P, "OPORT_UNDER_FALTAS_36", 5.0):
            self.assertEqual(escenario(BAJO, draftea=DRAFTEA_MENOS, pf=4.5)["unders"], [])

    def test_a_sin_b_no_marca(self):
        op = escenario([(34, 22)] * 7 + [(34, 14)] * 3, draftea=DRAFTEA_MENOS, lineas=[linea(spread=-12.0)])
        self.assertEqual(op["unders"], [])

    def test_el_defensor_rival_ya_no_filtra_solo_se_guarda(self):
        con = escenario(BAJO, draftea=DRAFTEA_MENOS, ctx={"defensor_rival": "Rudy Gobert"})
        self.assertEqual(con["unders"], [])
        under = [f for f in con["filas"] if f["lado"] == "under"][0]
        self.assertEqual(under["defensor_rival"], "Rudy Gobert")
        marcado = escenario(BAJO, draftea=DRAFTEA_MENOS, ctx={"defensor_rival": "Rudy Gobert"}, lineas=[linea(spread=-10.0)])
        self.assertEqual(len(marcado["unders"]), 1)
        self.assertNotIn("c:", marcado["unders"][0]["razones"])

    def test_avisa_si_la_proyeccion_contradice_al_under(self):
        u = escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=[linea(spread=-10.0)])["unders"][0]
        self.assertGreater(u["colchon"], 0)
        self.assertIn("AVISO:proyeccion_sobre_linea", u["razones"])
        t = O.texto(escenario(BAJO, draftea=DRAFTEA_MENOS, lineas=[linea(spread=-10.0)]))
        self.assertIn("POR ENCIMA de la línea", t)
        self.assertIn("(a) riesgo de minutos: spread de Vegas alto", t)

    def test_el_under_conserva_titular_no_cuestionable_y_ausencias_pero_permite_b2b(self):
        cond = dict(draftea=DRAFTEA_MENOS, lineas=[linea(spread=-10.0)])
        self.assertEqual(escenario(BAJO, lineas=[linea(minutos=26.0, spread=-10.0)], draftea=DRAFTEA_MENOS)["unders"], [])
        self.assertEqual(escenario(BAJO, reporte={"lebron james": "QUESTIONABLE"}, **cond)["unders"], [])
        self.assertEqual(len(escenario(BAJO, cal=CAL_B2B, **cond)["unders"]), 1)

    def test_interruptor_apaga_el_modo_under(self):
        with mock.patch.object(P, "OPORT_UNDER_ACTIVO", False):
            op = escenario(BAJO, draftea=DRAFTEA_MENOS)
        self.assertIn("apagado", op["under_estado"])
        self.assertFalse(any(f["lado"] == "under" for f in op["filas"]))


# ============================================================================================== PASO 4: SALIDA
class TestSalida(unittest.TestCase):
    def test_sin_oportunidades_imprime_el_mensaje(self):
        op = escenario(lineas=[linea(minutos=20.0)])
        self.assertIn("sin oportunidades hoy", O.texto(op))
        self.assertNotIn("sin oportunidades hoy", O.texto(escenario()))

    def test_la_salida_trae_todo_lo_pedido(self):
        t = O.texto(escenario())
        for frase in ("LeBron James", "más de 17.5", "proy ", "colchón", "33 min", "por 36 (base", "sobre la línea 100% (10/10)",
                      "cuota 1.85", "respaldo" if C.peso_modelo("player_points") >= 0.005 else "sin respaldo del modelo"):
            self.assertIn(frase, t)

    def test_usage_sin_muestra_se_dice(self):
        self.assertIn("usage sin muestra suficiente: cambio 0", O.texto(escenario(con_ausente=False)))

    def test_nba_api_caida_omite_con_aviso_y_sigue(self):
        lineas = [linea(), linea("Otro Jugador", pid=2)]
        logs = {1: gamelog(ESTRELLA, fga_fn=fga_con_ausente), 77: log_ausente()}           # el jugador 2 no tiene game log
        f = FetchFalso(logs=logs, ids={"Anthony Davis": 77})
        op = O.analizar({"lineas": lineas, "lesiones": [AUSENTE]}, JUEGO, FECHA, SEASON, fetch=f, contexto={}, reporte={}, draftea={})
        self.assertEqual(len(op["overs"]), 1)                                        # el resto sigue
        self.assertEqual(op["omitidos"], [("Otro Jugador", "sin game log")])
        self.assertIn("Otro Jugador: omitido (sin game log).", O.texto(op))
        op = O.analizar({"lineas": lineas}, JUEGO, FECHA, SEASON, fetch=FetchFalso(falla_gamelog=True), contexto={}, reporte={}, draftea={})
        self.assertEqual(len(op["omitidos"]), 2)
        self.assertIn("sin oportunidades hoy", O.texto(op))

    def test_apagado_no_hay_texto(self):
        self.assertEqual(O.texto({}), "")


# ============================================================================================== ENTRADAS OPCIONALES
class TestEntradasOpcionales(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _json(self, fecha=FECHA):
        ruta = os.path.join(self.dir.name, "contexto.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump({"fecha": fecha, "jugadores": {"LeBron James": {"titular": True, "usage_base": 28.0, "usage_sin_ausentes": 31.5,
                       "defensor_rival": "Rudy Gobert", "titular_confirmado": True}}}, f)
        return ruta

    def test_sin_archivo_todo_se_calcula_y_no_hay_aviso(self):
        self.assertEqual(O.cargar_contexto(os.path.join(self.dir.name, "no_existe.json"), FECHA), ({}, []))
        self.assertEqual(len(escenario()["overs"]), 1)                     # sin ningún archivo

    def test_json_con_la_fecha_de_hoy_y_campos_viejos_se_ignoran(self):
        ctx, av = O.cargar_contexto(self._json(), FECHA)
        self.assertEqual(av, [])
        d = ctx["lebron james"]
        self.assertEqual((d["usage_base"], d["usage_sin_ausentes"], d["titular"], d["defensor_rival"]), (28.0, 31.5, True, "Rudy Gobert"))
        self.assertNotIn("titular_confirmado", d)

    def test_archivo_de_otra_fecha_se_ignora_y_avisa(self):
        ctx, av = O.cargar_contexto(self._json("2026-12-03"), FECHA)
        self.assertEqual(ctx, {})
        self.assertIn("es del 2026-12-03", av[0])

    def test_csv_y_archivo_roto(self):
        ruta = os.path.join(self.dir.name, "contexto.csv")
        with open(ruta, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["fecha", "jugador", "titular", "usage_base", "usage_sin_ausentes", "defensor_rival"])
            w.writerow([FECHA, "Joel Embiid", "si", "35.0", "38.0", ""])
        ctx, _ = O.cargar_contexto(ruta, FECHA)
        self.assertEqual((ctx["joel embiid"]["titular"], ctx["joel embiid"]["usage_sin_ausentes"]), (True, 38.0))
        roto = os.path.join(self.dir.name, "roto.json")
        with open(roto, "w") as f:
            f.write("{no es json")
        self.assertIn("No se pudo leer", O.cargar_contexto(roto, FECHA)[1][0])

    def test_la_correccion_manual_pisa_a_lo_calculado_en_el_flujo_completo(self):
        op = escenario(ctx={"usage_base": 28.0, "usage_sin_ausentes": 31.5})
        f = op["filas"][0]
        self.assertAlmostEqual(f["usage_cambio"], 3.5)
        self.assertEqual(f["usage_base"], 28.0)
        self.assertAlmostEqual(f["mult_usage"], 1 + 0.5 * 3.5 / 28.0)

    def test_la_plantilla_es_opcional_y_no_se_usa_sola(self):
        raiz = os.path.join(os.path.dirname(__file__), "..")
        with open(os.path.join(raiz, "contexto_jugadores.ejemplo.json"), encoding="utf-8") as f:
            datos = json.load(f)
        self.assertEqual(datos["fecha"], "AAAA-MM-DD")
        self.assertIn("OPCIONAL", " ".join(datos["_ayuda"]))


# ============================================================================================== PASO 5: REGISTRO
class TestRegistro(BaseConDB):
    def _op(self, **kw):
        return escenario(draftea={"lebron james": {"player_points": [{"linea": 22.0, "precio": 2.1}]}}, **kw)

    def test_registra_con_los_nombres_de_columna_existentes(self):
        op = self._op()
        self.assertEqual(O.registrar(op), len(op["filas"]))
        conn = pick_log._conectar()
        filas = [dict(r) for r in conn.execute("SELECT * FROM oportunidades_contexto")]
        cols_picks = {r[1] for r in conn.execute("PRAGMA table_info(picks)")}
        cols_lineas = {r[1] for r in conn.execute("PRAGMA table_info(lineas)")}
        conn.close()
        for c in ("linea", "precio", "resultado"):
            self.assertIn(c, filas[0])
            self.assertIn(c, cols_picks)
        for c in ("minutos_proy", "minutos_real", "valor_real"):
            self.assertIn(c, filas[0])
            self.assertIn(c, cols_lineas)
        for c in ("usage_cambio", "mult_rival", "proy_base", "proy_final", "lado", "faltas36", "titular"):
            self.assertIn(c, filas[0])
        self.assertNotIn("min_proy", filas[0])                           # nada con el nombre viejo
        self.assertTrue(all(f["valor_real"] is None and f["minutos_real"] is None for f in filas))
        self.assertEqual(sorted(f["fuente"] for f in filas), ["casino", "draftea"])

    def test_un_nuevo_analisis_reemplaza_lo_pendiente_del_mismo_partido(self):
        O.registrar(self._op())
        O.registrar(self._op())
        conn = pick_log._conectar()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM oportunidades_contexto").fetchone()[0], 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM picks").fetchone()[0], 0)
        conn.close()

    def test_sin_filas_no_escribe_nada(self):
        self.assertEqual(O.registrar({"filas": []}), 0)
        self.assertEqual(O.registrar(None), 0)


class TestMigracion(BaseConDB):
    def test_agrega_columnas_a_partidos_y_a_una_tabla_anterior_sin_borrar_nada_y_con_copia(self):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        conn.execute(pick_log.SCHEMA)
        conn.execute(pick_log.SCHEMA_LINEAS)
        conn.execute(pick_log.SCHEMA_PARTIDOS)
        conn.execute("CREATE TABLE oportunidades_contexto (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, away TEXT, home TEXT, "
                     "jugador TEXT NOT NULL, mercado TEXT NOT NULL, lado TEXT NOT NULL, linea REAL, cuota REAL, min_proy REAL, real REAL, "
                     "resultado TEXT)")
        with conn:
            conn.execute("INSERT INTO partidos (fecha, away, home, pts_local_real, pts_visitante_real) VALUES ('2026-12-01','LAL','NOP',120,110)")
            conn.execute("INSERT INTO oportunidades_contexto (fecha, away, home, jugador, mercado, lado, linea, cuota, min_proy) "
                         "VALUES ('2026-12-01','LAL','NOP','X','player_points','over',17.5,1.8,33)")
            conn.execute("INSERT INTO picks (fecha, away, home, equipo, jugador, mercado, direccion, fuente, linea) "
                         "VALUES ('2026-12-01','LAL','NOP','LAL','X','player_points','OVER','Oficial',17.5)")
        conn.close()
        for _ in range(2):                                              # dos veces: sin error
            pick_log._conectar().close()
        c = sqlite3.connect(self.db)
        c.row_factory = sqlite3.Row
        pcols = {r[1] for r in c.execute("PRAGMA table_info(partidos)")}
        ocols = {r[1] for r in c.execute("PRAGMA table_info(oportunidades_contexto)")}
        for n in ("tov_local_real", "tov_visitante_real", "fta_local_real", "fta_visitante_real"):
            self.assertIn(n, pcols)
        for n in ("precio", "minutos_proy", "minutos_real", "valor_real", "usage_cambio", "proy_final", "titular"):
            self.assertIn(n, ocols)
        self.assertIn("min_proy", ocols)                                 # lo viejo se conserva
        fila = dict(c.execute("SELECT * FROM partidos").fetchone())
        self.assertEqual((fila["pts_local_real"], fila["pts_visitante_real"], fila["tov_local_real"]), (120, 110, None))
        self.assertEqual(c.execute("SELECT cuota, min_proy FROM oportunidades_contexto").fetchone()[:], (1.8, 33.0))
        c.close()
        self.assertTrue(os.path.exists(f"{self.db}.bak_{date.today():%Y%m%d}"))


# ============================================================================================== PASO 6: CALIFICACIÓN
RES_DIA = pd.DataFrame([
    {"GAME_ID": "1", "TEAM_ABBREVIATION": "NOP", "MATCHUP": "NOP vs. LAL", "PTS": 123, "TOV": 15, "FTA": 29},
    {"GAME_ID": "1", "TEAM_ABBREVIATION": "LAL", "MATCHUP": "LAL @ NOP", "PTS": 129, "TOV": 15, "FTA": 31},
    {"GAME_ID": "2", "TEAM_ABBREVIATION": "BOS", "MATCHUP": "BOS vs. CHA", "PTS": 110, "TOV": 11, "FTA": 20},
    {"GAME_ID": "2", "TEAM_ABBREVIATION": "CHA", "MATCHUP": "CHA @ BOS", "PTS": 100, "TOV": 14, "FTA": 24}])


class FetchCalificar(FetchFalso):
    def __init__(self, resultados=None, falla_resultados=False, **kw):
        super().__init__(**kw)
        self.resultados, self.falla_resultados = resultados, falla_resultados

    def resultados_dia(self, fecha, season):
        if self.falla_resultados:
            raise ConnectionError("sin red")
        return O.parsear_resultados_dia(RES_DIA, fecha)


class TestCalificar(BaseConDB):
    def _guardar(self, dias_atras=1, **kw):
        f = (date.today() - timedelta(days=dias_atras)).isoformat()
        op = escenario(draftea={"lebron james": {"player_points": [{"linea": 22.0, "precio": 2.1}]}}, **kw)
        for fila_ in op["filas"]:
            fila_["fecha"], fila_["away"], fila_["home"] = f, "LAL", "NOP"
        O.registrar(op)
        conn = pick_log._conectar()
        with conn:
            conn.execute("INSERT INTO partidos (fecha, away, home) VALUES (?, 'LAL', 'NOP')", (f,))
        conn.close()
        return f, pd.Timestamp(f)

    def _log_dia(self, dia, minutos=35.0, pts=24.0):
        return pd.DataFrame([fila(dia, "G", minutos, pts), fila(dia - pd.Timedelta(days=2), "G0", 30.0, 20.0)])

    def test_parsea_resultados_del_dia(self):
        j = O.parsear_resultados_dia(RES_DIA, "2026-12-03")
        self.assertEqual(len(j), 2)
        nop = next(x for x in j if x["home"] == "NOP")
        self.assertEqual((nop["away"], nop["pts_local"], nop["pts_visitante"], nop["tov_local"], nop["fta_visitante"]), ("LAL", 123, 129, 15, 31))
        self.assertEqual(O.parsear_resultados_dia(pd.DataFrame(), "2026-12-03"), [])
        self.assertEqual(O.parsear_resultados_dia(RES_DIA.iloc[:3], "2026-12-03")[0]["home"], "NOP")      # partido incompleto se descarta

    def test_guarda_marcador_perdidas_y_tiros_libres_solo_de_partidos_registrados(self):
        f, _ = self._guardar()
        ok, sin = O.guardar_resultados_partidos(O.parsear_resultados_dia(RES_DIA, f))
        self.assertEqual((ok, sin), (1, [("CHA", "BOS")]))
        conn = pick_log._conectar()
        p = dict(conn.execute("SELECT * FROM partidos").fetchone())
        conn.close()
        self.assertEqual((p["pts_local_real"], p["pts_visitante_real"], p["tov_local_real"], p["tov_visitante_real"],
                          p["fta_local_real"], p["fta_visitante_real"]), (123, 129, 15, 15, 29, 31))

    def test_rellena_valor_real_minutos_real_y_califica(self):
        f, dia = self._guardar()
        n = O.rellenar_resultados(fetch=FetchFalso(logs={1: self._log_dia(dia)}))
        self.assertEqual(n, 2)
        conn = pick_log._conectar()
        filas = {r["fuente"]: dict(r) for r in conn.execute("SELECT * FROM oportunidades_contexto")}
        conn.close()
        self.assertEqual((filas["casino"]["valor_real"], filas["casino"]["minutos_real"], filas["casino"]["resultado"]), (24.0, 35.0, "WIN"))
        self.assertEqual(filas["draftea"]["resultado"], "WIN")
        self.assertEqual(O.rellenar_resultados(fetch=FetchFalso(logs={1: self._log_dia(dia)})), 0)       # idempotente

    def test_sin_fila_pendiente_y_luego_nj(self):
        f, dia = self._guardar(1)
        viejo = pd.DataFrame([fila(dia - pd.Timedelta(days=3), "G", 30.0, 20.0)])
        self.assertEqual(O.rellenar_resultados(fetch=FetchFalso(logs={1: viejo})), 0)
        posterior = pd.DataFrame([fila(dia + pd.Timedelta(days=1), "G", 30.0, 20.0)])
        self.assertEqual(O.rellenar_resultados(fetch=FetchFalso(logs={1: posterior})), 2)
        conn = pick_log._conectar()
        r = dict(conn.execute("SELECT * FROM oportunidades_contexto LIMIT 1").fetchone())
        conn.close()
        self.assertEqual((r["resultado"], r["valor_real"], r["minutos_real"]), ("NJ", 0.0, 0.0))

    def test_hoy_no_se_rellena_y_tres_dias_sin_fila_es_nj(self):
        self._guardar(0)
        self.assertEqual(O.rellenar_resultados(fetch=FetchFalso(logs={1: pd.DataFrame()})), 0)

    def test_calificar_hace_todo_y_trae_el_informe(self):
        f, dia = self._guardar()
        c = O.calificar(fetch=FetchCalificar(logs={1: self._log_dia(dia)}))
        self.assertEqual(c["fecha"], f)
        self.assertEqual((c["partidos_descargados"], c["partidos_guardados"], c["jugadas"], c["avisos"]), (2, 1, 2, []))
        self.assertIn("VALIDACIÓN DE OPORTUNIDADES POR CONTEXTO", c["informe"])
        t = O.texto_calificacion(c)
        self.assertIn(f"CALIFICACIÓN DEL {f}", t)
        self.assertIn("CHA@BOS", t)
        self.assertIn("NO se sugiere cambiar ningún peso", t)             # muestra insuficiente (< 200 filas por tipo)

    def test_calificar_con_fecha_explicita(self):
        f, dia = self._guardar(3)
        c = O.calificar(fecha=f, fetch=FetchCalificar(logs={1: self._log_dia(dia)}))
        self.assertEqual(c["fecha"], f)

    def test_si_nba_api_falla_en_un_paso_avisa_y_sigue_con_el_resto(self):
        f, dia = self._guardar()
        c = O.calificar(fetch=FetchCalificar(logs={1: self._log_dia(dia)}, falla_resultados=True))
        self.assertTrue(any("resultados de los partidos" in a for a in c["avisos"]))
        self.assertEqual(c["jugadas"], 2)                                  # las jugadas se calificaron igual
        self.assertIn("VALIDACIÓN", c["informe"])

    def _fila_v(self, mercado="player_points", lado="over", real=22.0, marcada=1, resultado="WIN", minutos_real=33.0, mult_usage=1.1,
                mult_rival=1.05, proy_base=20.0, principal=1):
        return {"fecha": "2026-12-01", "away": "A", "home": "B", "equipo": "A", "jugador": f"J{id(object())}", "jugador_id": 1,
                "mercado": mercado, "lado": lado, "fuente": "casino", "linea": 17.5, "precio": 1.9, "minutos_proy": 33.0,
                "minutos_real": minutos_real, "mult_usage": mult_usage, "mult_rival": mult_rival, "proy_base": proy_base, "proy_ajustada": 1.0,
                "proy_final": 1.0, "k": 0.0, "marcada": marcada, "principal": principal, "valor_real": real, "resultado": resultado}

    def _insertar(self, filas):
        conn = pick_log._conectar()
        with conn:
            for f in filas:
                conn.execute(f"INSERT INTO oportunidades_contexto ({', '.join(f)}) VALUES ({', '.join('?' * len(f))})", tuple(f.values()))
        conn.close()

    def test_validar_mide_aciertos_minutos_y_pendientes(self):
        filas = []
        for i in range(40):
            usage = 1.0 + 0.02 * (i % 5)
            rival = 1.0 + 0.01 * ((i // 5) % 4 - 1.5)
            proy_u = 20.0 * usage
            real = 20.0 + (proy_u - 20.0) + (proy_u * rival - proy_u)
            filas.append(self._fila_v(real=real, mult_usage=usage, mult_rival=rival, minutos_real=31.0 + (i % 3),
                                      resultado="WIN" if i % 4 else "LOSS"))
        self._insertar(filas)
        t = O.validar()["tipos"][("player_points", "over")]
        self.assertEqual((t["filas"], t["marcadas"]), (40, 40))
        self.assertAlmostEqual(t["pct"], 0.75)
        self.assertAlmostEqual(t["pend_usage"][0], 1.0, places=6)
        self.assertAlmostEqual(t["pend_rival"][0], 1.0, places=6)
        self.assertAlmostEqual(t["min_error_medio"], sum(31.0 + (i % 3) for i in range(40)) / 40 - 33.0, places=9)
        self.assertFalse(t["suficiente"])
        self.assertIn("NO se sugiere cambiar ningún peso", O.texto_validacion(O.validar()))

    def test_validar_excluye_nj_pendientes_y_filas_no_principales_y_separa_lados(self):
        with mock.patch.object(P, "OPORT_MIN_FILAS_VALIDAR", 5):
            self._insertar([self._fila_v() for _ in range(6)] + [self._fila_v(lado="under", resultado="LOSS") for _ in range(3)]
                           + [self._fila_v(resultado="NJ", real=0.0, minutos_real=0.0), self._fila_v(resultado=None, real=None, minutos_real=None),
                              self._fila_v(principal=0)])
            v = O.validar()
        self.assertEqual((v["n"], v["nj"], v["pendientes"]), (9, 1, 1))
        self.assertTrue(v["tipos"][("player_points", "over")]["suficiente"])
        self.assertFalse(v["tipos"][("player_points", "under")]["suficiente"])
        self.assertEqual(v["tipos"][("player_points", "under")]["aciertos"], 0)

    def test_validar_sin_datos_y_pendiente_sin_variacion(self):
        self.assertIn("Aún no hay filas con resultado", O.texto_validacion(O.validar()))
        self.assertEqual(O._pendiente([1, 1, 1, 1], [1, 2, 3, 4]), (None, None))
        self.assertAlmostEqual(O._pendiente([1, 2, 3, 4, 5], [2, 4, 6, 8, 10])[0], 2.0)


# ============================================================================================== COMANDOS DE main_engine
def _engine_patches(main_engine, res, **extra):
    base = [mock.patch.object(sys, "argv", ["main_engine.py", FECHA]),
            mock.patch.object(main_engine, "get_daily_games", return_value=[JUEGO]),
            mock.patch.object(main_engine, "cargar_reporte", return_value=({}, None)),
            mock.patch.object(main_engine, "resumen_resoluciones", return_value=[]),
            mock.patch.object(main_engine, "analizar_partido", return_value=res),
            mock.patch.object(main_engine, "a_texto", return_value="TEXTO"),
            mock.patch.object(main_engine, "registrar_lineas", return_value=0),
            mock.patch.object(main_engine, "registrar_partido", return_value=False),
            mock.patch.object(main_engine, "estimar_cierre", return_value=(0, 0)),
            mock.patch("calibrar_k.regenerar_si_corresponde", return_value=("vigente", "")),
            mock.patch("builtins.input", side_effect=["1", ""])]
    return base + list(extra.values())


class TestEnElMotor(BaseConDB):
    def _correr(self, res, **extra):
        import main_engine
        salida = io.StringIO()
        from contextlib import ExitStack
        with ExitStack() as st:
            for p in _engine_patches(main_engine, res, **{k: v(main_engine) if callable(v) else v for k, v in extra.items()}):
                st.enter_context(p)
            st.enter_context(redirect_stdout(salida))
            main_engine.main()
        return salida.getvalue()

    def test_imprime_el_bloque_y_guarda_las_filas(self):
        import main_engine
        res = {"picks": [], "picks_partido": [], "descartados": [], "alternativas": [], "lineas": [linea()], "avisos": [], "lesiones": [AUSENTE]}
        op = escenario()
        t = self._correr(res, a=lambda m: mock.patch.object(m.oportunidades_contexto, "analizar", return_value=op),
                         b=lambda m: mock.patch.object(m.oportunidades_contexto, "rellenar_resultados", return_value=3))
        self.assertIn("3 oportunidades por contexto de días anteriores rellenadas", t)
        self.assertIn("python main_engine.py calificar", t)
        self.assertIn("OPORTUNIDADES POR CONTEXTO DE JUGADOR", t)
        self.assertIn("LeBron James", t)
        self.assertIn("filas de oportunidades por contexto guardadas", t)
        conn = pick_log._conectar()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM oportunidades_contexto").fetchone()[0], len(op["filas"]))
        conn.close()

    def test_sin_oportunidades_imprime_el_mensaje_en_el_motor(self):
        res = {"picks": [], "picks_partido": [], "descartados": [], "alternativas": [], "lineas": [], "avisos": []}
        op = escenario(lineas=[linea(minutos=20.0)])
        t = self._correr(res, a=lambda m: mock.patch.object(m.oportunidades_contexto, "analizar", return_value=op),
                         b=lambda m: mock.patch.object(m.oportunidades_contexto, "rellenar_resultados", return_value=0))
        self.assertIn("sin oportunidades hoy", t)

    def test_un_fallo_del_modulo_no_tumba_el_analisis(self):
        res = {"picks": [], "picks_partido": [], "lineas": [], "descartados": [], "alternativas": []}
        t = self._correr(res, a=lambda m: mock.patch.object(m.oportunidades_contexto, "analizar", side_effect=RuntimeError("boom")),
                         b=lambda m: mock.patch.object(m.oportunidades_contexto, "rellenar_resultados", side_effect=RuntimeError("boom")))
        self.assertIn("No se pudo calcular las oportunidades por contexto", t)
        self.assertIn("No se pudieron rellenar los resultados de oportunidades", t)
        self.assertIn("TEXTO", t)

    def test_apagado_el_motor_no_llama_al_modulo(self):
        res = {"picks": [], "picks_partido": [], "lineas": [], "descartados": [], "alternativas": []}
        llamado = mock.Mock()
        self._correr(res, a=lambda m: mock.patch.multiple(m.P, OPORT_CONTEXTO=False),
                     b=lambda m: mock.patch.object(m.oportunidades_contexto, "analizar", llamado),
                     c=lambda m: mock.patch.object(m.oportunidades_contexto, "rellenar_resultados", llamado))
        llamado.assert_not_called()

    def test_comando_calificar(self):
        import main_engine
        c = {"fecha": "2026-12-03", "avisos": [], "partidos_guardados": 5, "partidos_sin_registro": [], "jugadas": 7,
             "partidos_descargados": 9, "informe": "INFORME DE PRUEBA"}
        salida = io.StringIO()
        with mock.patch.object(sys, "argv", ["main_engine.py", "calificar"]), \
             mock.patch.object(main_engine.oportunidades_contexto, "calificar", return_value=c) as cal, \
             mock.patch.object(main_engine, "get_daily_games") as juegos, redirect_stdout(salida):
            main_engine.main()
        cal.assert_called_once_with(None)
        juegos.assert_not_called()                                         # no corre el análisis de partidos
        t = salida.getvalue()
        self.assertIn("CALIFICACIÓN DEL 2026-12-03", t)
        self.assertIn("Jugadas rellenadas y calificadas: 7", t)
        self.assertIn("INFORME DE PRUEBA", t)

    def test_comando_calificar_con_fecha_y_fecha_invalida(self):
        import main_engine
        with mock.patch.object(sys, "argv", ["main_engine.py", "calificar", "2026-11-30"]), \
             mock.patch.object(main_engine.oportunidades_contexto, "calificar",
                               return_value={"fecha": "2026-11-30", "avisos": [], "partidos_guardados": 0, "partidos_sin_registro": [],
                                             "jugadas": 0, "partidos_descargados": 0}) as cal, redirect_stdout(io.StringIO()):
            main_engine.main()
        cal.assert_called_once_with("2026-11-30")
        with mock.patch.object(sys, "argv", ["main_engine.py", "calificar", "ayer"]), self.assertRaises(SystemExit):
            main_engine.main()


if __name__ == "__main__":
    unittest.main()
