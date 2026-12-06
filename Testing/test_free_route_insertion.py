"""Algorithm-specific tests for Algorithms/free_route_insertion.py.

The common rules are checked for every algorithm in test_contract.py; these
tests check this algorithm's own behaviour (score values, exchange move,
parking, evaluation budget).

Run from the repository root:  python -m unittest discover -s Testing -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract import check_output, load_algorithm  # noqa: E402

fr = load_algorithm("free_route_insertion")

# The hand-computed numbers below assume alpha = 1 (not the 1/3 default).
BASE = {"alpha": 1.0, "p": 1.0, "beta": 0.0}


def cfg(known: bool = False, capacity: int = 1000) -> dict:
    return {"num_floors": 100, "capacity": capacity, "t_floor": 1.0,
            "t_stop": 10.0, "destination_known": known}


def elev(eid: int, pos: float, pl: list, locked: int = 0, busy: float = 100.0,
         load: int = 0) -> dict:
    return {"id": eid, "pos": pos, "load": load, "locked": locked,
            "busy_until": busy, "plan": pl}


class FreeRouteInsertionTest(unittest.TestCase):
    def test_insertion_order(self) -> None:
        # Elevator at 10. C1: floor 15, n=2, w=10. C2: floor 5, n=8, w=20.
        # [C1, C2]: 2*(10+5) + 8*(20+25) = 390;  [C2, C1]: 2*(10+25) + 8*(20+5) = 270
        obs = {"now": 100.0, "config": cfg(),
               "elevators": [elev(0, 10.0, [["P", 2]])], "onboard": [],
               "waiting": [{"id": 1, "t": 90.0, "s": 15, "d": None, "n": 2},
                           {"id": 2, "t": 80.0, "s": 5, "d": None, "n": 8}]}
        out = fr.plan(obs, {**BASE, "gamma": 0.0})
        self.assertEqual(out["plans"]["0"], [["P", 2], ["P", 1]])
        self.assertAlmostEqual(out["cost"], 270.0)
        self.assertEqual(out["unassigned"], [])

    def test_exchange_helps_where_relocate_does_not(self) -> None:
        # A at 35 with c1 (floor 95), B at 65 with c2 (floor 5), n=3, w=0.
        # Start J=4260, best relocate 4380, after exchange 2280.
        obs = {"now": 100.0, "config": cfg(),
               "elevators": [elev(0, 35.0, [["P", 1]]), elev(1, 65.0, [["P", 2]])],
               "onboard": [],
               "waiting": [{"id": 1, "t": 100.0, "s": 95, "d": None, "n": 3},
                           {"id": 2, "t": 100.0, "s": 5, "d": None, "n": 3}]}
        prm = {**BASE, "gamma": 30.0, "kappa": 5.0}
        no_ex = fr.plan(obs, {**prm, "use_exchange": False})
        self.assertEqual(no_ex["plans"], {"0": [["P", 1]], "1": [["P", 2]]})
        self.assertAlmostEqual(no_ex["cost"], 4260.0)
        ex = fr.plan(obs, {**prm, "use_exchange": True})
        self.assertEqual(ex["plans"], {"0": [["P", 2]], "1": [["P", 1]]})
        self.assertAlmostEqual(ex["cost"], 2280.0)

    def test_locked_entry_stays_first(self) -> None:
        obs = {"now": 100.0, "config": cfg(),
               "elevators": [elev(0, 50.0, [["P", 1], ["P", 2]], locked=1, busy=105.0),
                             elev(1, 10.0, [])],
               "onboard": [],
               "waiting": [{"id": 1, "t": 99.0, "s": 50, "d": None, "n": 1},
                           {"id": 2, "t": 0.0, "s": 90, "d": None, "n": 9},
                           {"id": 3, "t": 0.0, "s": 52, "d": None, "n": 9},
                           {"id": 4, "t": 50.0, "s": 11, "d": None, "n": 1}]}
        for gamma in (0.0, 1.0, 30.0):
            for use_exchange in (False, True):
                with self.subTest(gamma=gamma, use_exchange=use_exchange):
                    out = fr.plan(obs, {**BASE, "gamma": gamma, "use_exchange": use_exchange})
                    self.assertEqual(out["plans"]["0"][0], ["P", 1])
                    ids = sorted(r for pl in out["plans"].values() for _, r in pl)
                    self.assertEqual(ids, [1, 2, 3, 4])

    def test_parking_uses_call_statistics(self) -> None:
        hist = [{"t": 3000.0 + 10 * k, "s": 50, "n": 3} for k in range(10)]
        obs = {"now": 3600.0, "config": cfg(), "elevators": [elev(0, 1.0, [], busy=3600.0)],
               "onboard": [], "waiting": [], "history": hist}
        self.assertEqual(fr.plan(obs)["parking"], {"0": 50})
        obs["elevators"] = [elev(0, 48.0, [], busy=3600.0)]
        # A tiny waiting weight: the gain is not worth the energy of moving.
        self.assertEqual(fr.plan(obs, {"alpha": 0.001})["parking"], {"0": 48})
        obs["history"] = []
        self.assertEqual(fr.plan(obs)["parking"], {"0": 48})

    def test_over_capacity_plans_are_never_chosen(self) -> None:
        obs = {"now": 100.0, "config": cfg(True, capacity=10),
               "elevators": [elev(0, 1.0, [["D", 1]], load=8)],
               "onboard": [{"id": 1, "n": 8, "d": 30, "elevator": 0}],
               "waiting": [{"id": 2, "t": 90.0, "s": 10, "d": 20, "n": 5},
                           {"id": 3, "t": 95.0, "s": 5, "d": 6, "n": 20}]}
        out = fr.plan(obs)
        pl = out["plans"]["0"]
        self.assertGreater(pl.index(["P", 2]), pl.index(["D", 1]))  # boards after drop-off
        self.assertEqual(out["unassigned"], [3])

    def test_evaluation_budget(self) -> None:
        obs = {"now": 100.0, "config": cfg(True, capacity=20),
               "elevators": [elev(0, 1.0, []), elev(1, 60.0, [])], "onboard": [],
               "waiting": [{"id": i, "t": 100.0 - (7 * i) % 60, "s": 1 + (37 * i) % 100,
                            "d": 1 + (53 * i + 11) % 100, "n": 1 + i % 3}
                           for i in range(25)]}
        full = fr.plan(obs, {"max_count": None})
        cut = fr.plan(obs, {"max_count": 500})
        self.assertTrue(cut["budget_exhausted"])
        self.assertFalse(full["budget_exhausted"])
        self.assertEqual(cut["unassigned"], [])
        self.assertGreaterEqual(cut["cost"], full["cost"] - 1e-6)
        self.assertEqual(check_output(obs, cut), [])


if __name__ == "__main__":
    unittest.main()
