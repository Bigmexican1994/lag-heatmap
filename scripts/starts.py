"""WHO KEEPS STARTING THIS, AND WHY? The drill-down for a program the heat map shows starting over and over.

    python starts.py [--seconds 60] [--who TEXT] [--full]

Looks about 60 times a second and lists the programs that started more than once, with the chain of who
started whom. Those that started one single time are named in one line at the end, and --who shows any of them in full.
A script and the window that started it are one start: its life counts from the window's first moment.
Windows hands old ids to new programs, so a parent only counts if it is older than its child. Reads only.

Command lines carry passwords, so only words that start with a dash are shown (--token, never what follows it).
Those are option names, but now and then one is a value. So look before you share it.
--full shows the first 170 characters with known kinds of secrets hidden. That hiding is a net with holes: never paste
--full output anywhere public.
"""
import argparse
import collections
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import heatmap as H

# A value can contain spaces. An opening quote without a closing one hides the rest of the line.
ARG = r"""(?s:"(?:[^"\\]|\\.)*(?:"|\\?$)|'(?:[^'\\]|\\.)*(?:'|\\?$)|\\"(?:[^"\\]|\\[^"])*\\"|\\\\|(?<![\s=:])\\"(?=\S)|[^\s"'])+"""
PRIVATE = r"[\w-]*(?:key|token|secret|passw\w*|pwd|bearer|cookie|credential\w*|auth|session[\w-]*|signature)"
CURL = r"--(?:data(?:-\w+)*|form(?:-string)?|(?:proxy-)?user)"
# Start ARG at the opening quote for "--api-key=two words", at the value for --api-key="two words".
TOGETHER = r"(?:--header=)?(?:" + PRIVATE + r"|(?:proxy-)?authorization|" + CURL + r")(?:\s*[:=]\s*|\s+)|-[dFu](?![\"'])[\s=]*"
APART = r"(?<![\w-])" + PRIVATE + r"(?:[\"']?[\s:=]+|(?=[\"']))"
# A private field inside a longer quoted word can run to the end of it.
INSIDE = r"(?<!\S)(?=[\"'][^\"']+?(?<![\w-])" + PRIVATE + r"\s*[:=])"
HIDE = [(re.compile(p, re.I), r) for p, r in (
    (r"(://)[^/\s@\"']+@", r"\1[hidden]@"),                                             # https://name:password@host
    (r"(?:(?=([\"'])(" + TOGETHER + r"))|(" + APART + r")|" + INSIDE + r")" + ARG, r"\1\2\3[hidden]\1"),
    (r"((?:proxy-)?authorization[\"'\s:=]+)[^\"'\r\n]+", r"\1[hidden]"),                 # the whole header, scheme and token
    (r"(\bmysql\w*(?:\.exe)?\"?\s(?:.*?\s)?)(?:(?=[\"'](-p))|(-p))" + ARG, r"\1\2\3[hidden]"),
    (r"(\s(?:-[dFu][\s=]*|" + CURL + r"[\s=]+|[\"'](?:-[dFu]|" + CURL + r")[\"'][\s=]+))" + ARG, r"\1[hidden]"),
    (r"\b(?:sk|pk|rk|ghp|gho|ghs|github_pat|glpat|xox[abeprs]|AKIA|ASIA|AIza|eyJ|hf|npm)[-_A-Za-z0-9.]{8,}", "[hidden]"),
    (r"(?<![\w\\/.-])[A-Za-z0-9_+=-]{32,}(?![\w\\/.-])", "[hidden]"))]                    # any long random looking word


def clean(text):
    for pat, to in HIDE:
        text = pat.sub(to, text)
    return text


# one dash and a whole word: only these are option names. Anything else can be a value glued to a letter (-psecret)
WHOLE = {"-noprofile", "-nop", "-noninteractive", "-nologo", "-noexit", "-executionpolicy", "-ep", "-file", "-command", "-windowstyle", "-encodedcommand",
         "-enc", "-sta", "-mta", "-inputformat", "-outputformat", "-version", "-jar"}


# Options that are never followed by a value. After any OTHER one the next word may be its value, even when it looks like an option itself
# (curl --data --secret), so then it is not shown. These lists only make the answer longer. A missing one never shows a secret.
FLAG = {"git": "--oneline --porcelain --short --show-toplevel --abbrev-ref --is-inside-work-tree --is-inside-git-dir --git-common-dir --absolute-git-dir --cached --staged --name-only"
               " --name-status --stat --numstat --all --verify --quiet --verbose --bare --paginate --literal-pathspecs --others --exclude-standard --prune --tags",
        "curl": "--silent --show-error --location --fail --insecure --verbose --head --include --compressed --globoff --http1.1 --http2 --ipv4 --ipv6",
        "node": "--inspect --inspect-brk --watch --test --enable-source-maps --expose-gc --interactive --preserve-symlinks --cpu-prof --heap-prof --prof",
        "python": "-u -B -E -I -O -OO -P -q -s -S -v -b -d -i",
        "powershell": "-noprofile -nop -noninteractive -nologo -noexit -sta -mta",
        "bash": "-l -i -x -e -u --login --norc --noprofile --posix"}


