"""WHERE DO THE SECONDS AND GIGABYTES GO? Watches the whole PC and ranks what it finds.

    python heatmap.py [--seconds 90] [--every 1] [--top 22] [--out DIR] [--name LABEL]
    python heatmap.py --compare last           also say what grew and what shrank since the last run
                                               that took about as long
    python heatmap.py --compare FILE.json      ... or since a run you name

Runs are kept in the skill's own runs folder, so any two days can be compared.

Writes heatmap-<label>.html (a picture: one row per program, one column per moment, stronger
color = more of the chip) and heatmap-<label>.json, and prints the ranked list.

It splits script hosts (python, powershell, node...) by the SCRIPT they run. Fifty short PowerShell
runs all read "powershell.exe" in Task Manager; here they are fifty runs of one named script.

It only looks. One bulk Windows call per look, no dependencies, no admin. It opens a process ONLY to
read the command line of a script host, never a game or any other app (anti-cheat software dislikes that).
"""
import argparse
import collections
import ctypes
import html
import json
import math
import operator
import os
import re
import struct
import subprocess
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if sys.platform != "win32" or struct.calcsize("P") != 8:
    sys.exit("This one needs 64 bit Python on Windows. flame.py, bench.py and stall.py run anywhere.")
ntdll = ctypes.WinDLL("ntdll")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenProcess.restype = ctypes.c_void_p
k32.CloseHandle.argtypes = [ctypes.c_void_p]
ntdll.NtQueryInformationProcess.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]
HOSTS = {"powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "cmd.exe", "python.exe", "pythonw.exe", "node.exe",
         "bash.exe", "sh.exe", "git.exe", "schtasks.exe", "tasklist.exe", "nvidia-smi.exe", "conhost.exe", "curl.exe", "wmic.exe"}
