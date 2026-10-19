# Motor predictivo NBA

Analiza partidos de la NBA, proyecta qué va a pasar y marca solo las jugadas donde su probabilidad
supera con margen a la que implica el precio. Usa **líneas de casino** (The Odds API, automáticas) y,
si quieres, **líneas de Draftea** (las capturas tú), de **jugadores** y de **partido**. Guarda cada
jugada para medir después si el modelo realmente acierta.

> **Importante.** Todos los parámetros son puntos de partida, no valores calibrados. Que el motor marque
> una ventaja no significa que sea real: eso solo se sabe con cientos de picks registrados. No ajustes
> parámetros con menos de ~100–200 picks resueltos y no uses dinero real hasta ver una calibración y un
> CLV razonables.

---

## 1. Instalación

```
pip install -r requirements.txt
copy .env.example .env          # Windows  (en Linux/Mac: cp .env.example .env)
python -m unittest discover -s tests
```

- La última línea debe terminar en `OK` (hoy: **152 pruebas**, sin internet, ~10 segundos).
- Edita **`.env`** (no `.env.example`) con tus claves, una por línea, sin comillas ni texto extra:

  ```
  ODDS_API_KEY=tu_clave_de_the_odds_api
  TELEGRAM_TOKEN=token_de_botfather        # solo si usas Telegram
  TELEGRAM_CHAT_IDS=                       # tu chat id (ver sección 10)
  ```
- **Todos los comandos se corren desde la carpeta donde están `engine.py` y `tests`.** Los archivos de datos
  (lesiones, líneas, registro, caché) se leen y se crean en la carpeta desde la que ejecutas. Si capturas
  en una carpeta y corres el motor en otra, el motor no verá lo capturado.
- Si al descomprimir el zip queda una carpeta dentro de otra, la del proyecto es la de adentro.
- Para actualizar, reinstala desde el zip completo en una carpeta nueva y conserva solo tu `.env` (y tu
  `picks.db` si ya tienes registro: se migra solo, ver sección 6). Mezclar archivos sueltos de versiones
  distintas produce errores raros.

## 2. Cómo funciona

Al analizar un partido, el motor:

1. **Tipo de juego.** Detecta si es temporada regular, play-in o playoffs (por el ID del partido).
2. **Líneas.** Pide a The Odds API los precios del partido (props de jugadores, total, spread). Lee también
   lo que capturaste: lesiones, límites de minutos y, si las hay, líneas de Draftea.
3. **Equipos.** Calcula ataque, defensa y ritmo de cada equipo (al inicio de temporada usa la temporada anterior
   hasta que cada equipo lleve ~8 partidos) y proyecta marcador, total y margen, con +2.5 de margen para el local.
   Opcionalmente descuenta el impacto de los lesionados de cada equipo y el cansancio, viaje y altitud (sección 9).
4. **Jugadores.** Para cada jugador con línea proyecta *minutos esperados × rendimiento por minuto* y lo ajusta por:
   localía, back-to-back, defensa y ritmo del rival, defensa del rival contra su posición (opcional), riesgo de
   blowout, propensión a faltas, historial contra ese rival (H2H, acotado a ±8%), límite de minutos, tipo de juego
   y volumen liberado por lesionados. La forma
   reciente pesa más. También estima la desviación para poder calcular probabilidades.
5. **Probabilidad.** Convierte proyección y desviación en la probabilidad de cada resultado (normal para puntos y
   combinados; Poisson o binomial negativa para rebotes, asistencias, triples, robos y bloqueos).
6. **Valor.** Compara con el precio y solo muestra jugadas con ventaja suficiente (ver sección 9). Es normal que
   en muchos partidos salgan pocas o ninguna: no apostar es una decisión válida.
7. **Registro.** Guarda las jugadas en `picks.db` (con el tipo de juego y los factores activos) para evaluarlas
   cuando terminen los partidos.

### Qué datos usa y qué no

**Jugadores** (`projection.py`)

