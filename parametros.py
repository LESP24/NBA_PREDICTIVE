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
# True: la escalera usa la misma probabilidad calibrada que el filtro (calibracion.PESO_MODELO, casi todo mercado)
# y muestra dos multiplicadores por umbral: el de equilibrio (EV 0%) y el que deja EV_OBJETIVO_ESCALERA.
# False: escalera como antes (mezcla 50/50 con PESO_MODELO y solo el multiplicador con EV +5%).
ESCALERA_ALINEADA = True

# ---------------------------------------------------------------------------
# EFECTO DE LAS BAJAS POR JUGADOR (efecto_bajas.py) - MODO SOMBRA
# Compara el rendimiento por minuto de cada jugador con y sin el compañero ausente (OUT) y guarda en `lineas`
# cuántas unidades del mercado sumaría (bajas_extra) y con cuántos partidos "sin" se calculó (bajas_n_sin).
# NO cambia proyecciones ni picks: primero se mide contra el resultado real. False: no se calcula ni se guarda.
# ---------------------------------------------------------------------------
EFECTO_BAJAS_SOMBRA = True
BAJAS_MERCADOS = ("player_rebounds", "player_assists", "player_points")
BAJAS_MIN_JUEGA = 10.0          # minutos del compañero para contarlo como "jugó" (con él)
BAJAS_MIN_CON = 5               # partidos mínimos CON el compañero (la base de comparación)
BAJAS_MIN_SIN = 3               # partidos mínimos SIN el compañero
BAJAS_ENCOGIMIENTO = 8          # efecto x n_sin / (n_sin + 8): con 4 partidos sin queda en un tercio
BAJAS_EFECTO_MAX_REL = 0.30     # tope del total: +-30% de la media proyectada

# ---------------------------------------------------------------------------
# PERFIL POR EQUIPO EN PANTALLA Y FACTORES EN MODO SOMBRA
# PERFIL_EQUIPOS_EN_PANTALLA: bloque "PERFIL DE EQUIPOS" con puestos 1-30 (usa las tablas que el motor ya
#   descarga, sin llamadas extra) y, si hay datos de defensa por posición, lo que cada rival permite a G/F/C.
# PERFIL_RANK_MARCA: los puestos 1..N y (30-N+1)..30 se marcan como fortaleza o debilidad.
# FACTORES_SOMBRA: guarda en `lineas` f_def, f_pace y f_pos (multiplicadores de la tasa por minuto) para medir
#   después contra el residual. f_def y f_pace ya se aplican; f_pos solo se aplica con USAR_DEFENSA_POSICION.
# DVP_SOMBRA: descarga la defensa por posición del rival aunque USAR_DEFENSA_POSICION esté apagado, para poder
#   guardar f_pos y mostrar G/F/C (la primera vez son ~9 llamadas a la NBA por rival; luego caché de 24 h).
# Con los tres en False el motor queda idéntico al de antes.
# ---------------------------------------------------------------------------
PERFIL_EQUIPOS_EN_PANTALLA = True
PERFIL_RANK_MARCA = 8
FACTORES_SOMBRA = True
DVP_SOMBRA = True

# ---------------------------------------------------------------------------
# JUGADAS CON COLCHÓN (bloque en pantalla; la clave interna sigue siendo "seguras")
# Sobre la línea REAL del casino (cuota normal, no un umbral regalado que paga 1.05x): la proyección supera la
# línea por al menos COLCHON_SIGMAS_MIN desviaciones y COLCHON_REL_MIN de la línea (ej. línea 6, proyección 8+),
# el modelo da >= SEGURA_PROB_MODELO_MIN y la cuota paga >= SEGURA_CUOTA_MIN. Se ordenan por colchón.
# Se omiten jugadores con pocos minutos proyectados y con aviso de regreso de lesión.
JUGADAS_SEGURAS = True
COLCHON_SIGMAS_MIN = 0.6
COLCHON_REL_MIN = 0.15
SEGURA_PROB_MODELO_MIN = 0.65
SEGURA_CUOTA_MIN = 1.60
SEGURA_MIN_MINUTOS = 18.0
SEGURAS_MAX_MOSTRAR = 10

