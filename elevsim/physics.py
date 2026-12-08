"""Time models and car motion.

This module is shared by the simulator and by the helpers that algorithms call
(``eta``, ``route_times``, ...). Keeping both in one place guarantees that the
predictions algorithms make match what the simulator actually does.

Two time models exist (spec 4.1, docs/physics.md):

* :class:`TimeModel` (``"simple"``, the default). Positions are integers in
  *units*: one floor is ``T_floor`` units, and a moving car advances exactly one
  unit per tick. Floor ``f`` is at unit ``(f - 1) * T_floor``. Starting and
  halting take no time.
* :class:`RealisticTimeModel` (``"realistic"``). Positions are floats in metres
  (floor ``f`` at the sum of the storey heights below it). A car moves along
  trapezoidal speed profiles (constant acceleration, maximum speed, constant
  deceleration) sampled every ``tick_seconds``. A moving car can only halt at
  floors it can still brake for.

Time is always an integer number of ticks.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field, replace
from typing import ClassVar, NamedTuple, Optional, Sequence, Tuple, Union

UP = "up"
DOWN = "down"
DIRECTIONS = (UP, DOWN)

EPS = 1e-9   # metres; tolerance for "at a floor" and "can still brake"


# --------------------------------------------------------------------------- time models


@dataclass(frozen=True)
class TimeModel:
    """Simple model: one floor per ``T_floor`` ticks, doors open ``T_stop`` ticks, no acceleration."""

    T_floor: int = 1
    T_stop: int = 2
    tick_seconds: float = 1.0      # real-world length of a tick (only used for display)

    kind: ClassVar[str] = "simple"
    KEYS: ClassVar[frozenset] = frozenset({"kind", "T_floor", "T_stop", "tick_seconds"})

    def units(self, floor: int) -> int:
        return (floor - 1) * self.T_floor

    def travel_ticks(self, a: int, b: int) -> int:
        """Ticks from a halt at floor ``a`` to a halt at floor ``b``."""
        return abs(self.units(a) - self.units(b))

    def errors(self, num_floors: int) -> list:
        out = []
        if not (_is_int(self.T_floor) and self.T_floor >= 1):
            out.append("T_floor must be an integer >= 1")
        if not (_is_int(self.T_stop) and self.T_stop >= 1):
            out.append("T_stop must be an integer >= 1")
        if not (_is_num(self.tick_seconds) and self.tick_seconds > 0):
            out.append("tick_seconds must be a number > 0")
        return out

    def to_dict(self) -> dict:
        return {"T_floor": self.T_floor, "T_stop": self.T_stop, "tick_seconds": self.tick_seconds}


@dataclass(frozen=True)
class RealisticTimeModel:
    """Floor heights in metres, acceleration, maximum speed and door times in seconds.

    Defaults and their sources are in docs/physics.md.
    """

    floor_height: Union[float, Tuple[float, ...]] = 4.0   # one value, or one per storey (num_floors - 1)
    v_max: float = 1.5             # m/s
    accel: float = 1.0             # m/s^2
    decel: Optional[float] = None  # m/s^2, None = accel
    door_open: float = 1.8         # s, from level at the floor to fully open
    dwell: float = 3.0             # s, fully open
    door_close: float = 2.9        # s, from starting to close to locked
    tick_seconds: float = 0.5

    kind: ClassVar[str] = "realistic"
    KEYS: ClassVar[frozenset] = frozenset({"kind", "floor_height", "v_max", "accel", "decel", "door_open",
                                           "dwell", "door_close", "tick_seconds"})

    _levels: Optional[Tuple[float, ...]] = field(default=None, init=False, repr=False, compare=False)
    _cache: dict = field(default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if isinstance(self.floor_height, (list, tuple)):
            heights = tuple(self.floor_height)
            object.__setattr__(self, "floor_height", heights)
            levels = [0.0]
            for h in heights:
                levels.append(levels[-1] + h if _is_num(h) else levels[-1])
            object.__setattr__(self, "_levels", tuple(levels))

    # ---- derived values
    @property
    def dec(self) -> float:
        return self.accel if self.decel is None else self.decel

    @property
    def T_stop(self) -> int:
        """Ticks the doors stay open for one opening: opening + dwell + closing, rounded up."""
        return max(1, _ceil_ticks((self.door_open + self.dwell + self.door_close) / self.tick_seconds))

    def units(self, floor: int) -> float:
        """Height of ``floor`` above floor 1 in metres."""
        if self._levels is None:
            return (floor - 1) * self.floor_height
        return self._levels[floor - 1]

    def floors(self, x: float) -> float:
        """Height in metres -> position in floor units (1 = floor 1)."""
        if self._levels is None:
            return x / self.floor_height + 1
        lv = self._levels
        i = min(max(bisect.bisect_right(lv, x) - 1, 0), len(lv) - 2)
        return i + 1 + (x - lv[i]) / (lv[i + 1] - lv[i])

    def segment(self, x: float, v: float, goal: int, dirn: int = 0) -> "Segment":
        """Fastest profile from height ``x`` at speed ``v`` (moving in ``dirn``) to a halt at ``goal``."""
        key = (x, v, goal, dirn)
        seg = self._cache.get(key)
        if seg is None:
            seg = _make_segment(self, x, v, goal, dirn)
            if len(self._cache) > 200_000:
                self._cache.clear()
            self._cache[key] = seg
        return seg

    def travel_ticks(self, a: int, b: int) -> int:
        if a == b:
            return 0
        return self.segment(self.units(a), 0.0, b).n

    def errors(self, num_floors: int) -> list:
        out = []
        fh = self.floor_height
        if isinstance(fh, tuple):
            if len(fh) != num_floors - 1:
                out.append(f"floor_height list must have num_floors - 1 = {num_floors - 1} entries")
            if not all(_is_num(h) and h > 0 for h in fh):
                out.append("floor_height entries must be numbers > 0")
        elif not (_is_num(fh) and fh > 0):
            out.append("floor_height must be a number > 0 or a list of them")
        for name in ("v_max", "accel", "tick_seconds"):
            if not (_is_num(getattr(self, name)) and getattr(self, name) > 0):
                out.append(f"{name} must be a number > 0")
        if not (self.decel is None or (_is_num(self.decel) and self.decel > 0)):
            out.append("decel must be null or a number > 0")
        for name in ("door_open", "dwell", "door_close"):
            if not (_is_num(getattr(self, name)) and getattr(self, name) >= 0):
                out.append(f"{name} must be a number >= 0")
        return out

    def to_dict(self) -> dict:
        fh = list(self.floor_height) if isinstance(self.floor_height, tuple) else self.floor_height
        return {"kind": "realistic", "floor_height": fh, "v_max": self.v_max, "accel": self.accel,
                "decel": self.decel, "door_open": self.door_open, "dwell": self.dwell,
                "door_close": self.door_close, "tick_seconds": self.tick_seconds}


AnyTimeModel = Union[TimeModel, RealisticTimeModel]


def time_model_from_dict(data: Optional[dict]) -> AnyTimeModel:
    """Build a time model from a scenario's ``time_model`` object. Raises ValueError on unknown keys."""
    data = dict(data or {})
    kind = data.get("kind", "simple")
    cls = {"simple": TimeModel, "realistic": RealisticTimeModel}.get(kind)
    if cls is None:
        raise ValueError(f"unknown time_model kind {kind!r} (expected 'simple' or 'realistic')")
    unknown = sorted(set(data) - cls.KEYS)
    if unknown:
        raise ValueError(f"unknown time_model keys {unknown}")
    data.pop("kind", None)
    return cls(**data)


