"""Radar de contexto: jugadas que SUGIERE el rival (huecos por posición, zona, ritmo, rebotes, asistencias, tiros
libres, pérdidas) contra la línea real del casino. NO son picks: el modelo no las valida y no cambian ninguna
probabilidad (regla 14). Se muestran aparte y se guardan con estado 'radar' y su resultado posterior, para medir con
reglas_etiquetas.py si esas etiquetas rinden. Pesos y umbrales: parametros.py (RADAR_*)."""
import parametros as P
import apuestas
import etiquetas

# etiqueta -> (columna con el puesto, cómo se lee)
TEXTO_ESQUEMA = {
    "esquema_ritmo": ("rival_ritmo_rank", "ritmo del rival"),
    "esquema_3p": ("rival_3p_rank", "triples que permite el rival"),
    "esquema_reb": ("rival_reb_rank", "rebotes que permite el rival"),
    "esquema_ast": ("rival_ast_perm_rank", "asistencias que permite el rival"),
    "esquema_ft": ("rival_ft_perm_rank", "tiros libres que permite el rival"),
    "esquema_3pa": ("rival_3pa_perm_rank", "triples intentados que permite el rival"),
    "esquema_oreb": ("rival_oreb_perm_rank", "rebotes ofensivos que permite el rival"),
    "esquema_robos": ("rival_tov_prop_rank", "pérdidas propias del rival"),
}


def puntuar(razon):
    """(puntaje, señales del rival a favor, señales en contra). El colchón suma pero no cuenta como señal del rival."""
    w = P.RADAR_PESOS
    score, a_favor, en_contra = 0.0, [], []
    for t in razon:
        if t in ("colchon_alto", "colchon_medio"):
            score += w[t]
        elif t.endswith("_a_favor"):
            score += w["a_favor"]
            a_favor.append(t)
        elif t.endswith("_en_contra"):
            score += w["en_contra"]
            en_contra.append(t)
    return score, a_favor, en_contra


def describir(tag, et, pos):
    """Texto legible de una señal, con el valor que la sostiene."""
    base = tag.rsplit("_", 2)[0] if tag.endswith(("_a_favor", "_en_contra")) else tag
    if base == "dvp":
        pct = et.get("dvp_permite_pct")
        return f"rival permite {pct:+.0f}% a {pos or '?'} vs la liga" if pct is not None else "defensa por posición"
    if base == "zona":
        return (f"zona abierta (rival permite {et.get('zona_2p_pct'):.1f}% en 2P y {et.get('zona_3p_pct'):.1f}% en 3P)"
                if et.get("zona_2p_pct") is not None and et.get("zona_3p_pct") is not None else "zona de tiro abierta")
    col, nombre = TEXTO_ESQUEMA.get(base, (None, base))
    puesto = et.get(col) if col else None
    return f"{nombre} (puesto #{puesto})" if puesto else nombre


def evaluar(juego, equipo, c, mercado, casino, proy_j, p_over_modelo, p_justa_over, ctx_rival, spread, total, estres_fn):
    """Candidato del radar para UNA línea de casino, o None. El lado es el que favorece la proyección. estres_fn(cand)
    es la prueba de estrés del motor (devuelve p_estres, p_estres_adverso y los códigos de filtro)."""
    if not P.RADAR_CONTEXTO or p_justa_over is None or p_over_modelo is None:
        return None
    linea, media = casino["linea"], proy_j["media"]
    if media == linea:
        return None
    lado = "OVER" if media > linea else "UNDER"
    nombre_m = P.MERCADOS.get(mercado, {}).get("nombre", "")
    if nombre_m in P.MERCADOS_SOLO_OVER and lado == "UNDER":
        return None
    precio = casino.get("over" if lado == "OVER" else "under")
    p_mod = p_over_modelo if lado == "OVER" else 1.0 - p_over_modelo
    p_just = p_justa_over if lado == "OVER" else 1.0 - p_justa_over
    cand = {"direccion": lado, "prob_modelo": p_mod, "prob_justa": p_just, "prob_final": p_just, "precio": precio}
    est = estres_fn(cand)
    if est.get("p_estres") is None:
        return None
    # mismos tramos perdedores que bloquean a los picks (puntos OVER, edge excesivo, mercado < 50%, estrés)
    if P.RADAR_EXIGIR_ESTRES and (set(est.get("codigos_filtro") or []) - {"edge_motor"}):
        return None
    pick = {"direccion": lado, "linea": linea, "proyeccion": media, "sigma": proy_j["sigma"]}
    et = etiquetas.etiquetar(pick, proy_j, mercado, c["pos"], ctx_rival, spread, total)
    razon = etiquetas.etiquetas_de_razon(et["razon_pick"])
    score, a_favor, en_contra = puntuar(razon)
    if score < P.RADAR_SCORE_MIN or len(a_favor) < P.RADAR_MIN_SENALES_RIVAL:
        return None
    senales = [describir(t, et, c["pos"]) for t in a_favor]
    avisos = [describir(t, et, c["pos"]) for t in en_contra]
    return {
        "fecha": juego["fecha"], "away": juego["awayAlias"], "home": juego["homeAlias"], "equipo": equipo,
        "jugador": c["nombre"], "jugador_norm": c["clave"], "jugador_id": c["pid"], "mercado": mercado,
        "mercado_nombre": nombre_m, "direccion": lado, "fuente": "Oficial", "linea": linea, "precio": precio,
        "proyeccion": media, "sigma": proy_j["sigma"], "minutos_proy": proy_j["minutos_proy"],
        "flags": list(proy_j.get("flags") or []), "prob_modelo": p_mod, "prob_justa": p_just,
        "prob_final": None, "edge": None, "ev": None,
        "p_estres": est["p_estres"], "min_estres": est.get("min_estres"),
        "p_estres_adverso": est.get("p_estres_adverso", est["p_estres"]),
        "min_estres_menos": est.get("min_estres_menos"), "p_estres_menos": est.get("p_estres_menos"),
        "colchon": et.get("colchon_sigmas"), "score_radar": round(score, 2),
        "senales": senales, "senales_en_contra": avisos,
        "senales_texto": "; ".join(senales) + (" | EN CONTRA: " + "; ".join(avisos) if avisos else ""),
        **et,
    }


def armar(candidatos, oficiales=()):
    """Ordena por puntaje, quita lo que ya es pick oficial y aplica una sola apuesta por jugador / equipo+dirección+
    mercado. Devuelve la lista final (las repetidas se descartan: el radar no necesita alternativas)."""
    ya = {(p.get("jugador_norm"), p.get("mercado"), p.get("direccion")) for p in oficiales}
    lista = [c for c in candidatos if (c["jugador_norm"], c["mercado"], c["direccion"]) not in ya]
    lista.sort(key=lambda c: (c["score_radar"], c.get("p_estres_adverso") or 0.0), reverse=True)
    # entre varias jugadas del mismo jugador (o del mismo equipo, dirección y mercado) se queda la de mayor puntaje
    principales, _ = apuestas.consolidar(lista, clave=lambda c: (c["score_radar"], c.get("p_estres_adverso") or 0.0))
    return principales[:P.RADAR_MAX_GUARDADAS]
