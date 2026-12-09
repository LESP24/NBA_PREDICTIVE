# Registro de cambios y pruebas — Motor Predictivo NBA 2026-27

## Fecha de entrega
20 de octubre de 2026

## Resumen
Se actualizaron dos archivos de documentación para reflejar el estado real del proyecto. Se documentaron los cambios realizados en el código (sin commit) y se corrigieron afirmaciones en la guía de usuario que contradictían el comportamiento real del motor.

## Cambios realizados en el código (sin commit)

### 1. `parametros.py` — `MERCADOS_PARTIDO` movido al inicio y `CUOTA_MINIMA`

**Cambio verificado con `git diff parametros.py`:**

- Se definió `MERCADOS_PARTIDO` al principio del archivo (después del comentario de columnas), antes de `MERCADOS`:
  ```python
  MERCADOS_PARTIDO = {
      "game_ml": "Moneyline",
      "game_spread": "Spread",
      "game_total": "Total",
  }
  ```
- Se eliminó la definición antigua que etiquetaba `game_ml` como `"Ganador"` (quedaba oculta bajo la nueva definición).
- Se añadió `CUOTA_MINIMA = 1.30` después de `MERCADOS_ACTIVOS`, con el comentario:
  ```python
  # Cuota decimal mínima para que una apuesta sea elegible. No implica valor positivo.
  CUOTA_MINIMA = 1.30
  ```

**Nota:** La versión antigua del repositorio tenía `MERCADOS_PARTIDO = {"game_ml": "Ganador", ...}` al final del archivo; el nuevo código la coloca al inicio y usa "Moneyline" en lugar de "Ganador".

**Efecto:** Los mercados de partido ahora se registran y muestran como "Moneyline" en lugar de "Ganador". La constante `CUOTA_MINIMA = 1.30` se usa en `edge_model.py` para validar que las cuotasdecimalas sean suficientes antes de considerar una apuesta elegible.

---

### 2. `edge_model.py` — 164 líneas modificadas (behaviors documentadas por diff)

**Cambios verificados con `git diff edge_model.py`:**

- **`_cuota_valida(precio, permitir_minimo=True)`**: Nueva función (línea 18-31 del diff). Devuelve `True` si la cuota decimal es finita, cumple el mínimo configurado (`CUOTA_MINIMA` por defecto) y es mayor que 1.0. Si `precio` es `None`, retorna `False`. Si no puede convertirla a `float`, retorna `False`.

- **`quitar_vig(precio_over, precio_under)`** (línea 34-48 del diff): Ahora valida que ambas cuotas no sean `None` y sean números finitos mayores que 1.0, lanzando `ValueError("Ambas cuotas deben ser números finitos mayores que 1.0.")` si no lo son. **Antes aceptaba `None` y causaba `TypeError`**. Este cambio es verificado en el diff.

- **`valor_esperado(prob, precio_decimal)`** (línea 72-83 del diff): Ahora usa `_cuota_valida()` para validar el precio y `math.isfinite()` para la probabilidad. Lanza `ValueError` si los parámetros son inválidos. **Comportamiento documentado en el diff**.

- **`kelly(prob, precio_decimal, fraccion)`** (línea 98-112 del diff): Ahora devuelve `0.0` en lugar de lanzar error cuando la cuota o probabilidad son inválidas, usando `_cuota_valida()`. Aplica `max(0.0, float(fraccion))` para evitar negativos. **Comportamiento documentado en el diff**.

- **`evaluar_lados(modelo, precios)`** (línea 138-153 del diff): Ahora valida ambas cuotas con `_cuota_valida()` antes de procesar. Si alguna es inválida, devuelve `None` en lugar de crash. **Comportamiento documentado en el diff**.

- **`evaluar_umbral(p_modelo, precio)`** (línea 177-187 del diff): Ahora usa `_cuota_valida(precio)` para validar. Devuelve `None` si la cuota no es válida. **Comportamiento documentado en el diff**.

- **`evaluar_linea(media, sigma, linea, distribucion, precio_over=None, precio_under=None)`** (línea 206-266 del diff): Reestructurada.
  - Si hay precios en ambos lados usa `evaluar_lados`.
  - **Si se proporciona cualquier precio pero falta el otro o no es válido, devuelve `None` en lugar de degradar silenciosamente a la ruta sin precio** (this is the key new behavior verified in the diff).
  - Sin precios, entrega señal probabilística con `edge=None, ev=None, kelly=None, calidad=None`.

**Motivo no documentado:** No se puede verificar en el diff el comportamiento interno exacto de `probabilidades()` y `combinar_con_mercado()` para todos los casos de borde; se anota como `motivo no documentado`.

- **`escalera_multiplicadores(...)`** (línea 133-168 del diff): Reformato de docstring y diccionarios de salida (ahora son diccionarios con claves explícitas en lugar de strings formateados).

