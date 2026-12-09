"""Bloques 3, 4 y 5: etiquetas del rival, reglas de entrada, columnas nuevas, migración, descartados guardados,
línea de cierre / CLV / hueco no descontado, reporte de lesiones con nombres completos y protección de la API key."""
import logging
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402

import engine  # noqa: E402
import etiquetas  # noqa: E402
import formato  # noqa: E402
import odds_api  # noqa: E402
import parametros as P  # noqa: E402
import pick_log  # noqa: E402
import reglas_etiquetas as RE  # noqa: E402
from sin_calibracion import sin_red  # noqa: E402,F401


# ---------------------------------------------------------------------------------------------- etiquetas
def _pick_basico(**kw):
    return {"direccion": "OVER", "linea": 20.5, "proyeccion": 24.0, "sigma": 5.0, **kw}


CTX = {"perfil": {"n_equipos": 30, "ritmo": (3, 101.2), "triples_permitidos": (28, 11.0), "rebotes_permitidos": (5, 46.0)},
       "zonas": {"2p_pct": 56.5, "3p_pct": 38.9}, "zonas_txt": "PERÍMETRO DÉBIL (priorizar bases)", "dvp": None}


class TestEtiquetas(unittest.TestCase):
    def test_colchon(self):
        self.assertEqual(etiquetas.etiqueta_colchon("OVER", 20.5, 23.5, 5.0), ("colchon_alto", 0.6))
        self.assertEqual(etiquetas.etiqueta_colchon("OVER", 20.5, 22.5, 5.0)[0], "colchon_medio")
        self.assertEqual(etiquetas.etiqueta_colchon("OVER", 20.5, 20.8, 5.0)[0], "sin_colchon")
        self.assertEqual(etiquetas.etiqueta_colchon("UNDER", 20.5, 17.0, 5.0)[0], "colchon_alto")
        self.assertEqual(etiquetas.etiqueta_colchon("OVER", 20.5, 23.5, 0), (None, None))

    def test_banderas_como_columnas(self):
        proy = {"flags": ["Back-to-back", "+3 min por bajas", "Riesgo de blowout (-6% min)", "🔥 Hot streak"],
                "is_hot_streak": True, "minutos_extra": 2.6}
        c = etiquetas.etiquetar(_pick_basico(), proy, "player_points", "G", CTX, -5.5, 224.5)
        self.assertEqual((c["f_b2b"], c["f_hot_streak"], c["f_blowout"], c["f_min_bajas"]), (1, 1, 1, 2.6))
        razon = etiquetas.etiquetas_de_razon(c["razon_pick"])
        for t in ("back_to_back", "hot_streak", "blowout", "min_por_bajas", "colchon_alto"):
            self.assertIn(t, razon)
        self.assertEqual((c["spread_vegas"], c["total_vegas"]), (-5.5, 224.5))

    def test_defensa_por_posicion_guarda_el_valor_y_la_etiqueta_a_favor(self):
        dvp = {"rival": {"G": {"MIN": 5000.0, "PTS": 1200.0}}, "liga": {"G": {"MIN": 5000.0, "PTS": 1000.0}}}
        ctx = {**CTX, "dvp": dvp}
        c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, "player_points", "G", ctx, None, None)
        self.assertEqual(c["dvp_pos"], "G")
        self.assertAlmostEqual(c["dvp_permite_pct"], 20.0, places=1)
        self.assertIn("dvp_a_favor", etiquetas.etiquetas_de_razon(c["razon_pick"]))
        under = etiquetas.etiquetar(_pick_basico(direccion="UNDER"), {"flags": []}, "player_points", "G", ctx, None, None)
        self.assertIn("dvp_en_contra", etiquetas.etiquetas_de_razon(under["razon_pick"]))

    def test_sin_posicion_o_sin_datos_queda_vacio(self):
        c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, "player_points", None, {**CTX, "dvp": None}, None, None)
        self.assertIsNone(c["dvp_permite_pct"])

    def test_zonas_solo_para_triples_y_puntos(self):
        for mercado, hay in (("player_threes", True), ("player_points", True), ("player_rebounds", False),
                             ("player_assists", False)):
            c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, mercado, "G", CTX, None, None)
            self.assertEqual(c["zona_3p_pct"] is not None, hay, mercado)
            self.assertEqual(c["zona_2p_pct"] is not None, hay, mercado)
        c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, "player_threes", "G", CTX, None, None)
        self.assertEqual((c["zona_2p_pct"], c["zona_3p_pct"]), (56.5, 38.9))
        self.assertIn("zona_a_favor", etiquetas.etiquetas_de_razon(c["razon_pick"]))

    def test_esquema_del_rival_guarda_valor_y_puesto(self):
        c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, "player_threes", "G", CTX, None, None)
        self.assertEqual((c["rival_ritmo"], c["rival_ritmo_rank"]), (101.2, 3))
        self.assertEqual((c["rival_3p_perm"], c["rival_3p_rank"]), (11.0, 28))
        self.assertEqual((c["rival_reb_perm"], c["rival_reb_rank"]), (46.0, 5))
        razon = etiquetas.etiquetas_de_razon(c["razon_pick"])
        self.assertIn("esquema_ritmo_a_favor", razon)          # puesto 3: rival muy rápido, OVER a favor
        self.assertIn("esquema_3p_en_contra", razon)           # puesto 28: permite pocos triples, OVER en contra
        self.assertNotIn("esquema_reb_a_favor", razon)         # rebotes no aplica a triples

    def test_defensor_especifico_queda_vacio(self):
        c = etiquetas.etiquetar(_pick_basico(), {"flags": []}, "player_points", "G", CTX, None, None)
        self.assertIsNone(c["defensor_especifico"])

    def test_las_etiquetas_no_tocan_probabilidades(self):
        pick = _pick_basico(prob_final=0.57, prob_modelo=0.6, prob_justa=0.55, edge=0.02)
        antes = dict(pick)
        etiquetas.etiquetar(pick, {"flags": []}, "player_points", "G", CTX, 1.0, 200.0)
        self.assertEqual(pick, antes)

    def test_hueco_no_descontado(self):
        h = etiquetas.hueco_no_descontado
        self.assertEqual(h("OVER", 20.5, 20.5, 8.0), 1)         # debilidad y la línea no se movió
        self.assertEqual(h("OVER", 20.5, 22.0, 8.0), 0)         # la línea subió: ya la descontó
        self.assertEqual(h("OVER", 20.5, 19.5, 8.0), 1)
        self.assertEqual(h("UNDER", 20.5, 20.5, -8.0), 1)
        self.assertEqual(h("UNDER", 20.5, 19.0, -8.0), 0)
        self.assertEqual(h("OVER", 20.5, 20.5, 2.0), 0)         # no hay debilidad
        self.assertIsNone(h("OVER", 20.5, None, 8.0))           # sin línea de cierre: campo vacío
        self.assertIsNone(h("OVER", 20.5, 20.5, None))

    def test_banderas_desde_texto_de_filas_viejas(self):
        b = etiquetas.banderas_desde_texto("Back-to-back | +3 min por bajas | 🔥 Hot streak")
        self.assertEqual(b, {"f_b2b": 1, "f_hot_streak": 1, "f_blowout": 0, "f_min_bajas": 3.0})
        self.assertEqual(etiquetas.banderas_desde_texto(None)["f_min_bajas"], 0.0)


