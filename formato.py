"""Formatea el dict que devuelve engine.analizar_partido() como texto plano (consola y Telegram)."""
import parametros as P

ETIQUETA_TIPO = {"play-in": "PLAY-IN", "playoffs": "PLAYOFFS"}


def _pct(x):
    return f"{x * 100:.0f}%"


def _linea_pick(p):
    texto = (f"• {p['jugador']} | {p['mercado_nombre']} {p['direccion']} {p['linea']} "
             f"| proy {p['proyeccion']} ({p['minutos_proy']} min) | prob {_pct(p['prob_final'])}")
    if p["ev"] is not None:
        texto += f" | cuota {p['precio']:.2f} | edge {p['edge'] * 100:+.1f}pp | EV {p['ev'] * 100:+.1f}%"
    if p["flags"]:
        texto += "\n    ↳ " + "; ".join(p["flags"])
    if p.get("escalera"):
        def tramo(e):
            etiqueta = f"{e['umbral']:g}+" if e["lado"] == "OVER" else f"menos de {e['umbral']:g}"
            return f"{etiqueta} ({e['p_final'] * 100:.0f}%) → {e['mult_min']:.2f}x"
        texto += "\n    ↳ En Draftea debería pagar al menos: " + " | ".join(tramo(e) for e in p["escalera"])
    return texto


def _linea_partido(p, res):
    lado = {"VISITANTE": res["away"], "LOCAL": res["home"]}.get(p["direccion"], p["direccion"])
    if p["mercado"] == "game_ml":
        desc, modelo = f"Gana {lado}", f"margen local {p['proyeccion']:+.1f}"
    elif p["mercado"] == "game_spread":
        desc, modelo = f"Spread {lado} {p['linea']:+g}", f"margen local {p['proyeccion']:+.1f}"
    else:
        desc, modelo = f"Total {p['direccion']} {p['linea']:g}", f"total {p['proyeccion']:.1f}"
    return (f"• {desc} | modelo: {modelo} | prob {_pct(p['prob_final'])} | cuota {p['precio']:.2f} "
            f"| edge {p['edge'] * 100:+.1f}pp | EV {p['ev'] * 100:+.1f}%")


def a_texto(res):
    titulo = f"🏀 {res['away']} @ {res['home']} — {res['fecha']}"
    etiqueta_tipo = ETIQUETA_TIPO.get(res.get("tipo_juego"))
    if etiqueta_tipo:
        titulo += f" · {etiqueta_tipo}"
    L = [titulo]

    proy = res["proyeccion"]
    if proy:
        L.append("\n🏟️ PROYECCIÓN DEL PARTIDO")
        L.append(f"Marcador: {res['home']} {proy['pts_local']} - {proy['pts_visitante']} {res['away']}")
        favorito = res["home"] if proy["margen_local"] > 0 else res["away"]
        L.append(f"Total: {proy['total']} | Favorito: {favorito} por {abs(proy['margen_local'])}")
        if proy["linea_total"] is not None:
            etiqueta = proy["valor_total"] or "sin valor"
            L.append(f"Total Vegas {proy['linea_total']} → {etiqueta}")
        if proy["spread_local"] is not None:
            lado = {"LOCAL": res["home"], "VISITANTE": res["away"]}.get(proy["valor_spread"], "sin valor")
            L.append(f"Spread Vegas {res['home']} {proy['spread_local']:+} → {lado}")

    if res.get("picks_partido"):
        L.append("\n🎯 JUGADAS DE PARTIDO (Draftea)")
        L += [_linea_partido(p, res) for p in res["picks_partido"]]

    if res["contexto"]:
        L.append("\n🧭 CONTEXTO")
        L += [f"• {e}" for e in res["contexto"]]
    for atacante, datos in res["equipos"].items():
        if datos.get("dvp"):
            s = datos["dvp_stats"]
            L.append(f"• Ataque de {atacante}: {datos['dvp']} "
                     f"(rival permite {s['2p_pct']}% en 2P, {s['3p_pct']}% en 3P)")

    if res.get("impacto_equipo"):
        L.append("\n🩹 IMPACTO DE LESIONES EN EL EQUIPO (estimado)")
        for equipo, datos in res["impacto_equipo"].items():
            partes = [f"{d['jugador']} ({d['estatus']}) -{d['perdida']} [{d['metodo']}]" for d in datos["detalle"]]
            L.append(f"• {equipo}: -{datos['perdida']} pts de margen → " + "; ".join(partes))

    viaje = [(eq, d) for eq, d in (res.get("impacto_viaje") or {}).items() if d["perdida"] > 0]
    if viaje:
        L.append("\n🧳 DESCANSO Y VIAJE (estimado)")
        for equipo, d in viaje:
            L.append(f"• {equipo}: -{d['perdida']} pts de margen → " + "; ".join(d["notas"]))

    if res["lesiones"]:
        L.append(f"\n⚕️ LESIONES (reporte: {res['reporte_lesiones_actualizado'] or 'sin fecha'})")
        for l in res["lesiones"]:
            L.append(f"• {l['jugador']} ({l['equipo']}) {l['estatus']}: libera ~{l['tiros_liberados']} tiros")

    for fuente, titulo_f in (("Draftea", "🎯 JUGADAS DRAFTEA"), ("Oficial", "🎰 JUGADAS CASINO (referencia)")):
        picks = [p for p in res["picks"] if p["fuente"] == fuente]
        if picks:
            L.append(f"\n{titulo_f} ({len(picks)} encontradas)")
            L += [_linea_pick(p) for p in picks[:P.MAX_PICKS_MOSTRADOS]]

    for fuente, parlay in res["parlays"].items():
        L.append(f"\n🎟️ PARLAY SUGERIDO ({fuente}, {len(parlay['piernas'])} piernas)")
        for p in parlay["piernas"]:
            L.append(f"-> {p['jugador']} {p['mercado_nombre']} {p['direccion']} {p['linea']}")
        L.append(f"Prob. conjunta aprox.: {_pct(parlay['prob_conjunta'])} "
                 "(asume piernas independientes; es optimista)")

    if not res["picks"] and not res.get("picks_partido") and res["proyeccion"]:
        if res["jugadores_analizados"] == 0 and not res.get("draftea_partido_capturado"):
            L.append("\n🚫 No había líneas que analizar (ni de jugadores ni de partido). "
                     "Captura líneas de Draftea con capturar.py o espera a que haya líneas de casino.")
        else:
            L.append("\n🚫 Nada cumplió los umbrales de valor. No apostar es una decisión válida.")

    if res["avisos"]:
        L.append("\n⚠️ AVISOS")
        L += [f"• {a}" for a in res["avisos"]]

    L.append(f"\n({res['jugadores_analizados']} jugadores analizados)")
    return "\n".join(L)


def dividir_mensaje(texto, limite=3900):
    """Telegram acepta máx. 4096 caracteres: divide por líneas."""
    partes, actual = [], ""
    for linea in texto.split("\n"):
        if len(actual) + len(linea) + 1 > limite:
            partes.append(actual)
            actual = ""
        actual += linea + "\n"
    if actual.strip():
        partes.append(actual)
    return partes