"""
Pruebas de registro de inputs en picks.db.
Usa una base de datos temporal para no tocar picks.db real.
"""
import os
import sys
import tempfile
import sqlite3
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pick_log import _migrar, registrar_picks, SCHEMA, _conectar, DB_PATH as ORIG_DB_PATH


class TestMigracionRegistroInputs(unittest.TestCase):
    def test_migracion_agrega_columnas_a_tabla_vieja_y_conserve_filas(self):
        """La migración agrega las nuevas columnas a una tabla vieja y conserva sus filas."""
        tmp = tempfile.mktemp(suffix=".db")
        if os.path.exists(tmp):
            os.unlink(tmp)
        try:
            import pick_log
            pick_log.DB_PATH = tmp
            # Crear la base "vieja" manualmente (SIN las 4 nuevas columnas)
            conn = sqlite3.connect(tmp)
            conn.row_factory = sqlite3.Row
            conn.execute("""CREATE TABLE picks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                creado TEXT DEFAULT CURRENT_TIMESTAMP,
                fecha TEXT NOT NULL,
                away TEXT, home TEXT, equipo TEXT,
                jugador TEXT NOT NULL, jugador_id INTEGER,
                mercado TEXT NOT NULL, direccion TEXT NOT NULL, fuente TEXT NOT NULL,
                linea REAL NOT NULL, precio REAL,
                proyeccion REAL, sigma REAL,
                prob_modelo REAL, prob_justa REAL, prob_final REAL, edge REAL, ev REAL,
                resultado TEXT, valor_real REAL,
                linea_cierre REAL, clv REAL,
                tipo_juego TEXT, factores TEXT
            )""")
            # Insertar fila vieja
            conn.execute(
                "INSERT INTO picks (fecha, away, home, equipo, jugador, jugador_id, mercado, direccion, "
                "fuente, linea, precio, proyeccion, sigma, prob_modelo, prob_justa, prob_final, edge, ev, "
                "resultado, valor_real) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                ("2026-01-01", "LAL", "BOS", "LAL", "Player", 1, "ML", "HOME", "Oficial", 200.0, 150.0,
                 25.0, 5.0, 60.0, 58.0, 10.0, 5.0, 5.0, "WIN", 20.0)
            )
            conn.commit()

            # Ejecutar _migrar sobre la base vieja (mismo connection)
            _migrar(conn)

            # Verificar columnas nuevas existen
            info = conn.execute("PRAGMA table_info(picks)").fetchall()
            nombres = {r["name"] for r in info}
            for col in ("minutos_proy", "flags", "ajuste_bajas", "companeros_out"):
                self.assertIn(col, nombres, f"Columna {col} no fue agregada por la migración")

            # Verificar fila vieja conservada con NULL en nuevas columnas
            filas = conn.execute("SELECT * FROM picks").fetchall()
            self.assertEqual(len(filas), 1, "La migración debería conservar la fila existente")
            fila = dict(filas[0])
            self.assertIsNone(fila.get("minutos_proy"), "minutos_proy debería ser NULL para fila vieja")
            self.assertIsNone(fila.get("flags"), "flags debería ser NULL para fila vieja")
            self.assertIsNone(fila.get("ajuste_bajas"), "ajuste_bajas debería ser NULL para fila vieja")
            self.assertIsNone(fila.get("companeros_out"), "companeros_out debería ser NULL para fila vieja")
            conn.close()
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def test_migracion_dos_veces_no_falla(self):
        """Correr la migración dos veces no falla."""
        tmp = tempfile.mktemp(suffix=".db")
        if os.path.exists(tmp):
            os.unlink(tmp)
        try:
            import pick_log
            pick_log.DB_PATH = tmp
            conn = _conectar()
            conn.close()
            # Ejecutar _migrar dos veces seguidas sobre la misma base
            conn2 = sqlite3.connect(tmp)
            conn2.row_factory = sqlite3.Row
            _migrar(conn2)
            _migrar(conn2)
            conn2.close()
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def test_registrar_pick_con_campos_nuevos(self):
        """Un pick con los campos nuevos se guarda y se lee igual usando registrar_picks."""
        tmp = tempfile.mktemp(suffix=".db")
        if os.path.exists(tmp):
            os.unlink(tmp)
        try:
            import pick_log
            pick_log.DB_PATH = tmp
            conn = _conectar()
            conn.close()

            res = {
                "fecha": "2026-01-01",
                "away": "LAL",
                "home": "BOS",
                "picks": [],
                "picks_partido": [],
                "tipo_juego": "regular",
                "factores_activos": [],
            }
            # Agregar un pick con campos nuevos
            pick = {
                "fecha": "2026-01-01",
                "away": "LAL",
                "home": "BOS",
                "equipo": "LAL",
                "jugador": "LeBron James",
                "jugador_id": 1,
                "mercado": "ML",
                "direccion": "HOME",
                "fuente": "Oficial",
                "linea": 200.0,
                "precio": 150.0,
                "proyeccion": 25.0,
                "sigma": 5.0,
                "prob_modelo": 60.0,
                "prob_justa": 58.0,
                "prob_final": 65.0,
                "edge": 10.0,
                "ev": 5.0,
                "minutos_proy": 32.5,
                "flags": ["Back-to-back"],
                "ajuste_bajas": True,
                "companeros_out": 2,
            }
            res["picks"].append(pick)

            count = registrar_picks(res)
            self.assertEqual(count, 1)

            # Leer de nuevo y verificar
            conn2 = sqlite3.connect(tmp)
            conn2.row_factory = sqlite3.Row
            filas = conn2.execute("SELECT * FROM picks WHERE jugador=?", ("LeBron James",)).fetchall()
            self.assertEqual(len(filas), 1, "Debería haber 1 fila insertada")
            for f in filas:
                fd = dict(f)
                self.assertEqual(fd["minutos_proy"], 32.5)
                self.assertEqual(fd["flags"], "Back-to-back")
                self.assertTrue(fd["ajuste_bajas"])
                self.assertEqual(fd["companeros_out"], 2)
            conn2.close()
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def test_registrar_pick_sin_campos_nuevos_guarda_null(self):
        """Un pick sin los campos nuevos se guarda con NULL usando registrar_picks."""
        tmp = tempfile.mktemp(suffix=".db")
        if os.path.exists(tmp):
            os.unlink(tmp)
        try:
            import pick_log
            pick_log.DB_PATH = tmp
            conn = _conectar()
            conn.close()

            res = {
                "fecha": "2026-01-01",
                "away": "LAL",
                "home": "BOS",
                "picks": [],
                "picks_partido": [],
                "tipo_juego": "regular",
                "factores_activos": [],
            }
            # Pick viejo SIN los nuevos campos
            pick_viejo = {
                "fecha": "2026-01-01",
                "away": "LAL",
                "home": "BOS",
                "equipo": "LAL",
                "jugador": "Old Player",
                "jugador_id": 2,
                "mercado": "ML",
                "direccion": "HOME",
                "fuente": "Oficial",
                "linea": 200.0,
                "precio": 150.0,
                "proyeccion": 25.0,
                "sigma": 5.0,
                "prob_modelo": 60.0,
                "prob_justa": 58.0,
                "prob_final": 65.0,
                "edge": 10.0,
                "ev": 5.0,
                # NOTA: sin minutos_proy, flags, ajuste_bajas, companeros_out
            }
            res["picks"].append(pick_viejo)

            count = registrar_picks(res)
            self.assertEqual(count, 1)

            # Leer de nuevo y verificar que los nuevos campos son NULL
            conn2 = sqlite3.connect(tmp)
            conn2.row_factory = sqlite3.Row
            filas = conn2.execute("SELECT * FROM picks WHERE jugador=?", ("Old Player",)).fetchall()
            self.assertEqual(len(filas), 1, "Debería haber 1 fila insertada")
            for f in filas:
                fd = dict(f)
                self.assertIsNone(fd.get("minutos_proy"), "minutos_proy debería ser NULL")
                self.assertIsNone(fd.get("flags"), "flags debería ser NULL")
                self.assertIsNone(fd.get("ajuste_bajas"), "ajuste_bajas debería ser NULL")
                self.assertIsNone(fd.get("companeros_out"), "companeros_out debería ser NULL")
            conn2.close()
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


if __name__ == "__main__":
    unittest.main()