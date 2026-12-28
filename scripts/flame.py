"""FLAME GRAPH for ONE slow program: which line of code is the time going to?

    python flame.py pid 1234 [--seconds 30]              a Python program that is already running
    python flame.py run [--seconds 60] -- script.py args      start a Python script and watch it
    python flame.py cpuprofile FILE.cpuprofile            Node or Chrome (node --cpu-prof app.js makes one)
    python flame.py folded FILE                           stacks from anything: "a;b;c 12" per line

Writes flame-<label>.html (wide bar = lots of time, a bar sits under whoever called it) and prints the
ranked checklist. Python needs py-spy (pip install py-spy). It reads from outside and does not pause
the program (--nonblocking), so a few samples may be torn; that is fine for finding the big bar.
"""
import argparse
import collections
import html
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def spy():
    p = shutil.which("py-spy") or os.path.join(os.path.dirname(sys.executable), "Scripts", "py-spy.exe")
    if not os.path.exists(p):
        sys.exit("py-spy is not installed. Install it with:  python -m pip install py-spy")
    return p


def read_folded(path):
    out = collections.Counter()
    try:
        lines = open(path, encoding="utf-8", errors="replace").readlines()
    except (OSError, TypeError):
        sys.exit("I cannot read %s. Give me a file with one stack per line:  a;b;c 12" % os.path.basename(path or "nothing"))
    for line in lines:
        stack, _, n = line.rstrip().rpartition(" ")
        if stack and n.isdigit():
            out[tuple(stack.split(";"))] += int(n)
    return out


def file_of(url):
    """Only the name of the script. The rest of a web address can hold a name, a password or a token, and so
    can its last part (/reset/<token>, /reset/jane@home.html), so from the web only the name of a script is copied."""
    if not url:
        return "native"
    if url.split(":", 1)[0] in ("data", "blob", "javascript"):
        return "inline"
    path = re.sub(r"^[A-Za-z][\w+.-]*://[^/?#]*", "", re.split(r"[?#]", url)[0])
    last = re.split(r"[/\\]", path.rstrip("/"))[-1]
    here = re.match(r"file:|node:|[a-z]:[\\/]", url, re.I)      # a file on this computer. Anything else can be an address
    return "page" if not last or not here and not re.fullmatch(r"[\w.+-]{1,80}\.(?:[mc]?[jt]s|[jt]sx|vue|svelte|css|wasm)", last, re.I) else last


def tell_apart(frames):
    """(name, file, where it starts) for each function, so that no two different ones look the same. Two files can have
    the same name: then each gets a number. And in a packed file everything starts on line 1: then the column is told, too."""
    urls, columns, out = collections.defaultdict(list), collections.defaultdict(set), {}
    # a script that a program made up itself has only a name, and two of them can have the same one
    file = lambda f: "inline" if not f["url"] and str(f.get("scriptId") or 0) != "0" else file_of(f["url"])       # typed in or made up, not a part of Node
    which = lambda f: (f["url"], f.get("scriptId") if not re.match(r"[A-Za-z][\w+.-]*:", f["url"]) else "")
    copies = collections.defaultdict(set)                   # the same file, loaded more than once: added up, and it says so
    for f in frames.values():
        copies[f["functionName"], which(f), f["lineNumber"], f.get("columnNumber", 0)].add(f.get("scriptId"))
        if f["functionName"] != "(root)" and which(f) not in urls[file(f)]:
            urls[file(f)].append(which(f))
        columns[f["functionName"], which(f), f["lineNumber"]].add(f.get("columnNumber", 0))
    for nid, f in frames.items():
        name, same = file(f), urls[file(f)]
        out[nid] = (f["functionName"] or "(anonymous)", name + (" #%d" % (same.index(which(f)) + 1) if len(same) > 1 and which(f) in same else "")
                    + (", loaded %d times" % len(copies[f["functionName"], which(f), f["lineNumber"], f.get("columnNumber", 0)]) if f["url"] and len(copies[f["functionName"], which(f), f["lineNumber"], f.get("columnNumber", 0)]) > 1 else ""),
                    "" if f["lineNumber"] < 0 else "line %d" % (f["lineNumber"] + 1) + (", column %d" % (f.get("columnNumber", 0) + 1) if len(columns[f["functionName"], which(f), f["lineNumber"]]) > 1 else ""))
    return out


