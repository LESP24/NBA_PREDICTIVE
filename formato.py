"""Formatea el dict que devuelve engine.analizar_partido() como texto plano (consola y Telegram)."""
from datetime import datetime

import etiquetas
import parametros as P

ETIQUETA_TIPO = {"play-in": "PLAY-IN", "playoffs": "PLAYOFFS"}


def _pct(x):
    return f"{x * 100:.0f}%"


def _linea_pick(p):
    texto = (f"• {p['jugador']} | {p['mercado_nombre']} {p['direccion']} {p['linea']} "
             f"| proy {p['proyeccion']} ({p['minutos_proy']} min) | prob {_pct(p['prob_final'])}")
    if (P.EDGE_SOBRE_P_FINAL and p.get("prob_modelo") is not None and p.get("prob_justa") is not None
            and p["ev"] is not None):
        texto = (f"• {p['jugador']} | {p['mercado_nombre']} {p['direccion']} {p['linea']} "
                 f"| proy {p['proyeccion']} ({p['minutos_proy']} min) | modelo {_pct(p['prob_modelo'])} "
                 f"| mercado {_pct(p['prob_justa'])} | final {_pct(p['prob_final'])}")
    if p["ev"] is not None:
        texto += f" | cuota {p['precio']:.2f} | edge {p['edge'] * 100:+.1f}pp | EV {p['ev'] * 100:+.1f}%"
    if p["flags"]:
        texto += "\n    ↳ " + "; ".join(p["flags"])
    if p.get("escalera"):
        def tramo(e):
            etiqueta = f"{e['umbral']:g}+" if e["lado"] == "OVER" else f"menos de {e['umbral']:g}"
            if "mult_equilibrio" in e:   # escalera alineada: equilibrio y con margen, más la prob. de los casinos
                return (f"{etiqueta} ({e['p_final'] * 100:.0f}%, casinos {e['p_mercado'] * 100:.0f}%) → "
                        f"equilibrio {e['mult_equilibrio']:.2f}x, con margen {e['mult_min']:.2f}x")
            return f"{etiqueta} ({e['p_final'] * 100:.0f}%) → {e['mult_min']:.2f}x"
        texto += "\n    ↳ En Draftea debería pagar al menos: " + " | ".join(tramo(e) for e in p["escalera"])
    texto += _linea_estres(p)
    razon = etiquetas.etiquetas_de_razon(p.get("razon_pick"))
    if razon:
        texto += "\n    ↳ Razón: " + ", ".join(razon)
    return texto


def _linea_estres(p):
    """Prueba de estrés de minutos bajo la jugada; vacío si el pick no trae los campos o vienen en None."""
    if p.get("p_estres") is None:
        return ""
    texto = f"\n    ↳ Estrés: {p['min_estres']:.0f} min → {_pct(p['p_estres'])}"
    if p.get("p_estres_menos") is not None:      # estrés hacia abajo: lo que debe aguantar un OVER
        texto += f" | con menos minutos ({p['min_estres_menos']:.0f} min) → {_pct(p['p_estres_menos'])}"
    if p.get("p_calibrada"):
        texto += f" | calibrada {_pct(p['p_calibrada'])} | cuota mínima {1.0 / p['p_calibrada']:.2f}x"
        if p.get("precio") and p["p_calibrada"] * p["precio"] > 1.0:
            texto += " | 💰 con valor"   # solo informativo: la cuota ofrecida supera la mínima
    if p.get("motivos_filtro"):
        texto += "\n    ↳ ⚠️ " + "; ".join(p["motivos_filtro"])
    return texto


def _linea_descartada(p):
    cal = f" | calibrada {_pct(p['p_calibrada'])}" if p.get("p_calibrada") is not None else ""
    est = f" | estrés {_pct(p['p_estres'])}" if p.get("p_estres") is not None else ""
    return (f"• {p['jugador']} | {p['mercado_nombre']} {p['direccion']} {p['linea']}{est}{cal}"
            f"\n    ↳ ⚠️ " + "; ".join(p["motivos_descarte"]))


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


_PERFIL_ITEMS = (   # clave, etiqueta, "alto" = lo que significa el puesto 1 para ese equipo
    ("defensa", "defensa", "fuerte"), ("ataque", "ataque", "fuerte"), ("ritmo", "ritmo", "neutro"),
    ("triples_permitidos", "triples permitidos", "debil"), ("rebotes_permitidos", "rebotes permitidos", "debil"),
    ("dos_permitido", "2P% permitido", "debil"))


