"""DID THE CHANGE REALLY HELP? Times the old way against the new way, and does the math.

    python bench.py --before "python old.py" --after "python new.py" [-n 15] [--same-output]
    python bench.py --numbers before.txt after.txt          one measurement per line, lower is better
                                                            (MB, watts, cores, frame time: anything)

The two are run turn by turn in a shuffled order, so a busy moment on the PC hits both alike, and the
first run of each is thrown away (cold disk). Then:
  speedup     median before / median after, with a 95% range (bootstrap, 5,000 resamples)
  luck        how often dealing the labels out at random would separate the two this well
              (permutation test on ranks. Every way to deal them is counted, none is guessed. Only with
              more than about 120 readings a side a bell curve does it, held a little to the strict side)
VERDICT is FASTER or SLOWER only when luck is under 1 in 100, the gap is over --floor (3%), and the
middle run and the ranks point the same way. Anything else is NO REAL DIFFERENCE, and the change
should come back out.

BOTH COMMANDS RUN MANY TIMES (n + 1 each). Only give it commands that are safe to repeat: nothing
that sends, buys, deletes, deploys, or writes to a live database.
"""
import argparse
import collections
import hashlib
import math
import random
import statistics as st
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def once(cmd):
    """(seconds, exit code, fingerprint of what it printed, how much it printed, fingerprint of its error stream).
    Errors are kept apart from the answer, so a command that only complains can never pass for one that answered."""
    t = time.perf_counter()
    r = subprocess.run(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=0x08000000 if sys.platform == "win32" else 0)
    return time.perf_counter() - t, r.returncode, hashlib.sha256(r.stdout).hexdigest(), len(r.stdout), hashlib.sha256(r.stderr).hexdigest()


COUNT = 2e10                            # how much work it may be to count them all: about two seconds


