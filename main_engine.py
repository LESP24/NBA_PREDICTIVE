from daily_schedule import get_daily_games
from team_metrics import evaluar_defensa_equipo
from fetch_data import get_player_id, get_player_stats

def main():
    print("==========================================")
    print("🏀 ORQUESTADOR DEL MOTOR PREDICTIVO NBA")
    print("==========================================")
    
    # Fecha de prueba para simular la jornada
    fecha_prueba = "2026-03-25"
    juegos = get_daily_games(fecha_prueba)
    
    if not juegos:
        print("No hay juegos para esta fecha.")
        return
        
    print(f"Se encontraron {len(juegos)} partidos en la jornada.")
    
    # Tomamos un juego de muestra de la lista (ej. el índice 1)
    juego_ejemplo = juegos[1]
    print(f"\nProcesando encuentro: {juego_ejemplo['awayAlias']} vs {juego_ejemplo['homeAlias']}")
    
    # Evaluamos la defensa del equipo visitante
    def_rating, pace = evaluar_defensa_equipo(juego_ejemplo['awayId'], juego_ejemplo['awayAlias'])
    
    if def_rating:
        print(f"Def Rating rival: {def_rating} | Pace: {pace}")
        
        if def_rating > 116:
            print("🟢 Contexto favorable. Evaluando rendimiento de la estrella...")
            player_id = get_player_id("Stephen Curry")
            if player_id:
                get_player_stats(player_id, 20.0)
        else:
            print("🔴 Defensa de élite. Partido descartado por alto riesgo.")

if __name__ == "__main__":
    main()