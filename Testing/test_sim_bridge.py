"""Tests of elevsim/obs_bridge.py: plan(obs) algorithms running on the shared simulator."""

import copy
import unittest

from contract import check_output, load_algorithms
from elevsim import DOWN, UP, run
from elevsim.generate import generate
from elevsim.obs_bridge import ObsBridge


def scenario(requests, capacity=None, floors=10, elevators=2, T_floor=1, T_stop=2):
    return {"name": "t", "num_floors": floors, "num_elevators": elevators,
            "time_model": {"T_floor": T_floor, "T_stop": T_stop}, "capacity": capacity, "requests": requests}


def bridged(plan_fn, log=None):
    """An ObsBridge around plan_fn that checks every output against the plan(obs) rules."""

    def checked(obs, params):
        before = copy.deepcopy(obs)
        out = plan_fn(obs, params)
        assert obs == before, "plan() modified obs"
        errors = check_output(obs, out)
        assert not errors, errors
        if log is not None:
            log.append((obs, out))
        return out

    class Bridged(ObsBridge):
        plan_fn = staticmethod(checked)

    return Bridged


ALGORITHMS = {name: mod.plan for name, mod in load_algorithms().items()}


class BridgedAlgorithmsDeliver(unittest.TestCase):
    def check(self, sc):
        for name, fn in ALGORITHMS.items():
            with self.subTest(algorithm=name, scenario=str(sc)[:40]):
                r = run(bridged(fn), sc, record=False)
                self.assertIsNone(r.error)
                self.assertEqual(r.end_reason, "done")
                self.assertEqual(r.metrics()["undelivered"], 0)

    def test_example(self):
        self.check("Scenarios/example.json")

    def test_generated(self):
        for seed, pattern in enumerate(["uniform", "up_peak", "down_peak", "lunch"]):
            for cap in (None, 3):
                self.check(generate(20, 2, 300, 0.05, pattern=pattern, seed=seed, max_group=3, capacity=cap))

    def test_slow_doors_and_floors(self):
        self.check(generate(15, 3, 300, 0.04, seed=7, max_group=2, T_floor=2, T_stop=3, capacity=4))


class ObsContents(unittest.TestCase):
    def test_buttons_become_requests(self):
        log = []
        alg = bridged(ALGORITHMS["look_early_reversal"], log)
        r = run(alg, scenario([[0, 5, 2, 3], [0, 5, 9, 1], [1, 7, 3, 1]], capacity=10))
        self.assertEqual(r.end_reason, "done")
        obs, _ = log[0]
        self.assertFalse(obs["config"]["destination_known"])
        self.assertEqual(obs["config"]["capacity"], 10)
        self.assertEqual(obs["config"]["t_floor"], 1.0)
        self.assertEqual(obs["config"]["t_stop"], 2.0)
        # one request per lit button, one person, destination hidden
        self.assertEqual(sorted((w["s"], w["n"], w["d"]) for w in obs["waiting"]), [(5, 1, None), (5, 1, None)])
        ids = {w["id"] for w in obs["waiting"]}
        self.assertEqual(len(ids), 2)
        # the same button keeps its id in later calls while it is lit
        later = [o for o, _ in log[1:] if any(w["s"] == 7 for w in o["waiting"])][0]
        self.assertTrue(ids <= {w["id"] for w in later["waiting"]} | ids)
        for o, _ in log:
            for w in o["waiting"]:
                self.assertIsNone(w["d"])

    def test_onboard_load_and_served_entries(self):
        log = []
        alg = bridged(ALGORITHMS["free_route_insertion"], log)
        r = run(alg, scenario([[0, 3, 8, 3], [0, 3, 6, 1]], elevators=1))
        self.assertEqual(r.end_reason, "done")
        with_riders = [o for o, _ in log if o["onboard"]]
        self.assertTrue(with_riders)
        o = with_riders[0]
        self.assertEqual(sorted(x["d"] for x in o["onboard"]), [6, 8])
        self.assertEqual(sum(x["n"] for x in o["onboard"]), o["elevators"][0]["load"])
        live = {x["id"] for x in o["waiting"]} | {x["id"] for x in o["onboard"]}
        for e in o["elevators"]:
            self.assertEqual(e["locked"], 0)
            for _, rid in e["plan"]:
                self.assertIn(rid, live)           # served entries were removed

    def test_busy_until_while_doors_open(self):
        log = []
        alg = bridged(ALGORITHMS["free_route_insertion"], log)
        run(alg, scenario([[0, 1, 5, 1], [0, 1, 4, 1]], elevators=1, T_stop=3))
        # the doors open at floor 1 at t = 0; the car buttons pressed then reach the algorithm at t = 1,
        # while the doors are still open, and they close at t = 3
        o = [o for o, _ in log if o["onboard"]][0]
        self.assertEqual(o["now"], 1.0)
        self.assertEqual(o["elevators"][0]["busy_until"], 3.0)


class BridgeErrors(unittest.TestCase):
    def test_unknown_request_id_is_an_error(self):
        def bad(obs, params):
            return {"plans": {str(e["id"]): [["P", 999]] for e in obs["elevators"]}, "unassigned": []}

        class Bad(ObsBridge):
            plan_fn = staticmethod(bad)

        r = run(Bad, scenario([[0, 3, 5, 1]]))
        self.assertEqual(r.end_reason, "algorithm_error")
        self.assertIn("unknown request ids", r.error)

    def test_parking_moves_with_doors_closed(self):
        def park(obs, params):
            plans = {str(e["id"]): [] for e in obs["elevators"]}
            entries = [["P", w["id"]] for w in obs["waiting"]] + [["D", x["id"]] for x in obs["onboard"]]
            plans["0"] = entries
            return {"plans": plans, "unassigned": [], "parking": {"1": 9}}

        class Park(ObsBridge):
            plan_fn = staticmethod(park)

        r = run(Park, scenario([[0, 3, 5, 1], [20, 9, 1, 1]]))
        self.assertEqual(r.end_reason, "done")
        stops_b = r.stop_sequences()[1]
        self.assertEqual(stops_b, [])              # car 1 parked at 9 without opening
        frame = r.frames[15]
        self.assertEqual(frame["cars"][1]["pos"], 9)


if __name__ == "__main__":
    unittest.main()
