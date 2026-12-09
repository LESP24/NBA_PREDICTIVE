from tests.test_modelo import JUEGO, FECHA_PARTIDO
import engine
res = engine.analizar_partido(JUEGO, FECHA_PARTIDO, '2025-26')
print('PICKS COUNT:', len(res['picks']))
for i, p in enumerate(res['picks'][:3]):
    print('---')
    for k, v in p.items():
        if k in ('min_estres', 'p_estres', 'p_calibrada', 'motivos_filtro'):
            print(f'  {k}: {v}')
    print('  Last line:', res['lineas'][0] if res['lineas'] else 'N/A')
print('PARLAYs:', list(res.get('parlays', {}).keys()))
# Show full text format
from formato import a_texto
print('\n--- FORMATO ---')
print(a_texto(res)[:2000])