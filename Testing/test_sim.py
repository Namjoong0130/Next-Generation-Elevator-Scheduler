import random

try:
    import pytest
except ImportError:  # these tests use pytest; plain unittest discovery skips them
    import unittest
    raise unittest.SkipTest("Testing/test_sim.py needs pytest (python -m pytest Testing/test_sim.py)")

from Algorithms.fifo import Fifo
from elevsim import DOWN, UP, Algorithm, RunResult, Stop, run
from elevsim.generate import generate
from elevsim.scenario import Scenario


def example(**overrides):
    data = {
        "name": "example", "num_floors": 10, "num_elevators": 2, "start_floors": [1, 1],
        "time_model": {"T_floor": 1, "T_stop": 2}, "max_time": 1000,
        "requests": [[0, 5, 1, 1], [1, 3, 8, 1], [2, 5, 9, 1], [3, 6, 2, 1]],
    }
    data.update(overrides)
    return data


# --------------------------------------------------------------------------- FIFO


def test_fifo_matches_worked_example():
    """Timeline of docs/fifo.md section 8."""
    result = run(Fifo, example())
    assert result.end_reason == "done"
    got = [(p["board"], p["alight"], p["car"]) for p in result.passengers]
    assert got == [(4, 10, 0), (3, 10, 1), (15, 21, 1), (17, 23, 0)]
    m = result.metrics()
    assert m["wait_mean"] == pytest.approx((4 + 2 + 13 + 14) / 4)
    assert m["undelivered"] == 0
    assert result.stop_sequences() == [
        [[4, 5, DOWN], [10, 1, None], [17, 6, DOWN], [23, 2, None]],
        [[3, 3, UP], [10, 8, None], [15, 5, UP], [21, 9, None]],
    ]


@pytest.mark.parametrize("pattern", ["uniform", "up_peak", "down_peak", "lunch"])
def test_fifo_delivers_everyone(pattern):
    sc = generate(30, 2, duration=600, rate=0.03, pattern=pattern, seed=3, max_group=3)
    result = run(Fifo, sc, record=False)
    assert result.end_reason == "done"
    assert result.metrics()["undelivered"] == 0
    for p in result.passengers:
        assert p["t"] <= p["board"] < p["alight"]


# --------------------------------------------------------------------------- route timing


def served_events(result):
    return [(e["time"], Stop(e["floor"], e["dir"], e["open"]))
            for f in result.frames for e in f["events"] if e["type"] == "stop_served"]


class RouteProbe(Algorithm):
    """Random plans during a warm-up (so the car is in a random state), then one final random plan."""

    def __init__(self, seed, num_floors):
        self.rng = random.Random(seed)
        self.n = num_floors
        self.start = self.rng.randint(0, 12)
        self.predicted = None

    def random_dir(self, floor):
        options = [None] + ([UP] if floor < self.n else []) + ([DOWN] if floor > 1 else [])
        return self.rng.choice(options)

    def random_stops(self, floor, count):
        stops = []
        for _ in range(count):
            if self.rng.random() > 0.3:
                floor = self.rng.randint(1, self.n)
            is_open = self.rng.random() < 0.8
            stops.append(Stop(floor, self.random_dir(floor) if is_open else None, is_open))
        return stops

    def on_tick(self, ctx):
        e = ctx.elevators[0]
        if self.predicted is not None:
            return
        if ctx.time < self.start:
            if self.rng.random() < 0.4:                    # replace the plan (sometimes with nothing)
                e.plan = self.random_stops(e.floor or e.next_stoppable_floor(), self.rng.randint(0, 2))
            return
        e.plan = self.random_stops(e.floor or e.next_stoppable_floor(), self.rng.randint(1, 6))
        self.predicted = e.route_times()


