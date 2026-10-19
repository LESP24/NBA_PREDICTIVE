"""
BACKTEST DE LA PROYECCIÓN con una temporada ya terminada. No usa cuotas.

    python backtest.py                 # temporada pasada, 60 jugadores con más minutos
    python backtest.py 2025-26 80      # temporada y número de jugadores

Para cada partido de la temporada, el motor proyecta usando SOLO los partidos anteriores a esa fecha
(sin datos futuros) y compara con lo que pasó de verdad. Responde dos preguntas:

  1. ¿La proyección se equivoca menos que simples promedios (últimos 20 y últimos 5 juegos)?
  2. ¿Sus probabilidades están calibradas? (cuando dice 60%, ¿acierta ~60%?)

Limitaciones: no incluye lesiones ni límites de minutos conocidos en ese momento, y el ajuste por rival y
ritmo queda neutro (no hay ratings históricos por fecha). El motor real tiene esa información, así que
puede rendir distinto. Y NO mide ventaja contra el mercado: eso solo se sabe con cuotas reales.

La primera corrida descarga ~2 historiales por jugador (varios minutos); después usa la caché.
"""
import math
import sys
from datetime import date

import pandas as pd

import parametros as P
from edge_model import probabilidades
from projection import proyectar_jugador
from utils import fecha_a_season, season_anterior

MERCADOS_BACKTEST = ["player_points", "player_rebounds", "player_assists", "player_points_rebounds_assists"]
OFFSETS_SIGMA = (-1.0, -0.5, 0.0, 0.5, 1.0)   # líneas sintéticas a distintas distancias de la proyección


def _inicio(season):
    return pd.Timestamp(int(season[:4]), 9, 1)


def _fin(season):
    return pd.Timestamp(int(season[:4]) + 1, 9, 1)


def evaluar_jugador(df_total, season, mercados=MERCADOS_BACKTEST, filas=None, calib=None):
    """
    df_total: game log del jugador con la temporada objetivo y anteriores.
    Agrega a 'filas' un registro por partido y mercado, y a 'calib' uno por línea sintética.
    """
    filas = [] if filas is None else filas
    calib = [] if calib is None else calib

    df_total = df_total.sort_values("GAME_DATE", ascending=False).reset_index(drop=True)
    objetivo = df_total[(df_total["GAME_DATE"] >= _inicio(season)) & (df_total["GAME_DATE"] < _fin(season))]

    for _, juego in objetivo.iterrows():
        previo = df_total[df_total["GAME_DATE"] < juego["GAME_DATE"]]   # nada del futuro
        if len(previo) < P.MIN_PARTIDOS:
            continue

        matchup = str(juego["MATCHUP"])
        es_local = "vs." in matchup
        rival = matchup.split()[-1]

        for mercado in mercados:
            info = P.MERCADOS[mercado]
            proy = proyectar_jugador(previo, mercado, juego["GAME_DATE"], rival, es_local)
            if proy is None:
                continue

            cols = info["cols"]
            real = float(juego[cols].sum())
            serie = previo[previo["MIN"] > 0][cols].sum(axis=1)
            filas.append({
                "mercado": mercado, "fecha": juego["GAME_DATE"], "pred": proy["media"], "sigma": proy["sigma"],
                "real": real, "base20": float(serie.head(20).mean()), "base5": float(serie.head(5).mean()),
            })

            for k in OFFSETS_SIGMA:
                linea = math.floor(proy["media"] + k * proy["sigma"]) + 0.5
                if linea <= 0:
                    continue
                p_over = probabilidades(proy["media"], proy["sigma"], linea, info["dist"])[0]
                calib.append({"mercado": mercado, "p_over": p_over, "acierto": 1.0 if real > linea else 0.0})

    return filas, calib


