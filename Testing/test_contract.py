"""Common tests applied to every algorithm in Algorithms/.

Every module there that defines plan(obs, params) is run on every standard
scenario (scenarios.py) and must:
  * return an output that satisfies the rules of Algorithms/README.md;
  * be deterministic (same input, same output);
  * be stateless (an unrelated call in between changes nothing);
  * not modify its input.

Run from the repository root:  python -m unittest discover -s Testing -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract import check_output, load_algorithms  # noqa: E402
from scenarios import copy_obs, standard_scenarios  # noqa: E402

ALGORITHMS = load_algorithms()
SCENARIOS = standard_scenarios()


class ContractTest(unittest.TestCase):
    def test_algorithms_found(self) -> None:
        self.assertTrue(ALGORITHMS, "no module with plan() found in Algorithms/")

    def test_output_follows_rules(self) -> None:
        for name, module in ALGORITHMS.items():
            for scen, obs in SCENARIOS:
                with self.subTest(algorithm=name, scenario=scen):
                    out = module.plan(copy_obs(obs))
                    self.assertEqual(check_output(obs, out), [])

    def test_oversize_group_is_unassigned(self) -> None:
        for name, module in ALGORITHMS.items():
            for scen, obs in SCENARIOS:
                if not scen.startswith("oversize_group"):
                    continue
                with self.subTest(algorithm=name, scenario=scen):
                    self.assertIn(0, module.plan(copy_obs(obs))["unassigned"])

    def test_deterministic(self) -> None:
        for name, module in ALGORITHMS.items():
            for scen, obs in SCENARIOS:
                with self.subTest(algorithm=name, scenario=scen):
                    self.assertEqual(module.plan(copy_obs(obs)), module.plan(copy_obs(obs)))

    def test_stateless(self) -> None:
        other = SCENARIOS[2][1]
        for name, module in ALGORITHMS.items():
            for scen, obs in SCENARIOS:
                with self.subTest(algorithm=name, scenario=scen):
                    first = module.plan(copy_obs(obs))
                    module.plan(copy_obs(other))
                    self.assertEqual(module.plan(copy_obs(obs)), first)

    def test_input_not_modified(self) -> None:
        for name, module in ALGORITHMS.items():
            for scen, obs in SCENARIOS:
                with self.subTest(algorithm=name, scenario=scen):
                    given = copy_obs(obs)
                    module.plan(given)
                    self.assertEqual(given, obs)


if __name__ == "__main__":
    unittest.main()