# ---------------------------------------------------------------------------
# MARCADOR POR PARTIDO EN EL REGISTRO (tabla `partidos` de picks.db)
# Guarda el marcador, margen y total proyectados con el spread y total de Vegas; `pick_log.py resultados`
# agrega el marcador final y `evaluar_partidos.py` mide si el modelo le gana a Vegas. Solo registra: no cambia
# nada de lo que se muestra ni de los picks.
# ---------------------------------------------------------------------------
REGISTRAR_PARTIDOS = True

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
# CORRECCIONES DEL DIAGNÓSTICO DENTRO DEL MOTOR (calibracion.py)
# ---------------------------------------------------------------------------
# True: minutos extra según compañeros fuera (solo en los mercados de calibracion.MINUTOS_EXTRA_MERCADOS),
# recorte por blowout a la mitad, sigma x calibracion.ESCALA_SIGMA y tope de minutos que no recorta a
# quien ya proyecta más. Con True, AJUSTAR_MINUTOS_POR_BAJAS se ignora (se contaría dos veces).
# False: el motor se comporta exactamente como antes.
USAR_CALIBRACION = True

# ---------------------------------------------------------------------------
# FILTRO POR PRUEBA DE ESTRÉS (calibracion.py)
# ---------------------------------------------------------------------------
# True: solo son jugadas oficiales las que aprueba calibracion.evaluar_linea (no puntos OVER, el mercado
# da >= 50% a ese lado, probabilidad bajo estrés >= 55%, edge <= 8pp). Se ordenan por p_estres y el resto
# se muestra como descartadas con su motivo. Una jugada sin probabilidad justa del mercado (Draftea sin
# cuota) no se puede validar y se descarta. False: el motor se comporta como antes.
FILTRAR_POR_ESTRES = True   # interruptor: pásalo a True para que el filtro sea oficial
MAX_DESCARTADAS_MOSTRADAS = 15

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

# AJUSTE DEL MARCADOR POR BAJAS (solo marcador, total y spread; NO toca los props). Ver bajas_marcador.py.
# Se muestra y se guarda la proyección SIN ajuste y CON ajuste para validarlas con evaluar_partidos.py.
# Los valores son puntos de partida SIN calibrar (no se ajustaron con líneas de Vegas): se miden con picks.db.
# Si USAR_LESIONES_EQUIPO está encendido este ajuste no se aplica (sería contar dos veces lo mismo).
MARCADOR_CON_BAJAS = True
BAJAS_MARC_PESO_ESTATUS = {"OUT": 1.0, "QUESTIONABLE": 0.5}   # cuánto cuenta cada estatus
BAJAS_MARC_JUEGOS = 15          # últimos partidos jugados para medir su producción
BAJAS_MARC_MIN_JUEGOS = 3       # con menos partidos jugados no se estima
BAJAS_MARC_PESO_AST = 0.0       # puntos creados por asistencia sumados a su producción (0 = solo sus puntos)
BAJAS_MARC_REEMPLAZO = 0.75     # parte de su producción que recuperan los compañeros (se pierde 1 - esto)
BAJAS_MARC_TOPE_JUGADOR = 7.0   # tope de puntos que pierde el equipo por un solo jugador
BAJAS_MARC_TOPE_EQUIPO = 10.0   # tope de la caída total de un equipo cuando faltan varios
BAJAS_MARC_DIAS_MAX = 14        # si su último juego fue hace más días, la ausencia ya está en los ratings
BAJAS_MARC_MIN_ROTACION = 20.0  # minutos por partido para contar como defensor clave / pívot
BAJAS_MARC_DEF_STOCKS_MIN = 2.0 # robos + bloqueos por partido para contar como defensor clave
BAJAS_MARC_BONO_RIVAL = 1.0     # puntos que suma el rival por cada defensor clave o pívot ausente
BAJAS_MARC_TOPE_BONO_RIVAL = 2.0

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

