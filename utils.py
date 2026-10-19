import unicodedata

import pandas as pd

SUFIJOS = {"jr", "sr", "ii", "iii", "iv"}


def normalizar_nombre(nombre):
    """'Luka Dončić' / 'Luka Doncic' / 'Jaren Jackson Jr.' -> forma comparable."""
    texto = unicodedata.normalize("NFKD", str(nombre)).encode("ascii", "ignore").decode()
    texto = texto.lower().replace(".", "").replace("'", "").replace("-", " ")
    partes = [p for p in texto.split() if p not in SUFIJOS]
    return " ".join(partes)


def fecha_a_season(fecha_str):
    """'YYYY-MM-DD' -> temporada de nba_api ('YYYY-YY'). La temporada arranca en octubre."""
    fecha = pd.to_datetime(fecha_str)
    if fecha.month >= 10:
        return f"{fecha.year}-{str(fecha.year + 1)[2:]}"
    return f"{fecha.year - 1}-{str(fecha.year)[2:]}"


def season_anterior(season):
    """'2026-27' -> '2025-26'."""
    inicio = int(season[:4]) - 1
    return f"{inicio}-{str(inicio + 1)[2:]}"