def is_realistic(tm) -> bool:
    return tm.kind == "realistic"


# --------------------------------------------------------------------------- realistic motion profiles


class Segment(NamedTuple):
    """One trapezoidal move ending in a halt at ``goal``.

    Phases: accelerate from ``v0`` to ``vp`` (``t1`` s), cruise at ``vp`` (``t2`` s), brake to 0 (``t3`` s).
    The car halts at tick ``n`` after the segment started (the continuous duration rounded up).
    """

    x0: float
    dirn: int
    goal: int
    goal_x: float
    v0: float
    vp: float
    a: float
    d: float
    t1: float
    t2: float
    t3: float
    n: int
    dt: float

    def dist(self, tau: float) -> float:
        v0, vp, a, t1, t2 = self.v0, self.vp, self.a, self.t1, self.t2
        if tau <= t1:
            return v0 * tau + 0.5 * a * tau * tau
        s1 = v0 * t1 + 0.5 * a * t1 * t1
        if tau <= t1 + t2:
            return s1 + vp * (tau - t1)
        u = min(tau - t1 - t2, self.t3)
        return s1 + vp * t2 + vp * u - 0.5 * self.d * u * u

    def speed(self, tau: float) -> float:
        if tau <= self.t1:
            return self.v0 + self.a * tau
        if tau <= self.t1 + self.t2:
            return self.vp
        u = min(tau - self.t1 - self.t2, self.t3)
        return max(0.0, self.vp - self.d * u)

    def x_at(self, k: int) -> float:
        if k >= self.n:
            return self.goal_x
        return self.x0 + self.dirn * self.dist(k * self.dt)

    def v_at(self, k: int) -> float:
        return 0.0 if k >= self.n else self.speed(k * self.dt)


