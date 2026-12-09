"""Calibracion y prueba de estres de minutos para el motor NBA.

Derivado del diagnostico de picks.db (570 picks resueltos, 932 lineas con resultado).
Todos los parametros estan arriba para que puedas ajustarlos cuando haya mas datos.

Uso minimo, por cada linea que analiza el motor:

    from calibracion import evaluar_linea
    r = evaluar_linea(mercado="player_assists", direccion="UNDER", linea=6.5,
                      proy=4.73, sigma=2.0, min_proy=25.4,
                      prob_modelo_over=0.32, prob_justa_over=0.40,
                      edge_motor_pp=3.8)
    r["aprobado"], r["p_final"], r["p_estres"], r["motivos"]

Cambios respecto a la primera version:
  - La prueba de estres usa la misma distribucion que el motor para cada mercado
    (parametros.MERCADOS[mercado]["dist"]: normal para puntos, conteo para el resto).
  - El tope de edge se mide con el edge del motor (mezcla 50/50 con el mercado), que es
    con el que se calibro el diagnostico. Se pasa como edge_motor_pp. Si no se pasa, se usa
    el edge calibrado (que casi nunca llega al tope).
"""
import json
import math
import os

import parametros as P
from edge_model import probabilidades

# ------------------------------------------------------------------ parametros
# Peso del modelo frente al mercado (0 = solo mercado). Salio de minimizar Brier
# en 932 lineas: global 0.00, asistencias 0.15, robos 0.55 (n=75, poco confiable).
PESO_MODELO = {
    "player_assists": 0.15,
    "player_steals": 0.30,   # recortado desde 0.55 por muestra chica
}
PESO_MODELO_DEFECTO = 0.05

# La desviacion real de los errores fue mayor que la sigma del motor.
ESCALA_SIGMA = {
    "player_points": 1.11,
    "player_rebounds": 1.08,
    "player_threes": 1.12,
    "player_blocks": 1.13,
}

# Minutos extra para la prueba de estres (~ media + 1 desviacion del error real).
# (min_proy_desde, min_proy_hasta, minutos_extra)
ESTRES_MINUTOS = [(0, 22, 9.0), (22, 30, 7.0), (30, 99, 6.0)]

# --- Correcciones dentro del motor (solo con parametros.USAR_CALIBRACION = True) ---
# Minutos reales - proyectados segun companeros fuera (diagnostico: 0 -> +0.7, 1 -> +2.6, 2 o mas -> +3.4).
MINUTOS_EXTRA_POR_BAJAS = {0: 0.7, 1: 2.6, 2: 3.4}
# Mercados donde el modelo subestimaba la probabilidad de OVER (modelo < real en las 932 lineas): ahi
# sumar minutos corrige. Puntos (48.7% vs 45.1% real) y robos (43.8% vs 41.3%) ya la sobreestimaban:
# sumarles minutos las empeora. Los mercados combinados no tienen historial y quedan fuera.
MINUTOS_EXTRA_MERCADOS = ("player_assists", "player_rebounds", "player_threes", "player_blocks")
# Fraccion del recorte por blowout que se conserva (0.5 = la mitad).
BLOWOUT_FACTOR = 0.5

# Combinaciones con evidencia clara de fuga en el registro.
BLOQUEADAS = {("player_points", "OVER"): "Puntos OVER: 39.1% de acierto en 138 picks (ROI -27%)"}

# Edge del MOTOR sobre el cual el registro rindio peor (8-12pp: 46.2%, 12-20pp: 50.7%).
EDGE_MAX_PP = 8.0
# Probabilidad minima bajo estres para aprobar.
P_ESTRES_MIN = 0.55
# Probabilidad minima del mercado (sin vig) para ese lado.
P_MERCADO_MIN = 0.50


# ------------------------------------------------------------------ utilidades
def _cdf(z):
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def prob_over_normal(linea, mu, sigma):
    """P(X > linea) para lineas .5 con aproximacion normal.
    Se conserva por compatibilidad; la prueba de estres ya no la usa."""
    sigma = max(sigma, 1e-6)
    return 1.0 - _cdf((linea - mu) / sigma)


