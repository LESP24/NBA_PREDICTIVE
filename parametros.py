"""
Parámetros ajustables del motor.

IMPORTANTE: todos estos valores son PUNTOS DE PARTIDA razonables, no valores
calibrados. Ajústalos con tu propio registro de picks (python pick_log.py resumen)
antes de confiar en ellos con dinero real.
"""

# ---------------------------------------------------------------------------
# MERCADOS DE JUGADOR
#   col  = columna en el game log de nba_api
#   dist = distribución usada para convertir proyección en probabilidad
# ---------------------------------------------------------------------------
MERCADOS_PARTIDO = {
    "game_ml": "Moneyline",
    "game_spread": "Spread",
    "game_total": "Total",
}

MERCADOS = {
    "player_points":   {"cols": ["PTS"],  "nombre": "Puntos",      "dist": "normal"},
    "player_rebounds": {"cols": ["REB"],  "nombre": "Rebotes",     "dist": "conteo"},
    "player_assists":  {"cols": ["AST"],  "nombre": "Asistencias", "dist": "conteo"},
    "player_threes":   {"cols": ["FG3M"], "nombre": "Triples",     "dist": "conteo"},
    "player_steals":   {"cols": ["STL"],  "nombre": "Robos",       "dist": "conteo"},
    "player_blocks":   {"cols": ["BLK"],  "nombre": "Bloqueos",    "dist": "conteo"},
    # Combinados (los ofrece Draftea). No se piden a The Odds API para no gastar créditos extra.
    "player_points_rebounds_assists": {"cols": ["PTS", "REB", "AST"], "nombre": "Pts+Reb+Ast", "dist": "normal"},
    "player_points_assists":          {"cols": ["PTS", "AST"],        "nombre": "Pts+Ast",     "dist": "normal"},
    "player_points_rebounds":         {"cols": ["PTS", "REB"],        "nombre": "Pts+Reb",     "dist": "normal"},
    "player_rebounds_assists":        {"cols": ["REB", "AST"],        "nombre": "Reb+Ast",     "dist": "normal"},
}

# Solo estos se piden a The Odds API (cada mercado cuesta créditos)
MERCADOS_ODDS = ["player_points", "player_rebounds", "player_assists",
                 "player_threes", "player_steals", "player_blocks"]
MERCADOS_SOLO_OVER = ("Robos", "Bloqueos")
MERCADOS_ACTIVOS = list(MERCADOS)

# ---------------------------------------------------------------------------
# DECISIÓN (edge vs mercado)
# ---------------------------------------------------------------------------
# Cuota decimal mínima para que una apuesta sea elegible. No implica valor positivo.
CUOTA_MINIMA = 1.30

# Cuánto confiar en el modelo frente a la probabilidad "justa" del mercado
# (0 = solo mercado, 1 = solo modelo). 0.5 evita sobreconfiar en un modelo simple.
PESO_MODELO = 0.50
EDGE_MIN = 0.03            # ventaja mínima (prob. final - prob. justa del mercado)
PROB_MIN = 0.54            # probabilidad final mínima en jugadas con precio
KELLY_FRACCION = 0.25      # fracción de Kelly sugerida (informativa)

# Líneas SIN precio (Draftea / pick'em): no hay mercado contra quién comparar,
# así que se encoge la probabilidad hacia 50% y se exige un umbral más alto.
# Ajusta PROB_MIN_DRAFTEA a tu tabla de pagos: prob. de equilibrio por pierna
# = multiplicador ** (-1 / piernas).
CONFIANZA_SIN_MERCADO = 0.75
PROB_MIN_DRAFTEA = 0.56

# Draftea publica un multiplicador por umbral ("23.5+ paga 1.89x") pero solo del lado "mayor o igual",
# así que no se puede quitar el vig con el lado contrario. Se asume un margen de la casa aproximado.
MARGEN_DRAFTEA_ESTIMADO = 0.05

# Tabla "Draftea debería pagar al menos": valor esperado mínimo que se le exige al multiplicador.
# ESCALERA_PASOS son los umbrales a mostrar medidos en "pasos" desde la línea del casino; los negativos van
# hacia el lado SEGURO (OVER: líneas más bajas; UNDER: líneas más altas). El paso escala con la dispersión
# del mercado (≈ sigma/4, mínimo 1): ~2 puntos en puntos, 1 en rebotes o asistencias.
EV_OBJETIVO_ESCALERA = 0.05
ESCALERA_PASOS = (-4, -3, -2, -1, 0, 1)

# Mercados de partido: desviación típica del margen y del total alrededor de la proyección.
# Valores aproximados de la NBA; mi proyección por ratings es más incierta que el mercado,
# por eso las jugadas de partido también se mezclan con la probabilidad justa (PESO_MODELO).
SIGMA_MARGEN = 12.5
SIGMA_TOTAL = 18.0

