"""
Reporte de lesiones del día, guardado en lesiones_del_dia.json (editable a mano o con
/lesion desde Telegram). Ya no hay datos de ejemplo en el código: un reporte viejo
produciría picks basados en información falsa.

El reparto del volumen liberado lo hace engine.py con datos reales (proporcional a los
tíros recientes de los compañeros), así que no hace falta mantener una matriz de suplentes.
"""
import difflib
import json
import logging
import os
import re
from datetime import datetime

from utils import normalizar_nombre

ARCHIVO = os.getenv("LESIONES_ARCHIVO", "lesiones_del_dia.json")
ESTATUS_VALIDOS = ("OUT", "QUESTIONABLE", "ACTIVE")

# OUT libera todo su volumen; QUESTIONABLE solo la mitad (puede jugar)
PESO_VOLUMEN = {"OUT": 1.0, "QUESTIONABLE": 0.5}

# Alias: estatus escritos a mano se normalizan aquí
ALIAS_ESTATUS = {"DOUBTFUL": "OUT", "PROBABLE": "ACTIVE"}

# ---------------------------------------------------------------------------
# MAPA CACHEADO DE JUGADORES ACTIVOS (sin red)
# ---------------------------------------------------------------------------
_mapa_activos_cache = None


def _obtener_mapa_activos():
    """Devuelve {normalizar_nombre(full_name): full_name} desde nba_api, cacheado."""
    global _mapa_activos_cache
    if _mapa_activos_cache is not None:
        return _mapa_activos_cache
    try:
        from nba_api.stats.static import players
        activos = players.get_active_players()
        _mapa_activos_cache = {normalizar_nombre(p["full_name"]): p["full_name"] for p in activos}
        return _mapa_activos_cache
    except (ImportError, KeyError, TypeError, OSError) as e:
        # No se guarda el fallo en la caché: el siguiente llamado vuelve a intentarlo.
        logging.getLogger(__name__).warning("Lista de jugadores activos no disponible (%s: %s); "
                                            "los nombres del reporte quedan sin verificar.", type(e).__name__, e)
        return {}


def _max_severe(a, b):
    """Devuelve el estatus más grave: OUT > QUESTIONABLE > ACTIVE."""
    orden = {"OUT": 3, "QUESTIONABLE": 2, "ACTIVE": 1}
    return a if orden.get(a, 0) >= orden.get(b, 0) else b


def _preparar_nombre(nombre):
    """
    Arregla escrituras comunes ANTES de normalizar:
    - 'Marshall, Naji' -> 'Naji Marshall'; 'Jimmy Butler, III' -> 'Jimmy Butler'
    - 'N.Marshall' -> 'N Marshall' (inicial pegada al apellido)
    """
    texto = str(nombre).strip()
    if "," in texto:
        partes = [p.strip() for p in texto.split(",")]
        partes = [p for p in partes if normalizar_nombre(p)]  # descarta sufijos sueltos
        texto = f"{partes[1]} {partes[0]}" if len(partes) == 2 else " ".join(partes)
    return re.sub(r"\b([^\W\d_])\.(?=[^\W\d_]{2,})", r"\1 ", texto)


def _sugerir(clave, mapa_activos):
    """
    Claves de jugadores parecidas (apellido solo o errata). Son SOLO sugerencias:
    nunca se aplican al reporte, solo se muestran para que las corrijas tú.
    """
    sugeridos = []
    partes = clave.split()
    if len(partes) == 1:
        sugeridos += [k for k in mapa_activos if k.split()[-1:] == partes]
    for k in difflib.get_close_matches(clave, list(mapa_activos), n=3, cutoff=0.85):
        if k not in sugeridos:
            sugeridos.append(k)
    return sugeridos[:5]