# ---------------------------------------------------------------------------------------------- reglas
def _filas(tag, n, gana_cada, precio=1.9, desde=1, extra=None):
    """n picks con la etiqueta; gana uno de cada `gana_cada`."""
    out = []
    for i in range(n):
        dia = desde + i
        out.append({"id": dia * 1000 + i, "fecha": f"2026-{(dia - 1) // 28 + 1:02d}-{(dia - 1) % 28 + 1:02d}",
                    "resultado": "WIN" if i % gana_cada == 0 else "LOSS", "precio": precio,
                    "razon_pick": '["%s"%s]' % (tag, extra or "")})
    return out


class TestReglasEtiquetas(unittest.TestCase):
    def _fila(self, base, tag):
        return next(f for f in RE.evaluar_etiquetas(base)[1] if f["etiqueta"] == tag)

    def test_menos_de_50_picks_es_muestra_insuficiente(self):
        f = self._fila(_filas("a", 30, 1), "a")
        self.assertFalse(f["cumple_14"])
        self.assertIn("muestra insuficiente", f["veredicto"])
        self.assertIn("muestra insuficiente", RE.texto(_filas("a", 30, 1)))

    def test_cumple_con_roi_positivo_en_dos_periodos(self):
        f = self._fila(_filas("a", 60, 1), "a")      # gana siempre: ROI positivo en todo
        self.assertTrue(f["cumple_14"] and f["cumple_15"] and f["cumple_17"])
        self.assertTrue(f["califica"])
        self.assertIn("PUEDE ENTRAR", f["veredicto"])

    def test_roi_positivo_solo_en_un_periodo_no_entra(self):
        filas = _filas("a", 30, 1, desde=1) + _filas("a", 30, 99, desde=40)      # primer periodo gana, segundo casi nunca
        f = self._fila(filas, "a")
        self.assertTrue(f["cumple_14"])
        self.assertFalse(f["cumple_15"])
        self.assertFalse(f["califica"])

    def test_mejora_acierto_pero_no_roi_no_entra(self):
        # 52% de acierto contra una base de ~35%, pero con cuota 1.5 el ROI es negativo
        base = _filas("otra", 100, 3, precio=1.9)
        con_tag = _filas("a", 60, 2, precio=1.4, desde=100)
        f = self._fila(base + con_tag, "a")
        self.assertGreater(f["acierto"], RE.stats(base + con_tag)["acierto"])
        self.assertLessEqual(f["roi"], 0)
        self.assertFalse(f["cumple_17"])
        self.assertIn("regla 17", f["veredicto"])

    def test_una_variable_nueva_a_la_vez(self):
        filas = _filas("a", 60, 1) + _filas("b", 60, 1, precio=2.2, desde=70)
        _, res = RE.evaluar_etiquetas(filas)
        entran = [f["etiqueta"] for f in res if f["califica"]]
        self.assertEqual(entran, ["b"])                                           # mejor ROI
        esperando = next(f for f in res if f["etiqueta"] == "a")
        self.assertIn("regla 16", esperando["veredicto"])

    def test_los_umbrales_vienen_de_parametros(self):
        with mock.patch.object(P, "ETIQ_MIN_PICKS", 20), mock.patch.object(P, "ETIQ_MIN_PICKS_PERIODO", 5):
            self.assertTrue(self._fila(_filas("a", 30, 1), "a")["califica"])

    def test_descartadas_se_muestran_aparte_y_no_cuentan_en_la_base(self):
        of = _filas("a", 10, 1)
        otras = [{**f, "estado": "descartada_edge"} for f in _filas("a", 12, 5)]
        t = RE.texto(of, otras)
        self.assertIn("descartada_edge: n=12", t)
        self.assertIn("Base: n=10", t)


