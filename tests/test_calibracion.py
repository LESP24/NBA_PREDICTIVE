import unittest

import calibracion as C
import edge_model as E


class TestCalibracionBasica(unittest.TestCase):
    def test_probabilidades_entre_0_y_1(self):
        for mercado in ("player_points", "player_rebounds", "player_assists", "player_threes"):
            for direccion in ("OVER", "UNDER"):
                r = C.evaluar_linea(mercado, direccion, 5.5, 5.0, 2.0, 28.0, 0.45, 0.48)
                for clave in ("p_final", "p_mercado", "p_estres"):
                    self.assertGreaterEqual(r[clave], 0.0)
                    self.assertLessEqual(r[clave], 1.0)

    def test_over_y_under_suman_uno(self):
        o = C.evaluar_linea("player_rebounds", "OVER", 5.5, 5.0, 2.0, 28.0, 0.45, 0.48)
        u = C.evaluar_linea("player_rebounds", "UNDER", 5.5, 5.0, 2.0, 28.0, 0.45, 0.48)
        self.assertAlmostEqual(o["p_final"] + u["p_final"], 1.0, places=9)
        self.assertAlmostEqual(o["p_mercado"] + u["p_mercado"], 1.0, places=9)

    def test_puntos_over_queda_bloqueado(self):
        r = C.evaluar_linea("player_points", "OVER", 15.5, 18.0, 6.0, 30.0, 0.62, 0.52)
        self.assertFalse(r["aprobado"])
        self.assertTrue(r["motivos"])

    def test_estres_baja_la_probabilidad_de_un_under(self):
        base = C.prob_lado(C.prob_over_normal(20.5, 16.0, C.sigma_ajustada("player_points", 5.0)), "UNDER")
        estres, minutos = C.prob_estres("player_points", "UNDER", 20.5, 16.0, 5.0, 30.0)
        self.assertLess(estres, base)
        self.assertGreater(minutos, 30.0)


class TestDistribucionComoElMotor(unittest.TestCase):
    """La prueba de estres debe usar la misma distribucion que el motor para cada mercado."""

    def _esperada(self, mercado, direccion, linea, proy, sigma, min_proy, dist):
        _, m_est = C.prob_estres(mercado, direccion, linea, proy, sigma, min_proy)
        razon = m_est / min_proy
        p_o, p_u, _ = E.probabilidades(proy * razon, C.sigma_ajustada(mercado, sigma) * razon ** 0.5, linea, dist)
        p_over = p_o / (p_o + p_u)
        return p_over if direccion == "OVER" else 1.0 - p_over

    def test_conteo_usa_la_distribucion_de_conteo(self):
        for mercado in ("player_assists", "player_rebounds", "player_threes"):
            p, _ = C.prob_estres(mercado, "OVER", 2.5, 2.3, 1.5, 25.0)
            esperada = self._esperada(mercado, "OVER", 2.5, 2.3, 1.5, 25.0, "conteo")
            self.assertAlmostEqual(p, esperada, places=6)

    def test_puntos_sigue_siendo_normal(self):
        p, _ = C.prob_estres("player_points", "UNDER", 20.5, 16.0, 5.0, 30.0)
        esperada = self._esperada("player_points", "UNDER", 20.5, 16.0, 5.0, 30.0, "normal")
        self.assertAlmostEqual(p, esperada, places=6)


class TestTopeDeEdge(unittest.TestCase):
    """El tope de 8pp se calibro con el edge del motor (mezcla 50/50), no con el calibrado."""

    ARGS = ("player_rebounds", "UNDER", 5.5, 4.0, 2.0, 28.0, 0.30, 0.45)

    def test_edge_alto_del_motor_se_descarta(self):
        r = C.evaluar_linea(*self.ARGS, edge_motor_pp=10.0)
        self.assertFalse(r["aprobado"])
        self.assertTrue(any("edge" in m for m in r["motivos"]))

    def test_edge_moderado_del_motor_no_descarta_por_edge(self):
        r = C.evaluar_linea(*self.ARGS, edge_motor_pp=5.0)
        self.assertFalse(any("edge" in m for m in r["motivos"]))

    def test_sin_edge_del_motor_sigue_funcionando(self):
        r = C.evaluar_linea(*self.ARGS)
        self.assertIn("edge_pp", r)


if __name__ == "__main__":
    unittest.main()