def read_cpuprofile(path, notes=None):
    try:
        p = json.load(open(path, encoding="utf-8"))
        nodes = {n["id"]: n for n in p["nodes"]}
        kids = [c for n in p["nodes"] for c in n.get("children", [])]
        whole = all(isinstance(n["callFrame"][k], t) for n in p["nodes"] for k, t in (("functionName", str), ("url", str), ("lineNumber", int)))
        # every function has one caller, nobody is his own, and every look belongs to a function that is in the file
        if not whole or len(set(kids)) < len(kids) or not set(kids) | set(p.get("samples", [])) <= set(nodes) or len(set(nodes) - set(kids)) != 1:
            raise ValueError("damaged")
        reach, todo = set(), list(set(nodes) - set(kids))       # from the first one on down. Whoever cannot be reached is in a ring that never ends
        while todo:
            nid = todo.pop()
            reach.add(nid)
            todo += nodes[nid].get("children", [])
        times = p.get("timeDeltas") or []
        numbers = times + [t[k] for n in p["nodes"] for t in n.get("positionTicks", []) for k in ("ticks", "line")]
        if None in nodes or len(nodes) != len(p["nodes"]) or reach != set(nodes) or times and len(times) != len(p.get("samples", [])):
            raise ValueError("damaged")
        if not all(type(x) in (int, float) and math.isfinite(x) for x in numbers):
            raise ValueError("damaged")
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        sys.exit("I cannot read %s as a profile. It has to be a .cpuprofile file from Node or Chrome." % os.path.basename(path or "nothing"))
    if p.get("samples") and not times:
        msg = "NOTE: this profile has no times in it, so every look counts the same. The shares are rougher than usual."
        print(msg + "\n")
        if notes is not None:
            notes.append(msg)
    parent = {c: n["id"] for n in p["nodes"] for c in n.get("children", [])}
    spent, seen = collections.Counter(), collections.Counter(p.get("samples", []))
    for sid, dt in zip(p.get("samples", []), p.get("timeDeltas") or [1] * len(seen and p["samples"])):        # no times in it? Then every look counts the same
        spent[sid] += max(dt, 0)
    out, known = collections.Counter(), tell_apart({k: n["callFrame"] for k, n in nodes.items()})
    for nid, us in spent.items():
        stack, ticks = [], [t for t in nodes.get(nid, {}).get("positionTicks", []) if t["ticks"] > 0]
        every = float(max(sum(t["ticks"] for t in ticks), seen[nid]))        # Node leaves out the looks where it did not know the line
        ticks = [t for t in ticks if t["line"] > 0]             # line 0 means that nobody knows which line it was, too
        name, where, begins = known.get(nid, ("", "", ""))
        name += " (starts at %s)" % begins if "column" in begins else ""
        while nid in nodes:
            f = nodes[nid]["callFrame"]
            if f["functionName"] != "(root)":
                stack.append(("%s (%s, starts at %s)" if known[nid][2] else "%s (%s)%s") % known[nid])       # Node's own parts have no line
            nid = parent.get(nid)
        if stack and not stack[-1].startswith("(idle) (native"):
            stack = tuple(reversed(stack))
            for t in ticks:                                 # the profile says which LINES the time went to
                out[stack + ("line %d of %s (%s:%d)" % (t["line"], name, where, t["line"]),)] += us * t["ticks"] / every
            unknown = us * (1 - sum(t["ticks"] for t in ticks) / every) if ticks else us
            if unknown > 1e-6 * us or not us:               # the rest stays with the function
                out[stack] += unknown
    return out


