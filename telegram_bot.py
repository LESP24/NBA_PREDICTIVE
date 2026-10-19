"""
Bot de Telegram del motor predictivo NBA.

.env necesita:
    TELEGRAM_TOKEN=...        (el que te dio BotFather)
    TELEGRAM_CHAT_IDS=123456  (tu chat id; sepárarlos con comas si son varios)
    ODDS_API_KEY=...

Si TELEGRAM_CHAT_IDS está vacío, el bot solo responde /id para que averigües tu chat id.
Sin esa lista, cualquiera que encuentre el bot podría gastar tus créditos de The Odds API.
"""
import logging
import os
import threading
from datetime import date, timedelta

import telebot
from dotenv import load_dotenv

import injury_report
import lineas_draftea
from daily_schedule import get_daily_games
from engine import analizar_partido
from formato import a_texto, dividir_mensaje
from pick_log import actualizar_resultados, registrar_picks, resumen_texto
from odds_api import TRICODE_A_NOMBRE
from utils import fecha_a_season

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("telegram_bot")

TOKEN = os.getenv("TELEGRAM_TOKEN")
if not TOKEN:
    raise SystemExit("Falta TELEGRAM_TOKEN en el archivo .env")

PERMITIDOS = {int(x) for x in os.getenv("TELEGRAM_CHAT_IDS", "").split(",") if x.strip()}
bot = telebot.TeleBot(TOKEN)
ocupado = threading.Lock()   # un análisis a la vez: protege la API de nba_api y los créditos

AYUDA = (
    "🏀 Motor Predictivo NBA\n\n"
    "/cartelera — juegos de mañana (/cartelera hoy para los de hoy)\n"
    "/lesion Nombre Apellido OUT|QUESTIONABLE|ACTIVE — actualiza el reporte\n"
    "/minutos Nombre Apellido 16 — límite de minutos (o 'quitar')\n"
    "/lesiones — ver lesiones y límites · /limpiar_lesiones\n"
    "/linea Nombre Apellido mercado valor [multiplicador]\n"
    "   ej: /linea Anthony Edwards pra 23.5 1.89\n"
    "   mercados: puntos, rebotes, asistencias, triples, robos, bloqueos, pra, pa, pr, ra\n"
    "/partido VIS LOC gana|spread|total valores…\n"
    "   ej: /partido MIN IND total 237.5 1.90 1.90\n"
    "/lineas — ver líneas de Draftea · /limpiar_lineas\n"
    "/resultados [YYYY-MM-DD] — llena resultados reales de picks pasados\n"
    "/resumen — acierto, ROI y calibración del registro\n"
    "/id — tu chat id"
)


# ---------------------------------------------------------------------------
# UTILIDADES
# ---------------------------------------------------------------------------
def _a_numero(texto):
    try:
        return float(str(texto).replace(",", "."))
    except ValueError:
        return None


def enviar(chat_id, texto):
    for parte in dividir_mensaje(texto):
        bot.send_message(chat_id, parte)   # texto plano: sin problemas de escape de Markdown


def autorizado(message):
    if message.chat.id in PERMITIDOS:
        return True
    if not PERMITIDOS:
        bot.reply_to(message, "Bot sin configurar. Agrega este número a TELEGRAM_CHAT_IDS en .env: "
                              f"{message.chat.id}")
    else:
        bot.reply_to(message, "⛔ No autorizado.")
    return False


def en_hilo(funcion, chat_id, *args):
    """Corre una tarea larga fuera del hilo del bot y reporta errores al chat."""
    def tarea():
        try:
            funcion(chat_id, *args)
        except Exception as e:
            log.exception("Error en tarea larga")
            bot.send_message(chat_id, f"🔴 Error: {e}")
    threading.Thread(target=tarea, daemon=True).start()


# ---------------------------------------------------------------------------
# COMANDOS BÁSICOS
# ---------------------------------------------------------------------------
@bot.message_handler(commands=["id"])
def cmd_id(message):
    bot.reply_to(message, f"Tu chat id es: {message.chat.id}")


@bot.message_handler(commands=["start", "ayuda", "help"])
def cmd_start(message):
    if autorizado(message):
        bot.reply_to(message, AYUDA)