| Factor | Cómo entra |
|---|---|
| Historial | Hasta 40 partidos de `nba_api` (temporada actual; si tiene menos de 40 se completa con la anterior; en playoffs incluye los juegos de la serie ya jugados) |
| Forma reciente | Rendimiento por minuto con pesos que se reducen a la mitad cada 10 partidos: los últimos 5 juegos pesan ~30% y los últimos 10 ~50% |
| Minutos | Promedio ponderado (los últimos 5 juegos pesan ~50%) con ajustes: back-to-back (−3% de minutos y −1% de rendimiento), propenso a faltas (≥4.0 por 36 min: −5% de minutos), riesgo de blowout (spread ≥8: −1.5% de minutos por cada punto de más, máx. −12%; solo a quien juega ≥28 min y a la mitad en el perdedor), tipo de juego (opcional) y el límite de minutos que captures |
| Localía | +1% local / −1% visitante en el rendimiento |
| Defensa del rival | Su DEF_RATING contra el promedio de la liga, con sensibilidad por mercado: puntos y triples 1.0, asistencias 0.5, combinados 0.3–0.8, rebotes/robos/bloqueos 0. Con lesiones de equipo activadas, si al rival le faltan piezas su defensa se considera algo peor |
| Defensa vs posición | Opcional (sección 9): lo que el rival permite a la posición del jugador (G, F o C) **por encima de lo que ya explica su defensa general**, encogido por muestra y con tope de ±4% |
| Ritmo | Ritmo esperado del partido contra el habitual del equipo del jugador |
| H2H | Su rendimiento contra ese rival (hasta dos temporadas) frente al general; mínimo 2 partidos, encogido y con tope de ±8% |
| Tipo de juego | Opcional (sección 9): en play-in/playoffs los titulares juegan más, la banca menos, el ritmo baja y el blowout pesa menos |
| Volumen liberado por lesionados | Solo en líneas de Draftea (sección 4) |
| Dispersión | Variabilidad reciente del jugador (mínimo 28% de la media en puntos) |
| Hot streak | Solo informativa: no cambia la proyección |

**Equipos y partido** (`team_metrics.py`, `contexto.py`)

- Usa OFF_RATING, DEF_RATING y PACE de **toda la temporada** (no los últimos 5 juegos del equipo); hasta que
  el equipo lleve ~8 partidos usa los de la temporada pasada.
- Puntos de cada equipo = ritmo promedio × (ataque propio + defensa rival) / 2 / 100, y +2.5 de margen para el local.
- El margen y el total se convierten en probabilidad con una incertidumbre de 12.5 y 18 puntos.
- **Lesiones de equipo (opcional, apagado por defecto):** con `USAR_LESIONES_EQUIPO` el motor resta al equipo el
  impacto estimado de sus OUT/QUESTIONABLE (con topes) y se lo reparte entre sus puntos y los del rival. Sin
  activarlo, un equipo sin su estrella se proyecta como si estuviera completo.
- **Descanso, viaje y altitud (opcional, apagado por defecto):** con `USAR_DESCANSO_VIAJE` cada equipo pierde unos
  puntos de margen por back-to-back, 3 partidos en 4 noches, viaje largo desde su partido anterior, ventaja de
  descanso del rival y altitud (Denver, Utah). Solo mueve marcador, total y spread: a los jugadores ya los afecta su
  propio back-to-back.
- **No ajusta por la forma reciente del equipo.**
- El perfil "interior abierto / perímetro débil" (2P% y 3P% que permite el rival) se muestra como contexto y **no
  entra al cálculo**. Lo que sí puede entrar es la defensa por posición (opcional), que es distinta.

**Lo que no mira:** quién defiende a quién (solo la posición G/F/C), árbitros, eficiencia de tiro del jugador
contra ese rival ni el back-to-back del rival en los props de jugador.

**Mercados que evalúa**

| Tipo | Mercados | De dónde salen las líneas |
|---|---|---|
| Jugador (simples) | puntos, rebotes, asistencias, triples, robos, bloqueos | Casino (automático) y/o Draftea (capturado) |
| Jugador (combinados) | Pts+Reb+Ast (`pra`), Pts+Ast (`pa`), Pts+Reb (`pr`), Reb+Ast (`ra`) | Solo Draftea (no se piden al casino para no gastar créditos) |
| Partido | ganador, spread, total | Draftea (capturado). El total y el spread del casino se comparan aparte, sin precio |

## 3. Rutina para cada día de partidos

**Lo mínimo (lo único que necesitas capturar son las lesiones):**

```
python capturar.py limpiar todo                    # borra lo de ayer
python capturar.py lesion "Nombre Completo" OUT    # después de revisar el reporte oficial
python capturar.py lesion "Nombre Completo" QUESTIONABLE
python main_engine.py hoy                          # elige el partido; responde S para guardar las jugadas
```

Después, para cada jugada **Oficial** (casino), OVER o UNDER, abre Draftea y compara con la tabla
*"En Draftea debería pagar al menos…"* (sección 5): si el multiplicador que ves es igual o mayor, hay valor.

**Opcional** (solo si quieres que el motor evalúe líneas concretas de Draftea):

```
python capturar.py minutos "Nombre Completo" 16                 # límite de minutos conocido
python capturar.py linea "Nombre Completo" pra 23.5 1.89        # línea de jugador con su multiplicador
python capturar.py partido MIN IND total 237.5 1.90 1.90        # línea de partido
python capturar.py ver                                          # confirma lo capturado
```