def _marca_perfil(puesto, n, tipo, corte):
    """✅ fortaleza / ⚠️ debilidad según el puesto; el ritmo no se juzga."""
    if tipo == "neutro":
        return ""
    if puesto <= corte:
        return " ✅" if tipo == "fuerte" else " ⚠️"
    if puesto > n - corte:
        return " ⚠️" if tipo == "fuerte" else " ✅"
    return ""


def _lineas_ajuste_bajas(proy, res):
    """Quién resta cuántos puntos al marcador por equipo (solo si el marcador lleva el ajuste por bajas)."""
    L = []
    for alias, a in (proy.get("ajuste_bajas") or {}).items():
        if a["detalle"] or a["ignorados"]:
            partes = []
            for d in a["detalle"]:
                extra = f", al rival +{d['rival']:g} (defensor/pívot)" if d["rival"] else ""
                partes.append(f"{d['jugador']} {d['estatus']} -{d['propia']:g}{extra}")
            tope = (f" (tope {P.BAJAS_MARC_TOPE_EQUIPO:g})"
                    if a["perdida_propia_sin_tope"] > a["perdida_propia"] + 1e-9 else "")
            if partes:
                L.append(f"  • {alias}: -{a['perdida_propia']:.1f} pts{tope} ← " + "; ".join(partes))
            if a["bono_rival"]:
                L.append(f"    al rival de {alias}: +{a['bono_rival']:.1f} pts")
            for ig in a["ignorados"]:
                L.append(f"    (no cuenta: {ig['jugador']}, {ig['motivo']})")
    return L


def _lineas_draftea_valor(res):
    """Umbrales de Draftea que pagan más que el pago justo calculado con la probabilidad de los casinos."""
    filas = res.get("draftea_valor")
    if not filas:
        return []
    L = [f"\n⭐ DRAFTEA PAGA MÁS QUE EL MERCADO ({len(filas)}): pago de Draftea > pago justo con la probabilidad de "
         "los casinos; el modelo no tiene que estar de acuerdo"]
    for f in filas[:P.DRAFTEA_VALOR_MAX_MOSTRAR]:
        L.append(f"• {f['jugador']} ({f['equipo']}) | {f['mercado_nombre']} {f['umbral']:g}+ | "
                 f"Draftea paga {f['precio']:.2f}x vs justo {f['pago_justo']:.2f}x | EV con casinos {f['ev_mercado'] * 100:+.1f}% | "
                 f"casinos {_pct(f['p_mercado'])}, modelo {_pct(f['p_modelo'])}, final {_pct(f['p_final'])} | "
                 f"línea casino {f['linea_casino']:g}, proy {f['proyeccion']:g}")
    if len(filas) > P.DRAFTEA_VALOR_MAX_MOSTRAR:
        L.append(f"… y {len(filas) - P.DRAFTEA_VALOR_MAX_MOSTRAR} más")
    L.append("  (la probabilidad de casinos a ese umbral se estima desplazando su línea: es más fiable cerca de ella)")
    return L


def _lineas_radar(res):
    """Radar de contexto: jugadas que sugiere el rival. No son picks; van con sus señales y lo que va en contra."""
    radar = res.get("radar") or []
    if not radar:
        return []
    L = [f"\n🎯 RADAR DE CONTEXTO ({len(radar)}): el rival deja huecos que apuntan a estas jugadas. NO son picks: "
         "el modelo no las valida y aún no hay muestra que diga si rinden (se guardan para medirlas)"]
    for r in radar[:P.RADAR_MAX_MOSTRADAS]:
        etiqueta = f"más de {r['linea']:g}" if r["direccion"] == "OVER" else f"menos de {r['linea']:g}"
        cuota = f" | cuota {r['precio']:.2f}" if r.get("precio") else ""
        colchon = f" (colchón {r['colchon']:+.1f}σ)" if r.get("colchon") is not None else ""
        L.append(f"• {r['jugador']} ({r['equipo']}) | {r['mercado_nombre']} {etiqueta} | proy {r['proyeccion']:g}{colchon}"
                 f"{cuota} | puntaje {r['score_radar']:g}")
        L.append("    ↳ " + "; ".join(r["senales"]))
        if r.get("senales_en_contra"):
            L.append("    ↳ ⚠️ en contra: " + "; ".join(r["senales_en_contra"]))
        if r.get("p_estres_adverso") is not None:
            L.append(f"    ↳ aguanta el escenario adverso de minutos: {_pct(r['p_estres_adverso'])}")
    if len(radar) > P.RADAR_MAX_MOSTRADAS:
        L.append(f"… y {len(radar) - P.RADAR_MAX_MOSTRADAS} más (guardadas para medir)")
    return L