# El uso/volumen liberado por lesionados se aplica a las líneas de Draftea,
# pero NO a las de casino: los casinos ya incorporan lesiones conocidas, y
# sumarlo ahí sería contarlo dos veces.
APLICAR_USO_A_CASINO = False

# ---------------------------------------------------------------------------
# PARLAYS
# ---------------------------------------------------------------------------
MAX_PIERNAS_PARLAY = 3
MAX_PIERNAS_POR_EQUIPO = 2
MAX_PICKS_MOSTRADOS = 12

# ---------------------------------------------------------------------------
# PROYECCIÓN DE JUGADOR
# ---------------------------------------------------------------------------
VENTANA_PARTIDOS = 40          # partidos máximos usados para forma/tasas
MIN_PARTIDOS = 5               # mínimo para proyectar
MEDIA_VIDA_FORMA = 10          # partidos: el peso de un juego se reduce a la mitad cada N
MEDIA_VIDA_MINUTOS = 5
REGRESO_JUEGOS_FUERA = 3        # partidos del equipo sin jugar desde los cuales se avisa de regreso de lesión
MINUTOS_MAX = 42.0
HOT_STREAK_UMBRAL = 0.15       # últimos 5 vs promedio de la ventana (solo informativo)

FACTOR_LOCALIA = 0.01          # +1% local / -1% visitante en la tasa por minuto
FACTOR_B2B_MINUTOS = 0.97      # back-to-back
FACTOR_B2B_RATE = 0.99

BLOWOUT_UMBRAL = 8.0           # puntos de spread a partir de los que se penalizan minutos
BLOWOUT_PENAL_POR_PUNTO = 0.015
BLOWOUT_MIN_FACTOR = 0.88      # penalización máxima 12%
BLOWOUT_MIN_TITULAR = 28.0     # solo aplica a quien juega >= 28 min

FALTAS_POR_36_FLAG = 4.0       # minutes_restriction_flag
FACTOR_MINUTOS_FALTAS = 0.95

H2H_MIN_PARTIDOS = 2
H2H_K = 6                      # encogimiento: peso = n / (n + K)
H2H_TOPE = 0.08                # el ajuste H2H nunca pasa de ±8%

# Cuánto afecta la defensa rival a cada mercado (1 = proporcional a DEF_RATING)
DEF_SENSIBILIDAD = {
    "player_points": 1.0, "player_threes": 1.0, "player_assists": 0.5,
    "player_points_rebounds_assists": 0.7, "player_points_assists": 0.8,
    "player_points_rebounds": 0.7, "player_rebounds_assists": 0.3,
}

SIGMA_PISO_REL = 0.28          # desviación mínima de puntos = 28% de la media
SOBREDISPERSION_MIN = 1.05     # varianza mínima de conteos = 1.05 × media

# Redistribución de volumen por lesiones
PUNTOS_POR_TIRO = 1.1
FGA_EQUIPO = 88.0           # tiros de campo por partido de un equipo (referencia para repartir)
ABSORCION_VOLUMEN = 0.6     # fracción de los tiros liberados que absorben los jugadores con línea
                            # (el resto va a la banca, a pérdidas y a tiros menos eficientes)
EXTRA_PUNTOS_MAX = 5.0      # tope de puntos extra por jugador por volumen liberado

# ---------------------------------------------------------------------------
# TIPO DE JUEGO (regular / play-in / playoffs)
# ---------------------------------------------------------------------------
# Interruptor: apagado hasta que el backtest/registro muestre que mejora algo.
# Afecta a minutos, ritmo y blowout según el tipo de juego.
USAR_CONTEXTO_TIPO_JUEGO = False

# Fuerza el tipo si no se detecta solo: "regular", "play-in" o "playoffs".
# También se puede con la variable de entorno TIPO_JUEGO (tiene prioridad).
TIPO_JUEGO_FORZADO = None

# Valores PLACEHOLDER: calibrar con logs de playoffs de varias temporadas
# (ver fetch_data.razon_minutos_playoffs).
CONTEXTO_TIPO = {
    "regular": {},
    "play-in": {
        "min_mult_titular": 1.04, "min_mult_banca": 0.90, "minutos_max": 43.0,
        "ritmo_mult": 0.985, "blowout_mult": 0.7,
        "etiqueta": "Play-in: rotación más corta",
    },
    "playoffs": {
        "min_mult_titular": 1.07, "min_mult_banca": 0.80, "minutos_max": 44.0,
        "ritmo_mult": 0.97, "blowout_mult": 0.5,
        "etiqueta": "Playoffs: rotación corta, ritmo menor",
    },
}
UMBRAL_TITULAR_MIN = 28.0   # minutos base a partir de los que se considera titular/estrella
UMBRAL_BANCA_MIN = 18.0     # por debajo de esto se considera banca