def prob_lado(p_over, direccion):
    return p_over if direccion.upper() == "OVER" else 1.0 - p_over


def sigma_ajustada(mercado, sigma):
    return sigma * ESCALA_SIGMA.get(mercado, 1.0)


def minutos_extra_calibrado(mercado, companeros_out):
    """Minutos que se suman a la proyeccion con USAR_CALIBRACION (0.0 en los mercados no incluidos)."""
    if mercado not in MINUTOS_EXTRA_MERCADOS:
        return 0.0
    n = max(0, int(companeros_out or 0))
    return MINUTOS_EXTRA_POR_BAJAS[min(n, max(MINUTOS_EXTRA_POR_BAJAS))]


def minutos_estres(min_proy):
    for lo, hi, extra in ESTRES_MINUTOS:
        if lo <= min_proy < hi:
            return min_proy + extra
    return min_proy + ESTRES_MINUTOS[-1][2]


def edge_excesivo(edge_crudo_pp):
    """True si el edge crudo llega al tope EDGE_CRUDO_MAX_PP (con tolerancia: 0.70-0.50 da 19.999999999999996)."""
    return edge_crudo_pp >= P.EDGE_CRUDO_MAX_PP - 1e-9


def minutos_estres_menos(min_proy):
    """Minutos del escenario de ESTRÉS HACIA ABAJO (la prueba que debe aguantar un OVER)."""
    resta = P.ESTRES_MINUTOS_MENOS[-1][2]
    for lo, hi, r in P.ESTRES_MINUTOS_MENOS:
        if lo <= min_proy < hi:
            resta = r
            break
    return max(min(P.ESTRES_MINUTOS_PISO, min_proy), min_proy + resta)


def minutos_extra_sombra(companeros_out):
    """Minutos extra por bajas SIN restringir al mercado (sombra: se guardan también para Under y puntos, no se aplican)."""
    n = max(0, int(companeros_out or 0))
    return MINUTOS_EXTRA_POR_BAJAS[min(n, max(MINUTOS_EXTRA_POR_BAJAS))]


def ajuste_minutos_escenario(spread_vegas, min_base, minutos_extra_aplicado=0.0):
    """Ajuste PROVISIONAL de minutos por escenario (cambio 5). spread_vegas: |spread| REAL de Vegas (None = sin ajuste).
    Partido parejo: + (observado x encogimiento), reducido en los minutos que ya sumó "+N min por bajas"
    (mismo residual: no se cuenta dos veces). Spread alto y titular: - (observado x encogimiento), salvo con
    BLOWOUT_PONDERADO (el escenario de paliza ya lo modela)."""
    if not P.AJUSTE_MIN_ESCENARIO or spread_vegas is None:
        return 0.0
    if spread_vegas < P.MIN_ESCENARIO_SPREAD_ALTO:
        base = P.MIN_PAREJO_OBSERVADO * P.MIN_ESCENARIO_ENCOGIMIENTO
        return max(0.0, base - max(0.0, minutos_extra_aplicado or 0.0))
    if P.BLOWOUT_PONDERADO or min_base < P.BLOWOUT_MIN_TITULAR:
        return 0.0
    return P.MIN_SPREAD_ALTO_TITULAR_OBSERVADO * P.MIN_ESCENARIO_ENCOGIMIENTO


def prob_paliza(spread_vegas):
    """Probabilidad de paliza (margen >= BLOWOUT_MARGEN_PALIZA hacia cualquier lado) con una normal centrada en el spread
    de Vegas, con piso BLOWOUT_PROB_MIN aun con spread chico. 0.0 si BLOWOUT_PONDERADO está apagado o no hay spread."""
    if not P.BLOWOUT_PONDERADO or spread_vegas is None:
        return 0.0
    s, m, sg = abs(spread_vegas), P.BLOWOUT_MARGEN_PALIZA, P.SIGMA_MARGEN
    cola = (1.0 - _cdf((m - s) / sg)) + _cdf((-m - s) / sg)
    return min(P.BLOWOUT_PROB_MAX, max(P.BLOWOUT_PROB_MIN, cola))