# ---------------------------------------------------------------------------------------------- base de datos
def _fila_vieja(conn, jugador="Ana", flags=None, jugador_id=None, **kw):
    campos = {"fecha": "2026-11-01", "away": "AAA", "home": "BBB", "equipo": "AAA", "jugador": jugador,
              "jugador_id": jugador_id or {"Ana": 7, "Bea": 8, "Cris": 9}.get(jugador, 10),
              "mercado": "player_points", "direccion": "OVER", "fuente": "Oficial", "linea": 20.5, "precio": 1.9,
              "flags": flags, "minutos_proy": 30.0, "resultado": "WIN", **kw}
    cols = ", ".join(campos)
    conn.execute(f"INSERT INTO picks ({cols}) VALUES ({', '.join('?' * len(campos))})", tuple(campos.values()))


class BaseConDB(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.db = os.path.join(self.dir.name, "picks.db")
        anterior = pick_log.DB_PATH
        pick_log.DB_PATH = self.db
        self.addCleanup(lambda: setattr(pick_log, "DB_PATH", anterior))
        p = mock.patch.multiple(P, RESPALDAR_DB_ANTES_DE_MIGRAR=True, RELLENAR_BANDERAS_AL_MIGRAR=True)
        p.start()
        self.addCleanup(p.stop)

    def crear_db_vieja(self):
        """Una base con el esquema original (sin ninguna columna de los bloques 3-5) y algunos picks."""
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        conn.execute(pick_log.SCHEMA)
        conn.execute(pick_log.SCHEMA_LINEAS)
        conn.execute(pick_log.SCHEMA_PARTIDOS)
        with conn:
            _fila_vieja(conn, "Ana", flags="Back-to-back | +3 min por bajas")
            _fila_vieja(conn, "Bea", flags="Riesgo de blowout (-6% min) | 🔥 Hot streak")
            _fila_vieja(conn, "Cris", flags=None)
        conn.close()

    def leer(self, sql, *args):
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, args)]
        finally:
            conn.close()