def _resolver_estado_nombre(nombre, mapa_activos):
    """
    Intenta resolver un nombre abreviado del reporte a su clave normalizada.

    Devuelve (estado, clave_normalizada, nombre_candidato, candidatos) donde:
    - estado: 'EXACTO', 'RESUELTO', 'AMBIGUO', 'SIN_COINCIDENCIA', 'SIN_LISTA'
    - clave_normalizada: la clave que se usaría en el reporte (normalizada o original)
    - nombre_candidato: nombre completo si se resolvió a uno solo
    - candidatos: claves candidatas. En AMBIGUO son los posibles jugadores; en
      SIN_COINCIDENCIA son solo sugerencias (apellido solo, erratas) y NUNCA se aplican.
    """
    if not mapa_activos:
        return "SIN_LISTA", normalizar_nombre(nombre), nombre, []

    clave = normalizar_nombre(_preparar_nombre(nombre))

    # Regla 1: Nombre exacto en la lista
    if clave in mapa_activos:
        return "EXACTO", clave, nombre, []

    # Regla 2: Primer token con UNA sola letra y al menos dos tokens
    partes = clave.split()
    if len(partes) >= 2 and len(partes[0]) == 1:
        inicial = partes[0]
        apellido = partes[-1]
        candidatos_keys = []   # claves normalizadas que coinciden
        candidatos_full = []     # nombres completos desde nba_api
        for k, full in mapa_activos.items():
            k_partes = k.split()
            if len(k_partes) >= 2 and k_partes[-1] == apellido and k_partes[0].startswith(inicial):
                candidatos_keys.append(k)
                candidatos_full.append(full)

        if len(candidatos_keys) == 1:
            return "RESUELTO", candidatos_keys[0], candidatos_full[0], []
        elif len(candidatos_keys) >= 2:
            return "AMBIGUO", clave, None, candidatos_keys
        else:
            return "SIN_COINCIDENCIA", clave, nombre, _sugerir(clave, mapa_activos)

    # Regla 3: Cualquier otro nombre que no esté en la lista -> SIN_COINCIDENCIA
    # (con sugerencias; la clave NO cambia, así que la sugerencia no se aplica sola)
    return "SIN_COINCIDENCIA", clave, nombre, _sugerir(clave, mapa_activos)


# ---------------------------------------------------------------------------
# REGISTRO DE RESOLUCIONES DEL ULTIMO LLAMADO A cargar_reporte()
# ---------------------------------------------------------------------------
_ultimas_resoluciones = []


def resumen_resoluciones():
    """Devuelve registro de resoluciones del ultimo llamado a cargar_reporte.

    Devuelve lista de tuplas: (nombre_original, estatus, estado, clave, nombre_resuelto, candidatos)
    """
    return list(_ultimas_resoluciones)


def _vacio():
    return {"actualizado": None, "reportes": {}, "minutos": {}}


def _leer():
    if not os.path.exists(ARCHIVO):
        return _vacio()
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            datos = json.load(f)
        if not isinstance(datos, dict):
            return _vacio()
        datos.setdefault("reportes", {})
        datos.setdefault("minutos", {})
        datos.setdefault("actualizado", None)
        return datos
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return _vacio()


def _guardar(datos):
    datos["actualizado"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    tmp = ARCHIVO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ARCHIVO)


def cargar_reporte():
    """
    Devuelve ({nombre_normalizado: estatus}, fecha_de_actualizacion | None).

    Aplica la resolucion de nombres al reporte. Si dos entradas terminan en la misma
    clave con estatus distintos, se queda el mas grave (OUT sobre QUESTIONABLE).
    """
    global _ultimas_resoluciones

    # Leer el archivo raw para detectar estructuras inesperadas
    # (archivo inexistente y JSON inválido quedan a cargo de _leer()
    #  que no emite warning, según la regla "no cambian")
    archivo_existe = os.path.exists(ARCHIVO)
    datos = _leer()

    if not archivo_existe:
        # File missing: ya no hace warning, retorna como siempre
        pass
    else:
        # Intentar detectar si el JSON es "plano" sin la estructura esperada
        try:
            with open(ARCHIVO, encoding="utf-8") as f:
                raw = f.read()
            # Intentar hacer parse simple para verificar estructura
            if not raw.strip():
                # Archivo vacío o solo whitespace - JSON inválido efectivo
                pass
            else:
                # Intentar parsear para ver si es JSON válido pero con forma rara
                import json as _json
                try:
                    parsed = _json.loads(raw)
                except _json.JSONDecodeError:
                    # JSON inválido efectivo - no warning, lo maneja _leer()
                    pass
                else:
                    # JSON válido: verificar que tenga la forma esperada
                    reportes_esperados = (
                        isinstance(parsed, dict)
                        and isinstance(parsed.get("reportes"), dict)
                    )
                    if not reportes_esperados:
                        logging.warning(
                            "Archivo de lesiones %s: JSON válido pero la clave "
                            "'reportes' no es un diccionario o está ausente",
                            ARCHIVO
                        )
                        # Asegurar que datos['reportes'] sea un dict para no crashear después
                        datos["reportes"] = {}
        except (OSError, UnicodeDecodeError):
            pass

    # Un estatus que no es texto (null, número, lista) no se puede interpretar:
    # se avisa y esa entrada se omite, para que no lance AttributeError después.
    reportes_validos = {}
    for n, e in datos["reportes"].items():
        if not isinstance(e, str):
            logging.warning(
                "Reporte de lesiones: estatus no es texto para %r (%r); se omite esa entrada.",
                n, e
            )
            continue
        normalizado = e.strip().upper()
        normalizado = ALIAS_ESTATUS.get(normalizado, normalizado)
        if normalizado not in ESTATUS_VALIDOS:
            logging.warning(
                "Reporte de lesiones: estatus desconocido para %r (%r); se omite esa entrada.",
                n, e
            )
            continue
        reportes_validos[n] = normalizado
    datos["reportes"] = reportes_validos

    mapa_activos = _obtener_mapa_activos()

    if mapa_activos == {}:
        # Lista de activos no disponible -> SIN_LISTA, reporte como antes
        reporte = {normalizar_nombre(n): e for n, e in datos["reportes"].items()}
        _ultimas_resoluciones = [
            (n, e, "SIN_LISTA", normalizar_nombre(n), n, [])
            for n, e in datos["reportes"].items()
        ]
        return reporte, datos["actualizado"]

    resoluciones = []
    reporte = {}

    for nombre, estatus in datos["reportes"].items():
        # Limpiar espacios y pasar a mayúsculas, luego aplicar alias
        estatus = estatus.strip().upper()
        estatus = ALIAS_ESTATUS.get(estatus, estatus)

        estado, clave_resuelta, nombre_resuelto, candidatos = _resolver_estado_nombre(
            nombre, mapa_activos
        )

        resoluciones.append((nombre, estatus, estado, clave_resuelta, nombre_resuelto, candidatos))

        # Aplicar a reporte, resolviendo colisiones con el estatus más grave
        if clave_resuelta in reporte:
            reporte[clave_resuelta] = _max_severe(reporte[clave_resuelta], estatus)
        else:
            reporte[clave_resuelta] = estatus

    _ultimas_resoluciones = resoluciones
    return reporte, datos["actualizado"]


