import logging
import os
import re
import statistics
import sys
from collections import defaultdict

import requests
from dotenv import load_dotenv

import parametros as P

load_dotenv()
log = logging.getLogger(__name__)

API_KEY = os.getenv("ODDS_API_KEY")
BASE_URL = "https://api.the-odds-api.com/v4/sports/basketball_nba"
REGIONS = "us"

MERCADOS_JUGADOR = list(P.MERCADOS_ODDS)
MERCADOS_PARTIDO = ["totals", "spreads"]

# nba_api devuelve tricodes (LAL); The Odds API devuelve nombres completos.
TRICODE_A_NOMBRE = {
    "ATL": "Atlanta Hawks", "BOS": "Boston Celtics", "BKN": "Brooklyn Nets",
    "CHA": "Charlotte Hornets", "CHI": "Chicago Bulls", "CLE": "Cleveland Cavaliers",
    "DAL": "Dallas Mavericks", "DEN": "Denver Nuggets", "DET": "Detroit Pistons",
    "GSW": "Golden State Warriors", "HOU": "Houston Rockets", "IND": "Indiana Pacers",
    "LAC": "Los Angeles Clippers", "LAL": "Los Angeles Lakers", "MEM": "Memphis Grizzlies",
    "MIA": "Miami Heat", "MIL": "Milwaukee Bucks", "MIN": "Minnesota Timberwolves",
    "NOP": "New Orleans Pelicans", "NYK": "New York Knicks", "OKC": "Oklahoma City Thunder",
    "ORL": "Orlando Magic", "PHI": "Philadelphia 76ers", "PHX": "Phoenix Suns",
    "POR": "Portland Trail Blazers", "SAC": "Sacramento Kings", "SAS": "San Antonio Spurs",
    "TOR": "Toronto Raptors", "UTA": "Utah Jazz", "WAS": "Washington Wizards",
}


_RE_API_KEY = re.compile(r"(api[_-]?key=)[^&\s'\")]+", re.IGNORECASE)


def limpiar_secretos(texto):
    """Quita la API key de cualquier texto antes de registrarlo o mostrarlo. Las excepciones de `requests` suelen
    traer la URL completa (con ?apiKey=...), así que todo mensaje de error pasa por aquí."""
    t = _RE_API_KEY.sub(r"\1***", str(texto))
    return t.replace(API_KEY, "***") if API_KEY else t


def creditos_por_partido():
    """Créditos que cuesta consultar un partido: (mercados de jugador + mercados de partido) x regiones.
    The Odds API cobra 1 crédito por mercado y por región en el endpoint de eventos individuales."""
    return (len(MERCADOS_JUGADOR) + len(MERCADOS_PARTIDO)) * len(REGIONS.split(",")) * P.CREDITOS_POR_MERCADO_API


def _get(url, params):
    """GET con timeout y manejo de errores. Devuelve el JSON o None. Nunca escribe la API key en un mensaje."""
    params = {**params, "apiKey": API_KEY}
    try:
        respuesta = requests.get(url, params=params, timeout=20)
    except requests.RequestException as e:
        log.warning("Error de conexión con The Odds API: %s", limpiar_secretos(e))
        return None

    if respuesta.status_code != 200:
        log.warning("Error de The Odds API (%s): %s", respuesta.status_code, limpiar_secretos(respuesta.text))
        return None

    restantes = respuesta.headers.get("x-requests-remaining")
    if restantes is not None:
        log.info("Créditos restantes en The Odds API: %s", restantes)
    return respuesta.json()


def buscar_evento(away_alias, home_alias):
    """Encuentra el evento exacto (visitante Y local)."""
    away = TRICODE_A_NOMBRE.get(away_alias)
    home = TRICODE_A_NOMBRE.get(home_alias)
    if not away or not home:
        log.warning("Tricode desconocido: %s / %s", away_alias, home_alias)
        return None

    eventos = _get(f"{BASE_URL}/events", {})
    if eventos is None:
        return None

    for evento in eventos:
        if evento.get("home_team") == home and evento.get("away_team") == away:
            return evento

    log.warning("The Odds API aún no tiene el partido %s @ %s.", away, home)
    return None