class TestMigracion(BaseConDB):
    def test_agrega_las_columnas_nuevas_y_se_puede_correr_dos_veces(self):
        self.crear_db_vieja()
        pick_log._conectar().close()
        pick_log._conectar().close()          # segunda vez: sin error
        pick_log._conectar().close()
        cols = {r["name"] for r in self.leer("PRAGMA table_info(picks)")}
        for c in list(pick_log.CAMPOS_PICK_NUEVOS) + ["linea_cierre", "clv"]:
            self.assertIn(c, cols)
        cols_l = {r["name"] for r in self.leer("PRAGMA table_info(lineas)")}
        for c in pick_log.CAMPOS_LINEA_NUEVOS:
            self.assertIn(c, cols_l)

    def test_no_borra_ni_reescribe_filas_existentes(self):
        self.crear_db_vieja()
        antes = self.leer("SELECT * FROM picks ORDER BY id")
        pick_log._conectar().close()
        despues = self.leer("SELECT * FROM picks ORDER BY id")
        self.assertEqual(len(antes), len(despues))
        for a, d in zip(antes, despues):
            for k, v in a.items():
                self.assertEqual(d[k], v, k)        # toda columna que ya existía queda idéntica (incluido flags)

    def test_hace_copia_antes_de_migrar_una_sola_vez(self):
        self.crear_db_vieja()
        pick_log._conectar().close()
        copia = f"{self.db}.bak_{date.today():%Y%m%d}"
        self.assertTrue(os.path.exists(copia))
        conn = sqlite3.connect(copia)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(picks)")}
        n = conn.execute("SELECT COUNT(*) FROM picks").fetchone()[0]
        conn.close()
        self.assertNotIn("estado", cols)       # la copia es la base ANTES de migrar
        self.assertEqual(n, 3)
        mtime = os.path.getmtime(copia)
        pick_log._conectar().close()
        self.assertEqual(os.path.getmtime(copia), mtime)       # no la vuelve a escribir

    def test_sin_datos_o_interruptor_apagado_no_hace_copia(self):
        pick_log._conectar().close()           # base nueva y vacía
        self.assertEqual([f for f in os.listdir(self.dir.name) if ".bak_" in f], [])
        self.crear_db_vieja_en_otra = None

    def test_interruptor_de_respaldo(self):
        self.crear_db_vieja()
        with mock.patch.object(P, "RESPALDAR_DB_ANTES_DE_MIGRAR", False):
            pick_log._conectar().close()
        self.assertEqual([f for f in os.listdir(self.dir.name) if ".bak_" in f], [])

    def test_rellena_banderas_de_filas_viejas_sin_tocar_el_texto(self):
        self.crear_db_vieja()
        pick_log._conectar().close()
        pick_log._conectar().close()
        f = {r["jugador"]: r for r in self.leer("SELECT * FROM picks")}
        self.assertEqual((f["Ana"]["f_b2b"], f["Ana"]["f_min_bajas"], f["Ana"]["f_blowout"]), (1, 3.0, 0))
        self.assertEqual((f["Bea"]["f_blowout"], f["Bea"]["f_hot_streak"]), (1, 1))
        self.assertEqual(f["Ana"]["flags"], "Back-to-back | +3 min por bajas")     # el texto original sigue ahí
        self.assertIn("back_to_back", etiquetas.etiquetas_de_razon(f["Ana"]["razon_pick"]))
        self.assertIsNone(f["Cris"]["f_b2b"])                                      # sin texto de flags: no se inventa
        self.assertTrue(all(r["estado"] is None for r in f.values()))              # NULL = oficial

    def test_interruptor_de_banderas(self):
        self.crear_db_vieja()
        with mock.patch.object(P, "RELLENAR_BANDERAS_AL_MIGRAR", False):
            pick_log._conectar().close()
        self.assertTrue(all(r["f_b2b"] is None for r in self.leer("SELECT f_b2b FROM picks")))

    def test_vista_une_picks_con_minutos_real(self):
        self.crear_db_vieja()
        conn = pick_log._conectar()
        with conn:
            conn.execute("INSERT INTO lineas (fecha, away, home, equipo, jugador, jugador_id, mercado, linea, minutos_real) "
                         "VALUES ('2026-11-01','AAA','BBB','AAA','Ana',7,'player_points',20.5, 27.0)")
        conn.close()
        v = {r["jugador"]: r for r in self.leer("SELECT * FROM v_picks_minutos")}
        self.assertEqual(v["Ana"]["minutos_real"], 27.0)
        self.assertEqual(v["Ana"]["error_minutos"], -3.0)           # 27 reales - 30 proyectados
        self.assertIsNone(v["Cris"]["minutos_real"] if "Cris" in v else None)
        self.assertEqual(len(v), 3)                                  # no duplica ni pierde picks


