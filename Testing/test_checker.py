"""Tests of the rule checker itself (contract.check_output).

Each test feeds a deliberately broken output and expects the checker to
report it, so a passing test_contract.py really means the rules hold.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from contract import check_output  # noqa: E402

OBS = {
    "now": 100.0,
    "config": {"num_floors": 100, "capacity": 10, "t_floor": 1.0, "t_stop": 10.0,
               "destination_known": True},
    "elevators": [
        {"id": 0, "pos": 10.0, "load": 3, "locked": 1, "busy_until": 105.0,
         "plan": [["D", 4], ["P", 7], ["D", 7]]},
        {"id": 1, "pos": 60.0, "load": 0, "locked": 0, "busy_until": 100.0, "plan": []},
    ],
    "onboard": [{"id": 4, "n": 3, "d": 10, "elevator": 0}],
    "waiting": [{"id": 7, "t": 90.0, "s": 20, "d": 30, "n": 2},
                {"id": 8, "t": 95.0, "s": 50, "d": 40, "n": 9}],
}
VALID = {"plans": {"0": [["D", 4], ["P", 7], ["D", 7]], "1": [["P", 8], ["D", 8]]},
         "unassigned": []}


def with_plans(p0: list, p1: list, unassigned: list | None = None) -> dict:
    return {"plans": {"0": p0, "1": p1}, "unassigned": unassigned or []}


class CheckerTest(unittest.TestCase):
    def assert_flags(self, out: dict, fragment: str) -> None:
        errors = check_output(OBS, out)
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_valid_output_passes(self) -> None:
        self.assertEqual(check_output(OBS, VALID), [])

    def test_missing_keys(self) -> None:
        self.assert_flags({"plans": VALID["plans"]}, "unassigned")
        self.assert_flags({"plans": {"0": []}, "unassigned": []}, "plans keys")

    def test_locked_entry_changed(self) -> None:
        self.assert_flags(with_plans([["P", 7], ["D", 4], ["D", 7]], [["P", 8], ["D", 8]]),
                          "locked")

    def test_onboard_without_dropoff(self) -> None:
        obs = {**OBS, "elevators": [{**OBS["elevators"][0], "locked": 0, "plan": []},
                                    OBS["elevators"][1]]}
        errors = check_output(obs, with_plans([["P", 7], ["D", 7]], [["P", 8], ["D", 8]]))
        self.assertTrue(any("on-board request 4" in e for e in errors), errors)

    def test_dropoff_before_pickup(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["D", 7], ["P", 7]], [["P", 8], ["D", 8]]),
                          "D before P")

    def test_request_in_two_elevators(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["D", 7]],
                                     [["P", 7], ["P", 8], ["D", 8]]), "more than one P")

    def test_over_capacity(self) -> None:
        # load 3 - 3 + 2 + 9 = 11 > 10
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["P", 8], ["D", 7], ["D", 8]], []),
                          "exceeds capacity")

    def test_request_neither_assigned_nor_unassigned(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["D", 7]], []), "neither")

    def test_request_both_assigned_and_unassigned(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["D", 7]], [["P", 8], ["D", 8]],
                                     [8]), "both")

    def test_pickup_without_dropoff_when_destination_known(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["D", 7]], [["P", 8]]),
                          "P without a D")

    def test_unknown_request(self) -> None:
        self.assert_flags(with_plans([["D", 4], ["P", 7], ["D", 7], ["P", 99]],
                                     [["P", 8], ["D", 8]]), "unknown request")


if __name__ == "__main__":
    unittest.main()
