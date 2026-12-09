with open('engine.py', 'r') as f:
    content = f.read()
# Check for the import
if 'from calibracion import evaluar_linea as evaluar_estres' in content:
    print('OK: Import found')
else:
    print('FAIL: Import NOT found')

# Check for evaluar_estres calls
import re
calls = re.findall(r'evaluar_estres\([^)]+\)', content)
print(f'OK: Found {len(calls)} evaluar_estres calls')
for i, c in enumerate(calls):
    print(f'  Call {i+1}: {c[:80]}')

# Check for the pick fields
for field in ['min_estres', 'p_estres', 'p_calibrada', 'motivos_filtro']:
    if f'pick["{field}"]' in content:
        print(f'OK: pick[\"{field}\"] found')
    else:
        print(f'FAIL: pick[\"{field}\"] NOT found')