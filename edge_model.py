"""
ETAPA 1 - Probabilidad y edge.

Convierte una proyección (media + desviación) en P(over)/P(under), la compara con
la probabilidad "justa" del mercado (cuotas sin vig) y decide si hay valor.
Matemática pura: no depende de nba_api ni de internet.
"""
import math

import parametros as P


def _phi(z):
    """CDF de la normal estándar."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


phi = _phi  # público: lo usa el motor para mercados de partido


def _cuota_valida(precio, permitir_minimo=True):
    """True si la cuota decimal es finita y cumple el mínimo configurado."""
    if precio is None:
        return False
    try:
        precio = float(precio)
    except (TypeError, ValueError):
        return False
    minimo = float(getattr(P, "CUOTA_MINIMA", 1.30))
    return math.isfinite(precio) and precio >= minimo and precio > 1.0


def quitar_vig(precio_over, precio_under):
    """Cuotas decimales Over/Under -> probabilidades justas (suman 1)."""
    if (precio_over is None or precio_under is None
            or not math.isfinite(float(precio_over))
            or not math.isfinite(float(precio_under))
            or float(precio_over) <= 1.0 or float(precio_under) <= 1.0):
        raise ValueError("Ambas cuotas deben ser números finitos mayores que 1.0.")
    io, iu = 1.0 / float(precio_over), 1.0 / float(precio_under)
    total = io + iu
    return io / total, iu / total


def _cdf_conteo(k, media, varianza):
    """P(X <= k) para conteos: Poisson si no hay sobredispersión, binomial negativa si la hay."""
    k = int(k)
    if k < 0:
        return 0.0
    if media <= 0:
        return 1.0

    if varianza <= media * 1.0001:
        total = sum(
            math.exp(-media + i * math.log(media) - math.lgamma(i + 1))
            for i in range(k + 1)
        )
        return min(1.0, total)

    r = media * media / (varianza - media)
    p = r / (r + media)
    total = 0.0
    for i in range(k + 1):
        logpmf = (
            math.lgamma(i + r) - math.lgamma(r) - math.lgamma(i + 1)
            + r * math.log(p) + i * math.log(1.0 - p)
        )
        total += math.exp(logpmf)
    return min(1.0, total)


def probabilidades(media, sigma, linea, distribucion):
    """
    Devuelve (p_over, p_under, p_push) para una línea.
      Over gana si X > linea (X entero)
      Under gana si X < linea
    Con líneas .5 no hay push.
    """
    k_over = math.floor(linea) + 1
    k_under = math.ceil(linea) - 1

    if distribucion == "normal":
        sigma = max(sigma, 1e-6)
        p_under = _phi((k_under + 0.5 - media) / sigma)
        p_over = 1.0 - _phi((k_over - 0.5 - media) / sigma)
    else:
        varianza = sigma ** 2
        p_under = _cdf_conteo(k_under, media, varianza)
        p_over = 1.0 - _cdf_conteo(k_over - 1, media, varianza)

    p_push = max(0.0, 1.0 - p_over - p_under)
    return p_over, p_under, p_push


def combinar_con_mercado(p_modelo, p_justa, peso_modelo):
    """Mezcla modelo y mercado: el mercado es informativo, no se ignora."""
    return peso_modelo * p_modelo + (1.0 - peso_modelo) * p_justa


def valor_esperado(prob, precio_decimal):
    """EV por unidad apostada: probabilidad de ganar × cuota decimal - 1."""
    if not _cuota_valida(precio_decimal, permitir_minimo=False):
        raise ValueError("El precio debe ser una cuota decimal válida mayor que 1.0.")
    if not math.isfinite(float(prob)) or not 0.0 <= float(prob) <= 1.0:
        raise ValueError("La probabilidad debe estar entre 0 y 1.")
    return float(prob) * float(precio_decimal) - 1.0


def kelly(prob, precio_decimal, fraccion):
    """Fracción de Kelly (escalada por fraccion); valor informativo, no garantía."""
    if not _cuota_valida(precio_decimal, permitir_minimo=False):
        return 0.0
    if not math.isfinite(float(prob)) or not 0.0 <= float(prob) <= 1.0:
        return 0.0
    b = float(precio_decimal) - 1.0
    if b <= 0:
        return 0.0
    f = (float(prob) * b - (1.0 - float(prob))) / b
    return max(0.0, f) * max(0.0, float(fraccion))


def prob_equilibrio(multiplicador, piernas):
    """Probabilidad mínima por pierna para no perder en un pick'em con pago fijo."""
    return multiplicador ** (-1.0 / piernas)


