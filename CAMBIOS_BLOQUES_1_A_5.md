# Cambios de los bloques 1 a 5

Rama sugerida: `mejoras-bloques-1-5`. Todo lo nuevo tiene interruptor en `parametros.py` (sección "BLOQUE 1" en adelante).
Tu rutina no cambia: agregas lesiones, corres `main_engine.py` y guardas. Lo nuevo corre solo; lo único opcional es el
paso de CLV al final (Enter = saltar).

## Qué hace cada cambio y cómo apagarlo
| # | Cambio | Archivos | Para apagarlo (`parametros.py`) |
|---|---|---|---|
| 1 | Descarta picks con edge crudo (prob_modelo − prob_justa del lado jugado) ≥ **20pp**; salen en "DESCARTADAS POR EDGE EXCESIVO" y se guardan con su resultado | calibracion.py, engine.py, formato.py | `FILTRO_EDGE_EXCESIVO = False` (umbral: `EDGE_CRUDO_MAX_PP`) |
| 2 | Puntos OVER descartados (39.1%, ROI −27.0%, 138 picks). El sesgo por mercado y lado solo se muestra en el reporte, no se aplica | calibracion.py | `DESCARTAR_PUNTOS_OVER = False` · `RESTAR_SESGO_MERCADO_LADO` sigue en False |
| 3 | `calibracion_k.json` se regenera solo al arrancar con 100 picks resueltos nuevos; mínimo 300 líneas por mercado (si no, k global); k entre 0 y 1; el arranque dice si usa archivo o pesos manuales | calibrar_k.py, calibracion.py, main_engine.py | `K_AUTO_REGENERAR = False` (o `USAR_K_CALIBRADO = False` para volver a los pesos manuales) |
| 4 | Una apuesta por jugador y por equipo+dirección+mercado; el resto queda como "ALTERNATIVAS" (visibles y guardadas). Aplica al parlay | apuestas.py, engine.py, formato.py | `UNA_APUESTA_POR_JUGADOR`, `UNA_APUESTA_POR_EQUIPO_DIRECCION_MERCADO` |
| 5 | Ajuste de minutos por escenario (PROVISIONAL): parejo +1.00 y titular con spread ≥ 8 −1.45, aplicando solo la mitad (n=130 y n=34). Sin doble conteo con "+N min por bajas" (se descuenta) ni con la paliza ponderada | calibracion.py, projection.py | `AJUSTE_MIN_ESCENARIO = False` |
| 6 | Estrés en ambas direcciones: OVER aguanta menos minutos, UNDER más. Se guardan `min_estres/p_estres` (más) y `min_estres_menos/p_estres_menos` | calibracion.py, engine.py, formato.py | `ESTRES_BIDIRECCIONAL = False` |
| 7 | Escenario de paliza ponderado (PROVISIONAL, **apagado por defecto**) | calibracion.py, projection.py, edge_model.py, engine.py | `BLOWOUT_PONDERADO = True` para encenderlo |
| 8–10 | Etiquetas del rival: defensa por posición, zonas 2P/3P (solo triples y puntos), ritmo/3P/rebotes permitidos con su puesto. **No cambian ninguna probabilidad** | etiquetas.py, engine.py | `GUARDAR_ETIQUETAS_RIVAL = False` |
| 11 | Solo diseño: `DISENO_TIPOS_DE_JUGADA.md` | — | — |
| 12 | Columna `defensor_especifico` vacía a propósito, con nota en `etiquetas.py` | pick_log.py | — |
| 13 | `hueco_no_descontado`: se llena solo cuando hay línea de cierre; si no, queda vacío | etiquetas.py, pick_log.py | — |
| 14–17 | Reglas de entrada como informe (`python reglas_etiquetas.py`): ≥50 picks, ROI>0 en dos periodos, una variable a la vez, acierto sin ROI no entra. No cambia nada solo | reglas_etiquetas.py | umbrales `ETIQ_MIN_PICKS`, `ETIQ_MIN_PICKS_PERIODO` |
| 18 | Columnas nuevas en `picks` (lista abajo), banderas del texto de flags como columnas (el texto se conserva), vista `v_picks_minutos` (picks + `minutos_real`), descartados/alternativas guardados con su resultado | pick_log.py | `RELLENAR_BANDERAS_AL_MIGRAR`, `RESPALDAR_DB_ANTES_DE_MIGRAR` |
| 19 | Al final del motor ofrece guardar la línea actual de los picks del día (CLV) y **te dice cuántos créditos gasta antes** (8 por partido: 6 mercados de jugador + 2 de partido). Enter = saltar | pick_log.py, main_engine.py, odds_api.py | `OFRECER_CIERRE_EN_MOTOR = False` |
| 20 | Al terminar `evaluar_partidos.py` imprime acierto, ROI y n por etiqueta; "muestra insuficiente" bajo 50 picks | reglas_etiquetas.py, evaluar_partidos.py | — |
| 21 | `minutos_extra_sombra` y `extra_puntos_sombra` se calculan y guardan también para Under y puntos (sin aplicarse a la proyección); el estrés del Under de puntos suma los puntos extra | engine.py, calibracion.py | `SOMBRA_EXTRAS_UNDER`, `ESTRES_UNDER_CON_EXTRAS` |
| + | **Radar de contexto** (`radar.py`): cruza los huecos del rival (posición G/F/C, zonas 2P/3P, ritmo, 3P/3PA/rebotes/rebotes ofensivos/asistencias/tiros libres permitidos, pérdidas propias) con las líneas del casino y lista las jugadas donde coinciden al menos 2 señales del rival más colchón. **No son picks** y no cambian ninguna probabilidad; hereda los filtros de puntos OVER, edge excesivo y estrés. Se guarda con estado `radar` y su resultado, y `reglas_etiquetas.py` lo mide aparte | radar.py, etiquetas.py, team_metrics.py, engine.py, formato.py, reglas_etiquetas.py | `RADAR_CONTEXTO = False` (umbrales: `RADAR_SCORE_MIN`, `RADAR_MIN_SENALES_RIVAL`, `RADAR_PESOS`) |
| + | Reporte de lesiones con nombres completos ("Kessler Edwards") y aviso si sale incompleto (nombres sin aplicar, vacío, sin verificar o viejo) | formato.py, main_engine.py | `REPORTE_LESIONES_MAX_HORAS` |
| + | La API key ya no puede salir en un mensaje de error (las excepciones de `requests` traen la URL con `?apiKey=...`) | odds_api.py | — |

