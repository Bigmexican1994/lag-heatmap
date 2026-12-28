"""Runs every script for real and checks what it says. No test framework needed:  python tests/smoke.py"""
import contextlib
import io
import itertools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = os.path.join(ROOT, "scripts")
WIN = sys.platform == "win32"
bad, done = [], []


def run(name, *args):
    r = subprocess.run([sys.executable, os.path.join(S, name)] + list(args), capture_output=True, text=True, encoding="utf-8", timeout=180)
    return r.returncode, r.stdout + r.stderr


def check(what, ok, said=""):
    print(("PASS  " if ok else "FAIL  ") + what, flush=True)
    done.append(what)
    if not ok:
        bad.append(what)
        print("      " + said[-600:].replace("\n", "\n      "))


with tempfile.TemporaryDirectory() as T:
    p = lambda f: os.path.join(T, f)

    # SKILL.md: the header an agent reads, and every script and file it points to
    text = open(os.path.join(ROOT, "SKILL.md"), encoding="utf-8").read()
    head = text.split("---")[1]
    desc = re.search(r"^description: (.+)$", head, re.M)
    check("SKILL.md has a name and a description under 1,024 letters", "name: lag-heatmap" in head and bool(desc) and len(desc.group(1)) <= 1024, head)
    told = set(re.findall(r"scripts/\w+\.py|references/[\w.-]+\.md", text)) - {"references/my-pc.md"}
    check("every file SKILL.md points to exists", all(os.path.exists(os.path.join(ROOT, t)) for t in told), str(told))

    node = next((x for x in text.splitlines() if x.startswith("| Node |")), "")
    check("SKILL.md keeps Node's raw profile in runs/ and says never to share it", "--cpu-prof-dir=" in node and "runs" in node.split("app.js")[0] and "never share it" in node, node)
    check("SKILL.md does not claim to know why a recording is empty", "does not say why" in text and "the program is waiting, not working" not in text, "")

    # bench.py: a real win, no change, a different answer, a crash, plain numbers
    py = '"%s"' % sys.executable
    open(p("slow.py"), "w").write("import time; time.sleep(0.6); print(7)")
    open(p("fast.py"), "w").write("import time; time.sleep(0.02); print(7)")
    open(p("other.py"), "w").write("print(8)")
    open(p("crash.py"), "w").write("raise SystemExit(3)")
    cmd = lambda f: '%s "%s"' % (py, p(f))
    code, out = run("bench.py", "--before", cmd("slow.py"), "--after", cmd("fast.py"), "-n", "9", "--same-output")
    check("bench: a real speedup is called FASTER", "VERDICT: FASTER" in out, out)
    code, out = run("bench.py", "--before", cmd("slow.py"), "--after", cmd("other.py"), "-n", "5", "--same-output")
    check("bench: a different answer is refused", code != 0 and "DIFFERENT" in out, out)
    code, out = run("bench.py", "--before", cmd("slow.py"), "--after", cmd("crash.py"), "-n", "5")
    check("bench: a crash is refused, however fast", code != 0 and "failed" in out, out)
    open(p("a.txt"), "w").write("\n".join("10.%d" % i for i in range(9)))
    open(p("b.txt"), "w").write("\n".join("5.%d" % i for i in range(9)))
    code, out = run("bench.py", "--numbers", p("a.txt"), p("b.txt"), "--unit", "MB")
    check("bench: plain numbers, lower is better", "VERDICT: FASTER" in out, out)
    for f in "ab":                                      # what Windows PowerShell makes of  1,2,3 > a.txt
        open(p(f + "16.txt"), "w", encoding="utf-16").write(open(p(f + ".txt")).read())
    code, same = run("bench.py", "--numbers", p("a16.txt"), p("b16.txt"), "--unit", "MB")
    check("bench: numbers that PowerShell saved read the same", same.splitlines()[-1:] == out.splitlines()[-1:] and "VERDICT: FASTER" in same, same)
    code, secs = run("bench.py", "--numbers", p("a.txt"), p("b.txt"), "--unit", "s")
    check("bench: a unit that was asked for is shown, seconds too", re.search(r"before: middle [\d.]+ s \(", secs) is not None, secs)
    for f in "ab":
        open(p(f + "0.txt"), "w").write("\n".join(repr(float(v) * 1e-20) for v in open(p(f + ".txt")).read().split()))
    open(p("quick.txt"), "w").write("\n".join("0.00%d" % i for i in range(11, 20)))
    code, slow = run("bench.py", "--numbers", p("quick.txt"), p("a.txt"))
    check("bench: a thousand times slower is not shown as 0.00x", "0.00x" not in slow and re.search(r"before / after = 0\.0001\d*x", slow) is not None and "VERDICT: SLOWER" in slow, slow)
    code, tiny = run("bench.py", "--numbers", p("a0.txt"), p("b0.txt"))
    same = [re.search(r"before / after = (.*?) \|", x).group(1) for x in (tiny, secs)]
    check("bench: very small readings give the same answer as big ones", same[0] == same[1], str(same))
    code, out = run("bench.py", "--numbers", p("a.txt"), p("a.txt"), "--unit", "MB")
    check("bench: the same numbers are NO REAL DIFFERENCE", "NO REAL DIFFERENCE" in out, out)

    open(p("mute.py"), "w").write("import sys; print(7, file=sys.stderr)")
    code, out = run("bench.py", "--before", cmd("fast.py"), "--after", cmd("mute.py"), "-n", "5", "--same-output")
    check("bench: an answer that went missing is refused, even if errors look the same", code != 0 and "DIFFERENT" in out, out)
    open(p("m1.txt"), "w").write(" ".join(["9"] * 15 + ["11"] * 16))
    open(p("m2.txt"), "w").write(" ".join(["10"] * 16 + ["12"] * 15))
    code, out = run("bench.py", "--numbers", p("m1.txt"), p("m2.txt"))
    check("bench: 30 of 31 runs slower is never called FASTER", "FASTER" not in out, out)

    # An answer that changes from run to run cannot be compared, even when both sides print the same set of answers.
    for name in ("count1.py", "count2.py"):
        open(p(name), "w").write("import os\nf = %r\nn = int(open(f).read()) + 1 if os.path.exists(f) else 1\nopen(f, 'w').write(str(n)); print(n)\n" % p(name + ".n"))
    code, out = run("bench.py", "--before", cmd("count1.py"), "--after", cmd("count2.py"), "-n", "5", "--same-output")
    check("bench: an answer that changes every run is never called the same", code != 0 and "same answer both ways: yes" not in out, out)
    open(p("once.py"), "w").write("import os, sys\nf = %r\nif not os.path.exists(f):\n    open(f, 'w').close(); sys.exit(3)\nprint(7)\n" % p("once.flag"))
    code, out = run("bench.py", "--before", cmd("fast.py"), "--after", cmd("once.py"), "-n", "5")
    check("bench: a failure in the very first run counts too", code != 0 and "failed" in out, out)
    ex = lambda f: '%s "%s"' % (py, os.path.join(ROOT, "examples", f))
    code, out = run("bench.py", "--before", ex("old.py"), "--after", ex("new.py"), "-n", "6", "--same-output")
    check("bench: the example in the README works", code == 0 and "same answer both ways: yes" in out, out)

    sys.path.insert(0, S)
    import flame
    # flame.py: stacks from anywhere, and a Node or Chrome profile
    open(p("x.folded"), "w").write("main;load;parse 80\nmain;load 5\nmain;draw 15\n")
    code, out = run("flame.py", "folded", p("x.folded"), "--out", T, "--name", "t")
    check("flame: the biggest line comes first", re.search(r"own +total +where\n +80\.0% +80\.0% +parse", out) is not None and os.path.exists(p("flame-t.html")), out)
    fn = lambda i, n, kids: {"id": i, "callFrame": {"functionName": n, "url": "app.js", "lineNumber": i}, "children": kids}
    json.dump({"nodes": [fn(1, "(root)", [2, 3]), fn(2, "hot", []), fn(3, "cold", [])], "samples": [2, 2, 2, 3], "timeDeltas": [100] * 4}, open(p("x.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("x.cpuprofile"), "--out", T, "--name", "n")
    check("flame: reads a .cpuprofile", re.search(r"75\.0% +75\.0% +hot", out) is not None, out)

    # Node says which LINES the time went to. A web address can carry a password, so only the file name may show.
    hot = {"id": 2, "callFrame": {"functionName": "hot", "url": "https://me:SECRET1@host/x/app.js?token=SECRET1#SECRET1", "lineNumber": 0}, "positionTicks": [{"line": 5, "ticks": 9}, {"line": 3, "ticks": 1}]}
    odd = {"id": 3, "callFrame": {"functionName": "odd", "url": "data:text/javascript,let a='SECRET1/SECRET1'", "lineNumber": 0}}
    json.dump({"nodes": [dict(fn(1, "(root)", [2, 3])), hot, odd], "samples": [2] * 9 + [3], "timeDeltas": [100] * 10}, open(p("y.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("y.cpuprofile"), "--out", T, "--name", "y")
    check("flame: names the slow line, not where the function starts", re.search(r"where\n +81\.0% .*app\.js:5", out) is not None, out)
    check("flame: nothing private from a web address is copied", "SECRET1" not in out + open(p("flame-y.html"), encoding="utf-8").read(), out)

    # Line 0 means that Node does not know the line. That time may not go to the line that it does know.
    some = {"id": 2, "callFrame": {"functionName": "some", "url": "app.js", "lineNumber": 0}, "positionTicks": [{"line": 0, "ticks": 9}, {"line": 7, "ticks": 1}]}
    json.dump({"nodes": [dict(fn(1, "(root)", [2])), some], "samples": [2] * 10, "timeDeltas": [100] * 10}, open(p("z.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("z.cpuprofile"), "--out", T, "--name", "z")
    del some["positionTicks"][0]                        # and mostly Node says nothing about them at all
    json.dump({"nodes": [dict(fn(1, "(root)", [2])), some], "samples": [2] * 10, "timeDeltas": [100] * 10}, open(p("z2.cpuprofile"), "w"))
    code, two = run("flame.py", "cpuprofile", p("z2.cpuprofile"), "--out", T, "--name", "z2")
    check("flame: the same when Node leaves out the looks without a line", re.search(r"^ +90\.0% .*some \(app\.js, starts at line 1\)$", two, re.M) is not None and re.search(r"^ +10\.0% .*app\.js:7\)$", two, re.M) is not None, two)
    check("flame: a line that has one tick in ten gets a tenth of the time", re.search(r"^ +90\.0% .*some \(app\.js, starts at line 1\)$", out, re.M) is not None and re.search(r"^ +10\.0% .*app\.js:7\)$", out, re.M) is not None, out)

    # The last part of a web address can be the secret itself (/reset/<token>), so only a real script or page name is copied.
    ends = [flame.file_of(u) for u in ("https://h/reset/SECRET1", "https://h/u/jane.SECRET1", "https://h/SECRET1/?a=1", "https://SECRET1@h/", "http://h/SECRET1#x", "//h/reset/SECRET1", "/reset/SECRET1")]
    check("flame: the end of a web address is not copied either", ends == ["page"] * 7, str(ends))
    check("flame: real script names still show", [flame.file_of(u) for u in ("file:///C:/x/app.js", "https://h/s/main.9f8a.js?v=3", "node:internal/modules/cjs/loader", r"C:\x\server.mjs", "")] == ["app.js", "main.9f8a.js", "loader", "server.mjs", "native"], "")

    ends = [flame.file_of(u) for u in ("https://h/reset/jane.doe@example.com.html", "https://h/reset/SECRET1.html", "https://h/u/SECRET1.php", "https://h/jane@x.org.js", "https://h/@jane/app.js", "file:///C:/x/index.html")]
    check("flame: a web PAGE is not named, it can be an email address", ends == ["page"] * 4 + ["app.js", "index.html"], str(ends))

    # Two different functions with the same name, file name and line are not one slow function.
    for what, one, two, want in (("two files of the same name", ("file:///a/one/index.js", 0), ("file:///a/two/index.js", 0), "#1"), ("a packed file with all on one line", ("file:///a/app.min.js", 100), ("file:///a/app.min.js", 900), "column 101")):
        same = [{"id": 2 + i, "callFrame": {"functionName": "run", "url": u, "lineNumber": 0, "columnNumber": c}, "positionTicks": [{"line": 1, "ticks": 1}] * (i % 2)} for i, (u, c) in enumerate((one, one, two, two))]
        big = {"id": 6, "callFrame": {"functionName": "slow", "url": "file:///a/s.js", "lineNumber": 0, "columnNumber": 0}}
        json.dump({"nodes": [dict(fn(1, "(root)", [2, 3, 4, 5, 6]))] + same + [big], "samples": [2, 3, 4, 5, 6], "timeDeltas": [15, 15, 15, 15, 40]}, open(p("s.cpuprofile"), "w"))
        code, out = run("flame.py", "cpuprofile", p("s.cpuprofile"), "--out", T, "--name", "s")
        check("flame: does not add up " + what, re.search(r"where\n +40\.0% +40\.0% +slow", out) is not None and want in out, out)

    # What a line took itself, and what its whole function took. And two scripts that a program made up under one name.
    call = lambda i, n, u, s, kids, line: {"id": i, "callFrame": {"functionName": n, "url": u, "scriptId": s, "lineNumber": 0, "columnNumber": 0}, "children": kids, "positionTicks": [{"line": line, "ticks": 1}]}
    json.dump({"nodes": [dict(fn(1, "(root)", [2])), call(2, "outer", "file:///a/o.js", "1", [3, 4, 5], 7), call(3, "run", "index.js", "2", [], 1), call(4, "run", "index.js", "3", [], 1), call(5, "slow", "file:///a/s.js", "4", [], 3)],
               "samples": [2, 3, 4, 5], "timeDeltas": [10, 25, 25, 40]}, open(p("t.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("t.cpuprofile"), "--out", T, "--name", "u")
    json.dump({"nodes": [{"id": 1, "callFrame": {"functionName": "work", "url": "file:///C:/x/a.js", "lineNumber": -1, "columnNumber": -1}, "positionTicks": [{"line": 0, "ticks": 1}]}],
               "samples": [1], "timeDeltas": [100]}, open(p("zero.cpuprofile"), "w"))
    zero = run("flame.py", "cpuprofile", p("zero.cpuprofile"), "--name", "zero", "--out", T)[1]
    check("flame: no such thing as line 0", "work (a.js)" in zero and "line 0" not in zero, zero)
    check("flame: the total of a line is that of its whole function", re.search(r"10\.0% +100\.0% +line 7 of outer", out) is not None and "the function around it" in out, out)
    check("flame: two scripts made up under one name are not added up", re.search(r"where\n +40\.0% +40\.0% +line 3 of slow", out) is not None and "#2" in out, out)

    json.dump({"nodes": [dict(fn(1, "(root)", [3, 4, 5])), call(3, "run", "file:///a/i.js", "2", [], 1), call(4, "run", "file:///a/i.js", "3", [], 1), call(5, "slow", "file:///a/s.js", "4", [], 3)],
               "samples": [3, 4, 5], "timeDeltas": [25, 25, 50]}, open(p("w.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("w.cpuprofile"), "--out", T, "--name", "w")
    check("flame: one file that was loaded twice is added up, and it says so", re.search(r"50\.0% +50\.0% +line 1 of run \(i\.js, loaded 2 times", out) is not None, out)

    fn2 = {"id": 2, "callFrame": {"functionName": "slow", "url": "file:///a.js", "lineNumber": 9}}
    json.dump({"nodes": [dict(fn(1, "(root)", [2])), fn2], "samples": [2, 2], "timeDeltas": [5, 5]}, open(p("z.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("z.cpuprofile"), "--out", T, "--name", "z")
    check("flame: no line detail, so it says where the function STARTS and does not call it the slow line", "a.js, starts at line 10" in out and "NOTE" in out, out)
    open(p("deep.txt"), "w").write(";".join("f%d" % i for i in range(5000)) + " 10\na;b 3\n")
    code, out = run("flame.py", "folded", p("deep.txt"), "--out", T, "--name", "deep")
    check("flame: 5,000 calls inside each other", code == 0 and os.path.exists(p("flame-deep.html")), out[-300:])
    # A recorder that is missing, that fails, or that saw nothing: the last good recording has to survive all three.
    open(p("flame-keep.folded"), "w").write("a;b 5\n")
    spy, argv, trouble = flame.spy, sys.argv, []
    for how in ("missing", "fails", "empty"):
        def recorder(args, how=how, **k):
            if how == "empty":
                open(args[args.index("-o") + 1], "w").close()
            return subprocess.CompletedProcess(args, 1 if how == "fails" else 0, "", "")
        flame.spy = (lambda: sys.exit("no recorder")) if how == "missing" else (lambda: "recorder")
        flame.subprocess = type("Fake", (), {"run": staticmethod(recorder)})
        sys.argv = ["flame.py", "pid", "1", "--out", T, "--name", "keep"]
        try:
            flame.main()
            trouble.append(how + ": passed for a recording")
        except SystemExit:
            pass
        if open(p("flame-keep.folded")).read() != "a;b 5\n":
            trouble.append(how + ": the old one is gone")
    flame.spy, flame.subprocess, sys.argv = spy, subprocess, argv
    check("flame: a recording that is missing, fails or is empty leaves the last good one alone", not trouble, str(trouble))

    # Code typed on the command line, and a recording that saw nothing.
    def watched(cmdline, saw):
        def recorder(args, **k):
            open(args[args.index("-o") + 1], "w").write(saw)
            return subprocess.CompletedProcess(args, 0, "", "")
        flame.spy, flame.subprocess, sys.argv = (lambda: "recorder"), type("Fake", (), {"run": staticmethod(recorder)}), ["flame.py", "run", "--out", T, "--name", "typed", "--"] + cmdline
        try:
            flame.main()
        except SystemExit as e:
            return str(e)
        finally:
            flame.spy, flame.subprocess, sys.argv = spy, subprocess, argv
        return open(p("flame-typed.html"), encoding="utf-8").read()
    pages = [watched(c, "main;hot 9\n") for c in (["-cprint('SECRET1')"], ["-c", "print('SECRET1')"], ["-mSECRET1"], ["-Xa=SECRET1", "-c", "1"])]
    check("flame: code typed on the command line is not in the picture", all("hot" in x and "SECRET1" not in x for x in pages), "")
    said = watched(["-c", "1"], "")
    check("flame: an empty recording does not claim to know why", "No samples" in said and "does not say why" in said, said)

    code, out = run("flame.py", "run", "--seconds", "1", "--out", T, "--name", "gone", "--", p("not_there.py"), "SECRET123")
    page = p("flame-gone.html")
    check("flame: a failed recording is an error, and no argument is ever copied", code != 0 and not os.path.exists(page) and "SECRET123" not in out, out)
    if shutil.which("py-spy") and sys.platform != "darwin":        # a Mac asks for the administrator password first
        open(p("hot.py"), "w").write("import time\ndef hot():\n    t = time.time()\n    while time.time() - t < 3: sum(range(500))\nhot()\n")
        for again in range(3):                          # py-spy itself sometimes looks before the program is ready. Then it says so
            code, out = run("flame.py", "run", "--seconds", "10", "--out", T, "--name", "hot", "--", p("hot.py"), "SECRET123")
            if "before the program is ready" not in out:
                break
        check("flame: watches a real program and names the slow function", code == 0 and re.search(r"where\n +\d+\.\d% +\d+\.\d% +hot ", out) is not None and "SECRET123" not in out + open(p("flame-hot.html"), encoding="utf-8").read(), out)
        open(p("dies.py"), "w").write(open(p("hot.py")).read() + "raise SystemError('SECRET123')\n")
        code, out = run("flame.py", "run", "--seconds", "10", "--out", T, "--name", "dies", "--", p("dies.py"))
        check("flame: says so when the program crashed", "crashed" in out and "SECRET123" not in out, out)

    for f, text in (("quiet.py", ""), ("tells.py", "sys.stderr.write('12 orders')\n"), ("clock.py", "sys.stderr.write(str(time.time()))\n")):
        open(p(f), "w").write("import sys, time\n" + text + "print('Done')\n")
    pair = lambda a, b: ("--before", '"%s" "%s"' % (sys.executable, p(a)), "--after", '"%s" "%s"' % (sys.executable, p(b)), "-n", "3", "--same-output")
    code, out = run("bench.py", *pair("tells.py", "quiet.py"))
    check("bench: a report that went missing from the error stream is refused", code != 0 and "error stream" in out, out)
    code, out = run("bench.py", *pair("clock.py", "clock.py"))
    check("bench: an error stream that always changes needs your word for it", code != 0 and "--answer-only" in out, out)
    code, out = run("bench.py", *pair("clock.py", "clock.py"), "--answer-only")
    check("bench: and with your word it goes on", code == 0 and "same answer both ways: yes" in out, out)
    for f, t in (("ones.txt", "1 " * 9), ("zeros.txt", "0 " * 9)):
        open(p(f), "w").write(t)
    for f, t in (("s1.txt", "1.0 " * 15), ("s2.txt", "0.97 " * 15), ("ms1.txt", "1000 " * 15), ("ms2.txt", "970 " * 15)):
        open(p(f), "w").write(t)
    said = [re.search(r"VERDICT: ([A-Z ]+)", run("bench.py", "--numbers", p(b), p(a))[1]).group(1) for b, a in (("s1.txt", "s2.txt"), ("ms1.txt", "ms2.txt"))]
    check("bench: exactly 3% is not over 3%, in seconds and in milliseconds", said == ["NO REAL DIFFERENCE"] * 2, str(said))
    for f, t in (("nan.txt", "1 2 nan 3"), ("empty.txt", ""), ("word.txt", "1 two 3"), ("four.txt", "100 " * 4), ("ten.txt", "50 " * 10)):
        open(p(f), "w").write(t)
    said = [run("bench.py", "--numbers", p(f), p("ones.txt")) for f in ("nan.txt", "empty.txt", "word.txt")]
    check("bench: a reading that is no number is refused", all(c != 0 and "STOPPED" in o and "Traceback" not in o for c, o in said), str(said))
    code, out = run("bench.py", "--numbers", p("four.txt"), p("ten.txt"))
    check("bench: four against ten can be told, and it does not say the opposite", "VERDICT: FASTER" in out and "hardly reach" not in out, out)
    import bench
    deal = lambda b, a: (lambda all_, n: sum(abs(sum(x) - n * sum(all_) / len(all_)) >= abs(sum(all_[:n]) - n * sum(all_) / len(all_)) - 1e-9 for x in itertools.combinations(all_, n)) / float(math.comb(len(all_), n)))(
        [sum(w < v for w in b + a) + sum(w <= v for w in b + a) for v in b + a], len(b))
    pairs = [([2] * 6 + [1] * 4, [1] * 10), ([1] * 4 + [2] * 6, [1] * 10), ([1] * 10, [2] * 6 + [1] * 4), ([100] * 4, [50] * 5), ([1, 5, 3, 8], [2, 2, 9, 4, 7]), ([3], [1, 2]), ([4, 4], [4, 4])]
    check("bench: the luck number is exact, whatever the order", all(abs(bench.luck(b, a)[0] - deal(b, a)) < 1e-12 for b, a in pairs), str([(bench.luck(b, a)[0], deal(b, a)) for b, a in pairs]))
    two = bench.luck([2.0] * 32 + [1.0] * 28, [2.0] * 18 + [1.0] * 42)[0]
    check("bench: sixty a side with only two values: 1.57% by hand, too", abs(two - 0.0156856) < 1e-6, str(two))
    pair3 = [3.0] * 1 + [2.0] * 39 + [1.0] * 40, [2.0] * 24 + [1.0] * 56
    check("bench: eighty a side with three values: 1.17%, counted", abs(bench.luck(*pair3)[0] - 0.0116984) < 1e-6, str(bench.luck(*pair3)[0]))
    rng, off = random.Random(7), []
    for n, kinds in [(60, 0), (60, 2), (60, 3), (70, 3), (60, 4), (60, 6)] * 6:         # the bell curve against the real count
        draw = (lambda m: [rng.gauss(m, 5) for _ in range(n)]) if not kinds else (lambda m: [float(round(rng.gauss(m, 5) / 20.0 * kinds)) for _ in range(n)])
        b, a, most = draw(100), draw(102), bench.COUNT
        exact = bench.luck(b, a)[0]
        bench.COUNT = 0
        off.append((exact, bench.luck(b, a)[0]))
        bench.COUNT = most
    check("bench: with hundreds of readings the bell curve is never the more lenient one", len({e for e, _ in off}) > 25 and all(k >= min(1, e * 1.1) for e, k in off if 0.001 < e < 0.2), str(off))
    off = []
    for n, late in [(8, 0.5), (10, 0.4), (10, 0.3), (20, 0.25), (5, 0.6)] * 6:          # few readings against many, and nearly all of them the same
        b, a, most = [16.0 + 17 * (rng.random() < late) for _ in range(n)], [16.0 + 17 * (rng.random() < 0.03) for _ in range(300)], bench.COUNT
        exact = bench.luck(b, a)[0]
        bench.COUNT = 0
        off.append((exact, bench.luck(b, a)[0]))
        bench.COUNT = most
    check("bench: nor with ten readings against hundreds", len({e for e, _ in off}) > 8 and all(k >= min(1, e * 1.1) for e, k in off if 0.003 < e < 0.2) and all(k >= 0.003 for _, k in off), str(off))
    import flame
    keep = flame.spy, flame.subprocess.run, sys.argv
    flame.spy, sys.argv = lambda: "py-spy", ["flame.py", "run", "--out", p("spy"), "--", p("mute.py"), "--note", "Jane Doe owes 500"]
    flame.subprocess.run = lambda args, **k: type("R", (), {"returncode": 1, "stdout": "", "stderr": "Error: could not start " + " ".join(args)})
    try:
        flame.main()
        said = "no error"
    except SystemExit as e:
        said = str(e)
    check("flame: when the recorder fails, what the script was given is not repeated", "could not read it" in said and "are not shown" in said and "Jane" not in said, said)
    sys.argv = ["flame.py", "run", "--out", p("spy"), "--", "-cprint('Jane owes 500')", "ab", "--color=blue"]
    try:
        flame.main()
    except SystemExit as e:
        said = str(e)
    flame.spy, flame.subprocess.run, sys.argv = keep
    check("flame: nor a short word, nor code that was typed in", "Jane" not in said and " ab" not in said and "blue" not in said and "are not shown" in said, said)
    frame = lambda i, name, url, kids=(): {"id": i, "callFrame": {"functionName": name, "url": url, "lineNumber": 3 if url else -1, "columnNumber": 0, "scriptId": "5" if url else "0"}, "children": list(kids)}
    nodes = [frame(1, "(root)", "", (2, 3, 4)), frame(2, "(program)", ""), frame(3, "f", "file:///C:/a/x.js"), frame(4, "(idle)", "")]
    json.dump({"nodes": nodes, "samples": [2, 3, 4], "timeDeltas": [9000, 1000, 50000]}, open(p("engine.cpuprofile"), "w"))
    good, hurt = {"nodes": [fn(1, "(root)", [2, 3]), fn(2, "hot", []), fn(3, "cold", [])], "samples": [2, 3, 3, 3], "timeDeltas": [100] * 4}, []
    for bad_ in ({}, {"timeDeltas": [100]}, {"timeDeltas": [100, None, 100, 100]}, {"nodes": good["nodes"] + [fn(4, "a", [5]), fn(5, "b", [4])], "samples": [2, 3, 4, 5]},
                 {"nodes": good["nodes"][:2] + [dict(fn(3, "cold", []), positionTicks=[{"line": 1}])]}, {"nodes": [fn(None, "(root)", [2, 3])] + good["nodes"][1:]}):
        json.dump(dict(good, **bad_), open(p("hurt.cpuprofile"), "w"))
        code, out = run("flame.py", "cpuprofile", p("hurt.cpuprofile"), "--out", T, "--name", "hurt")
        hurt.append((code != 0, "I cannot read" in out, "Traceback" in out))
    check("flame: a profile with missing times or a ring in it is refused", hurt == [(False, False, False)] + [(True, True, False)] * 5, str(hurt))
    json.dump({k: v for k, v in good.items() if k != "timeDeltas"}, open(p("hurt.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("hurt.cpuprofile"), "--out", T, "--name", "hurt")
    check("flame: a profile without any times says so", code == 0 and "has no times in it" in out and re.search(r"75\.0% +75\.0% +cold", out) is not None, out)
    check("flame: the picture also says when looks count equally", "has no times in it" in open(p("flame-hurt.html"), encoding="utf-8").read())
    for why, change in (("a duplicate id", {"nodes": good["nodes"] + [fn(2, "other", [])]}), ("an invalid time", {"timeDeltas": [100, float("nan"), 100, 100]})):
        json.dump(dict(good, **change), open(p("hurt.cpuprofile"), "w"))
        code, out = run("flame.py", "cpuprofile", p("hurt.cpuprofile"), "--out", T, "--name", "hurt")
        check("flame: rejects a profile with " + why, code != 0 and "I cannot read" in out and "Traceback" not in out, out)
    out = flame.read_cpuprofile(p("engine.cpuprofile"))
    check("flame: the engine's own work counts, waiting does not", sum(out.values()) == 10000 and len(out) == 2, str(out))
    json.dump({"nodes": nodes, "samples": [3] * 9 + [2] * 3}, open(p("no_times.cpuprofile"), "w"))
    code, out = run("flame.py", "cpuprofile", p("no_times.cpuprofile"), "--out", T, "--name", "no_times")
    check("flame: a profile without times counts its looks", code == 0 and "75.0%" in out, out)
    open(p("broken.cpuprofile"), "w").write("{")
    for i, hurt in enumerate(([{"id": 1}], [dict(nodes[0], children=[2]), dict(nodes[1], children=[3]), dict(nodes[2], children=[2])], [nodes[0]], nodes[:3] + [dict(nodes[3], children=[1])])):
        json.dump({"nodes": hurt, "samples": [2, 3, 3], "timeDeltas": [5, 5, 5]}, open(p("bad%d.cpuprofile" % i), "w"))
    said = [run("flame.py", "cpuprofile", p("bad%d.cpuprofile" % i)) for i in range(4)]
    check("flame: a damaged profile is no crash, no endless loop, and no half answer", all(c != 0 and "I cannot read" in o and "Traceback" not in o for c, o in said), str(said))
    code, out = run("flame.py", "pid")
    check("flame: pid without a number asks for it", code != 0 and "which program?" in out and "Traceback" not in out, out)
    said = [run("flame.py", *x) for x in (("cpuprofile", p("not_there.cpuprofile")), ("cpuprofile", p("broken.cpuprofile")), ("cpuprofile",), ("folded", p("not_there.txt")), ("folded",))]
    check("flame: a file that is missing or broken gets a plain answer, not a crash", all(c != 0 and "I cannot read" in o and "Traceback" not in o for c, o in said), str(said))
    two = bench.luck([1.0, 1.0], [0.0] * 35900 + [1.0 + i for i in range(98)])
    check("bench: two readings against 36,000 never win", two[0] >= 0.01, str(two))
    many = [[rng.gauss(m, 5) for _ in range(400)] for m in (100, 103)]
    t = time.time()
    k = bench.luck(*many)[0]
    check("bench: four hundred a side take no time", 0 < k < 1e-6 and time.time() - t < 2, str((k, time.time() - t)))
    for f, t in (("ties.txt", "2 " * 6 + "1 " * 4), ("ones10.txt", "1 " * 10), ("four100.txt", "100 " * 4), ("five50.txt", "50 " * 5)):
        open(p(f), "w").write(t)
    code, out = run("bench.py", "--numbers", p("ties.txt"), p("ones10.txt"))
    check("bench: 1.08% luck is not under 1 in 100", "NO REAL DIFFERENCE" in out and "1.08%" in out, out)
    code, out = run("bench.py", "--numbers", p("four100.txt"), p("five50.txt"))
    check("bench: it never says FASTER and that it cannot tell", "VERDICT: FASTER" in out and "1 in 100" not in out, out)
    for b, a, word in (("ones.txt", "zeros.txt", "FASTER"), ("zeros.txt", "ones.txt", "SLOWER"), ("zeros.txt", "zeros.txt", "NO REAL DIFFERENCE")):
        code, out = run("bench.py", "--numbers", p(b), p(a), "--unit", "cores")
        check("bench: %s to %s is %s, and never so many times as fast" % (b[:-4], a[:-4], word), code == 0 and "VERDICT: " + word in out and "x, 95" not in out, out)

    # The same warning, once on one side and nearly every time on the other: that is not the same.
    open(p("warns_once.py"), "w").write("import os, sys\nf = %r\nif not os.path.exists(f):\n    open(f, 'w').close(); sys.stderr.write('disk nearly full')\nprint('Done')\n" % p("w1"))
    open(p("warns_often.py"), "w").write("import os, sys\nf = %r\nn = int(open(f).read()) if os.path.exists(f) else 0\nopen(f, 'w').write(str(n + 1))\nif n != 2: sys.stderr.write('disk nearly full')\nprint('Done')\n" % p("w2"))
    code, out = run("bench.py", *(pair("warns_once.py", "warns_often.py")[:-2] + ("7", "--same-output")))
    check("bench: a warning that comes more often than before is refused", code != 0 and "how often" in out, out)

    open(p("first.py"), "w").write("import os\nf = %r\nprint(7 if os.path.exists(f) else 8)\nopen(f, 'w').close()\n" % p("flag"))
    open(p("steady.py"), "w").write("import time\ntime.sleep(.1)\nprint(7)\n")
    code, out = run("bench.py", "--before", '"%s" "%s"' % (sys.executable, p("steady.py")), "--after", '"%s" "%s"' % (sys.executable, p("first.py")), "-n", "5", "--same-output")
    check("bench: a wrong FIRST answer counts, warm-up or not", code != 0 and "same answer both ways: yes" not in out, out)

    code, out = run("stall.py", "2.5")
    seconds = re.findall(r"^(\d\d:\d\d:\d\d),[\d.]+,\d+,\d+$", out, re.M)
    check("stall: prints a line a second, and each second once", len(seconds) >= 1 and len(set(seconds)) == len(seconds), out)
    for script in ("stall.py", "bench.py", "flame.py") + (("heatmap.py", "starts.py") if WIN else ()):
        code, out = run(script, "--help")
        check("%s: --help works" % script[:-3], code == 0 and "usage" in out and "Traceback" not in out, out)
    for args in [("stall.py", "0"), ("stall.py", "nan"), ("bench.py", "--before", '"%s" "%s"' % (sys.executable, p("old.py")), "--after", '"%s" "%s"' % (sys.executable, p("old.py")), "-n", "0"),
                 ("flame.py", "pid", "1", "--seconds", "0")] + ([("heatmap.py", "--seconds", "0"), ("heatmap.py", "--every", "0"), ("starts.py", "--seconds", "-1")] if WIN else []):
        code, out = run(*args)
        check("%s: %s is refused in plain words" % (args[0][:-3], " ".join(args[-2:]) if args[0] != "stall.py" else args[1] + " seconds"), code == 2 and "Traceback" not in out and ("more" in out), out)
    code, out = run("stall.py", "0.3")
    check("stall: the last bit of a second is told, too", len(re.findall(r"^\d\d:\d\d:\d\d,[\d.]+,\d+,\d+$", out, re.M)) >= 1, out)

    if WIN:
        sys.path.insert(0, S)
        import heatmap
        import starts
        lines = [("curl.exe", r"C:\T\curl.exe --oauth2-bearer SECRET1 -T app.py", "curl"), ("node.exe", "node C:/x/hooks/run.mjs --key SECRET1", r"hooks\run.mjs"),
                 ("python.exe", '"C:\\Program Files\\Py\\python.exe" "C:\\My Apps\\job one.py" --token SECRET1', r"My Apps\job one.py"),
                 ("bash.exe", 'bash -c "\\"C:/a/b/pre.sh\\" SECRET1 x"', r"b\pre.sh"), ("python.exe", "python -m http.server SECRET1", "python -m http.server"),
                 ("python.exe", 'python -c "print(\'SECRET1.py\')"', "python")]
        lines += [("cmd.exe", r"cmd /d /c curl -T C:\private\SECRET1.py https://host/x", "cmd"), ("cmd.exe", r'cmd /c "C:\jobs\night.bat" SECRET1', r"jobs\night.bat"),
                  ("cmd.exe", r"cmd /s /c python C:\jobs\sum.py C:\private\SECRET1.py", r"jobs\sum.py"), ("cmd.exe", r"cmd /c cd C:\a && call C:\jobs\b.cmd", r"jobs\b.cmd"),
                  ("powershell.exe", r"powershell -NoProfile -Command Send-Mail C:\private\SECRET1.ps1", "powershell"),
                  ("powershell.exe", "powershell -c \"& 'C:\\my jobs\\t.ps1' SECRET1\"", r"my jobs\t.ps1"), ("powershell.exe", r"powershell -NoProfile -ExecutionPolicy Bypass -File C:\jobs\t.ps1 SECRET1.ps1", r"jobs\t.ps1"),
                  ("bash.exe", "bash -lc 'cat /home/me/SECRET1.sh'", "bash"), ("powershell.exe", r'powershell -noexit -command "try { . \"C:\ed\hook.ps1\" SECRET1 } catch {}"', r"ed\hook.ps1"), ("python.exe", r"python -u -W ignore C:\jobs\t.py C:\private\SECRET1.py", r"jobs\t.py"),
                  ("python.exe", r"python C:\jobs\noending C:\private\SECRET1.py", "python"), ("wscript.exe", r'wscript //B "C:\jobs\quiet.vbs" SECRET1', r"jobs\quiet.vbs")]
        got = [heatmap.label_of(n, c) for n, c, _ in lines]
        check("labels name the script and nothing else", got == [w for _, _, w in lines], str(got))
        cmds = ["curl -H 'Authorization: Bearer SECRET1'", "curl --oauth2-bearer SECRET1 x", "x --password=SECRET1", "git clone https://me:SECRET1@host/x",
                "curl -u me:SECRET1 x", "t --key sk-SECRET1aaaaaaaaaaaa", "mysql --pwd SECRET1"]
        stuck = ["curl -dSECRET1 https://host", "mysql -pSECRET1 db", "curl -uSECRET1:x y", "tool -tokenSECRET1", "x --password=SECRET1", "powershell -NoProfile -File x.ps1 -Token SECRET1"]
        check("starts: a value glued to its option is not shown", not any("SECRET1" in starts.shown(c, False) for c in stuck) and "-NoProfile" in starts.shown(stuck[-1], False), str([starts.shown(c, False) for c in stuck]))
        handed = [heatmap.label_of(n, c) for n, c in (("bash.exe", 'bash -c "/usr/bin/cat notes/SECRET1.sh"'), ("bash.exe", "bash -c '/bin/cp a/SECRET1.sh b'"), ("cmd.exe", r"cmd /c /tools/show x\SECRET1.cmd"),
                                                          ("python.exe", "python - ClientA/SECRET1.py"), ("node.exe", "node - SECRET1.js"), ("bash.exe", "bash -s SECRET1.sh"), ("node.exe", "node --some-new-option SECRET1.js app.js"),
                                                          ("node.exe", "node --eval=1 ClientA/SECRET1.js"), ("node.exe", "node --print=1 SECRET1.js"), ("node.exe", "node --test-name-pattern=x --eval=1 SECRET1.js"), ("node.exe", "node -p1 SECRET1.js"))]
        check("heatmap: a file handed to a program is not the script", "SECRET1" not in "".join(handed), str(handed))
        os.makedirs(p("my jobs"))
        open(p(r"my jobs\night run.cmd"), "w").close()
        there = p(r"my jobs\night run.cmd")
        shells = [("cmd.exe", r"cmd /c dir *.js;SECRET1.js", "cmd"), ("cmd.exe", "cmd /c echo one;SECRET1.js", "cmd"), ("cmd.exe", "cmd /c dir;SECRET1.js", "cmd"), ("bash.exe", "bash -c 'cd /x; ./b/run.sh'", r"b\run.sh"),
                  ("cmd.exe", r"cmd /c C:\Windows\System32\findstr SECRET1 old.py", "cmd"), ("cmd.exe", r'cmd /c "C:\Windows\System32\findstr SECRET1 old.py"', "cmd"), ("cmd.exe", r'cmd /c "findstr SECRET1 old.py" & dir', "cmd"),
                  ("cmd.exe", r'cmd /c start "SECRET1.js" C:\a\jobs\x.cmd', r"jobs\x.cmd"), ("cmd.exe", 'cmd /c "%s"' % there, r"my jobs\night run.cmd"), ("cmd.exe", 'cmd /c ""%s" SECRET1"' % there, r"my jobs\night run.cmd"),
                  ("cmd.exe", "cmd /d /c echo apples ^& SECRET1.js", "cmd"), ("powershell.exe", 'powershell -c "Write-Host a `; SECRET1.ps1"', "powershell"), ("bash.exe", r"bash -c 'echo a \; SECRET1.sh'", "bash"),
                  ("powershell.exe", 'powershell -c "Get-Date # today; SECRET1.ps1"', "powershell"), ("cmd.exe", "cmd /c rem today & SECRET1.js", "cmd"), ("powershell.exe", r"powershell -c $x = 1; Set-Location C:\x; .\jobs\z.ps1", r"jobs\z.ps1"),
                  ("powershell.exe", "powershell -c \"'SECRET1.ps1'\"", "powershell"), ("powershell.exe", r"powershell -c $x = .\a\first.ps1; .\SECRET1.ps1", "powershell"), ("bash.exe", "bash -c 'x=$(./a/first.sh) ; ./SECRET1.sh'", "bash"),
                  ("powershell.exe", r"powershell -c $ErrorActionPreference = 'Stop'; & 'C:\my jobs\z.ps1'", r"my jobs\z.ps1"),
                  ("cmd.exe", r'cmd /c start /min "SECRET1.py" C:\a\new.py', r"a\new.py"), ("cmd.exe", r'cmd /c start /wait /d C:\x "SECRET1.py" C:\a\new.py', r"a\new.py"),
                  ("powershell.exe", r"powershell -c $x = first.ps1; .\SECRET1.ps1", "powershell"),
                  ("powershell.exe", "powershell -Command \"python -B -W 'ignore:see SECRET1.py here' C:/a/jobs/x.py\"", r"jobs\x.py"), ("bash.exe", "bash -c \"python3 -W 'ignore:see SECRET1.py here' /a/jobs/x.py\"", r"jobs\x.py"),
                  ("cmd.exe", "cmd /c echo.SECRET1.py", "cmd"), ("cmd.exe", "cmd /c (echo.SECRET1.py & echo.done)", "cmd"), ("cmd.exe", "cmd /c @((echo.SECRET1.py) & x)", "cmd"), ("cmd.exe", r"cmd /c (python C:\a\jobs\x.py & echo y)", r"jobs\x.py"),
                  ("cmd.exe", "cmd /c echo:SECRET1.py", "cmd"),
                  ("cmd.exe", "cmd /c python -m unittest SECRET1", "python -m unittest"), ("powershell.exe", "powershell -c \"'SECRET1 notes.ps1'\"", "powershell")]
        got = [heatmap.label_of(n, c) for n, c, _ in shells]
        check("heatmap: every shell is read by its own rules", got == [w for _, _, w in shells], str(got))
        plain = [heatmap.label_of(n, c) for n, c in (("python.exe", r"python -u -X utf8 C:\a\jobs\t.py x"), ("node.exe", "node --no-warnings --max-old-space-size=4096 --inspect C:/a/web/app.js"), ("bash.exe", "bash -x --norc C:/a/b/run.sh"))]
        check("heatmap: scripts behind everyday options still show", plain == [r"jobs\t.py", r"web\app.js", r"b\run.sh"], str(plain))
        glued = [heatmap.label_of(n, c) for n, c in (("python.exe", r"python -Xutf8 jobs\a.py SECRET1.py"), ("python.exe", r'python -Wignore -B "C:\my jobs\b.py"'), ("python.exe", 'python -W"ignore:see SECRET1.py" jobs/c.py'),
                 ("pwsh.exe", r'pwsh -NoProfile "jobs\Night Shift.ps1" -mode SECRET1.ps1'), ("powershell.exe", 'powershell "SECRET1 notes.ps1"'), ("cmd.exe", r"cmd /c @jobs\build.cmd"), ("cmd.exe", "cmd /c @echo.SECRET1.cmd"))]
        store = [heatmap.label_of(n, c) for n, c in (("python3.12.exe", r"python3.12.exe -u jobs\a.py SECRET1.py"), ("python3.exe", "python3 -c \"print('SECRET1.py')\""), ("pythonw3.13.exe", "pythonw3.13 jobs/b.pyw"), ("python3.11.exe", "python3.11 -m http.server"))]
        check("heatmap: the Python of the Microsoft Store shows its scripts, too", store == [r"jobs\a.py", "python3", r"jobs\b.pyw", "python -m http.server"], str(store))
        half_ = {"cores": {"x": 1.0}, "cols": 4, "rows": {"x": [1, 1, 1, 1]}, "seconds": 2.0, "procs": 1, "mem": {}, "starts": {}}
        pair = [heatmap.label_of(*x) for x in (("cmd.exe", "cmd /c python3.12 -m pip list"), ("python.exe", "python -B -mpip list"), ("python3.12.exe", "python3.12  -m pip list"), ("py.exe", "py -m pip list"))]
        launch = [heatmap.label_of(*x) for x in (("py.exe", r"py -3.12 jobs\a.py SECRET1"), ("pyw.exe", r"pyw jobs\a.py"), ("cmd.exe", r"cmd /c py -V:3.12 jobs\a.py"), ("py.exe", "py -c SECRET1.py"))]
        once = [heatmap.passed_on(*x) for x in ((r"cmd /c py -3 jobs\a.py x", r"py  -3 jobs\a.py x", "cmd.exe"), (r"py  -3 jobs\a.py x", r'"C:\P\python.exe" jobs\a.py x', "py.exe"),
                                                (r"py jobs\a.py x", r"C:\P\python.exe jobs\a.py y", "py.exe"))]
        check("heatmap: a script behind the py launcher shows, and is one start", launch == [r"jobs\a.py"] * 3 + ["py"] and once == [True, True, False], str((launch, once)))
        check("heatmap: the same job has the same name, whichever Python runs it", pair == ["python -m pip"] * 4, str(pair))
        grouped = [heatmap.label_of("python.exe", c) for c in ("python -Im pip list", "python -uBmpip list", "python -cmore data.py")]
        check("heatmap: -m can follow other flags in one word", grouped == ["python -m pip", "python -m pip", "python"], str(grouped))
        handed = [heatmap.passed_on(*pair) for pair in (
            ("python3.11 -m pip", "python3.12 -m pip", "python3.11.exe"),
            (r"C:\Python310\python.exe -m pip", r"C:\Python312\python.exe -m pip", "python.exe"),
            (r"C:\env\Scripts\python.exe -m pip", r"C:\base\python.exe -m pip", "python.exe"),
            ("py -3.12 -m pip", "python3.12 -m pip", "py.exe"),
            (r"C:\env\Scripts\python.exe -m pip", r"C:\Store\python.exe -m pip", "python.exe", "python3.12.exe"),
            (r"C:\Python310\python.exe -m pip", r"C:\Store\python.exe -m pip", "python.exe", "python3.12.exe"))]
        check("heatmap: only launchers hand the same module start on, the one for the Store's Python too", handed == [False, False, True, True, True, False], str(handed))
        for x in (r"C:\one\src\main.py", r"C:\two\src\main.py", "C:/two/src/MAIN.py", r"src\main.py", r"C:\one\src\only.py"):
            heatmap.label_of("python.exe", 'python "%s" SECRET1' % x)
        many = {k: len(v) for k, v in heatmap.PATHS.items() if k in (r"src\main.py", r"src\only.py")}
        calm = {k: v for k, v in dict(half_, same_name={r"src\<main>.py": 2}).items()}
        check("heatmap: the picture says so, too", "SAME NAME" in heatmap.page(calm, heatmap.machine(), 5, "t") and "&lt;main&gt;.py (2 files)" in heatmap.page(calm, heatmap.machine(), 5, "t") and "SAME NAME" not in heatmap.page(half_, heatmap.machine(), 5, "t"), "")
        check("heatmap: it knows when one name stands for two files", many == {r"src\main.py": 2, r"src\only.py": 1}, str(many))
        check("heatmap: a value glued to its option does not hide the script", glued == [r"jobs\a.py", r"my jobs\b.py", r"jobs\c.py", r"jobs\Night Shift.ps1", "powershell", r"jobs\build.cmd", "cmd"], str(glued))
        check("heatmap: a script behind start /min still shows", heatmap.label_of("cmd.exe", r'cmd /c start "" /min /b jobs\nightly.cmd') == r"jobs\nightly.cmd", "")
        os.makedirs(p("skill/scripts"), exist_ok=True)
        real_file, got = heatmap.__file__, []
        heatmap.__file__ = p("skill/scripts/heatmap.py")
        for enc in ("utf-8", "utf-8-sig", "utf-16"):
            open(p("skill/games.txt"), "w", encoding=enc).write("# mine\nMyGame.exe\nother\n")
            got.append(heatmap.game_running(["code.exe", "mygame.exe"]))
        open(p("skill/games.txt"), "wb").write("Pok\u00e9.exe\r\nMyGame.exe\r\n".encode("cp1252"))
        got.append(heatmap.game_running(["mygame.exe"]))
        heatmap.__file__ = real_file
        check("heatmap: your own list of games works however Windows saved it", got == ["mygame.exe"] * 4, str(got))
        said = [starts.shown(c, False) for c in ('git commit --message="fix --SECRET1 now"', "curl --data='a --SECRET1 b' http://x", 'python x.py "see --SECRET1"', 'python x.py "--SECRET1 is private"', 'git commit -m"a --SECRET1"',
                                                   'git -C "C:\\work\\\\" commit -m "see --SECRET1 now"', 'git commit -m don\'t "a \' --SECRET1 b"')]
        check("starts: a word inside a quoted value is not an option", "SECRET1" not in "".join(said) and said[0].startswith("--message"), str(said))
        like = ['curl --data "--SECRET1"', "curl --data '--SECRET1'", "curl --data --SECRET1", "curl -sd --SECRET1", 'git commit -m "-SECRET1"', 'x "--SECRET1"', "x -- --SECRET1", "python t.py -u --SECRET1"]
        said = [starts.shown(c, False) for c in like]
        check("starts: a value that looks like an option is not shown", "SECRET1" not in "".join(said) and said[0].startswith("--data"), str(said))
        said = " ".join(starts.shown(c, False) for c in ('curl "--data" --secret1', "curl '--data' --secret1", "tool --odd --data --secret1", "tool -q --data --secret1", 'python "t.py" -u --secret1', "python 't.py' -u --secret1", 'python "t.py" --verbose -- report --secret1'))
        check("starts: what follows a quoted or an unknown option is never shown", "secret1" not in said, said)
        said = [starts.shown(c, False) for c in ("git --no-pager log --oneline --stat", "node --max-old-space-size=4096 --inspect app.js", "powershell -NoProfile -ExecutionPolicy Bypass -File x.ps1")]
        check("starts: real options still show", [x.split("  (")[0] for x in said] == ["--no-pager --oneline --stat", "--max-old-space-size --inspect", "-NoProfile -ExecutionPolicy -File"], str(said))
        asked = []
        real, heatmap.command_line = heatmap.command_line, lambda pid: asked.append(pid) or ""
        heatmap.watch(0.3, 0.1, 0.1)
        names = {k[0]: v[0].lower() for k, v in heatmap.snapshot().items()}
        heatmap.command_line = real
        check("heatmap: only asks script hosts what they run", not [names[i] for i in asked if i in names and names[i] not in heatmap.SCRIPT_HOSTS], str({names.get(i) for i in asked}))
        check("starts: secrets are hidden in --full", not any("SECRET1" in starts.clean(c) for c in cmds), str([starts.clean(c) for c in cmds]))
        check("starts: by default only option names are shown", not any("SECRET1" in starts.shown(c, False) for c in cmds + [c for _, c, _ in lines]), "")
        quoted = [starts.shown(c, True) for c in ('tool --token="first second" --next', "tool --password 'first second' --next", 'curl -u "first second" --next',
                  'tool --session-id "first ""second"" third" --next', 'mysql -p"first second" --next',
                  'tool "--api-key=first second" --next', "curl -H 'Cookie: a=first; b=second' --next")]
        check("starts: the whole quoted value stays hidden in --full", all("[hidden]" in x and "first" not in x and "second" not in x and "--next" in x for x in quoted))
        inside = [r'tool "--api-key=first \"middle\" second" --next', 'tool "--token=first ""middle"" second" --next',
                  "curl -H 'Cookie: a=first''s; b=second' --next", 'curl -H "Authorization: first\'s second" --next',
                  'tool --key "first\\\nsecond" --next', 'curl -H " Cookie: a=first; b=second" --next',
                  subprocess.list2cmdline(["tool", '--token=first"second', "--next"]),
                  'tool "--token first second" --next', 'tool --token=[hidden]second --next', 'tool "--token" "first second" --next']
        inside += [subprocess.list2cmdline([app, arg + 'first "middle" second', "--next"]) for app, arg in
                   (("curl", "--header=Cookie: a="), ("curl", "--user="), ("curl", "-ume:"), ("curl", "--data-raw="), ("mysql", "-p"))]
        safe = [starts.shown(c, True) for c in inside]
        check("starts: embedded quotes and a literal [hidden] do not expose the rest", all(x.count("[hidden]") == 1 and
              not re.search("first|middle|second", x) and x.endswith(" --next") for x in safe))
        check("starts: cleaning again leaves the next option alone", all(starts.clean(x) == x for x in safe))
        check("starts: a short option cannot cover up another option and leave its value", "second" not in starts.shown('tool -u --token "first second"', True))
        check("starts: a missing closing quote hides the rest", starts.shown('tool "--token=first \\" second --next', True) == 'tool "--token=[hidden]"')
        row = __import__("collections").Counter()
        for i in range(10):
            heatmap.spread(row, 1.03, i * 1.03, (i + 1) * 1.03, 1.0, 10)      # one core, steady, looks that drift
        check("heatmap: steady work stays steady", all(abs(row[c] - 1.0) < 0.01 for c in range(9)) and abs(sum(row.values()) - 10.3) < 0.01, str(row))

        # Plant a busy script and a script that starts programs over and over, then ask who it is.
        open(p("planted_busy.py"), "w").write("import time\nt = time.time()\nwhile time.time() - t < 60: pass\n")
        open(p("planted_starter.py"), "w").write("import subprocess, time\nt = time.time()\nwhile time.time() - t < 60:\n    subprocess.run('cmd /c exit', creationflags=0x08000000); time.sleep(0.2)\n")
        kids = [subprocess.Popen([sys.executable, p(f)], creationflags=0x08000000) for f in ("planted_busy.py", "planted_starter.py")]
        try:
            time.sleep(1.5)
            code, out = run("heatmap.py", "--seconds", "8", "--out", T, "--name", "h1", "--top", "40")
            row = re.search(r"planted_busy\.py +([\d.]+)", out)
            check("heatmap: names the busy script, about 1 core", row is not None and float(row.group(1)) > 0.5, out)
            check("heatmap: sees programs starting over and over", re.search(r"STARTED MOST.*planted_starter\.py", out) is not None, out)
            check("heatmap: writes the picture and the data", os.path.exists(p("heatmap-h1.html")) and os.path.exists(p("heatmap-h1.json")), out)
            code, out = run("starts.py", "--seconds", "5", "--who", "planted_starter")
            code, found = run("starts.py", "--seconds", "4", "--who", "cmd.exe")
            check("starts: --who finds a program by its own name, too", re.search(r"< +\S*planted_starter\.py", found) is not None, found)
            check("starts: says who keeps starting them", re.search(r"cmd +< +\S*planted_starter\.py", out) is not None, out)
        finally:
            for k in kids:
                k.kill()
        code, out = run("heatmap.py", "--seconds", "8", "--out", T, "--name", "h2", "--compare", "last")
        check("heatmap: --compare last shows what shrank", "SINCE " in out and re.search(r"planted_busy\.py -", out) is not None, out)
        # Windows hands old ids to new programs: whoever ended may not send you to the program that has its id now.
        real, looks, born = (heatmap.snapshot, heatmap.command_line), [0], int((time.time() + heatmap.EPOCH) * 1e7)
        def quiet(*paths):
            snap = {(i, 1): ("python.exe", 0, 0.0, 4096, 0) for i in range(1, len(paths) + 1)}
            heatmap.snapshot, heatmap.command_line = lambda: snap, lambda i: 'python "%s"' % paths[i - 1]
            try:
                return heatmap.watch(0.01, 1, 0.01)
            finally:
                heatmap.snapshot, heatmap.command_line = real
        quiet_map = quiet("C:/one/src/run.py", "D:/two/src/run.py", "left/src/job.py", "right/src/job.py", "task.py", "task.py")
        note = heatmap.same_name(quiet_map)
        check("heatmap: memory alone can show both kinds of shared names", quiet_map["same_name"] == {r"src\run.py": 2} and
              quiet_map["relative"] == [r"src\job.py", "task.py"] and "RELATIVE" in note and "left" not in note and note in heatmap.page(quiet_map, heatmap.machine(), 5, "t"), note)
        check("heatmap: a fresh recording forgets the earlier paths", not heatmap.same_name(quiet("C:/one/src/run.py", "left/src/job.py")))
        def pretend():
            looks[0] += 1
            first = looks[0] <= 6
            return {(1, 1): ("explorer.exe", 0, 0.0, 1, 0), (42, 5 if first else born): ("python.exe", 1, 0.05 * (looks[0] if first else looks[0] - 6), 1, 0)}
        heatmap.snapshot, heatmap.command_line = pretend, lambda pid: r"python C:\a\old.py" if looks[0] <= 6 else r"python C:\a\new.py"
        top = heatmap.watch(1, 1, 0.1)["top_pid"]
        heatmap.snapshot, heatmap.command_line = real
        check("heatmap: only a program that still runs keeps its id", top[r"a\new.py"][0] == 42 and top[r"a\old.py"][0] == 0, str(top))
        looks[0], born, cmds = 0, int((time.time() + heatmap.EPOCH) * 1e7), {50: r"cmd /c python C:\a\old.py", 51: r"python C:\a\old.py"}
        def pretend():
            looks[0] += 1
            return dict([((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + [((50, born), ("cmd.exe", 1, 0.0, 1, 0)), ((51, born + 5), ("python.exe", 50, 0.1, 1, 0)), ((52, born + 6), ("conhost.exe", 50, 0.0, 1, 0))] * (looks[0] > 3))
        heatmap.snapshot, heatmap.command_line = pretend, lambda pid: cmds.get(pid, "")
        seen = heatmap.watch(1, 1, 0.1)["starts"]
        heatmap.snapshot, heatmap.command_line = real
        check("heatmap: a script behind cmd /c is one start, not two or three", seen == {r"a\old.py": 1}, str(seen))
        def world(new, cmds, every=0):
            """Starts counted while these programs show up. every: another one of the last kind at every look."""
            looks, born = [0], int((time.time() + heatmap.EPOCH) * 1e7)
            def pretend():
                looks[0] += 1
                rows = [((1, 1), ("explorer.exe", 0, 0.0, 1, 0)), ((60, 5), ("powershell.exe", 1, 0.0, 1, 0))]
                if looks[0] > 3:
                    rows += [((i, born + age), (name, up, 0.0, 1, 0)) for i, age, name, up in new]
                return dict(rows)
            heatmap.snapshot, heatmap.command_line = pretend, lambda pid: cmds.get(pid, "")
            try:
                return heatmap.watch(1, 1, 0.1)["starts"]
            finally:
                heatmap.snapshot, heatmap.command_line = real
        looks[0], born = 0, int((time.time() + heatmap.EPOCH) * 1e7)
        def pretend():
            looks[0] += 1
            return dict([((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + [((50, born), ("cmd.exe", 1, 0.0, 1, 0))] * (3 < looks[0] < 6) + [((51, born + 5), ("python.exe", 50, 0.1, 1, 0))] * (looks[0] > 5))
        heatmap.snapshot, heatmap.command_line = pretend, lambda pid: cmds.get(pid, "")
        seen = heatmap.watch(1, 1, 0.1)["starts"]
        heatmap.snapshot, heatmap.command_line = real
        check("heatmap: the same when the window is gone before the script shows up", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(51, 5, "python.exe", 50), (50, 0, "cmd.exe", 1)], {50: r"cmd /c python C:\a\old.py", 51: r"python C:\a\old.py"})
        check("heatmap: the same when Windows lists the child first", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(50, 0, "pwsh.exe", 1), (51, 5, "powershell.exe", 50)], {50: r"pwsh -File C:\one\src\run.ps1", 51: r"powershell -File C:\two\src\run.ps1"})
        check("heatmap: two different scripts with the same name are two starts", seen == {r"src\run.ps1": 2}, str(seen))
        seen = world([(50, 0, "powershell.exe", 1), (51, 5, "python.exe", 50)], {50: "powershell -Command \"python 'C:/my jobs/old.py' --x 1\"", 51: '"C:\\Py\\python.exe" "C:/my jobs/old.py" --x 1'})
        check("heatmap: a script behind PowerShell is one start, whatever the quotes", seen == {r"my jobs\old.py": 1}, str(seen))
        seen = world([(50, 0, "py.exe", 1), (51, 5, "python.exe", 50), (52, 9, "python.exe", 51)],
                     {50: r"py -3 C:\a\old.py --x 1", 51: r"C:\my\venv\Scripts\python.exe C:\a\old.py --x 1", 52: '"C:\\Program Files\\Py\\python.exe" C:\\a\\old.py --x 1'})
        check("heatmap: the python of a virtual environment starts the real one, and that is one start", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(51, 5, "python.exe", 1), (52, 9, "python.exe", 51)], {51: r"python C:\one\src\run.py C:\two\src\run.py", 52: r"python C:\two\src\run.py"})
        check("heatmap: a script that starts another one of the same name is two starts", seen == {r"src\run.py": 2}, str(seen))
        seen = world([(51, 5, "bash.exe", 1), (52, 9, "sh.exe", 51)], {51: r"bash C:/one/src/run.sh C:/two/src/run.sh", 52: r"sh C:/two/src/run.sh"})
        check("heatmap: the same with two shells", seen == {r"src\run.sh": 2}, str(seen))
        seen = world([(51, 5, "cmd.exe", 1), (52, 9, "python.exe", 51)], {51: r"cmd /c python C:\a\old.py %MODE%", 52: r"python C:\a\old.py fast"})
        check("heatmap: a %WORD% that cmd fills in does not make it two starts", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(51, 0, "cmd.exe", 1), (52, 5, "powershell.exe", 51)] + [(70 + i, 9 + i, "git.exe", 52) for i in range(3)], {51: "cmd", 52: "powershell"})
        check("heatmap: git started by a PowerShell that a cmd started is still called git", sum(n for k, n in seen.items() if k.endswith("> git")) == 3, str(seen))
        check("heatmap: two quotes inside quotes are one that belongs to the text",
              heatmap.label_of("powershell.exe", 'powershell -Command "python -W ""ignore:see accounts.py"" C:/a/jobs/x.py"') == r"jobs\x.py", "")
        private = ("cmd /c O'Brien\\lint.cmd --project Demo input.py", 'cmd /c "O\'Brien\\lint.cmd --project Demo input.py"', "cmd /c \"C:\\a\\lint.cmd --project Demo input.py", "powershell -Command O'Brien\\lint.cmd --project Demo input.py",
                   "powershell -Command \"'C:\\a\\lint.cmd --project Demo input.py'\"", "bash -c \"'lint.sh --project Demo input.py'\"", "cmd /c it's & C:\\a\\x.cmd it's Demo input.py")
        said = [heatmap.label_of(c.split()[0] + ".exe", c) for c in private]
        check("heatmap: an apostrophe in a path does not let the words behind it into the name", said[:2] == ["O'Brien\\lint.cmd"] * 2 and not any("Demo" in x or "input" in x for x in said), str(said))
        private = ('python "C:\\a\\runner --project Demo input.py', 'node "runner --project Demo input.js', "bash -c \"sh 'runner --project Demo input.sh\"")
        said = [heatmap.label_of(c.split()[0] + ".exe", c) for c in private]
        check("heatmap: a quote that never ends does not either", said == ["python", "node", "bash"], str(said))
        asked, real_ = [], os.path.isfile
        os.path.isfile = lambda f: asked.append(f) or real_(f)
        for c in (r'cmd /c "\\server\share\run --token SECRET1"', r"powershell -Command \\server\share\run --token SECRET1", r'cmd /c "//server/share/run --token SECRET1"', r"cmd /c run --token SECRET1"):
            heatmap.label_of(c.split()[0] + ".exe", c)
        os.path.isfile = real_
        check("heatmap: a command line is never looked up on a server", not asked, str(asked))
        os.makedirs(p("two words"), exist_ok=True)
        open(p("two words/my job.cmd"), "w").close()
        check("heatmap: a real file with spaces in its name still has its name", heatmap.label_of("cmd.exe", 'cmd /c "%s"' % p("two words\\my job.cmd")) == "two words\\my job.cmd", heatmap.label_of("cmd.exe", 'cmd /c "%s"' % p("two words\\my job.cmd")))
        seen = world([(50, 0, "bash.exe", 1), (51, 5, "python.exe", 50)], {50: 'bash -f -c "python C:/a/old.py"', 51: "python C:/a/old.py"})
        check("heatmap: bash -f -c is one start", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(50, 0, "powershell.exe", 1), (51, 5, "python.exe", 50)], {50: r"powershell -NoProfile -Command python C:\a\old.py -f data.csv", 51: r"python C:\a\old.py -f data.csv"})
        check("heatmap: an option of the script is not an option of PowerShell", seen == {r"a\old.py": 1}, str(seen))
        seen = world([(50, 0, "bash.exe", 1), (51, 5, "bash.exe", 50)], {50: r"bash C:/a/old.sh C:/a/old.sh -c", 51: r"bash C:/a/old.sh -c"})
        check("heatmap: nor one of bash", seen == {r"a\old.sh": 2}, str(seen))
        two = r"cmd /c python C:\a\old.py & python C:\a\old.py"
        seen = world([(50, 0, "cmd.exe", 1), (51, 5, "python.exe", 50), (52, 9, "python.exe", 50)], {50: two, 51: r"python C:\a\old.py", 52: r"python C:\a\old.py"})
        check("heatmap: twice through one command window is two starts", seen == {r"a\old.py": 2}, str(seen))
        seen = world([(53, 12, "python.exe", 52), (52, 9, "python.exe", 50), (51, 7, "python.exe", 54), (54, 5, "python.exe", 50), (50, 0, "cmd.exe", 1)],
                     {50: two, 54: r"C:\v\python.exe C:\a\old.py", 51: r"C:\py\python.exe C:\a\old.py", 52: r"C:\v\python.exe C:\a\old.py", 53: r"C:\py\python.exe C:\a\old.py"})
        check("heatmap: the same with a virtual environment, and listed backwards", seen == {r"a\old.py": 2}, str(seen))
        last = heatmap.page({"cores": {"x": 1.0}, "cols": 92, "every": 1.0, "rows": {"x": [0] * 90 + [1, 0]}, "seconds": 91.1, "procs": 1, "mem": {}, "starts": {}}, heatmap.machine(), 5, "t")
        check("heatmap: the short column at the end counts for as long as it lasted", "90 to 91.1 s: 0.91 cores" in last, "")
        five = {"cores": {"x": 1.0}, "cols": 3, "every": 2.0, "rows": {"x": [1, 1, 1]}, "seconds": 5.0, "procs": 1, "mem": {}, "starts": {}}
        five = heatmap.page(five, heatmap.machine(), 5, "t")
        check("heatmap: five seconds in steps of two are 0 to 2, 2 to 4 and 4 to 5", all(x in five for x in ("0 to 2 s", "2 to 4 s", "4 to 5 s")), "")
        seen = world([(70 + i, i, "git.exe", 60) for i in range(3)], {60: "powershell"})
        check("heatmap: three starts of git from an open window are three", sum(seen.values()) == 3, str(seen))
        real_ = heatmap.snapshot, heatmap.command_line, sys.argv, time.sleep
        born, turn = int((time.time() + heatmap.EPOCH) * 1e7), [0]
        def pretend():
            turn[0] += 1
            return dict([((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + [((50, born), ("cmd.exe", 1, 0.0, 1, 0)), ((51, born + 5), ("python.exe", 1, 0.0, 1, 0))] * (turn[0] > 1))
        heatmap.snapshot, heatmap.command_line = pretend, lambda pid: {50: r"cmd /c python C:\a\old.py", 51: r"python -u C:\a\old.py"}.get(pid, "")
        sys.argv, said = ["starts.py", "--seconds", "0.2", "--who", "cmd.exe"], io.StringIO()
        with contextlib.redirect_stdout(said):
            starts.main()
        heatmap.snapshot, heatmap.command_line, sys.argv, _ = real_
        check("starts: --who cmd.exe leaves out a Python with the same label", [float(x) <= 300 for x in re.findall(r"^ *(\d+) .*old\.py", said.getvalue(), re.M)] == [True] and "-u" not in said.getvalue(), said.getvalue())
        def ask_starts(new, cmds, *more):
            """What starts.py says while these programs show up: (id, age, name, who started it)."""
            turn, keep, said = [0], (heatmap.snapshot, heatmap.command_line, sys.argv), io.StringIO()
            def pretend():
                turn[0] += 1
                return dict([((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + [((i, born + age), (name, up, 0.0, 1, 0)) for i, age, name, up in new] * (turn[0] > 1))
            heatmap.snapshot, heatmap.command_line, sys.argv = pretend, lambda pid: cmds.get(pid, ""), ["starts.py", "--seconds", "0.2"] + list(more)
            try:
                with contextlib.redirect_stdout(said):
                    starts.main()
            finally:
                heatmap.snapshot, heatmap.command_line, sys.argv = keep
            return said.getvalue()
        got = ask_starts([(50, 0, "cmd.exe", 1), (51, 5, "python.exe", 50)], {50: r"cmd /c python C:\a\old.py", 51: r"python C:\a\old.py"})
        check("starts: a script behind cmd /c is one start, as in the heat map", r"started once: a\old.py" in got and "2 programs started" in got, got)
        versions = [(51, 5, "python3.12.exe", 50), (50, 0, "python3.10.exe", 1)]
        commands = {50: "python3.10 -m http.server 8000", 51: "python3.12 -m http.server 8000"}
        seen, got = world(versions, commands), ask_starts(versions, commands)
        check("two Python versions running the same module are two starts in both reports",
              seen == {"python -m http.server": 2} and got.count("  python -m http.server  <  ") == 2, str(seen) + got)
        for why, child, boss, kid, count in (
                ("Store handoff", "python3.12.exe", r'C:\env\Scripts\python.exe -m app "one two"', r'C:\Store\python.exe -m app "one two"', 1),
                ("two words", "python3.12.exe", r'C:\env\Scripts\python.exe -m app "one two"', r"C:\Store\python.exe -m app one two", 2),
                ("empty word", "python3.12.exe", r'C:\env\Scripts\python.exe -m app ""', r"C:\Store\python.exe -m app", 2),
                ("32 bit folder", "python3.12.exe", r"C:\Python310-32\python.exe -m app", r"C:\Store\python.exe -m app", 2),
                ("free threaded folder", "python3.12.exe", r"C:\Python313t\python.exe -m app", r"C:\Store\python.exe -m app", 2),
                ("same path", "python.exe", r"C:\Py\python.exe -m app", "C:/Py/python.exe -m app", 2),
                ("another launcher", "py.exe", r"C:\Py\python.exe -m app", "py -m app", 2)):
            new, cmds = [(51, 5, child, 50), (50, 0, "python.exe", 1)], {50: boss, 51: kid}
            seen, got = world(new, cmds), ask_starts(new, cmds)
            check("both reports count Python starts: " + why, seen == {"python -m app": count} and
                  ("started once: python -m app" in got if count == 1 else got.count("  python -m app  <  ") == 2), str(seen) + got)
        got = ask_starts(versions, {50: "python3.10 one/src/run.py", 51: "python3.12 two/src/run.py"})
        check("starts: warns about relative names", "RELATIVE" in got and r"src\run.py" in got and "one/" not in got, got)
        got = ask_starts([(50, 0, "cmd.exe", 1), (51, 5, "python.exe", 50), (52, 9, "python.exe", 50)], {50: r"cmd /c python C:\a\old.py & python C:\a\old.py", 51: r"python C:\a\old.py", 52: r"python C:\a\old.py"})
        check("starts: twice through one command window is two starts", r"started once" not in got and len(re.findall(r"  a\\old.py  <  ", got)) == 2, got)
        git = [(50, 0, "python.exe", 1), (51, 5, "git.exe", 50), (52, 7, "git.exe", 50), (53, 8, "git.exe", 1)]
        got = ask_starts(git, {50: r"python C:\a\sync.py", 51: "git status", 52: "git status", 53: "git status"}, "--who", r"a\sync.py > git")
        check("starts: --who takes a name the way the heat map writes it", got.count("  git  <  ") == 1 and "\n2 of them have" in got, got)
        git = [(50, 0, "python.exe", 1), (51, 5, "git.exe", 50), (52, 7, "python.exe", 50), (53, 8, "git.exe", 52), (54, 9, "git-remote.exe", 51)]
        got = ask_starts(git, {50: r"python C:\a\sync.py", 51: "git status", 52: r"python C:\a\other.py", 53: "git status", 54: "git-remote x"}, "--who", r"a\sync.py > git")
        check("starts: and only that one, not the git of another script below it, nor a helper of git", "\n1 of them have" in got, got)
        git = [(50, 0, "python.exe", 1), (51, 5, "git.exe", 50), (52, 7, "python.exe", 1), (53, 8, "git.exe", 52)]
        got = ask_starts(git, {50: r"python C:\a\sync.py", 51: "git status", 52: r"python C:\a\async.py", 53: "git status"}, "--who", "sync.py > git")
        check("starts: sync.py is not async.py", "\n1 of them have" in got, got)
        turn, keep, said = [0], (heatmap.snapshot, heatmap.command_line, sys.argv), io.StringIO()
        def pretend():
            turn[0] += 1
            rows = [((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + [((50, born), ("cmd.exe", 1, 0.0, 1, 0))] * (1 < turn[0] < 4) + [((51, born + 5), ("python.exe", 50, 0.0, 1, 0))] * (turn[0] > 1)
            return dict(rows)
        born = int((time.time() + heatmap.EPOCH) * 1e7)
        heatmap.snapshot, heatmap.command_line, sys.argv = pretend, lambda pid: {50: r"cmd /c python C:\a\old.py", 51: r"python C:\a\old.py"}.get(pid, ""), ["starts.py", "--seconds", "1.5", "--who", "old.py"]
        with contextlib.redirect_stdout(said):
            starts.main()
        heatmap.snapshot, heatmap.command_line, sys.argv = keep
        lived = re.search(r"^ *\d+ +[\d.]+ +(\d+)  a", said.getvalue(), re.M)
        check("starts: a script that outlives the window that started it is shown for as long as it ran", lived and int(lived.group(1)) > 1000, said.getvalue())
        turn[0], real_ = 0, (heatmap.snapshot, heatmap.command_line, sys.argv, time.sleep)
        def pretend():
            turn[0] += 1
            new = [((60, born + 9), ("shell.exe", 1, 0.0, 1, 0)), ((61, born + 10), ("both.exe", 60, 0.0, 1, 0)), ((62, born + 11), ("both.exe", 1, 0.0, 1, 0)), ((51, born + 5), ("alone.exe", 1, 0.0, 1, 0)), ((52, born + 6), ("conhost.exe", 51, 0.0, 1, 0)), ((53, born + 7), ("twice.exe", 1, 0.0, 1, 0)), ((54, born + 8), ("twice.exe", 1, 0.0, 1, 0))]
            return dict([((1, 1), ("explorer.exe", 0, 0.0, 1, 0))] + new * (turn[0] > 1))
        heatmap.snapshot, heatmap.command_line = pretend, lambda pid: ""
        sys.argv, said, none = ["starts.py", "--seconds", "0.2"], io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(said):
            starts.main()
        turn[0], sys.argv = 0, ["starts.py", "--seconds", "0.2", "--who", "nobody"]
        with contextlib.redirect_stdout(none):
            starts.main()
        heatmap.snapshot, heatmap.command_line, sys.argv, _ = real_
        check("starts: a program that started once is named, too", "started once: alone, shell\n" in said.getvalue() and "conhost, 1 time." in said.getvalue() and re.search(r"twice +< +explorer", said.getvalue()) is not None, said.getvalue())
        check("starts: two starts by two different programs are not \"once\"", len(re.findall(r"  both  <  ", said.getvalue())) == 2, said.getvalue())
        check("starts: --who that fits nothing says so", '0 of them have "nobody"' in none.getvalue() and "a minute " not in none.getvalue(), none.getvalue())
        half = heatmap.page({"cores": {"x": 1.0}, "cols": 4, "rows": {"x": [1, 1, 1, 1]}, "seconds": 2.0, "procs": 1, "mem": {}, "starts": {}}, heatmap.machine(), 5, "t")
        check("heatmap: half a second is not shown as 0", "0.5 to 1 s" in half and "0 to 0 s" not in half, "")
        said, then = io.StringIO(), {"when": "then", "machine": {"uptime_h": 1.0}, "cores": {}, "mem": {}}
        with contextlib.redirect_stdout(said):
            heatmap.compare({"cores": {}, "mem": {"p%d" % i: 0.14 * 2**30 for i in range(10)}}, then)
        check("heatmap: ten small changes add up, and that is not called nothing", "+1.40 in all" in said.getvalue() and "nothing moved" not in said.getvalue() and "no single program moved by 0.15" in said.getvalue(), said.getvalue())
        said = io.StringIO()
        earlier = dict(then, cores={"python3.12 -m pip": 0.75, "python -m pip": 0.25}, mem={"pythonw3.11 -m pip": 2**30})
        with contextlib.redirect_stdout(said):
            heatmap.compare({"cores": {"python -m pip": 1}, "mem": {"python -m pip": 2**29}}, earlier)
        check("heatmap: a renamed module keeps its cores and shows only the real memory change",
              "+0.00 in all" in said.getvalue() and said.getvalue().count(" -m ") == 1 and "python -m pip -0.50" in said.getvalue(), said.getvalue())
        old = json.load(open(p("heatmap-h1.json"), encoding="utf-8"))
        json.dump(old, open(p("heatmap-h3.json"), "w", encoding="utf-8"))
        os.makedirs(p("runs"))
        first = run("heatmap.py", "--seconds", "1", "--out", p("runs"), "--name", "a", "--compare", "last")
        open(p("runs/heatmap-empty.json"), "w").close()
        json.dump(dict(old, seconds=None), open(p("runs/heatmap-null.json"), "w", encoding="utf-8"))
        other = run("heatmap.py", "--seconds", "3", "--out", p("runs"), "--name", "b", "--compare", "last")
        again = run("heatmap.py", "--seconds", "1", "--out", p("runs"), "--name", "e", "--compare", "last")
        check("heatmap: --compare last says so when it passes over a newer run", "SINCE " in again[1] and "There is a newer run, but it took 3 s" in again[1], again[1])
        null = run("heatmap.py", "--seconds", "1", "--out", p("runs"), "--name", "d", "--compare", p("runs/heatmap-null.json"))
        check("heatmap: a recording that does not say how long it was is no crash", null[0] != 0 and "STOPPED" in null[1] and "Traceback" not in null[1], str(null))
        broken = run("heatmap.py", "--seconds", "1", "--out", p("runs"), "--name", "c", "--compare", p("runs/heatmap-empty.json"))
        check("heatmap: --compare last says why there is nothing to compare with, and an empty recording is no crash",
              first[0] == 0 and "there is no earlier run" in first[1] and other[0] == 0 and "about as long" in other[1] and broken[0] != 0 and "STOPPED" in broken[1] and "Traceback" not in first[1] + other[1] + broken[1], str((first, other, broken)))
        code, out = run("heatmap.py", "--seconds", "8", "--out", T, "--name", "h3", "--compare", p("heatmap-h3.json"))
        check("heatmap: comparing with a run of the same name still compares", re.search(r"planted_busy\.py -", out) is not None, out)
    else:
        code, out = run("heatmap.py", "--seconds", "2")
        check("heatmap: says plainly that it needs Windows", code != 0 and "Windows" in out, out)

print("\n%s" % ("ALL %d PASSED" % len(done) if not bad else "%d OF %d FAILED: " % (len(bad), len(done)) + ", ".join(bad)))
sys.exit(bool(bad))