@pytest.mark.parametrize("seed", range(300))
def test_route_times_match_simulation(seed):
    rng = random.Random(seed)
    n = 12
    sc = Scenario(name="probe", num_floors=n, num_elevators=1, start_floors=[rng.randint(1, n)],
                  requests=[(10_000, 1, 2, 1)], max_time=600)
    sc.time_model = type(sc.time_model)(T_floor=rng.randint(1, 3), T_stop=rng.randint(1, 3))
    probe = RouteProbe(seed, n)
    result = run(lambda: probe, sc)
    assert result.end_reason == "max_time"

    served = [t for t, _ in served_events(result) if t >= probe.start]
    assert served == [st.arrive for st in probe.predicted]

    # departure of the last stop: the first tick the car is idle (doors closed, nothing to do)
    last = probe.predicted[-1]
    idle_at = min(f["t"] for f in result.frames if f["t"] >= served[-1] and f["cars"][0]["state"] == "idle")
    assert idle_at == last.depart


def test_eta_turnaround_and_doors():
    seen = {}

    class Check(Algorithm):
        def on_tick(self, ctx):
            e = ctx.elevators[0]
            if ctx.time == 0:
                e.plan.add(8, open=False)
            if ctx.time == 3:                         # at floor 4, moving up
                seen["passing"] = (e.floor, e.can_stop_at(4), e.can_stop_at(5), e.next_stoppable_floor())
                seen["eta3"] = e.eta(3)               # turnaround via 5: 1 + 2
                seen["eta8"] = e.eta(8)

    sc = Scenario(name="t", num_floors=10, num_elevators=1, requests=[(1000, 1, 2, 1)], max_time=20)
    run(Check, sc, record=False)
    assert seen["passing"] == (4, False, True, 5)
    assert seen["eta3"] == 3 + 1 + 2
    assert seen["eta8"] == 3 + 4


# --------------------------------------------------------------------------- simulator rules


class Script(Algorithm):
    """Applies scripted plan edits per tick and records what it sees."""

    def __init__(self, script):
        self.script = script
        self.states, self.stops = [], []

    def on_stop(self, ctx, elev, stop):
        self.stops.append((ctx.time, stop))

    def on_tick(self, ctx):
        e = ctx.elevators[0]
        self.states.append((ctx.time, e.position, e.state, e.target))
        if ctx.time in self.script:
            self.script[ctx.time](e)


def one_car(max_time=20):
    return {"name": "one", "num_floors": 10, "num_elevators": 1, "max_time": max_time,
            "requests": [[1000, 9, 10]]}   # far-future request keeps the run going


def test_plan_drives_car_and_edits_while_open_have_no_delay():
    def at0(e): e.plan.add(1)                         # open here (no lamp) right away
    def at1(e): e.plan.add(5)                         # added while the doors are open
    alg = Script({0: at0, 1: at1})
    result = run(alg, one_car(10))
    # doors open 0-1, close at 2, leave 2->3, reach 5 at 6 and open there
    assert [(t, st.floor) for t, st in served_events(result)] == [(0, 1), (6, 5)]
    assert [(t, st.floor) for t, st in alg.stops] == [(1, 1), (7, 5)]   # callbacks: next tick
    # t=2: doors just closed, still at floor 1 with no target, but a stop is left: "moving", not "idle"
    assert alg.states[2] == (2, 1.0, "moving", None) and alg.states[3][1] == 2.0


def test_empty_plan_stops_at_next_stoppable_floor():
    def at0(e): e.plan.add(8, open=False)
    def at3(e): e.plan.clear()                        # at floor 4, moving up
    alg = Script({0: at0, 3: at3})
    run(alg, one_car(10))
    assert alg.states[4] == (4, 5.0, "idle", None)    # halts at 5, the next stoppable floor
    assert alg.states[8][1] == 5.0


@pytest.mark.parametrize("bad", [
    lambda e: e.plan.add(10, UP),                  # UP on the top floor
    lambda e: e.plan.add(1, DOWN),                 # DOWN on floor 1
    lambda e: e.plan.add(11),                      # out of range
    lambda e: e.plan.append(Stop(3, "sideways")),
    lambda e: e.plan.insert(0, (4, None, "yes")),
    lambda e: setattr(e, "plan", [5, 0]),
    lambda e: e.plan.__setitem__(slice(0, 0), [12]),
    lambda e: e.plan.extend(["x"]),
])
def test_invalid_stop_raises_where_it_is_added(bad):
    result = run(Script({1: bad}), one_car(10))
    assert result.end_reason == "algorithm_error"
    assert result.final_time == 1
    # raised at the line in the algorithm that added it, not later inside the simulator
    assert "in <lambda>" in result.error and "self.plans =" not in result.error
    assert "ValueError" in result.error or "TypeError" in result.error


