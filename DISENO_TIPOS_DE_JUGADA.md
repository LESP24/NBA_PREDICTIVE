# Punto 11 — Tipos de jugada (pick and roll, aislamiento, posteo): solo diseño

No hay nada implementado. Esto dice qué datos gratuitos existen, qué haría falta y cómo entraría sin romper las reglas
del bloque 4 (etiqueta primero, probabilidad después de 50+ picks con ROI positivo en dos periodos).

> **Aviso:** no pude consultar estas fuentes desde donde preparé los cambios (sin red). Los nombres de endpoints y
> campos salen de lo que conozco de `nba_api` y hay que **verificarlos con una llamada real** antes de construir nada.

## Datos públicos gratuitos
| Fuente | Qué da | Límites |
|---|---|---|
| `nba_api` → endpoint `SynergyPlayTypes` (stats.nba.com) | Por equipo **y** por jugador: posesiones, puntos por posesión (PPP), % de tiro y frecuencia en Isolation, Transition, PRBallHandler, PRRollman, Postup, Spotup, Handoff, Cut, OffScreen, Putbacks. Con `type_grouping` ofensivo o defensivo (cómo defiende el rival cada tipo). | No oficial: puede cambiar o bloquear; límite de peticiones; a veces bloquea IPs de nube (en tu PC con Windows suele andar). Es agregado de temporada, no por partido. |
| `nba_api` → `LeagueDashPtDefend`, `LeagueDashPlayerPtShot`, `ShotChartDetail` | Defensa por categoría (2P, 3P, menos de 6 pies) y tiros por zona y distancia del defensor. | Mismo tipo de límites. |
| `nba_api` → `LeagueSeasonMatchups` / `MatchupsRollup` | Quién defendió a quién y cuántas posesiones. Es la base del **punto 12** (defensor específico). | Muestra pequeña por pareja. |
| Basketball-Reference / Cleaning the Glass | Resúmenes por posición y de ritmo. | No tienen tipos de jugada (algunos datos de CtG son de pago). |
| Synergy / Second Spectrum directo | Los datos completos. | De pago: fuera de alcance. |

## Qué haría falta
1. Un módulo de descarga con caché diaria (patrón de `fetch_data.py`): una llamada por equipo ofensivo y defensivo, y una por
   jugador solo cuando tenga línea ese día. Costo: ~60 llamadas el primer día, pocas después.
2. Un cruce "jugador × tipo de jugada que más usa" contra "rival × cómo defiende ese tipo" (PPP permitido frente a la liga,
   con puesto 1–30, igual que `team_metrics.perfil_equipo`).
3. Umbrales de muestra mínima (por ejemplo 100 posesiones del jugador y 300 del rival en ese tipo) para no etiquetar con ruido.
4. Columnas nuevas en `picks` (ALTER TABLE ADD COLUMN, como las demás): `jugada_principal`, `jugada_pct`,
   `rival_ppp_jugada`, `rival_ppp_rank`; y etiquetas `jugada_a_favor` / `jugada_en_contra` dentro de `razon_pick`.
5. Interruptor en `parametros.py` y, como todo el bloque 3, **solo etiqueta** hasta que `reglas_etiquetas.py` diga que cumple.

## Riesgos
- Es dato de temporada completa: no captura un cambio reciente de esquema ni lesiones.
- La relación entre "el rival defiende mal el pick and roll" y el mercado de un jugador concreto es indirecta: muchas
  etiquetas parecen buenas y no aguantan los dos periodos. Por eso entra al final de la fila (regla 16, una variable a la vez).
- La alineación con tipos de jugada y la del defensor específico se pueden hacer juntas, pero conviene medirlas por separado.