def _res(picks=(), descartados=(), alternativas=()):
    base = {"fecha": "2026-12-01", "away": "AAA", "home": "BBB", "tipo_juego": "regular", "factores_activos": [],
            "picks": list(picks), "picks_partido": [], "descartados": list(descartados),
            "alternativas": list(alternativas), "lineas": []}
    return base


def _p(jugador, mercado="player_rebounds", direccion="OVER", **kw):
    return {"fecha": "2026-12-01", "away": "AAA", "home": "BBB", "equipo": "AAA", "jugador": jugador, "jugador_id": 1,
            "mercado": mercado, "direccion": direccion, "fuente": "Oficial", "linea": 7.5, "precio": 1.9,
            "proyeccion": 8.4, "sigma": 3.0, "prob_modelo": 0.6, "prob_justa": 0.55, "prob_final": 0.57, "edge": 0.02,
            "ev": 0.05, "minutos_proy": 30.0, "flags": ["Back-to-back"], "p_estres": 0.6, "min_estres": 36.0, **kw}


class TestGuardadoDeDescartados(BaseConDB):
    def test_guarda_oficiales_descartados_y_alternativas_con_su_estado(self):
        res = _res(picks=[_p("Ana")],
                   descartados=[_p("Bea", codigos_descarte=["edge_excesivo"], motivos_descarte=["edge excesivo"]),
                                _p("Cris", mercado="player_points", codigos_descarte=["puntos_over"], motivos_descarte=["puntos"]),
                                _p("Dani", codigos_descarte=["estres_menos"], motivos_descarte=["estrés"])],
                   alternativas=[_p("Eva", motivo_alternativa="otra apuesta del mismo jugador", reemplazada_por="Ana x")])
        self.assertEqual(pick_log.registrar_picks(res), 5)
        e = {r["jugador"]: r for r in self.leer("SELECT * FROM picks")}
        self.assertEqual(e["Ana"]["estado"], "oficial")
        self.assertEqual(e["Bea"]["estado"], "descartada_edge")
        self.assertEqual(e["Cris"]["estado"], "descartada_puntos_over")
        self.assertEqual(e["Dani"]["estado"], "descartada_estres")
        self.assertEqual(e["Eva"]["estado"], "alternativa")
        self.assertEqual(e["Eva"]["reemplazada_por"], "Ana x")
        self.assertIn("edge excesivo", e["Bea"]["motivo_descarte"])

    def test_banderas_y_etiquetas_se_guardan_como_columnas(self):
        pick_log.registrar_picks(_res(picks=[_p("Ana", razon_pick='["colchon_alto"]', spread_vegas=-4.5, total_vegas=230.5,
                                                   etiqueta_colchon="colchon_alto", min_estres_menos=24.0,
                                                   p_estres_menos=0.58, dvp_permite_pct=6.5, rival_ritmo_rank=3)]))
        r = self.leer("SELECT * FROM picks")[0]
        self.assertEqual((r["spread_vegas"], r["total_vegas"], r["etiqueta_colchon"]), (-4.5, 230.5, "colchon_alto"))
        self.assertEqual((r["min_estres_menos"], r["p_estres_menos"]), (24.0, 0.58))
        self.assertEqual((r["f_b2b"], r["flags"]), (1, "Back-to-back"))        # columna + texto original
        self.assertEqual((r["dvp_permite_pct"], r["rival_ritmo_rank"], r["defensor_especifico"]), (6.5, 3, None))

    def test_los_resumenes_solo_cuentan_picks_oficiales(self):
        pick_log.registrar_picks(_res(picks=[_p("Ana", resultado="WIN")],
                                      descartados=[_p("Bea", resultado="LOSS", codigos_descarte=["edge_excesivo"],
                                                      motivos_descarte=["x"])]))
        conn = pick_log._conectar()
        with conn:
            conn.execute("UPDATE picks SET resultado='WIN' WHERE jugador='Ana'")
            conn.execute("UPDATE picks SET resultado='LOSS' WHERE jugador='Bea'")
        conn.close()
        t = pick_log.resumen_texto()
        self.assertIn("Total: 1 | Resueltos: 1", t)
        self.assertIn("descartadas/alternativas guardadas aparte", t)
        conn = pick_log._conectar()
        n = conn.execute(f"SELECT COUNT(*) FROM picks WHERE {pick_log.filtro_oficial(conn)}").fetchone()[0]
        conn.close()
        self.assertEqual(n, 1)

    def test_un_nuevo_guardado_reemplaza_lo_pendiente_del_partido_incluidos_los_descartados(self):
        res = _res(picks=[_p("Ana")], descartados=[_p("Bea", codigos_descarte=["edge_excesivo"], motivos_descarte=["x"])])
        pick_log.registrar_picks(res)
        pick_log.registrar_picks(res)
        self.assertEqual(len(self.leer("SELECT * FROM picks")), 2)

    def test_resultado_posterior_de_un_descartado(self):
        pick_log.registrar_picks(_res(descartados=[_p("Bea", codigos_descarte=["edge_excesivo"], motivos_descarte=["x"])]))
        conn = pick_log._conectar()
        with conn:
            conn.execute("UPDATE picks SET resultado='LOSS' WHERE jugador='Bea'")
        conn.close()
        oficiales, otras = RE.cargar(sqlite3.connect(self.db))
        self.assertEqual((len(oficiales), len(otras)), (0, 1))
        self.assertEqual(otras[0]["estado"], "descartada_edge")