# ---------------------------------------------------------------------------
# PROBABILIDAD ENCOGIDA (k) Y COMPARACIÓN CON DRAFTEA
# ---------------------------------------------------------------------------
# p_final = p_mercado + k * (p_modelo - p_mercado). k sale de `python calibrar_k.py --guardar` (minimiza el
# Brier en las líneas de picks.db, un k por mercado con al menos MIN_LINEAS_K líneas, si no uno global) y se
# guarda en K_ARCHIVO. Si el archivo no existe o la muestra no alcanza, se usan los pesos manuales de
# calibracion.py y la salida lo avisa.
USAR_K_CALIBRADO = True
K_ARCHIVO = "calibracion_k.json"
MIN_LINEAS_K = 100
# Las jugadas del motor se filtran con el edge sobre p_final (la probabilidad encogida), no con el edge crudo
# del 50/50. EDGE_MIN_FINAL arranca igual que EDGE_MIN; con k chico casi ninguna jugada del modelo lo alcanza
# y eso es lo correcto: significa que el modelo no le gana al mercado en ese mercado.
EDGE_SOBRE_P_FINAL = True
EDGE_MIN_FINAL = EDGE_MIN
# Bloque "Draftea paga más que el mercado": umbrales de Draftea cuyo pago supera el pago justo calculado con la
# probabilidad de los casinos (sin modelo). Solo con pago mínimo, para no listar jugadas de 1.05x.
DRAFTEA_VS_MERCADO = True
DRAFTEA_VALOR_MIN_EV = 0.0           # EV mínimo con la probabilidad de los casinos
DRAFTEA_VALOR_PAGO_MIN = 1.60        # mismo pago mínimo que las jugadas con colchón (SEGURA_CUOTA_MIN)
DRAFTEA_VALOR_MAX_MOSTRAR = 10

# ===========================================================================
# BLOQUE 1 - DEJAR DE PERDER DONDE YA ESTÁ DEMOSTRADO (cada filtro con su interruptor)
# Estos filtros viven dentro de calibracion.evaluar_linea, así que actúan cuando FILTRAR_POR_ESTRES = True.
# ===========================================================================
# 1. Edge excesivo. Edge CRUDO = prob_modelo - prob_justa del lado jugado (la probabilidad cruda del modelo contra
#    la del casino; NO la p_calibrada ni la mezclada con k). Los picks viejos se guardaron con peso 0.5 del modelo,
#    así que "edge de la columna >= 10pp" equivale a "edge crudo >= 20pp": 149 picks, 44.3% de acierto, ROI -17.4%
#    (picks.db al 30/11/2026). Con 10pp crudos se descartaría el 76% del historial (52.2%, ROI -8.1%) sin discriminar.
FILTRO_EDGE_EXCESIVO = True
EDGE_CRUDO_MAX_PP = 20.0
# 2. Puntos OVER (player_points, lado OVER): 39.1% de acierto, ROI -27.0%, 138 picks. False: ya no se descartan.
DESCARTAR_PUNTOS_OVER = True
# Restar el sesgo por mercado y lado NO está activo: primero se miran los números (ver reporte_calibracion.py).
RESTAR_SESGO_MERCADO_LADO = False
# 3. calibracion_k.json se regenera solo (main_engine lo revisa al arrancar) cuando hay K_PICKS_NUEVOS_PARA_REGENERAR
#    picks resueltos nuevos desde la última vez. Protecciones: un k propio por mercado solo con K_MIN_LINEAS_MERCADO
#    líneas con resultado (si no llega, k global), k siempre entre K_MINIMO y K_MAXIMO.
K_AUTO_REGENERAR = True
K_PICKS_NUEVOS_PARA_REGENERAR = 100
K_MIN_LINEAS_MERCADO = 300      # robos salió k=0.7 con ~165 líneas y 23 picks: con menos de 300 se usa el k global
K_MINIMO = 0.0
K_MAXIMO = 1.0
# 4. Una sola apuesta por jugador; y una sola por equipo + dirección + mercado (props del mismo equipo en la misma
#    dirección cuentan como una apuesta). Las demás quedan visibles como "alternativas" y se guardan con su resultado.
UNA_APUESTA_POR_JUGADOR = True
UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO = True

