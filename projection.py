"""
ETAPA 2 - Proyección de jugador.

Proyecta  media = tasa_por_minuto x minutos_proyectados  y la ajusta por localía,
descanso, rival, ritmo, riesgo de blowout, faltas, H2H y tipo de juego. Además estima la
desviación para poder calcular probabilidades (edge_model.py).
Pura: recibe DataFrames, no descarga nada.
"""
import numpy as np
import pandas as pd

import calibracion as C
import contexto
import parametros as P


def _pesos(n, media_vida):
    """Pesos exponenciales: índice 0 = partido más reciente."""
    return 0.5 ** (np.arange(n) / media_vida)


def _media_pond(x, w):
    return float(np.sum(x * w) / np.sum(w))


def _std_pond(x, w):
    if len(x) < 2:
        return 0.0
    media = _media_pond(x, w)
    varianza = float(np.sum(w * (x - media) ** 2) / np.sum(w))
    n_eff = (np.sum(w) ** 2) / np.sum(w ** 2)
    if n_eff > 1:
        varianza *= n_eff / (n_eff - 1)
    return varianza ** 0.5


def _rival_de(matchup):
    """'LAL vs. GSW' / 'LAL @ GSW' -> 'GSW'."""
    return str(matchup).split()[-1]


def contar_juegos_fuera(fecha_ultimo_juego, juegos_equipo, inicio_temporada):
    """Partidos del equipo posteriores al último juego del jugador.
    Si ese último juego es de una temporada anterior devuelve 0 (esa ausencia fue el verano).
    juegos_equipo: [{'fecha': Timestamp, ...}] como los que devuelve get_juegos_recientes_equipo."""
    if fecha_ultimo_juego is None or fecha_ultimo_juego < inicio_temporada:
        return 0
    return sum(1 for j in juegos_equipo if j["fecha"] > fecha_ultimo_juego)