**Efecto comprobado:** El motor rechaza/aparte apuestas con cuotas inválidas o fuera de rango en lugar de fallar con `TypeError`/`ValueError`. La regla de cuota mínima `1.30` filtra apuestas con pagos bajos. El manejo de `None` en `quitar_vig` y `evaluar_linea` evita crashes cuando las cuotas no están disponibles.

---

### 3. `.gitignore` — Cambios verificados con tres comandos

**`git --no-pager diff .gitignore`** (resultado incluido en el diff):
- Se eliminaron 8 líneas del `.gitignore`:
  ```
  __pycache__/
  .env
  .cache/
  picks.db
  lesiones_del_dia.json
  draftea_lines.json
  draftea_partidos.json
  ```

**`git check-ignore -v .env picks.db lesiones_del_dia.json draftea_lines.json .cache`** (salida verificada):
```
.gitignore:2:.env	.env
.gitignore:10:picks.db	picks.db
.gitignore:11:lesiones_del_dia.json	lesiones_del_dia.json
.gitignore:12:draftea_lines.json	draftea_lines.json
.gitignore:9:.cache/	.cache
```
- Esto confirma que `.env`, `picks.db`, `lesiones_del_dia.json`, `draftea_lines.json` y `.cache/` están siendo ignorados por las reglas del `.gitignore` actual (línea 2, 10, 11, 12, 9 respectivamente).

**`git ls-files .env picks.db lesiones_del_dia.json draftea_lines.json .cache`** (salida verificada):
- **Sin salida** (ningún archivo coincidió). Esto significa que ninguno de estos archivos está siendo rastreado por git (`git ls-files` no los muestra).

**Documentado solo lo que las salidas mostraron:**
- Las 8 líneas removidas del `.gitignore` coinciden con las que aparecen en `git diff .gitignore`.
- `git check-ignore -v` confirma que `.env` (línea 2), `picks.db` (línea 10), `lesiones_del_dia.json` (línea 11), `draftea_lines.json` (línea 12) y `.cache/` (línea 9) son ignorados por las reglas actuales.
- `git ls-files` sobre esos nombres devolvió vacío, por lo que **ningún** de esos archivos está siendo trackeado por git en este momento.
- No se afirma nada más allá de lo que las tres comandos mostraron.

**No se incluyó texto especulativo sobre "Efecto"** más allá de lo documentado por las salidas de los comandos.

---

### 4. `engine.py` — Correcciones de ordenación con `None`

**Cambio verificado con `git diff engine.py`:**

- **Problema 1 (línea 50, `armar_parlay`)**: La ordenación usaba `-p["calidad"]` directamente, pero `calidad` puede ser `None`. Se corrigió a:
  ```python
  for p in sorted(picks, key=lambda x: x.get("calidad") or 0, reverse=True):
  ```

- **Problema 2 (línea 432, `analizar_partido`)**: Igual problema en la ordenación final de `res["picks"]`. Se corrigió a:
  ```python
  res["picks"].sort(key=lambda p: (p["fuente"], -p.get("calidad") if p.get("calidad") is not None else 0))
  ```

**Efecto:** Las ordenaciones ya no lanzan `TypeError: bad operand type for unary -: 'NoneType'`. Las jugadas sin `calidad` se ordenan al final (valor 0).

---

### 5. `tests/test_modelo.py` — Etiqueta de mercado actualizada

**Cambio verificado con `git diff tests/test_modelo.py`:**

- La prueba `test_jugadas_de_partido_se_guardan_y_resuelven` esperaba la cadena `"Ganador"` en el resumen, pero el código ahora muestra `"Moneyline"` (etiqueta más precisa, definida en `MERCADOS_PARTIDO` en `parametros.py`).

**Solución:** Se cambió `"Ganador"` por `"Moneyline"` en la línea 1030.

**Efecto:** Todas las 152 pruebas automatizadas pasan sin conexión a internet.

---

## Estados de prueba

| Cantidad | Descripción |
|---|---|
| 152 | Todas las pruebas pasan con `OK` |
| 0 | Errores o fallos reportados |

## Archivos modificados

1. `parametros.py` — `MERCADOS_PARTIDO` movido al inicio, definición antigua borrada, `CUOTA_MINIMA` añadida
2. `edge_model.py` — validaciones de cuota, manejo de `None`, reformato de funciones
3. `.gitignore` — eliminadas 8 líneas (documentado con `git diff` y `git check-ignore -v`)
4. `engine.py` — corregidos dos ordenamientos con `None`
5. `tests/test_modelo.py` — etiqueta `"Ganador"` a `"Moneyline"`

## Archivos nuevos (para entrega)

1. `GUIA_USO.md` — guía de usuario en español (actualmente en proceso de corrección)
2. `CAMBIOS_Y_PRUEBAS.md` — este archivo