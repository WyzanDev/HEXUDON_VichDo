"""day_harness hook: every in-process helper call is also run as the original subprocess binary; outputs and return codes
must be identical. --random K: after each call, K earlier recorded inputs (any helper) are replayed in-process and
must reproduce their recorded subprocess outputs (tests for state leaking between calls and between helpers)."""
import subprocess


def install(stats, rng, k):
    from hexudon import native_inproc
    inner = native_inproc.call
    history = []
    binaries = {}

    def bump(key, n=1):
        stats.setdefault('helpers', {}).setdefault(key, 0)
        stats['helpers'][key] += n

    def checked(prefix, data):
        import time
        t0 = time.perf_counter(); code, out = inner(prefix, data); t1 = time.perf_counter()
        binary = binaries.get(prefix)
        if binary is None:
            for path in (native_inproc.ROOT / 'artifacts').glob('*/bin/' + prefix + '-*'):
                if native_inproc.helper_of([str(path)]) == prefix:
                    binary = binaries[prefix] = str(path)
        p = subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        ref_out, _ = p.communicate(data)
        t2 = time.perf_counter()
        bump(prefix + ':calls'); bump(prefix + ':inproc_s', t1 - t0); bump(prefix + ':subprocess_s', t2 - t1)
        same = (code, out) == (p.returncode, ref_out)
        bump(prefix + (':same' if same else ':DIFF'))
        if not same:
            stats.setdefault('helper_diffs', []).append({'prefix': prefix, 'input': data.decode()[:4000],
                                                          'inproc': [code, out.decode()[:2000]],
                                                          'subprocess': [p.returncode, ref_out.decode()[:2000]]})
        history.append((prefix, data, p.returncode, ref_out))
        for _ in range(k):
            q, d, c, o = history[rng.randrange(len(history))]
            again = inner(q, d)
            bump('replay:calls'); bump('replay:same' if again == (c, o) else 'replay:DIFF')
        return code, out
    native_inproc.call = checked