class TestCierreClvHueco(BaseConDB):
    def _guardar(self, **kw):
        pick_log.registrar_picks(_res(picks=[_p("Ana Uno", mercado="player_points", linea=20.5, dvp_permite_pct=8.0, **kw)]))

    def _lineas(self, linea):
        return ({"Ana Uno": {"mercados": {"player_points": {"linea": linea}}}}, {})

    def test_estimacion_de_creditos_antes_de_gastar(self):
        self._guardar()
        n, cred = pick_log.estimar_cierre("2026-12-01")
        self.assertEqual(n, 1)
        self.assertEqual(cred, odds_api.creditos_por_partido())
        self.assertEqual(odds_api.creditos_por_partido(), len(P.MERCADOS_ODDS) + 2)
        self.assertEqual(pick_log.estimar_cierre("2026-12-02"), (0, 0))

    def test_no_cuenta_partidos_ya_resueltos_ni_con_cierre(self):
        self._guardar()
        conn = pick_log._conectar()
        with conn:
            conn.execute("UPDATE picks SET linea_cierre=20.5")
        conn.close()
        self.assertEqual(pick_log.estimar_cierre("2026-12-01")[0], 0)

    def test_guarda_cierre_clv_y_marca_hueco(self):
        self._guardar()
        with mock.patch("odds_api.obtener_lineas_partido", return_value=self._lineas(20.5)):
            self.assertEqual(pick_log.actualizar_cierres("2026-12-01"), 1)
        r = self.leer("SELECT * FROM picks")[0]
        self.assertEqual((r["linea_cierre"], r["clv"], r["hueco_no_descontado"]), (20.5, 0.0, 1))

    def test_hueco_cero_si_la_linea_se_movio_hacia_la_debilidad(self):
        self._guardar()
        with mock.patch("odds_api.obtener_lineas_partido", return_value=self._lineas(22.5)):
            pick_log.actualizar_cierres("2026-12-01")
        r = self.leer("SELECT * FROM picks")[0]
        self.assertEqual((r["clv"], r["hueco_no_descontado"]), (2.0, 0))         # OVER y la línea subió: CLV positivo

    def test_sin_cierre_el_hueco_queda_vacio(self):
        self._guardar()
        with mock.patch("odds_api.obtener_lineas_partido", return_value=({}, {})):
            pick_log.actualizar_cierres("2026-12-01")
        r = self.leer("SELECT * FROM picks")[0]
        self.assertIsNone(r["linea_cierre"])
        self.assertIsNone(r["hueco_no_descontado"])


