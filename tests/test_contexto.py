"""
Pruebas del tipo de juego, las lesiones de equipo, el on/off, la migración de picks.db y el formato.
Sin red. Reutiliza los datos sintéticos de test_modelo.py.

    python -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock
import pandas as pd
import test_modelo as TM            # instala los stubs de nba_api y el sys.path
import contexto
import engine
import fetch_data
import formato
from sin_calibracion import sin_red
import injury_report
import parametros as P
import pick_log
import team_metrics
from projection import proyectar_jugador
from utils import normalizar_nombre

FECHA = "2026-11-10"


def _log(minutos=34, pts=30, n=20, dias_desde_ultimo=2, fecha=FECHA):
    """Game log sintético con las columnas que necesita el Game Score."""
    ultimo = pd.Timestamp(fecha) - pd.Timedelta(days=dias_desde_ultimo + 1)
    return pd.DataFrame({
        "GAME_DATE": [ultimo - pd.Timedelta(days=2 * i) for i in range(n)],
        "MATCHUP": ["LAL vs. GSW"] * n, "MIN": [float(minutos)] * n, "PF": [2.0] * n,
        "PTS": [float(pts)] * n, "REB": [7.0] * n, "AST": [6.0] * n, "STL": [1.0] * n,
        "BLK": [1.0] * n, "TOV": [3.0] * n, "FGM": [11.0] * n, "FGA": [22.0] * n,
        "FTM": [5.0] * n, "FTA": [6.0] * n, "OREB": [1.0] * n, "DREB": [6.0] * n,
    })


class TestTipoJuego(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(os.environ, {"TIPO_JUEGO": ""})
        p.start()
        self.addCleanup(p.stop)

    def test_detecta_por_id(self):
        for gid, esperado in (("0022600001", "regular"), ("0042500001", "playoffs"), ("0052500001", "play-in")):
            self.assertEqual(contexto.detectar_tipo({"gameId": gid}), (esperado, "id"))

    def test_sin_id_se_asume_regular(self):
        self.assertEqual(contexto.detectar_tipo({}), ("regular", "supuesto"))

    def test_forzado(self):
        with mock.patch.object(P, "TIPO_JUEGO_FORZADO", "playoffs"):
            self.assertEqual(contexto.detectar_tipo({}), ("playoffs", "forzado"))
        with mock.patch.dict(os.environ, {"TIPO_JUEGO": "play-in"}):
            self.assertEqual(contexto.detectar_tipo({}), ("play-in", "forzado"))

    def test_interruptor_apagado_es_neutro(self):
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", False):
            cfg = contexto.obtener("playoffs")
            self.assertEqual(cfg["ritmo_mult"], 1.0)
            self.assertEqual(cfg["min_mult_titular"], 1.0)
            self.assertFalse(contexto.hay_ajustes("playoffs"))

    def test_interruptor_encendido_aplica_playoffs(self):
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", True):
            cfg = contexto.obtener("playoffs")
            self.assertLess(cfg["ritmo_mult"], 1.0)
            self.assertGreater(cfg["min_mult_titular"], 1.0)
            self.assertTrue(contexto.hay_ajustes("playoffs"))
            self.assertFalse(contexto.hay_ajustes("regular"))


class TestImpactoLesiones(unittest.TestCase):
    def test_estrella_pesa_mas_que_rotacion(self):
        estrella, _ = contexto.perdida_por_lesiones([("A", "OUT", _log(36, 30))], FECHA)
        rotacion, _ = contexto.perdida_por_lesiones([("B", "OUT", _log(15, 4))], FECHA)
        self.assertTrue(2.5 < estrella <= P.LESION_TOPE_JUGADOR)
        self.assertLess(rotacion, 0.5)

    def test_questionable_vale_la_mitad(self):
        out, _ = contexto.perdida_por_lesiones([("A", "OUT", _log(36, 30))], FECHA)
        q, _ = contexto.perdida_por_lesiones([("A", "QUESTIONABLE", _log(36, 30))], FECHA)
        self.assertAlmostEqual(q, out / 2, places=6)

    def test_ausencia_larga_se_ignora(self):
        p, _ = contexto.perdida_por_lesiones([("A", "OUT", _log(36, 30, dias_desde_ultimo=40))], FECHA)
        self.assertEqual(p, 0.0)

    def test_tope_por_equipo(self):
        items = [(f"J{i}", "OUT", _log(36, 40)) for i in range(5)]
        total, _ = contexto.perdida_por_lesiones(items, FECHA)
        self.assertEqual(total, P.LESION_TOPE_EQUIPO)

    def test_marcador_baja_al_perder_estrella(self):
        base = team_metrics.proyectar_marcador(99, 99, 115, 115, 115, 115)
        sin = team_metrics.proyectar_marcador(99, 99, 115, 115, 115, 115, perdida_local=4.0)
        self.assertAlmostEqual(base["margen_local"] - sin["margen_local"], 4.0, places=1)
        self.assertLess(sin["total"], base["total"])

    def test_pace_mult_baja_el_total_pero_no_la_etiqueta_de_ritmo(self):
        base = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115)
        lento = team_metrics.proyectar_marcador(100, 100, 115, 115, 115, 115, pace_mult=0.97)
        self.assertLess(lento["total"], base["total"])
        self.assertEqual(lento["pace_juego"], base["pace_juego"])

    def test_onoff_reemplaza_al_proxy(self):
        onoff = {7: {"min": 1500.0, "diff": 8.0}}
        with mock.patch.object(P, "USAR_ONOFF", True):
            perdida, det = contexto.perdida_por_lesiones([("A", "OUT", _log(36, 30), 7)], FECHA, onoff)
        # 8 * (1500/2000) * (36/48) * 0.5 = 2.25
        self.assertAlmostEqual(perdida, 2.25, places=2)
        self.assertEqual(det[0]["metodo"], "on/off")

    def test_onoff_apagado_usa_proxy(self):
        onoff = {7: {"min": 1500.0, "diff": 8.0}}
        with mock.patch.object(P, "USAR_ONOFF", False):
            perdida, det = contexto.perdida_por_lesiones([("A", "OUT", _log(36, 30), 7)], FECHA, onoff)
        self.assertEqual(det[0]["metodo"], "proxy")
        self.assertGreater(perdida, 2.5)


class TestProyeccionContexto(unittest.TestCase):
    def _proy(self, ctx, **kw):
        return proyectar_jugador(_log(34, 25), "player_points", FECHA, "GSW", True, ctx_tipo=ctx, **kw)

    def test_neutro_equivale_a_sin_contexto(self):
        self.assertEqual(self._proy(None)["media"], self._proy(contexto.obtener("regular"))["media"])

    def test_playoffs_sube_minutos_de_titular(self):
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", True):
            po = self._proy(contexto.obtener("playoffs"))
        self.assertGreater(po["minutos_proy"], self._proy(None)["minutos_proy"])
        self.assertTrue(any("Playoffs" in f for f in po["flags"]))

    def test_playoffs_penaliza_menos_el_blowout(self):
        normal = self._proy(None, spread_abs=16, es_favorito=True)
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", True):
            po = self._proy(contexto.obtener("playoffs"), spread_abs=16, es_favorito=True)
        # a pesar de que playoffs sube minutos de titular, el recorte por blowout es menor
        self.assertGreater(po["minutos_proy"], normal["minutos_proy"])

    def test_banca_pierde_minutos_en_playoffs(self):
        banca = _log(14, 6)
        base = proyectar_jugador(banca, "player_points", FECHA, "GSW", True)
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", True):
            po = proyectar_jugador(banca, "player_points", FECHA, "GSW", True,
                                   ctx_tipo=contexto.obtener("playoffs"))
        self.assertLess(po["minutos_proy"], base["minutos_proy"])


# ---------------------------------------------------------------------------
# Motor completo
# ---------------------------------------------------------------------------
def _df_con_gamescore(**kw):
    df = TM.hacer_df(fecha_juego=TM.FECHA_PARTIDO, **kw)
    df["FGM"] = df["FGA"] * 0.5
    df["FTM"], df["FTA"], df["OREB"], df["TOV"] = 4.0, 5.0, 1.0, 2.0
    df["DREB"] = df["REB"] - 1.0
    return df


@sin_red()
class TestMotorContexto(unittest.TestCase):
    def aplicar(self, reporte=None, juego_extra=None):
        dfs = {pid: _df_con_gamescore(**kw) for _, (pid, _, kw) in TM.JUGADORES.items()}
        ids = {normalizar_nombre(n): pid for n, (pid, _, _) in TM.JUGADORES.items()}
        rosters = {eq: [{"nombre": n, "estatus": "ACTIVE"} for n, (_, e, _) in TM.JUGADORES.items() if e == eq]
                   for eq in (1, 2)}
        metricas = {1: (112.0, 114.0, 99.0), 2: (118.0, 116.0, 101.0)}
        ctx = {"def_media": 115.0, "def_std": 3.0, "off_media": 115.0, "pace_media": 100.0, "pace_std": 1.5}
        parches = [
            mock.patch.dict(os.environ, {"TIPO_JUEGO": ""}),
            mock.patch.object(engine, "obtener_lineas_partido", return_value=TM.lineas_casino_falsas()),
            mock.patch.object(engine, "contexto_liga", return_value=ctx),
            mock.patch.object(engine, "evaluar_defensa_equipo", side_effect=lambda i, a, s: metricas[i]),
            mock.patch.object(engine, "evaluar_debilidad_defensiva",
                              return_value=("PERÍMETRO DÉBIL", {"2p_pct": 55.0, "3p_pct": 38.0})),
            mock.patch.object(engine, "get_team_roster", side_effect=lambda i, season=None: rosters[i]),
            mock.patch.object(engine, "get_player_id", side_effect=lambda n: ids.get(normalizar_nombre(n))),
            mock.patch.object(engine, "get_gamelog_extendido",
                              side_effect=lambda pid, f, s, **kw: dfs[pid]),
            mock.patch.object(engine, "cargar_limites", return_value={}),
            mock.patch.object(engine, "cargar_partidos", return_value={}),
            mock.patch.object(engine, "cargar_reporte",
                              return_value=({normalizar_nombre(k): v for k, v in (reporte or {}).items()},
                                            "2026-01-09 20:00")),
            mock.patch.object(engine, "cargar_draftea", return_value={}),
        ]
        for p in parches:
            p.start()
            self.addCleanup(p.stop)
        return {**TM.JUEGO, **(juego_extra or {})}

    def test_regular_por_defecto_y_sin_factores(self):
        juego = self.aplicar()
        res = engine.analizar_partido(juego, TM.FECHA_PARTIDO, "2025-26")
        self.assertEqual(res["tipo_juego"], "regular")
        self.assertEqual(res["factores_activos"], [])
        self.assertEqual(res["impacto_equipo"], {})

    def test_detecta_playoffs_por_id_y_marca_el_factor(self):
        juego = self.aplicar(juego_extra={"gameId": "0042500101"})
        with mock.patch.object(P, "USAR_CONTEXTO_TIPO_JUEGO", True):
            res = engine.analizar_partido(juego, TM.FECHA_PARTIDO, "2025-26")
        self.assertEqual(res["tipo_juego"], "playoffs")
        self.assertIn("tipo_juego:playoffs", res["factores_activos"])
        self.assertIn("Tipo de juego: playoffs", res["contexto"])

    def test_lesiones_de_equipo_bajan_el_margen_local(self):
        juego = self.aplicar(reporte={"Home Star": "OUT"})
        base = team_metrics.proyectar_marcador(101.0, 99.0, 116.0, 114.0, 118.0, 112.0)["margen_local"]
        with mock.patch.object(P, "USAR_LESIONES_EQUIPO", False), mock.patch.object(P, "MARCADOR_CON_BAJAS", False):
            apagado = engine.analizar_partido(juego, TM.FECHA_PARTIDO, "2025-26")
        self.assertAlmostEqual(apagado["proyeccion"]["margen_local"], base, places=1)
        self.assertEqual(apagado["factores_activos"], [])

        with mock.patch.object(P, "USAR_LESIONES_EQUIPO", True):
            res = engine.analizar_partido(juego, TM.FECHA_PARTIDO, "2025-26")
        self.assertLess(res["proyeccion"]["margen_local"], base - 3.0)
        self.assertIn("lesiones_equipo", res["factores_activos"])
        self.assertIn("LAL", res["impacto_equipo"])
        self.assertEqual(res["impacto_equipo"]["LAL"]["detalle"][0]["jugador"], "Home Star")
        self.assertIn("IMPACTO DE LESIONES", formato.a_texto(res))


# ---------------------------------------------------------------------------
class TestLesionesPorEquipo(unittest.TestCase):
    def test_lesionados_del_roster(self):
        roster = [{"nombre": "Luka Dončić"}, {"nombre": "Otro Jugador"}, {"nombre": "Tercero"}]
        reporte = {normalizar_nombre("Luka Doncic"): "OUT", normalizar_nombre("Tercero"): "QUESTIONABLE"}
        self.assertEqual(injury_report.lesionados_del_roster(roster, reporte),
                         [("Luka Dončić", "OUT"), ("Tercero", "QUESTIONABLE")])


class TestOnOff(unittest.TestCase):
    def test_parsear_onoff(self):
        df = pd.DataFrame({
            "VS_PLAYER_ID": [1, 1, 2, 3], "COURT_STATUS": ["On", "Off", "On", "Off"],
            "MIN": [1800.0, 1200.0, 900.0, 800.0], "NET_RATING": [6.0, -2.0, 3.0, 1.0]})
        r = fetch_data._parsear_onoff(df)
        self.assertEqual(r, {1: {"min": 1800.0, "diff": 8.0}})     # 2 y 3 no tienen ambos lados
        self.assertEqual(fetch_data._parsear_onoff(pd.DataFrame()), {})


# ---------------------------------------------------------------------------
class TestPickLogFactores(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        self.tmp.close()
        os.unlink(self.tmp.name)
        p = mock.patch.object(pick_log, "DB_PATH", self.tmp.name)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(lambda: os.path.exists(self.tmp.name) and os.unlink(self.tmp.name))

    def consultar(self, sql):
        conn = sqlite3.connect(self.tmp.name)
        conn.row_factory = sqlite3.Row
        filas = conn.execute(sql).fetchall()
        conn.close()
        return filas

    def test_migra_db_antigua_sin_perder_registros(self):
        conn = sqlite3.connect(self.tmp.name)
        conn.execute("""CREATE TABLE picks (id INTEGER PRIMARY KEY AUTOINCREMENT, creado TEXT, fecha TEXT NOT NULL,
            away TEXT, home TEXT, equipo TEXT, jugador TEXT NOT NULL, jugador_id INTEGER, mercado TEXT NOT NULL,
            direccion TEXT NOT NULL, fuente TEXT NOT NULL, linea REAL NOT NULL, precio REAL, proyeccion REAL,
            sigma REAL, prob_modelo REAL, prob_justa REAL, prob_final REAL, edge REAL, ev REAL,
            resultado TEXT, valor_real REAL, linea_cierre REAL, clv REAL)""")
        conn.execute("INSERT INTO picks (fecha, jugador, mercado, direccion, fuente, linea, prob_final, resultado) "
                     "VALUES ('2026-01-01', 'Viejo', 'player_points', 'OVER', 'Oficial', 20.5, 0.6, 'WIN')")
        conn.commit()
        conn.close()

        pick_log.resumen_texto()    # abre la conexión y migra
        filas = self.consultar("SELECT jugador, resultado, tipo_juego, factores FROM picks")
        self.assertEqual(len(filas), 1)
        self.assertEqual((filas[0]["jugador"], filas[0]["resultado"]), ("Viejo", "WIN"))
        self.assertIsNone(filas[0]["tipo_juego"])
        self.assertIn("Total: 1", pick_log.resumen_texto())   # el resumen funciona con registros viejos

    def test_guarda_tipo_y_factores(self):
        pick = TM.pick_falso(flags=["Back-to-back"])
        res = {"fecha": "2026-01-10", "away": "GSW", "home": "LAL", "picks": [pick],
               "tipo_juego": "playoffs", "factores_activos": ["lesiones_equipo"]}
        pick_log.registrar_picks(res)
        f = self.consultar("SELECT tipo_juego, factores FROM picks")[0]
        self.assertEqual(f["tipo_juego"], "playoffs")
        self.assertEqual(json.loads(f["factores"]), ["lesiones_equipo", "Back-to-back"])

    def test_picks_sin_campos_nuevos_siguen_funcionando(self):
        pick_log.registrar_picks({"fecha": "2026-01-10", "away": "GSW", "home": "LAL",
                                  "picks": [TM.pick_falso()]})
        f = self.consultar("SELECT tipo_juego, factores FROM picks")[0]
        self.assertEqual(f["tipo_juego"], "regular")
        self.assertEqual(json.loads(f["factores"]), [])

    def test_resumen_por_tipo_y_factor(self):
        for tipo, fact, jugador in (("regular", [], "A"), ("playoffs", ["lesiones_equipo"], "B")):
            pick_log.registrar_picks({"fecha": "2026-01-10", "away": "X" + jugador, "home": "Y" + jugador,
                                      "picks": [TM.pick_falso(jugador=jugador, jugador_id=1, away="X" + jugador,
                                                              home="Y" + jugador)],
                                      "tipo_juego": tipo, "factores_activos": fact})
        conn = sqlite3.connect(self.tmp.name)
        conn.execute("UPDATE picks SET resultado='WIN'")
        conn.commit()
        conn.close()
        texto = pick_log.resumen_texto()
        self.assertIn("Por tipo de juego", texto)
        self.assertIn("playoffs", texto)
        self.assertIn("Por factor activo", texto)
        self.assertIn("lesiones_equipo", texto)


class TestFormatoContexto(unittest.TestCase):
    def test_titulo_con_tipo_e_impacto(self):
        res = {"away": "GSW", "home": "LAL", "fecha": "2026-05-01", "proyeccion": None, "picks_partido": [],
               "contexto": [], "equipos": {}, "lesiones": [], "picks": [], "parlays": {}, "avisos": [],
               "jugadores_analizados": 0, "tipo_juego": "playoffs",
               "impacto_equipo": {"LAL": {"perdida": 4.4, "detalle": [
                   {"jugador": "Home Star", "estatus": "OUT", "perdida": 4.4, "metodo": "proxy"}]}}}
        texto = formato.a_texto(res)
        self.assertIn("PLAYOFFS", texto.splitlines()[0])
        self.assertIn("Home Star (OUT) -4.4 [proxy]", texto)

    def test_regular_no_agrega_etiqueta(self):
        res = {"away": "GSW", "home": "LAL", "fecha": "2026-01-10", "proyeccion": None, "picks_partido": [],
               "contexto": [], "equipos": {}, "lesiones": [], "picks": [], "parlays": {}, "avisos": [],
               "jugadores_analizados": 0}
        self.assertNotIn("·", formato.a_texto(res).splitlines()[0])


if __name__ == "__main__":
    unittest.main()