# ---------------------------------------------------------------------------
# LESIONES DE EQUIPO (afectan marcador, total, spread y la defensa del rival)
# ---------------------------------------------------------------------------
# Interruptor: apagado hasta validar con el registro.
USAR_LESIONES_EQUIPO = False

# Si True, el impacto se mide con on/off de la NBA (fetch_data.get_onoff_equipo) en vez del proxy
# de Game Score. Requiere USAR_LESIONES_EQUIPO. Si on/off no está disponible se usa el proxy.
USAR_ONOFF = False
ONOFF_C = 500.0             # encogimiento: peso = minutos_on / (minutos_on + C)
ONOFF_PESO = 0.5            # el on/off es ruidoso: solo se usa esta fracción

# Proxy con Game Score por minuto (se usa si no hay on/off)
GMSC_REEMPLAZO_POR_MIN = 0.20   # nivel de reemplazo
PESO_LESION = 0.25              # encogimiento: puntos de margen por punto de Game Score perdido
LESION_TOPE_JUGADOR = 5.0       # tope de puntos de margen por jugador
LESION_TOPE_EQUIPO = 8.0        # tope por equipo
LESION_FRAC_OFENSIVA = 0.6      # parte de la pérdida que baja los puntos propios (el resto sube los del rival)
LESION_DIAS_MAX = 14            # si su último juego fue hace más, la ausencia ya está en los ratings
PTS_EQUIPO_REF = 114.0          # puntos por partido de referencia (para convertir pérdida en def_factor)

# ---------------------------------------------------------------------------
# DESCANSO, VIAJE Y ALTITUD DEL EQUIPO (afecta marcador, total y spread; no a los jugadores)
# ---------------------------------------------------------------------------
# Interruptor: apagado hasta validar con el registro. Valores de partida de la literatura general.
USAR_DESCANSO_VIAJE = False
B2B_EQUIPO_PUNTOS = 1.5         # puntos de margen que pierde un equipo en back-to-back
TRES_EN_CUATRO_PUNTOS = 0.7     # extra si es su 3.er partido en 4 noches
VENTAJA_DESCANSO_PUNTOS = 0.5   # si el rival tiene >= VENTAJA_DESCANSO_DIAS días más de descanso
VENTAJA_DESCANSO_DIAS = 2
VIAJE_MIN_KM = 800              # por debajo de esta distancia desde el partido anterior no se penaliza
VIAJE_PUNTOS_POR_1000KM = 0.25
VIAJE_TOPE = 1.0
ALTITUD_MIN_M = 1000            # Denver (1609 m) y Utah (1288 m)
ALTITUD_PUNTOS_POR_KM = 0.6     # solo al visitante que no juega habitualmente en altura
DESCANSO_TOPE_EQUIPO = 2.5      # tope total por equipo

# ---------------------------------------------------------------------------
# DEFENSA POR POSICIÓN (G / F / C), sin doble conteo con DEF_RATING
# ---------------------------------------------------------------------------
# Interruptor: apagado hasta validar. Cuesta unas 9 llamadas a la NBA por partido la primera vez (luego caché).
USAR_DEFENSA_POSICION = False
DPOS_C = 1500.0                 # encogimiento: peso = minutos_en_esa_posicion / (minutos + C)
DPOS_K = 0.5                    # fracción de la diferencia que se aplica
DPOS_TOPE = 0.04                # el ajuste nunca pasa de ±4%
DPOS_MIN_MINUTOS = 300.0        # menos muestra que esto en esa posición: sin ajuste
DPOS_SENS = {                   # cuánto afecta a cada mercado (0 = nada)
    "player_points": 1.0, "player_threes": 1.0, "player_assists": 0.8, "player_rebounds": 0.6,
    "player_steals": 0.0, "player_blocks": 0.0,
    "player_points_rebounds_assists": 0.8, "player_points_assists": 0.9,
    "player_points_rebounds": 0.8, "player_rebounds_assists": 0.7,
}

# ---------------------------------------------------------------------------
# DATOS
# ---------------------------------------------------------------------------
TTL_GAMELOG_HORAS = 6
TTL_DVP_HORAS = 24
TTL_CALENDARIO_HORAS = 6
TTL_GAMELOG_ANTERIOR_HORAS = 24 * 30
TTL_ONOFF_HORAS = 24
MIN_PARTIDOS_EQUIPO = 8        # si el equipo jugó menos, se usa la temporada anterior

# ---------------------------------------------------------------------------
# REDISTRIBUCIÓN DE MINUTOS POR BAJAS (supuestos sin calibrar)
# ---------------------------------------------------------------------------
AJUSTAR_MINUTOS_POR_BAJAS = False          # bandera global para activar el ajuste
FRACCION_MINUTOS_REPARTIDOS = 0.8         # fracción de minutos extra a repartir
MINUTOS_TOPE_JUGADOR = 37.0               # tope máximo de minutos proyectados por jugador
# son supuestos sin calibrar, ajustar con datos de la temporada
