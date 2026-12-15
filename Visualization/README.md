# Visualization

[viewer.html](viewer.html) has three tabs. Each shows one column per algorithm, so you can see how they handle the
same people.

| Tab | What it does | How to open |
|---|---|---|
| Replay | Plays saved runs of the same scenario side by side, with a timeline of people waiting | Open `viewer.html` in a browser and drag result files onto it |
| Live | Runs the chosen algorithms now. **General**: any building, drag from one floor to another to add people. **Postech**: floors 1–6, 2 cars, capacity 12, people arrive by themselves (exam period, non-exam period, Postech Visitation) | `python -m elevsim.serve`, then open the address it prints |
| Analysis | First charts from a benchmark file (draft: metrics not decided yet) | Drag a file made by `python -m elevsim.bench` onto the tab |

Make result files and a benchmark file with:

```text
python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo Algorithms.look_early_reversal:LookEarlyReversal --out runs/
python -m elevsim.run Scenarios/example.json Algorithms.look_early_reversal:LookEarlyReversal --no-camera --out runs/
python -m elevsim.bench Algorithms.fifo:Fifo Algorithms.look_early_reversal:LookEarlyReversal --floors 20 --seeds 2 -o runs/bench.json
python -m elevsim.bench Algorithms.scan:Scan Algorithms.free_route_insertion:FreeRouteInsertion --floors 6 --patterns exam non_exam event --cars 2 --capacity 12 -o runs/bench.json
```

In each column: cars show riders (for example `3/8`) and direction; green means doors open and a red outline means
full. Red dots with a number are people waiting on that floor. The blue line and dots are the car's plan. "Details"
(Replay) shows the whole-run metrics, plans, recent events and the algorithm's debug output.

Times are shown in seconds when the scenario has `tick_seconds` (every scenario made from `config/elevator.json`).
Live uses the values in `config/elevator.json`; its speed is a multiple of real time (1× = real time).

Live's controls are in the left sidebar:

1. **Test:** **General** (choose floors, cars and capacity; nobody arrives by itself, so add people by dragging or
   with "Random rush", which adds 6 random groups) or **Postech** (floors 1–6, 2 cars, capacity 12; people arrive by
   themselves in the exam, non-exam or Postech Visitation pattern). Camera on or off.
2. **Algorithms:** up to four, the same one more than once if you like. "⚙ Parameters" opens a window with the score
   formula for algorithms that declare `live_params`, such as FreeRouteInsertion's α, β, γ, p, κ.
   "Run RL" in that window replays the saved training that tuned these parameters for each Postech situation
   (`RL/results/<algorithm>.json`, written by `RL/tune_weights.py`; FreeRouteInsertion and LookEarlyReversal): the cost, the values being tried and the result. "Use these
   parameters" restarts that situation with them.
3. **Run:** start/pause, restart, save, speed.
4. **Add people:** drag from one floor to another (or click two floors), people per drag, "Random rush".

Each column shows the people waiting now, the average wait and **energy** = floors travelled + 5 × door openings
(D + κ·S, κ = 5 for every algorithm). Replay shows the average wait, delivered people and the same energy number.

The POSTECH patterns (rates, group sizes, trip shares) are in `elevsim/generate.py` (`POSTECH`); they are assumptions
to be checked against real counts.

When served (`elevsim.serve`), Live's "Save" writes the runs to `runs/` so they can be replayed, and Analysis opens
`runs/bench.json` automatically if it exists.

See [docs/spec.md](../docs/spec.md) section 10 for details.