def draw(stacks, title, note):
    total = sum(stacks.values())
    root = {"n": total, "kids": {}}
    depth = 0
    for st, n in stacks.items():
        node = root
        depth = max(depth, len(st))
        for f in st:
            node = node["kids"].setdefault(f, {"n": 0, "kids": {}})
            node["n"] += n
    W, H, out = 1180.0, 19, []

    todo = [(root, 0.0, 0)]
    while todo:                                     # a list, not a function that calls itself: stacks can be thousands deep
        node, x, lvl = todo.pop()
        for name, k in sorted(node["kids"].items(), key=lambda kv: -kv[1]["n"]):
            w = W * k["n"] / total
            if w >= 1.5:
                pct = 100.0 * k["n"] / total
                step = "a" if pct >= 40 else "b" if pct >= 15 else "c" if pct >= 5 else "d"
                text = html.escape(name[:int(w / 6.6)]) if w > 40 else ""
                out.append('<g><title>%s\n%.1f%% of the time</title><rect class="%s" x="%.1f" y="%d" width="%.1f" height="%d" rx="2"/><text class="t%s" x="%.1f" y="%d">%s</text></g>' % (
                    html.escape(name), pct, step, x, lvl * H, max(w - 1.5, 0.8), H - 2, step, x + 5, lvl * H + 13, text))
                todo.append((k, x, lvl + 1))
            x += w
    css = """:root{color-scheme:light dark}body{margin:0;padding:28px;background:#fff;color:#191919;font:15px/1.5 system-ui,Segoe UI,sans-serif}h1{font-size:22px;margin:0 0 4px}p{color:#666;margin:0 0 16px;max-width:80ch}
.plot{overflow-x:auto}text{font-size:11.5px;pointer-events:none}.a{fill:#1757ac}.b{fill:#338ced}.c{fill:#9dc8f7}.d{fill:#cce3fd}.ta{fill:#fff}.tb,.tc,.td{fill:#191919}g:hover rect{stroke:#191919;stroke-width:1.5}
@media(prefers-color-scheme:dark){body{background:#191919;color:#efefef}p{color:#9c9c9c}.d{fill:#0e3d7e}.c{fill:#1757ac}.b{fill:#338ced}.a{fill:#cce3fd}.ta,.tb{fill:#191919}.tc,.td{fill:#efefef}g:hover rect{stroke:#efefef}}"""
    return """<!doctype html><meta charset="utf-8"><title>%s</title><style>%s</style><h1>%s</h1><p>%s Read it top down: each bar was called by the bar above it. Wide means slow, and the color stands out more the bigger the share. Hover for the full name.</p>
<div class="plot"><svg viewBox="0 0 %d %d" width="%d">%s</svg></div>""" % (html.escape(title), css, html.escape(title), html.escape(note), W, depth * H + 4, W, "".join(out))