**Al día siguiente:**

```
python pick_log.py resultados
python pick_log.py resumen
```

**Cuándo correrlo.** El reporte oficial de lesiones de la NBA se publica el día anterior y se actualiza el día
del juego (consúltalo en official.nba.com). El motor **no lee lesiones solo**: copia primero el reporte con
`capturar.py` y luego corre el análisis; si no capturas nada, asume que todos están sanos. Si una noticia
importante llega después (una estrella pasa a OUT), actualiza y vuelve a correr ese partido. Cada corrida gasta
créditos de The Odds API.

**Fecha.** `python main_engine.py` busca los partidos de mañana; `hoy` los de hoy; también acepta una fecha
(`python main_engine.py 2026-10-08`). La NBA usa fecha de Estados Unidos (hora del este), unas horas adelante de
la tuya: tarde en la noche pasa la fecha explícita.

**Play-in y playoffs.** El tipo de juego se detecta solo con el ID del partido (`gameId`), que `daily_schedule.py`
ya entrega. Si aun así el motor te avisa que asumió "regular" en abril–junio, fuérzalo con la variable de
entorno (en la consola o en `.env`):

```
TIPO_JUEGO=playoffs        # o play-in
```

## 4. Captura de datos (`capturar.py`)

Crea los JSON si no existen: **nunca los creas ni los editas a mano**. Usa siempre el **nombre completo** del
jugador; si escribes uno abreviado (`G Williams`) te propone el completo y confirmas con Enter.

### Lesiones y minutos

```
python capturar.py lesion "Joel Embiid" OUT
python capturar.py lesion "Jimmy Butler" QUESTIONABLE
python capturar.py lesion "Joel Embiid" ACTIVE            # lo quita del reporte
python capturar.py minutos "Anthony Edwards" 16
python capturar.py minutos "Anthony Edwards" quitar
```

| Reporte oficial | Qué capturar |
|---|---|
| Out | `OUT` |
| Doubtful | `OUT` (se acepta `DOUBTFUL` y se guarda como OUT) |
| Questionable | `QUESTIONABLE` |
| Probable / Available | nada (se asume que juega) |

- Un jugador `OUT` o `QUESTIONABLE` no aparece en las jugadas. Sus tiros se reparten entre los compañeros
  según su volumen reciente: un OUT libera todo, un QUESTIONABLE la mitad (con tope de 5 puntos por jugador).
  Ese ajuste **solo se aplica a las líneas de Draftea**: los casinos ya incorporan las lesiones conocidas.
- Con `USAR_LESIONES_EQUIPO` activado, esas mismas lesiones también bajan el marcador proyectado del equipo y
  empeoran la defensa que enfrenta el rival (sección 9).
- Un **límite de minutos** (regreso de lesión, restricción conocida) recorta los minutos proyectados. Sin él,
  el motor usaría los minutos habituales del jugador. En temporada regular casi nunca hará falta.

### Líneas de jugadores en Draftea (opcional)

```
python capturar.py linea "Anthony Edwards" pra 19.5 1.35
python capturar.py linea "Anthony Edwards" pra 23.5 1.89
python capturar.py linea "Anthony Edwards" pra 24.5 2.11
python capturar.py linea "Anthony Davis" rebotes 11.5          # sin multiplicador también vale
```

- Formato: `linea "Nombre" mercado valor [multiplicador]`. Mercados: `puntos`, `rebotes`, `asistencias`,
  `triples`, `robos`, `bloqueos`, `pra`, `pa`, `pr`, `ra`.
- Escribe el número **tal como aparece** (`23.5+` → `23.5`). Draftea paga si el resultado es *mayor o igual*:
  un umbral entero `24+` se trata como "mayor o igual que 24".
- Puedes capturar **varios umbrales del mismo mercado**; el motor evalúa cada uno y muestra solo el de mayor
  valor esperado. Con el mismo umbral otra vez, se actualiza el multiplicador.
- **No necesitas capturar todo Draftea.** Los jugadores con línea de casino se analizan solos y la tabla de
  multiplicadores mínimos te dice qué mirar en Draftea sin teclear nada.

### Líneas de partido en Draftea (opcional)

Visitante primero, como se ve en pantalla.

```
python capturar.py partido MIN IND gana 1.70 2.16          # mult. visitante, mult. local
python capturar.py partido MIN IND spread -2.5 1.90 1.90   # línea DEL VISITANTE, mult. visitante, mult. local
python capturar.py partido MIN IND total 237.5 1.90 1.90   # línea, mult. over, mult. under
```

### Ver y limpiar

```
python capturar.py ver
python capturar.py limpiar lesiones | lineas | todo
```

