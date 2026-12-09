from tests.test_modelo import JUEGO, FECHA_PARTIDO
import engine

# Apply draftea patches like the tests do
engine.aplicar_parches(draftea={"Home Scorer": {"player_points": 19.5}, "Away Guard": {"player_assists": 6.5}})
res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, '2025-26')
print('PICKS COUNT:', len(res['picks']))
for i, p in enumerate(res['picks'][:3]):
    print('---')
    for k, v in p.items():
        if k in ('min_estres', 'p_estres', 'p_calibrada', 'motivos_filtro'):
            print(f'  {k}: {v}')
    print('  fuente:', p.get('fuente'))
    print('  direccion:', p.get('direccion'))
    print('  linea:', p.get('linea'))
    print('  prob_final:', p.get('prob_final'))
print('PARLAYs:', list(res.get('parlays', {}).keys()))
print('Draftea picks count:', len([p for p in res['picks'] if p['fuente'] == 'Draftea']))

# Show format (avoid encoding issue by using repr)
from formato import a_texto
try:
    txt = a_texto(res)
    print('\n--- FORMATO (first 1500 chars) ---')
    print(txt[:1500])
except Exception as e:
    print(f'\nError formateando: {e}')