# Helping out

The one rule here is the rule of the tool: **no number, no claim.**

1. Run the tests first: `python tests/smoke.py` (about a minute). If you touched `bench.py`, also `python tests/luck.py` (a few seconds).
2. A bug fix comes with a test in `tests/smoke.py` that fails without the fix.
3. A speed claim comes with the `bench.py` output, and says what computer it ran on.
4. No new dependencies. The scripts are plain Python, so they run anywhere without an install.

Never paste `starts.py --full` output or a file from `runs/` into an issue without reading it first. They name your programs and folders.