# ---------------------------------------------------------------------------------------------- lesiones y key
class TestReporteLesiones(unittest.TestCase):
    RES = [("K. Edwards", "OUT", "RESUELTO", "kessler edwards", "Kessler Edwards", []),
           ("Jalen Green", "QUESTIONABLE", "EXACTO", "jalen green", "Jalen Green", []),
           ("D. Smith", "OUT", "AMBIGUO", "d smith", None, ["Dennis Smith", "Dru Smith"]),
           ("Zzz Nadie", "OUT", "SIN_COINCIDENCIA", "zzz nadie", None, [])]

    def test_escribe_nombres_completos_agrupados_por_estatus(self):
        t = "\n".join(formato.lineas_reporte_lesiones_completo(self.RES))
        self.assertIn("OUT (1): Kessler Edwards", t)
        self.assertNotIn("K. Edwards", t.split("REPORTE INCOMPLETO")[0])
        self.assertIn("QUESTIONABLE (1): Jalen Green", t)

    def test_avisa_si_el_reporte_sale_incompleto(self):
        t = "\n".join(formato.lineas_reporte_lesiones_completo(self.RES))
        self.assertIn("REPORTE INCOMPLETO: 2 nombre(s) sin aplicar", t)
        self.assertIn("D. Smith", t)
        self.assertIn("Dennis Smith; Dru Smith", t)
        completo = "\n".join(formato.lineas_reporte_lesiones_completo(self.RES[:2]))
        self.assertNotIn("INCOMPLETO", completo)

    def test_sin_reporte_avisa(self):
        self.assertIn("REPORTE INCOMPLETO", formato.lineas_reporte_lesiones_completo([])[0])

    def test_avisa_si_es_viejo(self):
        ahora = datetime(2026, 12, 3, 12, 0)
        viejo = "\n".join(formato.lineas_reporte_lesiones_completo(self.RES[:2], "2026-12-01 08:00", ahora))
        self.assertIn("puede estar desactualizado", viejo)
        fresco = "\n".join(formato.lineas_reporte_lesiones_completo(self.RES[:2], "2026-12-03 08:00", ahora))
        self.assertNotIn("desactualizado", fresco)

    def test_lista_sin_verificar(self):
        t = "\n".join(formato.lineas_reporte_lesiones_completo(
            [("Ana Uno", "OUT", "SIN_LISTA", "ana uno", None, [])]))
        self.assertIn("sin verificar", t)


class TestApiKey(unittest.TestCase):
    def test_limpiar_secretos(self):
        with mock.patch.object(odds_api, "API_KEY", "ABC123SECRETO"):
            t = odds_api.limpiar_secretos("GET /v4/x?regions=us&apiKey=ABC123SECRETO&y=1 falló: ABC123SECRETO")
        self.assertNotIn("ABC123SECRETO", t)
        self.assertIn("apiKey=***", t)

    def test_un_error_de_conexion_no_escribe_la_key_en_el_log(self):
        import requests
        error = requests.ConnectionError("HTTPSConnectionPool: Max retries url: /events?apiKey=ABC123SECRETO&x=1")
        with mock.patch.object(odds_api, "API_KEY", "ABC123SECRETO"), \
             mock.patch.object(odds_api.requests, "get", side_effect=error), \
             self.assertLogs(odds_api.log, level="WARNING") as cm:
            self.assertIsNone(odds_api._get("https://x/events", {}))
        self.assertNotIn("ABC123SECRETO", "\n".join(cm.output))

    def test_una_respuesta_de_error_tampoco(self):
        resp = mock.Mock(status_code=401, text='{"message":"invalid apiKey=ABC123SECRETO"}', headers={})
        with mock.patch.object(odds_api, "API_KEY", "ABC123SECRETO"), \
             mock.patch.object(odds_api.requests, "get", return_value=resp), \
             self.assertLogs(odds_api.log, level="WARNING") as cm:
            odds_api._get("https://x/events", {})
        self.assertNotIn("ABC123SECRETO", "\n".join(cm.output))

    def test_ningun_modulo_imprime_la_key(self):
        raiz = os.path.join(os.path.dirname(__file__), "..")
        for nombre in ("main_engine.py", "pick_log.py", "calibrar_k.py", "formato.py", "etiquetas.py", "engine.py"):
            with open(os.path.join(raiz, nombre), encoding="utf-8") as f:
                self.assertNotIn("API_KEY", f.read(), nombre)