def test_simulator_rechecks_plans():
    result = run(Script({1: lambda e: list.append(e.plan, 42)}), one_car(10))   # bypasses Plan's check
    assert result.end_reason == "algorithm_error" and "floor must be" in result.error


def test_plan_accepts_tuples_and_floor_numbers():
    seen = []

    def at0(e):
        e.plan = [5, (7, DOWN), (9, None, False)]
        e.plan += [Stop(2, UP)]
        e.plan[0] = (4, UP, True)
        seen.extend(e.plan)
    run(Script({0: at0}), one_car(5))
    assert seen == [Stop(4, UP), Stop(7, DOWN), Stop(9, None, False), Stop(2, UP)]


def test_second_arrival_is_invisible_and_boards_with_open_doors():
    hall_events = []

    class Watch(Algorithm):
        def on_hall_call(self, ctx, floor, dir):
            hall_events.append((ctx.time, floor, dir))

        def on_car_call(self, ctx, elev, floor):
            elev.plan.add(floor)

        def on_tick(self, ctx):
            if ctx.time == 5:
                ctx.elevators[0].plan.add(3, UP)

    # Two people at floor 3 going up (t=0 and t=2); a third arrives while the doors are open (t=8).
    sc = Scenario(name="t", num_floors=10, num_elevators=1,
                  requests=[(0, 3, 6, 1), (2, 3, 6, 1), (8, 3, 6, 1)], max_time=100)
    result = run(Watch, sc)
    assert hall_events == [(0, 3, UP)]                 # one button press only
    assert [p["board"] for p in result.passengers] == [7, 7, 8]
    assert result.end_reason == "done"


def test_algorithm_error_is_reported():
    class Crash(Algorithm):
        def on_tick(self, ctx):
            if ctx.time == 3:
                raise RuntimeError("boom")

    result = run(Crash, example())
    assert result.end_reason == "algorithm_error"
    assert "boom" in result.error


# --------------------------------------------------------------------------- I/O


def test_save_and_load_roundtrip(tmp_path):
    result = run(Fifo, example())
    path = result.save(tmp_path / "r.json")
    loaded = RunResult.load(path)
    assert loaded.passengers == result.passengers
    assert len(loaded.frames) == len(result.frames)
    assert loaded.metrics() == result.metrics()


@pytest.mark.parametrize("bad", [
    {"requests": [[0, 3, 3, 1]]},
    {"requests": [[0, 0, 3, 1]]},
    {"requests": [[-1, 2, 3, 1]]},
    {"start_floors": [1]},
    {"time_model": {"T_floor": 1, "T_stop": 0}},
])
def test_invalid_scenarios(bad):
    with pytest.raises(ValueError):
        Scenario.from_dict(example(**bad))


# --------------------------------------------------------------------------- capacity


def capacity_scenario(**overrides):
    data = {"name": "cap", "num_floors": 10, "num_elevators": 1, "capacity": 2, "max_time": 500,
            "requests": [[0, 1, 5, 5], [1, 1, 6, 1]]}
    data.update(overrides)
    return data


def test_capacity_first_come_first_served_and_repress():
    result = run(Fifo, capacity_scenario())
    assert result.end_reason == "done"
    got = [(p["board"], p["left_behind"]) for p in result.passengers]
    # 2 board at t=0. The t=1 arrival meets the full open car and waits without pressing (left behind
    # once), then is left behind again at t=12
    assert got == [(0, 0), (0, 0), (12, 1), (12, 1), (24, 2), (24, 2)]
    hall_on = [e["time"] for f in result.frames for e in f["events"]
               if e["type"] == "hall_call_on" and e["floor"] == 1]
    # pressed again only once the full car has started to leave: opened at 0 and 12, doors closed at
    # 2 and 14 (car still at floor 1), moving away at 3 and 15
    assert hall_on == [0, 3, 15]
    assert result.metrics()["left_behind"] == 6
    assert max(c["riders"] for f in result.frames for c in f["cars"]) == 2