def listar_reporte():
    """{nombre_original: estatus} para mostrarlo al usuario."""
    return dict(_leer()["reportes"])


def set_injury_status(nombre, estatus):
    estatus = estatus.upper()
    estatus = ALIAS_ESTATUS.get(estatus, estatus)
    if estatus not in ESTATUS_VALIDOS:
        raise ValueError(f"Estatus inválido: {estatus}. Usa OUT, QUESTIONABLE o ACTIVE.")

    datos = _leer()
    clave = normalizar_nombre(_preparar_nombre(nombre))
    mapa_activos = _obtener_mapa_activos()

    def _es_misma_entrada(n):
        if normalizar_nombre(_preparar_nombre(n)) == clave:
            return True
        # Entrada abreviada vieja ("N. Marshall") que se resuelve a este jugador
        estado, clave_resuelta, _, _ = _resolver_estado_nombre(n, mapa_activos)
        return estado == "RESUELTO" and clave_resuelta == clave

    datos["reportes"] = {n: e for n, e in datos["reportes"].items() if not _es_misma_entrada(n)}
    if estatus != "ACTIVE":
        datos["reportes"][nombre] = estatus
    _guardar(datos)


def limpiar_reporte():
    """Borra lesiones Y límites de minutos."""
    _guardar({"reportes": {}, "minutos": {}})


# ---------------------------------------------------------------------------
# LÍMITES DE MINUTOS (restricciones conocidas: regreso de lesión, etc.)
# ---------------------------------------------------------------------------
def set_limite_minutos(nombre, minutos):
    """minutos=None quita el límite."""
    datos = _leer()
    clave = normalizar_nombre(nombre)
    datos["minutos"] = {n: m for n, m in datos["minutos"].items() if normalizar_nombre(n) != clave}
    if minutos is not None:
        minutos = float(minutos)
        if not 0 < minutos <= 48:
            raise ValueError("Los minutos deben estar entre 0 y 48.")
        datos["minutos"][nombre] = minutos
    _guardar(datos)


def cargar_limites():
    """{nombre_normalizado: minutos_maximos}"""
    return {normalizar_nombre(n): m for n, m in _leer()["minutos"].items()}


def listar_limites():
    return dict(_leer()["minutos"])


def check_injury_status(player_name, reporte):
    """'OUT', 'QUESTIONABLE' o 'ACTIVE' (si no aparece en el reporte)."""
    return reporte.get(normalizar_nombre(player_name), "ACTIVE")


def peso_volumen(estatus):
    return PESO_VOLUMEN.get(estatus, 0.0)


# ---------------------------------------------------------------------------
# LESIONES POR EQUIPO
# ---------------------------------------------------------------------------
def lesionados_del_roster(roster, reporte):
    """
    roster: lista de {"nombre": ...} (fetch_data.get_team_roster).
    Devuelve [(nombre, estatus)] solo de quienes figuran OUT/QUESTIONABLE en el reporte.
    """
    salida = []
    for j in roster:
        estatus = check_injury_status(j["nombre"], reporte)
        if estatus != "ACTIVE":
            salida.append((j["nombre"], estatus))
    return salida