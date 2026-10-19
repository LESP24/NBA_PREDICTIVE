"""
Descanso, viaje y altitud de cada equipo. Todo puro: recibe los partidos recientes ya descargados.

Cada equipo recibe una PENALIZACIÓN en puntos de margen (>= 0, con tope). El motor la suma a la
pérdida por lesiones en proyectar_marcador. Son efectos pequeños y de la literatura general,
no valores calibrados con tus datos: el interruptor USAR_DESCANSO_VIAJE está apagado por defecto.

No se aplica a las proyecciones de jugador: su back-to-back ya reduce sus minutos y su tasa.
"""
from math import asin, cos, radians, sin, sqrt

import pandas as pd

import parametros as P

# alias: (latitud, longitud, huso horario estándar respecto a UTC, altitud en metros)
# Phoenix no usa horario de verano: se aproxima con -7 (error de 1 hora media temporada, irrelevante aquí).
ARENAS = {
    "ATL": (33.757, -84.396, -5, 320), "BOS": (42.366, -71.062, -5, 5),
    "BKN": (40.683, -73.975, -5, 10), "CHA": (35.225, -80.839, -5, 220),
    "CHI": (41.881, -87.674, -6, 180), "CLE": (41.496, -81.688, -5, 200),
    "DAL": (32.790, -96.810, -6, 140), "DEN": (39.749, -105.008, -7, 1609),
    "DET": (42.341, -83.055, -5, 180), "GSW": (37.768, -122.388, -8, 5),
    "HOU": (29.751, -95.362, -6, 15), "IND": (39.764, -86.156, -5, 220),
    "LAC": (33.944, -118.341, -8, 30), "LAL": (34.043, -118.267, -8, 90),
    "MEM": (35.138, -90.051, -6, 85), "MIA": (25.781, -80.187, -5, 3),
    "MIL": (43.045, -87.917, -6, 190), "MIN": (44.980, -93.276, -6, 255),
    "NOP": (29.949, -90.082, -6, 2), "NYK": (40.751, -73.994, -5, 10),
    "OKC": (35.463, -97.515, -6, 365), "ORL": (28.539, -81.384, -5, 30),
    "PHI": (39.901, -75.172, -5, 5), "PHX": (33.446, -112.071, -7, 330),
    "POR": (45.532, -122.667, -8, 15), "SAC": (38.580, -121.500, -8, 10),
    "SAS": (29.427, -98.437, -6, 200), "TOR": (43.643, -79.379, -5, 76),
    "UTA": (40.768, -111.901, -7, 1288), "WAS": (38.898, -77.021, -5, 10),
}


def distancia_km(a, b):
    """Distancia entre las arenas de dos equipos (haversine). 0 si falta alguna."""
    if a not in ARENAS or b not in ARENAS:
        return 0.0
    lat1, lon1, lat2, lon2 = map(radians, (ARENAS[a][0], ARENAS[a][1], ARENAS[b][0], ARENAS[b][1]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(h))


def _estado_equipo(alias, previos, fecha):
    """
    previos: [{'fecha': ..., 'rival': 'BOS', 'es_local': bool}] (cualquier orden, solo anteriores a 'fecha').
    Devuelve dict con descanso (días libres), b2b, tres_en_cuatro y ubicación del último partido; o None.
    """
    fecha = pd.to_datetime(fecha).normalize()
    juegos = []
    for j in previos:
        f = pd.to_datetime(j["fecha"]).normalize()
        if f < fecha:
            juegos.append((f, j))
    if not juegos:
        return None
    juegos.sort(key=lambda x: x[0], reverse=True)
    ultima_fecha, ultimo = juegos[0]
    descanso = (fecha - ultima_fecha).days - 1
    ultimos_3_dias = sum(1 for f, _ in juegos if (fecha - f).days <= 3)
    return {
        "descanso": descanso,
        "b2b": descanso == 0,
        "tres_en_cuatro": ultimos_3_dias >= 2,          # hoy sería el 3.º partido en 4 noches
        "origen": alias if ultimo["es_local"] else ultimo["rival"],
    }


def _penalizacion(alias, estado, estado_rival, es_visitante, sede):
    """Puntos de margen que pierde este equipo y las notas que lo explican."""
    puntos, notas = 0.0, []

    if estado is not None:   # descanso y viaje necesitan saber cuándo y dónde fue su último partido
        if estado["b2b"]:
            puntos += P.B2B_EQUIPO_PUNTOS
            notas.append("back-to-back")
        elif (estado_rival is not None
              and estado_rival["descanso"] - estado["descanso"] >= P.VENTAJA_DESCANSO_DIAS):
            puntos += P.VENTAJA_DESCANSO_PUNTOS
            notas.append(f"rival con {estado_rival['descanso'] - estado['descanso']} días más de descanso")

        if estado["tres_en_cuatro"]:
            puntos += P.TRES_EN_CUATRO_PUNTOS
            notas.append("3 partidos en 4 noches")

        km = distancia_km(estado["origen"], sede)
        if km >= P.VIAJE_MIN_KM:
            puntos += min(P.VIAJE_TOPE, km / 1000.0 * P.VIAJE_PUNTOS_POR_1000KM)
            notas.append(f"viaje de {km:,.0f} km")

    if es_visitante and sede in ARENAS and alias in ARENAS:
        alt_sede, alt_propia = ARENAS[sede][3], ARENAS[alias][3]
        if alt_sede >= P.ALTITUD_MIN_M and alt_propia < P.ALTITUD_MIN_M / 2:
            puntos += P.ALTITUD_PUNTOS_POR_KM * alt_sede / 1000.0
            notas.append(f"altitud de {sede} ({alt_sede} m)")

    return min(puntos, P.DESCANSO_TOPE_EQUIPO), notas


def evaluar_descanso_viaje(home, away, juegos_home, juegos_away, fecha):
    """
    Devuelve {alias: {"perdida": puntos, "notas": [...], "descanso": días | None}} para ambos equipos.
    La sede del partido es la arena del equipo local.
    """
    est_h = _estado_equipo(home, juegos_home, fecha)
    est_a = _estado_equipo(away, juegos_away, fecha)
    p_h, n_h = _penalizacion(home, est_h, est_a, False, home)
    p_a, n_a = _penalizacion(away, est_a, est_h, True, home)
    return {
        home: {"perdida": round(p_h, 2), "notas": n_h, "descanso": est_h["descanso"] if est_h else None},
        away: {"perdida": round(p_a, 2), "notas": n_a, "descanso": est_a["descanso"] if est_a else None},
    }