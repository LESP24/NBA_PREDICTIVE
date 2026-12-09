with open('pick_log.py', 'rb') as f:
    data = f.read()
    idx = data.find(b'VALUES (:fecha')
    if idx >= 0:
        chunk = data[idx:idx+300]
        print(repr(chunk.decode('utf-8', errors='replace')))