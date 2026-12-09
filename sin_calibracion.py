"""Fija USAR_CALIBRACION, FILTRAR_POR_ESTRES, ESCALERA_ALINEADA y los interruptores en modo sombra / perfil en False para las pruebas que miden el motor base.

Desde que esos interruptores vienen encendidos en parametros.py, las pruebas escritas para el motor sin
calibracion los apagan aqui. Las pruebas de la calibracion (test_calibracion_fase4) fijan los suyos.
Uso: como decorador de clase (cubre los metodos test_*) o como `with sin_calibracion():` (setUpClass).
"""
import sys
import os
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import parametros as P  # noqa: E402


# Interruptores de las mejoras de los bloques 1-5: las pruebas escritas antes de ellas miden el motor tal como era
# (sus datos de ejemplo tienen edges de 20pp o más, varias apuestas por jugador, etc.). Las mejoras tienen sus propias pruebas.
MEJORAS_APAGADAS = dict(FILTRO_EDGE_EXCESIVO=False, ESTRES_BIDIRECCIONAL=False, UNA_APUESTA_POR_JUGADOR=False,
                        UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO=False, AJUSTE_MIN_ESCENARIO=False,
                        BLOWOUT_PONDERADO=False, GUARDAR_ETIQUETAS_RIVAL=False, SOMBRA_EXTRAS_UNDER=False,
                        ESTRES_UNDER_CON_EXTRAS=False, RADAR_CONTEXTO=False)


def sin_mejoras():
    return mock.patch.multiple(P, **MEJORAS_APAGADAS)


def sin_red():
    """Apaga lo que descargaría datos extra de la NBA (perfil de equipos y defensa por posición en sombra).
    Para las pruebas del motor que sí quieren la calibración encendida: ninguna prueba debe salir a internet."""
    return mock.patch.multiple(P, PERFIL_EQUIPOS_EN_PANTALLA=False, DVP_SOMBRA=False)


def sin_calibracion():
    return mock.patch.multiple(P, USAR_CALIBRACION=False, FILTRAR_POR_ESTRES=False, ESCALERA_ALINEADA=False,
                               EFECTO_BAJAS_SOMBRA=False, PERFIL_EQUIPOS_EN_PANTALLA=False,
                               FACTORES_SOMBRA=False, DVP_SOMBRA=False, JUGADAS_SEGURAS=False,
                               REGISTRAR_PARTIDOS=False, MARCADOR_CON_BAJAS=False,
                               EDGE_SOBRE_P_FINAL=False, DRAFTEA_VS_MERCADO=False, USAR_K_CALIBRADO=False,
                               **MEJORAS_APAGADAS)