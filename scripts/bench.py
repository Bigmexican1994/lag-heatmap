"""DID THE CHANGE REALLY HELP? Times the old way against the new way, and does the math.

    python bench.py --before "python old.py" --after "python new.py" [-n 15] [--same-output]
    python bench.py --numbers before.txt after.txt          one measurement per line, lower is better
                                                            (MB, watts, cores, frame time: anything)

The two are run turn by turn in a shuffled order, so a busy moment on the PC hits both alike, and the
first run of each is thrown away (cold disk). Then:
  speedup     median before / median after, with a 95% range (bootstrap, 5,000 resamples)
  luck        how often shuffling the labels alone would separate the two this well (permutation
              test on ranks)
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


def luck(b, a, rng, tries=10000):
    """Permutation test on ranks: put all readings in order, then ask how often dealing the labels out
    at random would separate the two groups this well. Ranks, so one freak slow run cannot decide it.
    Returns (that chance, lean). lean over 0 = the new way tends to be the faster one."""
    both = sorted(b + a)
    rank = {v: (both.index(v) + len(both) - 1 - both[::-1].index(v)) / 2.0 for v in set(both)}     # ties share a rank
    r = [rank[v] for v in b + a]
    n, mid = len(b), len(b) * (len(both) - 1) / 2.0
    lean = sum(r[:n]) - mid
    seen, hits = abs(lean), 0
    for _ in range(tries):
        rng.shuffle(r)
        hits += abs(sum(r[:n]) - mid) >= seen - 1e-9
    return (hits + 1) / (tries + 1), lean


def judge(b, a, unit, floor, rng):
    mb, ma = st.median(b), st.median(a)
    ratio = min(b + a) > 0                                  # nothing can be "x times" as much as zero
    boots = sorted(st.median(rng.choices(b, k=len(b))) / max(st.median(rng.choices(a, k=len(a))), 1e-12) for _ in range(5000))
    lo, hi = boots[125], boots[4874]
    p, lean = luck(b, a, rng)
    print("before: middle %.4g %s (best %.4g, worst %.4g, %d runs)" % (mb, unit, min(b), max(b), len(b)))
    print("after:  middle %.4g %s (best %.4g, worst %.4g, %d runs)" % (ma, unit, min(a), max(a), len(a)))
    print(("before / after = %.2fx, 95%% range %.2fx to %.2fx" % (mb / ma, lo, hi) if ratio else "before minus after = %.4g %s (there is a zero in it, so no \"times faster\")" % (mb - ma, unit))
          + " | luck alone separates them this well %.2f%% of the time" % (100 * p))
    agree = (lean > 0) == (mb > ma)         # the middle run can say faster while most runs got slower
    real = p < 0.01 and abs(mb - ma) > floor * abs(mb) * (1 + 1e-9) and agree       # the last digits are only rounding
    word = ("FASTER" if ma < mb else "SLOWER") if real else "NO REAL DIFFERENCE"
    print("VERDICT: " + word + ("" if real else ". Take the change back out, or measure more runs."))
    if p < 0.01 and not agree:
        print("(the middle run and the rest of the runs point opposite ways, so neither side wins)")
    if math.comb(len(b) + len(a), len(b)) < 200:            # so few ways to deal them out that even the best one is not rare
        print("(with so few runs the luck test cannot reach 1 in 100: use at least 8 a side)")
    return word


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before")
    ap.add_argument("--after")
    ap.add_argument("--numbers", nargs=2, metavar=("BEFORE", "AFTER"))
    ap.add_argument("-n", type=int, default=15)
    ap.add_argument("--unit", default="s")
    ap.add_argument("--floor", type=float, default=0.03)
    ap.add_argument("--same-output", action="store_true", help="fail if the two print different things")
    ap.add_argument("--answer-only", action="store_true", help="with --same-output: leave the error stream out of it")
    x = ap.parse_args()
    rng = random.Random(1)
    if x.numbers:
        try:
            b, a = ([float(v) for v in open(f, encoding="utf-8-sig").read().split()] for f in x.numbers)
        except (OSError, ValueError) as e:
            sys.exit("STOPPED: each file has to hold numbers and nothing else, one per line. " + str(e))
        if not b or not a or not all(math.isfinite(v) for v in b + a):
            sys.exit("STOPPED: a file is empty, or one of its readings is not a number (nan or inf). Leave that reading out, or measure again.")
        judge(b, a, x.unit if x.unit != "s" else "", x.floor, rng)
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
