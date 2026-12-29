import json, random, collections, sys, os, csv

def nbrs(p, W, H):
    r, c = divmod(p, W)
    d = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1)] if r % 2 == 0 else [(-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1)]
    return [(r + a) * W + (c + b) for a, b in d if 0 <= r + a < H and 0 <= c + b < W]


def terrain(rng, W, H, f_road, f_pond, f_mount):
    N = W * H
    g = [0] * N

    def blobs(kind, target, smin, smax):
        cnt = 0
        guard = 0
        while cnt < target and guard < 10000:
            guard += 1
            size = rng.randint(smin, smax)
            s = rng.randrange(N)
            if g[s] != 0:
                continue
            front = [s]
            g[s] = kind
            cnt += 1
            k = 1
            while front and k < size and cnt < target:
                u = rng.choice(front)
                free = [v for v in nbrs(u, W, H) if g[v] == 0]
                if not free:
                    front.remove(u)
                    continue
                v = rng.choice(free)
                g[v] = kind
                front.append(v)
                cnt += 1
                k += 1

    blobs(3, int(f_pond * N), 4, max(6, N // 25))
    blobs(2, int(f_mount * N), 3, max(5, N // 30))
    # roads: persistent random walks; they may cross ponds/mountains (bridges/passes)
    target = int(f_road * N)
    cnt = 0
    guard = 0
    while cnt < target and guard < 2000:
        guard += 1
        p = rng.randrange(N)
        dirn = rng.randrange(6)
        for _ in range(rng.randint(W // 2, 2 * W)):
            if g[p] != 1:
                g[p] = 1
                cnt += 1
                if cnt >= target:
                    break
            nb = nbrs(p, W, H)
            if rng.random() < 0.2:
                dirn = (dirn + rng.choice([-1, 1])) % 6
            r, c = divmod(p, W)
            d = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (0, -1)] if r % 2 == 0 else [(-1, -1), (-1, 0), (0, 1), (1, 0), (1, -1), (0, -1)]
            a, b = d[dirn]
            q = (r + a) * W + (c + b)
            if not (0 <= r + a < H and 0 <= c + b < W):
                break
            p = q
    # keep the largest passable component, turn the rest into ponds
    seen = set()
    best = []
    for s in range(N):
        if g[s] == 3 or s in seen:
            continue
        comp = [s]
        seen.add(s)
        dq = collections.deque([s])
        while dq:
            u = dq.popleft()
            for v in nbrs(u, W, H):
                if v not in seen and g[v] != 3:
                    seen.add(v)
                    comp.append(v)
                    dq.append(v)
        if len(comp) > len(best):
            best = comp
    keep = set(best)
    for s in range(N):
        if g[s] != 3 and s not in keep:
            g[s] = 3
    return g, sorted(keep)