def test_unlimited_capacity_by_default():
    result = run(Fifo, capacity_scenario(capacity=None))
    assert [p["board"] for p in result.passengers] == [0] * 5 + [1]   # doors still open at t=1
    assert result.metrics()["left_behind"] == 0


class LoadProbe(Algorithm):
    def __init__(self):
        self.seen = []

    def on_init(self, ctx):
        ctx.elevators[0].plan.add(1, UP).add(5)

    def on_tick(self, ctx):
        e = ctx.elevators[0]
        self.seen.append((ctx.time, e.load, e.is_full, ctx.capacity))


def test_load_and_full_are_visible():
    probe = LoadProbe()
    run(probe, capacity_scenario(requests=[[0, 1, 5, 3]]))
    assert probe.seen[0] == (0, 0, False, 2)      # decides before boarding
    assert probe.seen[1] == (1, 2, True, 2)
    unlimited = LoadProbe()
    run(unlimited, capacity_scenario(capacity=None, requests=[[0, 1, 5, 3]]))
    assert unlimited.seen[1] == (1, 3, False, None)


@pytest.mark.parametrize("pattern", ["uniform", "up_peak", "down_peak", "lunch"])
def test_fifo_delivers_everyone_with_capacity(pattern):
    sc = generate(30, 2, duration=600, rate=0.05, pattern=pattern, seed=4, max_group=6, capacity=4)
    result = run(Fifo, sc, record=False)
    assert result.end_reason == "done"
    assert result.metrics()["undelivered"] == 0


def test_capacity_roundtrip_and_validation():
    sc = Scenario.from_dict(capacity_scenario())
    assert Scenario.from_dict(sc.to_dict()).capacity == 2
    with pytest.raises(ValueError):
        Scenario.from_dict(capacity_scenario(capacity=0))


class OpenOnce(Algorithm):
    """Opens UP at floor 1 once and then stays there."""

    def on_init(self, ctx):
        ctx.elevators[0].plan.add(1, UP)


def test_full_car_left_idle_at_floor_triggers_repress():
    result = run(OpenOnce, capacity_scenario(requests=[[0, 1, 5, 3]], max_time=10))
    hall_on = [e["time"] for f in result.frames for e in f["events"] if e["type"] == "hall_call_on"]
    assert hall_on == [0, 2]          # doors close at 2 and the car stays idle at floor 1
    assert [p["left_behind"] for p in result.passengers] == [0, 0, 1]


def test_everyone_arriving_at_a_full_open_car_counts_as_left_behind():
    sc = capacity_scenario(capacity=1, max_time=20,
                           requests=[[0, 1, 5, 1], [0, 1, 5, 1], [1, 1, 5, 1], [1, 1, 6, 1]])
    result = run(OpenOnce, sc)
    assert [p["left_behind"] for p in result.passengers] == [0, 1, 1, 1]
    hall_on = [e["time"] for f in result.frames for e in f["events"] if e["type"] == "hall_call_on"]
    assert hall_on == [0, 2]                       # one press when the full car stays idle, not one per person


def test_state_reflects_the_plan():
    seen = []

    class Watch(Algorithm):
        def on_tick(self, ctx):
            e = ctx.elevators[0]
            before = (e.state, e.is_idle)
            if ctx.time == 1:
                e.plan.add(3)
            seen.append((ctx.time, before, (e.state, e.is_idle)))

    run(Watch, one_car(8))
    assert seen[0] == (0, ("idle", True), ("idle", True))
    assert seen[1] == (1, ("idle", True), ("moving", False))     # adding a stop makes it busy at once
    assert seen[3][1] == ("moving", False)                         # arrived at 3 (t=3), about to open
    assert seen[4][1][0] == "open"
    assert seen[6][1] == ("idle", True)                            # doors closed at 6, nothing left