`limpiar lesiones` borra lesiones y límites de minutos; `limpiar lineas` borra líneas de jugadores y de partido.

## 5. Cómo leer el resultado

```
🏀 DEN @ OKC — 2027-04-25 · PLAYOFFS
• Nombre Apellido | Puntos OVER 32.5 | proy 37.0 (34.0 min) | prob 60% | cuota 1.91 | edge +5.5pp | EV +9.2%
    ↳ Back-to-back
    ↳ En Draftea debería pagar al menos: 24.5+ (87%) → 1.21x | 26.5+ (81%) → 1.29x | 28.5+ (75%) → 1.40x | 30.5+ (68%) → 1.55x | 32.5+ (60%) → 1.76x | 34.5+ (51%) → 2.06x
• Total UNDER 237.5 | modelo: total 231.8 | prob 56% | cuota 1.90 | edge +6.0pp | EV +6.2%      (jugada de partido)
```

- **proy / min:** lo que el modelo espera, con los minutos proyectados.
- **prob:** probabilidad final de que la jugada gane (en jugadas con precio ya está mezclada con el mercado).
- **cuota, edge, EV:** precio, ventaja en puntos porcentuales sobre el punto de equilibrio o la probabilidad justa,
  y ganancia esperada por unidad si el modelo tuviera razón.
- **"En Draftea debería pagar al menos":** aparece en todas las jugadas de casino, OVER y UNDER. Para cada
  umbral muestra la probabilidad final (entre paréntesis) y el multiplicador mínimo con el que el valor
  esperado sería al menos +5%. En un OVER los umbrales van de la línea del casino hacia **abajo** (más seguros,
  pagan menos); en un UNDER, hacia **arriba**. Se calcula anclando la distribución a la probabilidad justa del
  casino en su línea y mezclándola con la del modelo.
- **Cómo usarla.** Abre Draftea, busca el umbral que quieras y compara: si paga igual o más que el mínimo,
  hay valor ahí. Ejemplo del bloque de arriba: si la línea es 32.5 y Draftea te deja tomar 24.5+, solo conviene
  si paga al menos 1.21x. Bajar la línea sube la probabilidad pero reduce lo que pagas; la tabla te dice
  en cuál umbral sigue valiendo la pena.
- **Cautela con umbrales lejanos.** Cuanto más lejos de la línea del casino (más de ~1 desviación, unos 8–9
  puntos en puntos), menos fiable es la cola de la distribución. Y no sé si Draftea deriva sus precios del
  casino: compruébalo con unos cuantos jugadores antes de fiarte.
- Las notas con `↳` explican qué influyó (back-to-back, blowout, H2H, volumen liberado, límite de minutos,
  tipo de juego…).
- **🧭 CONTEXTO** muestra el tipo de juego (si no es regular), las lesiones que afectan al equipo y las
  etiquetas de defensa y ritmo. **🩹 IMPACTO DE LESIONES EN EL EQUIPO** aparece solo con
  `USAR_LESIONES_EQUIPO` y detalla cuántos puntos de margen se descontaron por jugador y con qué método
  (`proxy` u `on/off`).
- Las jugadas marcadas **Oficial** son de casino (referencia del mercado); **Draftea** son las de tus líneas.
- **Parlay sugerido:** máximo 3 piernas, una por jugador y no más de 2 por equipo. Su probabilidad conjunta asume
  piernas independientes, así que es optimista.
- Los **avisos** explican qué faltó (sin líneas, jugadores omitidos, etc.).

## 6. Registro y evaluación (`pick_log.py`)

```
python pick_log.py resultados [YYYY-MM-DD]   # llena resultados reales (jugadas pendientes de partidos ya jugados)
python pick_log.py cierre [YYYY-MM-DD]       # guarda la línea de cierre (correr cerca del tip-off; gasta créditos)
python pick_log.py resumen                   # acierto, ROI, Brier, calibración por tramo, por mercado y CLV
```

- Se guardan jugadas de jugadores y de partido (ganador, spread, total). Si vuelves a analizar un partido, la
  versión nueva reemplaza a la anterior mientras no tenga resultados.
- **Cada jugada guarda el tipo de juego y los factores activos** (`tipo_juego:playoffs`, `lesiones_equipo`,
  `onoff` y las notas `↳` del pick). `resumen` los desglosa: acierto vs probabilidad predicha **por tipo de
  juego** (cuando hay más de uno) y **por factor activo**. Así sabes si prender un interruptor de la sección 9
  realmente mejora la calibración antes de dejarlo fijo.
- **Migración automática.** Si ya tienes un `picks.db` de una versión anterior, la primera vez que se abre se le
  agregan las columnas `tipo_juego` y `factores` sin perder ningún registro. Los registros viejos cuentan como
  `regular` y sin factores. Conviene hacer una copia de `picks.db` antes de actualizar.
