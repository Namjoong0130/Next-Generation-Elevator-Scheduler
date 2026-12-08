# Visualization

[viewer.html](viewer.html) has three tabs. Each shows one column per algorithm, so you can see how they handle the
same people.

| Tab | What it does | How to open |
|---|---|---|
| Replay | Plays saved runs of the same scenario side by side, with a timeline of people waiting | Open `viewer.html` in a browser and drag result files onto it |
| Live | Runs the chosen algorithms now; drag from one floor to another to add people | `python -m elevsim.serve`, then open the address it prints |
| Analysis | First charts from a benchmark file (draft: metrics not decided yet) | Drag a file made by `python -m elevsim.bench` onto the tab |

Make result files and a benchmark file with:

```text
python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo Algorithms.look_early_reversal:LookEarlyReversal --out runs/
python -m elevsim.run Scenarios/example.json Algorithms.look_early_reversal:LookEarlyReversal --no-camera --out runs/
python -m elevsim.bench Algorithms.fifo:Fifo Algorithms.look_early_reversal:LookEarlyReversal --floors 20 --seeds 2 -o runs/bench.json
```

In each column: cars show riders (for example `3/8`) and direction; green means doors open and a red outline means
full. Red dots with a number are people waiting on that floor. The blue line and dots are the car's plan. "Details"
(Replay) shows the whole-run metrics, plans, recent events and the algorithm's debug output.

Times are shown in seconds when the scenario has `tick_seconds` (every scenario made from `config/elevator.json`).
Live uses the values in `config/elevator.json`; its speed is a multiple of real time (1× = real time).

When served (`elevsim.serve`), Live's "Save" writes the runs to `runs/` so they can be replayed, and Analysis opens
`runs/bench.json` automatically if it exists.

See [docs/spec.md](../docs/spec.md) section 10 for details.
