import logging
import sys
from datetime import date, datetime, timedelta

from daily_schedule import get_daily_games
from engine import analizar_partido
import oportunidades_contexto
from formato import a_texto, lineas_reporte_lesiones_completo
from pick_log import actualizar_cierres, estimar_cierre, registrar_lineas, registrar_partido, registrar_picks
import parametros as P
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


def calificar_cli():
    """python main_engine.py calificar [AAAA-MM-DD]
    Descarga los resultados del día anterior (o de esa fecha), rellena valor_real y minutos_real de las jugadas pendientes, las califica,
    guarda marcador final, pérdidas y tiros libres intentados de cada partido y muestra el informe de validación."""
    logging.basicConfig(level=logging.WARNING)
    fecha = None
    if len(sys.argv) > 2:
        try:
            fecha = str(datetime.strptime(sys.argv[2], "%Y-%m-%d").date())
        except ValueError:
            raise SystemExit("Uso: python main_engine.py calificar [YYYY-MM-DD]")
    print(oportunidades_contexto.texto_calificacion(oportunidades_contexto.calificar(fecha)))
    return 0


def main():
    if len(sys.argv) > 1 and sys.argv[1].lower() == "calificar":
        return calificar_cli()
    logging.basicConfig(level=logging.WARNING)
    print("==========================================")
    print("🏀 MOTOR PREDICTIVO NBA (CONSOLA)")
    print("==========================================")

    # Peso del modelo frente al mercado (k): se regenera solo con 100 picks resueltos nuevos y se muestra de dónde viene
    try:
        from calibracion import descripcion_k
        from calibrar_k import regenerar_si_corresponde
        _estado_k, _msg_k = regenerar_si_corresponde()
        if _msg_k and _estado_k in ("regenerado", "error"):
            print(f"🎚️ {_msg_k}")
        print(f"🎚️ {descripcion_k()}")
    except Exception as e:      # el arranque nunca debe caerse por esto
        print(f"⚠️ No se pudo revisar calibracion_k.json ({type(e).__name__}).")

    # Oportunidades por contexto de días anteriores: rellena real y min_real con nba_api (solo si hay pendientes)
    if P.OPORT_CONTEXTO and P.OPORT_RELLENAR_AL_ARRANCAR:
        try:
            n_rell = oportunidades_contexto.rellenar_resultados()
            if n_rell:
                print(f"📥 {n_rell} oportunidades por contexto de días anteriores rellenadas con el resultado real "
                      "(python main_engine.py calificar para el informe completo)")
        except Exception as e:      # el arranque nunca debe caerse por esto
            print(f"⚠️ No se pudieron rellenar los resultados de oportunidades ({type(e).__name__}).")

    fecha = fecha_objetivo()
    print(f"Buscando partidos para la fecha: {fecha}")
    partidos = get_daily_games(fecha)
    if not partidos:
        print("No hay juegos para esta fecha.")
        return

    # Cargar reporte de lesiones y mostrar bloque de nombres
    reporte, actualizado = cargar_reporte()
    resoluciones = resumen_resoluciones()

    print(f"\n📊 REPORTE DE LESIONES (nombres completos){f' — actualizado {actualizado}' if actualizado else ''}:")
    for linea in lineas_reporte_lesiones_completo(resoluciones, actualizado):
        print(linea)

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

    # Oportunidades por contexto de jugador (rol que sube por las bajas): se muestran aparte y se guardan SIEMPRE para validar
    if P.OPORT_CONTEXTO:
        try:
            op = oportunidades_contexto.analizar(res, juego, fecha, fecha_a_season(fecha))
            bloque = oportunidades_contexto.texto(op)
            if bloque:
                print(bloque)
            n_op = oportunidades_contexto.registrar(op)
            if n_op:
                print(f"📈 {n_op} filas de oportunidades por contexto guardadas para validar (picks.db, tabla oportunidades_contexto)")
        except Exception as e:      # un fallo aquí nunca debe tumbar el análisis principal
            print(f"⚠️ No se pudo calcular las oportunidades por contexto ({type(e).__name__}: {e}).")

    # El marcador proyectado también se guarda siempre, para medir después si le gana a Vegas (evaluar_partidos.py)
    if P.REGISTRAR_PARTIDOS:
        try:
            if registrar_partido(res):
                print("📈 Marcador proyectado guardado en el registro de partidos (picks.db)")
        except Exception as e:
            print(f"⚠️ No se pudo guardar el marcador del partido: {e}")

    # los descartados y las alternativas también se guardan (marcados como tales) para medir su resultado posterior
    hay_algo = (res["picks"] or res["picks_partido"] or res.get("descartados") or res.get("alternativas"))
    if hay_algo and input("\n¿Guardar estas jugadas en el registro? [S/n]: ").strip().lower() != "n":
        n_of = len(res["picks"]) + len(res["picks_partido"])
        n_aparte = len(res.get("descartados") or []) + len(res.get("alternativas") or [])
        print(f"🗂️ {registrar_picks(res)} jugadas guardadas en picks.db ({n_of} oficiales + {n_aparte} "
              "descartadas/alternativas para medir; no cuentan en tus resúmenes)")

    # Opcional (Enter = saltar): guardar la línea actual de los picks ya registrados del día para calcular el CLV
    if P.OFRECER_CIERRE_EN_MOTOR:
        try:
            n_partidos, creditos = estimar_cierre(fecha)
            if n_partidos:
                resp = input(f"\n⏱️ CLV: hay picks guardados de {n_partidos} partido(s) del {fecha} sin línea de cierre. "
                             f"Guardar la línea ACTUAL gastaría {creditos} créditos de The Odds API. "
                             "Solo sirve antes de que empiece el partido. ¿Hacerlo ahora? [s / Enter para saltar]: ")
                if resp.strip().lower() in ("s", "si", "sí"):
                    print(f"📐 {actualizar_cierres(fecha)} picks con línea de cierre y CLV guardados")
        except Exception as e:
            print(f"⚠️ No se pudo guardar la línea de cierre ({type(e).__name__}).")


if __name__ == "__main__":
    main()