# ===========================================================================
# BLOQUE 2 - MINUTOS (todo PROVISIONAL: muestras chicas, se mide con picks.db antes de confiar)
# ===========================================================================
# 5. Corrección de minutos por escenario. Residual medio (minutos reales - proyectados) en jugador-partido, cruzado
#    con el spread de Vegas de la tabla partidos (picks.db al 30/11/2026): partido parejo (|spread| < 8) +1.00 min
#    (n=130); titulares (>= 28 min) con |spread| >= 8 -1.45 min (n=34). Se aplica solo la fracción
#    MIN_ESCENARIO_ENCOGIMIENTO de lo observado, porque la muestra es pequeña.
AJUSTE_MIN_ESCENARIO = True
MIN_ESCENARIO_SPREAD_ALTO = 8.0                 # |spread| de Vegas desde el que el partido deja de ser parejo
MIN_PAREJO_OBSERVADO = 1.00                     # PROVISIONAL (n=130 jugador-partido)
MIN_SPREAD_ALTO_TITULAR_OBSERVADO = -1.45       # PROVISIONAL (n=34 titulares)
MIN_ESCENARIO_ENCOGIMIENTO = 0.5
# Sin doble conteo: (a) el factor de partido parejo se reduce en los minutos que ya sumó "+N min por bajas" (ese
# bono viene del mismo residual); (b) el residual de spread alto se midió SOBRE la proyección con BLOWOUT_FACTOR = 0.5,
# así que es un ajuste adicional a ese recorte; (c) con BLOWOUT_PONDERADO encendido el factor de spread alto no se
# aplica (el escenario de paliza ya modela esa pérdida de minutos).

# 6. Estrés en ambas direcciones: OVER debe aguantar MENOS minutos, UNDER debe aguantar MÁS minutos. Se guardan
#    min_estres/p_estres (más minutos, como siempre) y min_estres_menos/p_estres_menos. Los recortes no están
#    ajustados con datos (supuesto: ~1 desviación del error de minutos, que fue 5.05).
ESTRES_BIDIRECCIONAL = True
ESTRES_MINUTOS_MENOS = [(0, 22, -5.0), (22, 30, -6.0), (30, 99, -6.0)]   # (min_desde, min_hasta, minutos a restar)
ESTRES_MINUTOS_PISO = 8.0                       # el estrés de menos minutos no baja de esto
# En Under de mercados con puntos, el estrés de más minutos también suma los puntos extra por bajas del equipo
# (Ware, Rollins y Cameron Johnson fallaron porque el equipo con bajas anotó más).
ESTRES_UNDER_CON_EXTRAS = True

# 7. Escenario de paliza ponderado (APAGADO por defecto: reemplaza el recorte lineal de blowout en la proyección y
#    cambia las probabilidades; enciéndelo cuando quieras medirlo). Probabilidad de paliza = cola de una normal
#    centrada en el spread de Vegas (SIGMA_MARGEN) para margen >= BLOWOUT_MARGEN_PALIZA, con un piso aun con spread
#    chico (BOS@DAL: spread 2.5 y se ganó por 24). p_modelo = (1-p)*escenario normal + p*escenario paliza.
BLOWOUT_PONDERADO = False
BLOWOUT_MARGEN_PALIZA = 20.0
BLOWOUT_PROB_MIN = 0.08
BLOWOUT_PROB_MAX = 0.60
BLOWOUT_ESC_MIN_TITULAR = 0.78                  # minutos del titular en paliza / minutos base (supuesto)
BLOWOUT_ESC_MIN_BANCA = 1.10                    # la banca juega más en paliza (supuesto)

