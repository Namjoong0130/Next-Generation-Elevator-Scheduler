"""Run algorithms written for the ``plan(obs)`` interface (Algorithms/README.md) on the simulator.

:class:`ObsBridge` is an :class:`~elevsim.Algorithm` that, whenever something
changes, builds an ``obs`` dict from what the simulator lets algorithms see,
calls ``plan(obs, params)`` and turns the returned P/D entries into each car's
plan of stops.

The simulator works at button level, so the bridge has to fill the request
fields that a real controller does not know:

* **Waiting requests** are the lit hall buttons: one request per lit
  ``(floor, dir)``, ``n = 1``, ``d = None`` (``destination_known`` is false).
  A button that goes off and is pressed again is a new request.
* **On-board requests** are the lit car buttons of each car: one request per
  button, ``d`` = that floor. The car's load is split evenly over them for ``n``.
* ``P`` of a hall call becomes ``Stop(floor, dir)``; ``D`` of a car call becomes
  ``Stop(floor)``. ``parking`` becomes ``Stop(floor, open=False)``.
* ``locked`` is always 0: a stop the car is serving has already left its plan,
  and the doors close at ``busy_until``.
* ``capacity = None`` (unlimited) is passed as a very large number.

Requests are identified by the button, so ``plan`` sees the same ids from call
to call, and its previous plan comes back in ``elevators[].plan`` with the
entries already served removed.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from .algorithm import Algorithm, Context, Stop

UNLIMITED = 10**9


class ObsBridge(Algorithm):
    """Base class: set ``plan_fn`` (and optionally ``params``) in a subclass."""

    #: The ``plan(obs, params) -> dict`` function to run.
    plan_fn: Optional[Callable] = None
    #: Parameters passed to ``plan_fn``.
    params: Optional[dict] = None

    def __init__(self, params: Optional[dict] = None):
        if params is not None:
            self.params = params

    # ------------------------------------------------------------------ callbacks
    def on_init(self, ctx: Context) -> None:
        self._next_id = 0
        self._hall: Dict[Tuple[int, str], int] = {}            # lit hall button -> request id
        self._car: Dict[Tuple[int, int], int] = {}             # (car, floor) lit car button -> request id
        self._entries: List[List[Tuple[str, int]]] = [[] for _ in ctx.elevators]
        self._history: List[dict] = []
        self._dirty = True
        self._unassigned: List[int] = []
        self.calls = 0

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def on_hall_call(self, ctx, floor, dir):
        self._hall[(floor, dir)] = self._new_id()
        self._history.append({"t": ctx.time, "s": floor, "n": 1})
        self._dirty = True

    def on_hall_call_cleared(self, ctx, floor, dir):
        self._hall.pop((floor, dir), None)
        self._dirty = True

    def on_car_call(self, ctx, elev, floor):
        self._car[(elev.id, floor)] = self._new_id()
        self._dirty = True

    def on_car_call_cleared(self, ctx, elev, floor):
        self._car.pop((elev.id, floor), None)
        self._dirty = True

    def on_stop(self, ctx, elev, stop):
        self._dirty = True

    def on_tick(self, ctx: Context) -> None:
        free_car = any(e.is_idle for e in ctx.elevators)
        if not (self._dirty or (self._unassigned and free_car)):
            return
        self._dirty = False
        self._replan(ctx)

    # ------------------------------------------------------------------ obs and plans
    def _replan(self, ctx: Context) -> None:
        hall_of = {rid: key for key, rid in self._hall.items()}
        car_of = {rid: key for key, rid in self._car.items()}
        live = set(hall_of) | set(car_of)
        for i, entries in enumerate(self._entries):
            self._entries[i] = [(k, rid) for k, rid in entries
                                if (k == "P" and rid in hall_of) or (k == "D" and car_of.get(rid, (None,))[0] == i)]

        obs = self._build_obs(ctx, hall_of)
        out = type(self).plan_fn(obs, self.params)
        self.calls += 1

        plans = out["plans"]
        parking = {int(k): int(v) for k, v in (out.get("parking") or {}).items()}
        for e in ctx.elevators:
            entries = [(str(k), int(rid)) for k, rid in plans.get(str(e.id), [])]
            unknown = [rid for _, rid in entries if rid not in live]
            if unknown:
                raise ValueError(f"plan for elevator {e.id} names unknown request ids {unknown}")
            self._entries[e.id] = entries
            stops = []
            for kind, rid in entries:
                if kind == "P":
                    floor, dir = hall_of[rid]
                    stops.append(Stop(floor, dir))
                else:
                    stops.append(Stop(car_of[rid][1]))
            if not stops:
                park = parking.get(e.id)
                if park is not None and park != e.floor:
                    stops = [Stop(park, open=False)]
                elif all(not s.open for s in e.plan):
                    stops = list(e.plan)            # keep driving to a parking floor chosen earlier
            e.plan = stops
        self._unassigned = list(out.get("unassigned", []))
        ctx.debug({"calls": self.calls, "unassigned": self._unassigned,
                   **{k: v for k, v in out.items() if k not in ("plans", "unassigned")}})

    def _build_obs(self, ctx: Context, hall_of: Dict[int, Tuple[int, str]]) -> dict:
        since = {(h.floor, h.dir): h.since for h in ctx.hall_calls}
        waiting = [{"id": rid, "t": float(since.get(key, ctx.time)), "s": key[0], "d": None, "n": 1}
                   for rid, key in sorted(hall_of.items())]
        onboard = []
        elevators = []
        for e in ctx.elevators:
            calls = sorted((f, rid) for (i, f), rid in self._car.items() if i == e.id)
            k = len(calls)
            for j, (floor, rid) in enumerate(calls):
                n = e.load // k + (1 if j < e.load % k else 0) if k else 0
                onboard.append({"id": rid, "n": max(n, 1), "d": floor, "elevator": e.id})
            depart = ctx.time
            if e.is_open:                           # when the doors will have closed
                here = e.floor
                depart = e.route_times([Stop(here, open=False)])[0].depart
            elevators.append({
                "id": e.id,
                "pos": float(e.position),
                "load": e.load,
                "locked": 0,
                "busy_until": float(depart),
                "plan": [[k, rid] for k, rid in self._entries[e.id]],
            })
        return {
            "now": float(ctx.time),
            "config": {
                "num_floors": ctx.num_floors,
                "capacity": UNLIMITED if ctx.capacity is None else ctx.capacity,
                "t_floor": float(ctx.travel_time(1, 2)),
                "t_stop": float(ctx.stop_duration()),
                "destination_known": False,
            },
            "elevators": elevators,
            "onboard": onboard,
            "waiting": waiting,
            "history": list(self._history),
        }
