"""BACKTEST DEL MARCADOR (total y margen) con una temporada, SIN cuotas y con UNA sola descarga.

    python backtest_marcador.py                         # temporada en curso
    python backtest_marcador.py --season 2025-26        # una temporada terminada
    python backtest_marcador.py --csv juegos.csv        # usar un registro de partidos ya guardado (sin red)
    python backtest_marcador.py --salida reporte.txt --predicciones predicciones.csv

Cada partido se predice usando SOLO lo que se sabía antes de su fecha. Se comparan estas variantes contra el resultado real:
actual · reciente · reciente_regresion · reciente_regresion_capado · nivel (control) · cruces (Four Factors y frecuencia de
triples cruzados). Una variante "entra" solo si mejora con intervalo bootstrap corregido por comparaciones múltiples Y en las
dos mitades de la muestra. Es la validación fuera de muestra que pide tu lista: si no mejora, se quita.

Datos: nba_api es una librería gratuita (no tiene planes); esto usa un solo endpoint, LeagueGameLog (registro de partidos de
todos los equipos). Limitación: sin cuotas históricas no se puede comparar contra Vegas, solo entre variantes y contra el
marcador real. Para comparar contra la línea habría que ir guardando las líneas de cierre (ya lo hace picks.db).
"""
import argparse
import sys

import marcador_v2 as M
import parametros as P
from utils import fecha_a_season


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backtest del marcador del partido.")
    ap.add_argument("--season", help="temporada, p. ej. 2025-26 (por defecto, la en curso)")
    ap.add_argument("--csv", help="registro de partidos ya guardado (columnas de LeagueGameLog)")
    ap.add_argument("--salida", help="guardar el reporte en este archivo (UTF-8)")
    ap.add_argument("--predicciones", help="guardar la predicción de cada variante por partido en este CSV")
    ap.add_argument("--min-juegos", type=int, default=P.BACKTEST_MIN_JUEGOS)
    ap.add_argument("--sin-cruces", action="store_true", help="omitir las variantes entrenadas (nivel y cruces)")
    ap.add_argument("--base-cruces", default="reciente", choices=list(M.VARIANTES),
                    help="variante sobre la que se montan nivel y cruces (por defecto reciente)")
    ap.add_argument("--forzar-descarga", action="store_true", help="ignorar la caché")
    args = ap.parse_args(argv)

    from datetime import date
    season = args.season or fecha_a_season(str(date.today()))
    try:
        juegos = M.cargar_juegos_liga(season, ruta_csv=args.csv, forzar=args.forzar_descarga)
    except Exception as e:      # noqa: BLE001
        print(f"No se pudo obtener el registro de partidos de {season} ({type(e).__name__}). "
              "Revisa tu conexión o usa --csv con un archivo guardado.")
        return 1
    partidos = M.preparar(juegos)
    df = M.simular(partidos, min_juegos=args.min_juegos, con_cruces=not args.sin_cruces, base_v=args.base_cruces)
    if df.empty:
        print(f"No hay partidos evaluables en {season}: se necesitan al menos {args.min_juegos} juegos previos por equipo.")
        return 1
    reporte = M.texto(M.evaluar(df), season, estilo=M.evaluar_estilo(df), hca=M.barrido_hca(df, "actual"))
    if args.salida:
        with open(args.salida, "w", encoding="utf-8") as f:
            f.write(reporte + "\n")
        print(f"Reporte guardado en {args.salida}")
    else:
        print(reporte)
    if args.predicciones:
        df.to_csv(args.predicciones, index=False, encoding="utf-8-sig")
        print(f"Predicciones guardadas en {args.predicciones}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
