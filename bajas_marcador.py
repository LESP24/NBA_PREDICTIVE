"""
Ajuste del marcador, total y spread por jugadores lesionados (OUT / QUESTIONABLE).
Todo puro: no descarga nada. No toca los props (el motor de jugadores sigue usando la proyección base).

Para cada baja:
  1. Producción propia = puntos por partido de sus últimos partidos jugados (ya refleja minutos, tiros y uso);
     opcionalmente + BAJAS_MARC_PESO_AST * asistencias.
  2. Se pondera por estatus (OUT 100%, QUESTIONABLE 50%, configurable).
  3. No se resta completo: los compañeros recuperan BAJAS_MARC_REEMPLAZO de esa producción.
  4. Tope por jugador y tope por equipo (cuando faltan varias estrellas la caída no se acumula sin límite).
  5. Si el jugador es defensor clave o pívot, el rival suma un bono menor (con su propio tope).
Los coeficientes por defecto en parametros.py son puntos de partida SIN calibrar: se validan con evaluar_partidos.py.
"""
import pandas as pd

import parametros as P


def _col(df, nombre):
    return df[nombre] if nombre in df.columns else pd.Series([0.0] * len(df), index=df.index)


def impacto_jugador(df, posicion=""):
    """Producción reciente del jugador o None si no hay datos suficientes.
    Devuelve {pts, ast, min, uso, stocks, def_clave, dias_ultimo} (dias_ultimo se completa fuera)."""
    if df is None or df.empty or "MIN" not in df.columns or "PTS" not in df.columns:
        return None
    j = df[df["MIN"] > 0].head(P.BAJAS_MARC_JUEGOS)
    if len(j) < P.BAJAS_MARC_MIN_JUEGOS:
        return None
    pts, ast = float(j["PTS"].mean()), float(_col(j, "AST").mean())
    minutos = float(j["MIN"].mean())
    uso = float((_col(j, "FGA") + 0.44 * _col(j, "FTA") + _col(j, "TOV")).mean())     # posesiones usadas por partido
    stocks = float((_col(j, "STL") + _col(j, "BLK")).mean())
    pivote = "C" in str(posicion or "").upper()
    def_clave = minutos >= P.BAJAS_MARC_MIN_ROTACION and (stocks >= P.BAJAS_MARC_DEF_STOCKS_MIN or pivote)
    return {"pts": pts, "ast": ast, "min": minutos, "uso": uso, "stocks": stocks, "def_clave": bool(def_clave)}


def ajuste_equipo(items, fecha):
    """
    items: lista de (nombre, estatus, game_log, posicion).
    Devuelve {"perdida_propia": pts que pierde el equipo, "bono_rival": pts que gana el rival, "detalle": [...],
              "ignorados": [...]}.
    """
    fecha = pd.to_datetime(fecha)
    perdida, bono, detalle, ignorados = 0.0, 0.0, [], []
    for nombre, estatus, df, posicion in items:
        peso = P.BAJAS_MARC_PESO_ESTATUS.get(estatus, 0.0)
        if peso <= 0:
            continue
        imp = impacto_jugador(df, posicion)
        if imp is None:
            ignorados.append({"jugador": nombre, "motivo": "sin historial suficiente"})
            continue
        dias = (fecha - pd.to_datetime(df["GAME_DATE"].iloc[0])).days if "GAME_DATE" in df.columns else 0
        if dias > P.BAJAS_MARC_DIAS_MAX:
            ignorados.append({"jugador": nombre, "motivo": f"ausente hace {dias} días: ya está en los ratings"})
            continue
        bruto = imp["pts"] + P.BAJAS_MARC_PESO_AST * imp["ast"]
        propia = min(bruto * (1.0 - P.BAJAS_MARC_REEMPLAZO), P.BAJAS_MARC_TOPE_JUGADOR) * peso
        rival = P.BAJAS_MARC_BONO_RIVAL * peso if imp["def_clave"] else 0.0
        perdida += propia
        bono += rival
        detalle.append({"jugador": nombre, "estatus": estatus, "pts": round(imp["pts"], 1),
                        "minutos": round(imp["min"], 1), "uso": round(imp["uso"], 1),
                        "propia": round(propia, 1), "rival": round(rival, 1), "def_clave": imp["def_clave"]})
    detalle.sort(key=lambda d: -d["propia"])
    return {"perdida_propia": min(perdida, P.BAJAS_MARC_TOPE_EQUIPO),
            "perdida_propia_sin_tope": perdida,
            "bono_rival": min(bono, P.BAJAS_MARC_TOPE_BONO_RIVAL),
            "detalle": detalle, "ignorados": ignorados}