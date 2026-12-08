"""Tests for the realistic time model (docs/physics.md, spec 4.1)."""

import importlib
import inspect
import random
from pathlib import Path

try:
    import pytest
except ImportError:  # these tests use pytest; plain unittest discovery skips them
    import unittest
    raise unittest.SkipTest("Testing/test_realistic.py needs pytest (python -m pytest Testing/test_realistic.py)")

from elevsim import Algorithm, RealisticTimeModel, Scenario, Stop, TimeModel, run
from elevsim.generate import generate
from elevsim.physics import CarState, advance, apply_move_to, can_stop_at, next_stoppable_floor, route_times

from test_sim import RouteProbe, served_events

REAL = {"kind": "realistic", "floor_height": 4.0, "v_max": 1.5, "accel": 1.0,
        "door_open": 1.8, "dwell": 3.0, "door_close": 2.9, "tick_seconds": 0.5}


def scenario(max_time=200, floors=10, **tm):
    return {"name": "real", "num_floors": floors, "num_elevators": 1, "max_time": max_time,
            "time_model": dict(REAL, **tm), "requests": [[100_000, 9, 10]]}


# --------------------------------------------------------------------------- hand calculations


def test_travel_and_door_times_by_hand():
    tm = RealisticTimeModel(**{k: v for k, v in REAL.items() if k != "kind"})
    # 1 -> 2 (4 m): accelerate 1.5 s (1.125 m), cruise 1.75 m at 1.5 m/s (1.1667 s), brake 1.5 s = 4.1667 s
    assert tm.travel_ticks(1, 2) == 9            # ceil(4.1667 / 0.5)
    # 1 -> 6 (20 m): 1.5 + 17.75 / 1.5 + 1.5 = 14.8333 s
    assert tm.travel_ticks(1, 6) == 30
    assert tm.travel_ticks(6, 1) == 30
    # short storey (1 m): never reaches v_max; peak 1 m/s, 1 s up + 1 s down
    assert RealisticTimeModel(floor_height=1.0, tick_seconds=0.5).travel_ticks(1, 2) == 4
    # doors: 1.8 + 3.0 + 2.9 = 7.7 s -> 16 ticks of 0.5 s
    assert tm.T_stop == 16
    # per-storey heights
    tm2 = RealisticTimeModel(floor_height=[5.0, 3.0, 3.0], tick_seconds=1.0)
    assert tm2.units(1) == 0 and tm2.units(2) == 5 and tm2.units(4) == 11
    assert tm2.floors(6.5) == pytest.approx(2.5)
    assert tm2.floors(11.0) == 4
    # 1 -> 2 (5 m): 1.5 + (5 - 2.25) / 1.5 + 1.5 = 4.8333 s -> 5 ticks
    assert tm2.travel_ticks(1, 2) == 5


def test_separate_deceleration():
    tm = RealisticTimeModel(floor_height=4.0, v_max=10.0, accel=1.0, decel=0.5, tick_seconds=0.1)
    # vp^2 = 2 a d D / (a + d) = 2 * 0.5 * 4 / 1.5 -> vp = 1.633; t = vp / a + vp / d = 4.899 s
    assert tm.travel_ticks(1, 2) == 49


def test_positions_follow_the_profile():
    frames = run(lambda: Script({0: lambda e, seen: e.plan.add(6, open=False)}), scenario(60)).frames
    pos = {f["t"]: f["cars"][0]["pos"] for f in frames}
    speed = {f["t"]: f["cars"][0]["speed"] for f in frames}
    assert pos[3] == pytest.approx(1 + 1.125 / 4, abs=1e-4)    # end of acceleration
    assert speed[3] == pytest.approx(1.5)
    assert pos[4] == pytest.approx(1 + 1.875 / 4, abs=1e-4)    # cruising
    assert pos[29] < 6 and pos[30] == 6 and speed[30] == 0
    assert frames[30]["cars"][0]["motion"] is None


# --------------------------------------------------------------------------- braking


class Script(Algorithm):
    def __init__(self, script):
        self.script = script
        self.seen = {}

    def on_tick(self, ctx):
        if ctx.time in self.script:
            self.script[ctx.time](ctx.elevators[0], self.seen)


