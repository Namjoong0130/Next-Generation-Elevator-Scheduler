"""The interface every scheduling algorithm implements.

An algorithm subclasses :class:`Algorithm` and overrides the callbacks it needs.
It sees the building only through :class:`Context`, which is rebuilt from copies
of the visible state every tick.

Algorithms never command doors or motors. Each car has a **plan**, an ordered list
of :class:`Stop`; the algorithm edits ``elev.plan`` and the simulator drives the
car through it (spec section 4.3).
"""

from __future__ import annotations

import random
from typing import Dict, Iterable, List, NamedTuple, Optional, Tuple

from . import physics
from .physics import DOWN, UP, CarState, Stop, StopTime, TimeModel

__all__ = ["UP", "DOWN", "Stop", "StopTime", "HallCall", "Plan", "ElevatorView", "Context", "Algorithm",
           "check_stop"]


class HallCall(NamedTuple):
    floor: int
    dir: str
    since: int
    #: People waiting there for this direction (from the hall camera), or None without cameras.
    waiting: Optional[int] = None


def check_stop(value, num_floors: int) -> Stop:
    """Turn ``value`` into a valid :class:`Stop` or raise ``TypeError`` / ``ValueError``."""
    st = physics.as_stop(value)
    where = f"invalid stop {tuple(st)!r}"
    if not (isinstance(st.floor, int) and not isinstance(st.floor, bool) and 1 <= st.floor <= num_floors):
        raise ValueError(f"{where}: floor must be an integer in 1..{num_floors}")
    if st.dir is not None and st.dir not in physics.DIRECTIONS:
        raise ValueError(f"{where}: dir must be UP, DOWN or None")
    if not isinstance(st.open, bool):
        raise ValueError(f"{where}: open must be True or False")
    if st.open and st.dir == UP and st.floor == num_floors:
        raise ValueError(f"{where}: cannot serve UP on the top floor")
    if st.open and st.dir == DOWN and st.floor == 1:
        raise ValueError(f"{where}: cannot serve DOWN on floor 1")
    return st


class Plan(list):
    """Ordered stops of one car: a list of :class:`Stop` with a few helpers.

    Edit it freely during a tick (``append``, ``insert``, ``del``, slicing, ...).
    Every item is checked when it is put in, so a bad stop raises right at the line
    that added it. Tuples ``(floor, dir, open)`` and bare floor numbers are turned
    into ``Stop``.

    A plan belongs to one tick. Once the simulator has taken it, it expires: any
    edit raises ``RuntimeError`` (read ``elev.plan`` again in the new tick).
    """

    def __init__(self, items=(), num_floors: Optional[int] = None, tick: Optional[int] = None):
        self._num_floors = num_floors
        self._tick = tick
        self._expired = False
        super().__init__(self._check(x) for x in items)

    def _guard(self) -> None:
        if self._expired:
            raise RuntimeError(f"this plan (tick {self._tick}) is no longer used: it was replaced or its tick "
                               f"is over; read elev.plan again")

    def _check(self, value) -> Stop:
        self._guard()
        if self._num_floors is None:
            return physics.as_stop(value)
        return check_stop(value, self._num_floors)

    # ---- every edit is guarded; every way of putting items in goes through _check
    def append(self, value) -> None:
        super().append(self._check(value))

    def insert(self, index, value) -> None:
        super().insert(index, self._check(value))

    def extend(self, values) -> None:
        self._guard()
        super().extend([self._check(v) for v in values])

    def __iadd__(self, values):
        self.extend(values)
        return self

    def __setitem__(self, index, value) -> None:
        self._guard()
        if isinstance(index, slice):
            super().__setitem__(index, [self._check(v) for v in value])
        else:
            super().__setitem__(index, self._check(value))

    def __delitem__(self, index) -> None:
        self._guard()
        super().__delitem__(index)

    def __imul__(self, n):
        self._guard()
        return super().__imul__(n)

    def pop(self, index=-1):
        self._guard()
        return super().pop(index)

    def remove(self, value) -> None:
        self._guard()
        super().remove(value)

    def clear(self) -> None:
        self._guard()
        super().clear()

    def sort(self, *args, **kwargs) -> None:
        self._guard()
        super().sort(*args, **kwargs)

    def reverse(self) -> None:
        self._guard()
        super().reverse()

    # ---- copies are plain lists (a snapshot to read), like plan.copy() and plan[:]
    def __copy__(self) -> list:
        return list(self)

    def __deepcopy__(self, memo) -> list:
        return list(self)                 # Stop is immutable

    # ---- helpers
    def add(self, floor: int, dir: Optional[str] = None, open: bool = True) -> "Plan":
        """Append ``Stop(floor, dir, open)``. Returns the plan, so calls can be chained."""
        self.append(Stop(floor, dir, open))
        return self

    def discard(self, floor: int, dir=...) -> int:
        """Remove the stops at ``floor`` (only those with lamp ``dir`` if given). Returns how many."""
        keep = [s for s in self if not (s.floor == floor and (dir is ... or s.dir == dir))]
        removed = len(self) - len(keep)
        self[:] = keep
        return removed

    def to_json(self) -> list:
        """Compact form, e.g. for ``ctx.debug``."""
        return [[s.floor, s.dir, s.open] for s in self]