def shown(cmd, full):
    """What is safe to show of a command line."""
    if full:
        return re.sub(r"\s+", " ", clean(cmd))[:170]
    words = H._words(cmd, True)                         # one word per value, or a word inside it could pass for an option
    sure = set(H._words(cmd))                           # programs do not agree on 'single quotes', so it has to be a word both ways
    host = re.sub(r"\.exe$|[\d.]+$", "", re.split(r"[/\\]", words[0][0].lower())[-1]) if words else ""
    flags = set(FLAG.get({"pythonw": "python", "pwsh": "powershell", "sh": "bash"}.get(host, host), "").split())
    names, rest, value = [], 0, False                   # value: this word may belong to the option before it
    words = words[1:]
    for k, (w, at) in enumerate(words):
        if w == "--":                                   # nothing after this is an option
            rest += len(words) - k
            break
        hidden = value or (w, at) not in sure or cmd[at:at + 1] in "\"'"
        value = w.startswith("-") and "=" not in w and w.lower() not in flags and not w.startswith("--no-")      # hidden or not, it may be an option itself
        if not w.startswith("-") and host != "git":
            flags = set()                               # from here on they are the script's own options, and nobody knows those
        if hidden:
            rest += 1
            continue
        m = re.match(r"--[A-Za-z][\w-]*(?==|$)", w) or (re.match(r"-[A-Za-z]+$", w) if w.lower() in WHOLE else re.match(r"-[A-Za-z]", w))
        if m:
            names.append(m.group(0))
        rest += not m or m.group(0) != w
    return " ".join(names[:12]) + ("  (+%d word%s not shown)" % (rest, "s" * (rest > 1)) if rest else "") if words else ""


def on_map(known, k, depth=0):
    """The label that the heat map gives it: "x.py > git" for a git that x.py started."""
    name, lab, up = known[k][:3]
    if up in known and depth < 20 and name.lower() in H.HOSTS and lab.lower() == name.lower()[:-4]:
        return on_map(known, up, depth + 1).split(" > ")[0] + " > " + lab
    return lab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--who", default="", help="only show programs whose name, script or parents contain this")
    ap.add_argument("--full", action="store_true", help="show the first 170 characters of each command line, known kinds of secrets hidden")
    a = ap.parse_args()
    if not 0 < a.seconds < 1e6:
        ap.error("--seconds has to be more than zero")
    H.PATHS.clear()
    H.RELATIVE.clear()
    snap = H.snapshot()
    known, kids = {}, {}                    # key -> (name, label, parent key, what is safe to show, the whole line)

    def learn(k, v, ids):
        if k not in known:
            low = v[0].lower()
            cmd = H.command_line(k[0]) if low in H.HOSTS and low != "conhost.exe" else ""
            pk = ids.get(v[1])
            pk = pk if pk and pk != k and pk[1] <= k[1] else None
            known[k] = (v[0], H.label_of(v[0], cmd), pk, shown(cmd, a.full), cmd)
        return known[k]
    ids = {k[0]: k for k in snap}
    for k, v in snap.items():
        learn(k, v, ids)
    t0 = time.time()
    while time.time() - t0 < a.seconds:
        time.sleep(0.008)
        cur, now = H.snapshot(), time.time()
        ids.update({k[0]: k for k in cur})  # a parent that just ended is still the parent
        for k, v in cur.items():
            if k in known and k not in kids:
                continue
            learn(k, v, ids)
            kids[k] = (v[2], now)
    dur = time.time() - t0
    groups, times, fits = collections.defaultdict(list), collections.Counter(), 0
    want = a.who.lower()
    family, fresh = {}, {}                              # cmd /c python x.py is two programs and one start of x.py, just as in the heat map
    for k in sorted(kids, key=lambda k: k[1]):          # the oldest first, so whoever started one comes before it
        boss = known[k][2]
        same = boss in fresh and known[boss][1] == known[k][1]
        first = fresh.pop(boss) if same and H.passed_on(known[boss][4], known[k][4], known[boss][0], known[k][0]) else k
        family.setdefault(first, []).append(k)
        fresh[k] = first
    for k, all_ in family.items():
        cpu, last = sum(kids[x][0] for x in all_), max(kids[x][1] for x in all_)            # it can outlive the window that started it
        chain, p, names = [], known[k][2], [known[x][0] for x in all_]
        while p and p in known and len(chain) < 6:
            chain.append(known[p][1])
            names.append(known[p][0])
            p = known[p][2]
        if want and want not in " ".join([known[k][1]] + chain + names).lower() and not (" > " in want and ("\\" + on_map(known, k).lower()).endswith("\\" + want)):
            continue                                    # start by start: another cmd and another python can have the same label
        times[known[k][1]] += 1
        fits += len(all_)
        groups[(known[k][1], " < ".join(chain) or "(whoever started it is gone)")].append((k, cpu, last - (k[1] / 1e7 - H.EPOCH)))
    print("%d programs started in %.0f s = %.0f a minute, %.2f cores spent by them" % (len(kids), dur, 60 * len(kids) / dur, sum(c for c, _ in kids.values()) / dur))
    if want:
        print("%d of them have \"%s\" in their name, their script or in who started them%s" % (fits, a.who, "" if times else ". Nothing to show"))
        if not times:
            return
    note = H.same_name(H.name_info(times))
    if note:
        print(note)
    print("\n%9s %7s %8s  %s" % ("a minute", "cores", "life ms", "what  <  who started it  <  who started that"))
    for (lab, chain), rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        if not want and (times[lab] < 2 or lab == "conhost"):   # conhost only ever tags along
            continue
        print("%9.0f %7.3f %8.0f  %s  <  %s" % (60 * len(rs) / dur, sum(r[1] for r in rs) / dur, 1000 * statistics.median(max(r[2], 0) for r in rs), lab, chain))
        cmd = known[rs[-1][0]][3]
        if cmd:
            print("%28s%s" % ("", cmd))
    if not want:
        once, tags = sorted(k for k, n in times.items() if n == 1 and k != "conhost"), times["conhost"]
        if once:
            print("\nstarted once: " + ", ".join(once) + "\nTo see who started one of them:  --who NAME")
        if tags:
            print("\nleft out: conhost, %d time%s. It only comes along with the others" % (tags, "s" * (tags > 1)))


if __name__ == "__main__":
    main()
