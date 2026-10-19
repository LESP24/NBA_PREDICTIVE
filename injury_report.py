"""
Reporte de lesiones del día, guardado en lesiones_del_dia.json (editable a mano o con
/lesion desde Telegram). Ya no hay datos de ejemplo en el código: un reporte viejo
produciría picks basados en información falsa.

El reparto del volumen liberado lo hace engine.py con datos reales (proporcional a los
tiros recientes de los compañeros), así que no hace falta mantener una matriz de suplentes.
"""
import json
import os
from datetime import datetime

from utils import normalizar_nombre

ARCHIVO = os.getenv("LESIONES_ARCHIVO", "lesiones_del_dia.json")
ESTATUS_VALIDOS = ("OUT", "QUESTIONABLE", "ACTIVE")

# OUT libera todo su volumen; QUESTIONABLE solo la mitad (puede jugar)
PESO_VOLUMEN = {"OUT": 1.0, "QUESTIONABLE": 0.5}


def _vacio():
    return {"actualizado": None, "reportes": {}, "minutos": {}}


def _leer():
    if not os.path.exists(ARCHIVO):
        return _vacio()
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            datos = json.load(f)
        datos.setdefault("reportes", {})
        datos.setdefault("minutos", {})
        return datos
    except (json.JSONDecodeError, OSError):
        return _vacio()


def _guardar(datos):
    datos["actualizado"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    tmp = ARCHIVO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ARCHIVO)


def cargar_reporte():
    """Devuelve ({nombre_normalizado: estatus}, fecha_de_actualizacion | None)."""
    datos = _leer()
    reporte = {normalizar_nombre(n): e for n, e in datos["reportes"].items()}
    return reporte, datos["actualizado"]


def listar_reporte():
    """{nombre_original: estatus} para mostrarlo al usuario."""
    return dict(_leer()["reportes"])


def set_injury_status(nombre, estatus):
    estatus = estatus.upper()
    if estatus not in ESTATUS_VALIDOS:
        raise ValueError(f"Estatus inválido: {estatus}. Usa OUT, QUESTIONABLE o ACTIVE.")

    datos = _leer()
    clave = normalizar_nombre(nombre)
    datos["reportes"] = {n: e for n, e in datos["reportes"].items() if normalizar_nombre(n) != clave}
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