No se tocaron: pesos del ajuste de marcador, tope de 10 pts por equipo, filtros de cuota ni "+N min por bajas" (la tabla 0.7 / 2.6 / 3.4 sigue igual, hay una prueba que lo verifica).

## Marcador V2 y backtest del marcador (`marcador_v2.py`, `backtest_marcador.py`)
Qué es: ratings, ritmo y Four Factors reconstruidos **por fecha** desde una sola descarga del registro de partidos de la liga
(`LeagueGameLog` de `nba_api`), siempre con partidos anteriores al que se predice (hay una prueba que lo comprueba).
`nba_api` es gratuita y no tiene planes; el plan gratuito que tienes es el de The Odds API, que no sirve para cuotas históricas.

```powershell
python backtest_marcador.py                          # temporada en curso (1 descarga, queda en .cache)
python backtest_marcador.py --season 2025-26         # una temporada terminada
python backtest_marcador.py --salida reporte_marcador.txt --predicciones predicciones.csv
```
Compara contra el resultado real, partido por partido: `actual` (réplica del motor), `reciente` (forma reciente ponderada),
`reciente_regresion` (+ regresión a la media), `reciente_regresion_capado` (+ margen limitado, proxy de garbage time),
`nivel` (control: solo sesgo y localía) y `cruces` (Four Factors y frecuencia de triples cruzados, ridge reentrenada solo con
partidos previos). Una variante "entra" solo si mejora con intervalo bootstrap **corregido por comparar varias variantes** y
en las dos mitades de la muestra.

`nivel` y `cruces` se montan sobre `reciente` (cámbialo con `--base-cruces`). El reporte agrega el **efecto aislado del estilo**
(`cruces` contra `nivel`) y un **barrido de la ventaja de localía** (cuánto cambia el error del margen si fuera 1.0 a 3.0 pts;
el motor usa 2.5 en `team_metrics.py` y no lo cambié).

Resultado de la primera corrida real (tuya): 2025-26, 1102 partidos: `reciente` mejora el total 15.44 -> 15.27 (IC +0.03 a +0.30,
se sostiene en las dos mitades); `reciente_regresion`, `reciente_regresion_capado` y `nivel` EMPEORAN el margen. 2026-27, 201
partidos: ninguna variante se distingue. El sesgo de margen fue +0.91 y +1.18: el motor proyecta al local ~1 pt por encima.

Para usar una variante en el motor: `MARCADOR_VARIANTE = "reciente_regresion"` (o la que gane) en `parametros.py`. Por defecto
es `"actual"` y el motor no cambia. Si la descarga falla o un equipo tiene menos de 8 partidos, el motor avisa y sigue con
el método de siempre. Solo cambia el marcador del partido; no toca las proyecciones de jugadores. `cruces` solo existe en el
backtest: si ganara, se integraría después.

**No implementado, con razón:** frecuencia de tiro por zona (hace falta dato de localización de tiros), garbage time real y
rating en media cancha (hace falta jugada a jugada; el margen limitado es solo un proxy), on/off de alineaciones, árbitros,
transición y tipos de jugada (diseño en `DISENO_TIPOS_DE_JUGADA.md`). Los nombres de endpoint de esos datos no los pude
verificar sin red.

