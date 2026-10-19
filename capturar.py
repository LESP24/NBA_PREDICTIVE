"""
Captura rápida de lesiones, límites de minutos y líneas de Draftea. Crea los JSON si no existen.
Correr SIEMPRE dentro de la carpeta del proyecto.

LESIONES Y MINUTOS
    python capturar.py lesion "Joel Embiid" OUT                # OUT | QUESTIONABLE | ACTIVE (lo quita)
    python capturar.py minutos "Anthony Edwards" 16            # límite de minutos conocido
    python capturar.py minutos "Anthony Edwards" quitar

LÍNEAS DE JUGADORES EN DRAFTEA (con su multiplicador, tal como aparece: 23.5+ paga 1.89x)
    python capturar.py linea "Anthony Edwards" pra 23.5 1.89
    python capturar.py linea "Anthony Edwards" pra 24.5 2.11   # varios umbrales del mismo mercado
    python capturar.py linea "Anthony Davis" rebotes 11.5      # sin multiplicador también vale
    Mercados: puntos, rebotes, asistencias, triples, robos, bloqueos, pra, pa, pr, ra

LÍNEAS DE PARTIDO EN DRAFTEA (visitante primero, como se ve en pantalla)
    python capturar.py partido MIN IND gana 1.70 2.16          # mult. visitante, mult. local
    python capturar.py partido MIN IND spread -2.5 1.90 1.90   # línea del VISITANTE, mult. visitante, mult. local
    python capturar.py partido MIN IND total 237.5 1.90 1.90   # línea, mult. over, mult. under

OTROS
    python capturar.py ver
    python capturar.py limpiar lesiones|lineas|todo
"""
import difflib
import sys

import injury_report
import lineas_draftea
from utils import normalizar_nombre

USO = __doc__


def _jugadores_activos():
    """{nombre_normalizado: nombre_completo} de la lista oficial (local, sin internet)."""
    try:
        from nba_api.stats.static import players
        return {normalizar_nombre(p["full_name"]): p["full_name"] for p in players.get_active_players()}
    except Exception:
        return {}


def resolver_nombre(nombre):
    """
    El motor compara nombres COMPLETOS: 'G Williams' no coincidiría con nadie y el jugador
    seguiría apareciendo como sano. Devuelve el nombre completo a guardar, o None si hay
    que corregirlo (en ese caso ya imprimió las opciones).
    """
    mapa = _jugadores_activos()
    if not mapa:
        return nombre   # sin lista local (nba_api no disponible): se guarda tal cual

    clave = normalizar_nombre(nombre)
    if clave in mapa:
        return mapa[clave]   # nombre oficial, con sus acentos

    partes = clave.split()
    candidatos = []
    if partes:
        apellido = partes[-1]
        if len(partes) == 1:
            candidatos = [n for k, n in mapa.items() if k.split()[-1] == apellido]
        else:
            candidatos = [n for k, n in mapa.items()
                          if k.split()[-1] == apellido and k.split()[0].startswith(partes[0])]
    if not candidatos:
        candidatos = [mapa[k] for k in difflib.get_close_matches(clave, mapa, n=5, cutoff=0.7)]

    if not candidatos:
        print(f"⚠️  No encontré a '{nombre}' entre los jugadores activos; se guarda tal cual. "
              "Verifica que sea el nombre completo y esté bien escrito.")
        return nombre

    if len(candidatos) == 1:
        respuesta = input(f"¿Quisiste decir '{candidatos[0]}'? [S/n]: ").strip().lower()
        return candidatos[0] if respuesta != "n" else None

    print(f"❓ '{nombre}' no coincide exactamente. ¿Cuál de estos?")
    for c in candidatos[:8]:
        print(f"   • {c}")
    print("   Vuelve a correr el comando con el nombre completo.")
    return None


def cmd_lesion(args):
    if len(args) != 2:
        raise SystemExit('Uso: python capturar.py lesion "Nombre Apellido" OUT|QUESTIONABLE|ACTIVE')
    nombre, estatus = args[0], args[1].upper()
    if estatus == "DOUBTFUL":
        print("ℹ️  DOUBTFUL se guarda como OUT (casi seguro no juega).")
        estatus = "OUT"
    nombre = resolver_nombre(nombre)
    if nombre is None:
        raise SystemExit(1)
    try:
        injury_report.set_injury_status(nombre, estatus)
    except ValueError as e:
        raise SystemExit(f"🔴 {e}")
    if estatus == "ACTIVE":
        print(f"✅ {nombre} quitado del reporte de lesiones.")
    else:
        print(f"✅ {nombre}: {estatus}")


def cmd_linea(args):
    if len(args) not in (3, 4):
        raise SystemExit('Uso: python capturar.py linea "Nombre Apellido" mercado valor [multiplicador]\n'
                         '  ej. linea "Anthony Edwards" pra 23.5 1.89')
    nombre, mercado = args[0], args[1]
    try:
        valor = float(args[2].replace(",", "."))
        precio = float(args[3].replace(",", ".")) if len(args) == 4 else None
    except ValueError:
        raise SystemExit("🔴 La línea y el multiplicador deben ser números.")

    nombre = resolver_nombre(nombre)
    if nombre is None:
        raise SystemExit(1)
    try:
        lineas_draftea.guardar_linea(nombre, mercado, valor, precio)
    except ValueError as e:
        raise SystemExit(f"🔴 {e}")
    extra = f" @ {precio:g}x" if precio else " (sin multiplicador)"
    print(f"✅ Línea guardada: {nombre} {mercado} {valor:g}+{extra}")


