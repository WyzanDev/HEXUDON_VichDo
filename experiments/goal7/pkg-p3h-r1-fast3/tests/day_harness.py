"""Step 3 (goal7 pkg-cpp2) equivalence harness: run recorded fixed-work days in-process and check components.
usage: PYTHONHASHSEED=0 HEXUDON_FIXED_WORK=1 python day_harness.py RUNTIME INDEX.json OUT.json [--check beam,helpers,...]
       [--random K] [--only TAG]
Each payload runs in its own child process. Per component, every call during the day runs both the reference and the
native path and compares outputs exactly (the reference output is returned, so the day continues on the reference);
--random K adds K perturbed variants per call (component-specific). The day's action sha256 must equal the recorded one.
"""
import hashlib, io, json, os, random, subprocess, sys, time, contextlib, copy, dataclasses
from pathlib import Path

HERE = Path(__file__).resolve()


def child(runtime, item, checks, k, out):
    sys.path.insert(0, runtime)
    import pvp_solver
    assert pvp_solver.FIXED_WORK
    pvp_solver.plan_before = lambda planner, stop_at, fallback, *a, **kw: planner(*a, **kw)
    stats = {}
    rng = random.Random(12345)
    def bump(name, key, n=1):
        stats.setdefault(name, {}).setdefault(key, 0)
        stats[name][key] += n
    if 'beam' in checks:
        from hexudon import coordinated, native_beam
        def checked(decoder, width, branches):
            t0 = time.perf_counter(); ref = coordinated.coverage_beam_reference(decoder, width, branches)
            t1 = time.perf_counter(); nat = native_beam.run(decoder, width, branches); t2 = time.perf_counter()
            bump('beam', 'calls'); bump('beam', 'ref_s', t1 - t0); bump('beam', 'native_s', t2 - t1)
            bump('beam', 'same' if nat == ref else ('none' if nat is None else 'DIFF'))
            for _ in range(k):
                d = copy.copy(decoder)
                cells = [p for p, t in enumerate(d.board.cells) if t != 0] if False else list(d.board.spots) + [a.pos for a in decoder.agents]
                agents = list(d.agents)
                for i in d.patrols:
                    agents[i] = dataclasses.replace(agents[i], pos=rng.choice(cells),
                                                    fuel=rng.randint(0, d.board.fuel_limit))
                d.agents = agents
                d.steps = rng.randint(max(1, decoder.steps // 2), decoder.steps)
                w, b = rng.randint(1, 64), rng.randint(1, 20)
                r = coordinated.coverage_beam_reference(d, w, b)
                n = native_beam.run(d, w, b)
                bump('beam', 'random_calls'); bump('beam', 'random_same' if n == r else ('random_none' if n is None else 'random_DIFF'))
            return ref
        coordinated.coverage_beam = checked
    for name in checks:
        if name not in ('beam',):
            hook = __import__('checks_' + name)
            hook.install(stats, rng, k)
    sys.argv = ['pvp_solver.py', '--time', '999', '--seed', str(item['seed'])]
    sys.stdin = open(item['payload'])
    buf = io.StringIO(); t0 = time.time()
    with contextlib.redirect_stdout(buf):
        pvp_solver.main()
    res = json.loads(buf.getvalue())
    h = hashlib.sha256(json.dumps(res['actions'], separators=(',', ':')).encode()).hexdigest()
    Path(out).write_text(json.dumps({'tag': item['tag'], 'sha': h, 'expected': item['expected'], 'same_day': h == item.get('expected_harness', item['expected']),
                                     'wall_s': round(time.time() - t0, 2), 'stats': stats}, default=str))


def main():
    runtime, index, out = sys.argv[1:4]
    args = sys.argv[4:]
    checks = args[args.index('--check') + 1].split(',') if '--check' in args else []
    k = int(args[args.index('--random') + 1]) if '--random' in args else 0
    only = args[args.index('--only') + 1] if '--only' in args else None
    if os.environ.get('_HARNESS_CHILD'):
        item = json.loads(os.environ['_HARNESS_CHILD'])
        sys.path.insert(0, str(HERE.parent))
        return child(runtime, item, checks, k, out)
    results = []
    for item in json.loads(Path(index).read_text()):
        if only and item['tag'] not in only.split(','):
            continue
        part = out + '.' + item['tag'] + '.json'
        env = dict(os.environ, _HARNESS_CHILD=json.dumps(item), PYTHONHASHSEED='0', HEXUDON_FIXED_WORK='1')
        p = subprocess.run([sys.executable, str(HERE), runtime, index, part, *args], env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if p.returncode:
            results.append({'tag': item['tag'], 'error': p.stderr[-2000:]})
        else:
            results.append(json.loads(Path(part).read_text()))
            Path(part).unlink()
        print(json.dumps(results[-1])[:600], flush=True)
    Path(out).write_text(json.dumps(results, indent=1))


if __name__ == '__main__':
    main()