def test_braking_distance_limits_stoppable_floors():
    def at0(e, seen): e.plan.add(10, open=False)

    def at6(e, seen):
        # 3.375 m up at 1.5 m/s: needs 1.125 m to brake, floor 2 is 0.625 m away
        seen["state"] = (e.floor, e.can_stop_at(2), e.can_stop_at(3), e.can_stop_at(10), e.next_stoppable_floor())
        seen["eta2"] = e.eta(2)
        e.plan = [Stop(2, open=False)]

    alg = Script({0: at0, 6: at6})
    result = run(lambda: alg, scenario(40))
    assert alg.seen["state"] == (None, False, True, True, 3)
    # brake for floor 3 (4.625 m: 2.333 s cruise + 1.5 s braking = 8 ticks), then 3 -> 2 (9 ticks)
    assert alg.seen["eta2"] == 6 + 8 + 9
    cars = {f["t"]: f["cars"][0] for f in result.frames}
    assert cars[14]["pos"] == 3 and cars[14]["motion"] is None      # turnaround halt
    assert cars[23]["pos"] == 2 and cars[22]["motion"] == "down"


def test_retargeting_a_moving_car_matches_route_times():
    tm = RealisticTimeModel(floor_height=4.0, tick_seconds=0.5)
    for ticks in range(1, 12):                 # accelerating, cruising, braking for floor 4
        car = CarState(pos=0.0, target=4)
        for _ in range(ticks):
            advance(car, tm)
        if car.motion == 0:
            continue
        for f in range(1, 8):
            c = car.copy()
            predicted = route_times(c, [Stop(f, open=False)], 0, tm)[0].arrive
            first_halt = f if can_stop_at(c, f, tm) else next_stoppable_floor(c, tm)
            c.target, t, halts = f, 0, []
            while c.target is not None or c.motion != 0:
                advance(c, tm)
                t += 1
                if c.motion == 0:
                    halts.append(tm.floors(c.pos))
                    apply_move_to(c, f, tm)
            assert t == predicted
            assert halts[0] == pytest.approx(first_halt) and halts[-1] == pytest.approx(f)


def test_empty_plan_brakes_at_next_stoppable_floor():
    def at0(e, seen): e.plan.add(10, open=False)
    def at6(e, seen): e.plan.clear()

    result = run(lambda: Script({0: at0, 6: at6}), scenario(40))
    last = result.frames[-1]["cars"][0]
    assert last["pos"] == 3 and last["state"] == "idle"


# --------------------------------------------------------------------------- route_times == simulation


def random_model(rng, n):
    fh = rng.choice([4.0, round(rng.uniform(2.5, 6.0), 3), [round(rng.uniform(2.5, 6.0), 3) for _ in range(n - 1)]])
    return RealisticTimeModel(
        floor_height=fh, v_max=rng.choice([1.0, 1.5, 1.75, 2.5, 4.0]), accel=rng.choice([0.6, 0.8, 1.0, 1.2]),
        decel=rng.choice([None, 0.7, 1.0, 1.3]), door_open=rng.uniform(0, 3), dwell=rng.uniform(0, 5),
        door_close=rng.uniform(0, 4), tick_seconds=rng.choice([0.1, 0.25, 0.5, 1.0]))


@pytest.mark.parametrize("seed", range(300))
def test_route_times_match_simulation(seed):
    rng = random.Random(seed)
    n = 12
    sc = Scenario(name="probe", num_floors=n, num_elevators=1, start_floors=[rng.randint(1, n)],
                  requests=[(100_000, 1, 2, 1)], max_time=4000, time_model=random_model(rng, n))
    probe = RouteProbe(seed, n)
    probe.start = rng.randint(0, 80)          # warm up longer: cars are often accelerating or braking
    result = run(lambda: probe, sc)
    assert result.end_reason == "max_time"

    served = [t for t, _ in served_events(result) if t >= probe.start]
    assert served == [st.arrive for st in probe.predicted]
    last = probe.predicted[-1]
    idle_at = min(f["t"] for f in result.frames if f["t"] >= served[-1] and f["cars"][0]["state"] == "idle")
    assert idle_at == last.depart