class ElevatorView:
    """View of one car at the current tick: its state (read-only), its plan (editable) and helpers.

    Do not keep these objects across ticks; keep the elevator id instead. After the
    tick, its plan can no longer be edited or replaced (``RuntimeError``).
    """

    __slots__ = ("id", "_car", "_ctx", "car_calls", "load", "_plan")

    def __init__(self, elevator_id: int, car: CarState, car_calls: Iterable[int], ctx: "Context",
                 load: int = 0, plan: Iterable = ()):
        self.id = elevator_id
        self._car = car
        self._ctx = ctx
        self.car_calls = frozenset(car_calls)
        #: People inside (a real car knows this from its load sensor).
        self.load = load
        self._plan = Plan(plan, ctx.num_floors, ctx.time)

    # ---- plan
    @property
    def plan(self) -> Plan:
        """The car's remaining stops. Edits take effect when the algorithm returns from this tick."""
        return self._plan

    @plan.setter
    def plan(self, stops: Iterable) -> None:
        self._plan._guard()
        if stops is self._plan:           # e.g. ``elev.plan += [...]``
            return
        new = Plan(stops, self._ctx.num_floors, self._ctx.time)
        self._plan._expired = True        # edits to the replaced plan would be lost, so they raise
        self._plan = new

    # ---- state
    @property
    def position(self) -> float:
        return physics.position(self._car, self._ctx._tm)

    @property
    def floor(self) -> Optional[int]:
        """Floor the car is at or passing, or None between floors."""
        return physics.floor_at(self._car, self._ctx._tm)

    @property
    def motion(self) -> Optional[str]:
        return physics.motion_name(self._car)

    @property
    def state(self) -> str:
        """"open", "moving" (doors closed and moving, or stops left in the plan) or "idle" (nothing to do)."""
        return physics.state_name(self._car, bool(self._plan))

    @property
    def target(self) -> Optional[int]:
        """Floor the car is currently travelling to (set by the simulator from the plan)."""
        return self._car.target

    @property
    def indicator(self) -> Optional[str]:
        return self._car.indicator

    @property
    def is_full(self) -> bool:
        """True when nobody else can board (never with unlimited capacity)."""
        cap = self._ctx.capacity
        return cap is not None and self.load >= cap

    @property
    def is_idle(self) -> bool:
        """Standing still with closed doors and an empty plan: free for new work."""
        return physics.is_idle(self._car, bool(self._plan))

    @property
    def is_moving(self) -> bool:
        """Doors closed and either moving or with stops left (it may be halted for a moment)."""
        return self.state == "moving"

    @property
    def is_open(self) -> bool:
        return physics.is_open(self._car)

    @property
    def is_halted(self) -> bool:
        """Standing still at a floor (idle, open, or paused during a move)."""
        return physics.is_halted(self._car)

    # ---- helpers
    def next_stoppable_floor(self) -> int:
        return physics.next_stoppable_floor(self._car, self._ctx._tm)

    def can_stop_at(self, floor: int) -> bool:
        return physics.can_stop_at(self._car, floor, self._ctx._tm)

    def eta(self, floor: int) -> int:
        """Tick at which the car would be halted at ``floor`` if its plan were only that floor."""
        return physics.route_times(self._car, [Stop(floor, open=False)], self._ctx.time, self._ctx._tm)[0].arrive

    def route_times(self, stops=None) -> List[StopTime]:
        """Arrival/departure tick of each stop if the plan were ``stops`` (default: the current plan)."""
        stops = self._plan if stops is None else stops
        return physics.route_times(self._car, stops, self._ctx.time, self._ctx._tm)

    def __repr__(self) -> str:
        return (f"Elevator({self.id}, pos={self.position:g}, {self.state}, motion={self.motion}, "
                f"lamp={self.indicator}, load={self.load}, calls={sorted(self.car_calls)}, "
                f"plan={self._plan.to_json()})")