def resumir(filas, calib):
    if not filas:
        return "Sin datos suficientes para el backtest."

    df = pd.DataFrame(filas)
    nombres = {k: v["nombre"] for k, v in P.MERCADOS.items()}
    L = [f"BACKTEST: {len(df)} proyecciones de {df['fecha'].dt.date.min()} a {df['fecha'].dt.date.max()}", ""]
    L.append("Error absoluto medio (MAE; menor es mejor) y sesgo (positivo = el modelo proyecta de más):")

    ganados = perdidos = 0
    mercados = list(df["mercado"].unique())
    for mercado in mercados:
        d = df[df["mercado"] == mercado]
        err = (d["pred"] - d["real"]).abs()
        mae_m, mae20, mae5 = err.mean(), (d["base20"] - d["real"]).abs().mean(), (d["base5"] - d["real"]).abs().mean()
        sesgo = (d["pred"] - d["real"]).mean()
        cobertura = ((d["real"] - d["pred"]).abs() <= d["sigma"]).mean()
        mejor_base = min(mae20, mae5)
        if mae_m < mejor_base * 0.99:
            veredicto, ganados = "✅ gana a los promedios", ganados + 1
        elif mae_m > mejor_base * 1.01:
            veredicto, perdidos = "⚠️ peor que un promedio simple", perdidos + 1
        else:
            veredicto = "≈ empata con el mejor promedio"
        L.append(f"  {nombres[mercado]:<12} n={len(d):<5} modelo {mae_m:5.2f} | prom.20 {mae20:5.2f} | "
                 f"prom.5 {mae5:5.2f} | sesgo {sesgo:+.2f} | dentro de ±1σ: {cobertura * 100:.0f}% {veredicto}")
    L.append(f"\nGana a los promedios en {ganados}, empata en {len(mercados) - ganados - perdidos} y es peor en "
             f"{perdidos} de {len(mercados)} mercados.")
    if perdidos:
        L.append("Si un mercado sale peor que un promedio simple, no te fíes de sus jugadas hasta entender por qué.")

    if calib:
        c = pd.DataFrame(calib)
        L.append("\nCalibración (probabilidad predicha de pasar una línea → frecuencia real):")
        bordes = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0001]
        brecha_ponderada, total = 0.0, 0
        for lo, hi in zip(bordes[:-1], bordes[1:]):
            t = c[(c["p_over"] >= lo) & (c["p_over"] < hi)]
            if len(t) < 30:
                continue
            pred, real = t["p_over"].mean(), t["acierto"].mean()
            brecha_ponderada += abs(pred - real) * len(t)
            total += len(t)
            L.append(f"  {lo * 100:3.0f}-{min(hi, 1) * 100:3.0f}%: predicho {pred * 100:4.1f}% → real {real * 100:4.1f}% (n={len(t)})")
        if total:
            L.append(f"  Brecha media entre predicho y real: {brecha_ponderada / total * 100:.1f} puntos "
                     "(menos de ~3 es buena; más de ~6 pide revisar sigma o los ajustes)")

    L.append("\nRecuerda: esto no incluye lesiones ni minutos conocidos y no mide ventaja contra el mercado.")
    return "\n".join(L)


# ---------------------------------------------------------------------------
# DATOS REALES
# ---------------------------------------------------------------------------
def cargar_logs(season, n_jugadores, progreso=print):
    """{nombre: game log (temporada + anterior)} de los jugadores con más minutos de esa temporada."""
    from nba_api.stats.endpoints import leaguedashplayerstats
    from fetch_data import _descargar_gamelog

    tabla = leaguedashplayerstats.LeagueDashPlayerStats(
        season=season, per_mode_detailed="PerGame", timeout=30).get_data_frames()[0]
    tabla = tabla[tabla["GP"] >= 40].sort_values("MIN", ascending=False).head(n_jugadores)

    logs = {}
    for i, (_, f) in enumerate(tabla.iterrows(), 1):
        pid = int(f["PLAYER_ID"])
        try:
            partes = [_descargar_gamelog(pid, s, P.TTL_GAMELOG_ANTERIOR_HORAS)
                      for s in (season, season_anterior(season))]
        except Exception as e:
            progreso(f"[{i}/{len(tabla)}] {f['PLAYER_NAME']}: error ({e}), se omite")
            continue
        partes = [d for d in partes if not d.empty]
        if partes:
            logs[f["PLAYER_NAME"]] = pd.concat(partes, ignore_index=True)
        progreso(f"[{i}/{len(tabla)}] {f['PLAYER_NAME']}")
    return logs


def main():
    season = sys.argv[1] if len(sys.argv) > 1 else season_anterior(fecha_a_season(str(date.today())))
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    print(f"Backtest de la temporada {season} con hasta {n} jugadores...")

    try:
        logs = cargar_logs(season, n)
    except Exception as e:
        raise SystemExit(f"🔴 No se pudieron descargar los datos: {e}")

    filas, calib = [], []
    for nombre, df in logs.items():
        evaluar_jugador(df, season, filas=filas, calib=calib)
    print("\n" + resumir(filas, calib))


if __name__ == "__main__":
    main()
