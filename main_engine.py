import logging
import sys
from datetime import date, datetime, timedelta

from daily_schedule import get_daily_games
from engine import analizar_partido
from formato import a_texto
from pick_log import registrar_picks
from utils import fecha_a_season


def fecha_objetivo():
    """python main_engine.py            -> mañana
       python main_engine.py hoy        -> hoy
       python main_engine.py 2026-10-08 -> esa fecha"""
    arg = sys.argv[1].lower() if len(sys.argv) > 1 else "manana"
    if arg == "hoy":
        return str(date.today())
    if arg in ("manana", "mañana"):
        return str(date.today() + timedelta(days=1))
    try:
        return str(datetime.strptime(arg, "%Y-%m-%d").date())
    except ValueError:
        raise SystemExit("Uso: python main_engine.py [hoy|manana|YYYY-MM-DD]")


def main():
    logging.basicConfig(level=logging.WARNING)
    print("==========================================")
    print("🏀 MOTOR PREDICTIVO NBA (CONSOLA)")
    print("==========================================")

    fecha = fecha_objetivo()
    print(f"Buscando partidos para la fecha: {fecha}")
    partidos = get_daily_games(fecha)
    if not partidos:
        print("No hay juegos para esta fecha.")
        return

    print("\n📅 CARTELERA DE PARTIDOS:")
    for i, j in enumerate(partidos):
        print(f"[{i + 1}] {j['awayAlias']} (Visitante) vs {j['homeAlias']} (Local)")

    opcion = input("\n👉 Número del partido a analizar (o 'q' para salir): ").strip()
    if opcion.lower() == "q":
        return
    try:
        juego = partidos[int(opcion) - 1]
    except (ValueError, IndexError):
        print("🔴 Selección inválida.")
        return

    entrada = input("Total de Vegas manual (Enter para usar el de la API): ").strip()
    try:
        total_manual = float(entrada) if entrada else None
    except ValueError:
        print("⚠️ Total inválido, se ignora.")
        total_manual = None

    res = analizar_partido(juego, fecha, fecha_a_season(fecha), total_manual=total_manual, progreso=print)
    print("\n" + a_texto(res))

    if (res["picks"] or res["picks_partido"]) and input("\n¿Guardar estas jugadas en el registro? [S/n]: ").strip().lower() != "n":
        print(f"🗂️ {registrar_picks(res)} jugadas guardadas en picks.db")


if __name__ == "__main__":
    main()