class Hoarder(Algorithm):
    """Keeps tick 0's plan and edits it later (a bug the simulator must report)."""

    def __init__(self, edit):
        self.edit = edit

    def on_tick(self, ctx):
        if ctx.time == 0:
            self.old_elev, self.old_plan = ctx.elevators[0], ctx.elevators[0].plan
            self.old_plan.add(3)                   # same tick: fine
        elif ctx.time == 1:
            self.edit(self)


@pytest.mark.parametrize("edit", [
    lambda a: a.old_plan.add(5),
    lambda a: a.old_plan.append(5),
    lambda a: a.old_plan.insert(0, 5),
    lambda a: a.old_plan.extend([5]),
    lambda a: a.old_plan.__iadd__([5]),
    lambda a: a.old_plan.__setitem__(0, 5),
    lambda a: a.old_plan.__delitem__(0),
    lambda a: a.old_plan.pop(),
    lambda a: a.old_plan.remove(Stop(3)),
    lambda a: a.old_plan.clear(),
    lambda a: a.old_plan.sort(),
    lambda a: a.old_plan.reverse(),
    lambda a: a.old_plan.discard(3),
    lambda a: setattr(a.old_elev, "plan", [5]),
])
def test_editing_a_plan_from_an_earlier_tick_raises(edit):
    result = run(Hoarder(edit), one_car(5))
    assert result.end_reason == "algorithm_error" and result.final_time == 1
    assert "RuntimeError: this plan (tick 0) is no longer used" in result.error


def test_reading_an_old_plan_is_allowed():
    class Reader(Algorithm):
        def on_tick(self, ctx):
            if ctx.time == 0:
                self.old = ctx.elevators[0].plan
                self.old.add(3)
            elif ctx.time == 1:
                import copy
                assert copy.copy(self.old) == copy.deepcopy(self.old) == self.old.copy() == self.old[:]
                self.seen = (list(self.old), len(self.old), Stop(3) in self.old)

    r = Reader()
    assert run(r, one_car(3)).end_reason == "max_time"
    assert r.seen == ([Stop(3)], 1, True)


# --------------------------------------------------------------------------- hall cameras (waiting counts)


class CountProbe(Algorithm):
    """Sends the car to floor 5 UP at t=2 and records what the cameras report."""

    def __init__(self):
        self.events, self.seen = [], {}

    def on_waiting_changed(self, ctx, floor, dir, count):
        self.events.append((ctx.time, floor, dir, count))

    def on_tick(self, ctx):
        if ctx.time == 2:
            ctx.elevators[0].plan.add(5, UP)
        self.seen[ctx.time] = (ctx.camera, ctx.waiting(5, UP), [tuple(h) for h in ctx.hall_calls],
                               ctx.waiting_counts)


def camera_scenario():
    # 1 person at t=0 and a group of 2 at t=1, all at floor 5 going up; the car takes 2
    return {"name": "camera", "num_floors": 10, "num_elevators": 1, "time_model": {"T_floor": 1, "T_stop": 2},
            "capacity": 2, "max_time": 12, "requests": [[0, 5, 9, 1], [1, 5, 9, 2]]}


def test_camera_reports_people_waiting():
    probe = CountProbe()
    result = run(probe, camera_scenario())
    assert result.camera and result.metrics()["camera"] is True
    assert probe.seen[0] == (True, 1, [(5, UP, 0, 1)], {(5, UP): 1})
    assert probe.seen[1] == (True, 3, [(5, UP, 0, 3)], {(5, UP): 3})     # a group of 2 joined the lit button
    # the car opens at t=6 and takes 2: the one left behind is still counted while the button is off
    assert probe.seen[7] == (True, 1, [], {(5, UP): 1})
    assert probe.seen[9][2] == [(5, UP, 8, 1)]                           # pressed again once the car left
    # one event per change: the group of 2 is reported once, as 3
    assert probe.events == [(0, 5, UP, 1), (1, 5, UP, 3), (7, 5, UP, 1)]


def test_without_camera_counts_are_hidden():
    probe = CountProbe()
    result = run(probe, camera_scenario(), camera=False)
    assert not result.camera and result.metrics()["camera"] is False
    assert probe.seen[1] == (False, None, [(5, UP, 0, None)], None)
    assert probe.events == []
    # the people still move exactly the same way
    assert result.passengers == run(CountProbe(), camera_scenario()).passengers