def _lineas_seguras(res):
    """Bloque JUGADAS CON COLCHÓN: la proyección supera bien la línea real del casino. Vacío si no hay."""
    seguras = res.get("seguras")
    if not seguras:
        return []
    L = ["\n💪 JUGADAS CON COLCHÓN (la proyección supera la línea del casino; cuota normal)"]
    for s in seguras[:P.SEGURAS_MAX_MOSTRAR]:
        etiqueta = f"más de {s['linea']:g}" if s["lado"] == "OVER" else f"menos de {s['linea']:g}"
        L.append(f"• {s['jugador']} ({s['equipo']}) | {s['mercado_nombre']} {etiqueta} | "
                 f"proy {s['proyeccion']:g} (colchón {s['colchon']:+.1f} = {s['colchon_sigmas']:.1f}σ) | "
                 f"cuota {s['cuota']:.2f} | modelo {s['p_modelo'] * 100:.0f}%, casinos {s['p_mercado'] * 100:.0f}%")
    if len(seguras) > P.SEGURAS_MAX_MOSTRAR:
        L.append(f"… y {len(seguras) - P.SEGURAS_MAX_MOSTRAR} más")
    return L


def _lineas_perfil(res):
    """Bloque PERFIL DE EQUIPOS con puestos 1-30; vacío si el motor no lo calculó."""
    perfiles = res.get("perfil_equipos")
    if not perfiles:
        return []
    L = ["\n🧬 PERFIL DE EQUIPOS (puesto 1 = mejor defensa/ataque, más rápido, o el que MÁS permite)"]
    for alias, perfil in perfiles.items():
        n, corte = perfil.get("n_equipos", 30), P.PERFIL_RANK_MARCA
        partes = []
        for clave, etiqueta, tipo in _PERFIL_ITEMS:
            if clave in perfil:
                puesto = perfil[clave][0]
                partes.append(f"{etiqueta} #{puesto}{_marca_perfil(puesto, n, tipo, corte)}")
        L.append(f"• {alias}: " + " | ".join(partes))
        pos = perfil.get("dvp_pos")
        if pos:
            L.append("    permite vs la liga: " + ", ".join(
                f"{p} {v:+.0f}%{' ⚠️' if v >= 5 else (' ✅' if v <= -5 else '')}" for p, v in pos.items()))
    return L


def lineas_nombres_reporte(resoluciones):
    """Líneas del bloque NOMBRES DEL REPORTE DE LESIONES a partir de resumen_resoluciones().
    Siempre dice algo: nombres resueltos, no aplicados y un resumen de los exactos / sin verificar."""
    if not resoluciones:
        return ["  (no hay reporte de lesiones cargado)"]
    resueltos, no_aplicados, exactos, sin_lista = [], [], 0, 0
    for nombre_original, _estatus, estado, _clave, nombre_resuelto, candidatos in resoluciones:
        if estado == "RESUELTO":
            resueltos.append((nombre_original, nombre_resuelto))
        elif estado in ("AMBIGUO", "SIN_COINCIDENCIA"):
            no_aplicados.append((nombre_original, "; ".join(candidatos) if candidatos else "", estado))
        elif estado == "EXACTO":
            exactos += 1
        elif estado == "SIN_LISTA":
            sin_lista += 1
    L = []
    if resueltos:
        L.append("  Resueltos:")
        L += [f"    {original} -> {resuelto}" for original, resuelto in resueltos]
    if no_aplicados:
        L.append("  No aplicados:")
        L += [f"    {original} ({estado}) - candidatos: {cands or ''}. ESCRÍBETE CON EL NOMBRE COMPLETO."
              for original, cands, estado in no_aplicados]
    if exactos:
        L.append(f"  {exactos} nombre(s) exacto(s), sin cambios.")
    if sin_lista:
        L.append(f"  ⚠ Lista de jugadores activos no disponible: {sin_lista} nombre(s) sin verificar.")
    return L


ORDEN_ESTATUS = ("OUT", "DOUBTFUL", "QUESTIONABLE", "PROBABLE", "DAY-TO-DAY", "GTD")