def _make_segment(tm: RealisticTimeModel, x: float, v: float, goal: int, dirn: int) -> Segment:
    gx = tm.units(goal)
    if dirn == 0:
        dirn = 1 if gx > x else -1
    D = max((gx - x) * dirn, 1e-12)
    a, d = tm.accel, tm.dec
    vm = max(tm.v_max, v)
    if v * v >= 2 * d * D:                      # can only brake (within rounding): brake a little harder
        d = v * v / (2 * D)
        vp, t1, t2, t3 = v, 0.0, 0.0, v / d
    else:
        vp = math.sqrt((2 * a * d * D + d * v * v) / (a + d))
        t2 = 0.0
        if vp > vm:
            vp = vm
            t2 = (D - (vm * vm - v * v) / (2 * a) - vm * vm / (2 * d)) / vm
        t1, t3 = (vp - v) / a, vp / d
    T = t1 + t2 + t3
    n = max(1, _ceil_ticks(T / tm.tick_seconds))
    return Segment(x, dirn, goal, gx, v, vp, a, d, t1, t2, t3, n, tm.tick_seconds)


def _ceil_ticks(x: float) -> int:
    return math.ceil(x - 1e-9)


class Stop(NamedTuple):
    """One planned visit of a car.

    open=True with dir UP/DOWN: open the doors with that lamp.
    open=True with dir None:    open the doors without a lamp (drop off only).
    open=False:                 halt there with the doors closed (pass / park).
    """

    floor: int
    dir: Optional[str] = None
    open: bool = True


class StopTime(NamedTuple):
    arrive: int
    depart: int


def as_stop(value) -> Stop:
    if isinstance(value, Stop):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Stop(value)
    if isinstance(value, (tuple, list)):
        return Stop(*value)
    raise TypeError(f"cannot interpret {value!r} as a Stop")


@dataclass
class CarState:
    pos: Union[int, float]         # position in units (simple model) or metres (realistic model)
    motion: int = 0                # +1 up, -1 down, 0 halted
    target: Optional[int] = None   # floor it is travelling to (set by the simulator from the plan)
    door_rem: int = 0              # > 0 while the doors are open
    indicator: Optional[str] = None
    seg: Optional[Segment] = None  # realistic model: current move (None while halted)
    k: int = 0                     # realistic model: ticks since ``seg`` started

    def copy(self) -> "CarState":
        return replace(self)


# --------------------------------------------------------------------------- queries


def floor_at(car: CarState, tm) -> Optional[int]:
    """Floor the car is at (or passing), or None between floors."""
    if is_realistic(tm):
        f = int(round(tm.floors(car.pos)))
        if car.motion == 0 or abs(tm.units(f) - car.pos) < EPS:
            return f
        return None
    if car.pos % tm.T_floor == 0:
        return car.pos // tm.T_floor + 1
    return None


def position(car: CarState, tm) -> float:
    """Position in floor units (1 = floor 1)."""
    if is_realistic(tm):
        return tm.floors(car.pos)
    return car.pos / tm.T_floor + 1


def speed(car: CarState, tm) -> float:
    """Current speed: metres per second (realistic model) or floors per tick (simple model)."""
    if car.motion == 0:
        return 0.0
    if is_realistic(tm):
        return car.seg.v_at(car.k)
    return 1 / tm.T_floor


def is_halted(car: CarState) -> bool:
    return car.motion == 0


def is_open(car: CarState) -> bool:
    return car.door_rem > 0


def is_idle(car: CarState, has_plan: bool = False) -> bool:
    """Doors closed, standing still, and nothing to do (no target and, if given, no planned stops)."""
    return car.motion == 0 and car.door_rem == 0 and car.target is None and not has_plan