def cmd_partido(args):
    if len(args) < 4:
        raise SystemExit("Uso: python capturar.py partido VISITANTE LOCAL gana|spread|total valores...\n"
                         "  gana 1.70 2.16 | spread -2.5 1.90 1.90 | total 237.5 1.90 1.90")
    away, home, tipo, valores = args[0].upper(), args[1].upper(), args[2], [v.replace(",", ".") for v in args[3:]]

    from odds_api import TRICODE_A_NOMBRE   # solo para validar las siglas
    for sigla in (away, home):
        if sigla not in TRICODE_A_NOMBRE:
            raise SystemExit(f"🔴 Sigla desconocida: {sigla}. Usa las de la cartelera (MIN, IND, LAL...).")
    try:
        lineas_draftea.guardar_partido(away, home, tipo, valores)
    except ValueError as e:
        raise SystemExit(f"🔴 {e}")
    print(f"✅ {away}@{home} {tipo.lower()}: {' '.join(valores)}")


def cmd_minutos(args):
    if len(args) != 2:
        raise SystemExit('Uso: python capturar.py minutos "Nombre Apellido" 16   (o "quitar")')
    nombre = resolver_nombre(args[0])
    if nombre is None:
        raise SystemExit(1)
    if args[1].lower() in ("quitar", "ninguno"):
        injury_report.set_limite_minutos(nombre, None)
        print(f"✅ Límite de minutos de {nombre} quitado.")
        return
    try:
        valor = float(args[1].replace(",", "."))
    except ValueError:
        raise SystemExit('🔴 Indica los minutos como número (ej. 16) o "quitar".')
    try:
        injury_report.set_limite_minutos(nombre, valor)
    except ValueError as e:
        raise SystemExit(f"🔴 {e}")
    print(f"✅ {nombre}: máximo {args[1]} minutos")


def cmd_ver(_):
    reporte = injury_report.listar_reporte()
    _, actualizado = injury_report.cargar_reporte()
    print(f"⚕️  LESIONES (actualizado: {actualizado or 'nunca'})")
    if reporte:
        for nombre, estatus in reporte.items():
            print(f"   • {nombre}: {estatus}")
    else:
        print("   (vacío: el motor asume que todos están sanos)")

    limites = injury_report.listar_limites()
    print("\n⏱️  LÍMITES DE MINUTOS")
    if limites:
        for nombre, minutos in limites.items():
            print(f"   • {nombre}: máx. {minutos:g} min")
    else:
        print("   (ninguno)")

    lineas = lineas_draftea.cargar()
    print("\n🎯 LÍNEAS DE JUGADORES EN DRAFTEA")
    if lineas:
        for nombre, mercados in lineas.items():
            for mercado, valor in mercados.items():
                umbrales = lineas_draftea.normalizar_umbrales(valor)
                detalle = ", ".join(f"{u['linea']:g}+" + (f" @{u['precio']:g}x" if u["precio"] else "")
                                    for u in umbrales)
                print(f"   • {nombre} | {mercado.replace('player_', '')}: {detalle}")
    else:
        print("   (vacío)")

    partidos = lineas_draftea.cargar_partidos()
    print("\n🏟️  LÍNEAS DE PARTIDO EN DRAFTEA")
    if partidos:
        for clave, d in partidos.items():
            if "gana" in d:
                print(f"   • {clave} gana: visitante {d['gana']['visitante']:g}x | local {d['gana']['local']:g}x")
            if "spread" in d:
                sp = d["spread"]
                print(f"   • {clave} spread: visitante {sp['linea_visitante']:+g} @{sp['visitante']:g}x | "
                      f"local {-sp['linea_visitante']:+g} @{sp['local']:g}x")
            if "total" in d:
                t = d["total"]
                print(f"   • {clave} total {t['linea']:g}: over @{t['over']:g}x | under @{t['under']:g}x")
    else:
        print("   (vacío)")


def cmd_limpiar(args):
    objetivo = args[0].lower() if args else ""
    if objetivo not in ("lesiones", "lineas", "todo"):
        raise SystemExit("Uso: python capturar.py limpiar lesiones|lineas|todo")
    if objetivo in ("lesiones", "todo"):
        injury_report.limpiar_reporte()
        print("🧹 Lesiones y límites de minutos limpiados.")
    if objetivo in ("lineas", "todo"):
        lineas_draftea.limpiar()
        print("🧹 Líneas de Draftea (jugadores y partidos) limpiadas.")


COMANDOS = {"lesion": cmd_lesion, "linea": cmd_linea, "partido": cmd_partido, "minutos": cmd_minutos,
            "ver": cmd_ver, "limpiar": cmd_limpiar}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in COMANDOS:
        print(USO)
        raise SystemExit(1)
    COMANDOS[sys.argv[1]](sys.argv[2:])
