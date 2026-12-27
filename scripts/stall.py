"""STALL METER: does this computer freeze for a moment, and how badly?

    python stall.py [seconds=20]

Sleeps 4 ms over and over and prints, once a second: time, the worst lateness in ms, how many
wake-ups were over 20 ms late, how many wake-ups there were. A healthy PC is 1 to 3 ms late at worst.
One that feels frozen shows 50 ms and up. A freeze of a second or more leaves seconds out: it stands in
the line before the gap, with its full length. It runs as its own program on purpose: a recorder that
also does other work fakes its own stalls.
"""
import argparse
import ctypes
import sys
import time


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("seconds", nargs="?", type=float, default=20)
    a = ap.parse_args()
    if not 0 < a.seconds < 1e6:
        ap.error("the seconds have to be more than zero")
    if sys.platform == "win32":
        ctypes.windll.winmm.timeBeginPeriod(1)      # ask for a 1 ms clock; it ends with this program
    end = time.time() + a.seconds
    sec, worst, n, late20 = int(time.time()), 0.0, 0, 0
    print("time,worst_late_ms,over_20ms,wakeups")
    line = lambda: print("%s,%.1f,%d,%d" % (time.strftime("%H:%M:%S", time.localtime(sec)), worst, late20, n), flush=True)
    while time.time() < end:
        t = time.perf_counter()
        time.sleep(0.004)
        late = (time.perf_counter() - t) * 1000 - 4
        worst, n, late20 = max(worst, late), n + 1, late20 + (late > 20)
        if int(time.time()) != sec:
            line()
            sec, worst, n, late20 = int(time.time()), 0.0, 0, 0
    if n:                                           # the last bit of a second can hold the worst one
        line()


if __name__ == "__main__":
    main()