def lineas_reporte_lesiones_completo(resoluciones, actualizado=None, ahora=None):
    """Reporte de lesiones con NOMBRES COMPLETOS (el resuelto contra la lista de activos: "K. Edwards" -> "Kessler
    Edwards") agrupado por estatus, y avisos si el reporte sale incompleto: vacío, nombres sin aplicar, jugadores sin
    verificar o más viejo de P.REPORTE_LESIONES_MAX_HORAS. Las bajas sin aplicar NO se están contando en el análisis."""
    if not resoluciones:
        return ["  ⚠️ REPORTE INCOMPLETO: no hay reporte de lesiones cargado (ninguna baja se está contando)."]
    grupos, sin_aplicar, sin_lista = {}, [], 0
    for original, estatus, estado, _clave, resuelto, candidatos in resoluciones:
        if estado in ("AMBIGUO", "SIN_COINCIDENCIA"):
            sin_aplicar.append((original, estatus, estado, candidatos))
            continue
        if estado == "SIN_LISTA":
            sin_lista += 1
        nombre = resuelto if (estado == "RESUELTO" and resuelto) else original
        grupos.setdefault(estatus, []).append(nombre)
    L = []
    claves = [e for e in ORDEN_ESTATUS if e in grupos] + sorted(e for e in grupos if e not in ORDEN_ESTATUS)
    for e in claves:
        L.append(f"  {e} ({len(grupos[e])}): " + ", ".join(grupos[e]))
    if sin_aplicar:
        L.append(f"  ⚠️ REPORTE INCOMPLETO: {len(sin_aplicar)} nombre(s) sin aplicar; esas bajas NO se están contando. "
                 "Escríbelos con el nombre completo:")
        for original, estatus, estado, candidatos in sin_aplicar:
            L.append(f"    {original} [{estatus}] ({estado})" + (f" - candidatos: {'; '.join(candidatos)}" if candidatos else ""))
    if sin_lista:
        L.append(f"  ⚠️ Lista de jugadores activos no disponible: {sin_lista} nombre(s) sin verificar.")
    if actualizado:
        try:
            horas = ((ahora or datetime.now()) - datetime.strptime(str(actualizado)[:16], "%Y-%m-%d %H:%M")
                     ).total_seconds() / 3600.0
            if horas > P.REPORTE_LESIONES_MAX_HORAS:
                L.append(f"  ⚠️ El reporte se actualizó hace {horas:.0f} h (más de {P.REPORTE_LESIONES_MAX_HORAS} h): "
                         "puede estar desactualizado.")
        except ValueError:
            pass
    return L


