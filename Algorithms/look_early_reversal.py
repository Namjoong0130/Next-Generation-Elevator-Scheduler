"""LOOK with cost-based early reversal (Our Algorithm 2).

Owner: Junho. Moved from the plan(obs) interface to the simulator's Algorithm
interface; the method and parameters are unchanged.

* **LOOK:** each car keeps its direction while it has stops ahead, picks up only
  calls going its way, and reverses at the last stop.
* **Dispatch:** a new hall call goes to the car whose score J rises least. J is
  FreeRouteInsertion's score (``free_route_insertion.score``) of the car's stops
  in LOOK order, with the same parameters alpha, beta, gamma, p and kappa::

      J = alpha * sum n * (w + ETA)^p  +  beta * sum m * ETA  +  gamma * (D + kappa * S)

* **Early reversal:** a car heading away from the call may turn back to fetch it
  directly (picking up only that call on the way), when that picks it up sooner
  and is still cheapest after adding ``alpha * reversal_penalty`` (times alpha, so
  that only the ratios of the weights matter, as in J).

Differences from the plan(obs) version, all coming from the interface:

* The assigned calls and reversal targets are kept in the object between ticks,
  so they never have to be guessed back from the plans.
* A hall call's direction is known from its button, so LOOK only picks it up
  when travelling that way (the obs version saw destination-unknown calls as
  "either way").
* The order of stops comes from the LOOK rule below; the times come from
  ``elev.route_times``, which is exactly what the simulator will do.
* People per call come from the hall camera (1 without cameras) and weight J.
  Riders' destinations are unknown until they press, so the car's load is split
  evenly over its lit car buttons, and a pickup reserves one place in the
  capacity check (counting all of them makes a car look full and refuse calls).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from elevsim import UP, Algorithm, Stop

from .free_route_insertion import FreeRouteInsertion, score, split_load

Call = Tuple[int, str]          # (floor, dir) of a hall call


def sign(x) -> int:
    return (x > 0) - (x < 0)


def dir_sign(d: str) -> int:
    return 1 if d == UP else -1


@dataclass(frozen=True)
class Params:
    alpha: float = 1 / 3            # the score J and its defaults are FreeRouteInsertion's
    beta: float = 1 / 3
    gamma: float = 1 / 3
    p: float = 2.0
    kappa: float = 5.0
    reversal_penalty: float = 300.0     # added to J, times alpha


class LookEarlyReversal(Algorithm):
    name = "LookEarlyReversal"
    # The viewer's parameter window, the same as FreeRouteInsertion's (same score J)
    live_params = {**FreeRouteInsertion.live_params,
                   "reversal_penalty": {"default": Params.reversal_penalty, "min": 0, "symbol": "R",
                                        "help": "Extra cost of turning back early, times α: larger R turns back less"}}
    live_formula = {**FreeRouteInsertion.live_formula,
                    "notes": FreeRouteInsertion.live_formula["notes"]
                    + ["Stops in LOOK order; turning back early for a call adds α·R"]}

    def __init__(self, **params):
        self.prm = Params(**params)

    # ------------------------------------------------------------------ callbacks
    def on_init(self, ctx):
        self.assigned: Dict[int, List[Call]] = {e.id: [] for e in ctx.elevators}
        self.reversal: Dict[int, Optional[Call]] = {e.id: None for e in ctx.elevators}
        self.pending: List[Call] = []
        self.dirty = False

    def on_hall_call(self, ctx, floor, dir):
        self.pending.append((floor, dir))
        self.dirty = True

    def on_hall_call_cleared(self, ctx, floor, dir):
        call = (floor, dir)
        for cid in self.assigned:
            if call in self.assigned[cid]:
                self.assigned[cid].remove(call)
            if self.reversal[cid] == call:
                self.reversal[cid] = None
        if call in self.pending:
            self.pending.remove(call)
        self.dirty = True

    def on_waiting_changed(self, ctx, floor, dir, count):
        self.dirty = True

    def on_car_call(self, ctx, elev, floor):
        self.dirty = True

    def on_stop(self, ctx, elev, stop):
        self.dirty = True

    def on_tick(self, ctx):
        if not (self.dirty or (self.pending and any(e.is_idle for e in ctx.elevators))):
            return
        self.dirty = False
        self.ctx = ctx
        self.since = {(h.floor, h.dir): h.since for h in ctx.hall_calls}
        cars = ctx.elevators

        # A car whose forecast is impossible drops its reversal, then gives its calls back.
        for e in cars:
            if self.forecast(e) is None:
                self.reversal[e.id] = None
                if self.forecast(e) is None:
                    self.pending += self.assigned[e.id]
                    self.assigned[e.id] = []

        # New calls in press order.
        waiting = sorted(set(self.pending), key=lambda c: (self.since.get(c, ctx.time), c))
        self.pending = [c for c in waiting if not self.dispatch(cars, c)]

        cost = 0.0
        for e in cars:
            result = self.forecast(e)
            cost += result[0]
            e.plan = result[2]
        ctx.debug({"cost": cost, "pending": list(self.pending),
                   "reversal_targets": {str(k): list(v) for k, v in self.reversal.items() if v}})

    # ------------------------------------------------------------------ dispatch
    def dispatch(self, cars, call: Call) -> bool:
        """Give ``call`` to the cheapest car (or early reversal). False if no car can take it."""
        prm = self.prm
        candidates = []
        for e in cars:
            baseline = self.forecast(e)
            normal = self.forecast(e, extra=call)
            if baseline is None or normal is None or normal[1] is None:
                continue
            candidates.append((normal[0] - baseline[0], False, normal[1], e.id))

            start, travel = self.start(e)
            toward = sign(call[0] - start) or dir_sign(call[1])
            if self.reversal[e.id] is not None or not travel or toward != -travel:
                continue
            turned = self.forecast(e, extra=call, target=call)
            if turned is not None and turned[1] is not None and turned[1] < normal[1]:
                candidates.append((turned[0] - baseline[0] + prm.alpha * prm.reversal_penalty, True, turned[1], e.id))
        if not candidates:
            return False
        _, reverse, _, cid = min(candidates)     # cost, then plain LOOK, earlier pickup, lower id
        self.assigned[cid].append(call)
        if reverse:
            self.reversal[cid] = call
        return True

    # ------------------------------------------------------------------ LOOK forecast
    def start(self, e) -> Tuple[int, int]:
        """Floor the car's route starts from, and its direction of travel."""
        if e.motion:
            return e.next_stoppable_floor(), 1 if e.motion == UP else -1
        here = e.floor
        if e.indicator:
            return here, dir_sign(e.indicator)
        for s in e.plan:
            if s.floor != here:
                return here, sign(s.floor - here)
        return here, 0

    def forecast(self, e, extra: Optional[Call] = None, target: Optional[Call] = "same"):
        """(J, pickup tick of ``extra``, stops in LOOK order) for car ``e``, or None if impossible."""
        calls = list(self.assigned[e.id]) + ([extra] if extra else [])
        target = self.reversal[e.id] if target == "same" else target
        stops = self.look_stops(e, calls, target)
        if stops is None:
            return None
        pickup = None
        if extra:
            i = stops.index(Stop(*extra))
            pickup = e.route_times(stops[:i + 1])[-1].arrive
        return score(self.ctx, e, stops, self.prm, self.since, split_load(e))[0], pickup, stops

    def look_stops(self, e, calls: List[Call], target: Optional[Call]) -> Optional[List[Stop]]:
        """Stops in the order a LOOK car serves them (Junho's movement rule), or None if impossible."""
        ctx = self.ctx
        floor, travel = self.start(e)
        cap = ctx.capacity if ctx.capacity is not None else 10**9
        drops = split_load(e)
        load = e.load
        waiting = list(calls)
        if target is not None and target not in waiting:
            target = None
        out: List[Stop] = []
        idle, limit = 0, 2 * ctx.num_floors + 10

        while waiting or drops:
            served = False
            if floor in drops:
                load -= drops.pop(floor)
                out.append(Stop(floor))
                served = True
            free = cap - load
            ahead = list(drops) + [f for f, _ in waiting]
            if target is not None:
                travel = sign(target[0] - floor) or dir_sign(target[1])
                if floor == target[0] and free < 1:
                    return None
            elif travel:
                can_board = any(f == floor and dir_sign(d) == travel for f, d in waiting) and free >= 1
                if not can_board and not any((x - floor) * travel > 0 for x in ahead):
                    travel = -travel
            elif waiting:
                travel = sign(waiting[0][0] - floor) or dir_sign(waiting[0][1])
            elif drops:
                travel = sign(next(iter(drops)) - floor)

            for call in list(waiting):
                f, d = call
                if f == floor and dir_sign(d) == travel and free >= 1 and target in (None, call):
                    waiting.remove(call)
                    out.append(Stop(f, d))
                    load += 1                       # one place per pickup (see the module docstring)
                    free -= 1
                    served = True
                    if call == target:
                        target = None
            if served:
                idle = 0
                continue                            # the same floor again: more may board after a reversal
            if not (waiting or drops):
                break
            idle += 1
            if idle > limit:
                return None                         # someone can never board
            if target is None and not any((x - floor) * travel > 0 for x in ahead):
                travel = -travel
            if not travel:
                return None
            floor += travel
        return out