# ===========================================================================
# BLOQUE 3 / 4 / 5 - ETIQUETAS DEL RIVAL (solo etiquetas: NO cambian la probabilidad) Y DATOS PARA MEDIR
# ===========================================================================
GUARDAR_ETIQUETAS_RIVAL = True
ETIQ_DVP_PCT = 4.0                  # el rival permite >= +4% (o <= -4%) a esa posición vs la liga: a favor / en contra
ETIQ_RANK_MARCA = 8                 # puestos 1..N (o 31-N..30) del perfil del rival cuentan como extremos
COLCHON_ETIQ_ALTO_SIGMAS = 0.6      # colchón_alto: proyección supera la línea por >= 0.6 sigmas (igual que JUGADAS_SEGURAS)
COLCHON_ETIQ_MEDIO_SIGMAS = 0.3
HUECO_DEBILIDAD_PCT = 5.0           # "hueco no descontado": debilidad >= 5% y la línea de cierre no se movió hacia ella
HUECO_MOVIMIENTO_MAX = 0.0          # cambio de línea (en la dirección del pick) que se tolera para decir "no se movió"
# Reglas de entrada de una etiqueta (reglas_etiquetas.py): informe, nunca cambia nada solo
ETIQ_MIN_PICKS = 50                 # regla 14: ninguna etiqueta cambia la probabilidad antes de 50 picks
ETIQ_MIN_PICKS_PERIODO = 20         # picks mínimos en cada uno de los dos periodos para juzgar el ROI

# Datos para medir / base de datos
RESPALDAR_DB_ANTES_DE_MIGRAR = True    # copia picks.db.bak_AAAAMMDD antes de agregar columnas
RELLENAR_BANDERAS_AL_MIGRAR = True     # solo llena columnas NUEVAS desde el texto de flags; nunca toca lo existente
SOMBRA_EXTRAS_UNDER = True             # calcula y guarda minutos_extra y extra_puntos también para Under (sin aplicarlos)
OFRECER_CIERRE_EN_MOTOR = True         # al final del motor ofrece guardar la línea actual de los picks del día (Enter = no)
CREDITOS_POR_MERCADO_API = 1           # The Odds API cobra mercados x regiones; ver odds_api.creditos_por_partido()
REPORTE_LESIONES_MAX_HORAS = 36        # un reporte de lesiones más viejo que esto se avisa como posiblemente desactualizado

# ===========================================================================
# RADAR DE CONTEXTO (jugadas que sugiere el rival, NO picks; no cambia ninguna probabilidad)
# Cruza los huecos del rival (defensa por posición G/F/C, zonas 2P/3P, ritmo, 3P / 3PA / rebotes / rebotes ofensivos /
# asistencias / tiros libres permitidos, pérdidas) con las líneas reales del casino. Es descriptivo: el modelo no lo
# valida. Se guarda con estado 'radar' y su resultado posterior para medir si esas etiquetas rinden (reglas_etiquetas.py).
# ===========================================================================
RADAR_CONTEXTO = True
RADAR_SCORE_MIN = 3.0               # puntaje mínimo (suma de pesos de abajo)
RADAR_MIN_SENALES_RIVAL = 2         # al menos 2 señales del RIVAL a favor (el colchón solo no basta)
RADAR_MAX_MOSTRADAS = 8
RADAR_PESOS = {"colchon_alto": 1.5, "colchon_medio": 0.75, "a_favor": 1.0, "en_contra": -1.5}
# Radar con el mismo cuidado que los picks: sin puntos OVER ni edge excesivo (siguen siendo tramos perdedores en el
# registro) y la jugada debe aguantar el escenario adverso de minutos. Estos dos se heredan de los filtros del bloque 1.
RADAR_EXIGIR_ESTRES = True
RADAR_MAX_GUARDADAS = 25          # cuántas del radar se guardan para medir (se muestran RADAR_MAX_MOSTRADAS)