- **Mira primero la calibración:** cuando el modelo dice 60%, ¿acierta cerca del 60%? Es más informativa que el ROI
  al principio. El resumen te avisa si la muestra es pequeña.
- Una jugada de un jugador que no jugó se anula (`VOID`); un partido que no ha terminado queda pendiente.
- El CLV solo se calcula para jugadas de jugadores con línea de casino.
- Los resultados de jugadores se buscan en el historial de temporada regular y, si no está ahí, en el de
  playoffs.

## 7. Backtest (`backtest.py`)

Lo único que se puede validar sin cuotas:

```
python backtest.py                 # temporada pasada, 60 jugadores con más minutos
python backtest.py 2025-26 80      # temporada y número de jugadores
```

Para cada partido de esa temporada proyecta usando **solo los partidos anteriores** y compara con lo que pasó.
La primera corrida descarga ~2 historiales por jugador (varios minutos); después usa la caché. Responde:

1. **¿Se equivoca menos que un promedio simple?** Compara el error (MAE) con el promedio de los últimos 20 y 5
   juegos, por mercado: *gana*, *empata* o *es peor*. Lo razonable es ganar o empatar en la mayoría; un mercado
   que sale peor no merece tu confianza hasta entender por qué.
2. **¿Está calibrado?** Cuando dice 60%, ¿acierta ~60%? Lo ideal es una brecha media menor a ~3 puntos; más de ~6
   pide revisar la desviación o los ajustes (`parametros.py`).
3. **¿Tiene sesgo?** Un sesgo cercano a 0 es lo esperable; uno grande y sistemático indica un ajuste mal calibrado.

**Qué no mide:** no incluye lesiones ni límites de minutos conocidos en su momento, el ajuste por rival y ritmo
queda neutro (no hay ratings históricos por fecha), no separa por tipo de juego y **no mide ventaja contra el
mercado**. Un buen resultado aquí dice que la proyección es sensata, no que vaya a ganar dinero.

## 8. Arranque de temporada y qué esperar

**Los primeros días de partidos: verificar, no apostar.** Hay partes que solo se han probado con datos
sintéticos. Comprueba con datos reales:

1. `python odds_api.py VISITANTE LOCAL` encuentra el partido y lee total, spread y props (y cuántos créditos gasta).
2. `python main_engine.py hoy` termina sin errores y los jugadores se reconocen (el reporte dice cuántos analizó).
3. Al día siguiente, `python pick_log.py resultados` llena los marcadores y los resultados de jugadores.
4. Compara a mano una o dos jugadas con el partido real.

**Calendario realista**

| Cuándo | Qué pasa |
|---|---|
| Semanas 1–2 | El modelo mezcla datos de la temporada pasada con los primeros partidos; los ratings de equipo son del año pasado hasta ~8 juegos. Úsalo para registrar y verificar. |
| Semanas 3–6 | Ya hay una base de la temporada nueva (jugadores con ~10–15 partidos, equipos con 8+). Primera lectura de `resumen` cuando tengas ~100 picks resueltos (si salen ~5 jugadas por día de partidos, son unas 4 semanas). |
| ~200–300 picks | Primera decisión seria: ¿la calibración se parece a la realidad y el CLV no es sistemáticamente negativo? |
| Meses | El ROI casi no dice nada antes: con 400 apuestas su error típico ronda ±5 puntos, así que un +3% no se distingue de la suerte. |

**Sobre "cuándo va a brillar".** No hay garantía de que lo haga. Los mercados de props son bastante eficientes y el
modelo es sencillo. Hipótesis a comprobar con tu propio registro, no promesas: que haya valor sobre todo cuando
llegan noticias de lesiones o minutos antes de que Draftea ajuste sus líneas, y en mercados menos vigilados.
Si tras unos cientos de picks la calibración es buena y el CLV es positivo, hay algo que aprovechar; si no, se
ajusta o se descarta sin haber arriesgado de más. Hasta entonces, registra y apuesta poco o nada.

## 9. Cómo decide el motor