def minutos_paliza(min_base, minutos_normal):
    """Minutos del jugador en el escenario de paliza (titular baja, banca sube)."""
    if min_base >= P.UMBRAL_TITULAR_MIN:
        return minutos_normal * P.BLOWOUT_ESC_MIN_TITULAR
    if min_base < P.UMBRAL_BANCA_MIN:
        return minutos_normal * P.BLOWOUT_ESC_MIN_BANCA
    return minutos_normal


def p_over_mezcla(mercado, linea, media, sigma, minutos_normal, minutos_pal, p_pal):
    """P(OVER) como mezcla ponderada: (1-p) x escenario normal + p x escenario paliza (media por tasa por minuto,
    sigma por sqrt(razón de minutos)). Los pushes se reparten fuera, igual que en el motor."""
    dist = P.MERCADOS.get(mercado, {}).get("dist", "normal")

    def _p(mu, sg):
        p_o, p_u, _ = probabilidades(mu, sg, linea, dist)
        return p_o / (p_o + p_u) if (p_o + p_u) > 0 else 0.5
    razon = minutos_pal / max(minutos_normal, 1e-6)
    return (1.0 - p_pal) * _p(media, sigma) + p_pal * _p(media * razon, sigma * math.sqrt(max(razon, 1e-6)))


_K_CACHE = {"ruta": None, "mtime": None, "datos": None}


def _cargar_k():
    """Contenido de calibracion_k.json (calibrar_k.py --guardar) o None si no hay o no es válido."""
    if not P.USAR_K_CALIBRADO:
        return None
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), P.K_ARCHIVO)
    try:
        mtime = os.path.getmtime(ruta)
    except OSError:
        return None
    if _K_CACHE["ruta"] == ruta and _K_CACHE["mtime"] == mtime:
        return _K_CACHE["datos"]
    try:
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        if not isinstance(datos.get("mercados"), dict) or not isinstance(datos.get("global"), dict):
            datos = None
    except (OSError, ValueError, AttributeError):
        datos = None
    _K_CACHE.update(ruta=ruta, mtime=mtime, datos=datos)
    return datos


def k_calibrado(mercado):
    """k de calibracion_k.json para ese mercado (el propio si tenía muestra, si no el global) o None."""
    datos = _cargar_k()
    if not datos:
        return None
    k = (datos["mercados"].get(mercado) or {}).get("k")
    if k is None:
        k = datos["global"].get("k")
    return None if k is None else min(P.K_MAXIMO, max(P.K_MINIMO, float(k)))


def estado_k():
    """('ok'|'sin_archivo'|'sin_muestra'|'apagado', texto) para avisar en la salida."""
    if not P.USAR_K_CALIBRADO:
        return "apagado", ""
    datos = _cargar_k()
    if not datos:
        return "sin_archivo", ("Sin calibracion_k.json: se usan los pesos manuales del modelo. "
                               "Corre: python calibrar_k.py --guardar")
    if datos["global"].get("k") is None:
        return "sin_muestra", (f"calibracion_k.json: solo {datos.get('n_lineas', 0)} líneas con resultado "
                               f"(mínimo {datos.get('min_lineas', P.MIN_LINEAS_K)}): se usan los pesos manuales.")
    return "ok", ""