def media_implicita(p_over, sigma, linea, distribucion):
    """Media (con la misma sigma) para la que P(X > linea) = p_over. Bisección."""
    p_over = min(max(p_over, 1e-4), 1.0 - 1e-4)
    lo = -5.0 * sigma if distribucion == "normal" else 0.0
    hi = linea + 10.0 * sigma + 10.0
    for _ in range(60):
        medio = (lo + hi) / 2.0
        if probabilidades(medio, sigma, linea, distribucion)[0] < p_over:
            lo = medio
        else:
            hi = medio
    return (lo + hi) / 2.0


def escalera_multiplicadores(
    media, sigma, linea, distribucion, p_justa_over, lado="OVER", pasos=None,
    peso_modelo=None, con_equilibrio=False
):
    """
    Para umbrales cercanos a la línea del casino calcula la probabilidad final y
    el multiplicador mínimo que debería pagar Draftea para alcanzar EV_OBJETIVO_ESCALERA.

    lado="OVER": los pasos negativos bajan la línea (más seguro, paga menos).
    lado="UNDER": los pasos negativos suben la línea (más seguro, paga menos).

    p_justa_over es la probabilidad justa del casino de superar su línea. En cada
    umbral, la probabilidad de mercado se obtiene desplazando la distribución.

    peso_modelo: peso del modelo en la mezcla (None = P.PESO_MODELO, como siempre).
    con_equilibrio: agrega "mult_equilibrio" (1 / p_final: con menos que eso se pierde en promedio).
    """
    pasos = P.ESCALERA_PASOS if pasos is None else pasos
    paso = max(1, round(sigma / 4.0))
    es_over = lado == "OVER"

    base = float(linea)
    if base.is_integer():
        base = base + 0.5 if es_over else base - 0.5
    mu_mercado = media_implicita(p_justa_over, sigma, base, distribucion)

    filas = []
    for k in pasos:
        umbral = base + k * paso if es_over else base - k * paso
        if umbral <= 0:
            continue
        indice = 0 if es_over else 1
        p_mod = probabilidades(media, sigma, umbral, distribucion)[indice]
        p_mer = probabilidades(mu_mercado, sigma, umbral, distribucion)[indice]
        p_fin = combinar_con_mercado(p_mod, p_mer, P.PESO_MODELO if peso_modelo is None else peso_modelo)
        if p_fin <= 0:
            continue
        fila = {
            "umbral": umbral,
            "lado": lado,
            "p_modelo": p_mod,
            "p_mercado": p_mer,
            "p_final": p_fin,
            "mult_min": (1.0 + P.EV_OBJETIVO_ESCALERA) / p_fin,
        }
        if con_equilibrio:
            fila["mult_equilibrio"] = 1.0 / p_fin
        filas.append(fila)
    return filas


def evaluar_lados(modelo, precios, peso_modelo=None, edge_min=None):
    """
    Mercado de dos lados con precio en ambos.
    Quita el vig, mezcla modelo y mercado y devuelve la mejor jugada o None.
    peso_modelo / edge_min: None = P.PESO_MODELO y P.EDGE_MIN como siempre; con valores, el edge y el
    filtro salen de la probabilidad mezclada con ESE peso (p_final = mercado + k * (modelo - mercado)).
    """
    peso = P.PESO_MODELO if peso_modelo is None else peso_modelo
    minimo = P.EDGE_MIN if edge_min is None else edge_min
    lados = list(modelo)
    if len(lados) != 2 or any(lado not in precios for lado in lados):
        return None
    if any(not _cuota_valida(precios[lado]) for lado in lados):
        return None

    justa_vals = quitar_vig(precios[lados[0]], precios[lados[1]])
    justa = dict(zip(lados, justa_vals))

    candidatos = []
    for lado in lados:
        p_modelo = float(modelo[lado])
        if not math.isfinite(p_modelo) or not 0.0 <= p_modelo <= 1.0:
            continue
        p_fin = combinar_con_mercado(p_modelo, justa[lado], peso)
        edge = p_fin - justa[lado]
        ev = valor_esperado(p_fin, precios[lado])
        if edge >= minimo and p_fin >= P.PROB_MIN and ev > 0:
            candidatos.append({
                "direccion": lado,
                "precio": precios[lado],
                "prob_modelo": p_modelo,
                "prob_justa": justa[lado],
                "prob_final": p_fin,
                "edge": edge,
                "ev": ev,
                "kelly": kelly(p_fin, precios[lado], P.KELLY_FRACCION),
                "calidad": ev,
            })
    if not candidatos:
        return None
    return max(candidatos, key=lambda c: c["calidad"])


