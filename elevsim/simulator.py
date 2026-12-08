"""Simulation engine (spec section 4).

The simulator owns time, cars, doors, buttons and passengers. It calls the
algorithm once per tick through a freshly built :class:`Context`, takes the
plans the algorithm edited, and drives every car through its plan.
"""

from __future__ import annotations

import random
import traceback
from typing import Dict, List, Optional, Tuple

from . import physics
from .algorithm import Algorithm, Context, HallCall, check_stop
from .physics import DOWN, UP, CarState, Stop, take_group
from .scenario import Scenario, load_scenario


class Passenger:
    __slots__ = ("id", "t", "s", "d", "board", "alight", "car", "left_behind")

    def __init__(self, pid: int, t: int, s: int, d: int):
        self.id, self.t, self.s, self.d = pid, t, s, d
        self.board: Optional[int] = None
        self.alight: Optional[int] = None
        self.car: Optional[int] = None
        self.left_behind = 0   # times a full car opened for this passenger and left without them

    @property
    def dir(self) -> str:
        return UP if self.d > self.s else DOWN

    def to_dict(self) -> dict:
        return {"id": self.id, "t": self.t, "s": self.s, "d": self.d,
                "board": self.board, "alight": self.alight, "car": self.car,
                "left_behind": self.left_behind}