def test_travel_time_matches_eta_from_halt():
    seen = {}

    class Check(Algorithm):
        def on_tick(self, ctx):
            if ctx.time == 0:
                e = ctx.elevators[0]
                seen["pairs"] = [(ctx.travel_time(1, f), e.eta(f) - ctx.time) for f in range(2, 11)]
                seen["stop"] = ctx.stop_duration()

    run(Check, scenario(5), record=False)
    assert all(a == b for a, b in seen["pairs"])
    assert seen["stop"] == 16


# --------------------------------------------------------------------------- algorithms


def load_algorithms():
    found = {}
    for path in sorted((Path(__file__).resolve().parent.parent / "Algorithms").glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = importlib.import_module(f"Algorithms.{path.stem}")
        for name, obj in inspect.getmembers(module, inspect.isclass):
            if issubclass(obj, Algorithm) and obj is not Algorithm and obj.__module__ == module.__name__:
                found[name] = obj
    return found


ALGORITHMS = load_algorithms()
REAL_TM = RealisticTimeModel()
REAL_SCENARIOS = [
    ("uniform", generate(10, 2, 1200, 0.02, seed=1, max_group=3, time_model=REAL_TM)),
    ("up_peak capacity 4", generate(10, 2, 1200, 0.03, pattern="up_peak", seed=2, max_group=2, capacity=4,
                                    time_model=REAL_TM)),
    ("lunch, 3 cars, per-storey heights", generate(8, 3, 1200, 0.03, pattern="lunch", seed=3, max_group=3,
                                                   time_model=RealisticTimeModel(
                                                       floor_height=[5.0, 4.0, 4.0, 4.0, 3.5, 3.5, 3.5],
                                                       tick_seconds=0.25))),
]


def test_algorithms_found():
    for name in ("Fifo", "FreeRouteInsertion", "LookEarlyReversal"):
        assert name in ALGORITHMS


@pytest.mark.parametrize("alg_name", sorted(ALGORITHMS))
@pytest.mark.parametrize("sc_index", range(len(REAL_SCENARIOS)))
def test_algorithms_deliver_everyone(alg_name, sc_index):
    _, sc = REAL_SCENARIOS[sc_index]
    r = run(ALGORITHMS[alg_name], sc, record=False)
    assert r.error is None
    assert r.end_reason == "done"
    assert r.metrics()["undelivered"] == 0


# --------------------------------------------------------------------------- scenario format


def test_scenario_round_trip_and_defaults():
    sc = Scenario.from_dict(scenario())
    assert isinstance(sc.time_model, RealisticTimeModel)
    assert Scenario.from_dict(sc.to_dict()).time_model == sc.time_model
    assert sc.to_dict()["time_model"]["kind"] == "realistic"
    plain = Scenario.from_dict({"num_floors": 5, "num_elevators": 1, "requests": []})
    assert plain.time_model == TimeModel() and plain.time_model.tick_seconds == 1.0
    assert plain.to_dict()["time_model"] == {"T_floor": 1, "T_stop": 2, "tick_seconds": 1.0}
    explicit = Scenario.from_dict({"num_floors": 5, "num_elevators": 1, "requests": [],
                                   "time_model": {"kind": "simple", "T_floor": 2, "tick_seconds": 0.5}})
    assert explicit.time_model == TimeModel(T_floor=2, tick_seconds=0.5)
    assert Scenario.from_dict(scenario(floor_height=[4.0] * 9)).time_model.units(10) == 36


@pytest.mark.parametrize("tm, match", [
    ({"kind": "fast"}, "unknown time_model kind"),
    ({"kind": "realistic", "T_floor": 1}, "unknown time_model keys"),
    ({"T_floor": 1, "v_max": 2}, "unknown time_model keys"),
    ({"tick_seconds": 0}, "tick_seconds"),
    (dict(REAL, floor_height=[4.0, 4.0]), "num_floors - 1"),
    (dict(REAL, floor_height=0), "floor_height"),
    (dict(REAL, v_max=-1), "v_max"),
    (dict(REAL, accel=True), "accel"),
    (dict(REAL, dwell=-0.5), "dwell"),
    (dict(REAL, decel=0), "decel"),
])
def test_bad_time_models(tm, match):
    data = scenario()
    data["time_model"] = tm
    with pytest.raises(ValueError, match=match):
        Scenario.from_dict(data)
