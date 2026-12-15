"""Free-route cost-based insertion (Our Algorithm).

Owner: Namjoong. Moved from the plan(obs) interface to the simulator's
Algorithm interface; the method and parameters are unchanged.

* each car's plan is a list of stops: a hall call ``Stop(floor, dir)`` is a
  pickup, ``Stop(floor)`` drops off the riders who pressed that floor;
* arrival times come from ``elev.route_times`` (exactly what the simulator will
  do, including a moving car that cannot turn before its next floor);
* the plans live in the simulator between ticks, so nothing is rebuilt.

Score of one car's plan (as in the original)::

    J = alpha * sum_pickups n * (w + ETA)^p  +  beta * sum_dropoffs n * ETA  +  gamma * (D + kappa * S)

``n`` of a pickup is the number of people the hall camera sees waiting there
(1 if the run has no cameras). Where riders go is unknown until they press a car
button, so the car's load is split evenly over its lit car buttons, and in the
capacity check a pickup reserves one place: counting all ``n`` new riders until
the end of the plan (their destinations are unknown) makes a car look full and
refuse calls. A plan that reaches a pickup with a full car is never chosen.

Steps on every change: add a drop-off for every new car button (cheapest
position in that car), insert new hall calls (cheapest car and position),
improve with relocate and exchange moves until no move helps or ``max_count``
evaluations are used, then choose parking floors for cars with nothing to do.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from elevsim import Algorithm, Stop

INF = math.inf
Call = Tuple[int, str]              # (floor, dir) of a hall call


@dataclass(frozen=True)
class Params:
    alpha: float = 1 / 3
    beta: float = 1 / 3
    gamma: float = 1 / 3
    p: float = 2.0
    kappa: float = 5.0
    park_window: float = 3600.0
    use_relocate: bool = True
    use_exchange: bool = True
    max_passes: int = 10
    max_count: Optional[int] = 20000
    eps: float = 1e-9


def is_pickup(s: Stop) -> bool:
    return s.open and s.dir is not None


class FreeRouteInsertion(Algorithm):
    name = "FreeRouteInsertion"
    # Shown in the viewer's Live tab (parameter window). Not used by the algorithm itself.
    live_params = {
        "alpha": {"default": Params.alpha, "min": 0, "symbol": "α", "help": "Weight of the waiting cost"},
        "beta": {"default": Params.beta, "min": 0, "symbol": "β", "help": "Weight of the in-car delay cost"},
        "gamma": {"default": Params.gamma, "min": 0, "symbol": "γ", "help": "Weight of the energy cost"},
        "p": {"default": Params.p, "min": 1, "symbol": "p",
              "help": "Exponent on each waiting time: larger p makes long waits count much more (fairness)"},
        "kappa": {"default": Params.kappa, "min": 0, "symbol": "κ",
                  "help": "Energy of one stop, in floors: larger κ avoids extra stops"},
    }
    live_formula = {
        "terms": [
            {"expr": "{alpha} · Σ n·(w + ETA)^{p}", "label": "Waiting cost"},
            {"expr": "{beta} · Σ m·ETA", "label": "In-car delay cost"},
            {"expr": "{gamma} · (D + {kappa}·S)", "label": "Energy cost"},
        ],
        "notes": [
            "n: people waiting at a hall call (camera), w: time since its button was pressed",
            "ETA: time until the car opens there, m: riders getting off at a lit car button (estimated)",
            "D: floors travelled, S: door openings",
        ],
    }

    def __init__(self, **params):
        self.prm = Params(**params)

    # ------------------------------------------------------------------ callbacks
    def on_init(self, ctx):
        self.pending: List[Call] = []           # hall calls not in any plan yet, in press order
        self.history: List[Tuple[int, int]] = []   # (time, floor) of every hall call
        self.dirty = False

    def on_hall_call(self, ctx, floor, dir):
        self.pending.append((floor, dir))
        self.history.append((ctx.time, floor))
        self.dirty = True

    def on_hall_call_cleared(self, ctx, floor, dir):
        self.dirty = True

    def on_waiting_changed(self, ctx, floor, dir, count):
        self.dirty = True

    def on_car_call(self, ctx, elev, floor):
        self.dirty = True

    def on_stop(self, ctx, elev, stop):
        self.dirty = True

    def on_tick(self, ctx):
        if self.dirty or (self.pending and any(e.is_idle for e in ctx.elevators)):
            self.dirty = False
            self.replan(ctx)

    # ------------------------------------------------------------------ score
    def evaluate(self, e, plan: List[Stop]) -> Tuple[float, int]:
        """(J, number of stops) of ``plan`` for car ``e``; J = inf if it is infeasible."""
        self.used += 1
        prm, ctx = self.prm, self.ctx
        share = self.shares[e.id]
        if any(f not in self.excused and not any(s.floor == f and s.open for s in plan) for f in share):
            return INF, 0                       # every rider must be dropped off
        cap = INF if ctx.capacity is None else ctx.capacity
        load, left = e.load, set()
        for s in plan:
            if s.open and s.floor in share and s.floor not in left:
                left.add(s.floor)
                load -= share[s.floor]
            if is_pickup(s):
                if load >= cap:
                    return INF, 0
                load += 1                       # one place per pickup (see the module docstring)

        return score(ctx, e, plan, prm, self.since, share)

    # ------------------------------------------------------------------ insertion
    def budget_left(self) -> bool:
        return self.limit is None or self.used < self.limit

    def best_insertion(self, stop: Stop, cars, plans, costs, mode="strict"):
        """Cheapest (delta, stops, car id, plan, J) for inserting ``stop`` into one of ``cars``.

        End-of-plan slots first, then every other slot. ``mode``: "strict" stops when the
        budget is used up, "end" always tries the end slots, "ignore" tries everything.
        """
        best = None
        go = lambda: mode == "ignore" or self.budget_left()

        def consider(e, cand):
            nonlocal best
            J, S = self.evaluate(e, cand)
            if J == INF:
                return
            key = (J - costs[e.id], S, e.id)
            if best is None or key[0] < best[0] - self.prm.eps or (
                    abs(key[0] - best[0]) <= self.prm.eps and key[1:] < best[1:3]):
                best = (*key, cand, J)

        for e in cars:
            if mode == "strict" and not go():
                return best
            consider(e, plans[e.id] + [stop])
        for e in cars:
            base = plans[e.id]
            for i in range(len(base)):
                if not go():
                    return best
                consider(e, base[:i] + [stop] + base[i:])
        return best

    # ------------------------------------------------------------------ one decision
    def replan(self, ctx):
        prm, self.ctx = self.prm, ctx
        self.used, self.limit = 0, prm.max_count
        self.since = {(h.floor, h.dir): h.since for h in ctx.hall_calls}
        cars = ctx.elevators
        self.shares = {e.id: split_load(e) for e in cars}

        # Current plans: drop parking stops and pickups whose button is already off.
        plans: Dict[int, List[Stop]] = {}
        for e in cars:
            plans[e.id] = [s for s in e.plan if s.open and (not is_pickup(s) or (s.floor, s.dir) in self.since)]
        self.pending = [c for c in self.pending if c in self.since]

        # Over capacity (e.g. the car filled up): give back the latest pickups.
        self.excused = set()
        for e in cars:
            while self.evaluate(e, plans[e.id] + [Stop(f) for f in self.missing_drops(e, plans[e.id])])[0] == INF:
                picks = [s for s in plans[e.id] if is_pickup(s)]
                if not picks:
                    break
                plans[e.id].remove(picks[-1])
                self.pending.append((picks[-1].floor, picks[-1].dir))

        # Step 1a: a drop-off for every new car button, at the cheapest position in its own car
        # (the ones not inserted yet are excused from the "every rider is dropped off" rule).
        for e in cars:
            missing = sorted(self.missing_drops(e, plans[e.id]))
            for k, floor in enumerate(missing):
                self.excused = set(missing[k + 1:])
                ins = self.best_insertion(Stop(floor), [e], plans, {e.id: 0.0}, mode="ignore")
                plans[e.id] = ins[3] if ins else plans[e.id] + [Stop(floor)]
            self.excused = set()
        costs = {e.id: self.evaluate(e, plans[e.id])[0] for e in cars}

        # Step 1b: new hall calls in press order; the remaining budget is shared by them.
        order = sorted(set(self.pending), key=lambda c: (self.since[c], c))
        self.pending = []
        for k, (f, d) in enumerate(order):
            if prm.max_count is not None:
                self.limit = self.used + max(prm.max_count - self.used, 0) // (len(order) - k)
            ins = self.best_insertion(Stop(f, d), cars, plans, costs, mode="end")
            self.limit = prm.max_count
            if ins is None:
                self.pending.append((f, d))
                continue
            plans[ins[2]], costs[ins[2]] = ins[3], ins[4]

        # Step 2: local search (relocate, then exchange), keeping only improvements.
        by_id = {e.id: e for e in cars}
        for _ in range(prm.max_passes):
            if not self.budget_left():
                break
            improved = False
            movable = sorted((s, e.id) for e in cars for s in plans[e.id] if is_pickup(s))
            if prm.use_relocate:
                for s, _a in movable:
                    if not self.budget_left():
                        break
                    a = next(i for i, pl in plans.items() if s in pl)
                    base_a = [x for x in plans[a] if x != s]
                    cost_a = self.evaluate(by_id[a], base_a)[0]
                    if cost_a == INF:
                        continue
                    ins = self.best_insertion(s, cars, {**plans, a: base_a}, {**costs, a: cost_a})
                    if ins and (cost_a - costs[a]) + ins[0] < -prm.eps:
                        plans[a], costs[a] = base_a, cost_a
                        plans[ins[2]], costs[ins[2]] = ins[3], ins[4]
                        improved = True
            if prm.use_exchange:
                for x in range(len(movable)):
                    for y in range(x + 1, len(movable)):
                        if not self.budget_left():
                            break
                        s1, s2 = movable[x][0], movable[y][0]
                        a = next(i for i, pl in plans.items() if s1 in pl)
                        b = next(i for i, pl in plans.items() if s2 in pl)
                        if a == b:
                            continue
                        new_a = [s2 if v == s1 else v for v in plans[a]]
                        new_b = [s1 if v == s2 else v for v in plans[b]]
                        ja, jb = self.evaluate(by_id[a], new_a)[0], self.evaluate(by_id[b], new_b)[0]
                        if ja + jb - costs[a] - costs[b] < -prm.eps:
                            plans[a], plans[b], costs[a], costs[b] = new_a, new_b, ja, jb
                            improved = True
            if not improved:
                break

        # Step 3: parking floors for cars with nothing to do.
        parking = self.parking(cars, plans)
        for e in cars:
            if not plans[e.id] and parking.get(e.id) not in (None, e.floor):
                plans[e.id] = [Stop(parking[e.id], open=False)]
            elif not plans[e.id] and e.plan and not any(s.open for s in e.plan):
                plans[e.id] = list(e.plan)      # keep driving to the parking floor chosen earlier
            e.plan = plans[e.id]
        ctx.debug({"cost": sum(costs.values()), "pending": list(self.pending), "evaluations": self.used,
                   "parking": parking})

    def missing_drops(self, e, plan: List[Stop]) -> List[int]:
        return [f for f in self.shares[e.id] if not any(s.floor == f and s.open for s in plan)]

    # ------------------------------------------------------------------ parking
    def parking(self, cars, plans) -> Dict[int, int]:
        """Same rule as the original: move an idle car only if the expected waiting saved beats the energy."""
        prm, ctx = self.prm, self.ctx
        idle = [e for e in cars if not plans[e.id]]
        if not idle:
            return {}
        stay = {e.id: e.floor if e.floor is not None else round(e.position) for e in idle}
        recent = [f for t, f in self.history if ctx.time - prm.park_window <= t <= ctx.time]
        if not recent:
            return stay
        q = {f: recent.count(f) / len(recent) for f in set(recent)}
        t_floor = ctx.travel_time(1, 2)
        busy = []                                   # (time until free, floor where it ends)
        for e in cars:
            if plans[e.id]:
                end = e.route_times(plans[e.id])[-1]
                busy.append((end.depart - ctx.time, plans[e.id][-1].floor))

        def wait_next(xs):
            return sum(qf * min([abs(f - x) * t_floor for x in xs] + [te + abs(f - fe) * t_floor for te, fe in busy])
                       ** prm.p for f, qf in q.items())

        pos = dict(stay)

        def score(eid, x):
            xs = [pos[k] for k in pos if k != eid] + [x]
            move = 0.0 if x == stay[eid] else abs(x - stay[eid]) + prm.kappa
            return prm.alpha * wait_next(xs) + prm.gamma * move

        lo, hi = min(min(q), min(stay.values())), max(max(q), max(stay.values()))
        for _ in range(2 * len(idle)):
            changed = False
            for eid in pos:
                best_x, best = pos[eid], score(eid, pos[eid])
                if pos[eid] != stay[eid] and score(eid, stay[eid]) <= best + prm.eps:
                    best_x, best = stay[eid], score(eid, stay[eid])
                for x in range(lo, hi + 1):
                    sx = score(eid, x)
                    if sx < best - prm.eps:
                        best_x, best = x, sx
                if best_x != pos[eid]:
                    pos[eid], changed = best_x, True
            if not changed:
                break
        return pos


def score(ctx, e, plan: List[Stop], prm, since: Dict[Call, int], share: Dict[int, int]) -> Tuple[float, int]:
    """(J, door openings) of ``plan`` for car ``e``, without the feasibility checks. Also used by LookEarlyReversal.

    ``prm`` has alpha, beta, gamma, p and kappa; ``since`` is the press time of every lit hall call and ``share`` the
    riders getting off at each lit car button (``split_load``).
    """
    times = e.route_times(plan)
    now = ctx.time
    wait = ride = 0.0
    dropped = set()
    for s, t in zip(plan, times):
        eta = t.arrive - now
        if is_pickup(s):
            w = now - since.get((s.floor, s.dir), now)
            wait += (ctx.waiting(s.floor, s.dir) or 1) * max(w + eta, 0) ** prm.p    # camera; 1 without cameras
        if s.open and s.floor in share and s.floor not in dropped:
            dropped.add(s.floor)
            ride += share[s.floor] * eta
    dist, stops = distance(e, plan)
    return prm.alpha * wait + prm.beta * ride + prm.gamma * (dist + prm.kappa * stops), stops


def distance(e, plan: List[Stop]) -> Tuple[float, int]:
    """Floors travelled and door openings along ``plan``."""
    pos, dist, stops = e.position, 0.0, 0
    for i, s in enumerate(plan):
        if i == 0 and e.motion and not e.can_stop_at(s.floor):
            turn = e.next_stoppable_floor()
            dist += abs(turn - pos)
            pos = turn
        dist += abs(s.floor - pos)
        if s.open and (i == 0 or plan[i - 1].floor != s.floor):
            stops += 1
        pos = s.floor
    return dist, stops


def split_load(e) -> Dict[int, int]:
    """The car's load spread over its lit car buttons (the simulator does not say who goes where)."""
    floors = sorted(e.car_calls)
    k = len(floors)
    return {f: max(e.load // k + (1 if j < e.load % k else 0), 1) for j, f in enumerate(floors)}