def descripcion_k():
    """Una línea para mostrar al arrancar el motor: si los pesos vienen del archivo calibrado o son los manuales."""
    if not P.USAR_K_CALIBRADO:
        return "k (peso del modelo): pesos MANUALES de calibracion.py (USAR_K_CALIBRADO apagado)"
    datos = _cargar_k()
    if not datos:
        return "k (peso del modelo): pesos MANUALES de calibracion.py (no hay calibracion_k.json)"
    if datos["global"].get("k") is None:
        return (f"k (peso del modelo): pesos MANUALES de calibracion.py (calibracion_k.json tiene solo "
                f"{datos.get('n_lineas', 0)} líneas con resultado)")
    ks = ", ".join(f"{m.replace('player_', '')} {k_calibrado(m):.2f}{'' if (d or {}).get('usa') == 'mercado' else '*'}"
                   for m, d in datos["mercados"].items() if k_calibrado(m) is not None)
    return (f"k (peso del modelo): ARCHIVO calibracion_k.json generado {str(datos.get('generado', '?'))[:10]} con "
            f"{datos.get('n_lineas', '?')} líneas | global {datos['global']['k']:.2f} | {ks} (* = usa el global)")


def peso_modelo(mercado):
    """Peso del modelo frente al mercado (k): el calibrado con picks.db si existe, si no el manual."""
    k = k_calibrado(mercado)
    if k is not None:
        return k
    return PESO_MODELO.get(mercado, PESO_MODELO_DEFECTO)


def p_final_mezclada(mercado, prob_modelo_over, prob_justa_over):
    """Mezcla lineal: p = mercado + w * (modelo - mercado). Devuelve prob. de OVER."""
    w = peso_modelo(mercado)
    return prob_justa_over + w * (prob_modelo_over - prob_justa_over)


def prob_modelo_lado(mercado, direccion, linea, mu, sigma):
    """Prob. del lado elegido con la misma distribucion que usa el motor para ese mercado.
    Los pushes (lineas enteras) se reparten fuera: se condiciona a que haya resultado."""
    dist = P.MERCADOS.get(mercado, {}).get("dist", "normal")
    p_o, p_u, _ = probabilidades(mu, sigma, linea, dist)
    total = p_o + p_u
    p_over = p_o / total if total > 0 else 0.5
    return prob_lado(p_over, direccion)


def prob_estres(mercado, direccion, linea, proy, sigma, min_proy, sigma_ya_escalada=False, extra_puntos=0.0):
    """Prob. del lado elegido si el jugador juega los minutos de estres.
    Escala la proyeccion por tasa por minuto y la sigma por sqrt(razon de minutos).
    sigma_ya_escalada: la sigma ya trae ESCALA_SIGMA (motor con USAR_CALIBRACION): no se escala otra vez.
    extra_puntos: puntos extra que se suman a la media del escenario (Under con bajas del equipo)."""
    m_est = minutos_estres(min_proy)
    razon = m_est / max(min_proy, 1e-6)
    mu = proy * razon + (extra_puntos or 0.0)
    sg = (sigma if sigma_ya_escalada else sigma_ajustada(mercado, sigma)) * math.sqrt(razon)
    return prob_modelo_lado(mercado, direccion, linea, mu, sg), m_est


def prob_estres_menos(mercado, direccion, linea, proy, sigma, min_proy, sigma_ya_escalada=False):
    """Prob. del lado elegido si el jugador juega MENOS minutos (escenario de estrés hacia abajo)."""
    m_est = minutos_estres_menos(min_proy)
    razon = m_est / max(min_proy, 1e-6)
    sg = (sigma if sigma_ya_escalada else sigma_ajustada(mercado, sigma)) * math.sqrt(razon)
    return prob_modelo_lado(mercado, direccion, linea, proy * razon, sg), m_est