def evaluar_umbral(p_modelo, precio, p_mercado=None, peso_modelo=None, edge_min=None):
    """
    Umbral de un solo lado con multiplicador.
    Sin el lado contrario no se puede quitar el vig exacto: se usa una probabilidad
    ancla descontando MARGEN_DRAFTEA_ESTIMADO. No es una probabilidad calibrada.
    p_mercado: probabilidad de los casinos a ese umbral; si se da reemplaza al ancla.
    peso_modelo / edge_min: None = como siempre (P.PESO_MODELO, P.EDGE_MIN).
    """
    if not _cuota_valida(precio):
        return None
    if not math.isfinite(float(p_modelo)) or not 0.0 <= float(p_modelo) <= 1.0:
        return None

    implicita = 1.0 / float(precio)
    ancla = implicita * (1.0 - P.MARGEN_DRAFTEA_ESTIMADO) if p_mercado is None else float(p_mercado)
    p_fin = combinar_con_mercado(float(p_modelo), ancla, P.PESO_MODELO if peso_modelo is None else peso_modelo)
    edge = p_fin - implicita
    ev = valor_esperado(p_fin, precio)

    if edge >= (P.EDGE_MIN if edge_min is None else edge_min) and p_fin >= P.PROB_MIN and ev > 0:
        return {
            "direccion": "OVER",
            "precio": precio,
            "prob_modelo": p_modelo,
            "prob_justa": ancla,
            "prob_final": p_fin,
            "edge": edge,
            "ev": ev,
            "kelly": kelly(p_fin, precio, P.KELLY_FRACCION),
            "calidad": ev,
        }
    return None


def evaluar_linea(
    media, sigma, linea, distribucion, precio_over=None, precio_under=None, peso_modelo=None, edge_min=None,
    p_over_modelo=None
):
    """
    Evalúa ambos lados de una línea y devuelve la mejor jugada (dict) o None.

    Con precios en ambos lados usa evaluar_lados. Si se proporciona cualquier
    precio pero falta el otro o no es válido, no degrada silenciosamente a la
    ruta sin precio. Sin precios, solo entrega una señal probabilística:
    ev, edge, precio, Kelly y calidad quedan como None porque no hay precio.
    """
    p_o, p_u, _ = probabilidades(media, sigma, linea, distribucion)
    suma = p_o + p_u
    if suma <= 0:
        return None
    modelo = {"OVER": p_o / suma, "UNDER": p_u / suma}
    if p_over_modelo is not None:      # P(OVER) ya calculada (mezcla normal/paliza): reemplaza a la normal
        modelo = {"OVER": p_over_modelo, "UNDER": 1.0 - p_over_modelo}

    hay_precio = precio_over is not None or precio_under is not None
    if hay_precio:
        if not _cuota_valida(precio_over) or not _cuota_valida(precio_under):
            return None
        return evaluar_lados(
            modelo, {"OVER": precio_over, "UNDER": precio_under}, peso_modelo=peso_modelo, edge_min=edge_min
        )

    candidatos = []
    for lado in ("OVER", "UNDER"):
        p_fin = 0.5 + (modelo[lado] - 0.5) * P.CONFIANZA_SIN_MERCADO
        if p_fin >= P.PROB_MIN_DRAFTEA:
            candidatos.append({
                "direccion": lado,
                "precio": None,
                "prob_modelo": modelo[lado],
                "prob_justa": None,
                "prob_final": p_fin,
                "edge": None,
                "ev": None,
                "kelly": None,
                "calidad": None,
            })
    if not candidatos:
        return None
    # Sin precio no existe EV comparable: desempate por probabilidad final,
    # sin reutilizar "calidad" como una métrica distinta.
    return max(candidatos, key=lambda c: c["prob_final"])