| Parámetro (`parametros.py`) | Valor | Qué controla |
|---|---|---|
| `PESO_MODELO` | 0.50 | Cuánto pesa el modelo frente a la probabilidad del mercado |
| `EDGE_MIN` | 0.03 | Ventaja mínima (3 puntos porcentuales) |
| `PROB_MIN` | 0.54 | Probabilidad final mínima en jugadas con precio |
| `EV_OBJETIVO_ESCALERA` | 0.05 | Valor esperado que se exige en la tabla de multiplicadores mínimos |
| `ESCALERA_PASOS` | −4 … +1 | Umbrales de la tabla, en pasos de ~sigma/4 desde la línea del casino (negativo = lado seguro) |
| `MARGEN_DRAFTEA_ESTIMADO` | 0.05 | Margen de la casa que se asume en umbrales de Draftea de un solo lado |
| `SIGMA_MARGEN` / `SIGMA_TOTAL` | 12.5 / 18.0 | Incertidumbre del margen y del total de un partido |
| `PROB_MIN_DRAFTEA`, `CONFIANZA_SIN_MERCADO` | 0.56 / 0.75 | Solo para líneas **sin** multiplicador |
| `VENTANA_PARTIDOS`, `MEDIA_VIDA_FORMA` | 40 / 10 | Cuántos partidos se miran y cuánto pesa la forma reciente |

- **Dos lados con precio** (casino; ganador, spread y total de Draftea): se quita el margen de la casa con ambos
  precios y se mezcla el modelo con esa probabilidad justa.
- **Umbral de un lado con multiplicador** (jugadores en Draftea): sin el lado contrario no se puede quitar el
  margen exacto, así que la ventaja se mide contra el punto de equilibrio real (`1 / multiplicador`).
- **Líneas sin multiplicador:** la probabilidad se encoge hacia 50% y se exige un umbral más alto.
- Los ajustes de la proyección (localía, descanso, blowout, faltas, rival, H2H, volumen) también están en
  `parametros.py`. Cámbialos solo con evidencia del registro o del backtest.

### Interruptores opcionales (apagados por defecto)

Estos factores son hipótesis razonables, **no están validados**. Se prenden de uno en uno en `parametros.py`;
cada jugada guarda qué factores estaban activos para que `pick_log.py resumen` te diga después si ayudan.

| Interruptor | Qué hace | Cómo validarlo |
|---|---|---|
| `USAR_CONTEXTO_TIPO_JUEGO` | En play-in y playoffs: titulares +4% / +7% de minutos, banca −10% / −20%, ritmo −1.5% / −3%, el blowout pesa 70% / 50%. Valores de partida (`CONTEXTO_TIPO`), no calibrados | Calcula la razón real con `fetch_data.razon_minutos_playoffs(ids, ["2023-24", "2024-25"])` y ajusta `CONTEXTO_TIPO["playoffs"]`. Luego `resumen` por tipo de juego |
| `USAR_LESIONES_EQUIPO` | Resta al equipo el impacto de sus OUT/QUESTIONABLE (proxy con Game Score por minuto, encogido; tope 5 pts por jugador y 8 por equipo) y empeora la defensa del rival lesionado | Compara a mano el total y el spread proyectados con y sin el interruptor en un día con lesiones; una estrella OUT suele valer 3–5 puntos de margen |
| `USAR_DESCANSO_VIAJE` | Resta al equipo: back-to-back 1.5 pts, 3.er partido en 4 noches 0.7, viaje (0.25 por 1000 km desde su partido anterior, desde 800 km, tope 1.0), rival con ≥2 días más de descanso 0.5 y altitud para el visitante en Denver/Utah (0.6 por km de altura). Tope 2.5 por equipo. Valores de partida, no calibrados | Compara a mano el total y el spread con y sin el interruptor en un partido con un back-to-back; cada pick guarda `descanso_viaje` |
| `USAR_DEFENSA_POSICION` | Multiplica la tasa por minuto del jugador según lo que su rival permite a su posición **menos** lo que ya explica su defensa general. Peso por muestra (`DPOS_C`), mitad de la diferencia (`DPOS_K`), tope ±4%, sin ajuste con menos de 300 minutos. Sensibilidad por mercado (`DPOS_SENS`): puntos y triples 1.0, asistencias 0.8, rebotes 0.6, robos y bloqueos 0 | Antes de activarlo, prueba una vez que `fetch_data.get_defensa_posicion(team_id, "2026-27")` devuelva minutos y totales razonables: se probó con datos sintéticos, no con la NBA real. En las primeras semanas casi no ajustará (poca muestra) |
| `USAR_ONOFF` | Cambia el proxy por el on/off de la NBA (`TeamPlayerOnOffSummary`), encogido por minutos (`ONOFF_C`) y a la mitad (`ONOFF_PESO`). Requiere `USAR_LESIONES_EQUIPO` | Primero verifica con datos reales que `fetch_data.get_onoff_equipo(team_id, season)` devuelve minutos y diferenciales razonables: esa parte solo se probó con datos sintéticos |

Detalles de descanso, viaje y posición:

- El descanso se calcula con el calendario real del equipo (`LeagueGameFinder`). Los husos horarios no se usan:
  solo distancia, descanso y altitud.
