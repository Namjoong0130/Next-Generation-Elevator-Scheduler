"""RL environment for tuning the parameters of the score J in one Postech situation.

J is FreeRouteInsertion's score; LookEarlyReversal uses it too (``TUNED`` lists both). One episode is one whole
simulation (a one-step decision problem):

* action: the parameters used for the whole run. Only ratios of alpha, beta and gamma matter in J, so alpha is
  fixed at 1 and the action is (beta, gamma, p, kappa), plus LookEarlyReversal's reversal penalty, searched on the
  scales in ``TUNED[...]["space"]``;
* reward: minus the cost of the run, from measured results and never from J itself (J changes with the action, so
  an agent could lower it just by shrinking the weights)::

      cost = sum over metrics of  weight * (metric of this run) / (metric of the reference)

  The reference is FreeRouteInsertion with its default parameters on the same scenarios (same people), for every
  algorithm, so costs of different algorithms can be compared: the reference costs 1.0 and 0.9 is 10% better.
  The weights say what matters in each situation (``OBJECTIVES``).
"""

from __future__ import annotations

import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from Algorithms.free_route_insertion import FreeRouteInsertion  # noqa: E402
from Algorithms.look_early_reversal import LookEarlyReversal  # noqa: E402
from elevsim import run  # noqa: E402
from elevsim.generate import postech_scenario  # noqa: E402

#: How much each result counts in each situation; every row sums to 1. Time matters most in the exam period and for
#: Postech Visitation, energy outside the exam period. ASSUMPTION: the exact shares.
OBJECTIVES = {
    "exam": {"wait_mean": 0.4, "ride_mean": 0.4, "energy": 0.2},
    "non_exam": {"wait_mean": 0.2, "ride_mean": 0.2, "energy": 0.6},
    "event": {"wait_mean": 0.4, "ride_mean": 0.4, "energy": 0.2},
}
METRICS = ("wait_mean", "wait_p95", "ride_mean", "energy")
#: Energy = floors + 5 x door openings. Fixed, not the action's kappa, so every action is measured the same way.
ENERGY_KAPPA = 5.0

#: name: (lowest, highest, logarithmic scale)
SPACE = {"beta": (0.01, 100.0, True), "gamma": (0.01, 1000.0, True), "p": (1.0, 3.0, False),
         "kappa": (1.0, 100.0, True)}
DEFAULT = {"alpha": 1.0, "beta": 1.0, "gamma": 1.0, "p": 2.0, "kappa": 5.0}     # same ratios as 1/3, 1/3, 1/3

#: The algorithms that can be tuned: class, action space, default parameters (alpha = 1) and short name.
TUNED = {
    "FreeRouteInsertion": {"cls": FreeRouteInsertion, "space": SPACE, "default": DEFAULT, "short": "FreeRoute"},
    "LookEarlyReversal": {"cls": LookEarlyReversal, "space": {**SPACE, "reversal_penalty": (1.0, 10000.0, True)},
                          "default": {**DEFAULT, "reversal_penalty": 300.0}, "short": "LookEarlyRev"},
}
REFERENCE = (FreeRouteInsertion, DEFAULT)       # what every cost is relative to

DURATION = 3600             # ticks in which people arrive (30 minutes at 0.5 s per tick)
TRAIN, VALIDATION, TEST = 0, 1_000_000, 2_000_000       # first scenario seed of each set; they never overlap


def to_params(action, space=SPACE) -> dict:
    """Parameters for ``action``, one number in [0, 1] per entry of ``space`` (values outside are clipped)."""
    params = {"alpha": 1.0}
    for a, (name, (lo, hi, log)) in zip(action, space.items()):
        a = min(max(a, 0.0), 1.0)
        v = lo * (hi / lo) ** a if log else lo + (hi - lo) * a
        params[name] = float(f"{v:.3g}")        # values that can be typed into the viewer
    return params


def to_action(params, space=SPACE) -> list:
    """Inverse of to_params (up to rounding)."""
    return [math.log(params[k] / lo) / math.log(hi / lo) if log else (params[k] - lo) / (hi - lo)
            for k, (lo, hi, log) in space.items()]


def simulate(job) -> dict:
    """Metrics of one run. ``job`` = (algorithm class, its parameters, situation, scenario seed)."""
    cls, params, situation, seed = job
    result = run(lambda: cls(**params), postech_scenario(situation, DURATION, seed=seed), record=False)
    m = result.metrics()
    if result.error or m["undelivered"]:
        raise RuntimeError(f"{cls.__name__} {params} failed on {situation} seed {seed}: {result.error}")
    m["energy"] = m["floors_travelled"] + ENERGY_KAPPA * m["stops"]
    return {k: m[k] for k in METRICS}


def mean(xs) -> float:
    return sum(xs) / len(xs)


def cost(situation, runs, base) -> float:
    """Cost of ``runs`` relative to ``base`` (metrics of the reference on the same seeds)."""
    return sum(w * mean([r[k] for r in runs]) / mean([b[k] for b in base])
               for k, w in OBJECTIVES[situation].items())


class TuningEnv:
    """Evaluates many actions of one algorithm at once, on ``workers`` CPU cores (default: half of them).

    Use as a context manager.
    """

    def __init__(self, situation: str, algorithm: str = "FreeRouteInsertion", workers: int = None):
        if situation not in OBJECTIVES:
            raise ValueError(f"situation must be one of {tuple(OBJECTIVES)}")
        if algorithm not in TUNED:
            raise ValueError(f"algorithm must be one of {tuple(TUNED)}")
        self.situation, self.algorithm = situation, algorithm
        self.cls, self.space, self.default = (TUNED[algorithm][k] for k in ("cls", "space", "default"))
        self.pool = ProcessPoolExecutor(workers or max(1, (os.cpu_count() or 2) // 2))
        self.runs = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.pool.shutdown(cancel_futures=True)

    def results(self, entries, seeds) -> list:
        """Per (algorithm class, params) entry: the metrics of its run on every seed."""
        seeds = list(seeds)
        jobs = [(cls, params, self.situation, s) for cls, params in entries for s in seeds]
        self.runs += len(jobs)
        flat = list(self.pool.map(simulate, jobs, chunksize=4))
        return [flat[i:i + len(seeds)] for i in range(0, len(flat), len(seeds))]

    def to_params(self, action) -> dict:
        return to_params(action, self.space)

    def rewards(self, params_list, seeds) -> list:
        """Reward (minus cost) of each parameter set, all on the same scenarios."""
        base, *rows = self.results([REFERENCE, *((self.cls, p) for p in params_list)], seeds)
        return [-cost(self.situation, r, base) for r in rows]
