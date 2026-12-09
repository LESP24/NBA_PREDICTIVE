from formato import _formatea_estres, _linea_pick

# Create a pick with stress fields (like what engine.py now sets)
pick_with_estres = {
    "jugador": "Home Scorer",
    "mercado_nombre": "Puntos",
    "direccion": "OVER",
    "linea": 22.5,
    "proyeccion": 20.0,
    "minutos_proy": 30.0,
    "prob_final": 0.65,
    "ev": 0.05,
    "precio": 1.50,
    "edge": 0.05,
    "flags": None,
    "escalera": [],
    "min_estres": 35,
    "p_estres": 0.58,
    "p_calibrada": 0.65,
    "motivos_filtro": ["some reason"],
}

pick_without_estres = {
    "jugador": "Home Scorer",
    "mercado_nombre": "Puntos",
    "direccion": "OVER",
    "linea": 22.5,
    "proyeccion": 20.0,
    "minutos_proy": 30.0,
    "prob_final": 0.65,
    "ev": 0.05,
    "precio": 1.50,
    "edge": 0.05,
    "flags": None,
    "escalera": [],
    # No stress fields
}

print("=== Pick WITH stress fields ===")
print(_linea_pick(pick_with_estres))
print()

print("=== Pick WITHOUT stress fields ===")
print(_linea_pick(pick_without_estres))