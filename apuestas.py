"""Una sola apuesta por jugador, y una por equipo + dirección + mercado (cambio 4).

Props del mismo equipo, en la misma dirección y mercado, dependen del mismo guion de partido: cuentan como una
apuesta. Las que sobran no se borran: pasan a `alternativas` (visibles, y se guardan con estado 'alternativa').
"""
import parametros as P


def _clave_orden(p):
    for k in ("p_estres_adverso", "p_estres"):
        if p.get(k) is not None:
            return p[k]
    return p.get("calidad") or 0.0


def consolidar(picks, clave=None):
    """Devuelve (principales, alternativas). Conserva el orden de entrada en las principales. Cada alternativa lleva
    `motivo_alternativa` y `reemplazada_por`. Agrupa por fuente (Draftea y casino son apuestas distintas)."""
    if not (P.UNA_APUESTA_POR_JUGADOR or P.UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO):
        return list(picks), []
    orden = clave or _clave_orden      # criterio para elegir cuál se queda (por defecto, la prueba de estrés)
    descartar = {}   # id(pick) -> (motivo, ganador)

    def pasar(clave_de, motivo, activos):
        grupos = {}
        for p in activos:
            grupos.setdefault(clave_de(p), []).append(p)
        for g in grupos.values():
            if len(g) > 1:
                g.sort(key=orden, reverse=True)
                for p in g[1:]:
                    descartar[id(p)] = (motivo, g[0])
    activos = list(picks)
    if P.UNA_APUESTA_POR_JUGADOR:
        pasar(lambda p: (p["fuente"], p.get("jugador_norm") or p["jugador"]), "otra apuesta del mismo jugador", activos)
        activos = [p for p in activos if id(p) not in descartar]
    if P.UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO:
        pasar(lambda p: (p["fuente"], p["equipo"], p["direccion"], p["mercado"]),
              "mismo equipo, dirección y mercado", activos)
    principales = [p for p in picks if id(p) not in descartar]
    alternativas = []
    for p in picks:
        if id(p) in descartar:
            motivo, g = descartar[id(p)]
            alternativas.append({**p, "motivo_alternativa": motivo,
                                 "reemplazada_por": f"{g['jugador']} {g['mercado_nombre']} {g['direccion']} {g['linea']}"})
    return principales, alternativas
