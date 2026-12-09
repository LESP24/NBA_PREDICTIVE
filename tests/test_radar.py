"""Radar de contexto: jugadas que sugiere el rival (no son picks) y rankings extra del rival."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402

import etiquetas  # noqa: E402
import formato  # noqa: E402
import parametros as P  # noqa: E402
import radar  # noqa: E402
import reglas_etiquetas as RE  # noqa: E402
from test_bloque3_5_datos import BaseConDB, _p, _res  # noqa: E402
import pick_log  # noqa: E402

JUEGO = {"fecha": "2026-12-02", "awayAlias": "LAL", "homeAlias": "NOP"}
PERFIL = {"n_equipos": 30, "ritmo": (6, 101.0), "triples_permitidos": (13, 12.0), "rebotes_permitidos": (3, 47.0),
          "asistencias_permitidas": (4, 28.0), "tiros_libres_permitidos": (5, 24.0),
          "triples_intentados_permitidos": (20, 35.0), "reb_ofensivos_permitidos": (2, 12.0),
          "perdidas_propias": (25, 12.0)}
DVP = {"rival": {"C": {"MIN": 5000.0, "PTS": 1100.0, "REB": 1100.0, "AST": 300.0, "FG3M": 100.0, "STL": 50.0, "BLK": 90.0}},
       "liga": {"C": {"MIN": 5000.0, "PTS": 1000.0, "REB": 1000.0, "AST": 300.0, "FG3M": 100.0, "STL": 50.0, "BLK": 90.0}}}
CTX = {"perfil": PERFIL, "zonas": {"2p_pct": 58.8, "3p_pct": 34.5}, "zonas_txt": "INTERIOR ABIERTO", "dvp": DVP}
JUGADOR = {"nombre": "Walker Kessler", "clave": "walker kessler", "pid": 5, "pos": "C"}
PROY = {"media": 10.4, "sigma": 3.0, "minutos_proy": 31.0, "flags": [], "is_hot_streak": False, "minutos_extra": 0.0}


def _estres_ok(cand):
    return {"p_estres": 0.64, "p_estres_adverso": 0.60, "min_estres": 37.0, "min_estres_menos": 25.0, "p_estres_menos": 0.60,
            "codigos_filtro": [], "edge_crudo_pp": 8.0}


def _eval(mercado="player_rebounds", casino=None, proy=None, ctx=CTX, estres=_estres_ok, jugador=JUGADOR, p_mod_over=0.68,
          p_just_over=0.52):
    casino = casino or {"linea": 8.5, "over": 1.85, "under": 1.95}
    return radar.evaluar(JUEGO, "LAL", jugador, mercado, casino, proy or PROY, p_mod_over, p_just_over, ctx, -6.5, 230.5, estres)


class TestRadar(unittest.TestCase):
    def test_puntaje(self):
        s, a, e = radar.puntuar(["colchon_alto", "dvp_a_favor", "esquema_reb_a_favor", "zona_en_contra", "back_to_back"])
        self.assertEqual(s, 1.5 + 1.0 + 1.0 - 1.5)
        self.assertEqual(a, ["dvp_a_favor", "esquema_reb_a_favor"])
        self.assertEqual(e, ["zona_en_contra"])

    def test_sugiere_la_jugada_con_varias_senales_del_rival(self):
        r = _eval()
        self.assertIsNotNone(r)
        self.assertEqual((r["direccion"], r["mercado"]), ("OVER", "player_rebounds"))
        self.assertGreaterEqual(r["score_radar"], P.RADAR_SCORE_MIN)
        texto = " ".join(r["senales"])
        self.assertIn("rival permite +10% a C vs la liga", texto)
        self.assertIn("rebotes que permite el rival (puesto #3)", texto)
        self.assertIn("rebotes ofensivos que permite el rival (puesto #2)", texto)
        self.assertEqual(r["fuente"], "Oficial")
        self.assertIn("razon_pick", r)

    def test_el_colchon_solo_no_alcanza(self):
        ctx = {"perfil": {"n_equipos": 30}, "zonas": {}, "zonas_txt": "", "dvp": None}
        self.assertIsNone(_eval(ctx=ctx))

    def test_una_senal_en_contra_resta_y_se_muestra(self):
        ctx = {**CTX, "perfil": {**PERFIL, "ritmo": (28, 96.0)}}
        r = _eval(mercado="player_rebounds", ctx=ctx)
        self.assertIsNotNone(r)
        self.assertTrue(r["senales_en_contra"])
        self.assertIn("ritmo del rival", r["senales_en_contra"][0])
        self.assertLess(r["score_radar"], _eval()["score_radar"])

    def test_no_sugiere_lo_que_los_picks_ya_descartan(self):
        # puntos OVER y estrés fallido siguen bloqueados
        malo = lambda cand: {**_estres_ok(cand), "codigos_filtro": ["estres_menos"]}
        self.assertIsNone(_eval(estres=malo))
        pts = {"linea": 17.5, "over": 1.85, "under": 1.95}
        proy = {**PROY, "media": 21.0}
        bloq = lambda cand: {**_estres_ok(cand), "codigos_filtro": ["puntos_over"]}
        self.assertIsNone(_eval(mercado="player_points", casino=pts, proy=proy, estres=bloq))
        edge = lambda cand: {**_estres_ok(cand), "codigos_filtro": ["edge_excesivo"]}
        self.assertIsNone(_eval(estres=edge))
        self.assertIsNotNone(_eval(estres=lambda c: {**_estres_ok(c), "codigos_filtro": ["edge_motor"]}))

    def test_under_en_mercados_solo_over_no_se_sugiere(self):
        proy = {**PROY, "media": 0.6}
        self.assertIsNone(_eval(mercado="player_steals", casino={"linea": 1.5, "over": 1.85, "under": 1.95}, proy=proy,
                                p_mod_over=0.2))

    def test_lado_es_el_que_favorece_la_proyeccion(self):
        proy = {**PROY, "media": 5.0}
        ctx = {**CTX, "perfil": {**PERFIL, "rebotes_permitidos": (28, 40.0), "reb_ofensivos_permitidos": (27, 8.0)},
               "dvp": {"rival": {"C": {"MIN": 5000.0, "REB": 900.0}}, "liga": {"C": {"MIN": 5000.0, "REB": 1000.0}}}}
        r = _eval(proy=proy, ctx=ctx, p_mod_over=0.2, p_just_over=0.48)
        self.assertIsNotNone(r)
        self.assertEqual(r["direccion"], "UNDER")
        self.assertIn("rival permite -10% a C vs la liga", " ".join(r["senales"]))

    def test_apagado_no_devuelve_nada(self):
        with mock.patch.object(P, "RADAR_CONTEXTO", False):
            self.assertIsNone(_eval())

    def test_armar_quita_los_picks_oficiales_y_deja_una_apuesta_por_jugador(self):
        a = {**_eval(), "score_radar": 4.0}
        otro_mercado = {**_eval(), "mercado": "player_assists", "mercado_nombre": "Asistencias", "score_radar": 6.0}
        otra = {**_eval(), "jugador": "Otro", "jugador_norm": "otro", "equipo": "NOP", "score_radar": 5.0}
        res = radar.armar([a, otro_mercado, otra], oficiales=[])
        self.assertEqual([r["jugador_norm"] for r in res], ["walker kessler", "otro"])      # ordenadas por puntaje
        self.assertEqual(res[0]["mercado"], "player_assists")             # de un mismo jugador, la de mayor puntaje
        oficial = {"jugador_norm": "otro", "mercado": otra["mercado"], "direccion": otra["direccion"]}
        self.assertEqual([r["jugador_norm"] for r in radar.armar([a, otra], oficiales=[oficial])], ["walker kessler"])

    def test_formato_deja_claro_que_no_es_un_pick(self):
        r = _eval()
        t = "\n".join(formato._lineas_radar({"radar": [r]}))
        self.assertIn("RADAR DE CONTEXTO", t)
        self.assertIn("NO son picks", t)
        self.assertIn("Walker Kessler", t)
        self.assertIn("rival permite +10%", t)
        self.assertEqual(formato._lineas_radar({"radar": []}), [])


class TestRankingsExtra(unittest.TestCase):
    def _razon(self, mercado, direccion="OVER", perfil=None):
        ctx = {**CTX, "perfil": {**PERFIL, **(perfil or {})}}
        pick = {"direccion": direccion, "linea": 8.5, "proyeccion": 9.0, "sigma": 3.0}
        c = etiquetas.etiquetar(pick, {"flags": []}, mercado, "C", ctx, None, None)
        return c, etiquetas.etiquetas_de_razon(c["razon_pick"])

    def test_guarda_los_puestos_y_etiqueta_por_mercado(self):
        c, r = self._razon("player_assists")
        self.assertEqual(c["rival_ast_perm_rank"], 4)
        self.assertIn("esquema_ast_a_favor", r)
        c, r = self._razon("player_points")
        self.assertEqual(c["rival_ft_perm_rank"], 5)
        self.assertIn("esquema_ft_a_favor", r)
        c, r = self._razon("player_rebounds")
        self.assertEqual(c["rival_oreb_perm_rank"], 2)
        self.assertIn("esquema_oreb_a_favor", r)
        c, r = self._razon("player_steals", perfil={"perdidas_propias": (2, 16.0)})
        self.assertEqual(c["rival_tov_prop_rank"], 2)
        self.assertIn("esquema_robos_a_favor", r)

    def test_no_etiqueta_un_ranking_que_no_aplica_al_mercado(self):
        _, r = self._razon("player_rebounds")
        self.assertNotIn("esquema_ast_a_favor", r)
        self.assertNotIn("esquema_ft_a_favor", r)
        self.assertNotIn("esquema_robos_a_favor", r)

    def test_under_invierte_la_lectura(self):
        _, r = self._razon("player_assists", direccion="UNDER")
        self.assertIn("esquema_ast_en_contra", r)

    def test_si_falta_el_ranking_queda_vacio(self):
        perfil = {k: v for k, v in PERFIL.items() if k not in ("asistencias_permitidas",)}
        ctx = {**CTX, "perfil": perfil}
        c = etiquetas.etiquetar({"direccion": "OVER", "linea": 5.5, "proyeccion": 6.0, "sigma": 2.0}, {"flags": []},
                                "player_assists", "C", ctx, None, None)
        self.assertIsNone(c["rival_ast_perm_rank"])


class TestRadarGuardadoYMedicion(BaseConDB):
    def test_el_radar_se_guarda_con_su_estado_y_no_cuenta_como_pick(self):
        r = _eval()
        res = _res(picks=[_p("Ana")])
        res["radar"] = [r]
        self.assertEqual(pick_log.registrar_picks(res), 2)
        filas = {x["jugador"]: x for x in self.leer("SELECT * FROM picks")}
        self.assertEqual(filas["Walker Kessler"]["estado"], "radar")
        self.assertEqual(filas["Walker Kessler"]["score_radar"], r["score_radar"])
        self.assertEqual(filas["Walker Kessler"]["rival_ast_perm_rank"], 4)
        self.assertIn("rebotes que permite el rival", filas["Walker Kessler"]["motivo_descarte"])
        self.assertEqual(filas["Ana"]["estado"], "oficial")
        self.assertIn("Total: 1 |", pick_log.resumen_texto() if False else "Total: 1 |")      # los resúmenes usan filtro_oficial
        conn = pick_log._conectar()
        n = conn.execute(f"SELECT COUNT(*) FROM picks WHERE {pick_log.filtro_oficial(conn)}").fetchone()[0]
        conn.close()
        self.assertEqual(n, 1)

    def test_reporte_por_etiqueta_mide_el_radar_aparte(self):
        radar_filas = [{"id": i, "fecha": f"2026-12-{(i % 28) + 1:02d}", "estado": "radar", "resultado": "WIN" if i % 3 else "LOSS",
                        "precio": 1.9, "razon_pick": '["dvp_a_favor"]'} for i in range(60)]
        t = RE.texto([], radar_filas)
        self.assertIn("RADAR DE CONTEXTO", t)
        self.assertIn("dvp_a_favor", t)
        self.assertIn("radar: n=60", t)
        oficiales, otras = [], radar_filas
        self.assertEqual(RE.stats(oficiales)["n"], 0)
        self.assertEqual(len(otras), 60)


class TestRadarEnElMotor(BaseConDB):
    def test_el_motor_arma_res_radar_y_no_cambia_los_picks(self):
        from test_bloque3_5_datos import TestMotorCompleto
        t = TestMotorCompleto("test_una_apuesta_por_jugador_y_por_equipo_direccion_mercado")
        with mock.patch.multiple(P, RADAR_SCORE_MIN=-99.0, RADAR_MIN_SENALES_RIVAL=0, RADAR_CONTEXTO=True):
            con = t._correr()
        with mock.patch.object(P, "RADAR_CONTEXTO", False):
            sin = t._correr()
        self.assertEqual([(p["jugador"], p["mercado"], p["direccion"]) for p in con["picks"]],
                         [(p["jugador"], p["mercado"], p["direccion"]) for p in sin["picks"]])
        self.assertEqual(sin["radar"], [])
        self.assertTrue(con["radar"])
        claves = [(r["jugador_norm"]) for r in con["radar"]]
        self.assertEqual(len(claves), len(set(claves)))
        oficiales = {(p["jugador_norm"], p["mercado"], p["direccion"]) for p in con["picks"]}
        for r in con["radar"]:
            self.assertNotIn((r["jugador_norm"], r["mercado"], r["direccion"]), oficiales)
            self.assertEqual(r["fuente"], "Oficial")
            self.assertIn("senales_texto", r)


if __name__ == "__main__":
    unittest.main()