def proyectar_jugador(df, mercado, fecha, rival, es_local,
                      pace_factor=1.0, def_factor=1.0,
                      spread_abs=None, es_favorito=None, extra_puntos=0.0, minutos_max=None,
                      ctx_tipo=None, pos_factor=1.0, minutos_extra=0.0, juegos_fuera=0, spread_vegas=None):
    """
    df: game log (más reciente primero) con GAME_DATE, MATCHUP, MIN, PF y la columna del mercado.
    pace_factor: ritmo esperado del partido relativo al habitual del jugador.
    def_factor: DEF_RATING del rival / promedio de la liga (>1 = defensa débil).
    minutos_max: límite de minutos conocido (restricción del entrenador); se aplica al final.
    ctx_tipo: parámetros del tipo de juego (contexto.obtener); None = neutro.
    pos_factor: ajuste por defensa vs posición (defensa_posicion.factor_posicion); 1.0 = sin ajuste.
    spread_vegas: |spread| REAL de Vegas (None si no hay). Solo lo usan el ajuste de minutos por escenario y el
    escenario de paliza ponderado; spread_abs sigue siendo lo que usa el recorte de blowout de siempre.
    Devuelve dict con media, sigma y diagnóstico, o None si no hay muestra suficiente.
    """
    ctx = ctx_tipo or contexto.NEUTRO
    info = P.MERCADOS[mercado]
    cols = info["cols"]
    fecha = pd.to_datetime(fecha)

    df = df[df["MIN"] > 0]
    ventana = df.head(P.VENTANA_PARTIDOS)
    n = len(ventana)
    if n < P.MIN_PARTIDOS:
        return None

    s = ventana[cols].sum(axis=1).to_numpy(dtype=float)
    m = ventana["MIN"].to_numpy(dtype=float)
    w_forma = _pesos(n, P.MEDIA_VIDA_FORMA)
    w_min = _pesos(n, P.MEDIA_VIDA_MINUTOS)

    tasa = float(np.sum(w_forma * s) / np.sum(w_forma * m))       # estadística por minuto
    min_base = _media_pond(m, w_min)
    media_cruda = _media_pond(s, w_forma)
    flags = []

    # ---- Minutos proyectados ------------------------------------------------
    factor_min = 1.0

    dias_descanso = (fecha - df["GAME_DATE"].iloc[0]).days - 1
    b2b = dias_descanso == 0
    if b2b:
        factor_min *= P.FACTOR_B2B_MINUTOS
        flags.append("Back-to-back")

    ultimos10 = ventana.head(10)
    pf36 = float(ultimos10["PF"].sum() / ultimos10["MIN"].sum() * 36.0)
    flag_faltas = pf36 >= P.FALTAS_POR_36_FLAG
    if flag_faltas:
        factor_min *= P.FACTOR_MINUTOS_FALTAS
        flags.append(f"Propenso a faltas ({pf36:.1f}/36)")

    # Tipo de juego: en playoffs/play-in la rotación se acorta (titulares suben, banca baja)
    if min_base >= P.UMBRAL_TITULAR_MIN:
        factor_min *= ctx["min_mult_titular"]
    elif min_base < P.UMBRAL_BANCA_MIN:
        factor_min *= ctx["min_mult_banca"]
    if ctx["etiqueta"]:
        flags.append(ctx["etiqueta"])

    # con BLOWOUT_PONDERADO y spread real de Vegas, la pérdida de minutos por paliza la modela el escenario de paliza
    # (si no, el recorte lineal y el escenario contarían dos veces el mismo efecto)
    paliza_ponderada = P.BLOWOUT_PONDERADO and spread_vegas is not None
    if spread_abs is not None and min_base >= P.BLOWOUT_MIN_TITULAR and not paliza_ponderada:
        exceso = max(0.0, spread_abs - P.BLOWOUT_UMBRAL)
        penal = min(1.0 - P.BLOWOUT_MIN_FACTOR, exceso * P.BLOWOUT_PENAL_POR_PUNTO) * ctx["blowout_mult"]
        if es_favorito is False:
            penal *= 0.5   # el perdedor también se sienta, pero menos
        if P.USAR_CALIBRACION:
            penal *= C.BLOWOUT_FACTOR   # el registro mostró minutos reales mayores a los proyectados
        if penal > 0:
            factor_min *= (1.0 - penal)
            flags.append(f"Riesgo de blowout (-{penal * 100:.0f}% min)")

    minutos_proy = min(min_base * factor_min, ctx["minutos_max"])
    minutos_antes_extra = minutos_proy
    if minutos_extra > 0:
        minutos_proy = min(minutos_proy + minutos_extra, P.MINUTOS_TOPE_JUGADOR)
        if P.USAR_CALIBRACION:
            minutos_proy = max(minutos_proy, minutos_antes_extra)   # el tope no recorta a quien ya proyecta más
        if minutos_extra >= 1:
            flags.append(f"+{minutos_extra:.0f} min por bajas")
    # Ajuste PROVISIONAL de minutos por escenario (parejo / spread alto), sin contar dos veces el "+N min por bajas"
    extra_aplicado = (minutos_proy - minutos_antes_extra) if minutos_extra > 0 else 0.0
    aj_escenario = C.ajuste_minutos_escenario(spread_vegas, min_base, extra_aplicado)
    if aj_escenario:
        tope = max(minutos_proy, P.MINUTOS_TOPE_JUGADOR)
        minutos_proy = max(5.0, min(minutos_proy + aj_escenario, tope))
        if abs(aj_escenario) >= 0.6:       # el factor de partido parejo (+0.5) va solo a la columna, no a la pantalla
            flags.append(f"Ajuste de minutos por escenario ({aj_escenario:+.1f} min, PROVISIONAL)")
    if minutos_max is not None and minutos_proy > minutos_max:
        minutos_proy = float(minutos_max)
        flags.append(f"Límite de minutos ({minutos_max:g})")

    p_pal = C.prob_paliza(spread_vegas) if paliza_ponderada else 0.0
    min_pal = None
    if p_pal > 0:
        min_pal = C.minutos_paliza(min_base, minutos_proy)
        if min_base >= P.BLOWOUT_MIN_TITULAR:
            flags.append(f"Riesgo de blowout ponderado (prob. de paliza {p_pal:.0%})")

    if juegos_fuera >= P.REGRESO_JUEGOS_FUERA:
        flags.append(f"Regreso de lesión ({juegos_fuera} juegos fuera)")

    # ---- Tasa por minuto ajustada --------------------------------------------
    f_rate = 1.0 + (P.FACTOR_LOCALIA if es_local else -P.FACTOR_LOCALIA)
    if b2b:
        f_rate *= P.FACTOR_B2B_RATE

    sens = P.DEF_SENSIBILIDAD.get(mercado, 0.0)
    f_rival = 1.0 + sens * (def_factor - 1.0)
    f_rate *= f_rival * pace_factor * ctx["ritmo_mult"]
    if pos_factor != 1.0:
        f_rate *= pos_factor
        if abs(pos_factor - 1.0) >= 0.01:
            flags.append(f"Defensa vs posición: {(pos_factor - 1.0) * 100:+.0f}%")

    # H2H con la muestra completa cargada (puede incluir la temporada anterior)
    f_h2h = 1.0
    rivales = df["MATCHUP"].map(_rival_de)
    h2h = df[rivales == rival]
    if len(h2h) >= P.H2H_MIN_PARTIDOS and df["MIN"].sum() > 0 and h2h["MIN"].sum() > 0:
        tasa_h2h = float(h2h[cols].to_numpy().sum() / h2h["MIN"].sum())
        tasa_todo = float(df[cols].to_numpy().sum() / df["MIN"].sum())
        if tasa_todo > 0:
            ratio = tasa_h2h / tasa_todo
            peso = len(h2h) / (len(h2h) + P.H2H_K)
            ajuste = max(-P.H2H_TOPE, min(P.H2H_TOPE, peso * (ratio - 1.0)))
            f_h2h = 1.0 + ajuste
            if abs(ajuste) >= 0.01:
                flags.append(f"H2H vs {rival} ({len(h2h)}j): {ajuste * 100:+.0f}%")
    f_rate *= f_h2h

    media = tasa * f_rate * minutos_proy
    extra_puntos_aplicado = 0.0
    if "PTS" in cols:
        media += extra_puntos
        extra_puntos_aplicado = extra_puntos
        if extra_puntos >= 0.3:
            flags.append(f"+{extra_puntos:.1f} pts por volumen liberado")

    # ---- Desviación ----------------------------------------------------------
    sigma_cruda = _std_pond(s, w_forma)
    escala = media / media_cruda if media_cruda > 0 else 1.0
    sigma = sigma_cruda * min(max(escala, 0.5), 1.3)
    if info["dist"] == "normal":
        sigma = max(sigma, P.SIGMA_PISO_REL * media)
    else:
        sigma = max(sigma, (media * P.SOBREDISPERSION_MIN) ** 0.5)
    sigma *= ctx["sigma_mult"]
    if P.USAR_CALIBRACION:
        sigma *= C.ESCALA_SIGMA.get(mercado, 1.0)   # la desviación real fue mayor que la del motor

    # ---- Hot streak (informativo: la forma reciente ya pesa más en la tasa) --------
    ultimos5 = float(np.mean(s[:5]))
    base = float(np.mean(s))
    is_hot_streak = base > 0 and ultimos5 >= base * (1.0 + P.HOT_STREAK_UMBRAL)
    if is_hot_streak:
        flags.append("🔥 Hot streak")

    return {
        "media": round(media, 2),
        "sigma": round(sigma, 2),
        "media_cruda": round(media_cruda, 2),
        "minutos_base": round(min_base, 1),
        "minutos_proy": round(minutos_proy, 1),
        # lo que realmente entró a la proyección (para registrarlo): minutos_extra es la diferencia
        # tras el tope MINUTOS_TOPE_JUGADOR (puede ser negativa si el jugador ya pasaba de ese tope)
        # y extra_puntos solo cuenta en mercados con puntos
        "minutos_extra": round(minutos_proy - minutos_antes_extra, 2) if minutos_extra > 0 else 0.0,
        "extra_puntos": round(extra_puntos_aplicado, 2),
        "ajuste_escenario_min": round(aj_escenario, 2),
        "p_paliza": round(p_pal, 4),
        "minutos_paliza": None if min_pal is None else round(min_pal, 2),
        "n_partidos": n,
        "is_hot_streak": bool(is_hot_streak),
        "minutes_restriction_flag": bool(flag_faltas),
        "back_to_back": bool(b2b),
        "flags": flags,
    }