from nba_api.stats.static import players
from nba_api.stats.endpoints import playergamelog
import pandas as pd

def get_player_id(player_name):
    found_players = players.find_players_by_full_name(player_name)
    if not found_players or len(found_players) > 1:
        return None
    return found_players[0]['id']

def get_player_stats(player_id, linea_draftea):
    gamelog = playergamelog.PlayerGameLog(player_id=player_id)
    df = gamelog.get_data_frames()[0]
    
    if df.empty:
        return False
        
    columnas_importantes = ['GAME_DATE', 'MATCHUP', 'MIN', 'PTS', 'FGA', 'FG_PCT', 'PLUS_MINUS']
    ultimos_5 = df[columnas_importantes].head(5)
    
    promedio_puntos = ultimos_5['PTS'].mean()
    peor_partido = ultimos_5['PTS'].min()
    
    print(f"\n--- ANÁLISIS DE MOTOR PREDICTIVO ---")
    print(f"Línea objetivo: {linea_draftea}")
    print(f"Promedio de puntos (Últimos 5): {promedio_puntos}")
    
    if promedio_puntos > linea_draftea:
        print("🟢 SISTEMA: El promedio supera la línea. Oportunidad de OVER.")
    else:
        print("🔴 SISTEMA: El promedio no alcanza la línea. Evitar o ir al UNDER.")
        
    if peor_partido < 20:
        partido_sospechoso = ultimos_5[ultimos_5['PTS'] == peor_partido].iloc[0]
        print(f"⚠️ ALERTA: Partido atípico de {peor_partido} puntos detectado.")
    return True