## Oportunidades por contexto de jugador (`oportunidades_contexto.py`, enganchado en `main_engine.py`)
Overs de titulares cuyo rol sube por las bajas (puntos por defecto; rebotes y asistencias con `OPORT_MERCADOS`) y modo under. **No son
picks**: se muestran aparte y se guardan en la tabla `oportunidades_contexto` (también lo que pasó los filtros y no se marcó, para validar
sin sesgo). **Todo se calcula solo con nba_api**; `contexto_jugadores.json/.csv` es una corrección OPCIONAL con prioridad (ver
`contexto_jugadores.ejemplo.json`; si su fecha no es la de hoy se ignora).

Calculado solo: `rango_min` y `ultimos10` (game log + calendario del equipo, 0 si no jugó), `b2b` (calendario), titular (posición de inicio en
los box scores recientes; sin excepción por "confirmado"), `usage_base` y el cambio de usage sin los ausentes de hoy (usage por 36 =
36*(FGA+0.44*FTA+TOV)/min, con y sin cada ausente, mínimo 8 juegos por grupo, encogido con n/(n+10); si no se llega, cambio 0) y faltas por 36.
Un paso, una función: `obtener_datos`, `filtrar`, `proyectar`, `criterio_over`/`criterio_under`/`verificar_lado_menos`, `texto`, `registrar`,
`calificar`.

Under: solo contra líneas de Draftea y solo si los datos de Draftea traen el precio del lado "menos" (clave `"menos"` en
`draftea_lines.json`); sin esa comprobación no se marca ni se guarda. Se marca con (b) más (a) o (d); `defensor_rival` ya no filtra, solo se guarda.

Comandos: `python main_engine.py calificar [AAAA-MM-DD]` descarga los resultados del día anterior, rellena `valor_real` y `minutos_real`, califica
cada jugada, guarda marcador, pérdidas y tiros libres de cada partido registrado y muestra el informe (aciertos por tipo de prop y lado, error de
minutos, pendiente de usage y rival; con menos de 200 filas por tipo no sugiere cambios). Todo se apaga con `OPORT_CONTEXTO = False`.

Columnas: la tabla `oportunidades_contexto` usa los nombres que ya existían (`linea`, `precio`, `minutos_proy`, `minutos_real`, `valor_real`,
`resultado`); en `partidos` se agregan con ALTER TABLE `tov_local_real`, `tov_visitante_real`, `fta_local_real`, `fta_visitante_real` (el marcador usa
las `pts_local_real` y `pts_visitante_real` que ya estaban). Antes de agregarlas se hace `picks.db.bak_AAAAMMDD`.

Pendientes y supuestos: `cruce_debilidades.py` no está en el proyecto (no lo creé para no pisar el tuyo): `mult_rival()` es un sustituto con
`OPORT_BETA_RIVAL = 0.25` y tope de ±8%. Los nombres de columna del box score (V3/V2) no pude verificarlos sin red.

## Columnas nuevas (solo `ALTER TABLE ADD COLUMN`; correr dos veces no da error)
`picks`: estado, motivo_descarte, reemplazada_por, razon_pick, spread_vegas, total_vegas, etiqueta_colchon, colchon_sigmas,
min_estres_menos, p_estres_menos, prob_paliza, ajuste_escenario_min, minutos_extra_sombra, extra_puntos_sombra, f_b2b,
f_hot_streak, f_blowout, f_min_bajas, dvp_pos, dvp_permite_pct, zona_2p_pct, zona_3p_pct, rival_ritmo, rival_ritmo_rank,
rival_3p_perm, rival_3p_rank, rival_reb_perm, rival_reb_rank, rival_ast_perm_rank, rival_ft_perm_rank,
rival_3pa_perm_rank, rival_oreb_perm_rank, rival_tov_prop_rank, score_radar, defensor_especifico, hueco_no_descontado.
`lineas`: spread_vegas, total_vegas, min_estres_menos, p_estres_menos, prob_paliza, ajuste_escenario_min,
minutos_extra_sombra, extra_puntos_sombra. Vista: `v_picks_minutos`.

`estado` vacío (NULL) = pick oficial (todo tu historial). Descartados y alternativas se guardan con otro estado y **no cuentan**
en `resumen_texto`, `reporte_db`, `reporte_calibracion`, `analizar_db`, `filtro_sobre_db` ni en el cálculo de k.
Al migrar por primera vez se hace `picks.db.bak_AAAAMMDD` (una por día) y se llenan solo las columnas nuevas f_* y
razon_pick de las filas que ya tenían texto de flags (630 de 827); el resto queda vacío, no se inventa nada.

## Cómo aplicar (PowerShell)
```powershell
cd C:\ruta\a\tu\proyecto
git checkout -b mejoras-bloques-1-5
Copy-Item picks.db "picks.db.bak_manual"          # copia extra, por si acaso
Expand-Archive nba_predictive_cambios.zip -DestinationPath . -Force
python run_tests.py
```
El zip solo trae archivos de código, pruebas y documentos: **no** trae `picks.db` ni `.env`.
