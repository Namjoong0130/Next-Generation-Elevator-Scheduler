"""Algorithm-specific tests for Algorithms/look_early_reversal.py.

The common rules are checked for every algorithm in test_contract.py; these
tests check this algorithm's own behaviour (LOOK order, early reversal).

Run from the repository root:  python -m unittest discover -s Testing -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract import load_algorithm  # noqa: E402

look = load_algorithm("look_early_reversal")

# The settings of Junho's original script: 12 people, 2 s per floor, 4 s per stop.
CFG = {"num_floors": 100, "capacity": 12, "t_floor": 2.0, "t_stop": 4.0,
       "destination_known": True}


def elev(eid: int, pos: float, pl: list, load: int = 0) -> dict:
    return {"id": eid, "pos": pos, "load": load, "locked": 0, "busy_until": 100.0, "plan": pl}


class LookEarlyReversalTest(unittest.TestCase):
    def test_look_passes_call_going_the_other_way(self) -> None:
        # Moving up with a rider to 50; a down call at 30 is served on the way back.
        obs = {"now": 100.0, "config": CFG,
               "elevators": [elev(0, 10.5, [["D", 1]], load=2)],
               "onboard": [{"id": 1, "n": 2, "d": 50, "elevator": 0}],
               "waiting": [{"id": 2, "t": 99.0, "s": 30, "d": 5, "n": 1}]}
        out = look.plan(obs)
        self.assertEqual(out["plans"]["0"], [["D", 1], ["P", 2], ["D", 2]])
        self.assertEqual(out["reversal_targets"], {})

    def test_early_reversal_when_cheaper(self) -> None:
        # Moving up toward a single rider at 90; a group of 6 calls just behind,
        # at 18. Turning back for them is cheaper than finishing the sweep first.
        obs = {"now": 100.0, "config": CFG,
               "elevators": [elev(0, 20.5, [["P", 1], ["D", 1]])], "onboard": [],
               "waiting": [{"id": 1, "t": 90.0, "s": 90, "d": 95, "n": 1},
                           {"id": 2, "t": 100.0, "s": 18, "d": 25, "n": 6}]}
        out = look.plan(obs)
        self.assertEqual(out["plans"]["0"], [["P", 2], ["D", 2], ["P", 1], ["D", 1]])
        self.assertEqual(out["reversal_targets"], {"0": 2})
        # With a huge penalty the car keeps its LOOK sweep.
        out = look.plan(obs, {"reversal_penalty": 1e9})
        self.assertEqual(out["plans"]["0"], [["P", 1], ["D", 1], ["P", 2], ["D", 2]])
        self.assertEqual(out["reversal_targets"], {})

    def test_reversal_in_progress_is_recovered_from_the_plan(self) -> None:
        # Heading down to fetch call 2 while the rider's destination (60) is
        # above: only an early reversal does that, so the state is recovered.
        obs = {"now": 100.0, "config": CFG,
               "elevators": [elev(0, 30.5, [["P", 2], ["D", 2], ["D", 1]], load=1)],
               "onboard": [{"id": 1, "n": 1, "d": 60, "elevator": 0}],
               "waiting": [{"id": 2, "t": 95.0, "s": 18, "d": 40, "n": 3}]}
        out = look.plan(obs)
        self.assertEqual(out["reversal_targets"], {"0": 2})
        self.assertEqual(out["plans"]["0"][0], ["P", 2])


if __name__ == "__main__":
    unittest.main()
