"""Test-only price series. They exist to test the maths; the platform itself never uses made-up prices."""
import random

T0 = 1_767_225_600_000   # 2026-01-01 00:00 UTC

def walk(n, seed=1, start=100.0, step=900_000, vol=0.004):
    """A repeatable random walk as [t, o, h, l, c, v] bars."""
    r, p, out = random.Random(seed), start, []
    for i in range(n):
        c = p * (1 + r.gauss(0, vol))
        h, l = max(p, c) * (1 + abs(r.gauss(0, vol / 2))), min(p, c) * (1 - abs(r.gauss(0, vol / 2)))
        out.append([T0 + i * step, p, h, l, c, 100 + 50 * r.random()])
        p = c
    return out

def bars_from(rows, step=900_000):
    """[(high, low, close), ...] as bars; open is the middle of the candle, volume 1."""
    return [[T0 + i * step, (h + l) / 2, h, l, c, 1.0] for i, (h, l, c) in enumerate(rows)]