def state_name(car: CarState, has_plan: bool = False) -> str:
    """"open", "moving" (doors closed and moving or with work left, possibly halted) or "idle"."""
    if car.door_rem > 0:
        return "open"
    if is_idle(car, has_plan):
        return "idle"
    return "moving"


def motion_name(car: CarState) -> Optional[str]:
    return UP if car.motion > 0 else DOWN if car.motion < 0 else None


def next_stoppable_floor(car: CarState, tm) -> int:
    """Nearest floor where the car can halt if commanded now."""
    if is_realistic(tm):
        if car.motion == 0:
            return floor_at(car, tm)
        p = tm.floors(car.pos)
        f = math.floor(p) + 1 if car.motion > 0 else math.ceil(p) - 1
        while not can_stop_at(car, f, tm):
            if f == car.seg.goal:               # cannot happen; the current goal is always stoppable
                break
            f += car.motion
        return f
    if car.motion > 0:
        return car.pos // tm.T_floor + 2
    if car.motion < 0:
        return (car.pos - 1) // tm.T_floor + 1
    return car.pos // tm.T_floor + 1


def reachable_ahead(car: CarState, floor: int, tm) -> bool:
    return car.motion != 0 and (tm.units(floor) - car.pos) * car.motion > 0


def can_stop_at(car: CarState, floor: int, tm) -> bool:
    """Whether the car can halt at ``floor`` without a turnaround."""
    if car.motion == 0:
        return True
    if not is_realistic(tm):
        return reachable_ahead(car, floor, tm)
    if floor == car.seg.goal:
        return True                             # it is braking for it already (or can)
    dist = (tm.units(floor) - car.pos) * car.motion
    v = car.seg.v_at(car.k)
    return dist > EPS and dist >= v * v / (2 * tm.dec) - EPS


# --------------------------------------------------------------------------- motor commands (simulator only)


def apply_move_to(car: CarState, floor: int, tm) -> None:
    if car.motion == 0 and tm.units(floor) == car.pos:
        car.target = None
    else:
        car.target = floor


def apply_stop(car: CarState, tm) -> None:
    apply_move_to(car, next_stoppable_floor(car, tm), tm)


def apply_open(car: CarState, direction: Optional[str], tm) -> bool:
    """Open (or reopen) the doors and cancel any movement target. Returns True if they were closed before."""
    was_closed = car.door_rem == 0
    car.door_rem = tm.T_stop
    car.indicator = direction
    car.target = None
    return was_closed


class StepResult(NamedTuple):
    moved: int = 0            # simple model: units moved this tick (realistic: 1 while moving)
    started: bool = False     # started moving from a halt
    reached: bool = False     # reached its target and halted
    doors_closed: bool = False
    floors: float = 0.0       # floors moved this tick


def _goal_for(car: CarState, target: Optional[int], tm: RealisticTimeModel) -> int:
    """Realistic model: the floor a moving car heads for this tick: its target if it can still brake
    for it, otherwise (turnaround or stop) the nearest floor it can halt at."""
    if target is not None and can_stop_at(car, target, tm):
        return target
    return next_stoppable_floor(car, tm)


def advance(car: CarState, tm) -> StepResult:
    """Advance one car by one tick."""
    if car.door_rem > 0:
        car.door_rem -= 1
        if car.door_rem == 0:
            car.indicator = None
            return StepResult(doors_closed=True)
        return StepResult()
    if is_realistic(tm):
        return _advance_realistic(car, tm)

    started = False
    if car.motion == 0:
        if car.target is None:
            return StepResult()
        goal = tm.units(car.target)
        car.motion = 1 if goal > car.pos else -1
        started = True
    elif car.target is not None and reachable_ahead(car, car.target, tm):
        goal = tm.units(car.target)
    else:
        # Turnaround (target behind) or stop(): halt at the next stoppable floor.
        goal = tm.units(next_stoppable_floor(car, tm))

    car.pos += car.motion
    reached = False
    if car.pos == goal:
        car.motion = 0
        if car.target is not None and tm.units(car.target) == car.pos:
            car.target = None
            reached = True
    return StepResult(moved=1, started=started, reached=reached, floors=1 / tm.T_floor)


