from nba_api.stats.endpoints import scoreboardv3

def get_daily_games(fecha_juego):
    board = scoreboardv3.ScoreboardV3(game_date=fecha_juego)
    datos_crudos = board.get_dict()
    partidos = datos_crudos['scoreboard']['games']

    if not partidos:
        return []

    lista_juegos = []
    for juego in partidos:
        lista_juegos.append({
            'gameId': juego.get('gameId'),   # "0022600001": el 3.er carácter indica regular / playoffs / play-in
            'status': juego['gameStatusText'],
            'awayId': juego['awayTeam']['teamId'],
            'awayAlias': juego['awayTeam']['teamTricode'],
            'homeId': juego['homeTeam']['teamId'],
            'homeAlias': juego['homeTeam']['teamTricode']
        })
    return lista_juegos


def get_final_scores(fecha_juego):
    """{'VISITANTE@LOCAL': (puntos_visitante, puntos_local)} solo de partidos TERMINADOS."""
    board = scoreboardv3.ScoreboardV3(game_date=fecha_juego)
    juegos = board.get_dict()['scoreboard']['games']

    resultado = {}
    for j in juegos:
        terminado = j.get('gameStatus') == 3 or 'final' in str(j.get('gameStatusText', '')).lower()
        if not terminado:
            continue
        try:
            away = int(j['awayTeam']['score'])
            home = int(j['homeTeam']['score'])
        except (KeyError, TypeError, ValueError):
            continue
        resultado[f"{j['awayTeam']['teamTricode']}@{j['homeTeam']['teamTricode']}"] = (away, home)
    return resultado