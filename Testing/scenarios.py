"""Standard input scenarios (obs) used to test every algorithm the same way.

Each scenario is a valid obs as described in Algorithms/README.md. The random
scenarios use a fixed seed, so every run sees the same data.
"""

from __future__ import annotations

import copy
import random


def config(known: bool = True, capacity: int = 10, floors: int = 100) -> dict:
    return {"num_floors": floors, "capacity": capacity, "t_floor": 1.0,
            "t_stop": 10.0, "destination_known": known}


def elevator(eid: int, pos: float, plan: list | None = None, load: int = 0,
             locked: int = 0, busy_until: float = 100.0) -> dict:
    return {"id": eid, "pos": pos, "load": load, "locked": locked,
            "busy_until": busy_until, "plan": plan or []}


def call(rid: int, t: float, s: int, d: int | None, n: int, known: bool = True) -> dict:
    return {"id": rid, "t": t, "s": s, "d": d if known else None, "n": n}


def _random_calls(seed: int, m: int, known: bool, capacity: int) -> list[dict]:
    rng = random.Random(seed)
    calls = []
    for rid in range(m):
        s = rng.randint(1, 100)
        d = rng.randint(1, 100)
        while d == s:
            d = rng.randint(1, 100)
        calls.append(call(rid, 100.0 - rng.uniform(0, 60), s, d,
                          rng.randint(1, min(4, capacity)), known))
    return calls


def standard_scenarios() -> list[tuple[str, dict]]:
    """Return [(name, obs)] covering the situations every algorithm must handle."""
    out: list[tuple[str, dict]] = []
    for known in (True, False):
        tag = "known" if known else "unknown"

        out.append((f"empty_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [elevator(0, 1.0), elevator(1, 100.0)],
            "onboard": [], "waiting": []}))

        out.append((f"single_call_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [elevator(0, 1.0), elevator(1, 100.0)],
            "onboard": [], "waiting": [call(0, 95.0, 40, 70, 2, known)]}))

        out.append((f"many_calls_{tag}", {
            "now": 100.0, "config": config(known, capacity=12),
            "elevators": [elevator(0, 1.0), elevator(1, 60.0)],
            "onboard": [], "waiting": _random_calls(7, 12, known, 12)}))

        # Calls already assigned by an earlier call of plan(), plus a new one.
        out.append((f"existing_plans_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [
                elevator(0, 10.0, [["P", 0], ["D", 0]] if known else [["P", 0]]),
                elevator(1, 80.0, [["P", 1], ["D", 1]] if known else [["P", 1]])],
            "onboard": [],
            "waiting": [call(0, 90.0, 20, 50, 1, known), call(1, 92.0, 70, 30, 2, known),
                        call(2, 99.0, 55, 5, 3, known)]}))

        # Passengers on board whose D entries are missing from the plan.
        out.append((f"onboard_without_plan_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [elevator(0, 30.0, [], load=5), elevator(1, 70.0, [], load=2)],
            "onboard": [{"id": 10, "n": 3, "d": 50, "elevator": 0},
                        {"id": 11, "n": 2, "d": 5, "elevator": 0},
                        {"id": 12, "n": 2, "d": 90, "elevator": 1}],
            "waiting": [call(0, 98.0, 40, 60, 2, known)]}))

        # Doors open at floor 50 for a pickup (locked = 1).
        out.append((f"locked_pickup_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [
                elevator(0, 50.0, [["P", 0], ["D", 0]] if known else [["P", 0]],
                         locked=1, busy_until=106.0),
                elevator(1, 10.0)],
            "onboard": [],
            "waiting": [call(0, 99.0, 50, 80, 2, known), call(1, 60.0, 52, 90, 4, known),
                        call(2, 70.0, 12, 3, 1, known)]}))

        # Doors open for a drop-off of a passenger who has already left.
        out.append((f"locked_stale_dropoff_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [elevator(0, 30.0, [["D", 99]], locked=1, busy_until=104.0),
                          elevator(1, 90.0)],
            "onboard": [], "waiting": [call(0, 95.0, 20, 40, 2, known)]}))

        # Nearly full car: plans must respect capacity.
        out.append((f"tight_capacity_{tag}", {
            "now": 100.0, "config": config(known, capacity=10),
            "elevators": [elevator(0, 1.0, [["D", 10]], load=8), elevator(1, 100.0)],
            "onboard": [{"id": 10, "n": 8, "d": 30, "elevator": 0}],
            "waiting": [call(0, 90.0, 10, 20, 5, known), call(1, 92.0, 15, 40, 6, known),
                        call(2, 94.0, 5, 6, 3, known)]}))

        # A group larger than the capacity can never be assigned.
        out.append((f"oversize_group_{tag}", {
            "now": 100.0, "config": config(known, capacity=10),
            "elevators": [elevator(0, 1.0), elevator(1, 50.0)],
            "onboard": [],
            "waiting": [call(0, 90.0, 10, 20, 20, known), call(1, 95.0, 30, 40, 2, known)]}))

        # A car between floors (moving).
        out.append((f"moving_car_{tag}", {
            "now": 100.0, "config": config(known),
            "elevators": [
                elevator(0, 33.4, [["P", 0], ["D", 0]] if known else [["P", 0]]),
                elevator(1, 70.0)],
            "onboard": [],
            "waiting": [call(0, 90.0, 40, 10, 2, known), call(1, 99.0, 36, 80, 1, known)]}))

        # Past calls available for demand statistics (parking).
        out.append((f"idle_with_history_{tag}", {
            "now": 3600.0, "config": config(known),
            "elevators": [elevator(0, 1.0, busy_until=3600.0),
                          elevator(1, 100.0, busy_until=3600.0)],
            "onboard": [], "waiting": [],
            "history": [{"t": 3000.0 + 20 * k, "s": 1 + (17 * k) % 100, "n": 2}
                        for k in range(25)]}))
    return out


def copy_obs(obs: dict) -> dict:
    return copy.deepcopy(obs)