def luck(b, a):
    """Permutation test on ranks: put all readings in order, then ask how often dealing the labels out
    at random would separate the two groups this well. Ranks, so one freak slow run cannot decide it.
    Returns (that chance, lean). lean over 0 = the new way tends to be the faster one.
    Counted exactly, so the order of the readings does not matter. Only two big files, with more than about 120 different
    readings each, are too much for that. Then the bell curve does it. It is smooth and the real thing goes in steps, so it
    gets half of the widest step taken off. And when most readings are the same and a few are far out, far off sums are more common than
    the bell curve says, above all with few readings on one side. That is added (peak), and a seventh of it all on top for what is left. So close to the line it says "luck" too often, not too rarely."""
    both, twice = sorted(b + a), {}
    for i, v in enumerate(both):                            # twice the rank, so that ties that share one stay whole numbers
        twice.setdefault(v, [i, i])[1] = i
    r = [sum(twice[v]) for v in both]
    n, total = len(b), len(both)
    lean = sum(sum(twice[v]) for v in b) - n * (total - 1)
    k, step = min(n, total - n), 0
    for x in r:
        step = math.gcd(step, x - r[0])                     # with many ties the sums come in steps
    if not step:
        return 1.0, 0.0                                     # all readings are the same
    small = [(x - r[0]) // step for x in r]
    size, top = math.comb(total, k).bit_length() // 8 + 1, sum(small[-k:])
    if total * k * top * size > COUNT:
        ties = sum((hi - lo + 1) ** 3 - (hi - lo + 1) for lo, hi in twice.values())
        spread = n * (total - n) / 3.0 * (total + 1 - ties / (total * (total - 1.0)))
        ranks = sorted(set(r))
        z = max(0, abs(lean) - max(y - x for x, y in zip(ranks, ranks[1:])) / 2.0) / math.sqrt(spread)
        off = [x - (total - 1) for x in r]                  # how far each rank is from the middle
        peak = max(0, total * sum(x ** 4 for x in off) / float(sum(x * x for x in off)) ** 2 - 3) / k
        p = min(1.0, 1.15 * (math.erfc(z / math.sqrt(2)) + peak * max(0, z ** 3 - 3 * z) / 12.0 * math.exp(-z * z / 2) * math.sqrt(2 / math.pi)))
        # for such readings nobody can trust it when it says less than 0.3%, and with fewer than 8 on one side not even at 1%
        return max(p, 0.01 if k < 8 else 0.003 if peak > 0.02 else 0.0), lean / 2.0
    ways = [1] + [0] * k                                    # one long number per group size: its digits say how many ways lead to each sum
    for x in small:
        for j in range(k, 0, -1):
            ways[j] += ways[j - 1] << 8 * size * x
    digits, middle, off = ways[k].to_bytes((top + 1) * size, "little"), k * sum(small), abs(lean) * total // step
    hits = sum(int.from_bytes(digits[s * size:(s + 1) * size], "little") for s in range(top + 1) if abs(s * total - middle) >= off)
    return hits / math.comb(total, k), lean / 2.0


def judge(b, a, unit, floor, rng):
    b, a = sorted(b), sorted(a)                             # the order they came in says nothing
    mb, ma = st.median(b), st.median(a)
    ratio = min(b + a) > 0                                  # nothing can be "x times" as much as zero
    boots = sorted(st.median(rng.choices(b, k=len(b))) / st.median(rng.choices(a, k=len(a))) for _ in range(5000)) if ratio else [0] * 5000
    lo, hi = boots[125], boots[4874]
    p, lean = luck(b, a)
    print("before: middle %.4g %s (best %.4g, worst %.4g, %d runs)" % (mb, unit, min(b), max(b), len(b)))
    print("after:  middle %.4g %s (best %.4g, worst %.4g, %d runs)" % (ma, unit, min(a), max(a), len(a)))
    times = lambda x: ("%.2fx" if x >= 0.1 else "%.2gx") % x        # a thousand times slower is not 0.00x
    print(("before / after = %s, 95%% range %s to %s" % tuple(map(times, (mb / ma, lo, hi))) if ratio else "before minus after = %.4g %s (there is a zero in it, so no \"times faster\")" % (mb - ma, unit))
          + " | luck alone separates them this well %s of the time" % ("%.2f%%" % (100 * p) if p >= 0.0001 else "less than 0.01%"))
    agree = (lean > 0) == (mb > ma)         # the middle run can say faster while most runs got slower
    real = p < 0.01 and abs(mb - ma) > floor * abs(mb) * (1 + 1e-9) and agree       # the last digits are only rounding
    word = ("FASTER" if ma < mb else "SLOWER") if real else "NO REAL DIFFERENCE"
    print("VERDICT: " + word + ("" if real else ". Take the change back out, or measure more runs."))
    if p < 0.01 and not agree:
        print("(the middle run and the rest of the runs point opposite ways, so neither side wins)")
    if p >= 0.01 and math.comb(len(b) + len(a), len(b)) < 200:         # so few ways to deal them out that even the best one is hardly rare
        print("(with so few runs the luck test can hardly reach 1 in 100: use at least 8 a side)")
    return word


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before")
    ap.add_argument("--after")
    ap.add_argument("--numbers", nargs=2, metavar=("BEFORE", "AFTER"))
    ap.add_argument("-n", type=int, default=15)
    ap.add_argument("--unit")
    ap.add_argument("--floor", type=float, default=0.03)
    ap.add_argument("--same-output", action="store_true", help="fail if the two print different things")
    ap.add_argument("--answer-only", action="store_true", help="with --same-output: leave the error stream out of it")
    x = ap.parse_args()
    if x.n < 1 or not 0 <= x.floor < 1e6:
        ap.error("-n has to be 1 or more, and --floor zero or more")
    rng = random.Random(1)
    if x.numbers:
        try:
            raw = [open(f, "rb").read() for f in x.numbers]                # Windows PowerShell writes utf-16 when it puts numbers into a file
            b, a = ([float(v) for v in r.decode("utf-16" if r[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig").split()] for r in raw)
        except (OSError, ValueError) as e:
            sys.exit("STOPPED: each file has to hold numbers and nothing else, one per line. " + str(e))
        if not b or not a or not all(math.isfinite(v) for v in b + a):
            sys.exit("STOPPED: a file is empty, or one of its readings is not a number (nan or inf). Leave that reading out, or measure again.")
        judge(b, a, x.unit or "", x.floor, rng)
        return 0
    if not (x.before and x.after):
        ap.error("give --before and --after, or --numbers")
    cmds, times, outs = {"b": x.before, "a": x.after}, {"b": [], "a": []}, {"b": set(), "a": set()}
    printed, errs = False, {"b": collections.Counter(), "a": collections.Counter()}      # what each run wrote there, and how often
    for turn in range(x.n + 1):
        for k in rng.sample("ba", 2):
            t, code, h, size, e = once(cmds[k])
            errs[k][e] += 1
            if code:
                sys.exit("STOPPED: the %s command failed with exit code %d. A fast failure is not a speedup." % ("before" if k == "b" else "after", code))
            outs[k].add(h)                                  # every answer counts, the first one too
            printed = printed or size > 0
            if turn:
                times[k].append(t)                          # but the first time does not: it is only a warm-up
    if x.same_output:
        for k, who in (("b", "old"), ("a", "new")):
            if len(outs[k]) > 1:
                sys.exit("STOPPED: the %s way does not print the same thing every time, so nobody can say that the answer is the same. Take the clock, the counter or the random part out of what it prints." % who)
        if outs["b"] != outs["a"]:
            sys.exit("STOPPED: the new way prints something DIFFERENT from the old way. It is not the same job, so its time does not count.")
        if errs["b"] != errs["a"] and not x.answer_only:
            sys.exit("STOPPED: the answer is the same, but what the two write to the error stream, or how often, is not. Some programs report there, "
                     "and some only write the time of day. Look at both. If it does not matter, add --answer-only.")
        print("same answer both ways: yes" if printed else "same answer both ways: NOT CHECKED. Neither command prints anything, so compare what they write")
    judge(times["b"], times["a"], "s", x.floor, rng)
    return 0


if __name__ == "__main__":
    sys.exit(main())
