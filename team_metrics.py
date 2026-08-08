from nba_api.stats.endpoints import leaguedashteamstats

def evaluar_defensa_equipo(team_id, team_alias):
    advanced_stats = leaguedashteamstats.LeagueDashTeamStats(measure_type_detailed_defense='Advanced')
    df = advanced_stats.get_data_frames()[0]
    equipo_data = df[df['TEAM_ID'] == team_id]
    
    if equipo_data.empty:
        return None, None
        
    def_rating = equipo_data['DEF_RATING'].iloc[0]
    pace = equipo_data['PACE'].iloc[0]
    
    return def_rating, pace