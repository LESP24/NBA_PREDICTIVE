with open('engine.py', 'r') as f:
    lines = f.readlines()
    for i in range(480, 530):
        line = lines[i]
        stripped = line.rstrip('\n')
        leading = len(line) - len(line.lstrip(' '))
        print(f'{i+1:4d}: {leading:3d} spaces | {stripped[:80]}')