- Descanso/viaje se suman a la pérdida por lesiones para el **marcador**, pero **no** empeoran la defensa que
  enfrentan los jugadores del rival (eso solo lo hacen las lesiones).
- La NBA solo distingue **G, F y C**: un base y un escolta cuentan igual, y un jugador "G-F" se toma como G.
  Primera vez por partido: unas 9 llamadas a la NBA (6 del rival + 3 de referencia de la liga), luego caché de 24 h.
- La defensa por posición no hace nada si el roster no trae la posición del jugador o si la NBA no responde
  (el motor avisa y sigue sin ese ajuste).

Detalles de las lesiones de equipo:

- Un jugador cuyo último partido fue hace más de `LESION_DIAS_MAX` (14) días se ignora: su ausencia ya está
  reflejada en parte en los ratings de la temporada.
- `LESION_FRAC_OFENSIVA` (0.6) reparte la pérdida: 60% baja los puntos del propio equipo y 40% sube los del rival.
- Esto **no cambia** el reparto de volumen entre compañeros (que sigue aplicándose solo a Draftea).
- Los casinos ya descuentan lesiones conocidas, así que activar esto vuelve al modelo menos equivocado en
  total/spread, pero no garantiza ventaja contra el mercado.

## 10. Telegram (opcional)

```
python telegram_bot.py
```

1. Crea el bot con @BotFather y pon el token en `.env`.
2. Arranca el bot, mándale `/id`, copia el número a `TELEGRAM_CHAT_IDS` y reinícialo. Mientras esa lista esté
   vacía el bot solo responde `/id` (para que nadie más gaste tus créditos).
3. **El bot solo responde mientras `telegram_bot.py` esté corriendo.** Para usarlo sin tu laptop necesitas otra
   máquina siempre encendida; ten en cuenta que `stats.nba.com` suele bloquear IPs de servidores en la nube.

| Comando | Qué hace |
|---|---|
| `/cartelera [hoy]` | Lista los juegos (mañana por defecto); respondes con el número para analizarlo |
| `/lesion Nombre OUT\|QUESTIONABLE\|ACTIVE` | Actualiza el reporte de lesiones |
| `/minutos Nombre 16` (o `quitar`) | Límite de minutos |
| `/lesiones` · `/limpiar_lesiones` | Ver / borrar lesiones y límites |
| `/linea Nombre mercado valor [mult]` | Línea de jugador en Draftea (ej. `/linea Anthony Edwards pra 23.5 1.89`) |
| `/partido VIS LOC gana\|spread\|total valores…` | Línea de partido (ej. `/partido MIN IND total 237.5 1.90 1.90`) |
| `/lineas` · `/limpiar_lineas` | Ver / borrar líneas de Draftea |
| `/resultados [fecha]` · `/resumen` | Llena resultados reales / muestra el resumen |
| `/id` | Muestra tu chat id |

A diferencia de `capturar.py`, el bot **no** completa nombres abreviados: escribe el nombre completo.

## 11. Archivos

| Archivo | Qué hace |
|---|---|
| `main_engine.py` | Consola: cartelera, análisis y guardado de jugadas |
| `telegram_bot.py` | Bot de Telegram |
| `capturar.py` | Captura lesiones, minutos y líneas de Draftea desde la consola |
| `backtest.py` | Valida la proyección con una temporada pasada (sin cuotas) |
| `engine.py` | Orquesta el análisis y devuelve un diccionario (no imprime) |
| `contexto.py` | Detecta el tipo de juego (regular / play-in / playoffs) y calcula el impacto de lesiones de equipo |
| `viaje.py` | Descanso, viaje, 3 en 4 y altitud de cada equipo (coordenadas de las 30 arenas) |
| `defensa_posicion.py` | Ajuste por la posición del jugador (G/F/C), con encogimiento y sin doble conteo con DEF_RATING |
| `formato.py` | Convierte ese diccionario en texto (consola y Telegram) |
| `parametros.py` | Todos los umbrales, pesos e interruptores |
| `edge_model.py` | Probabilidades, margen de la casa, edge, EV, Kelly, umbrales y tabla de multiplicadores |
| `projection.py` | Proyección de jugador (minutos, tasas, ajustes y desviación) |
| `team_metrics.py` | Ratings de equipo, contexto de liga y proyección de marcador (con lesiones y ritmo por tipo de juego) |
| `odds_api.py` | The Odds API (props, total y spread; línea de consenso y precios) |
| `fetch_data.py` | Historiales de jugadores (temporada regular y playoffs), roster con posición, on/off, calendario de equipos, defensa por posición y resultados reales (con caché) |
| `daily_schedule.py` | Cartelera del día (con `gameId`) y marcadores finales |
| `injury_report.py` | Lesiones, lesionados por equipo y límites de minutos (`lesiones_del_dia.json`) |
| `lineas_draftea.py` | Líneas de Draftea de jugadores y de partido |
| `pick_log.py` | Registro SQLite (con migración), resultados, CLV, calibración y desglose por tipo de juego y factor |
| `utils.py` | Nombres normalizados y temporadas |
| `tests/test_modelo.py` | 96 pruebas sin internet (motor, proyección, registro, captura, backtest…) |
| `tests/test_contexto.py` | 28 pruebas del tipo de juego, lesiones de equipo, on/off, migración de `picks.db` y formato |
| `tests/test_viaje_posicion.py` | 28 pruebas de descanso/viaje/altitud, defensa por posición y su integración en el motor |

