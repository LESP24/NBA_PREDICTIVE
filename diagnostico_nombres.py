"""
Diagnostico de nombres del reporte de lesiones. SOLO LECTURA.

Uso:  python diagnostico_nombres.py [archivo_json]
Sin argumento usa C:\\tmp\\lesiones_20261023.json y, si no existe, la lista
incrustada con los 54 nombres del 23-oct-2026.
No modifica ningun archivo y no hace llamadas de red.
"""
import json
import os
import sys

sys.path.insert(0, ".")
from utils import normalizar_nombre

COPIA = r"C:\tmp\lesiones_20261023.json"

INCRUSTADO = """
J. Howard|OUT
S. Aldama|OUT
T. Biberovic|OUT
D. Lively|OUT
C. Martin|OUT
A. Nesmith|QUESTIONABLE
B. Sheppard|QUESTIONABLE
J. Furphy|OUT
T. McConnell|OUT
D. DiVincenzo|OUT
A. Black|OUT
J. Isaac|OUT
I. Nelson|OUT
Noah Penda|OUT
N. Bittle|OUT
F. Okpara|QUESTIONABLE
A. Dybantsa|OUT
T. Vukcevic|OUT
J. Watkins|OUT
M. Gueye|OUT
K. Boswell|OUT
K. Knueppel|OUT
Coby White|OUT
G. Williams|OUT
T. Prince|PROBABLE
S. Adams|QUESTIONABLE
R. Sheppard|QUESTIONABLE
D. Fox|QUESTIONABLE
K. Johnson|QUESTIONABLE
T. Harris|OUT
J. Quaintance|OUT
T. Bradley|QUESTIONABLE
J. Nurkic|OUT
I. Stewart|QUESTIONABLE
C. Coward|DOUBTFUL
R. Saunders|OUT
C. Bassey|QUESTIONABLE
B. Podziemski|QUESTIONABLE
J. Butler|OUT
M. Moody|OUT
K. Porzingis|OUT
B. Beal|OUT
B. Ingram|OUT
J. Miller|OUT
Y. Niederhauser|OUT
Max Strus|OUT
J. LaRavia|QUESTIONABLE
C. Carr|OUT
A. Thiero|OUT
B. Carlson|OUT
S. Sharpe|OUT
C. Youngblood|OUT
D. Cardwell|OUT
M. Raynaud|OUT
"""


def cargar_reportes():
    ruta = sys.argv[1] if len(sys.argv) > 1 else COPIA
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            datos = json.load(f)
        reportes = datos["reportes"] if "reportes" in datos else datos
        return reportes, "archivo " + ruta
    if len(sys.argv) > 1:
        print("No existe el archivo: " + ruta)
        sys.exit(1)
    reportes = {}
    for linea in INCRUSTADO.strip().splitlines():
        nombre, estatus = linea.split("|")
        reportes[nombre] = estatus
    return reportes, "lista incrustada del 23-oct (no existe " + COPIA + ")"


def cargar_activos():
    from nba_api.stats.static import players
    return [(p["full_name"], normalizar_nombre(p["full_name"]))
            for p in players.get_active_players()]


def clasificar(nombre, activos):
    clave = normalizar_nombre(nombre)
    partes = clave.split()

    exactos = [n for n, k in activos if k == clave]
    if exactos:
        return ("EXACTO" if len(exactos) == 1 else "EXACTO DUPLICADO"), exactos

    if len(partes) >= 2 and len(partes[0]) == 1:
        inicial, resto = partes[0], partes[1:]
        candidatos = []
        for n, k in activos:
            t = k.split()
            if len(t) < 2 or t[0][0] != inicial:
                continue
            if t[1:] == resto or t[-1] == resto[-1]:
                candidatos.append(n)
        if len(candidatos) == 1:
            return "ABREVIADO UNICO", candidatos
        if len(candidatos) > 1:
            return "ABREVIADO AMBIGUO", candidatos

    apellido = partes[-1] if partes else ""
    mismo_apellido = [n for n, k in activos if k.split() and k.split()[-1] == apellido]
    return "SIN COINCIDENCIA", mismo_apellido


def main():
    reportes, origen = cargar_reportes()
    activos = cargar_activos()
    print("Origen del reporte: " + origen)
    print("Nombres en el reporte: %d | jugadores en la lista estatica: %d"
          % (len(reportes), len(activos)))
    print()
    print("%-20s %-13s %-19s %s" % ("NOMBRE", "ESTATUS", "CLASE", "CANDIDATOS / MISMO APELLIDO"))
    print("-" * 100)

    conteo = {}
    for nombre, estatus in reportes.items():
        clase, cands = clasificar(nombre, activos)
        conteo[clase] = conteo.get(clase, 0) + 1
        print("%-20s %-13s %-19s %s" % (nombre, estatus, clase, "; ".join(cands[:4]) or "-"))

    print("-" * 100)
    for clase, n in sorted(conteo.items()):
        print("  %-20s %d" % (clase, n))
    print()
    print("Se aplicarian HOY tal cual (solo EXACTO): %d de %d"
          % (conteo.get("EXACTO", 0), len(reportes)))
    print("OJO: la lista estatica puede no incluir novatos o traspasos recientes,")
    print("asi que algun SIN COINCIDENCIA puede ser un falso negativo.")


if __name__ == "__main__":
    main()