"""Tests of the parameter tuning in RL/ (small settings; they do not check how good the tuned values are)."""

import sys
import tempfile
import unittest
from pathlib import Path

RL = Path(__file__).resolve().parent.parent / "RL"
sys.path.insert(0, str(RL))

import env as rl_env  # noqa: E402
import report  # noqa: E402
import tune_weights  # noqa: E402
from Algorithms.free_route_insertion import FreeRouteInsertion  # noqa: E402
from elevsim.generate import POSTECH  # noqa: E402


class ParameterTuningTests(unittest.TestCase):
    def test_objectives_cover_every_situation_and_sum_to_one(self):
        self.assertEqual(set(rl_env.OBJECTIVES), set(POSTECH))
        for weights in rl_env.OBJECTIVES.values():
            self.assertAlmostEqual(sum(weights.values()), 1.0)

    def test_action_round_trip_and_limits(self):
        self.assertEqual(rl_env.to_params(rl_env.to_action(rl_env.DEFAULT)), rl_env.DEFAULT)
        low, high = rl_env.to_params([-9] * 4), rl_env.to_params([9] * 4)
        for name, (lo, hi, _) in rl_env.SPACE.items():
            self.assertEqual((low[name], high[name]), (lo, hi))

    def test_cost_is_relative_to_the_default(self):
        base = [{"wait_mean": 10, "ride_mean": 40, "energy": 500}]
        self.assertAlmostEqual(rl_env.cost("exam", base, base), 1.0)
        half = [{k: v / 2 for k, v in base[0].items()}]
        self.assertAlmostEqual(rl_env.cost("exam", half, base), 0.5)

    def test_scaling_all_weights_changes_nothing(self):
        # Why alpha can be fixed at 1: only the ratios of alpha, beta and gamma matter.
        job = lambda p: (FreeRouteInsertion, p, "non_exam", 3)
        self.assertEqual(rl_env.simulate(job({})), rl_env.simulate(job(rl_env.DEFAULT)))

    def test_training_is_reproducible(self):
        with rl_env.TuningEnv("non_exam", workers=2) as env:
            a, b = (tune_weights.reinforce(env, 2, 4, 1, seed=0, log=None) for _ in range(2))
        self.assertEqual(a, b)

    def test_saved_parameters_are_valid(self):
        for situation, entry in report.load().items():
            self.assertIn(situation, POSTECH)
            FreeRouteInsertion(**entry["params"])
            self.assertLessEqual(entry["validation_cost"], 1.0)

    def test_report_reloads_only_while_training(self):
        partial = {"status": "Training", "objective": rl_env.OBJECTIVES["exam"], "restarts": []}
        with tempfile.TemporaryDirectory() as folder:
            page = report.write({"exam": partial}, Path(folder)).read_text(encoding="utf-8")
            self.assertIn('http-equiv="refresh"', page)
            self.assertNotIn('http-equiv="refresh"', report.write({}, Path(folder)).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
