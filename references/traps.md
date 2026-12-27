# Traps in the measuring itself

Every one of these produced a wrong answer at least once while this skill was being built and used.

- **Task Manager says "powershell.exe".** Fifty short runs of one script look like fifty strangers. `heatmap.py` splits script
  hosts by the script they run, which is usually where the answer is.
- **Most helper programs live a tenth of a second to one second.** Looking once a second misses many of them, so `heatmap.py`
  looks ten times a second and still says "at least" for start counts.
- **Windows gives an ended program's id to a new one.** Match a parent to a child by birth time too, or costs land on the wrong
  program.
- **A label can hide many programs.** A stuck crash reporter once sat unseen inside an editor's name. Check the busiest id.
- **A surprising label may be wrong.** Confirm it with `starts.py` before you tell anyone.
- **Asking Windows about programs one at a time is slow.** On one busy PC a loop over every program took 10 to 19 seconds a
  pass. The bulk call used here took about 10 ms.
- **Windows PowerShell 5.1:** reading `.Path`, `.CPU` or `.HasExited` for every program cost 8 to 17 CPU seconds a time on that
  same PC. Names alone cost 0.05.
- **A tool that watches from inside itself fakes its own stalls.** That is why `stall.py` is a separate program.
- **Compare like with like.** The first run reads the disk, the next one does not. Say which one you timed.
- **Two benchmarks at once spoil each other.** Run them one at a time.
- **A faster failure is not a speedup.** `bench.py` stops if either command fails, and `--same-output` stops if the answers
  differ.
- **Close to a game, never open the game or its threads.** Anti-cheat software dislikes it. `heatmap.py` only opens script
  hosts such as python and powershell, and only to read their command line.
- **`vmmemWSL` is Linux.** It keeps memory it once took until WSL shuts down.