# ---------------------------------------------------------------------------
# CARTELERA Y ANÁLISIS
# ---------------------------------------------------------------------------
@bot.message_handler(commands=["cartelera"])
def cmd_cartelera(message):
    if not autorizado(message):
        return

    args = message.text.split()[1:]
    dias = 0 if args and args[0].lower() == "hoy" else 1
    fecha = str(date.today() + timedelta(days=dias))

    bot.send_message(message.chat.id, "Buscando partidos… 🔄")
    try:
        partidos = get_daily_games(fecha)
    except Exception as e:
        bot.send_message(message.chat.id, f"🔴 No pude leer la cartelera: {e}")
        return

    if not partidos:
        bot.send_message(message.chat.id, f"No hay juegos programados para {fecha}.")
        return

    texto = f"📅 CARTELERA {fecha}\n\n"
    for i, j in enumerate(partidos):
        texto += f"[{i + 1}] {j['awayAlias']} (Vis) vs {j['homeAlias']} (Loc)\n"
    texto += "\n👉 Responde con el número del partido para analizarlo."

    msg = bot.send_message(message.chat.id, texto)
    bot.register_next_step_handler(msg, procesar_seleccion, partidos, fecha)


def procesar_seleccion(message, partidos, fecha):
    if not autorizado(message):
        return
    texto = (message.text or "").strip()
    if texto.startswith("/"):
        bot.send_message(message.chat.id, "Selección cancelada. Vuelve a enviar el comando.")
        return

    try:
        juego = partidos[int(texto) - 1]
    except (ValueError, IndexError):
        bot.send_message(message.chat.id, "🔴 Selección inválida. Envía /cartelera para intentar de nuevo.")
        return

    bot.send_message(message.chat.id, f"✅ Analizando {juego['awayAlias']} vs {juego['homeAlias']}… "
                                      "puede tardar un par de minutos.")
    en_hilo(correr_analisis, message.chat.id, juego, fecha)


def correr_analisis(chat_id, juego, fecha):
    if not ocupado.acquire(blocking=False):
        bot.send_message(chat_id, "⏳ Ya hay un análisis en curso. Espera a que termine.")
        return
    try:
        season = fecha_a_season(fecha)
        res = analizar_partido(juego, fecha, season,
                               progreso=lambda t: bot.send_message(chat_id, f"⏳ {t}"))
        guardados = registrar_picks(res)
        enviar(chat_id, a_texto(res))
        if guardados:
            bot.send_message(chat_id, f"🗂️ {guardados} jugadas guardadas en el registro.")
    finally:
        ocupado.release()


# ---------------------------------------------------------------------------
# LESIONES
# ---------------------------------------------------------------------------
@bot.message_handler(commands=["lesion"])
def cmd_lesion(message):
    if not autorizado(message):
        return
    partes = message.text.split()
    if len(partes) < 3:
        bot.reply_to(message, "Uso: /lesion Nombre Apellido OUT|QUESTIONABLE|ACTIVE")
        return
    nombre, estatus = " ".join(partes[1:-1]), partes[-1]
    try:
        injury_report.set_injury_status(nombre, estatus)
    except ValueError as e:
        bot.reply_to(message, f"🔴 {e}")
        return
    bot.reply_to(message, f"✅ {nombre}: {estatus.upper()}")


@bot.message_handler(commands=["lesiones"])
def cmd_lesiones(message):
    if not autorizado(message):
        return
    reporte = injury_report.listar_reporte()
    limites = injury_report.listar_limites()
    if not reporte and not limites:
        bot.reply_to(message, "Sin lesiones ni límites de minutos capturados.")
        return
    filas = [f"• {n}: {e}" for n, e in reporte.items()] + [f"• {n}: máx. {m:g} min" for n, m in limites.items()]
    bot.reply_to(message, "⚕️ Reporte actual:\n" + "\n".join(filas))


@bot.message_handler(commands=["minutos"])
def cmd_minutos(message):
    if not autorizado(message):
        return
    partes = message.text.split()[1:]
    if len(partes) < 2:
        bot.reply_to(message, "Uso: /minutos Nombre Apellido 16  (o 'quitar')")
        return
    nombre, valor = " ".join(partes[:-1]), partes[-1]
    quitar = valor.lower() == "quitar"
    minutos = None if quitar else _a_numero(valor)
    if not quitar and minutos is None:
        bot.reply_to(message, "🔴 Indica los minutos como número entre 0 y 48, o 'quitar'.")
        return
    try:
        injury_report.set_limite_minutos(nombre, minutos)
    except ValueError as e:
        bot.reply_to(message, f"🔴 {e}")
        return
    bot.reply_to(message, f"✅ {nombre}: " + ("límite quitado" if quitar else f"máx. {minutos:g} min"))