class Simulator:
    def __init__(self, scenario, algorithm: Algorithm, record: bool = True, camera: bool = True):
        self.scenario: Scenario = load_scenario(scenario)
        sc = self.scenario
        self.tm = sc.time_model
        self.algorithm = algorithm
        self.record = record
        # Hall cameras: algorithms see how many people wait at each floor for each direction (spec 5).
        self.camera = camera

        self.time = 0
        self.done = False
        self.end_reason: Optional[str] = None
        self.error: Optional[str] = None

        self.cars = [CarState(pos=self.tm.units(f)) for f in sc.start_floors]
        self.car_calls: List[Dict[int, int]] = [{} for _ in self.cars]       # floor -> time pressed
        self.riders: List[List[Passenger]] = [[] for _ in self.cars]
        self.plans: List[List[Stop]] = [[] for _ in self.cars]
        self.hall_calls: Dict[Tuple[int, str], int] = {}                    # (floor, dir) -> since
        self.waiting: Dict[Tuple[int, str], List[Passenger]] = {}           # arrival order
        self.capacity: Optional[int] = sc.capacity
        # (floor, dir) -> car that left people behind; they press again once its doors close
        self._repress: Dict[Tuple[int, str], int] = {}
        # camera: places whose count changed in this phase, and the last count reported for each
        self._count_changed: Dict[Tuple[int, str], None] = {}
        self._count_reported: Dict[Tuple[int, str], int] = {}

        self.passengers: List[Passenger] = []
        for r in sc.requests:
            for _ in range(r.n):
                self.passengers.append(Passenger(len(self.passengers), r.t, r.s, r.d))
        self._next_passenger = 0
        self._delivered = 0
        #: Live mode: keep running when everyone is delivered (people are added with add_people).
        self.open_ended = False

        self.stats = [{"floors_travelled": 0.0, "stops": 0, "reversals": 0} for _ in self.cars]
        self._last_dir = [0 for _ in self.cars]
        self.stop_log: List[list] = [[] for _ in self.cars]
        self.frames: Optional[list] = [] if record else None

        self._rng = random.Random(sc.seed)
        self._pending: list = []        # events not yet delivered to the algorithm
        self._frame_events: list = []   # events of the frame being built

    # ------------------------------------------------------------------ main loop

    def run(self):
        while not self.done:
            self.step()
        return self.result()

    def step(self) -> None:
        """Advance one tick (spec 4.7)."""
        if self.done:
            return
        t = self.time
        if (not self.open_ended and self._next_passenger == len(self.passengers)
                and self._delivered == len(self.passengers)):
            self._finish("done")
            return
        if t >= self.scenario.max_time:
            self._finish("max_time")
            return

        # 1. arrivals (and passengers left behind by a full car that has started to leave)
        self._release_left_behind(after_decide=False)
        while self._next_passenger < len(self.passengers) and self.passengers[self._next_passenger].t <= t:
            self._appear(self.passengers[self._next_passenger])
            self._next_passenger += 1
        self._report_counts()

        # 2. decide
        ctx = self._build_context()
        try:
            self._decide(ctx)
        except Exception:
            self.error = traceback.format_exc()
            if self.record:                 # keep this tick's events (often the one that triggered the error)
                self.frames.append(self._frame(ctx._debug))
            self._finish("algorithm_error")
            return

        # 3. drive every car along its plan (the plans were taken at the end of decide)
        for i in range(len(self.cars)):
            self._drive(i)
        self._release_left_behind(after_decide=True)   # a full car left idle at their floor
        self._report_counts()

        # 4. record
        if self.record:
            self.frames.append(self._frame(ctx._debug))
        self._frame_events = []

        # 5. step
        for i, car in enumerate(self.cars):
            res = physics.advance(car, self.tm)
            if res.moved:
                self.stats[i]["floors_travelled"] += res.floors
            if res.started:
                if self._last_dir[i] == -car.motion:
                    self.stats[i]["reversals"] += 1
                self._last_dir[i] = car.motion
        self.time = t + 1

    def add_people(self, s: int, d: int, n: int = 1) -> None:
        """Add ``n`` people going from floor ``s`` to ``d`` (live mode).

        They appear at the start of the next ``step()``, exactly like a scenario request
        with ``t`` = the current time: the algorithm sees only the button and the camera count.
        """
        F = self.scenario.num_floors
        for v in (s, d, n):
            if not isinstance(v, int) or isinstance(v, bool):
                raise ValueError("floors and n must be integers")
        if not (1 <= s <= F and 1 <= d <= F) or s == d or n < 1:
            raise ValueError(f"invalid request: {s} -> {d} x {n}")
        if self.done:
            raise RuntimeError("the run has ended")
        new = [Passenger(len(self.passengers) + k, self.time, s, d) for k in range(n)]
        i = self._next_passenger            # keep the list ordered by t
        while i < len(self.passengers) and self.passengers[i].t <= self.time:
            i += 1
        self.passengers[i:i] = new

    def result(self):
        from .result import RunResult
        return RunResult(
            scenario=self.scenario.to_dict(),
            algorithm=_algorithm_name(self.algorithm),
            camera=self.camera,
            end_reason=self.end_reason,
            error=self.error,
            final_time=self.time,
            passengers=[p.to_dict() for p in self.passengers],
            elevator_stats=[dict(s) for s in self.stats],
            stop_log=[list(log) for log in self.stop_log],
            frames=self.frames,
        )

    # ------------------------------------------------------------------ internals

    def _finish(self, reason: str) -> None:
        self.done = True
        self.end_reason = reason

    def _emit(self, time: int, kind: str, **fields) -> None:
        event = {"time": time, "type": kind, **fields}
        self._pending.append(event)
        self._frame_events.append(event)

    def _has_room(self, i: int) -> bool:
        return self.capacity is None or len(self.riders[i]) < self.capacity

    def _appear(self, p: Passenger) -> None:
        key = (p.s, p.dir)
        full_car = None
        for i, car in enumerate(self.cars):
            if car.door_rem > 0 and car.indicator == p.dir and physics.floor_at(car, self.tm) == p.s:
                if self._has_room(i):
                    self._board(i, p)
                    return
                full_car = i
        self.waiting.setdefault(key, []).append(p)
        if full_car is not None:
            p.left_behind += 1          # a full car is open right here: wait for it to leave
            if key not in self.hall_calls:
                self._repress.setdefault(key, full_car)
        elif key not in self.hall_calls and key not in self._repress:
            self._press(key)
        self._waiting_changed(key)

    def _waiting_changed(self, key) -> None:
        if self.camera:
            self._count_changed[key] = None

    def _report_counts(self) -> None:
        """One ``waiting_changed`` event per place whose count differs from the last one reported."""
        for key in self._count_changed:
            count = len(self.waiting.get(key, ()))
            if count != self._count_reported.get(key, 0):
                self._count_reported[key] = count
                self._emit(self.time, "waiting_changed", floor=key[0], dir=key[1], count=count)
        self._count_changed.clear()

    def _press(self, key) -> None:
        self.hall_calls[key] = self.time
        self._emit(self.time, "hall_call_on", floor=key[0], dir=key[1])

    def _release_left_behind(self, after_decide: bool) -> None:
        """People left behind by a full car press the button again once it has left their floor.

        "Left" is defined on the car's physical state, not on tick counts, so it stays correct if the
        physics changes (e.g. acceleration): the car has started moving or is somewhere else, or,
        after the algorithm has decided this tick, it still stands at the floor idle.
        """
        for key, i in list(self._repress.items()):
            if not _has_left(self.cars[i], key[0], self.tm, after_decide, bool(self.plans[i])):
                continue
            del self._repress[key]
            if self.waiting.get(key) and key not in self.hall_calls:
                self._press(key)

    def _board(self, i: int, p: Passenger) -> None:
        p.board, p.car = self.time, i
        self.riders[i].append(p)
        if p.d not in self.car_calls[i]:
            self.car_calls[i][p.d] = self.time
            self._emit(self.time, "car_call_on", elevator=i, floor=p.d)

    def _build_context(self) -> Context:
        counts = {k: len(ps) for k, ps in self.waiting.items() if ps} if self.camera else None
        halls = sorted((HallCall(f, d, since, counts.get((f, d), 0) if counts is not None else None)
                        for (f, d), since in self.hall_calls.items()),
                       key=lambda h: (h.since, h.floor, h.dir))
        return Context(
            time=self.time,
            num_floors=self.scenario.num_floors,
            cars=[c.copy() for c in self.cars],
            car_calls=[list(calls) for calls in self.car_calls],
            loads=[len(r) for r in self.riders],
            capacity=self.capacity,
            hall_calls=halls,
            tm=self.tm,
            rng=self._rng,
            plans=[list(p) for p in self.plans],
            waiting=counts,
        )

    def _decide(self, ctx: Context) -> None:
        events, self._pending = self._pending, []
        alg = self.algorithm
        if self.time == 0:
            alg.on_init(ctx)
        for ev in events:
            kind = ev["type"]
            if kind == "hall_call_on":
                alg.on_hall_call(ctx, ev["floor"], ev["dir"])
            elif kind == "hall_call_off":
                alg.on_hall_call_cleared(ctx, ev["floor"], ev["dir"])
            elif kind == "waiting_changed":
                alg.on_waiting_changed(ctx, ev["floor"], ev["dir"], ev["count"])
            elif kind == "car_call_on":
                alg.on_car_call(ctx, ctx.elevators[ev["elevator"]], ev["floor"])
            elif kind == "car_call_off":
                alg.on_car_call_cleared(ctx, ctx.elevators[ev["elevator"]], ev["floor"])
            elif kind == "stop_served":
                stop = Stop(ev["floor"], ev["dir"], ev["open"])
                alg.on_stop(ctx, ctx.elevators[ev["elevator"]], stop)
        alg.on_tick(ctx)
        # Take the edited plans. Plan already checks every stop when it is added; checking again here
        # catches anything that got past it. A bad plan raises, which ends the run as algorithm_error.
        n = self.scenario.num_floors
        self.plans = [[check_stop(st, n) for st in e.plan] for e in ctx.elevators]
        ctx._expire()                   # editing these Plan objects in a later tick now raises

    def _drive(self, i: int) -> None:
        """Move car ``i`` along its plan for this tick (spec 4.3)."""
        car, plan, tm = self.cars[i], self.plans[i], self.tm
        while plan:
            first = plan[0]
            if physics.is_halted(car) and physics.floor_at(car, tm) == first.floor:
                end, needs_open, d = take_group(plan, 0, first.floor, car.door_rem > 0, car.indicator)
                if end == 0:            # lamp conflicts with the doors open now: reopen with the new lamp
                    end, needs_open, d = take_group(plan, 0, first.floor, False, None)
                served = plan[:end]
                del plan[:end]
                for st in served:
                    self._emit(self.time, "stop_served", elevator=i, floor=st.floor, dir=st.dir, open=st.open)
                if needs_open:
                    self._open(i, d)    # the next stop is handled once the doors have closed
                    return
                continue
            if car.door_rem > 0:
                return                  # wait for the doors to close
            physics.apply_move_to(car, first.floor, tm)
            return
        if car.door_rem == 0 and car.target is not None:
            physics.apply_stop(car, tm)  # empty plan: halt at the next stoppable floor

    def _open(self, i: int, direction) -> None:
        car = self.cars[i]
        t = self.time
        floor = physics.floor_at(car, self.tm)
        was_closed = physics.apply_open(car, direction, self.tm)
        self.stop_log[i].append([t, floor, direction])
        if was_closed:
            self.stats[i]["stops"] += 1
            staying = []
            for p in self.riders[i]:
                if p.d == floor:
                    p.alight = t
                    self._delivered += 1
                else:
                    staying.append(p)
            self.riders[i] = staying
            if floor in self.car_calls[i]:
                del self.car_calls[i][floor]
                self._emit(t, "car_call_off", elevator=i, floor=floor)
        if direction is not None:
            key = (floor, direction)
            queue = self.waiting.pop(key, [])
            room = len(queue) if self.capacity is None else max(0, self.capacity - len(self.riders[i]))
            for p in queue[:room]:              # first come, first served
                self._board(i, p)
            left = queue[room:]
            if key in self.hall_calls:
                del self.hall_calls[key]
                self._emit(t, "hall_call_off", floor=floor, dir=direction)
            if left:
                self.waiting[key] = left
                for p in left:
                    p.left_behind += 1
                self._repress[key] = i
            if queue[:room]:
                self._waiting_changed(key)

    def _frame(self, debug) -> dict:
        tm = self.tm
        cars = []
        for i, c in enumerate(self.cars):
            cars.append({
                "pos": round(physics.position(c, tm), 4),
                "motion": physics.motion_name(c),
                "state": physics.state_name(c, bool(self.plans[i])),
                "ind": c.indicator,
                "target": c.target,
                "calls": sorted(self.car_calls[i]),
                "riders": len(self.riders[i]),
                "plan": [[st.floor, st.dir, st.open] for st in self.plans[i]],
                "stops": self.stats[i]["stops"],        # door openings so far (the viewer's energy number)
            })
            if physics.is_realistic(tm):
                cars[-1]["speed"] = round(physics.speed(c, tm), 4)   # m/s
        frame = {
            "t": self.time,
            "cars": cars,
            "hall": [[f, d, s] for (f, d), s in sorted(self.hall_calls.items())],
            "waiting": [[f, d, len(ps)] for (f, d), ps in sorted(self.waiting.items()) if ps],
            "events": self._frame_events,
        }
        if debug is not None:
            frame["debug"] = debug
        return frame


def _has_left(car: CarState, floor: int, tm, after_decide: bool, has_plan: bool) -> bool:
    if car.door_rem > 0:
        return False
    if not physics.is_halted(car) or physics.floor_at(car, tm) != floor:
        return True
    return after_decide and physics.is_idle(car, has_plan)


def _algorithm_name(alg) -> str:
    return getattr(alg, "name", None) or type(alg).__name__


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)