def test_count_drops_to_zero_when_everyone_boards():
    probe = CountProbe()
    run(probe, dict(camera_scenario(), capacity=None))
    assert probe.events[-1] == (7, 5, UP, 0)
    assert probe.seen[7][1] == 0 and probe.seen[7][3] == {}


def test_camera_flag_is_saved(tmp_path):
    for camera in (True, False):
        path = run(Fifo, example(), camera=camera).save(tmp_path / f"r{camera}.json")
        assert RunResult.load(path).camera is camera


# ---------------------------------------------------------------- review fixes

class Replacer(Algorithm):
    """Replaces the plan, then edits the old one in the same tick."""

    def on_tick(self, ctx):
        e = ctx.elevators[0]
        old = e.plan
        e.plan = [Stop(2)]
        old.append(3)


def test_editing_a_replaced_plan_raises():
    result = run(Replacer, one_car())
    assert result.end_reason == "algorithm_error" and "is no longer used" in result.error


class Appender(Algorithm):
    def on_tick(self, ctx):
        e = ctx.elevators[0]
        if ctx.time == 0:
            e.plan += [Stop(3)]                   # get, extend in place, set back the same object
            e.plan += [Stop(5)]


def test_plan_augmented_assignment_still_works():
    result = run(Appender, one_car())
    assert [s[1] for s in result.stop_log[0][:2]] == [3, 5]


class Crasher(Algorithm):
    def on_hall_call(self, ctx, floor, dir):
        raise ValueError("boom")


def test_the_tick_with_the_error_is_recorded():
    result = run(Crasher, example())
    assert result.end_reason == "algorithm_error"
    assert any(e["type"] == "hall_call_on" for f in result.frames for e in f["events"])


class NanDebug(Algorithm):
    def on_tick(self, ctx):
        ctx.debug({"x": float("nan"), "y": [float("inf"), 1.5]})


def test_debug_nan_is_saved_as_null(tmp_path):
    import json
    path = run(NanDebug, one_car(3)).save(tmp_path / "r.json")
    data = json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda c: pytest.fail(f"{c} in file"))
    assert data["frames"][0]["debug"] == {"x": None, "y": [None, 1.5]}


def test_scenario_rejects_unknown_keys_and_zero_max_time():
    with pytest.raises(ValueError, match="unknown keys"):
        run(Fifo, dict(one_car(), capcity=2))
    with pytest.raises(ValueError, match="unknown time_model keys"):
        run(Fifo, dict(one_car(), time_model={"T_flor": 1}))
    with pytest.raises(ValueError, match="max_time"):
        run(Fifo, dict(one_car(), max_time=0))
    sc = dict(one_car())
    del sc["max_time"]
    assert run(Fifo, sc).scenario["max_time"] == 10000 + max(r[0] for r in sc["requests"])


def test_load_rejects_newer_result_versions(tmp_path):
    import json
    path = run(Fifo, example()).save(tmp_path / "r.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = 99
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="version 99"):
        RunResult.load(path)


def test_add_people_appear_like_requests():
    from elevsim.simulator import Simulator
    sc = example()
    base = run(Fifo, sc)
    sim = Simulator(sc, Fifo())
    sim.add_people(3, 7, 2)                       # at t=0, before the first step
    while not sim.done:
        sim.step()
    added = [p for p in sim.result().passengers if (p["t"], p["s"], p["d"]) == (0, 3, 7)]
    assert len(added) == 2 and all(p["alight"] is not None for p in added)
    assert len(sim.result().passengers) == len(base.passengers) + 2
    with pytest.raises(ValueError):
        sim.add_people(3, 3)


def test_open_ended_run_keeps_going_until_stopped():
    from elevsim.simulator import Simulator
    sim = Simulator(dict(one_car(50), requests=[]), Fifo())
    sim.open_ended = True
    for _ in range(5):
        sim.step()
    sim.add_people(2, 6)
    for _ in range(20):
        sim.step()
    assert not sim.done and sim.result().passengers[0]["alight"] is not None
