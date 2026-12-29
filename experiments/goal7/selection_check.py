"""Call a package binary with the client's role-selection payload for each case; report roles, info and wall time."""
import json, subprocess, sys, time
from pathlib import Path
binary = sys.argv[1]
for path in sys.argv[2:]:
    case = json.loads(Path(path).read_text())
    config = dict(case['config'])
    if case.get('served_players') is not None:
        config['players'] = case['served_players']
    payload = {'game_id': case['label'], 'responses': {'config': {'status': 200, 'data': config},
                                                       'day': {'status': 200, 'data': {}}}, 'x_history': []}
    t0 = time.monotonic()
    done = subprocess.run([binary, '--time', '60'], input=json.dumps(payload), text=True, capture_output=True, timeout=60)
    wall = time.monotonic() - t0
    try:
        data = json.loads(done.stdout.strip().splitlines()[-1])
    except Exception:
        data = {'error': done.stderr[-300:]}
    print(json.dumps({'case': case['label'], 'wall': round(wall, 2), 'types': ''.join(map(str, data.get('types', []))),
                      'selection': data.get('selection'), 'error': data.get('error')}), flush=True)
