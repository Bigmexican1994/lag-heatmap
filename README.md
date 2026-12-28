<p>
<picture>
  <source media="(max-width: 600px)" srcset="assets/hero-phone.svg">
  <img src="assets/hero.svg" width="100%" alt="lag-heatmap. See what's slowing you down, fix it, and prove the fix worked. A heat map fills in, the worst row is marked, it gets fixed, and the test says faster.">
</picture>
</p>

<p align="center">
  <a href="https://github.com/Bigmexican1994/lag-heatmap/actions/workflows/tests.yml"><img src="https://github.com/Bigmexican1994/lag-heatmap/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
</p>

A skill for [Claude Code](https://claude.com/claude-code). Say "why is my PC slow?", "why is this app lagging?" or "make this script faster", and it measures first instead of guessing.

Guesses about what is slow are often wrong. The first time this was used, the obvious suspect (a small animation on screen) was innocent, and a hidden page behind it was burning 60% of a processor core. Only measuring showed that.

## Install

```
git clone https://github.com/Bigmexican1994/lag-heatmap "$HOME/.claude/skills/lag-heatmap"
```

That line works in PowerShell, Mac and Linux. In the old Command Prompt, put `%USERPROFILE%` where it says `$HOME`, and write `cd /d` where it says `cd`.

Then start a new Claude Code session and say one of these:

- "What is eating my PC?"
- "Run a speed pass on this app."
- "Make this script faster and prove it."

You need [Python](https://www.python.org/downloads/) 3.8 or newer. On Mac and Linux, type `python3` where this page says `python`. Flame graphs of Python programs also need [py-spy](https://github.com/benfred/py-spy) (`pip install py-spy`). Nothing else.

## How it works

<p>
<picture>
  <source media="(max-width: 600px)" srcset="assets/how-it-works-phone.svg">
  <img src="assets/how-it-works.svg" width="100%" alt="Four steps. 1, measure: see where the time and memory go. 2, rank: worst one first. 3, fix one: one change at a time, keep the undo. 4, prove it: old and new take turns, rule out luck.">
</picture>
</p>

1. **Measure.** A heat map of the whole PC, or a flame graph of one program.
2. **Rank.** Worst first, by what you would get back. Something at 2% of the total cannot give you more than 2%.
3. **Fix one thing.** With a copy to go back to. The new way has to give the same answer as the old way.
4. **Prove it.** Old and new take turns, many times. If the gap could be luck, it says so and the change comes back out.

Then around again, because fixing the worst one changes the order of the rest.

## The picture you get

<p>
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/heatmap-sample-dark.png">
  <img src="assets/heatmap-sample.png" width="100%" alt="A sample heat map. One row per program, one column per second. A report script stands out as the busiest.">
</picture>
</p>

Drawn by the tool from made up numbers. One row per program, one column per second, stronger color means more of the chip. Fifty short PowerShell runs all say "powershell.exe" in Task Manager. Here they carry the name of the script they ran.

## The scripts work without Claude too

| Script | What it answers | Runs on |
|---|---|---|
| `heatmap.py` | Where do the time and memory of the whole PC go? `--compare last` shows what changed | Windows |
| `starts.py` | Something keeps starting over and over. Who starts it? | Windows |
| `flame.py` | Which line of this program is slow? Python, Node or Chrome | Windows, Mac, Linux |
| `stall.py` | Does this computer freeze for a moment, and how badly? | Windows, Mac, Linux |
| `bench.py` | Did my change really help, or was it luck? | Windows, Mac, Linux |

`bench.py` and `flame.py run` start your program for real. If it sends, buys, deletes or writes anything, give them a test copy.

Try the last one on the two small scripts in `examples/`:

```
cd "$HOME/.claude/skills/lag-heatmap"
python scripts/bench.py --before "python examples/old.py" --after "python examples/new.py" --same-output
```

<p align="center">
  <img src="assets/demo.svg" width="100%" alt="bench.py in a terminal: same answer both ways, 2.38 times faster, verdict FASTER">
</p>

<details>
<summary>The same, as text</summary>

```
same answer both ways: yes
before: middle 0.1338 s (best 0.1212, worst 0.1419, 15 runs)
after:  middle 0.0562 s (best 0.05469, worst 0.06885, 15 runs)
before / after = 2.38x, 95% range 2.27x to 2.49x | luck alone separates them this well less than 0.01% of the time
VERDICT: FASTER
```

</details>

`bench.py` runs both commands 16 times each, so only give it things that are safe to repeat.

## Can you trust the verdict?

`tests/luck.py` simulates thousands of noisy timings and counts how often `bench.py` is right. 15 runs a side, 5% noise, and one run in ten hit by a busy moment:

| What really happened | What `bench.py` said |
|---|---|
| Nothing changed | called it different 14 of 2,000 times (0.7%) |
| 5% faster | caught it 32% of the time |
| 10% faster | caught it 90% of the time |
| 25% faster | caught it 500 of 500 times |

So a FASTER is worth believing, and a small real gain can still come back as NO REAL DIFFERENCE. Give it more runs (`-n 40`) when a few percent matter.

## What it found on one real PC

Measured before and after on the day this was built, each pair on the same PC:

| What it was | Before | After |
|---|---|---|
| A hidden page redrawing with nobody looking | 0.67 of a core | 0.12 to 0.28 |
| A "what is running" sweep that asked about one program at a time | 36.5 s | 1.1 s |
| A timer script reading the path of all 530 programs, one at a time | 17.4 s | 0.05 s |
| Closed programs that Windows never threw away | 17,273 on the books, 73 minutes after a restart | a few dozen, hours after the fix |

The last one turned into its own tool: [zombie-alarm](https://github.com/Bigmexican1994/zombie-alarm).

## What stays on your computer

Everything. The scripts send nothing anywhere. Pictures and data go in `runs/`, and notes about your PC go in `references/my-pc.md`. Git ignores both.

- Pictures show program names, script names and folder names. Look before you share one.
- Command lines can hold passwords. So a picture shows the name of the script and nothing else of the line. That name is worked out from the line, and an odd line can fool that. `starts.py` shows only words that start with a dash. Those are option names, but now and then one is a value. `starts.py --full` hides the kinds of secrets it knows, and it can miss one.
- `heatmap.py` never opens a game or an app. It opens script hosts such as python and powershell, only to read which script they run. `starts.py` also asks a few small helpers such as git and curl, to show their option names.

## Limits

- `heatmap.py` and `starts.py` need 64 bit Python on Windows 10 or 11. They were built and used on Windows 11. Windows 10 has not been tried.
- Graphics card numbers are read from NVIDIA cards only.
- It knows many games by name, not all of them. Add yours, one per line, in `games.txt`.
- A program that lives less than a tenth of a second can slip past the heat map.
- Scripts with the same last folder and file name share a row. A relative path leaves out the working folder, so the tools warn when that row might cover several files. Full paths let them confirm different files.
- The tools use Python names and version folders such as `Python312` to tell interpreters apart. If only the path changes and no version difference is visible, they count one start, as with a virtual environment.
- `cmd /c "jobs\Night Shift.cmd"` shows up as `cmd`. With a space in it, only a full path on a disk of this PC tells a script's name from a script and its words, so without one no name is shown.

## Standing on

- Brendan Gregg, who invented [flame graphs](https://www.brendangregg.com/flamegraphs.html).
- [py-spy](https://github.com/benfred/py-spy) by Ben Frederickson, which reads a running Python program from outside.
- The recipe (chart it, rank it, fix one, benchmark every change) came from a short video by Aiden Johnston about speeding up his own system.

## Help out

Found a wrong number or a program it labels badly? [Open an issue](https://github.com/Bigmexican1994/lag-heatmap/issues). See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Copyright (c) 2026 [Bigmexican1994](https://github.com/Bigmexican1994). MIT: use it, change it, share it, and keep that copyright line with it. See [LICENSE](LICENSE). Built with Claude Code.