def main():
    argv = sys.argv[1:]
    cmd = []
    if "--" in argv:
        i = argv.index("--")
        argv, cmd = argv[:i], argv[i + 1:]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["pid", "run", "cpuprofile", "folded"])
    ap.add_argument("what", nargs="?")
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--rate", type=int, default=100)
    ap.add_argument("--name", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs"))
    a = ap.parse_args(argv)
    if a.seconds < 1 or not 1 <= a.rate <= 1000:
        ap.error("--seconds has to be 1 or more, and --rate 1 to 1000")
    if a.mode == "pid" and not (a.what or "").isdigit():
        ap.error("which program? Give its number:  flame.py pid 1234")
    os.makedirs(a.out, exist_ok=True)
    if a.mode in ("pid", "run"):
        if a.mode == "run" and not (cmd and (cmd[0].startswith("-") or os.path.isfile(cmd[0]))):
            sys.exit("Which script? Put it after two dashes:  flame.py run -- script.py" if not cmd else "There is no script called " + os.path.basename(cmd[0]) + " here.")
        done = os.path.join(a.out, "flame-%s.folded" % a.name)
        tool, raw = spy(), done + ".new"            # an old recording stays until there is a new one, and never passes for it
        if os.path.exists(raw):
            os.remove(raw)
        args = [tool, "record", "--format", "raw", "--nonblocking", "--rate", str(a.rate), "--duration", str(a.seconds), "-o", raw]
        r = subprocess.run(args + (["--pid", a.what] if a.mode == "pid" else ["--", sys.executable] + cmd), capture_output=True, text=True)
        if r.returncode or not os.path.exists(raw):
            early = "Failed to get process executable name" in (r.stderr or "")
            told = (r.stderr or r.stdout)[-500:]
            if a.mode == "run":                     # it can repeat what the script was given, and that can be private
                told = "it stopped with code %s. Its own words are not shown here, because they can repeat what you gave the script. To read them, start the script yourself and use:  flame.py pid <its number>" % r.returncode
            sys.exit("py-spy could not read it: " + told + ("\nNow and then it looks before the program is ready, or after it ended. Look whether it still runs, then try again." if early else ""))
        stacks, note = read_folded(raw), "Python, %d looks a second." % a.rate
        if sum(stacks.values()):
            os.replace(raw, done)
        else:
            os.remove(raw)                          # an empty one does not push out a good one
        if a.mode == "run" and "Traceback (most recent call last)" in (r.stderr or ""):
            note += " The program CRASHED while it was being watched, so this is only the part before the crash."
            print("CAREFUL: the program crashed while it was being watched. This is only the part before the crash.\n")
    elif a.mode == "cpuprofile":
        notes = ["Node or Chrome CPU profile, idle time left out. (program) is the engine at work, outside of the scripts."]
        stacks = read_cpuprofile(a.what, notes)
        note = " ".join(notes)
        if not any(st[-1].startswith("line ") for st in stacks):
            note += " It has no line by line detail, so it shows which FUNCTION is slow and where that function starts, not the slow line."
            print("NOTE: this profile has no line by line detail. It shows which FUNCTION is slow and where that function starts, not the slow line.\n")
    else:
        stacks, note = read_folded(a.what), ""
    total = sum(stacks.values())
    if not total:
        sys.exit("No samples: nobody saw the program working. That does not say why. Maybe it was waiting (disk, network, a lock), maybe it was over too soon, "
                 "maybe the recorder missed it. If it runs long and uses almost no processor time, it is waiting: then time those calls instead.")
    own, incl, whole = collections.Counter(), collections.Counter(), collections.defaultdict(set)
    for st, n in stacks.items():
        own[st[-1]] += n
        for f in set(st):
            incl[f] += n
        if a.mode == "cpuprofile" and len(st) > 1 and st[-1].startswith("line "):
            whole[st[-2]].add(st[-1])                       # Node says how long each line took itself, not what it called. So give the total of its function
    if whole:
        for st, n in stacks.items():
            for line in {x for f in set(st) for x in whole.get(f, ())} - {st[-1]}:
                incl[line] += n
    path = os.path.join(a.out, "flame-%s.html" % a.name)
    # Only the name of the script. What follows it on the command line can be a password, and -c is followed by whole programs.
    what = (os.path.basename(cmd[0]) if os.path.isfile(cmd[0]) else "a Python command") if cmd else ("program %s" % a.what if a.mode == "pid" else os.path.basename(str(a.what)))
    open(path, "w", encoding="utf-8").write(draw(stacks, "Where the time goes: " + what, note))
    print("RANKED CHECKLIST: time spent IN each line (own), and in %s plus everything it calls (total)" % ("the function around it" if whole else "it"))
    print("%7s %7s  %s" % ("own", "total", "where"))
    for f, n in own.most_common(15):
        print("%6.1f%% %6.1f%%  %s" % (100.0 * n / total, 100.0 * incl[f] / total, f[:150]))
    print("\npicture: %s" % path)


if __name__ == "__main__":
    main()
