"""
Defensa por posición: cuánto permite un rival a los jugadores de cada posición (G, F, C)
frente al promedio de la liga, MENOS lo que ya explica su defensa general.

Garantías para no estropear el modelo:
- Sin doble conteo: se compara el rendimiento permitido a la posición contra el rendimiento permitido
  a TODAS las posiciones. Si el rival es una gran defensa en general, eso ya entra por DEF_RATING;
  aquí solo queda lo "extra" (p. ej. defiende mejor a bases que a pívots).
- Encogido por muestra: con pocos minutos el ajuste casi desaparece (peso = min / (min + DPOS_C)).
- Con menos de DPOS_MIN_MINUTOS de muestra en esa posición no se ajusta nada.
- Tope de ±DPOS_TOPE (4% por defecto) y sensibilidad por mercado (DPOS_SENS).

Pura: recibe totales ya descargados (fetch_data.get_defensa_posicion).
Limitación: la NBA solo distingue G / F / C. Un escolta y un base cuentan como "G".
"""
import parametros as P

POSICIONES = ("G", "F", "C")


def posicion_primaria(texto):
    """'G-F' -> 'G', 'Center' / 'C-F' -> 'C', vacío o raro -> None."""
    if not texto:
        return None
    letra = str(texto).strip().upper()[:1]
    return letra if letra in POSICIONES else None


def _tasa(totales, cols):
    minutos = totales.get("MIN", 0.0)
    if minutos <= 0:
        return None
    return sum(totales.get(c, 0.0) for c in cols) / minutos


def _sumar(por_posicion):
    total = {}
    for datos in por_posicion.values():
        for k, v in datos.items():
            total[k] = total.get(k, 0.0) + v
    return total


def factor_posicion(datos, posicion, cols, mercado):
    """
    datos: {"rival": {pos: {col: total}}, "liga": {pos: {col: total}}} con MIN y las columnas de estadística.
    Devuelve (factor multiplicativo de la tasa por minuto, detalle | None). 1.0 si no aplica.
    """
    sens = P.DPOS_SENS.get(mercado, 0.0)
    if not datos or posicion not in POSICIONES or sens <= 0:
        return 1.0, None
    riv_pos, lig_pos = datos["rival"].get(posicion), datos["liga"].get(posicion)
    if not riv_pos or not lig_pos or riv_pos.get("MIN", 0.0) < P.DPOS_MIN_MINUTOS:
        return 1.0, None

    t_riv_pos, t_lig_pos = _tasa(riv_pos, cols), _tasa(lig_pos, cols)
    t_riv_all, t_lig_all = _tasa(_sumar(datos["rival"]), cols), _tasa(_sumar(datos["liga"]), cols)
    if not all(t and t > 0 for t in (t_riv_pos, t_lig_pos, t_riv_all, t_lig_all)):
        return 1.0, None

    extra = (t_riv_pos / t_lig_pos) / (t_riv_all / t_lig_all) - 1.0     # lo que supera a su defensa general
    peso = riv_pos["MIN"] / (riv_pos["MIN"] + P.DPOS_C)
    ajuste = max(-P.DPOS_TOPE, min(P.DPOS_TOPE, P.DPOS_K * peso * extra * sens))
    return 1.0 + ajuste, {"extra": round(extra, 4), "peso": round(peso, 3), "ajuste": round(ajuste, 4)}