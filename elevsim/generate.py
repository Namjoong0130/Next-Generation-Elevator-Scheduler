"""Random scenario generator.

    python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.05 \
        --pattern uniform --seed 1 -o Scenarios/u1.json

Patterns:
    uniform    origin and destination uniformly random
    up_peak    80% of trips start at the lobby (morning)
    down_peak  80% of trips end at the lobby (evening)
    lunch      40% to the lobby, 40% from the lobby, 20% between other floors

POSTECH test situations (6 floors, 2 cars, 12 people per car; see POSTECH and postech_scenario):
    exam       exam period: very busy between floors 2 and 5, a few trips to and from the lobby
    non_exam   outside the exam period: light traffic between all floors
    event      Postech Visitation (이공계대탐험): calls come only from floors 2 and 5

The elevator's time values (floor heights, speed, acceleration, door times, seconds per tick) come from
config/elevator.json; --simple uses the simple model with --t-floor / --t-stop instead.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import random
import sys

from .config import default_time_model
from .physics import TimeModel
from .scenario import Scenario

#: POSTECH test situations. Always 6 floors, 2 cars and 12 people per car; ``rate_per_s`` is requests per second.
#: ASSUMPTION (to be checked against real counts): the rates, group sizes and trip shares below.
POSTECH_FLOORS, POSTECH_CARS, POSTECH_CAPACITY = 6, 2, 12
POSTECH = {
    "exam": {"label": "Exam period", "rate_per_s": 1 / 8, "max_group": 2,
             "about": "Very busy between floors 2 and 5 (85% of trips); the rest go to or from the lobby"},
    "non_exam": {"label": "Non-exam period", "rate_per_s": 1 / 45, "max_group": 2,
                 "about": "Light traffic between all floors"},
    "event": {"label": "Postech Visitation (이공계대탐험)", "rate_per_s": 1 / 6, "max_group": 4,
              "about": "Calls only from floors 2 and 5: 70% go to the other one, 30% leave via the lobby"},
}
PATTERNS = ("uniform", "up_peak", "down_peak", "lunch") + tuple(POSTECH)


def sample_trip(rng: random.Random, pattern: str, num_floors: int, lobby: int = 1):
    """One random (origin, destination) for ``pattern``. Used by generate() and the viewer's Live tab."""
    def other_than(f: int) -> int:
        x = rng.randint(1, num_floors - 1)
        return x + 1 if x >= f else x

    r = rng.random()
    if pattern == "up_peak" and r < 0.8:
        return lobby, other_than(lobby)
    if pattern == "down_peak" and r < 0.8:
        return other_than(lobby), lobby
    if pattern == "lunch":
        if r < 0.4:
            return other_than(lobby), lobby
        if r < 0.8:
            return lobby, other_than(lobby)
    if pattern == "exam":
        if r < 0.85:                        # between the study floors 2..5
            s = rng.randint(2, 5)
            d = rng.randint(2, 4)
            return s, d + 1 if d >= s else d
        return (lobby, other_than(lobby)) if r < 0.925 else (other_than(lobby), lobby)
    if pattern == "event":
        s = rng.choice((2, 5))
        return (s, 7 - s) if r < 0.7 else (s, lobby)
    s = rng.randint(1, num_floors)          # uniform, non_exam, and the rest of the peaks
    return s, other_than(s)


def postech_scenario(pattern: str, duration: int, seed: int = 0, time_model=None) -> Scenario:
    """A POSTECH test situation: 6 floors, 2 cars, 12 people per car, the pattern's rate and group sizes."""
    if pattern not in POSTECH:
        raise ValueError(f"pattern must be one of {tuple(POSTECH)}")
    info = POSTECH[pattern]
    tm = time_model or default_time_model()
    return generate(POSTECH_FLOORS, POSTECH_CARS, duration, info["rate_per_s"] * tm.tick_seconds, pattern=pattern,
                    seed=seed, max_group=info["max_group"], capacity=POSTECH_CAPACITY, time_model=tm,
                    name=f"postech-{pattern}-s{seed}")


def generate(num_floors: int, num_elevators: int, duration: int, rate: float, pattern: str = "uniform",
             seed: int = 0, lobby: int = 1, max_group: int = 1, T_floor: int = None, T_stop: int = None,
             name: str = None, capacity: int = None, time_model=None) -> Scenario:
    """Poisson arrivals with ``rate`` requests per tick over ``[0, duration)``.

    The time model is ``time_model`` when given; else the simple model when ``T_floor`` or ``T_stop`` is given
    (the other one taking its default, 1 or 2); else the one in config/elevator.json.
    """
    if pattern not in PATTERNS:
        raise ValueError(f"pattern must be one of {PATTERNS}")
    if pattern in POSTECH and num_floors < POSTECH_FLOORS:
        raise ValueError(f"pattern {pattern} needs at least {POSTECH_FLOORS} floors")
    rng = random.Random(seed)

    def trip():
        return sample_trip(rng, pattern, num_floors, lobby)

    requests = []
    t = rng.expovariate(rate) if rate > 0 else duration
    while t < duration:
        s, d = trip()
        requests.append((int(t), s, d, rng.randint(1, max_group)))
        t += rng.expovariate(rate)

    if time_model is None:
        if T_floor is None and T_stop is None:
            time_model = default_time_model()
        else:
            time_model = TimeModel(1 if T_floor is None else T_floor, 2 if T_stop is None else T_stop)
    return Scenario(
        name=name or f"{pattern}-f{num_floors}-e{num_elevators}-s{seed}",
        num_floors=num_floors,
        num_elevators=num_elevators,
        requests=requests,
        start_floors=[lobby] * num_elevators,
        time_model=time_model,
        seed=seed,
        capacity=capacity,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m elevsim.generate", description="Generate a random scenario.")
    ap.add_argument("--floors", type=int, default=100)
    ap.add_argument("--elevators", type=int, default=2)
    ap.add_argument("--duration", type=int, default=3600, help="ticks during which requests arrive")
    ap.add_argument("--rate", type=float, default=0.02, help="requests per tick")
    ap.add_argument("--pattern", choices=PATTERNS, default="uniform")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--lobby", type=int, default=1)
    ap.add_argument("--max-group", type=int, default=1, help="n_i is uniform in [1, max-group]")
    ap.add_argument("--simple", action="store_true",
                    help="simple time model (--t-floor / --t-stop) instead of config/elevator.json")
    ap.add_argument("--t-floor", type=int, default=1, help="with --simple: ticks per floor")
    ap.add_argument("--t-stop", type=int, default=2, help="with --simple: ticks the doors stay open")
    ap.add_argument("--capacity", type=int, default=None, help="people per car (default: unlimited)")
    ap.add_argument("--tick-seconds", type=float, default=None,
                    help="seconds per tick (default: the config's, or 1 with --simple)")
    ap.add_argument("--name")
    ap.add_argument("-o", "--out", required=True)
    args = ap.parse_args(argv)

    if args.simple:
        tm = TimeModel(args.t_floor, args.t_stop, 1.0 if args.tick_seconds is None else args.tick_seconds)
    else:
        tm = default_time_model()
        if args.tick_seconds is not None:
            tm = replace(tm, tick_seconds=args.tick_seconds)
    sc = generate(args.floors, args.elevators, args.duration, args.rate, args.pattern, args.seed,
                  args.lobby, args.max_group, name=args.name, capacity=args.capacity, time_model=tm)
    sc.save(args.out)
    print(f"{args.out}: {len(sc.requests)} requests, {sum(r.n for r in sc.requests)} passengers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