# ===========================================================================
# MARCADOR V2 Y BACKTEST DEL MARCADOR (marcador_v2.py, backtest_marcador.py)
# Los ratings y el ritmo se reconstruyen desde el registro de partidos de la liga (una sola descarga) para tener lo
# que sabía cada equipo EN CADA FECHA. Variantes del marcador: "actual" (como siempre) | "reciente" (forma reciente
# ponderada) | "reciente_regresion" (+ regresión a la media) | "reciente_regresion_capado" (+ margen limitado como
# aproximación de garbage time). Solo cambia el marcador del partido (total y margen); no toca las proyecciones de
# jugadores. NO cambies la variante hasta que backtest_marcador.py diga que mejora y que se sostiene.
# ===========================================================================
MARCADOR_VARIANTE = "actual"
MARCADOR_HALF_LIFE_JUEGOS = 12      # un partido de hace 12 juegos pesa la mitad que el último
MARCADOR_PRIOR_JUEGOS = 10          # regresión a la media: equivale a 10 partidos "promedio de la liga" de peso
MARCADOR_CAP_MARGEN = 18.0          # el margen de un partido cuenta como máximo así (aproxima el garbage time)
BACKTEST_MIN_JUEGOS = 8             # juegos previos mínimos de CADA equipo para evaluar un partido (igual para todas las variantes)
BACKTEST_RIDGE_ALPHA = 50.0         # penalización de la regresión de cruces de estilo (más alta = más conservadora)
BACKTEST_MIN_ENTRENAMIENTO = 150    # filas equipo-partido previas necesarias antes de usar la corrección entrenada
BACKTEST_REFIT_DIAS = 7             # cada cuántos días se reentrena (solo con partidos ANTERIORES)
BACKTEST_BOOTSTRAP = 2000
BACKTEST_SEMILLA = 7
BACKTEST_CONFIANZA = 0.95           # se corrige por el número de variantes comparadas (varias comparaciones = falsos positivos)
BACKTEST_CACHE_HORAS = 20           # la temporada en curso se vuelve a descargar pasado este tiempo

