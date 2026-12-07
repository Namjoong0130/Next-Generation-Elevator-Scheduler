"""Run algorithms on a scenario (spec section 8).

Python:        ``from elevsim import run``
Command line:  ``python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo [more ...] --out runs/``
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path

from .result import RunResult
from .scenario import load_scenario
from .simulator import Simulator


def run(algorithm, scenario, record: bool = True, camera: bool = True) -> RunResult:
    """Run one algorithm on one scenario.

    ``algorithm`` is an Algorithm subclass (or any callable returning a new
    instance); a fresh instance is created for every run. ``scenario`` is a
    path, a dict or a Scenario. ``camera=False`` hides the number of people
    waiting, as in a building without hall cameras.
    """
    instance = algorithm() if callable(algorithm) else algorithm
    return Simulator(load_scenario(scenario), instance, record=record, camera=camera).run()


def load_algorithm(spec: str):
    """Load ``module:ClassName`` (e.g. ``Algorithms.fifo:Fifo``)."""
    if ":" not in spec:
        raise ValueError(f"algorithm must be given as module:ClassName, got {spec!r}")
    module_name, class_name = spec.split(":", 1)
    return getattr(importlib.import_module(module_name), class_name)


def main(argv=None) -> int:
    from .grader import format_table

    ap = argparse.ArgumentParser(prog="python -m elevsim.run", description="Run algorithms on a scenario.")
    ap.add_argument("scenario", help="scenario JSON file")
    ap.add_argument("algorithms", nargs="+", help="module:ClassName, e.g. Algorithms.fifo:Fifo")
    ap.add_argument("--out", default="runs", help="directory for result files (default: runs)")
    ap.add_argument("--no-frames", action="store_true", help="do not record frames (smaller files, no replay)")
    ap.add_argument("--no-camera", action="store_true",
                    help="hide the number of people waiting (a building without hall cameras)")
    args = ap.parse_args(argv)

    if str(Path.cwd()) not in sys.path:
        sys.path.insert(0, str(Path.cwd()))
    scenario = load_scenario(args.scenario)
    rows = []
    used = set()
    failed = False
    for spec in args.algorithms:
        result = run(load_algorithm(spec), scenario, record=not args.no_frames, camera=not args.no_camera)
        suffix = "" if result.camera else "__nocam"
        stem = f"{scenario.name}__{result.algorithm}{suffix}"
        k = 2
        while stem in used:                 # same display name twice: do not overwrite the first file
            stem = f"{scenario.name}__{result.algorithm}-{k}{suffix}"
            k += 1
        used.add(stem)
        path = result.save(Path(args.out) / f"{stem}.json")
        rows.append(result.metrics())
        print(f"{result.algorithm}{'' if result.camera else ' (no camera)'}: {result.end_reason} at t={result.final_time} -> {path}")
        if result.error:
            print(result.error, file=sys.stderr)
            failed = True
    print()
    print(format_table(rows))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
