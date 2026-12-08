"""Common tests for every algorithm in Algorithms/, plus a few algorithm-specific ones.

Every ``elevsim.Algorithm`` subclass defined in an ``Algorithms/*.py`` file is
picked up automatically and must, on every standard scenario, with and without
hall cameras, finish without an error, deliver everyone and give the same result
when run twice.
"""

import importlib
import inspect
import unittest
from pathlib import Path

from elevsim import Algorithm, run
from elevsim.generate import POSTECH, generate, postech_scenario

ALGORITHMS_DIR = Path(__file__).resolve().parent.parent / "Algorithms"


def load_algorithms() -> dict:
    """{class name: class} for every Algorithm subclass defined in Algorithms/*.py."""
    found = {}
    for path in sorted(ALGORITHMS_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = importlib.import_module(f"Algorithms.{path.stem}")
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, Algorithm) and obj is not Algorithm and obj.__module__ == module.__name__:
                found[name] = obj
    return found


def standard_scenarios() -> list:
    out = [("example", "Scenarios/example.json")]
    for seed, pattern in enumerate(["uniform", "up_peak", "down_peak", "lunch"]):
        out.append((f"{pattern} unlimited", generate(20, 2, 300, 0.05, pattern=pattern, seed=seed, max_group=3)))
        out.append((f"{pattern} capacity 3", generate(20, 2, 300, 0.05, pattern=pattern, seed=seed, max_group=3,
                                                      capacity=3)))
    out.append(("3 cars, slow floors and doors", generate(15, 3, 300, 0.04, seed=7, max_group=2, T_floor=2, T_stop=3,
                                                          capacity=4)))
    out.append(("100 floors", generate(100, 2, 600, 0.02, seed=11, max_group=3, capacity=10)))
    for pattern in POSTECH:             # POSTECH tests: 6 floors, 2 cars
        out.append((f"POSTECH {pattern}", postech_scenario(pattern, 600, seed=5)))
    return out


ALGORITHMS = load_algorithms()
SCENARIOS = standard_scenarios()


def scenario(requests, floors=60, elevators=1, capacity=None):
    return {"name": "t", "num_floors": floors, "num_elevators": elevators,
            "time_model": {"T_floor": 1, "T_stop": 2}, "capacity": capacity, "requests": requests}


class EveryAlgorithm(unittest.TestCase):
    def test_found(self):
        for name in ("Fifo", "FreeRouteInsertion", "LookEarlyReversal"):
            self.assertIn(name, ALGORITHMS)

    def test_delivers_everyone(self):
        for alg_name, alg in ALGORITHMS.items():
            for (sc_name, sc), camera in [(s, c) for s in SCENARIOS for c in (True, False)]:
                with self.subTest(algorithm=alg_name, scenario=sc_name, camera=camera):
                    r = run(alg, sc, record=False, camera=camera)
                    self.assertIsNone(r.error)
                    self.assertEqual(r.end_reason, "done")
                    self.assertEqual(r.metrics()["undelivered"], 0)

    def test_deterministic(self):
        for alg_name, alg in ALGORITHMS.items():
            for sc_name, sc in SCENARIOS[:4]:
                with self.subTest(algorithm=alg_name, scenario=sc_name):
                    a, b = run(alg, sc, record=False), run(alg, sc, record=False)
                    self.assertEqual(a.stop_sequences(), b.stop_sequences())

    def test_full_car_drops_off_before_picking_up(self):
        # Two people fill the car at 1 (going to 10); the person at 5 is fetched
        # after the drop-off, never left behind on the way up.
        sc = scenario([[0, 1, 10, 2], [1, 5, 8, 1]], floors=20, capacity=2)
        for alg_name in ("FreeRouteInsertion", "LookEarlyReversal"):
            with self.subTest(algorithm=alg_name):
                r = run(ALGORITHMS[alg_name], sc)
                self.assertEqual(r.metrics()["left_behind"], 0)
                self.assertEqual(r.metrics()["undelivered"], 0)


class FreeRouteInsertionTests(unittest.TestCase):
    def setUp(self):
        self.alg = ALGORITHMS["FreeRouteInsertion"]

    def test_small_budget_and_no_local_search_still_deliver(self):
        for params in ({"max_count": 50}, {"use_relocate": False, "use_exchange": False}, {"max_count": None}):
            with self.subTest(**params):
                r = run(lambda: self.alg(**params), SCENARIOS[2][1], record=False)
                self.assertEqual(r.end_reason, "done")
                self.assertEqual(r.metrics()["undelivered"], 0)

    def test_idle_car_parks_near_demand(self):
        # Calls from floor 50 down to 1 leave the car at floor 1; parking brings it back up towards 50
        # (with the doors closed), because the expected waiting saved beats the energy of moving.
        r = run(self.alg, scenario([[0, 50, 1, 1], [60, 50, 1, 1], [400, 50, 1, 1]]))
        self.assertEqual(r.end_reason, "done")
        frame = next(f for f in r.frames if f["t"] == 350)
        self.assertGreater(frame["cars"][0]["pos"], 40)
        # parking never opens the doors: every opening is a pickup at 50 or a drop-off at 1
        self.assertTrue(all(s[1:] in ([50, "down"], [1, None]) for s in r.stop_sequences()[0]))

    def test_camera_serves_the_larger_group_first(self):
        # Car at floor 10; one person at 5 and a group of 5 at 15, both 5 floors away.
        sc = dict(scenario([[0, 5, 1, 1], [0, 15, 30, 5]], floors=40), start_floors=[10])
        first = lambda camera: run(self.alg, sc, camera=camera).stop_sequences()[0][0][1:]
        self.assertEqual(first(True), [15, "up"])
        self.assertEqual(first(False), [5, "down"])     # without cameras both calls look like one person

    def test_unknown_parameter_is_rejected(self):
        with self.assertRaises(TypeError):
            self.alg(alpha2=1)


class LookEarlyReversalTests(unittest.TestCase):
    def setUp(self):
        self.alg = ALGORITHMS["LookEarlyReversal"]

    @staticmethod
    def reversals(result) -> int:
        return sum(bool((f.get("debug") or {}).get("reversal_targets")) for f in result.frames)

    def test_huge_penalty_disables_early_reversal(self):
        for sc_name, sc in SCENARIOS[1:5]:
            with self.subTest(scenario=sc_name):
                r = run(lambda: self.alg(reversal_penalty=1e9), sc)
                self.assertEqual(r.end_reason, "done")
                self.assertEqual(self.reversals(r), 0)

    def test_picks_up_only_in_the_direction_of_travel(self):
        # Car going up from floor 1 to drop someone at 40; a DOWN call at 20 is not picked up on the way up.
        r = run(self.alg, scenario([[0, 1, 40, 1], [3, 20, 10, 1]]))
        self.assertEqual(r.end_reason, "done")
        stops = [s[1:] for s in r.stop_sequences()[0]]
        self.assertLess(stops.index([40, None]), stops.index([20, "down"]))


if __name__ == "__main__":
    unittest.main()
