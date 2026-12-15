"""Measure tuned parameters on test scenarios that neither training nor selection has seen.

    python RL/evaluate.py [--scenarios 200]      # repeat it for every saved result and update the report

tune_weights.py already does this at the end of each situation. Every tuned algorithm (with its tuned and its default
parameters) and the other algorithms run on the same people. "cost" is the situation's objective (env.py) relative
to FreeRouteInsertion with default parameters; its 95% interval comes from resampling the scenarios (bootstrap).
Run it again after tuning a second algorithm, so that every result also lists the other tuned one.
"""

from __future__ import annotations

import argparse
import random
from pathlib import Path

import report
from env import METRICS, OBJECTIVES, REFERENCE, TEST, TUNED, TuningEnv, cost, mean

from Algorithms.fifo import Fifo
from Algorithms.scan import Scan


def interval(situation, runs, base, own=None, rounds=1000):
    """95% bootstrap interval of the cost of ``runs`` (divided by that of ``own`` if given), resampling scenarios."""
    rng, n, xs = random.Random(0), len(runs), []
    for _ in range(rounds):
        idx = [rng.randrange(n) for _ in range(n)]
        pick = lambda rs: [rs[i] for i in idx]
        c = cost(situation, pick(runs), pick(base))
        xs.append(c / cost(situation, pick(own), pick(base)) if own else c)
    xs.sort()
    return [round(xs[int(q * rounds)], 4) for q in (0.025, 0.975)]


def others(folder, algorithm, situation) -> dict:
    """Tuned parameters of the other algorithms for ``situation``, from their saved results."""
    saved = report.load(folder)
    return {name: saved[name][situation]["params"] for name in TUNED
            if name != algorithm and situation in saved.get(name, {}) and "params" in saved[name][situation]}


def evaluate(env, params, scenarios, tuned_others=None) -> dict:
    """Average results of every algorithm on the test scenarios; also prints them.

    Rows: this algorithm tuned and with defaults, then the other tuned algorithms (``tuned_others``: name -> params),
    the other algorithms with defaults, SCAN and FIFO.
    """
    tuned_others = tuned_others or {}
    short = lambda name: TUNED[name]["short"]
    entries = [(f"{short(env.algorithm)}, tuned", env.cls, params),
               (f"{short(env.algorithm)}, default", env.cls, env.default)]
    for name, spec in TUNED.items():
        if name != env.algorithm:
            if name in tuned_others:
                entries.append((f"{short(name)}, tuned", spec["cls"], tuned_others[name]))
            entries.append((f"{short(name)}, default", spec["cls"], spec["default"]))
    entries += [("SCAN", Scan, {}), ("FIFO", Fifo, {})]
    base, *results = env.results([REFERENCE] + [(cls, p) for _, cls, p in entries], range(TEST, TEST + scenarios))
    rows = []
    print(f"    {'':22s} {'cost':>6s} {'95% interval':>13s} " + " ".join(f"{k:>10s}" for k in METRICS)
          + "   (times in ticks of 0.5 s)")
    for (name, _, _), runs in zip(entries, results):
        row = {"name": name, "cost": round(cost(env.situation, runs, base), 4),
               "interval": interval(env.situation, runs, base),
               "metrics": {k: round(mean([r[k] for r in runs]), 2) for k in METRICS}}
        rows.append(row)
        lo, hi = row["interval"]
        print(f"    {name:22s} {row['cost']:6.3f}   {lo:.3f}-{hi:.3f} "
              + " ".join(f"{row['metrics'][k]:10.1f}" for k in METRICS))
    change = {"cost": round(rows[0]["cost"] / rows[1]["cost"], 4),
              "interval": interval(env.situation, results[0], base, own=results[1])}
    print(f"    tuned against default: {change['cost']:.3f} ({change['interval'][0]:.3f}-{change['interval'][1]:.3f})")
    return {"scenarios": scenarios, "rows": rows, "change": change}


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare tuned and default parameters on unseen scenarios.")
    ap.add_argument("--scenarios", type=int, default=200)
    ap.add_argument("--workers", type=int, default=None, help="CPU cores to use (default: half of them)")
    ap.add_argument("--out", type=Path, default=report.FOLDER, help="folder with results/")
    args = ap.parse_args()
    saved = report.load(args.out)
    if not saved:
        ap.error("no results yet: run RL/tune_weights.py first")
    for algorithm, results in saved.items():
        for situation in OBJECTIVES:
            if situation in results and "params" in results[situation]:
                print(f"{algorithm} {situation}  {results[situation]['params']}")
                with TuningEnv(situation, algorithm, args.workers) as env:
                    results[situation]["test"] = evaluate(env, results[situation]["params"], args.scenarios,
                                                          others(args.out, algorithm, situation))
        report.save(algorithm, results, args.out)
    print(f"report: {report.write(saved, args.out)}")


if __name__ == "__main__":
    main()
