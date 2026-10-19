# NBA Predictive Engine Requirements

## 1. Targeted Fetching (Variables Base)
Para optimizar la velocidad y evitar descargar datos innecesarios, el sistema solo extraerá el historial de cada jugador (*Game Logs*) con estas métricas exactas:

- points (Puntos)
- rebounds (Rebotes)
- assists (Asistencias)
- minutes_played (Minutos en la duela)
- three_pointers_made (Triples anotados)
- turnovers (Pérdidas de balón)
- blocks (Bloqueos)
- steals (Robos)
- personal_fouls (Faltas personales)

## 2. Risk Filters & Context (Filtros de Riesgo y Entorno)
El sistema evaluará estas variables para detectar anomalías o escenarios donde el jugador no cumpla su rotación habitual:

- opponent (Equipo rival)
- is_home_game (Local o visitante)
- minutes_restriction_flag (Alerta lógica calculada si el jugador es propenso a faltas rápidas)

## 3. Data Processing & Logic (Lógica de Procesamiento)
Para detectar si un jugador está en una racha positiva (*Hot Streak*) y encontrar valor matemático frente a las líneas establecidas en Draftea, el sistema ejecutará este flujo lógico:

1. **Calculate Season Average (Promedio General):** El script calcula el promedio de la métrica (ej. puntos + rebotes) usando todo el historial del jugador.
2. **Calculate Rolling Average (Promedio Móvil):** El script aísla y calcula el promedio estrictamente de los últimos 5 partidos jugados.
3. **Threshold Trigger (Activador de Umbral):** Si el *Rolling Average* es superior al *Season Average* por un margen de riesgo (ej. 15% mayor), el sistema enciende una alerta interna llamándola `is_hot_streak = True`.
4. **Line Comparison (Comparación de Línea):** El sistema compara nuestra proyección final (*Output*) contra la línea que pide Draftea. Si la proyección matemática supera la línea con margen de seguridad, el sistema aprueba la oportunidad.

## 4. Live Update & Failsafe (Filtro de Último Minuto)
Para asegurar la precisión antes del salto inicial (*Tip-off*), el sistema ejecutará una revisión de contingencia 30 minutos antes del partido:

1. **Injury Report Check:** El script consulta el estatus oficial de la plantilla.
2. **Status Flags:** Si un jugador clave es marcado como `OUT` o `QUESTIONABLE`, el sistema invalida la proyección base.
3. **Volume Redistribution:** El volumen de juego (*Usage Rate*) y los tiros disponibles del jugador lesionado se reasignan matemáticamente al jugador suplente para encontrar nuevas oportunidades de valor.

## 5. Advanced Matchup Analysis (Tendencias y Emparejamientos)
Para evaluar el contexto táctico y los enfrentamientos directos, el sistema cruzará datos de rendimiento contra métricas defensivas específicas:

- **Defensive Rating vs Position:** ¿Cuántos puntos/asistencias permite el equipo rival a la posición específica del jugador?
- **Pace (Ritmo de juego):** ¿El equipo rival juega a un ritmo rápido (más posesiones y tiros) o lento?
- **Head-to-Head (H2H):** El historial directo del jugador contra ese equipo específico en los últimos enfrentamientos.
- **Playstyle Context (Contexto de Estilo de Juego):** Identificación de ventajas tácticas. Por ejemplo, evaluar si Luka Dončić orquestando a los Lakers se enfrenta a una defensa que presiona alto y fuerza pérdidas, o si Anthony Davis en la pintura de los Wizards juega contra un equipo débil en el rebote defensivo.


## 6. Phase 3: Game Lines & Totals (Proyección de Partidos)
Para complementar el análisis individual de Player Props, el motor evaluará las líneas de juego completas cruzando la eficiencia de ambos equipos para buscar discrepancias contra Las Vegas.

1. **Offensive & Defensive Rating:** El sistema extrae los puntos anotados y permitidos por cada 100 posesiones de ambos equipos desde la base de datos avanzada de la NBA.
2. **Pace Crossing (Cruce de Ritmos):** Se promedia la velocidad de juego de ambos equipos para determinar matemáticamente las posesiones exactas que tendrá el partido.
3. **Score Projection (Proyección de Marcador):** El motor calcula el marcador final mediante regla de tres sumando la métrica estándar de localía (*Home Court Advantage* = +2.5 pts).
4. **Value Detection (Detección de Valor):** Compara el total proyectado (*Game Totals*) y la ventaja del ganador (*Point Spread*) contra las líneas oficiales publicadas por los casinos para detectar ventajas matemáticas antes del Tip-off.