class Context:
    """Everything an algorithm may see and do during one tick."""

    def __init__(self, time: int, num_floors: int, cars: List[CarState], car_calls: List[Iterable[int]],
                 hall_calls: List[HallCall], tm: TimeModel, rng: random.Random,
                 loads: Optional[List[int]] = None, capacity: Optional[int] = None,
                 plans: Optional[List[Iterable]] = None,
                 waiting: Optional[Dict[Tuple[int, str], int]] = None):
        self.time = time
        self.num_floors = num_floors
        self.num_elevators = len(cars)
        self.hall_calls = hall_calls
        self.rng = rng
        #: People per car, or None for unlimited.
        self.capacity = capacity
        self._tm = tm
        self._debug = None
        self._hall_set = {(h.floor, h.dir) for h in hall_calls}
        #: True when hall cameras report how many people wait (spec 5).
        self.camera = waiting is not None
        self._waiting = waiting
        loads = loads or [0] * len(cars)
        plans = plans or [()] * len(cars)
        self.elevators = [ElevatorView(i, car, car_calls[i], self, loads[i], plans[i])
                          for i, car in enumerate(cars)]

    def _expire(self) -> None:
        """Called by the simulator once it has taken this tick's plans."""
        for e in self.elevators:
            e._plan._expired = True

    def has_hall_call(self, floor: int, dir: str) -> bool:
        return (floor, dir) in self._hall_set

    def waiting(self, floor: int, dir: str) -> Optional[int]:
        """People waiting at ``floor`` to go ``dir`` (hall camera), or None without cameras.

        Counts everyone standing there, also people left behind by a full car before
        they press the button again.
        """
        if self._waiting is None:
            return None
        return self._waiting.get((floor, dir), 0)

    @property
    def waiting_counts(self) -> Optional[Dict[Tuple[int, str], int]]:
        """``{(floor, dir): people}`` for every place where someone waits, or None without cameras."""
        return None if self._waiting is None else dict(self._waiting)

    def travel_time(self, a: int, b: int) -> int:
        """Ticks to travel from a halt at floor ``a`` to a halt at floor ``b`` (with acceleration and braking
        in the realistic model)."""
        return self._tm.travel_ticks(a, b)

    def stop_duration(self) -> int:
        """Ticks the doors stay open after one opening (opening, dwell and closing in the realistic model)."""
        return self._tm.T_stop

    def debug(self, obj) -> None:
        """Attach JSON-serializable data to this tick's frame (shown in the viewer)."""
        self._debug = obj


class Algorithm:
    """Base class. Override any of the callbacks below."""

    #: Display name; defaults to the class name.
    name: Optional[str] = None

    def on_init(self, ctx: Context) -> None: ...
    def on_hall_call(self, ctx: Context, floor: int, dir: str) -> None: ...
    def on_hall_call_cleared(self, ctx: Context, floor: int, dir: str) -> None: ...
    def on_waiting_changed(self, ctx: Context, floor: int, dir: str, count: int) -> None: ...
    def on_car_call(self, ctx: Context, elev: ElevatorView, floor: int) -> None: ...
    def on_car_call_cleared(self, ctx: Context, elev: ElevatorView, floor: int) -> None: ...
    def on_stop(self, ctx: Context, elev: ElevatorView, stop: Stop) -> None: ...
    def on_tick(self, ctx: Context) -> None: ...

    @classmethod
    def display_name(cls) -> str:
        return cls.name or cls.__name__

