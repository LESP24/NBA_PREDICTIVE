"""
Líneas de Draftea capturadas a mano.

JUGADORES (draftea_lines.json). Cada mercado puede tener varios umbrales, cada uno con su multiplicador:
    {"Anthony Edwards": {"player_points_rebounds_assists": [{"linea": 23.5, "precio": 1.89},
                                                            {"linea": 24.5, "precio": 2.11}]}}
  "linea" es el número tal como aparece ("23.5+"). Draftea paga si es MAYOR O IGUAL, así que un
  umbral entero N+ se trata como "mayor o igual que N". También se acepta el formato simple
  {"player_points": 24.5} (sin multiplicador).

PARTIDOS (draftea_partidos.json), con la clave "VISITANTE@LOCAL" (como se ven en Draftea: visitante arriba):
    {"MIN@IND": {"gana":   {"visitante": 1.70, "local": 2.16},
                 "spread": {"linea_visitante": -2.5, "visitante": 1.90, "local": 1.90},
                 "total":  {"linea": 237.5, "over": 1.90, "under": 1.90}}}
"""
import json
import os

import parametros as P
from utils import normalizar_nombre

ARCHIVO = os.getenv("DRAFTEA_ARCHIVO", "draftea_lines.json")
ARCHIVO_PARTIDOS = os.getenv("DRAFTEA_PARTIDOS_ARCHIVO", "draftea_partidos.json")

ALIAS_MERCADO = {
    "puntos": "player_points", "pts": "player_points",
    "rebotes": "player_rebounds", "reb": "player_rebounds",
    "asistencias": "player_assists", "ast": "player_assists",
    "triples": "player_threes", "3pm": "player_threes",
    "robos": "player_steals",
    "bloqueos": "player_blocks", "tapones": "player_blocks",
    "pra": "player_points_rebounds_assists", "puntos+rebotes+asistencias": "player_points_rebounds_assists",
    "pa": "player_points_assists", "puntos+asistencias": "player_points_assists",
    "pr": "player_points_rebounds", "puntos+rebotes": "player_points_rebounds",
    "ra": "player_rebounds_assists", "rebotes+asistencias": "player_rebounds_assists",
}


def _leer(ruta):
    if not os.path.exists(ruta):
        return {}
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError):
        return {}


def _escribir(ruta, datos):
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ruta)


# ---------------------------------------------------------------------------
# JUGADORES
# ---------------------------------------------------------------------------
def normalizar_umbrales(valor):
    """float | {"linea","precio"} | [..] -> [{"linea": float, "precio": float | None}, ...] ordenado."""
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        items = [valor]
    elif isinstance(valor, dict):
        items = [valor]
    elif isinstance(valor, list):
        items = valor
    else:
        return []

    salida = []
    for it in items:
        if isinstance(it, (int, float)) and not isinstance(it, bool):
            salida.append({"linea": float(it), "precio": None})
        elif isinstance(it, dict) and "linea" in it:
            try:
                precio = float(it["precio"]) if it.get("precio") else None
                salida.append({"linea": float(it["linea"]), "precio": precio})
            except (TypeError, ValueError):
                continue
    return sorted(salida, key=lambda u: u["linea"])


def cargar():
    """{nombre_original: {mercado: valor}} tal como está en el archivo."""
    return _leer(ARCHIVO)


def cargar_normalizado():
    return {normalizar_nombre(n): m for n, m in cargar().items()}


def guardar_linea(nombre, mercado, valor, precio=None):
    """Agrega (o actualiza) un umbral de un jugador. 'precio' es el multiplicador de Draftea."""
    mercado = ALIAS_MERCADO.get(mercado.lower(), mercado.lower())
    if mercado not in P.MERCADOS:
        raise ValueError(f"Mercado desconocido: {mercado}. Usa: {', '.join(sorted(ALIAS_MERCADO))}")

    valor = float(valor)
    if precio is not None:
        precio = float(precio)
        if precio <= 1.0:
            raise ValueError("El multiplicador debe ser mayor que 1 (ej. 1.89).")

    datos = cargar()
    clave = normalizar_nombre(nombre)
    existente = next((n for n in datos if normalizar_nombre(n) == clave), nombre)

    umbrales = [u for u in normalizar_umbrales(datos.get(existente, {}).get(mercado)) if u["linea"] != valor]
    umbrales.append({"linea": valor, "precio": precio})
    umbrales.sort(key=lambda u: u["linea"])
    datos.setdefault(existente, {})[mercado] = [
        {k: v for k, v in u.items() if v is not None} for u in umbrales]
    _escribir(ARCHIVO, datos)


# ---------------------------------------------------------------------------
# PARTIDOS
# ---------------------------------------------------------------------------
def cargar_partidos():
    return _leer(ARCHIVO_PARTIDOS)


def guardar_partido(away, home, tipo, valores):
    """
    tipo 'gana'   -> valores [mult_visitante, mult_local]
    tipo 'spread' -> valores [linea_del_visitante, mult_visitante, mult_local]   (MIN -2.5 => -2.5)
    tipo 'total'  -> valores [linea, mult_over, mult_under]
    """
    tipo = tipo.lower()
    try:
        v = [float(x) for x in valores]
    except (TypeError, ValueError):
        raise ValueError("Los valores deben ser números.")

    if tipo == "gana":
        if len(v) != 2:
            raise ValueError("gana necesita 2 multiplicadores: visitante local")
        datos, precios = {"visitante": v[0], "local": v[1]}, v
    elif tipo == "spread":
        if len(v) != 3:
            raise ValueError("spread necesita 3 valores: línea_del_visitante mult_visitante mult_local")
        datos, precios = {"linea_visitante": v[0], "visitante": v[1], "local": v[2]}, v[1:]
    elif tipo == "total":
        if len(v) != 3:
            raise ValueError("total necesita 3 valores: línea mult_over mult_under")
        datos, precios = {"linea": v[0], "over": v[1], "under": v[2]}, v[1:]
    else:
        raise ValueError("Tipo desconocido: usa gana, spread o total")

    if any(x <= 1.0 for x in precios):
        raise ValueError("Los multiplicadores deben ser mayores que 1 (ej. 1.90).")

    todos = cargar_partidos()
    todos.setdefault(f"{away.upper()}@{home.upper()}", {})[tipo] = datos
    _escribir(ARCHIVO_PARTIDOS, todos)


def limpiar():
    """Borra líneas de jugadores Y de partidos."""
    _escribir(ARCHIVO, {})
    _escribir(ARCHIVO_PARTIDOS, {})