def _advance_realistic(car: CarState, tm: RealisticTimeModel) -> StepResult:
    started = False
    if car.motion == 0:
        if car.target is None:
            return StepResult()
        car.seg, car.k = tm.segment(car.pos, 0.0, car.target), 0
        car.motion = car.seg.dirn
        started = True
    else:
        goal = _goal_for(car, car.target, tm)
        if goal != car.seg.goal:
            car.seg, car.k = tm.segment(car.pos, car.seg.v_at(car.k), goal, car.motion), 0

    before = tm.floors(car.pos)
    car.k += 1
    seg = car.seg
    reached = False
    if car.k >= seg.n:
        car.pos, car.motion, car.seg, car.k = seg.goal_x, 0, None, 0
        if car.target == seg.goal:
            car.target = None
            reached = True
    else:
        car.pos = seg.x_at(car.k)
    return StepResult(moved=1, started=started, reached=reached, floors=abs(tm.floors(car.pos) - before))


# --------------------------------------------------------------------------- routes

_NOTSET = object()


def take_group(stops: Sequence[Stop], start: int, floor: int,
               doors_open: bool, indicator: Optional[str]):
    """Stops from ``start`` at ``floor`` that one opening can serve.

    Returns ``(end, needs_open, open_dir)``. ``end == start`` means the first
    stop needs a lamp that conflicts with the doors that are open now; callers
    then retry with ``doors_open=False`` (a reopen).
    """
    chosen = indicator if doors_open else _NOTSET
    any_open = False
    end = start
    while end < len(stops) and stops[end].floor == floor:
        s = stops[end]
        if s.open:
            if s.dir is not None:
                if chosen is _NOTSET or chosen is None:
                    chosen = s.dir
                elif s.dir != chosen:
                    break
            any_open = True
        end += 1
    open_dir = None if chosen is _NOTSET else chosen
    needs_open = (open_dir != indicator) if doors_open else any_open
    return end, needs_open, open_dir


def _moving_leg(c: CarState, f: int, tm) -> int:
    """Ticks for a moving car to be halted at ``f`` (with a turnaround if it cannot brake for it)."""
    if is_realistic(tm):
        goal = _goal_for(c, f, tm)
        if goal == c.seg.goal:
            t = c.seg.n - c.k
        else:
            t = tm.segment(c.pos, c.seg.v_at(c.k), goal, c.motion).n
        return t + (tm.travel_ticks(goal, f) if goal != f else 0)
    fu = tm.units(f)
    if reachable_ahead(c, f, tm):
        return abs(fu - c.pos)
    h = tm.units(next_stoppable_floor(c, tm))
    return abs(h - c.pos) + abs(fu - h)


def _rest_leg(c: CarState, f: int, tm) -> int:
    """Ticks for a car halted at a floor to travel to a halt at ``f``."""
    if is_realistic(tm):
        return tm.segment(c.pos, 0.0, f).n
    return abs(tm.units(f) - c.pos)


def route_times(car: CarState, stops: Sequence, now: int, tm) -> list:
    """Arrival and departure tick of each stop, as the simulator drives the car through that plan."""
    stops = [as_stop(s) for s in stops]
    c = car.copy()
    t = now
    out: list = [None] * len(stops)
    i = 0
    while i < len(stops):
        f = stops[i].floor
        fu = tm.units(f)

        if c.motion != 0:                        # first leg of a moving car
            t += _moving_leg(c, f, tm)
            c.pos, c.motion, c.seg, c.k = fu, 0, None, 0
            continue

        if c.pos != fu:                          # leave (after the doors close) and travel
            if c.door_rem > 0:
                t += c.door_rem
                c.door_rem, c.indicator = 0, None
            t += _rest_leg(c, f, tm)
            c.pos = fu
            continue

        end, needs_open, d = take_group(stops, i, f, c.door_rem > 0, c.indicator)
        if end == i:                             # conflicting lamp: reopen now
            end, needs_open, d = take_group(stops, i, f, False, None)
        if needs_open:
            c.door_rem, c.indicator = tm.T_stop, d
        times = StopTime(t, t + c.door_rem)
        for k in range(i, end):
            out[k] = times
        i = end
        if needs_open and i < len(stops) and stops[i].floor == f:
            # The simulator handles the next group at this floor one tick later.
            t += 1
            c.door_rem -= 1
            if c.door_rem == 0:
                c.indicator = None
    return out


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