SCRIPT_HOSTS = {"powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "cmd.exe", "python.exe", "pythonw.exe", "node.exe", "bash.exe", "sh.exe"}
PYTHONS = {"python.exe", "pythonw.exe", "python3.exe", "py.exe", "pyw.exe"} | {"python%s3.%d.exe" % (w, n) for w in ("", "w") for n in range(6, 30)}      # the one from the Microsoft Store has its number in its name. py picks a Python and starts it
HOSTS |= PYTHONS
SCRIPT_HOSTS |= PYTHONS
EXT = r"\.(?:ps1|vbs|pyw?|m?js|cjs|bat|cmd|sh)"
EPOCH = 11644473600


def snapshot():
    """{(id, birth): (name, parent, cpu seconds, private bytes, disk+pipe bytes, working set)} in one call."""
    size = 0x200000
    while True:
        buf, need = ctypes.create_string_buffer(size), ctypes.c_ulong(0)
        st = ntdll.NtQuerySystemInformation(5, buf, size, ctypes.byref(need)) & 0xFFFFFFFF
        if st == 0:
            break
        if st != 0xC0000004:
            raise OSError("Windows refused the process list (0x%08X)" % st)
        size = need.value + 0x80000
    out, off = {}, 0
    while True:
        nxt = struct.unpack_from("<L", buf, off)[0]
        born, user, kern = struct.unpack_from("<qqq", buf, off + 32)
        ln = struct.unpack_from("<H", buf, off + 56)[0]
        ptr = struct.unpack_from("<Q", buf, off + 64)[0]
        pid, ppid = struct.unpack_from("<QQ", buf, off + 80)
        ws = struct.unpack_from("<Q", buf, off + 144)[0]
        priv = struct.unpack_from("<Q", buf, off + 200)[0]
        rd, wr = struct.unpack_from("<QQ", buf, off + 232)
        if pid:
            name = ctypes.wstring_at(ptr, ln // 2) if ptr and ln else "?"
            out[(pid, born)] = (name, ppid, (user + kern) / 1e7, priv, rd + wr, ws)
        if not nxt:
            return out
        off += nxt


def command_line(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_string_buffer(0x8000)
        if ntdll.NtQueryInformationProcess(h, 60, buf, 0x8000, None) != 0:
            return ""
        ln, ptr = struct.unpack_from("<H", buf, 0)[0], struct.unpack_from("<Q", buf, 8)[0]
        return ctypes.wstring_at(ptr, ln // 2) if ptr and ln else ""
    finally:
        k32.CloseHandle(h)


def words_of(cmd):
    """A command line cut into words, quotes respected. The first word is the program itself."""
    return [w for w, _ in _words(cmd)]


def _words(text, single=False):
    """[(word, where it starts)]. single: 'single quotes' count too, as they do inside PowerShell and bash.
    A quote can start in the middle of a word: --note="two words" is one word. When a quote never ends, nobody knows
    where its word stops. So that word gets a " in it, and then it is never taken for a name."""
    out, word, at, quote, i = [], [], None, "", 0
    while i < len(text):
        ch = text[i]
        if at is None and not ch.isspace():
            at = i
        if ch == "\\" and quote != "'":                 # Windows' own rule: before a quote two of them are one, and an odd one hides the quote
            n = len(text) - i - len(text[i:].lstrip("\\"))
            before = text[i + n:i + n + 1] == '"'
            hides = before and n % 2 == 1
            word.append("\\" * (n // 2 if before else n) + ('"' if hides else ""))
            i += n + hides
            continue
        if ch == quote == '"' and text[i + 1:i + 2] == '"':          # two of them inside quotes are one that belongs to the text
            word.append(ch)
            i += 1
        elif ch == quote:
            quote = ""
        elif not quote and (ch == '"' or single and ch == "'"):
            quote = ch
        elif ch.isspace() and not quote:
            if at is not None:
                out.append(("".join(word), at))
            word, at = [], None
        else:
            word.append(ch)
        i += 1
    if at is not None:
        out.append(("".join(word) + '"' * bool(quote), at))
    return out


# what may stand between "start" and the program it starts. The second set is followed by a value
START = {"/min", "/max", "/b", "/i", "/w", "/wait", "/low", "/normal", "/high", "/realtime", "/abovenormal", "/belownormal", "/shared", "/separate"}
START_VALUE = {"/d", "/node", "/affinity", "/machine"}


def _is_file(path):
    """Only a full path on a disk of this PC is ever looked up. Windows would send any other one to a server, with all the words in it."""
    if not re.match(r"[A-Za-z]:[\\/]", path):
        return False
    try:
        kind = ctypes.WinDLL("kernel32").GetDriveTypeW(path[:2] + "\\")
    except (OSError, AttributeError):
        return False
    return kind in (2, 3, 6) and os.path.isfile(path)                   # a stick, a disk, a disk in memory. 4 is a network drive


PATHS = collections.defaultdict(set)            # folder\file -> every full path that it was short for
RELATIVE = collections.Counter()               # the same short name may mean different files in different working folders


def _named(w):
    """folder\\file if this word is a script by its ending, or nothing."""
    if not re.fullmatch(r"[^\"|<>*?;,=]+" + EXT, w, re.I) or re.search(EXT + r"\s", w, re.I):       # ; , and = separate words for cmd, so it can be two things.
        return ""                                                   # and "x.cmd my notes.py" is a script and its words, not one name
    p = w.replace("/", "\\")
    folder = os.path.basename(os.path.dirname(p))
    label = (folder + "\\" if folder and not folder.endswith(":") else "") + os.path.basename(p)
    if re.match(r"[A-Za-z]:\\|\\\\", p):
        PATHS[label].add(os.path.normpath(p).lower())
    else:
        RELATIVE[label] += 1
    return label


# options that are followed by a value, so that the value is never taken for the script
VALUE = {"python": {"-W", "-X"}, "node": {"-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions", "--env-file"},
         "bash": {"-O", "-o", "--rcfile", "--init-file"},
         "powershell": {"-executionpolicy", "-ep", "-ex", "-exec", "-windowstyle", "-w", "-version", "-v", "-inputformat", "-outputformat", "-psconsolefile",
                        "-configurationname", "-workingdirectory", "-wd", "-settingsfile", "-custompipename"}}


FILE = ("-file", "-f", "-fi", "-fil")           # PowerShell's option for "run this script file"


WHICH = r"-\d[\d.]*(?:-\d+)?|-V:\S+"           # py -3.12 x.py: which Python it has to be
# options that stand alone. After any other one the next word may be its value, so then no name is shown at all
ALONE = {"python": r"-[bBdEiIOPqsSuvx]+|-[WX].+|--|" + WHICH,
         "bash": r"-[abefhiklmnprtuvxBCEHPT]+|--|--(login|norc|noprofile|posix|verbose|restricted|noediting)",
         "node": r"--|-i|--no-[\w-]+|--[\w-]+=.*|--inspect(-brk|-wait)?|--watch|--test|--expose[-_]gc|--enable-source-maps|--harmony|--interactive"
                 r"|--preserve-symlinks(-main)?|--trace-(warnings|deprecation|uncaught|exit|gc)|--throw-deprecation|--pending-deprecation"
                 r"|--cpu-prof|--heap-prof|--prof|--abort-on-uncaught-exception|--use-system-ca"
                 r"|--experimental-(vm-modules|strip-types|transform-types|sqlite|websocket|wasm-modules|import-meta-resolve|worker|fetch|permission)"}


def _script_in(host, args, depth=0, single=False):
    """Which script does this host run? Only the word in the script's own place counts. A file that is
    merely handed to a program is private: it is somebody's data, not the name of the program.
    single: a PowerShell or a bash wrote this line, so 'single quotes' hold a value together, too."""
    seven = host == "pwsh"
    host = "python" if host + ".exe" in PYTHONS else {"pythonw": "python", "pwsh": "powershell", "sh": "bash", "cscript": "wscript"}.get(host, host)
    words, i = _words(args, single or host == "bash"), 0
    while i < len(words):
        w, at = words[i]
        low, rest = w.lower(), args[words[i + 1][1]:] if i + 1 < len(words) else ""
        if host == "cmd":
            if low[:2] in ("/c", "/k"):
                line = args[at + 2:].strip()
                last = line.rfind('"')
                if line[:1] == '"' and last and not (line.count('"') == 2 and _is_file(line[1:last])):
                    line = line[1:last] + line[last + 1:]               # cmd's own rule: the first and the last quote go, unless they hold one path
                return _command(line, depth, host)
        elif host == "powershell":
            if low in FILE:
                return _named(words[i + 1][0]) if rest else ""
            if low == "-c" or "-command".startswith(low) and len(low) > 2:
                return _command(" ".join(w for w, _ in words[i + 1:]), depth, host)      # PowerShell puts its words together first, and then reads them
            if low.startswith("-e") and low not in VALUE[host]:         # -EncodedCommand
                return ""
            if not low.startswith("-"):
                if seven and low.endswith(".ps1"):                      # PowerShell 7 takes the first word for a script file. The old one takes the line for a command
                    return _named(w)
                return _command(" ".join(w for w, _ in words[i:]), depth, host)
        elif host == "wscript":
            if not low.startswith("//"):
                return _named(w)
        elif host == "python" and re.fullmatch(r"-[bBdEiIOPqsSuvx]*m[\w.]*", w):
            module = w.split("m", 1)[1] or (words[i + 1][0] if rest else "")
            return "python -m " + module if re.fullmatch(r"[\w.]+", module) else ""
        elif host == "python" and w.startswith("-c") or host == "node" and re.match(r"-[ep]|--(eval|print|run)(=|$)", w):
            return ""                                                   # code typed on the command line has no name
        elif host == "bash" and re.fullmatch(r"-[a-z]*c[a-z]*", w):
            return _command(words[i + 1][0], depth, host) if rest else ""
        elif not w.startswith("-"):
            return _named(w)
        elif host in ALONE and w not in VALUE[host] and not re.fullmatch(ALONE[host], w):
            return ""                                                   # "python -" and "bash -s" get their script from somewhere else
        i += 2 if (low if host == "powershell" else w) in VALUE.get(host, ()) else 1
    return ""


# steps that only get things ready. The script is the first thing that is run after them. Anything else ends the search
READY = re.compile(r"(cd|chdir|pushd|set|setlocal|export|chcp|sl|set-location|push-location|set-executionpolicy|@?echo\s+off)(?![\w-])[^(`]*$|\$[\w:]+\s*=\s*(\"[^\"$(`]*\"|'[^']*'|[\d.]+|\$(true|false|null))$|\[console\]::\w+\s*=", re.I)
ESCAPE = {"cmd": "^", "powershell": "`", "bash": "\\"}


def _command(text, depth, shell):
    """The first script that a command line inside a command line RUNS: `cd x && call y.cmd z` is y.cmd.
    shell: cmd, powershell or bash. For cmd a ; only separates words, for the other two it starts a new command."""
    if depth > 4:
        return ""
    if " " in text.strip() and _is_file(text.strip()):            # one path with spaces in it. Only the disk can tell that from a command and its words
        return _named(text.strip())
    pieces, quote, skip = [["", False]], "", False
    for k, ch in enumerate(text):
        if skip or ch == ESCAPE[shell] and quote != "'" and not (quote and shell == "cmd"):         # the next one is only a character
            skip = not skip
            pieces[-1][0] += ch
            continue
        if ch == "#" and not quote and shell != "cmd" and not text[:k][-1:].strip():                # the rest is a remark
            break
        if not quote and ch in ("&|\n" if shell == "cmd" else "&|;\n"):
            pieces.append(["", ch == "&"])
            continue
        quote = ("" if ch == quote else quote) if quote else ch if ch == '"' or ch == "'" and shell != "cmd" else ""       # for cmd ' is a letter like any other
        pieces[-1][0] += ch
    if quote:                                                           # a quote that never ends: nobody knows where the name stops
        return ""
    for piece, called in pieces:                                        # called: PowerShell's & "one path", never a whole command
        piece = piece.lstrip(" @") if shell == "cmd" else piece           # @x.cmd is x.cmd, only quieter
        piece = re.sub(r"^[\s(@]*\(", "", piece)                         # (echo.text & more): what stands in brackets is a command like any other
        words, title = _words(piece, shell != "cmd"), False
        while words and (words[0][0].lower() in ("", "@", "@call", "call", ".", "{", "(", "try", "exec", "source", "start", "env", "nohup") or re.fullmatch(r"\w+=[^\s$`(]*", words[0][0])
                         or words[0][0].lower() in START or words[0][0].lower() in START_VALUE):
            first = words.pop(0)[0].lower()
            called = called or first == "."
            title = title or first == "start" and shell == "cmd"
            if words and first in START_VALUE:
                words.pop(0)
            if words and title and piece[words[0][1]] == '"':           # start /min "title" program: the first word in quotes is the title of the window
                words.pop(0)
                title = False
        if not words:
            continue
        if shell == "powershell" and not called and piece[words[0][1]] in "\"'":                   # a text in quotes is only printed, unless & or . stands before it
            break
        if shell == "cmd" and re.match(r"@?echo\W", words[0][0], re.I):  # echo.text and echo:text only print it
            break
        found = _named(words[0][0])
        host = re.split(r"[\\/]", words[0][0].lower())[-1]
        host = host[:-4] if host.endswith(".exe") else host
        if not found and host + ".exe" in SCRIPT_HOSTS and len(words) > 1:
            found = _script_in(host, piece[words[1][1]:], depth + 1, shell != "cmd")
        if found:
            return found
        if not READY.match(piece.strip()):
            break
    return ""


def label_of(name, cmd):
    """Turn a command line into the thing a person would call it: the script, by folder and file name.
    Nothing else is ever copied out of it, because command lines carry passwords and private names."""
    short = name[:-4] if name.lower().endswith(".exe") else name
    words = _words(cmd)
    if name.lower() not in SCRIPT_HOSTS or len(words) < 2:
        return short
    found = _script_in(short.lower(), cmd[words[1][1]:])
    return found or short


GAMES = {"cod", "cs2", "valorant-win64-shipping", "fortniteclient-win64-shipping", "r5apex", "r5apex_dx12", "overwatch",
         "rocketleague", "dota2", "league of legends", "eldenring", "gta5", "gta5_enhanced", "rdr2", "destiny2", "rainbowsix",
         "bf6", "bf2042", "cyberpunk2077", "helldivers2", "escapefromtarkov", "rustclient", "minecraft.windows",
         "robloxplayerbeta", "marvel-win64-shipping", "bg3", "bg3_dx11", "witcher3", "starfield"}


def bare(name):
    name = name.strip().lower()
    return name[:-4] if name.endswith(".exe") else name


def game_running(names):
    """The name of a game that is running, or "". Whole names only, so "cod" never matches "Code".
    Add your own, one program name per line, in a file named games.txt next to SKILL.md."""
    known = set(GAMES)
    try:
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "games.txt"), "rb") as f:
            raw = f.read()
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "replace")      # Windows PowerShell writes utf-16
        known |= {bare(x) for x in text.splitlines() if x.strip() and not x.startswith("#")}
    except OSError:
        pass
    return next((n for n in names if bare(n) in known), "")


def full_screen():
    """True while Windows says a full screen game, video or presentation is up."""
    state = ctypes.c_int(0)
    try:
        return ctypes.WinDLL("shell32").SHQueryUserNotificationState(ctypes.byref(state)) == 0 and state.value in (2, 3, 4)
    except (OSError, AttributeError):
        return False


def spread(row, work, a, b, every, cols):
    """Put the work done between second a and second b into the columns it really fell in."""
    a = min(a, b - 1e-9)
    for c in range(min(cols - 1, int(a / every)), min(cols - 1, int(b / every)) + 1):
        end = b if c == cols - 1 else min(b, (c + 1) * every)      # the last column takes what is left over
        row[c] += work * max(0.0, end - max(a, c * every)) / (b - a)


def which_python(name, path):
    """(does it run without a window, "12" for Python 3.12 or "" when nothing says so). name: what Windows calls the program. path: how it was started."""
    names, folder = (bare(name), bare(os.path.basename(path))), os.path.basename(os.path.dirname(path))
    found = [re.search(r"3\.(\d+)$", n) for n in names] + [re.fullmatch(r"(?:py(?:thon)?3\.?|3\.)(\d+)t?(?:-32|-64)?", folder, re.I)]
    return any(n.startswith("pythonw") for n in names), next((m[1] for m in found if m), "")


def passed_on(boss, kid, name, child=""):
    """Is this only the same start once more? `cmd /c python x.py` is two programs, and one start of x.py. And the python
    of a virtual environment is a small program that starts the real one, with the same words. boss, kid: the two command lines. name: the one that started it."""
    cut = [_words(x) for x in (boss, kid)]
    if min(map(len, cut)) < 2:
        return False
    name = name.lower()
    if name in PYTHONS:
        # The launcher passes on words, so "one two" and one two are different.
        a, b = ([w for w, _ in words] for words in cut)
        if name in ("py.exe", "pyw.exe"):
            if re.fullmatch(WHICH, a[1]):
                a.pop(1)                              # the choice of Python was meant for py
        else:
            if child and (child.lower() not in PYTHONS or child.lower() in ("py.exe", "pyw.exe")):
                return False
            # A virtual environment can change the path and the Store can change the name.
            one, two = which_python(name, a[0]), which_python(child, b[0])
            if one[0] != two[0] or one[1] and two[1] and one[1] != two[1]:
                return False
        return a[1:] == b[1:] and os.path.normcase(a[0]) != os.path.normcase(b[0])
    flat = lambda s: re.sub(r"[\s\"'()]+", " ", s).strip()
    own, told = (flat(x[w[1][1]:]) for x, w in zip((boss, kid), cut))
    if name not in ("cmd.exe", "powershell.exe", "pwsh.exe", "bash.exe", "sh.exe"):
        return told == own and flat(cut[0][0][0]).lower() != flat(cut[1][0][0]).lower()
    host, i = "cmd" if name == "cmd.exe" else "bash" if name in ("bash.exe", "sh.exe") else "powershell", 1
    while host != "cmd":                            # only its own options count. After them comes the command, and that has options of its own
        if i >= len(cut[0]):
            return False
        w = cut[0][i][0] if host == "bash" else cut[0][i][0].lower()
        if re.fullmatch(r"-[a-z]*c[a-z]*", w) if host == "bash" else not w.startswith("-") or w == "-c" or "-command".startswith(w) and len(w) > 2:
            break
        if host == "powershell" and w in FILE or not w.startswith("-"):
            return False                            # it runs a script file itself, so this one was started by that script
        i += 2 if w in VALUE[host] else 1
    return told in own or bool(re.search(r"[%$!]", own))          # %MODE% reads different by the time it is handed on


def watch(seconds, every, look):
    """Looks every `look` seconds (most helper programs live under one second) and adds up per `every`."""
    PATHS.clear()
    RELATIVE.clear()
    label, line, called, rows, starts = {}, {}, {}, collections.defaultdict(collections.Counter), collections.Counter()
    fresh = set()                                   # programs that were counted and have not handed their start on yet
    io, by_pid, look_cost = collections.Counter(), collections.Counter(), []

    def tag(k, v, snap, ids):
        if k in label:
            return label[k]
        low = called[k] = v[0].lower()
        line[k] = command_line(k[0]) if low in SCRIPT_HOSTS else ""
        lab = label_of(v[0], line[k])
        if low == "conhost.exe" or (low in HOSTS and lab.lower() == low[:-4]):
            pk = ids.get(v[1])                      # who started it. Ids get reused: the parent must be older
            if pk and pk != k and pk[1] <= k[1]:
                up = tag(pk, snap.get(pk), snap, ids)          # one that is gone already has its label
                lab = up if low == "conhost.exe" else up.split(" > ")[0] + " > " + lab
        label[k] = lab
        return lab

    prev = snapshot()
    ids = {k[0]: k for k in prev}
    for k, v in prev.items():                       # name what already runs before the clock starts
        tag(k, v, prev, ids)
    prev, t0 = snapshot(), time.time()
    cols = max(1, math.ceil(seconds / every - 0.05))          # the last one can be shorter
    n, last = 0, 0.0
    while True:
        n += 1
        time.sleep(max(0.01, t0 + n * look - time.time()))
        c0 = time.perf_counter()
        cur = snapshot()
        look_cost.append(time.perf_counter() - c0)
        now = time.time()
        ids.update({k[0]: k for k in cur})              # one that just ended still is the one who started it
        for k, v in cur.items():
            tag(k, v, cur, ids)                         # all the names first: Windows lists a child before its parent, too
        for k, v in sorted(cur.items(), key=lambda x: x[0][1]):          # the oldest first, so whoever started one comes before it
            base = prev.get(k)
            lab = tag(k, v, cur, ids)
            boss = ids.get(v[1])
            if base is None and k[1] / 1e7 - EPOCH > t0 - 1 and v[0].lower() != "conhost.exe":      # the console helper only tags along
                if boss in fresh and boss[1] <= k[1] and label[boss] == lab and passed_on(line[boss], line[k], called[boss], called[k]):
                    fresh.discard(boss)                     # counted already. The next one that it starts is a new start
                else:
                    starts[lab] += 1
                fresh.add(k)
            d = v[2] - (base[2] if base else 0.0)
            if d > 0:
                spread(rows[lab], d, last if base else min(max(last, k[1] / 1e7 - EPOCH - t0), now - t0), now - t0, every, cols)
                by_pid[(lab, k)] += d                       # k is the id and the moment of birth: Windows hands old ids to new programs
            io[lab] += max(0, v[4] - (base[4] if base else 0))
        prev, last = cur, now - t0
        if now - t0 >= seconds:
            break
    dur = now - t0
    mem = collections.Counter()
    for k, v in prev.items():
        mem[label[k]] += v[3]
    top = {}
    for (lab, (pid, born)), c in by_pid.items():
        if (pid, born) not in prev:                                     # it has ended, and another program may have its id by now
            pid = 0
        if c / dur > top.get(lab, (0, 0))[1]:
            top[lab] = (pid, c / dur)
    return {"seconds": dur, "every": every, "looks": n, "cols": cols, "cores": {k: sum(r.values()) / dur for k, r in rows.items()},
            "rows": {k: [round(r.get(i, 0) / (every if i < cols - 1 else max(dur - (cols - 1) * every, 0.01)), 4) for i in range(cols)] for k, r in rows.items()}, "top_pid": top,
            **name_info(rows.keys() | mem.keys() | starts.keys()), "mem": dict(mem), "io": dict(io), "starts": dict(starts), "procs": len(prev), "look_ms": 1000 * sum(look_cost) / len(look_cost),
            "game": game_running({v[0] for v in prev.values()}), "full_screen": full_screen()}


def machine():
    class MS(ctypes.Structure):
        _fields_ = [("n", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(x, ctypes.c_ulonglong) for x in "tp ap tc ac tv av ae".split()]
    m = MS()
    m.n = ctypes.sizeof(m)
    k32.GlobalMemoryStatusEx(ctypes.byref(m))
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu,pstate", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=10, creationflags=0x08000000).stdout.strip()
    except Exception:
        gpu = ""
    k32.GetTickCount64.restype = ctypes.c_ulonglong
    return {"threads": os.cpu_count(), "ram_free_gb": m.ap / 2**30, "ram_gb": m.tp / 2**30, "commit_gb": (m.tc - m.ac) / 2**30,
            "commit_max_gb": m.tc / 2**30, "gpu": gpu, "uptime_h": k32.GetTickCount64() / 3.6e6}


EDGES = [0.02, 0.05, 0.10, 0.25, 0.50, 1.0, 2.0]              # cores; a cell under the first edge stays empty
LIGHT = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]


def name_info(labels):
    return {"same_name": {k: len(PATHS[k]) for k in labels if len(PATHS.get(k, ())) > 1},
            "relative": sorted(k for k in labels if RELATIVE[k] and (RELATIVE[k] > 1 or k in PATHS))}


def same_name(d):
    """Scripts are shown by folder and file name. Two different ones can share that, and then they share a row. Only full paths can tell."""
    twins = sorted((d.get("same_name") or {}).items())
    note = "SAME NAME, DIFFERENT FILES, so their numbers are added up: " + " | ".join("%s (%d files)" % x for x in twins) if twins else ""
    if d.get("relative"):
        note += (" " if note else "") + "RELATIVE PATHS can put different files in one row: " + " | ".join(d["relative"])
    return note


def page(d, m, top, title):
    order = sorted(d["cores"], key=lambda k: -d["cores"][k])[:top]
    n, every = d["cols"], d.get("every") or d["seconds"] / d["cols"]
    edge = lambda c: d["seconds"] if c >= n else c * every
    wide = [max(edge(c + 1) - edge(c), 1e-9) for c in range(n)]
    merge = max(1, -(-n // 90))                               # never more than about 90 columns
    cols = -(-n // merge)
    L, W, H = 250, max(6, min(16, 860 // cols)), 20
    width, height = L + cols * W + 70, 26 + len(order) * H + 24
    s = ['<svg viewBox="0 0 %d %d" width="%d" role="img" aria-label="Heat map: programs down the side, time across, stronger color is more of the chip">' % (width, height, width)]
    for r, lab in enumerate(order):
        y = 26 + r * H
        s.append('<text class="lab" x="%d" y="%d" text-anchor="end">%s</text>' % (L - 10, y + 14, html.escape(lab if len(lab) < 36 else lab[:33] + "...")))
        for c in range(cols):
            part = d["rows"][lab][c * merge:(c + 1) * merge]
            v = sum(map(operator.mul, part, wide[c * merge:])) / sum(wide[c * merge:(c + 1) * merge])        # the last one can be shorter, so it counts for less
            b = sum(v >= e for e in EDGES)
            s.append('<rect class="c%d" x="%d" y="%d" width="%d" height="%d" rx="2"><title>%s\n%.4g to %.4g s: %.2f cores</title></rect>' % (
                b, L + c * W, y, W - 2, H - 2, html.escape(lab), edge(c * merge), edge((c + 1) * merge), v))
        s.append('<text class="num" x="%d" y="%d">%.2f</text>' % (L + cols * W + 8, y + 14, d["cores"][lab]))
    s.append('<text class="ax" x="%d" y="16">0 s</text><text class="ax" x="%d" y="16" text-anchor="end">%d s</text><text class="ax" x="%d" y="16">cores</text></svg>' % (
        L, L + cols * W - 2, round(d["seconds"]), L + cols * W + 8))
    key = "".join('<span><i class="k%d"></i>%s</span>' % (i + 1, ("%.2f and up" % e) if i == len(EDGES) - 1 else "%.2f" % e) for i, e in enumerate(EDGES))

    def table(head, rows):
        return "<table><tr>%s</tr>%s</table>" % ("".join("<th>%s</th>" % h for h in head), "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % html.escape(str(c)) for c in r) for r in rows))
    ramp = lambda cols_, pre, prop: "".join(".%s%d{%s:%s}" % (pre, i + 1, prop, c) for i, c in enumerate(cols_))
    dark = LIGHT[::-1]
    css = """:root{color-scheme:light dark}body{margin:0;padding:28px;background:#fff;color:#191919;font:15px/1.5 system-ui,Segoe UI,sans-serif}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:28px 0 8px}p{color:#666;margin:0 0 14px;max-width:75ch}
.plot{overflow-x:auto}.lab,.num,.ax{font-size:12px;fill:#191919}.ax{fill:#666}.c0{fill:transparent}rect:hover{stroke:#191919;stroke-width:1.5}
.key{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#666;margin:8px 0}.key i{display:inline-block;width:14px;height:14px;border-radius:3px;vertical-align:-2px;margin-right:5px}
table{border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th{text-align:left;color:#666;font-weight:500}td,th{padding:4px 18px 4px 0;border-bottom:1px solid #8883}
""" + ramp(LIGHT, "c", "fill") + ramp(LIGHT, "k", "background") + "@media(prefers-color-scheme:dark){body{background:#191919;color:#efefef}p,th,.key{color:#9c9c9c}.lab,.num{fill:#efefef}.ax{fill:#9c9c9c}rect:hover{stroke:#efefef}" + ramp(dark, "c", "fill") + ramp(dark, "k", "background") + "}"
    total = sum(v for k, v in d["cores"].items())
    return """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>%s</title><style>%s</style>
<h1>%s</h1><p>%s, watched %.0f seconds. All programs together used %.2f of %d threads. %d programs running, up %.1f hours. The stronger a square stands out, the more of the chip that program used at that moment.</p>
<p>%s</p><div class="key"><b>Cores:</b>%s</div><div class="plot">%s</div>
<h2>Memory promised to each program</h2><p>%.1f of %.1f GB promised, %.1f GB of memory free.</p>%s
<h2>Started over and over while I watched</h2><p>At least this many. A program that lived less than a tenth of a second can slip by.</p>%s""" % (
        html.escape(title), css, html.escape(title), time.strftime("%d %b %Y %H:%M"), d["seconds"], total, m["threads"], d["procs"], m["uptime_h"], html.escape(same_name(d)), key, "".join(s),
        m["commit_gb"], m["commit_max_gb"], m["ram_free_gb"],
        table(["program", "GB"], [(k, "%.2f" % (v / 2**30)) for k, v in sorted(d["mem"].items(), key=lambda x: -x[1])[:15]]),
        table(["program", "starts", "a minute"], [(k, v, "%.0f" % (60 * v / d["seconds"])) for k, v in sorted(d["starts"].items(), key=lambda x: -x[1])[:12]]))


def compare(d, old):
    def combined(values):
        out = collections.Counter()
        for label, value in values.items():
            host, flag, module = label.partition(" -m ")
            if flag and bare(host) + ".exe" in PYTHONS and re.fullmatch(r"[\w.]+(?: > .+)?", module):
                label = "python -m " + module
            out[label] += value
        return out
    print("\nSINCE %s (up %.1f h then)" % (old["when"], old["machine"]["uptime_h"]))
    for what, key, div, small in (("chip, cores", "cores", 1.0, 0.05), ("memory, GB", "mem", 2**30, 0.15)):
        now, then = combined(d[key]), combined(old[key])
        diff = {k: (now[k] - then[k]) / div for k in now.keys() | then.keys()}
        big = sorted((k for k in diff if abs(diff[k]) >= small), key=lambda k: -abs(diff[k]))[:10]
        print("  %-12s %+.2f in all | %s" % (what, sum(diff.values()), " | ".join("%s %+.2f" % (k, diff[k]) for k in big) or "no single program moved by %.2f or more" % small))
    print("  One look each way is a hint, not proof: what was open differs. Prove a fix with bench.py --numbers.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=90)
    ap.add_argument("--every", type=float, default=1.0, help="seconds per column of the picture")
    ap.add_argument("--look", type=float, default=0.1, help="seconds between looks")
    ap.add_argument("--top", type=int, default=22)
    ap.add_argument("--name", default=time.strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--title", default="Where this PC's time goes")
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runs"))
    ap.add_argument("--compare", metavar="last|FILE")
    a = ap.parse_args()
    if not all(0 < x < 1e6 for x in (a.seconds, a.every, a.look, a.top)):
        ap.error("--seconds, --every, --look and --top have to be more than zero")
    def saved(f):
        """An earlier recording, or nothing when the file is empty, cut off or something else."""
        try:
            with open(f, encoding="utf-8") as g:
                d = json.load(g)
            return d if d["seconds"] > 0 and d["machine"]["uptime_h"] >= 0 and "when" in d and sum(d["cores"].values()) + sum(d["mem"].values()) >= 0 else None
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return None

    def age(f):
        try:
            return os.path.getmtime(f)
        except OSError:
            return 0.0
    before, others, newer = a.compare, 0, 0
    if before == "last":                            # the newest run of about the same length, or none
        past = sorted((os.path.join(a.out, f) for f in (os.listdir(a.out) if os.path.isdir(a.out) else []) if f.startswith("heatmap-") and f.endswith(".json")), key=age)
        past = [(f, d) for f, d in ((f, saved(f)) for f in past) if d]
        others = len(past)
        fit = [f for f, d in past if 0.6 <= d["seconds"] / a.seconds <= 1.7]
        before = fit[-1] if fit else None
        newer = past[-1][1]["seconds"] if fit and past[-1][0] != before else 0
    old = saved(before) if before else None                                     # read it now: this run may write over it
    if before and not old:
        sys.exit("STOPPED: I cannot read %s. It has to be a heatmap-*.json that this script wrote." % before)
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    k32.SetPriorityClass(k32.GetCurrentProcess(), 0x4000)       # below normal: never compete with a game
    d = watch(a.seconds, a.every, a.look)
    m = machine()
    os.makedirs(a.out, exist_ok=True)
    base = os.path.join(a.out, "heatmap-" + a.name)
    json.dump({"when": time.strftime("%Y-%m-%d %H:%M:%S"), "machine": m, **d}, open(base + ".json", "w", encoding="utf-8"))
    open(base + ".html", "w", encoding="utf-8").write(page(d, m, a.top, a.title))
    print("WATCHED %.0f s, %d looks (one look took %.1f ms) | up %.1f h | %d programs" % (d["seconds"], d["looks"], d["look_ms"], m["uptime_h"], d["procs"]))
    print("CHIP %.2f of %d threads busy | MEMORY %.1f GB free, %.1f of %.1f GB promised (%.0f%%)" % (
        sum(d["cores"].values()), m["threads"], m["ram_free_gb"], m["commit_gb"], m["commit_max_gb"], 100 * m["commit_gb"] / m["commit_max_gb"]))
    print("CARD " + (m["gpu"] or "not read (only NVIDIA cards, through nvidia-smi)"))
    print("GAME " + (d["game"] + " IS RUNNING: look only, change nothing" if d["game"] else
                     "SOMETHING IS FULL SCREEN: treat it as a game, look only, change nothing" if d["full_screen"] else
                     "none that I know by name, and nothing is full screen"))
    print("\n%-40s %7s %7s %8s %9s %9s  %s" % ("RANKED BY CHIP TIME", "cores", "peak", "GB", "starts/min", "MB/s i/o", "busiest one (id, cores)"))
    for k in sorted(d["cores"], key=lambda k: -d["cores"][k])[:a.top]:
        print("%-40s %7.2f %7.2f %8.2f %9.0f %9.1f   %s  %.2f" % ((k[:40], d["cores"][k], max(d["rows"][k] or [0]), d["mem"].get(k, 0) / 2**30, 60 * d["starts"].get(k, 0) / d["seconds"],
                                                                 d["io"].get(k, 0) / 2**20 / d["seconds"]) + (d["top_pid"].get(k, (0, 0))[0] or "ended", d["top_pid"].get(k, (0, 0))[1])))
    print("\nRANKED BY MEMORY PROMISED: " + " | ".join("%s %.2f" % (k, v / 2**30) for k, v in sorted(d["mem"].items(), key=lambda x: -x[1])[:12]))
    print("STARTED MOST, a minute, at least (%.0f in all): " % (60 * sum(d["starts"].values()) / d["seconds"]) + (" | ".join("%s %.0f" % (k, 60 * v / d["seconds"]) for k, v in sorted(d["starts"].items(), key=lambda x: -x[1])[:10]) or "nothing"))
    note = same_name(d)
    if note:
        print(note)
    if before:
        compare(d, old)
        if newer:
            print("  There is a newer run, but it took %.0f s. This is the last one that took about as long as this run." % newer)
    elif a.compare:
        print("\nNothing to compare with: " + ("no earlier run took about as long as this one. Use the same --seconds, or name the file." if others else "there is no earlier run in %s." % a.out))
    print("\npicture: %s.html" % base)


if __name__ == "__main__":
    main()
