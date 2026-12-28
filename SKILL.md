---
name: lag-heatmap
description: Finds where every second and gigabyte really goes, then makes it faster with proof. Draws a heat map of the whole PC or a flame graph of one program, ranks the worst, fixes one thing at a time, and tests each fix before and after with a luck check. Use whenever the user says "speed it up", "make it faster", "speed pass", "optimize this", "optimize my PC", "run the heat map", "flame graph", "what is eating my PC", "why is it slow", or complains about lag, high CPU, memory filling up, low frames, or a slow script, page, build, query or test, even if they never say "optimize".
---

# Speed pass: measure, rank, fix one, prove it

1. **Measure** where every second and gigabyte really goes.
2. **Rank** it. The chart is a checklist, worst first.
3. **Fix one thing** from the top.
4. **Prove it**, before and after. No number, no claim.

The reason it works: guesses about what is slow are usually wrong. The first time this was used, the obvious suspect (a small
animation on screen) was innocent, and a hidden page behind it was burning 60% of a core. Only measuring showed that.

## Before you start

- **Question or fix?** "What is eating my PC" is a question: do Steps 1 and 2, look once more, answer, stop. Steps 3 to 5 are
  for "fix it", "speed it up", "speed pass".
- **Is a game or a GPU job running?** The heat map prints a GAME line. If one is running, look only and change nothing.
  It knows many games by name, not all of them. If one could be running, ask before changing anything.
- **Read `references/my-pc.md` if it exists.** It is this machine's own memory: what was already fixed, what the user said no
  to, what must never be touched, and every undo. If it does not exist, copy `references/my-pc.example.md` to that name after
  the first fix. It stays on this computer (`.gitignore` keeps it out of git).
- Read `references/traps.md` before trusting a surprising number.

## Step 1. Measure (pick by what is slow)

The scripts are in this skill's own folder. Pictures and data land in its `runs/` folder.

**`flame.py run`, `node --cpu-prof` and `bench.py` RUN the program for real.** Read what it does first. Never run one that sends,
buys, deletes, deploys or writes to live data: watch the copy that is already running (`flame.py pid`), or point it at a test copy.

| What is slow | Do this |
|---|---|
| The whole PC, or nobody knows (Windows) | `python scripts/heatmap.py --seconds 90 --compare last` |
| It gets slower the longer it stays on, and a restart "fixes" it (Windows) | Closed programs may be piling up. [zombie-alarm](https://github.com/Bigmexican1994/zombie-alarm) answers that in 3 seconds |
| One Python program that is already running | `python scripts/flame.py pid <id>` (the heat map prints the busiest id) |
| The heat map shows something starting over and over (Windows) | `python scripts/starts.py --seconds 60 --who <name>`: who starts it, and who started that. It shows only words that start with a dash. Those are option names, but now and then one is a value. `--full` shows more and can miss a secret, so never paste that anywhere |
| It feels frozen or jerky | `python scripts/stall.py 20`: healthy is 1 to 3 ms late, struggling is 50 and up |
| One Python script | `python scripts/flame.py run -- script.py`. This runs it |
| Node | `node --cpu-prof --cpu-prof-dir=<this skill's runs folder> app.js`, then `python scripts/flame.py cpuprofile <file>`. The raw profile holds whole paths and web addresses, so it stays in `runs/`: never leave it in a project, never share it |
| A web page or an Electron app | Chrome DevTools profiler, save the profile in `runs/`, then `flame.py cpuprofile`. Count style and layout passes per second too: a hidden page can redraw forever |
| SQL | The query plan, not a rewrite by eye. Plain `EXPLAIN` only plans. `EXPLAIN ANALYZE` RUNS the query, and even a SELECT can call a function that changes data. So never use it on a live database: use a test copy, or show the user the query and let them run it |
| A game | Frame time, not just frames: GPU %, card clock and watts, and what else is using the chip |

Watch while the slowness is happening. A quiet minute explains nothing.

If `flame.py` finds no samples, that alone does not say why: the program may be waiting, may have ended too soon, or the recorder
missed it. If it runs long and uses almost no processor time, it is waiting. Then time what it waits on (disk, network, a lock, another
program) instead. It needs `py-spy` for Python programs: ask before installing it.

## Step 2. Rank

List what it is, what it costs (cores, GB, seconds), how often, and the most a fix could give back. Order by **what the user
would get back**, not by how odd it looks. Something at 2% of the total cannot give more than 2%.

Then find the root cause of the top one before touching it. Ask what would have to be true, and check it. Two measured
lessons: fifty runs of a cheap script cost more than one heavy one, and the program that looks busy is often serving another
one that keeps asking.

**Look again right before you answer**, 30 to 40 seconds. Bursts end, so say "it was" or "it is" to match.

## Step 3. Fix one thing

- Copy the file first, then change one thing. Two changes at once and neither is proven.
- The usual big wins, best first: stop doing it at all, do it less often, do it once and reuse the answer, ask in bulk instead
  of one by one, do it only when someone is looking, move it off a slow disk, and only then make the code itself tighter.
- **Same answer or it does not count.** A faster script that returns something different is a bug.
- If the fix changes what the user sees, hears or plays, or needs admin, a restart, or a closed program, it is their call.
  Show the number and ask.
- Never lower security to gain speed (antivirus exclusions, safety hooks, updates) without asking, and say what it costs.

## Step 4. Prove it

- **`bench.py` runs both commands 16 times each.** Only give it things that are safe to repeat. Never one that sends, buys,
  deletes, deploys, or writes to a live database: point those at a test copy first.
- Commands: `python scripts/bench.py --before "<old>" --after "<new>" -n 15 --same-output`
- Anything else (MB, watts, cores, frame time): put the readings in two text files, one per line, then
  `python scripts/bench.py --numbers before.txt after.txt --unit MB`
- It takes turns between old and new so a busy moment hits both, then works out how often plain luck would look this good.
  **FASTER** is a win. **NO REAL DIFFERENCE** means take the change back out, even if you liked it.
- Then check the fix **live**, in the real program after it restarts, and look for what broke: its tests, its log, its next run.

Go back to Step 1 and measure again. Fixing the top one changes the order of the rest. Stop when the next item would give back
less than about 2%, or when the user says stop.

## Step 5. Save and report

Write what changed in `references/my-pc.md`: before, after, how it was measured, the undo, and what is not proven yet.

Report in plain words: what it was, the before and after, what you did not prove, the undo, one next step. For a question,
answer only: the one thing, why it runs, whether it is still going, whether they need to do anything. If nothing is worth
fixing, that is a good answer. Say so.