# ===========================================================================
# OPORTUNIDADES POR CONTEXTO DE JUGADOR (oportunidades_contexto.py)
# Busca overs de titulares cuyo rol sube por las bajas del equipo (minutos altos y estables, usage al alza, forma reciente
# sobre la línea, rival débil contra su posición). NO son picks: se muestran aparte y se guardan para validar. Con k = 0 el
# modelo no respalda la jugada y así se imprime. NINGÚN peso se cambia con menos de OPORT_MIN_FILAS_VALIDAR filas por
# tipo de prop (mercado x lado).
# ===========================================================================
OPORT_CONTEXTO = True
OPORT_MERCADOS = ("player_points",)          # después: ("player_points", "player_rebounds", "player_assists")
OPORT_ARCHIVO = "contexto_jugadores.json"    # OPCIONAL: corrección manual (si existe, tiene prioridad sobre lo calculado con nba_api)
# Filtros duros (si no se cumplen, el jugador se descarta)
OPORT_MIN_PROY = 28.0                        # titular con min_proy >= 28
OPORT_RANGO_MIN_TOLERANCIA = 8.0             # se descarta si el mínimo de los últimos 10 está > 8 min por debajo de min_proy
OPORT_MAX_AUSENCIAS_10 = 4                   # faltó a 4 o más de los últimos 10 juegos (sin excepciones: ya no hay confirmación manual)
OPORT_TITULAR_MIN_INICIOS = 0.60             # titular = inició en >= 60% de sus juegos jugados de los últimos 10 (box scores)
# Proyección
OPORT_PESO_RECIENTE_N = 10                   # peso de la forma reciente = n / (n + 10)
OPORT_USAGE_FACTOR = 0.5                     # proy_base * (1 + 0.5 * cambio_usage / usage_base)
# Usage por 36 min = 36 * (FGA + 0.44*FTA + TOV) / min. Cambio de usage = usage sin cada ausente de hoy - usage con él.
OPORT_USAGE_VALIDO = (5.0, 60.0)             # usage por 36 fuera de este rango se considera un error y se ignora
OPORT_USAGE_MIN_JUEGOS = 8                   # juegos mínimos en CADA grupo (con y sin el compañero); si no llega, el cambio es 0
OPORT_USAGE_SHRINK_N = 10                    # se encoge con n / (n + 10), n = el menor de los dos tamaños de muestra
OPORT_USAGE_COMBINAR = "max"                 # varios ausentes: "max" (el de mayor efecto, sin doble conteo) | "suma" (puede contar doble)
OPORT_TOPE_RIVAL = 0.08                      # el ajuste por rival nunca pasa de +-8% (no toca minutos)
OPORT_BETA_RIVAL = 0.25                      # fracción del "permite vs la liga" que se traslada al jugador (empieza en 0.25, no 0.5)
# Criterio de salida (overs)
OPORT_COLCHON_MIN_REL = 0.15                 # proy_ajustada - linea >= 15% de la línea
OPORT_PCT_SOBRE_MIN = 0.60                   # superó la línea en >= 60% de los juegos JUGADOS de los últimos 10
# Etiqueta de respaldo del modelo según el k efectivo del mercado
OPORT_K_SIN_RESPALDO = 0.005
OPORT_K_DEBIL = 0.25
OPORT_K_MODERADO = 0.50
# Modo UNDER (simétrico). Se marca solo si cumple (b) y al menos una de (a), (c) o (d).
OPORT_UNDER_ACTIVO = True
# El under se evalúa SOLO contra líneas de Draftea y solo si los datos de Draftea traen el precio del lado "menos" para ese
# jugador, prop y línea (clave "menos" en draftea_lines.json). Sin esa evidencia no se marca ningún under.
OPORT_UNDER_SPREAD_ALTO = 8.0                # (a) |spread de Vegas| mayor a 8
OPORT_UNDER_SUPLENTE_MIN = 15.0              # (a) suplente de la misma posición con más de 15 min proyectados
OPORT_UNDER_FALTAS_36 = 4.0                  # (a) faltas por 36 min > 4.0 en los últimos 10 juegos (SUPUESTO tuyo, sin respaldo)
OPORT_UNDER_PCT_SOBRE_MAX = 0.40             # (b) superó la línea en menos del 40% de los últimos 10 juegos jugados
OPORT_UNDER_USAGE_MIN = 1.0                  # (d) aumento de usage por 36 menor a +1.0: no compensa el volumen
OPORT_UNDER_D_REQUIERE_DATO = True           # (d) solo cuenta si el usage se pudo estimar (si no, "cambio 0" lo cumpliría siempre)
# Registro y validación
OPORT_RELLENAR_AL_ARRANCAR = True            # al arrancar el motor rellena real y min_real de días anteriores con nba_api
OPORT_DIAS_PARA_NJ = 3                       # sin fila en el game log pasados estos días se da por "no jugó" (NJ)
OPORT_MIN_FILAS_VALIDAR = 200                # filas por tipo de prop antes de tocar ningún peso
# El promedio "de la temporada" incluye los últimos 10 juegos (así lo pediste): la forma reciente pesa entonces más que n/(n+10).
# False = el promedio de temporada excluye esos 10 juegos y el peso de la forma reciente es exactamente n/(n+10).
OPORT_TEMPORADA_INCLUYE_ULTIMOS10 = True