def _linea_mas_cercana(valores):
    """La línea realmente publicada más cercana a la mediana (la mediana pura puede no existir)."""
    mediana = statistics.median(valores)
    return min(valores, key=lambda v: abs(v - mediana))


def _consenso(entradas):
    """
    entradas: [(linea, precio_over, precio_under), ...] una por casa.
    Devuelve la línea de consenso y los precios promedio de las casas que la publican,
    para que los precios sean comparables entre sí.
    """
    linea = _linea_mas_cercana([e[0] for e in entradas])
    en_linea = [e for e in entradas if e[0] == linea]
    overs = [e[1] for e in en_linea if e[1]]
    unders = [e[2] for e in en_linea if e[2]]
    return {
        "linea": linea,
        "over": statistics.mean(overs) if overs else None,
        "under": statistics.mean(unders) if unders else None,
        "n_casas": len(en_linea),
        "n_casas_total": len(entradas),
    }


def obtener_lineas_partido(away_alias, home_alias):
    """
    Devuelve (lineas_jugadores, lineas_partido).

    lineas_jugadores: {"Nombre": {"porcentaje_absorcion": 0.15,
                                  "mercados": {"player_points": {"linea": 24.5, "over": 1.9,
                                                                 "under": 1.9, "n_casas": 5, ...}}}}
    lineas_partido:   {"total": 224.5 | None, "spread_local": -3.5 | None}
                      (spread_local negativo = el local es favorito)

    Los props de jugador solo existen en /events/{id}/odds (no en /odds).
    Cada llamada cuesta (mercados x regiones) créditos.
    """
    evento = buscar_evento(away_alias, home_alias)
    if not evento:
        return {}, {}

    mercados = ",".join(MERCADOS_JUGADOR + MERCADOS_PARTIDO)
    datos = _get(
        f"{BASE_URL}/events/{evento['id']}/odds",
        {"regions": REGIONS, "markets": mercados, "oddsFormat": "decimal"},
    )
    if not datos:
        return {}, {}

    home_completo = evento["home_team"]
    entradas = defaultdict(lambda: defaultdict(list))
    totales, spreads_local = [], []

    for casa in datos.get("bookmakers", []):
        for mercado in casa.get("markets", []):
            clave = mercado["key"]
            resultados = mercado.get("outcomes", [])

            if clave in MERCADOS_JUGADOR:
                por_linea = defaultdict(dict)   # (jugador, linea) -> {"Over": precio, "Under": precio}
                for r in resultados:
                    jugador, punto, lado = r.get("description"), r.get("point"), r.get("name")
                    if jugador and punto is not None and lado in ("Over", "Under"):
                        por_linea[(jugador, punto)][lado] = r.get("price")
                for (jugador, punto), precios in por_linea.items():
                    entradas[jugador][clave].append((punto, precios.get("Over"), precios.get("Under")))

            elif clave == "totals":
                totales += [r["point"] for r in resultados
                            if r.get("name") == "Over" and r.get("point") is not None]

            elif clave == "spreads":
                spreads_local += [r["point"] for r in resultados
                                  if r.get("name") == home_completo and r.get("point") is not None]

    lineas_jugadores = {}
    for jugador, por_mercado in entradas.items():
        lineas_jugadores[jugador] = {
            "porcentaje_absorcion": 0.15,
            "mercados": {clave: _consenso(e) for clave, e in por_mercado.items()},
        }

    lineas_partido = {
        "total": _linea_mas_cercana(totales) if totales else None,
        "spread_local": _linea_mas_cercana(spreads_local) if spreads_local else None,
    }
    return lineas_jugadores, lineas_partido


if __name__ == "__main__":
    # Uso: python odds_api.py VISITANTE LOCAL   (ej. python odds_api.py GSW LAL)
    logging.basicConfig(level=logging.INFO)
    away, home = (sys.argv[1].upper(), sys.argv[2].upper()) if len(sys.argv) >= 3 else ("GSW", "LAL")
    jugadores, partido = obtener_lineas_partido(away, home)
    print("\n--- LÍNEAS DEL PARTIDO ---")
    print(partido)

    print("\n--- MUESTRA DE LÍNEAS DE JUGADORES ---")
    for i, (jugador, datos) in enumerate(jugadores.items()):
        print(jugador, datos["mercados"].get("player_points"))
        if i == 4:
            break
