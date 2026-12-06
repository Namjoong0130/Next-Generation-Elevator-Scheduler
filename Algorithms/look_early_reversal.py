"""LOOK with cost-based early reversal (Our Algorithm 2).

Owner: Junho. Ported to the shared interface in Algorithms/README.md.

Every car runs LOOK: it keeps its direction while it has stops ahead, boards
only calls going its way, and reverses at the last stop. When a new call
arrives, each car forecasts its future passenger-seconds (waiting + ride_weight
* riding) with and without the call, and the call goes to the car with the
smallest increase. A car heading away from the call may instead reverse early
and fetch it directly (boarding only that call on the way): this is chosen
when it picks the call up sooner and is still cheapest after adding
reversal_penalty.

Entry point: plan(obs, params) -> dict (see Algorithms/README.md).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional

Entry = tuple[str, int]  # ("P" | "D", request id)


def sign(value: float) -> int:
    return (value > 0) - (value < 0)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    num_floors: int
    capacity: int
    t_floor: float  # seconds per floor (original: travel)
    t_stop: float  # seconds per stop (original: dwell)
    destination_known: bool


@dataclass(frozen=True)
class Params:
    ride_weight: float = 1.0
    reversal_penalty: float = 60.0
    max_steps: int = 200000  # safety bound on one forecast


@dataclass(frozen=True)
class Request:
    id: int
    source: int
    destination: Optional[int]  # None while unknown
    people: int

    @property
    def direction(self) -> int:
        # ASSUMPTION: a call with an unknown destination has direction 0 and
        # may board a car going either way.
        if self.destination is None:
            return 0
        return sign(self.destination - self.source)


@dataclass
class Car:
    floor: int
    direction: int = 0
    next_floor: Optional[int] = None
    ready_at: float = 0.0
    waiting: list[Request] = field(default_factory=list)
    riding: list[Request] = field(default_factory=list)
    reversal_target: Optional[int] = None

    @property
    def active(self) -> bool:
        # ASSUMPTION: riders with an unknown destination keep their seats
        # (capacity) but give the car no stop, so they do not keep it active.
        return bool(self.waiting) or any(r.destination is not None for r in self.riding)

    def snapshot(self) -> "Car":
        return replace(self, waiting=self.waiting.copy(), riding=self.riding.copy())

    def arrive(self, now: float) -> None:
        if self.next_floor is not None and now >= self.ready_at:
            self.floor = self.next_floor
            self.next_floor = None


@dataclass(frozen=True)
class Candidate:
    car: int
    reverse: bool
    pickup: float
    cost: float


def headcount(requests) -> int:
    return sum(r.people for r in requests)


def _matches(request: Request, travel: int) -> bool:
    return request.direction == travel or request.direction == 0


# ---------------------------------------------------------------------------
# LOOK movement rule and forecast
# ---------------------------------------------------------------------------


def advance(car: Car, now: float, cfg: Config):
    """Process a floor and return (boarded, dropped), or None for an infeasible route."""
    car.arrive(now)
    if now < car.ready_at:
        return [], []

    floor = car.floor
    dropped = [r for r in car.riding if r.destination == floor]
    car.riding = [r for r in car.riding if r.destination != floor]
    free = cfg.capacity - headcount(car.riding)
    target = next((r for r in car.waiting if r.id == car.reversal_target), None)
    travel = car.direction
    stops = [r.destination for r in car.riding if r.destination is not None]
    stops += [r.source for r in car.waiting]

    if target is not None:
        travel = sign(target.source - floor) or target.direction
        if floor == target.source and free < target.people:
            return None
    elif travel:
        can_board = any(r.source == floor and _matches(r, travel) and r.people <= free
                        for r in car.waiting)
        if not can_board and not any((stop - floor) * travel > 0 for stop in stops):
            travel = -travel
    elif car.waiting:
        first = car.waiting[0]
        travel = sign(first.source - floor) or first.direction
    elif stops:
        # ASSUMPTION: a car with riders but no direction heads to the first
        # rider's destination (the original never reached this state).
        travel = sign(stops[0] - floor)

    boarded, waiting = [], []
    for request in car.waiting:
        if (request.source == floor and _matches(request, travel) and request.people <= free
                and (target is None or request.id == target.id)):
            free -= request.people
            boarded.append(request)
            car.riding.append(request)
            if request.id == car.reversal_target:
                car.reversal_target = None
        else:
            waiting.append(request)
    car.waiting = waiting
    car.direction = travel

    if boarded or dropped:
        car.ready_at = now + cfg.t_stop
    elif not car.active:
        car.direction = 0
    else:
        if target is None and not any((stop - floor) * travel > 0 for stop in stops):
            travel = -travel
        if not travel:
            return None
        car.direction = travel
        car.next_floor = floor + travel
        car.ready_at = now + cfg.t_floor

    return boarded, dropped


def forecast(car: Car, now: float, cfg: Config, prm: Params,
             request_id: Optional[int] = None):
    """Simulate known calls only.

    Returns (cost, pickup time of request_id, stop entries in order), where
    cost = waiting person-seconds + ride_weight * riding person-seconds, or
    None if the route is infeasible.
    """
    car = car.snapshot()
    wait = ride = 0.0
    pickup: Optional[float] = None
    events: list[Entry] = []
    steps = idle = 0
    # A LOOK car passes every floor within two sweeps; no board or drop in that
    # time means some call can never board (e.g. seats held by riders whose
    # destination is unknown).
    idle_limit = 2 * cfg.num_floors + 10
    while car.active:
        steps += 1
        if steps > prm.max_steps:
            return None
        result = advance(car, now, cfg)
        if result is None:
            return None
        boarded, dropped = result
        events += [("D", r.id) for r in dropped] + [("P", r.id) for r in boarded]
        if boarded or dropped:
            idle = 0
        else:
            idle += 1
            if idle > idle_limit:
                return None
        if any(r.id == request_id for r in boarded):
            pickup = now
        if not car.active:
            break

        elapsed = car.ready_at - now
        if elapsed <= 0:
            return None
        wait += headcount(car.waiting) * elapsed
        ride += headcount(car.riding) * elapsed
        now = car.ready_at
    return wait + prm.ride_weight * ride, pickup, events


def dispatch(cars: list[Car], request: Request, now: float, cfg: Config,
             prm: Params) -> Optional[Candidate]:
    """Assign request to the cheapest car (or early reversal); None if no car can take it."""
    candidates = []
    for index, car in enumerate(cars):
        baseline = forecast(car, now, cfg, prm, request.id)
        proposal = car.snapshot()
        proposal.waiting.append(request)
        normal = forecast(proposal, now, cfg, prm, request.id)
        if baseline is None or normal is None or normal[1] is None:
            continue
        candidates.append(Candidate(index, False, normal[1], normal[0] - baseline[0]))

        boundary = car.next_floor if car.next_floor is not None else car.floor
        target_direction = sign(request.source - boundary) or request.direction
        if car.reversal_target is not None or not car.direction or target_direction != -car.direction:
            continue
        proposal.reversal_target = request.id
        turned = forecast(proposal, now, cfg, prm, request.id)
        if turned is not None and turned[1] is not None and turned[1] < normal[1]:
            cost = turned[0] - baseline[0] + prm.reversal_penalty
            candidates.append(Candidate(index, True, turned[1], cost))

    if not candidates:
        return None
    # Equal-cost plans favor normal LOOK, then earlier pickup and lower car index.
    candidates.sort(key=lambda c: (c.cost, c.reverse, c.pickup, c.car))
    chosen = candidates[0]
    car = cars[chosen.car]
    car.waiting.append(request)
    if chosen.reverse:
        car.reversal_target = request.id
    return chosen


# ---------------------------------------------------------------------------
# Rebuilding the cars from obs
# ---------------------------------------------------------------------------


def _floor_of(kind: str, req: Optional[Request]) -> Optional[int]:
    if req is None:
        return None
    return req.source if kind == "P" else req.destination


def _first_floor(events: list[Entry], reqs: dict[int, Request]) -> Optional[int]:
    for kind, rid in events:
        f = _floor_of(kind, reqs.get(rid))
        if f is not None:
            return f
    return None


def _head_direction(head: list[Entry], floor: int, reqs: dict[int, Request]) -> int:
    """Direction of travel implied by the input plan.

    Entries on the current floor are served here: a pickup among them shows
    the direction the car leaves in; otherwise the first entry on another
    floor gives it.
    """
    for kind, rid in head:
        f = _floor_of(kind, reqs[rid])
        assert f is not None
        if f != floor:
            return sign(f - floor)
        if kind == "P":
            return reqs[rid].direction
    return 0


def plan(obs: dict, params: Optional[dict] = None) -> dict:
    """Return the stop plan of every elevator.

    The cars are rebuilt from obs on every call (the function keeps no state):
      * floor: the locked stop's floor, otherwise the nearest floor to pos;
      * riders: on-board requests of the car, plus requests whose locked P is
        being served now; requests whose locked D is being served have left;
      * assigned calls: waiting requests with an unlocked P in the car's plan;
      * direction: toward the first unlocked entry of the input plan;
      * early reversal: if the input plan starts with a pickup that plain LOOK
        would not serve first, or the car heads for it with a rider's
        destination behind, the car is still fetching it.
    Unassigned waiting requests are then dispatched in order of call time, and
    each car's plan is the stop order of its LOOK forecast, after its locked
    entries.
    """
    prm = Params(**(params or {}))
    c = obs["config"]
    cfg = Config(int(c["num_floors"]), int(c["capacity"]), float(c["t_floor"]),
                 float(c["t_stop"]), bool(c["destination_known"]))
    now = float(obs["now"])

    reqs: dict[int, Request] = {}
    call_time: dict[int, float] = {}
    waiting_ids: list[int] = []
    for r in obs.get("waiting", []):
        rid = int(r["id"])
        d = r.get("d")
        dest = int(d) if (d is not None and cfg.destination_known) else None
        reqs[rid] = Request(rid, int(r["s"]), dest, int(r["n"]))
        call_time[rid] = float(r["t"])
        waiting_ids.append(rid)
    onboard_of: dict[int, list[Request]] = {}
    for r in obs.get("onboard", []):
        rid = int(r["id"])
        # The pickup floor of an on-board request is not needed: use d.
        req = Request(rid, int(r["d"]), int(r["d"]), int(r["n"]))
        reqs[rid] = req
        onboard_of.setdefault(int(r["elevator"]), []).append(req)
    waiting_set = set(waiting_ids)

    def by_call(rid: int) -> tuple[float, int]:
        return call_time[rid], rid

    eids: list[int] = []
    cars: list[Car] = []
    prefixes: list[list[Entry]] = []
    heads: list[list[Entry]] = []
    claimed: set[int] = set()
    for e in sorted(obs["elevators"], key=lambda x: int(x["id"])):
        eid = int(e["id"])
        raw = [(str(k), int(rid)) for k, rid in e.get("plan", [])]
        locked = min(int(e.get("locked", 0)), len(raw))
        prefix, rest = raw[:locked], raw[locked:]

        locked_floor = _first_floor(prefix, reqs)
        dropping = {rid for k, rid in prefix if k == "D"}
        boarding = [rid for k, rid in prefix if k == "P" and rid in waiting_set]
        riding = [r for r in onboard_of.get(eid, []) if r.id not in dropping]
        for rid in boarding:
            claimed.add(rid)
            riding.append(reqs[rid])

        assigned = []
        for k, rid in rest:
            if k == "P" and rid in waiting_set and rid not in claimed:
                claimed.add(rid)
                assigned.append(rid)
        assigned.sort(key=by_call)

        head = [(k, rid) for k, rid in rest
                if (k == "P" and rid in waiting_set and rid in assigned)
                or (k == "D" and any(r.id == rid for r in riding))]
        pos = float(e["pos"])
        busy = max(float(e.get("busy_until", now)), now)
        if locked_floor is not None:
            floor, ready = locked_floor, busy
        elif pos != int(pos) and head:
            # A car between floors is moving toward its plan head; it cannot
            # stop before the next floor in that direction.
            hf = _floor_of(head[0][0], reqs[head[0][1]])
            assert hf is not None
            floor = int(pos) + 1 if hf > pos else int(pos)
            ready = busy + abs(floor - pos) * cfg.t_floor
        else:
            # ASSUMPTION: an idle car between floors settles at the nearest one.
            floor = int(pos + 0.5)
            ready = busy + abs(floor - pos) * cfg.t_floor

        car = Car(floor, ready_at=ready, riding=riding,
                  waiting=[reqs[rid] for rid in assigned])
        if head and pos != int(pos) and locked_floor is None:
            hf = _floor_of(head[0][0], reqs[head[0][1]])
            assert hf is not None
            car.direction = sign(hf - pos)
        elif head:
            car.direction = _head_direction(head, floor, reqs)
        elif car.riding:
            dests = [r.destination for r in car.riding if r.destination is not None]
            car.direction = sign(dests[0] - floor) if dests else 0
        eids.append(eid)
        cars.append(car)
        prefixes.append(prefix)
        heads.append(head)

    # Infer an early reversal still in progress from the input plan, which is
    # the stop order this function returned last time:
    #   * under plain LOOK every rider's destination lies ahead in the
    #     direction of travel, so a car heading for a pickup with a rider's
    #     destination behind it is reversing early;
    #   * so is a car whose plan starts with a pickup that plain LOOK would
    #     not serve first.
    # ASSUMPTION: when plain LOOK would take the same route, the car is taken
    # to be running plain LOOK (the plan cannot tell the two apart).
    for car, head in zip(cars, heads):
        if not head or head[0][0] != "P":
            continue
        target = reqs[head[0][1]]
        toward = sign(target.source - car.floor) or target.direction
        behind = any(r.destination is not None and (r.destination - car.floor) * toward < 0
                     for r in car.riding)
        if behind:
            car.reversal_target = target.id
            continue
        normal = forecast(car, now, cfg, prm)
        if normal is not None and _first_floor(normal[2], reqs) != target.source:
            car.reversal_target = target.id

    # Cars whose rebuilt state cannot be served give their calls back.
    pending = [rid for rid in waiting_ids if rid not in claimed]
    for car in cars:
        if forecast(car, now, cfg, prm) is not None:
            continue
        car.reversal_target = None
        if forecast(car, now, cfg, prm) is not None:
            continue
        # ASSUMPTION: assigned calls of an infeasible car are dispatched again.
        pending += [r.id for r in car.waiting]
        car.waiting = []

    unassigned: list[int] = []
    for rid in sorted(set(pending), key=by_call):
        req = reqs[rid]
        if req.people > cfg.capacity or dispatch(cars, req, now, cfg, prm) is None:
            unassigned.append(rid)

    plans: dict[str, list[list]] = {}
    cost = 0.0
    reversal: dict[str, int] = {}
    for eid, car, prefix in zip(eids, cars, prefixes):
        result = forecast(car, now, cfg, prm)
        assert result is not None
        cost += result[0]
        plans[str(eid)] = [[k, rid] for k, rid in prefix + result[2]]
        if car.reversal_target is not None:
            reversal[str(eid)] = car.reversal_target
    return {
        "plans": plans,
        "unassigned": sorted(unassigned),
        "cost": cost,
        "reversal_targets": reversal,
    }
