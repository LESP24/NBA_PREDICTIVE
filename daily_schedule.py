from nba_api.stats.endpoints import scoreboardv3

def get_daily_games(fecha_juego):
    board = scoreboardv3.ScoreboardV3(game_date=fecha_juego)
    datos_crudos = board.get_dict()
    juegos = datos_crudos['scoreboard']['games']
    
    if not juegos:
        return []
        
    lista_juegos = []
    for juego in juegos:
        lista_juegos.append({
            'status': juego['gameStatusText'],
            'awayId': juego['awayTeam']['teamId'],
            'awayAlias': juego['awayTeam']['teamTricode'],
            'homeId': juego['homeTeam']['teamId'],
            'homeAlias': juego['homeTeam']['teamTricode']
        })
    return lista_juegos