**Archivos que se crean al usarlo** (están en `.gitignore`): `lesiones_del_dia.json`, `draftea_lines.json`,
`draftea_partidos.json`, `picks.db`, `.cache/` (historiales y on/off descargados; bórrala para forzar datos
frescos).

## 12. Límites conocidos

- **Lesiones manuales:** no se leen solas del reporte oficial.
- **Líneas de Draftea manuales:** no hay forma automática de leerlas; por eso la tabla de multiplicadores mínimos.
- **Ganador de casino:** no se descarga (`h2h`); el ganador solo se evalúa con tus precios de Draftea.
- **Parlays:** la correlación entre piernas no se modela.
- **Inicio de temporada:** las primeras semanas mezclan datos de la temporada pasada; úsalo para registrar.
- **Tipo de juego y lesiones de equipo:** los multiplicadores son valores de partida, no calibrados, y el impacto
  de lesiones usa un proxy (o on/off, aún sin probar con datos reales). Por eso están apagados por defecto.
- **Descanso/viaje y defensa por posición:** también apagados por defecto, con valores de partida sin calibrar.
  La NBA solo separa posiciones en G/F/C, y los husos horarios no se modelan.
- **No modela todavía** árbitros, ni quién defiende a quién jugador por jugador.
- **Partes sin probar con datos reales:** la respuesta real de The Odds API con props, la lectura de marcadores
  finales, el on/off de la NBA, los logs de playoffs, el calendario (`LeagueGameFinder`) y la defensa por posición
(`LeagueDashPlayerStats` con filtro de rival y posición). Verifícalas en los primeros días (sección 8).
- **Créditos:** cada análisis gasta créditos de The Odds API (unos 8 por partido: 6 mercados de jugador + total +
  spread). Revisa los de tu plan.
- **Un resultado no valida ni descarta el modelo.** La desviación típica de un partido de NBA ronda los 12–13
  puntos: un favorito por 3 puntos pierde ~4 de cada 10 partidos.

## 13. Solución de problemas

| Síntoma | Causa probable |
|---|---|
| `ModuleNotFoundError` | Estás en la carpeta equivocada (o falta un archivo del proyecto, por ejemplo `contexto.py`) |
| `AttributeError: ... no attribute ...` | Mezclaste archivos de versiones distintas: reinstala desde el zip completo y conserva solo tu `.env` |
| `Ran N tests` con N distinto de 152 | La carpeta `tests` o algún módulo es de otra versión |
| `Error de The Odds API (401)` | Clave inválida o `.env` mal escrito |
| `The Odds API aún no tiene el partido` | Aún no hay cuotas publicadas; el resto sigue funcionando |
| "No había líneas que analizar" | Sin líneas de casino ni de Draftea capturadas para ese partido |
| `0 jugadores analizados` | Ningún jugador tiene línea, o los nombres capturados no coinciden con el roster |
| No aparece ⚕️ LESIONES | El reporte estaba vacío **en la carpeta desde la que corriste** |
| Aviso "No se pudo detectar el tipo de juego" | El partido no trae `gameId` (¿`daily_schedule.py` de otra versión?): usa `TIPO_JUEGO=playoffs` (o `play-in`) |
| Aviso "No se pudo calcular descanso y viaje" | La NBA bloqueó `LeagueGameFinder`: reintenta o apaga `USAR_DESCANSO_VIAJE`; el análisis sigue sin ese ajuste |
| Aviso "Defensa por posición de X no disponible" | La NBA bloqueó o cambió el endpoint: reintenta o apaga `USAR_DEFENSA_POSICION` |
| "On/off de X no disponible" | La NBA bloqueó o cambió el endpoint: el motor usa el proxy; reintenta o apaga `USAR_ONOFF` |
| "No hay juegos para esta fecha" | Revisa la fecha (hora del este) o usa una explícita |
| `backtest.py` falla al descargar | Sin internet, o `nba_api` bloqueó la petición: espera unos minutos y reintenta (lo ya descargado queda en caché) |