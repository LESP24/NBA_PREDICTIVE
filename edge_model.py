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


phi = _phi   # público: lo usa el motor para mercados de partido


def quitar_vig(precio_over, precio_under):
    """Cuotas decimales Over/Under -> probabilidades justas (suman 1)."""
    io, iu = 1.0 / precio_over, 1.0 / precio_under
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
        total = sum(math.exp(-media + i * math.log(media) - math.lgamma(i + 1)) for i in range(k + 1))
        return min(1.0, total)

    r = media * media / (varianza - media)
    p = r / (r + media)
    total = 0.0
    for i in range(k + 1):
        logpmf = (math.lgamma(i + r) - math.lgamma(r) - math.lgamma(i + 1)
                  + r * math.log(p) + i * math.log(1.0 - p))
        total += math.exp(logpmf)
    return min(1.0, total)


def probabilidades(media, sigma, linea, distribucion):
    """
    Devuelve (p_over, p_under, p_push) para una línea.
      Over  gana si X >  linea  (X entero)
      Under gana si X <  linea
    Con líneas .5 no hay push.
    """
    k_over = math.floor(linea) + 1      # mínimo entero que gana el over
    k_under = math.ceil(linea) - 1      # máximo entero que gana el under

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
    """EV por unidad apostada."""
    return prob * precio_decimal - 1.0


def kelly(prob, precio_decimal, fraccion):
    b = precio_decimal - 1.0
    if b <= 0:
        return 0.0
    f = (prob * b - (1.0 - prob)) / b
    return max(0.0, f) * fraccion


def prob_equilibrio(multiplicador, piernas):
    """Probabilidad mínima por pierna para no perder en un pick'em con pago fijo."""
    return multiplicador ** (-1.0 / piernas)


def media_implicita(p_over, sigma, linea, distribucion):
    """Media (con la misma sigma) para la que P(X > linea) = p_over. Bisección: P crece con la media."""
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


def escalera_multiplicadores(media, sigma, linea, distribucion, p_justa_over, lado="OVER", pasos=None):
    """
    Para umbrales cercanos a la línea del casino calcula la probabilidad final y el multiplicador MÍNIMO
    que debería pagar Draftea para que el valor esperado sea al menos EV_OBJETIVO_ESCALERA.

      lado="OVER":  umbrales "X+" (mayor o igual); los pasos negativos BAJAN la línea (más seguro, paga menos).
      lado="UNDER": umbrales "menos de X"; los pasos negativos SUBEN la línea (más seguro, paga menos).

    p_justa_over es la probabilidad justa del casino de que se pase su línea. La probabilidad del mercado
    en cada umbral sale de desplazar la distribución hasta que coincida con ella, y se mezcla con la del
    modelo (PESO_MODELO). Lejos de la línea del casino (más de ~1 sigma) las colas son menos fiables.
    """
    pasos = P.ESCALERA_PASOS if pasos is None else pasos
    paso = max(1, round(sigma / 4.0))
    es_over = lado == "OVER"

    base = float(linea)
    if base.is_integer():                       # "over L" entero == "over L+0.5"; "under L" == "under L-0.5"
        base = base + 0.5 if es_over else base - 0.5
    mu_mercado = media_implicita(p_justa_over, sigma, base, distribucion)

    filas = []
    for k in pasos:
        umbral = base + k * paso if es_over else base - k * paso
        if umbral <= 0:
            continue
        indice = 0 if es_over else 1             # P(over) o P(under) en ese umbral
        p_mod = probabilidades(media, sigma, umbral, distribucion)[indice]
        p_mer = probabilidades(mu_mercado, sigma, umbral, distribucion)[indice]
        p_fin = combinar_con_mercado(p_mod, p_mer, P.PESO_MODELO)
        if p_fin <= 0:
            continue
        filas.append({"umbral": umbral, "lado": lado, "p_modelo": p_mod, "p_mercado": p_mer,
                      "p_final": p_fin, "mult_min": (1.0 + P.EV_OBJETIVO_ESCALERA) / p_fin})
    return filas


def evaluar_lados(modelo, precios):
    """
    Mercado de DOS lados con precio en ambos (casino, o Draftea: ganador / spread / total).
    modelo: {lado: prob_del_modelo} (suman 1)   precios: {lado: cuota_decimal}
    Quita el vig con los dos precios, mezcla modelo y mercado, y devuelve la mejor jugada o None.
    """
    lados = list(modelo)
    justa = dict(zip(lados, quitar_vig(precios[lados[0]], precios[lados[1]])))

    candidatos = []
    for lado in lados:
        p_fin = combinar_con_mercado(modelo[lado], justa[lado], P.PESO_MODELO)
        edge = p_fin - justa[lado]
        ev = valor_esperado(p_fin, precios[lado])
        if edge >= P.EDGE_MIN and p_fin >= P.PROB_MIN and ev > 0:
            candidatos.append({
                "direccion": lado,
                "precio": precios[lado],
                "prob_modelo": modelo[lado],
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


def evaluar_umbral(p_modelo, precio):
    """
    Umbral de UN solo lado con multiplicador ("23.5+ paga 1.89x", gana si es mayor o igual).
    Sin el lado contrario no se puede quitar el vig exacto: se usa como ancla la probabilidad
    implícita descontando un margen estimado (MARGEN_DRAFTEA_ESTIMADO) y la ventaja se mide
    contra el punto de equilibrio real (1 / multiplicador), que ya incluye el margen de la casa.
    """
    if not precio or precio <= 1.0:
        return None

    implicita = 1.0 / precio
    ancla = implicita * (1.0 - P.MARGEN_DRAFTEA_ESTIMADO)
    p_fin = combinar_con_mercado(p_modelo, ancla, P.PESO_MODELO)
    edge = p_fin - implicita
    ev = valor_esperado(p_fin, precio)

    if edge >= P.EDGE_MIN and p_fin >= P.PROB_MIN and ev > 0:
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


def evaluar_linea(media, sigma, linea, distribucion, precio_over=None, precio_under=None):
    """
    Evalúa ambos lados de una línea y devuelve la mejor jugada (dict) o None.

    - Con precios en los dos lados (casino): evaluar_lados.
    - Sin precios: encoge la probabilidad hacia 50% y exige PROB_MIN_DRAFTEA.
    """
    p_o, p_u, _ = probabilidades(media, sigma, linea, distribucion)
    suma = p_o + p_u
    if suma <= 0:
        return None
    modelo = {"OVER": p_o / suma, "UNDER": p_u / suma}   # condicionado a que no haya push

    if precio_over and precio_under and precio_over > 1.0 and precio_under > 1.0:
        return evaluar_lados(modelo, {"OVER": precio_over, "UNDER": precio_under})

    candidatos = []
    for lado in ("OVER", "UNDER"):
        p_fin = 0.5 + (modelo[lado] - 0.5) * P.CONFIANZA_SIN_MERCADO
        if p_fin >= P.PROB_MIN_DRAFTEA:
            candidatos.append({
                "direccion": lado, "precio": None, "prob_modelo": modelo[lado],
                "prob_justa": None, "prob_final": p_fin, "edge": None, "ev": None,
                "kelly": None, "calidad": p_fin - 0.5,
            })
    if not candidatos:
        return None
    return max(candidatos, key=lambda c: c["calidad"])
