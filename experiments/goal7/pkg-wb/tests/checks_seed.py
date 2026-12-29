"""day_harness hook: coordinated.coverage_seed reference vs native (rows and rng state afterwards). --random K adds K
variants per call: random mode 0..5, perturbed patrol positions, random rng seed."""
import copy, dataclasses, random


def install(stats, rng_unused, k):
    from hexudon import coordinated, native_seed
    rng_test = random.Random(99)

    def bump(key, n=1):
        stats.setdefault('seed', {}).setdefault(key, 0)
        stats['seed'][key] += n

    def compare(decoder, rng, mode, tag):
        import time
        state = rng.getstate()
        t0 = time.perf_counter(); ref = coordinated.coverage_seed_reference(decoder, rng, mode); t1 = time.perf_counter()
        after = rng.getstate()
        rng.setstate(state)
        nat = native_seed.run(decoder, rng, mode); t2 = time.perf_counter()
        if nat is None:
            bump(tag + 'none'); rng.setstate(after)
        else:
            bump(tag + ('same' if nat == ref and rng.getstate() == after else 'DIFF'))
        bump(tag + 'calls'); bump(tag + 'ref_s', t1 - t0); bump(tag + 'native_s', t2 - t1)
        return ref

    def checked(decoder, rng, mode):
        ref = compare(decoder, rng, mode, '')
        for _ in range(k):
            d = copy.copy(decoder)
            cells = list(d.board.spots) + [a.pos for a in decoder.agents]
            agents = list(d.agents)
            for i in d.patrols:
                agents[i] = dataclasses.replace(agents[i], pos=rng_test.choice(cells))
            d.agents = agents
            d.steps = rng_test.randint(max(1, decoder.steps // 3), decoder.steps)
            compare(d, random.Random(rng_test.random()), rng_test.randint(0, 5), 'random_')
        return ref
    coordinated.coverage_seed = checked