def a_texto(res):
    titulo = f"🏀 {res['away']} @ {res['home']} — {res['fecha']}"
    etiqueta_tipo = ETIQUETA_TIPO.get(res.get("tipo_juego"))
    if etiqueta_tipo:
        titulo += f" · {etiqueta_tipo}"
    L = [titulo]

    proy = res["proyeccion"]
    if proy:
        L.append("\n🏟️ PROYECCIÓN DEL PARTIDO")
        sin = proy.get("sin_ajuste")
        if sin:
            fav0 = res["home"] if sin["margen_local"] > 0 else res["away"]
            L.append(f"Sin ajuste por bajas: {res['home']} {sin['pts_local']} - {sin['pts_visitante']} {res['away']} "
                     f"| Total {sin['total']} | {fav0} por {abs(sin['margen_local'])}")
        L.append(f"Marcador{' CON BAJAS' if sin else ''}: {res['home']} {proy['pts_local']} - "
                 f"{proy['pts_visitante']} {res['away']}")
        favorito = res["home"] if proy["margen_local"] > 0 else res["away"]
        L.append(f"Total: {proy['total']} | Favorito: {favorito} por {abs(proy['margen_local'])}")
        L += _lineas_ajuste_bajas(proy, res)
        if proy["linea_total"] is not None:
            etiqueta = proy["valor_total"] or "sin valor"
            L.append(f"Total Vegas {proy['linea_total']} → {etiqueta}")
        if proy["spread_local"] is not None:
            lado = {"LOCAL": res["home"], "VISITANTE": res["away"]}.get(proy["valor_spread"], "sin valor")
            L.append(f"Spread Vegas {res['home']} {proy['spread_local']:+} → {lado}")

    if res.get("picks_partido"):
        L.append("\n🎯 JUGADAS DE PARTIDO (Draftea)")
        L += [_linea_partido(p, res) for p in res["picks_partido"]]

    ataques = []
    for atacante, datos in res["equipos"].items():
        if datos.get("dvp"):
            s = datos["dvp_stats"]
            ataques.append(f"• Ataque de {atacante}: {datos['dvp']} "
                           f"(rival permite {s['2p_pct']}% en 2P, {s['3p_pct']}% en 3P)")
    if res["contexto"] or ataques:      # el encabezado sale también cuando solo hay líneas de ataque
        L.append("\n🧭 CONTEXTO")
        L += [f"• {e}" for e in res["contexto"]]
        L += ataques

    L += _lineas_perfil(res)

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

    L += _lineas_draftea_valor(res)

    for fuente, titulo_f in (("Draftea", "🎯 JUGADAS DRAFTEA"), ("Oficial", "🎰 JUGADAS CASINO (referencia)")):
        picks = [p for p in res["picks"] if p["fuente"] == fuente]
        if picks:
            L.append(f"\n{titulo_f} ({len(picks)} encontradas)")
            L += [_linea_pick(p) for p in picks[:P.MAX_PICKS_MOSTRADOS]]

    descartados = res.get("descartados") or []
    por_edge = [p for p in descartados if "edge_excesivo" in (p.get("codigos_descarte") or [])]
    por_estres = [p for p in descartados if "edge_excesivo" not in (p.get("codigos_descarte") or [])]
    if por_edge:     # no se borran: se muestran aparte y se guardan con su resultado para ver si el filtro acierta
        L.append(f"\n🚫 DESCARTADAS POR EDGE EXCESIVO ({len(por_edge)}): el modelo ve {P.EDGE_CRUDO_MAX_PP:.0f}pp o más "
                 "que el casino; en el registro ese tramo rindió 44.3% y ROI -17%")
        L += [_linea_descartada(p) for p in por_edge[:P.MAX_DESCARTADAS_MOSTRADAS]]
        if len(por_edge) > P.MAX_DESCARTADAS_MOSTRADAS:
            L.append(f"… y {len(por_edge) - P.MAX_DESCARTADAS_MOSTRADAS} más")
    if por_estres:
        L.append(f"\n🚫 DESCARTADAS POR LA PRUEBA DE ESTRÉS ({len(por_estres)})")
        L += [_linea_descartada(p) for p in por_estres[:P.MAX_DESCARTADAS_MOSTRADAS]]
        if len(por_estres) > P.MAX_DESCARTADAS_MOSTRADAS:
            L.append(f"… y {len(por_estres) - P.MAX_DESCARTADAS_MOSTRADAS} más")
    alternativas = res.get("alternativas") or []
    if alternativas:
        L.append(f"\n🔁 ALTERNATIVAS ({len(alternativas)}): cuentan como la misma apuesta que otra ya listada")
        for p in alternativas[:P.MAX_DESCARTADAS_MOSTRADAS]:
            L.append(f"• {p['jugador']} | {p['mercado_nombre']} {p['direccion']} {p['linea']} | prob {_pct(p['prob_final'])}"
                     f"\n    ↳ {p.get('motivo_alternativa')}; la jugada principal es {p.get('reemplazada_por')}")
        if len(alternativas) > P.MAX_DESCARTADAS_MOSTRADAS:
            L.append(f"… y {len(alternativas) - P.MAX_DESCARTADAS_MOSTRADAS} más")

    L += _lineas_radar(res)

    for fuente, parlay in res["parlays"].items():
        L.append(f"\n🎟️ PARLAY SUGERIDO ({fuente}, {len(parlay['piernas'])} piernas)")
        for p in parlay["piernas"]:
            L.append(f"-> {p['jugador']} {p['mercado_nombre']} {p['direccion']} {p['linea']}")
        L.append(f"Prob. conjunta aprox.: {_pct(parlay['prob_conjunta'])} "
                 "(asume piernas independientes; es optimista)")

    if descartados and not res["picks"]:
        L.append("\n🛑 PASS: ninguna jugada supera la prueba de estrés.")
    elif not res["picks"] and not res.get("picks_partido") and res["proyeccion"]:
        if res["jugadores_analizados"] == 0 and not res.get("draftea_partido_capturado"):
            L.append("\n🚫 No había líneas que analizar (ni de jugadores ni de partido). "
                     "Captura líneas de Draftea con capturar.py o espera a que haya líneas de casino.")
        else:
            L.append("\n🚫 Nada cumplió los umbrales de valor. No apostar es una decisión válida.")

    L += _lineas_seguras(res)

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