"""How often is bench.py fooled, and how often does it catch a real speedup? Simulated timings, fixed seed.

    python tests/luck.py            about a minute

Each simulated run takes 100 ms with 5% of noise, and one run in ten is hit by a busy moment that adds
up to 60%. 15 runs a side, the default. The rule is the one bench.py uses. The test fails if identical code
is called different more than 1.5% of the time, or if real speedups are missed too often.
"""
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import bench


def said_different(rng, faster):
    def runs(ms):
        return [ms * rng.gauss(1, 0.05) * (1 + (rng.random() < 0.1) * rng.uniform(0, 0.6)) for _ in range(15)]
    b, a = runs(100.0), runs(100.0 * (1 - faster))
    mb, ma = statistics.median(b), statistics.median(a)
    p, lean = bench.luck(b, a, rng, tries=2000)
    return abs(mb - ma) > 0.03 * mb and p < 0.01 and (lean > 0) == (mb > ma)


def main():
    rng, ok = random.Random(20261226), True
    for faster, times, want, least in ((0.0, 2000, "fooled", 0), (0.05, 500, "caught", 0.2), (0.10, 500, "caught", 0.8), (0.25, 500, "caught", 0.95)):
        n = sum(said_different(rng, faster) for _ in range(times))
        print("%3.0f%% faster: %s %d of %d (%.1f%%)" % (100 * faster, want, n, times, 100.0 * n / times))
        ok = ok and (n / times <= 0.015 if want == "fooled" else n / times >= least)
    print("OK" if ok else "PROBLEM: fooled too often, or it misses real speedups")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