@bot.message_handler(commands=["limpiar_lesiones"])
def cmd_limpiar_lesiones(message):
    if autorizado(message):
        injury_report.limpiar_reporte()
        bot.reply_to(message, "🧹 Reporte de lesiones limpiado.")


# ---------------------------------------------------------------------------
# LÍNEAS DE DRAFTEA
# ---------------------------------------------------------------------------
@bot.message_handler(commands=["linea"])
def cmd_linea(message):
    if not autorizado(message):
        return
    partes = message.text.split()[1:]

    # Con multiplicador: "... mercado valor mult". Sin él: "... mercado valor".
    precio = None
    if (len(partes) >= 4 and _a_numero(partes[-1]) is not None
            and _a_numero(partes[-2]) is not None and _a_numero(partes[-3]) is None):
        precio = _a_numero(partes.pop())

    if len(partes) < 3 or _a_numero(partes[-1]) is None:
        bot.reply_to(message, "Uso: /linea Nombre Apellido mercado valor [multiplicador]\n"
                              "Ej: /linea Anthony Edwards pra 23.5 1.89")
        return
    valor, mercado, nombre = _a_numero(partes[-1]), partes[-2], " ".join(partes[:-2])
    try:
        lineas_draftea.guardar_linea(nombre, mercado, valor, precio)
    except ValueError as e:
        bot.reply_to(message, f"🔴 {e}")
        return
    extra = f" @ {precio:g}x" if precio else " (sin multiplicador)"
    bot.reply_to(message, f"✅ Línea guardada: {nombre} {mercado} {valor:g}+{extra}")


@bot.message_handler(commands=["partido"])
def cmd_partido(message):
    if not autorizado(message):
        return
    partes = message.text.split()[1:]
    if len(partes) < 4:
        bot.reply_to(message, "Uso: /partido VIS LOC gana|spread|total valores…\n"
                              "gana 1.70 2.16 · spread -2.5 1.90 1.90 · total 237.5 1.90 1.90")
        return
    away, home, tipo, valores = partes[0].upper(), partes[1].upper(), partes[2], partes[3:]
    if away not in TRICODE_A_NOMBRE or home not in TRICODE_A_NOMBRE:
        bot.reply_to(message, "🔴 Siglas desconocidas. Usa las de la cartelera (MIN, IND, LAL…).")
        return
    try:
        lineas_draftea.guardar_partido(away, home, tipo, [str(_a_numero(v)) for v in valores])
    except ValueError as e:
        bot.reply_to(message, f"🔴 {e}")
        return
    bot.reply_to(message, f"✅ {away}@{home} {tipo.lower()}: {' '.join(valores)}")


@bot.message_handler(commands=["lineas"])
def cmd_lineas(message):
    if not autorizado(message):
        return
    filas = []
    for nombre, mercados in lineas_draftea.cargar().items():
        for mercado, valor in mercados.items():
            umbrales = lineas_draftea.normalizar_umbrales(valor)
            detalle = ", ".join(f"{u['linea']:g}+" + (f" @{u['precio']:g}x" if u["precio"] else "") for u in umbrales)
            filas.append(f"• {nombre} | {mercado.replace('player_', '')}: {detalle}")
    for clave, d in lineas_draftea.cargar_partidos().items():
        for tipo, v in d.items():
            filas.append(f"• {clave} {tipo}: {v}")
    if not filas:
        bot.reply_to(message, "No hay líneas de Draftea capturadas.")
        return
    enviar(message.chat.id, "🎯 Líneas Draftea:\n" + "\n".join(filas))


@bot.message_handler(commands=["limpiar_lineas"])
def cmd_limpiar_lineas(message):
    if autorizado(message):
        lineas_draftea.limpiar()
        bot.reply_to(message, "🧹 Líneas de Draftea limpiadas.")


# ---------------------------------------------------------------------------
# REGISTRO DE PICKS
# ---------------------------------------------------------------------------
@bot.message_handler(commands=["resultados"])
def cmd_resultados(message):
    if not autorizado(message):
        return
    args = message.text.split()[1:]
    bot.send_message(message.chat.id, "Buscando resultados reales… 🔄")
    en_hilo(lambda chat, fecha: bot.send_message(
        chat, f"✅ Resultados actualizados: {actualizar_resultados(fecha)}"),
        message.chat.id, args[0] if args else None)


@bot.message_handler(commands=["resumen"])
def cmd_resumen(message):
    if autorizado(message):
        enviar(message.chat.id, resumen_texto())


if __name__ == "__main__":
    log.info("Bot iniciado. Envíale /id desde Telegram.")
    bot.infinity_polling()
