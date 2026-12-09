"""Validación semanal de las oportunidades por contexto de jugador.

    python validar_oportunidades.py             # con lo acumulado
    python validar_oportunidades.py --rellenar  # primero rellena real y min_real de días anteriores con nba_api

Mide (a) aciertos por tipo de prop y lado, (b) error de minutos (min_real - min_proy) y (c) la pendiente del ajuste de usage y
del de rival. NO cambia ningún peso, y con menos de OPORT_MIN_FILAS_VALIDAR filas por tipo de prop dice que no se cambie ninguno.
"""
import argparse

import oportunidades_contexto as O


def main(argv=None):
    ap = argparse.ArgumentParser(description="Validación de oportunidades por contexto.")
    ap.add_argument("--rellenar", action="store_true", help="rellenar resultados pendientes antes de validar")
    args = ap.parse_args(argv)
    if args.rellenar:
        print(f"Rellenadas {O.rellenar_resultados()} filas.")
    print(O.texto_validacion(O.validar()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
