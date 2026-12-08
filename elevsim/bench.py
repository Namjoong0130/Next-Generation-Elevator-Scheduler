"""Run many algorithms on many generated scenarios and save one summary file (draft).

    python -m elevsim.bench Algorithms.fifo:Fifo Algorithms.look_early_reversal:LookEarlyReversal \
        --floors 20 100 --patterns uniform up_peak --rates 0.02 0.05 --seeds 2 --camera both -o runs/bench.json

The viewer's Analysis tab opens the file. Which metrics to compare and how is not decided yet, so the file
keeps every run's full metrics and its scenario parameters; the tab only draws a first chart from them.
The scenarios use the time model in config/elevator.json; metrics are in ticks (``tick_seconds`` in each run's
scenario parameters converts them to seconds).
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from pathlib import Path

from .generate import PATTERNS, generate
from .runner import load_algorithm, run

FORMAT = "elevsim-bench"
VERSION = 1


def bench(algorithms, floors, patterns, rates, seeds, camera_modes, cars=2, capacity=10, duration=1800,
          max_group=4, progress=print) -> dict:
    runs = []
    cases = list(itertools.product(floors, patterns, rates, range(seeds)))
    started = time.time()
    for k, (F, pattern, rate, seed) in enumerate(cases, 1):
        sc = generate(F, cars, duration, rate, pattern=pattern, seed=seed, max_group=max_group, capacity=capacity,
                      name=f"{pattern}-f{F}-r{rate}-s{seed}")
        params = {"name": sc.name, "pattern": pattern, "floors": F, "cars": cars, "rate": rate, "seed": seed,
                  "capacity": capacity, "duration": duration, "max_group": max_group,
                  "time_model": sc.time_model.kind, "tick_seconds": sc.time_model.tick_seconds}
        for spec, camera in itertools.product(algorithms, camera_modes):
            result = run(load_algorithm(spec), sc, record=False, camera=camera)
            metrics = {k2: (None if isinstance(v, float) and v != v else v) for k2, v in result.metrics().items()}
            runs.append({"scenario": params, "algorithm": result.algorithm, "camera": camera, "metrics": metrics})
        if progress:
            progress(f"[{k}/{len(cases)}] {sc.name}  ({time.time() - started:.0f}s)")
    return {"format": FORMAT, "version": VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "runs": runs}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m elevsim.bench", description="Benchmark algorithms on generated scenarios.")
    ap.add_argument("algorithms", nargs="+", help="module:ClassName")
    ap.add_argument("--floors", type=int, nargs="+", default=[20])
    ap.add_argument("--patterns", nargs="+", default=list(PATTERNS), choices=PATTERNS)
    ap.add_argument("--rates", type=float, nargs="+", default=[0.02, 0.05])
    ap.add_argument("--seeds", type=int, default=2, help="scenarios per combination")
    ap.add_argument("--cars", type=int, default=2)
    ap.add_argument("--capacity", type=int, default=10)
    ap.add_argument("--duration", type=int, default=1800)
    ap.add_argument("--camera", choices=["on", "off", "both"], default="both")
    ap.add_argument("-o", "--out", default="runs/bench.json")
    args = ap.parse_args(argv)
    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))
    modes = {"on": [True], "off": [False], "both": [True, False]}[args.camera]
    data = bench(args.algorithms, args.floors, args.patterns, args.rates, args.seeds, modes,
                 cars=args.cars, capacity=args.capacity, duration=args.duration)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data), encoding="utf-8")
    print(f"{len(data['runs'])} runs -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