# ------------------------------------------------------------------ evaluacion
def evaluar_linea(mercado, direccion, linea, proy, sigma, min_proy,
                  prob_modelo_over, prob_justa_over, edge_motor_pp=None, sigma_ya_escalada=False,
                  extra_puntos=0.0):
    """Devuelve un dict con la probabilidad calibrada y si la jugada pasa los filtros.

    edge_motor_pp: edge del motor en puntos porcentuales (prob_final - prob_justa del lado
    elegido, x100). Si es None se usa el edge calibrado.
    """
    direccion = direccion.upper()
    p_over = p_final_mezclada(mercado, prob_modelo_over, prob_justa_over)
    p_final = prob_lado(p_over, direccion)
    p_mercado = prob_lado(prob_justa_over, direccion)
    edge_pp = (p_final - p_mercado) * 100.0
    edge_ref = edge_pp if edge_motor_pp is None else edge_motor_pp
    bidir = P.ESTRES_BIDIRECCIONAL
    extra_under = (extra_puntos if (P.ESTRES_UNDER_CON_EXTRAS and direccion == "UNDER") else 0.0)
    p_est, m_est = prob_estres(mercado, direccion, linea, proy, sigma, min_proy, sigma_ya_escalada, extra_under)
    p_est_menos, m_est_menos = prob_estres_menos(mercado, direccion, linea, proy, sigma, min_proy, sigma_ya_escalada)
    # edge CRUDO del lado jugado: prob_modelo - prob_justa (sin mezclar con k ni calibrar)
    edge_crudo_pp = (prob_lado(prob_modelo_over, direccion) - p_mercado) * 100.0

    motivos, codigos = [], []
    if (mercado, direccion) in BLOQUEADAS and P.DESCARTAR_PUNTOS_OVER:
        motivos.append(BLOQUEADAS[(mercado, direccion)])
        codigos.append("puntos_over")
    if p_mercado < P_MERCADO_MIN - 1e-9:   # tolerancia: 1/1.90*0.95 da 0.49999999999999994
        motivos.append(f"el mercado da solo {p_mercado:.0%} a este lado")
        codigos.append("mercado_bajo")
    # OVER debe aguantar MENOS minutos y UNDER MÁS minutos (con ESTRES_BIDIRECCIONAL); sin él, siempre más minutos
    if bidir and direccion == "OVER":
        if p_est_menos < P_ESTRES_MIN:
            motivos.append(f"bajo estres de menos minutos ({m_est_menos:.0f} min) la prob. cae a {p_est_menos:.0%}")
            codigos.append("estres_menos")
    elif p_est < P_ESTRES_MIN:
        motivos.append(f"bajo estres ({m_est:.0f} min) la prob. cae a {p_est:.0%}")
        codigos.append("estres")
    if abs(edge_ref) > EDGE_MAX_PP:
        motivos.append(f"edge de {edge_ref:.1f}pp: tramo donde el registro rindio peor")
        codigos.append("edge_motor")
    if P.FILTRO_EDGE_EXCESIVO and edge_excesivo(edge_crudo_pp):
        motivos.append(f"edge excesivo: el modelo ve {edge_crudo_pp:.0f}pp más que el casino "
                       f"(>= {P.EDGE_CRUDO_MAX_PP:.0f}pp: 44.3% de acierto y ROI -17% en 149 picks)")
        codigos.append("edge_excesivo")

    return {
        "p_final": p_final,
        "p_mercado": p_mercado,
        "edge_pp": edge_pp,
        "edge_motor_pp": edge_motor_pp,
        "min_estres": m_est,
        "p_estres": p_est,
        "min_estres_menos": m_est_menos,
        "p_estres_menos": p_est_menos,
        # el escenario ADVERSO para el lado jugado: OVER -> menos minutos, UNDER -> más minutos
        "min_estres_adverso": m_est_menos if (bidir and direccion == "OVER") else m_est,
        "p_estres_adverso": p_est_menos if (bidir and direccion == "OVER") else p_est,
        "edge_crudo_pp": edge_crudo_pp,
        "cuota_minima": 1.0 / p_final if p_final > 0 else float("inf"),
        "aprobado": not motivos,
        "motivos": motivos,
        "codigos": codigos,
    }


if __name__ == "__main__":
    # Ejemplo: Fox Asistencias UNDER 6.5 (valores del motor del 21/11)
    r = evaluar_linea("player_assists", "UNDER", 6.5, 4.73, 2.0, 25.4, 0.32, 0.40,
                      edge_motor_pp=4.0)
    for k, v in r.items():
        print(f"{k}: {v}")