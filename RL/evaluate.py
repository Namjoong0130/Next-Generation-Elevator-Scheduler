"""Measure tuned parameters on test scenarios that neither training nor selection has seen.

    python RL/evaluate.py [--scenarios 200]      # repeat it for RL/results.json and update the report

tune_weights.py already does this at the end of each situation. FreeRouteInsertion with the tuned and the default
parameters and the other algorithms run on the same people. "cost" is the situation's objective (env.py) relative to
the defaults; its 95% interval comes from resampling the scenarios (bootstrap).
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import report
from env import DEFAULT, METRICS, OBJECTIVES, TEST, FreeRouteInsertion, TuningEnv, cost, mean

from Algorithms.fifo import Fifo
from Algorithms.look_early_reversal import LookEarlyReversal
from Algorithms.scan import Scan


def interval(situation, runs, base, rounds=1000):
    """95% bootstrap interval of the cost, resampling scenarios (the same ones for both)."""
    rng, n, xs = random.Random(0), len(runs), []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        xs.append(cost(situation, [runs[i] for i in idx], [base[i] for i in idx]))
    xs.sort()
    return [round(xs[int(q * rounds)], 4) for q in (0.025, 0.975)]


def evaluate(env, params, scenarios) -> dict:
    """Average results of every algorithm on the test scenarios; also prints them."""
    entries = [("FreeRoute, tuned", FreeRouteInsertion, params), ("FreeRoute, default", FreeRouteInsertion, DEFAULT),
               ("LookEarlyReversal", LookEarlyReversal, {}), ("SCAN", Scan, {}), ("FIFO", Fifo, {})]
    results = env.results([(cls, p) for _, cls, p in entries], range(TEST, TEST + scenarios))
    base, rows = results[1], []
    print(f"    {'':18s} {'cost':>6s} {'95% interval':>13s} " + " ".join(f"{k:>10s}" for k in METRICS)
          + "   (times in ticks of 0.5 s)")
    for (name, _, _), runs in zip(entries, results):
        row = {"name": name, "cost": round(cost(env.situation, runs, base), 4),
               "interval": interval(env.situation, runs, base),
               "metrics": {k: round(mean([r[k] for r in runs]), 2) for k in METRICS}}
        rows.append(row)
        lo, hi = row["interval"]
        print(f"    {name:18s} {row['cost']:6.3f}   {lo:.3f}-{hi:.3f} "
              + " ".join(f"{row['metrics'][k]:10.1f}" for k in METRICS))
    return {"scenarios": scenarios, "rows": rows}


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare tuned and default parameters on unseen scenarios.")
    ap.add_argument("--scenarios", type=int, default=200)
    ap.add_argument("--workers", type=int, default=None, help="CPU cores to use (default: half of them)")
    ap.add_argument("--out", type=Path, default=report.FOLDER, help="folder with results.json")
    args = ap.parse_args()
    results = report.load(args.out)
    if not results:
        ap.error("no results.json yet: run RL/tune_weights.py first")
    for situation in OBJECTIVES:
        if situation in results:
            print(f"{situation}  {results[situation]['params']}")
            with TuningEnv(situation, args.workers) as env:
                results[situation]["test"] = evaluate(env, results[situation]["params"], args.scenarios)
    report.save(results, args.out)
    print(f"report: {report.write(results, args.out)}")


if __name__ == "__main__":
    main()
