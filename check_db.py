import sqlite3
conn = sqlite3.connect('picks.db')
count = conn.execute('SELECT COUNT(*) FROM picks').fetchone()[0]
print(f'Total picks in picks.db: {count}')
info = conn.execute('PRAGMA table_info(picks)').fetchall()
names = [r[1] for r in info]
print(f'Columns: {names}')
conn.close()