# ---------------------------------------------------------------------------------------------- motor completo
class TestMotorCompleto(BaseConDB):
    """analizar_partido simulado (mismo arnés que test_solo_over) con las mejoras de los bloques 1-5 encendidas."""

    def _correr(self, **extra):
        from test_solo_over import correr
        import calibracion as C
        parches = dict(EDGE_SOBRE_P_FINAL=False, DRAFTEA_VS_MERCADO=False, USAR_K_CALIBRADO=False,
                       USAR_CALIBRACION=False, FILTRAR_POR_ESTRES=True, FILTRO_EDGE_EXCESIVO=False,
                       ESTRES_BIDIRECCIONAL=True, UNA_APUESTA_POR_JUGADOR=True,
                       UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=True, GUARDAR_ETIQUETAS_RIVAL=True,
                       SOMBRA_EXTRAS_UNDER=True)
        parches.update(extra)
        with mock.patch.multiple(P, **parches), mock.patch.object(C, "EDGE_MAX_PP", 99.0):
            return correr((), stl=1.0, blk=0.5)

    def test_una_apuesta_por_jugador_y_por_equipo_direccion_mercado(self):
        res = self._correr()
        claves = [(p["fuente"], p["jugador_norm"]) for p in res["picks"]]
        self.assertEqual(len(claves), len(set(claves)))
        grupos = [(p["fuente"], p["equipo"], p["direccion"], p["mercado"]) for p in res["picks"]]
        self.assertEqual(len(grupos), len(set(grupos)))
        for alt in res["alternativas"]:
            self.assertTrue(alt["motivo_alternativa"] and alt["reemplazada_por"])
        self.assertIn("alternativas", res)

    def test_los_picks_traen_etiquetas_y_datos_de_medicion(self):
        res = self._correr()
        self.assertTrue(res["picks"], "el escenario simulado debería traer picks")
        for p in res["picks"]:
            for k in ("razon_pick", "etiqueta_colchon", "f_b2b", "f_blowout", "min_estres_menos", "p_estres_menos",
                      "minutos_extra_sombra", "extra_puntos_sombra", "rival_ritmo_rank", "defensor_especifico"):
                self.assertIn(k, p)
            self.assertIsNone(p["defensor_especifico"])
        l = res["lineas"][0]
        for k in ("spread_vegas", "total_vegas", "minutos_extra_sombra", "extra_puntos_sombra"):
            self.assertIn(k, l)
        self.assertIsNotNone(l["minutos_extra_sombra"])

    def test_se_guarda_todo_y_los_resumenes_solo_cuentan_los_oficiales(self):
        res = self._correr()
        res["picks_partido"] = res.get("picks_partido") or []
        n_total = len(res["picks"]) + len(res["picks_partido"]) + len(res["descartados"]) + len(res["alternativas"])
        self.assertEqual(pick_log.registrar_picks(res), n_total)
        pick_log.registrar_lineas(res)
        conn = pick_log._conectar()
        estados = {r[0] for r in conn.execute("SELECT DISTINCT estado FROM picks")}
        oficiales = conn.execute(f"SELECT COUNT(*) FROM picks WHERE {pick_log.filtro_oficial(conn)}").fetchone()[0]
        conn.close()
        self.assertIn("oficial", estados)
        self.assertEqual(oficiales, len(res["picks"]) + len(res["picks_partido"]))

    def test_con_todo_apagado_el_pick_no_cambia(self):
        encendido = self._correr()
        apagado = self._correr(UNA_APUESTA_POR_JUGADOR=False, UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False,
                               ESTRES_BIDIRECCIONAL=False, GUARDAR_ETIQUETAS_RIVAL=False, SOMBRA_EXTRAS_UNDER=False)
        self.assertGreaterEqual(len(apagado["picks"]), len(encendido["picks"]))
        self.assertEqual(apagado["alternativas"], [])

    def test_el_texto_muestra_las_secciones_nuevas(self):
        res = self._correr()
        t = formato.a_texto(res)
        if res["alternativas"]:
            self.assertIn("ALTERNATIVAS", t)
        if res["picks"]:
            self.assertIn("Razón:", t)
            self.assertIn("con menos minutos", t)
        res["descartados"] = [{**res["picks"][0], "codigos_descarte": ["edge_excesivo"],
                               "motivos_descarte": ["edge excesivo: x"]}] if res["picks"] else []
        if res["descartados"]:
            self.assertIn("DESCARTADAS POR EDGE EXCESIVO", formato.a_texto(res))


if __name__ == "__main__":
    unittest.main()
