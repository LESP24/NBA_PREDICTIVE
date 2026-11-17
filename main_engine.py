import logging
import sys
from datetime import date, datetime, timedelta

from daily_schedule import get_daily_games
from engine import analizar_partido
from formato import a_texto
from pick_log import registrar_lineas, registrar_picks
from utils import fecha_a_season
from injury_report import cargar_reporte, resumen_resoluciones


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

    # Cargar reporte de lesiones y mostrar bloque de nombres
    reporte, actualizado = cargar_reporte()
    resoluciones = resumen_resoluciones()

    print("\n📊 NOMBRES DEL REPORTE DE LESIONES:")
    resueltos = []
    no_aplicados = []
    for r in resoluciones:
        nombre_original, estatus, estado, clave, nombre_resuelto, candidatos = r
        if estado == "RESUELTO":
            resueltos.append((nombre_original, nombre_resuelto))
        elif estado in ("AMBIGUO", "SIN_COINCIDENCIA"):
            candidato_str = "; ".join(candidatos) if candidatos else ""
            no_aplicados.append((nombre_original, candidato_str, estado))

    # Mostrar resolutos
    if resueltos:
        print("  Resueltos:")
        for original, resuelto in resueltos:
            print(f"    {original} -> {resuelto}")

    # Mostrar no aplicados
    if no_aplicados:
        print("  No aplicados:")
        for original, candidatos_txt, estado in no_aplicados:
            print(f"    {original} ({estado}) - candidatos: {candidatos_txt or ''}. ESCRÍBETE CON EL NOMBRE COMPLETO.")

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

    # Las líneas analizadas se guardan SIEMPRE (con o sin picks): sin esto no hay forma de medir el modelo
    # contra la línea del casino sin sesgo de selección.
    try:
        print(f"📈 {registrar_lineas(res)} líneas analizadas guardadas en el registro de líneas (picks.db)")
    except Exception as e:
        print(f"⚠️ No se pudieron guardar las líneas analizadas: {e}")

    if (res["picks"] or res["picks_partido"]) and input("\n¿Guardar estas jugadas en el registro? [S/n]: ").strip().lower() != "n":
        print(f"🗂️ {registrar_picks(res)} jugadas guardadas en picks.db")


if __name__ == "__main__":
    main()