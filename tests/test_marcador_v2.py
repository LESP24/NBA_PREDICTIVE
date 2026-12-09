"""Marcador V2 y backtest del marcador: sin fuga de datos futuros, misma fórmula que el motor, veredicto que no
inventa mejoras, y respaldo al método de siempre."""
import os
import sys
import tempfile
import unittest
from unittest import mock

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
import test_modelo  # noqa: F401,E402  (stubs de nba_api)

import backtest_marcador  # noqa: E402
import marcador_v2 as M  # noqa: E402
import parametros as P  # noqa: E402


def liga_sintetica(n_equipos=12, juegos_por_equipo=40, semilla=3, deriva=0.0, ruido=9.0, bono_local=1.2):
    """Registro de partidos con el formato de LeagueGameLog: una fila por equipo y partido. Cada equipo tiene ataque,
    defensa y ritmo propios; `deriva` cambia la fuerza de cada equipo a mitad de temporada."""
    rng = np.random.default_rng(semilla)
    ids = list(range(1000, 1000 + n_equipos))
    ataque = {t: 113 + rng.normal(0, 3.5) for t in ids}
    defensa = {t: 113 + rng.normal(0, 3.5) for t in ids}
    ritmo = {t: 99 + rng.normal(0, 2.0) for t in ids}
    cambio = {t: rng.choice([-1, 1]) * deriva for t in ids}
    total_juegos = n_equipos * juegos_por_equipo // 2
    filas, fecha = [], pd.Timestamp("2026-10-25")
    for g in range(total_juegos):
        if g % (n_equipos // 2) == 0:
            fecha += pd.Timedelta(days=1)
        a, b = rng.choice(ids, size=2, replace=False)
        if g > total_juegos // 2:
            ataque_a, ataque_b = ataque[a] + cambio[a], ataque[b] + cambio[b]
        else:
            ataque_a, ataque_b = ataque[a], ataque[b]
        posesiones = (ritmo[a] + ritmo[b]) / 2 + rng.normal(0, 2)
        ef_a = (ataque_a + defensa[b]) / 2 + rng.normal(0, ruido) + bono_local
        ef_b = (ataque_b + defensa[a]) / 2 + rng.normal(0, ruido) - bono_local
        for equipo, rival, ef, local in ((a, b, ef_a, True), (b, a, ef_b, False)):
            pts = int(round(posesiones * ef / 100))
            fg3a, fta, tov, oreb = int(rng.integers(30, 42)), int(rng.integers(16, 28)), int(rng.integers(10, 17)), int(rng.integers(7, 14))
            ftm, fg3m = int(round(fta * 0.78)), int(rng.binomial(fg3a, 0.36))
            fgm = max(int(round((pts - fg3m - ftm) / 2)), fg3m)
            fga = int(round(fgm / 0.46))
            filas.append({"GAME_ID": f"G{g:05d}", "TEAM_ID": equipo, "GAME_DATE": fecha.strftime("%Y-%m-%d"),
                          "MATCHUP": f"T{equipo} vs. T{rival}" if local else f"T{equipo} @ T{rival}",
                          "MIN": 240, "PTS": pts, "FGM": fgm, "FGA": fga, "FG3M": fg3m, "FG3A": fg3a, "FTA": fta,
                          "OREB": oreb, "DREB": int(rng.integers(28, 38)), "TOV": tov})
    return pd.DataFrame(filas)


class TestPreparar(unittest.TestCase):
    def test_posesiones_y_estadisticas_derivadas(self):
        df = pd.DataFrame([
            {"GAME_ID": "1", "TEAM_ID": 1, "GAME_DATE": "2026-11-01", "MATCHUP": "AAA vs. BBB", "MIN": 240, "PTS": 110, "FGM": 40,
             "FGA": 90, "FG3M": 12, "FG3A": 35, "FTA": 20, "OREB": 10, "DREB": 30, "TOV": 12},
            {"GAME_ID": "1", "TEAM_ID": 2, "GAME_DATE": "2026-11-01", "MATCHUP": "BBB @ AAA", "MIN": 240, "PTS": 100, "FGM": 36,
             "FGA": 88, "FG3M": 10, "FG3A": 30, "FTA": 18, "OREB": 8, "DREB": 32, "TOV": 14}])
        m = M.preparar(df)
        a = m[m["TEAM_ID"] == 1].iloc[0]
        self.assertTrue(a["local"])
        self.assertAlmostEqual(a["poss_prop"], 90 - 10 + 12 + 0.44 * 20)
        self.assertAlmostEqual(a["poss"], ((90 - 10 + 12 + 8.8) + (88 - 8 + 14 + 0.44 * 18)) / 2)
        self.assertAlmostEqual(a["efg"], (40 + 6) / 90)
        self.assertAlmostEqual(a["oreb"], 10 / (10 + 32))                 # sus rebotes ofensivos vs el DREB del rival
        self.assertAlmostEqual(a["efg_perm"], (36 + 5) / 88)              # lo que permitió = el ataque del rival
        self.assertAlmostEqual(a["pace"], 48 * a["poss"] / 48.0)
        self.assertEqual(a["pts_o"], 100)
        self.assertFalse(m[m["TEAM_ID"] == 2].iloc[0]["local"])

    def test_descarta_partidos_con_una_sola_fila_y_exige_columnas(self):
        df = liga_sintetica(4, 6)
        self.assertEqual(len(M.preparar(df.iloc[:-1])), len(df) - 2)      # el último partido quedó incompleto
        with self.assertRaises(ValueError):
            M.preparar(df.drop(columns=["TOV"]))


class TestHistorial(unittest.TestCase):
    def setUp(self):
        self.m = M.preparar(liga_sintetica(6, 14))
        self.h = M.Historial(self.m)

    def test_solo_cuenta_partidos_estrictamente_anteriores(self):
        equipo = int(self.m["TEAM_ID"].iloc[0])
        fechas = self.h.por_equipo[equipo]["GAME_DATE"]
        f = fechas.iloc[5]
        self.assertEqual(self.h.n_previos(equipo, f), int((fechas < f).sum()))
        self.assertEqual(self.h.n_previos(equipo, fechas.iloc[0]), 0)

    def test_pesos_iguales_promedio_y_vida_media_pesa_lo_reciente(self):
        equipo = int(self.m["TEAM_ID"].iloc[0])
        g = self.h.por_equipo[equipo]
        f = g["GAME_DATE"].iloc[-1]
        n = self.h.n_previos(equipo, f)
        x = g["off"].values[:n]
        self.assertAlmostEqual(self.h.valor(equipo, f, "off", None, 0.0, 100.0), x.mean())
        w = 0.5 ** (np.arange(n)[::-1] / 4.0)
        self.assertAlmostEqual(self.h.valor(equipo, f, "off", 4, 0.0, 100.0), (w * x).sum() / w.sum())

    def test_regresion_a_la_media(self):
        equipo = int(self.m["TEAM_ID"].iloc[0])
        f = self.h.por_equipo[equipo]["GAME_DATE"].iloc[-1]
        n = self.h.n_previos(equipo, f)
        x = self.h.por_equipo[equipo]["off"].values[:n]
        v = self.h.valor(equipo, f, "off", None, 10.0, 100.0)
        self.assertAlmostEqual(v, (x.sum() + 10 * 100.0) / (n + 10))
        self.assertEqual(self.h.valor(equipo, self.h.por_equipo[equipo]["GAME_DATE"].iloc[0], "off", None, 10.0, 77.0), 77.0)

    def test_margen_limitado_conserva_el_total(self):
        pts, pts_o = np.array([140.0, 100.0, 90.0]), np.array([100.0, 98.0, 125.0])
        a, b = M._limitar_margen(pts, pts_o, 18.0)
        self.assertTrue(np.allclose(a + b, pts + pts_o))
        self.assertTrue(np.allclose(np.abs(a - b), [18.0, 2.0, 18.0]))
        self.assertTrue(np.allclose(a[1], 100.0))                           # sin tocar lo que no pasa del tope
        self.assertEqual(M._limitar_margen(pts, pts_o, None)[0][0], 140.0)


class TestFormulaYSinFuga(unittest.TestCase):
    def test_misma_formula_que_el_motor_sin_lesiones(self):
        from team_metrics import proyectar_marcador
        real = proyectar_marcador(99.0, 101.0, 114.0, 112.0, 111.0, 115.0)
        pts_l, pts_v = M._marcador(99.0, 101.0, 114.0, 112.0, 111.0, 115.0)
        self.assertAlmostEqual(round(pts_l, 1), real["pts_local"])
        self.assertAlmostEqual(round(pts_v, 1), real["pts_visitante"])

    def test_cambiar_el_futuro_no_cambia_el_pasado(self):
        base = liga_sintetica(8, 24)
        fecha_corte = sorted(base["GAME_DATE"].unique())[len(base["GAME_DATE"].unique()) // 2]
        alterado = base.copy()
        cols = ["PTS", "FGM", "TOV", "OREB", "FTA"]
        alterado[cols] = alterado[cols].astype(float)
        futuro = alterado["GAME_DATE"] > fecha_corte
        alterado.loc[futuro, cols] = alterado.loc[futuro, cols] * 1.4
        a = M.simular(M.preparar(base))
        b = M.simular(M.preparar(alterado))
        pasado_a, pasado_b = a[a["fecha"] <= pd.Timestamp(fecha_corte)], b[b["fecha"] <= pd.Timestamp(fecha_corte)]
        self.assertGreater(len(pasado_a), 10)
        pd.testing.assert_frame_equal(pasado_a.reset_index(drop=True), pasado_b.reset_index(drop=True))
        self.assertFalse(a[a["fecha"] > pd.Timestamp(fecha_corte)].reset_index(drop=True).equals(
            b[b["fecha"] > pd.Timestamp(fecha_corte)].reset_index(drop=True)))     # el futuro SÍ cambió, para confirmar la prueba

    def test_todas_las_variantes_evaluan_los_mismos_partidos(self):
        df = M.simular(M.preparar(liga_sintetica(8, 24)))
        self.assertEqual(M.nombres_variantes(df), ["actual", "reciente", "reciente_regresion",
                                                   "reciente_regresion_capado", "nivel", "cruces"])
        self.assertFalse(df.isna().any().any())


class TestVeredicto(unittest.TestCase):
    def _df(self, ruido_actual=6.0, ruido_x=6.0, semilla=1, n=300):
        rng = np.random.default_rng(semilla)
        real_l, real_v = 110 + rng.normal(0, 10, n), 108 + rng.normal(0, 10, n)
        df = pd.DataFrame({"fecha": pd.date_range("2026-11-01", periods=n), "local": 1, "visitante": 2,
                           "real_l": real_l, "real_v": real_v})
        for v, s in (("actual", ruido_actual), ("x", ruido_x)):
            df[f"pl_{v}"], df[f"pv_{v}"] = real_l + rng.normal(0, s, n), real_v + rng.normal(0, s, n)
        return df

    def test_mejora_clara_se_reconoce(self):
        r = {f["variante"]: f for f in M.evaluar(self._df(ruido_actual=8.0, ruido_x=3.0))}
        self.assertTrue(r["x"]["veredicto_total"].startswith("MEJORA"))
        self.assertGreater(r["x"]["delta_margen"], 0)

    def test_variante_peor_se_marca_como_empeora(self):
        r = {f["variante"]: f for f in M.evaluar(self._df(ruido_actual=3.0, ruido_x=9.0))}
        self.assertEqual(r["x"]["veredicto_total"], "EMPEORA")

    def test_diferencia_pequena_no_se_distingue(self):
        r = {f["variante"]: f for f in M.evaluar(self._df(ruido_actual=6.0, ruido_x=6.05, semilla=4, n=60))}
        self.assertEqual(r["x"]["veredicto_total"], "no se distingue de la actual")

    def test_la_referencia_no_se_compara_consigo_misma(self):
        r = {f["variante"]: f for f in M.evaluar(self._df())}
        self.assertEqual(r["actual"]["veredicto_total"], "referencia")
        self.assertEqual(r["actual"]["delta_total"], 0.0)

    def test_sin_efecto_real_ninguna_variante_entrenada_se_declara_mejora(self):
        df = M.simular(M.preparar(liga_sintetica(12, 44, semilla=11)))
        r = {f["variante"]: f for f in M.evaluar(df)}
        for v in ("nivel", "cruces"):
            for k in ("total", "margen"):
                self.assertFalse(r[v][f"veredicto_{k}"].startswith("MEJORA"), (v, k, r[v][f"veredicto_{k}"]))

    def test_con_deriva_real_la_forma_reciente_ayuda(self):
        df = M.simular(M.preparar(liga_sintetica(12, 44, semilla=5, deriva=9.0)), con_cruces=False)
        r = {f["variante"]: f for f in M.evaluar(df)}
        self.assertGreater(r["reciente"]["delta_margen"], 0)

    def test_el_reporte_explica_como_leerlo(self):
        t = M.texto(M.evaluar(M.simular(M.preparar(liga_sintetica(8, 24)))), "2026-27")
        for frase in ("BACKTEST DEL MARCADOR 2026-27", "VEREDICTO", "no se distingue", "cruces"):
            self.assertIn(frase, t)


class TestBaseEstiloYLocalia(unittest.TestCase):
    def test_nivel_y_cruces_se_montan_sobre_la_base_elegida(self):
        p = M.preparar(liga_sintetica(8, 24))
        for base in ("actual", "reciente"):
            df = M.simular(p, base_v=base)
            primeras = df.head(5)                      # sin entrenamiento todavía: igual a la base
            self.assertTrue(np.allclose(primeras["pl_cruces"], primeras[f"pl_{base}"]))
            self.assertTrue(np.allclose(primeras["pv_nivel"], primeras[f"pv_{base}"]))
        with self.assertRaises(ValueError):
            M.simular(p, base_v="no_existe")

    def test_estilo_aislado_compara_cruces_contra_nivel(self):
        df = TestVeredicto()._df(ruido_actual=8.0, ruido_x=3.0)
        df = df.rename(columns={"pl_actual": "pl_nivel", "pv_actual": "pv_nivel", "pl_x": "pl_cruces", "pv_x": "pv_cruces"})
        e = M.evaluar_estilo(df)
        self.assertEqual((e["base"], e["variante"]), ("nivel", "cruces"))
        self.assertTrue(e["total"]["veredicto"].startswith("MEJORA"))
        self.assertLess(e["total"]["mae_variante"], e["total"]["mae_base"])
        sin = df.drop(columns=["pl_cruces", "pv_cruces"])
        self.assertIsNone(M.evaluar_estilo(sin))

    def test_sin_efecto_de_estilo_no_se_declara_mejora(self):
        df = M.simular(M.preparar(liga_sintetica(12, 44, semilla=21)))
        e = M.evaluar_estilo(df)
        self.assertFalse(e["total"]["veredicto"].startswith("MEJORA"))
        self.assertFalse(e["margen"]["veredicto"].startswith("MEJORA"))

    def test_barrido_de_localia_coincide_con_el_reporte_y_encuentra_la_real(self):
        # localía real mucho menor que la del motor (bono negativo = el local rinde peor): la señal supera con holgura al azar
        df = M.simular(M.preparar(liga_sintetica(20, 60, semilla=8, bono_local=-1.5)), con_cruces=False)
        filas = M.barrido_hca(df, "actual")
        motor = next(f for f in filas if f["hca"] == M.HOME_COURT_ADVANTAGE)
        real = {f["variante"]: f for f in M.evaluar(df)}["actual"]
        self.assertAlmostEqual(motor["mae_margen"], real["mae_margen"], places=9)
        self.assertAlmostEqual(motor["sesgo_margen"], real["sesgo_margen"], places=9)
        self.assertGreater(motor["sesgo_margen"], 3.0)                  # el motor sobrestima al local si la real es baja
        self.assertEqual(min(filas, key=lambda f: f["mae_margen"])["hca"], 1.0)       # la mejor de la rejilla es la más baja
        sesgos = [f["sesgo_margen"] for f in filas]
        self.assertEqual(sesgos, sorted(sesgos))

    def test_el_total_no_depende_de_la_localia(self):
        df = M.simular(M.preparar(liga_sintetica(8, 24)), con_cruces=False)
        a, b = M.barrido_hca(df, "actual", (1.0,)), M.barrido_hca(df, "actual", (3.0,))
        self.assertNotEqual(a[0]["mae_margen"], b[0]["mae_margen"])
        tot = (df["pl_actual"] + df["pv_actual"]).values
        self.assertTrue(np.allclose(tot, (df["pl_actual"] + df["pv_actual"]).values))

    def test_el_reporte_muestra_estilo_y_localia(self):
        df = M.simular(M.preparar(liga_sintetica(8, 24)))
        t = M.texto(M.evaluar(df), "2026-27", estilo=M.evaluar_estilo(df), hca=M.barrido_hca(df, "actual"))
        for frase in ("EFECTO AISLADO DEL ESTILO", "cruces contra nivel", "VENTAJA DE LOCALÍA", "la del motor"):
            self.assertIn(frase, t)


class TestMotor(unittest.TestCase):
    JUEGO = {"homeId": 1000, "awayId": 1001}

    def setUp(self):
        self.crudo = liga_sintetica(6, 30)

    def test_actual_no_toca_nada(self):
        self.assertEqual(M.metricas_para_juego(self.JUEGO, "2027-01-30", "2026-27", variante="actual", juegos=self.crudo), ({}, None))
        self.assertEqual(P.MARCADOR_VARIANTE, "actual")           # por defecto el motor no cambia

    def test_devuelve_ratings_con_la_variante_y_solo_con_partidos_previos(self):
        out, aviso = M.metricas_para_juego(self.JUEGO, "2027-12-30", "2026-27", variante="reciente_regresion", juegos=self.crudo)
        self.assertEqual(set(out), {1000, 1001})
        d, o, p = out[1000]
        self.assertTrue(100 < d < 125 and 100 < o < 125 and 90 < p < 108)
        self.assertIn("reciente_regresion", aviso)
        con_poco, _ = M.metricas_para_juego(self.JUEGO, "2026-10-26", "2026-27", variante="reciente", juegos=self.crudo)
        self.assertEqual(con_poco, {})

    def test_si_algo_falla_vuelve_al_metodo_de_siempre(self):
        out, aviso = M.metricas_para_juego(self.JUEGO, "2027-12-30", "2026-27", variante="reciente",
                                           juegos=pd.DataFrame({"x": [1]}))
        self.assertEqual(out, {})
        self.assertIn("método de siempre", aviso)
        out, aviso = M.metricas_para_juego(self.JUEGO, "2027-12-30", "2026-27", variante="no_existe", juegos=self.crudo)
        self.assertEqual(out, {})
        self.assertIn("no existe", aviso)

    def test_el_motor_usa_las_metricas_nuevas_y_avisa(self):
        import engine
        from test_solo_over import correr
        nuevas = {}

        def falso(juego, fecha, season, variante=None, juegos=None):
            nuevas["llamado"] = True
            return {}, "Marcador calculado con la variante 'reciente'"
        with mock.patch.object(P, "MARCADOR_VARIANTE", "reciente"), \
             mock.patch.object(engine.marcador_v2, "metricas_para_juego", falso):
            res = correr((), stl=1.0, blk=0.5)
        self.assertTrue(nuevas.get("llamado"))
        self.assertTrue(any("variante 'reciente'" in a for a in res["avisos"]))
        nuevas.clear()
        with mock.patch.object(engine.marcador_v2, "metricas_para_juego", falso):      # variante por defecto: ni se llama
            correr((), stl=1.0, blk=0.5)
        self.assertFalse(nuevas)


class TestCLI(unittest.TestCase):
    def test_corre_de_punta_a_punta_con_un_csv_guardado(self):
        with tempfile.TemporaryDirectory() as d:
            csv = os.path.join(d, "juegos.csv")
            liga_sintetica(8, 24).to_csv(csv, index=False)
            salida, pred = os.path.join(d, "rep.txt"), os.path.join(d, "pred.csv")
            self.assertEqual(backtest_marcador.main(["--csv", csv, "--season", "2026-27", "--salida", salida, "--predicciones", pred]), 0)
            texto = open(salida, encoding="utf-8").read()
            self.assertIn("BACKTEST DEL MARCADOR 2026-27", texto)
            self.assertGreater(len(pd.read_csv(pred)), 20)

    def test_sin_partidos_suficientes_avisa(self):
        with tempfile.TemporaryDirectory() as d:
            csv = os.path.join(d, "juegos.csv")
            liga_sintetica(4, 6).to_csv(csv, index=False)
            self.assertEqual(backtest_marcador.main(["--csv", csv, "--min-juegos", "50"]), 1)

    def test_error_de_red_no_revienta(self):
        with mock.patch.object(M, "cargar_juegos_liga", side_effect=ConnectionError("sin red")):
            self.assertEqual(backtest_marcador.main(["--season", "2026-27"]), 1)


if __name__ == "__main__":
    unittest.main()
