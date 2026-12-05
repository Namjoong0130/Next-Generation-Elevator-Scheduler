"""Elevator dispatch: cheapest insertion followed by relocate/exchange local search.

Single entry point::

    plan(obs: dict, params: dict | None = None) -> dict

The function is pure and stateless, deterministic, and uses only the standard
library. See ``evaluate_plan`` for the score function J and ``_parking`` for the
idle-elevator parking rule.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

INF = math.inf  # score of an infeasible plan: it is never chosen

Entry = tuple[str, int]  # ("P" | "D", request id)
Plan = tuple[Entry, ...]


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Config:
    num_floors: int
    capacity: int
    t_floor: float
    t_stop: float
    destination_known: bool


@dataclass(frozen=True)
class Params:
    # Weights alpha/beta/gamma are hyperparameters: set by the user or tuned
    # separately (e.g. against reinforcement-learning results). Defaults 1/3 each.
    alpha: float = 1 / 3
    beta: float = 1 / 3
    gamma: float = 1 / 3
    p: float = 2.0
    kappa: float = 5.0
    park_window: float = 3600.0  # seconds of call history used for parking
    use_relocate: bool = True
    use_exchange: bool = True
    max_passes: int = 10
    # Upper bound on plan evaluations per call of plan(); None = no limit.
    # When it is reached, the search stops and the best plans found so far are
    # returned (see plan()).
    max_count: Optional[int] = 20000
    eps: float = 1e-9


@dataclass(frozen=True)
class Request:
    id: int
    n: int
    s: Optional[int]  # pickup floor (None for on-board requests)
    d: Optional[int]  # destination floor (None while unknown)
    t: Optional[float]  # call time (None for on-board requests)
    onboard: bool
    elevator: Optional[int]  # elevator carrying it (on-board requests only)


@dataclass(frozen=True)
class Elevator:
    id: int
    pos: float
    load: int
    locked: int
    busy_until: float


@dataclass
class Budget:
    """Counts plan evaluations against Params.max_count (one per plan() call)."""

    limit: Optional[int]
    used: int = 0

    def left(self) -> bool:
        return self.limit is None or self.used < self.limit


@dataclass(frozen=True)
class Context:
    now: float
    cfg: Config
    prm: Params
    reqs: dict[int, Request]
    elevs: dict[int, Elevator]
    onboard_of: dict[int, tuple[int, ...]]  # elevator id -> on-board request ids
    budget: Budget


@dataclass(frozen=True)
class Insertion:
    delta: float  # J_e(new) - J_e(base)
    stops: int  # stops of the new plan (tie-break)
    eid: int
    plan: Plan
    cost: float  # J_e(new)


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _locked_count(e: Elevator, plan: Plan) -> int:
    return min(e.locked, len(plan))


def evaluate_plan(
    ctx: Context, e: Elevator, plan: Plan, excused: frozenset[int] = frozenset()
) -> tuple[float, int]:
    """Return (J_e, S) for one elevator's plan; J_e = +inf if it is infeasible.

    Simulation (arrival times are relative to ``now``):
      * Start time t0 = max(busy_until - now, 0). Start position = ``pos``, or, if
        locked > 0, the floor of the locked stop.
      * Travel between entries takes |delta floor| * t_floor. A consecutive run of
        entries on the same floor is one stop: all entries of the run share one
        arrival time and t_stop is added once after the run.

    Score:
        J_e = alpha * WAIT + beta * RIDE + gamma * (D + kappa * S)

        WAIT = sum over waiting requests with a P entry of  n * (w + ETA)^p,
               w = now - t_request, ETA = arrival time at the P entry
        RIDE = sum over on-board requests of  n * arrival(D)
               (remaining ride time of passengers already in the car)
        D    = total floors traveled along the plan from the start position
        S    = number of stops (merged same-floor runs)

    Feasibility (otherwise J_e = +inf, so the plan is never chosen):
      * every on-board request of this elevator has a D entry (ids in
        ``excused`` are temporarily exempt while missing D entries are inserted);
      * each request has at most one P and one D; if both exist, P comes first;
      * the simulated load (P adds n, D subtracts n) never exceeds capacity. A
        request with a P and no D (unknown-destination mode) keeps its load
        until the end of the plan.
    """
    cfg, prm, now = ctx.cfg, ctx.prm, ctx.now
    ctx.budget.used += 1
    L = len(plan)
    locked = _locked_count(e, plan)

    # --- structural feasibility and floors ---
    floors: list[Optional[int]] = []
    p_idx: dict[int, int] = {}
    d_idx: dict[int, int] = {}
    for i, (kind, rid) in enumerate(plan):
        req = ctx.reqs.get(rid)
        if req is None:
            # ASSUMPTION: a locked entry whose request is no longer in
            # waiting/onboard (e.g. the passenger just left) is kept but
            # ignored: no floor, no load, no cost.
            if i < locked:
                floors.append(None)
                continue
            return INF, 0
        if kind == "P":
            if rid in p_idx:
                return INF, 0
            # ASSUMPTION: a P entry of an on-board request is allowed only inside
            # the locked prefix (boarding in progress); it adds no load and no WAIT.
            if req.onboard and i >= locked:
                return INF, 0
            if req.s is None:
                return INF, 0
            p_idx[rid] = i
            floors.append(req.s)
        elif kind == "D":
            if rid in d_idx or req.d is None:
                return INF, 0
            if req.onboard:
                if req.elevator != e.id:
                    return INF, 0
            elif rid not in p_idx:
                return INF, 0
            d_idx[rid] = i
            floors.append(req.d)
        else:
            return INF, 0
    for rid in ctx.onboard_of.get(e.id, ()):
        if rid not in d_idx and rid not in excused:
            return INF, 0
    if cfg.destination_known:
        # ASSUMPTION: with known destinations a waiting request with a P must
        # also have its D in the same plan (only exempt while being repaired).
        for rid in p_idx:
            req = ctx.reqs[rid]
            if not req.onboard and rid not in d_idx and rid not in excused:
                return INF, 0

    # --- load ---
    if not _capacity_ok(ctx, e, plan):
        return INF, 0

    arr, dist, stops, _, _ = _simulate(ctx, e, floors, locked)

    # --- costs ---
    wait = 0.0
    for rid, i in p_idx.items():
        req = ctx.reqs[rid]
        if req.onboard:
            continue
        w = now - (req.t if req.t is not None else now)
        # ASSUMPTION: negative bases (call time in the future) are clamped to 0.
        wait += req.n * max(w + arr[i], 0.0) ** prm.p
    ride = 0.0
    for rid, i in d_idx.items():
        req = ctx.reqs[rid]
        if req.onboard:
            ride += req.n * arr[i]

    J = prm.alpha * wait + prm.beta * ride + prm.gamma * (dist + prm.kappa * stops)
    return J, stops


def _simulate(
    ctx: Context, e: Elevator, floors: list[Optional[int]], locked: int
) -> tuple[list[float], float, int, float, float]:
    """Arrival time of every entry, distance, stops, end time and end floor."""
    cfg = ctx.cfg
    L = len(floors)
    arr = [0.0] * L
    t = max(e.busy_until - ctx.now, 0.0)
    if locked > 0:
        # ASSUMPTION: locked entries are being served now (ETA 0); their dwell is
        # already included in t0, and they count as one stop. Unlocked entries on
        # the same floor right after them form a new stop (doors reopen).
        known_floors = [f for f in floors[:locked] if f is not None]
        pos: float = float(known_floors[0]) if known_floors else float(e.pos)
        stops = 1
    else:
        pos = float(e.pos)
        stops = 0
    dist = 0.0
    i = locked
    while i < L:
        f = floors[i]
        assert f is not None
        disp = abs(f - pos)
        dist += disp
        t += disp * cfg.t_floor
        pos = float(f)
        j = i
        while j < L and floors[j] == f:
            arr[j] = t
            j += 1
        t += cfg.t_stop
        stops += 1
        i = j
    return arr, dist, stops, t, pos


def _floors(ctx: Context, plan: Plan) -> list[Optional[int]]:
    out: list[Optional[int]] = []
    for kind, rid in plan:
        req = ctx.reqs.get(rid)
        out.append(None if req is None else (req.s if kind == "P" else req.d))
    return out


def _capacity_ok(ctx: Context, e: Elevator, plan: Plan) -> bool:
    load = e.load
    for kind, rid in plan:
        req = ctx.reqs.get(rid)
        if req is None:  # stale locked entry, see evaluate_plan
            continue
        if kind == "P":
            if not req.onboard:
                load += req.n
                if load > ctx.cfg.capacity:
                    return False
        else:
            load -= req.n
    return True


# ---------------------------------------------------------------------------
# Moves
# ---------------------------------------------------------------------------


def _better(a: Insertion, b: Optional[Insertion], eps: float) -> bool:
    """Smaller delta; ties (within eps): fewer stops, then lower elevator id."""
    if b is None:
        return True
    if a.delta < b.delta - eps:
        return True
    if a.delta > b.delta + eps:
        return False
    return (a.stops, a.eid) < (b.stops, b.eid)


def _end_plan(rid: int, base: Plan, kind: str) -> Plan:
    """The plan with request rid appended at the end of base."""
    return base + tuple((k, rid) for k in kind)


def _candidate_plans(rid: int, e: Elevator, base: Plan, kind: str):
    """Yield every plan obtained by inserting request rid into base, except
    the end-of-plan one (see _end_plan).

    kind "PD": P at slot i and D at slot j (i <= j, in base indices, D after P).
    kind "P":  P only at slot i.  kind "D": D only at slot i.
    All slots are >= the elevator's locked count.
    """
    lo = _locked_count(e, base)
    L = len(base)
    P: Entry = ("P", rid)
    D: Entry = ("D", rid)
    if kind == "PD":
        for i in range(lo, L + 1):
            for j in range(i, L + 1):
                if i == j == L:
                    continue
                yield base[:i] + (P,) + base[i:j] + (D,) + base[j:]
    else:
        ent = P if kind == "P" else D
        for i in range(lo, L):
            yield base[:i] + (ent,) + base[i:]


def _best_insertion(
    ctx: Context,
    rid: int,
    kind: str,
    plans: dict[int, Plan],
    costs: dict[int, float],
    eids: list[int],
    excused: frozenset[int] = frozenset(),
    budget: str = "strict",
) -> Optional[Insertion]:
    """Best feasible insertion of rid, among the candidates the budget allows.

    Candidates are tried in this order: the end-of-plan slot of every elevator,
    then all other slots, elevator by elevator. ``budget``:
      "strict": stop as soon as the evaluation budget is used up;
      "end":    always try the end slots, then stop when the budget is used up
                (new calls always get a chance to be assigned);
      "ignore": try everything (mandatory D entries of on-board requests).
    """
    best: Optional[Insertion] = None

    def can_go() -> bool:
        return budget == "ignore" or ctx.budget.left()

    def consider(eid: int, cand: Plan) -> None:
        nonlocal best
        J, S = evaluate_plan(ctx, ctx.elevs[eid], cand, excused)
        if J == INF:
            return
        ins = Insertion(J - costs[eid], S, eid, cand, J)
        if _better(ins, best, ctx.prm.eps):
            best = ins

    for eid in eids:
        if budget == "strict" and not can_go():
            return best
        consider(eid, _end_plan(rid, plans[eid], kind))
    for eid in eids:
        for cand in _candidate_plans(rid, ctx.elevs[eid], plans[eid], kind):
            if not can_go():
                return best
            consider(eid, cand)
    return best


def _remove(plan: Plan, rid: int) -> Plan:
    return tuple(en for en in plan if en[1] != rid)


def _insert_kind(ctx: Context) -> str:
    return "PD" if ctx.cfg.destination_known else "P"


# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------


def _build_context(obs: dict, params: Optional[dict]) -> Context:
    c = obs["config"]
    cfg = Config(
        num_floors=int(c["num_floors"]),
        capacity=int(c["capacity"]),
        t_floor=float(c["t_floor"]),
        t_stop=float(c["t_stop"]),
        destination_known=bool(c["destination_known"]),
    )
    prm = Params(**(params or {}))
    reqs: dict[int, Request] = {}
    onboard_of: dict[int, list[int]] = {}
    for r in obs.get("onboard", []):
        rid = int(r["id"])
        reqs[rid] = Request(rid, int(r["n"]), None, int(r["d"]), None, True, int(r["elevator"]))
        onboard_of.setdefault(int(r["elevator"]), []).append(rid)
    for r in obs.get("waiting", []):
        rid = int(r["id"])
        d = r.get("d")
        # ASSUMPTION: in unknown-destination mode any d given for a waiting
        # request is ignored (treated as null).
        d_val = int(d) if (d is not None and cfg.destination_known) else None
        reqs[rid] = Request(rid, int(r["n"]), int(r["s"]), d_val, float(r["t"]), False, None)
    elevs = {
        int(e["id"]): Elevator(
            int(e["id"]),
            float(e["pos"]),
            int(e["load"]),
            int(e.get("locked", 0)),
            float(e.get("busy_until", obs["now"])),
        )
        for e in obs["elevators"]
    }
    return Context(
        float(obs["now"]),
        cfg,
        prm,
        reqs,
        elevs,
        {k: tuple(sorted(v)) for k, v in onboard_of.items()},
        Budget(prm.max_count),
    )


def _sanitize(
    ctx: Context, raw_plans: dict[int, list]
) -> tuple[dict[int, Plan], list[int], list[int]]:
    """Clean input plans.

    Returns (plans, waiting ids to (re)insert, ids needing a D entry).
    """
    known = ctx.cfg.destination_known
    plans: dict[int, Plan] = {}
    seen: set[Entry] = set()
    for eid in sorted(ctx.elevs):
        e = ctx.elevs[eid]
        raw = [(str(k), int(r)) for k, r in raw_plans.get(eid, [])]
        locked = raw[: e.locked]  # locked entries are kept verbatim
        seen.update(locked)
        rest: list[Entry] = []
        for en in raw[e.locked :]:
            kind, rid = en
            req = ctx.reqs.get(rid)
            # ASSUMPTION: unlocked entries that refer to unknown ids, P entries of
            # on-board requests, D entries of on-board requests in another
            # elevator, D entries without a known floor, and duplicates (first
            # occurrence wins) are dropped.
            if req is None or en in seen:
                continue
            if kind == "P" and req.onboard:
                continue
            if kind == "D" and (req.d is None or (req.onboard and req.elevator != eid)):
                continue
            seen.add(en)
            rest.append(en)
        plans[eid] = tuple(locked) + tuple(rest)

    pending: list[int] = []
    missing_d: list[int] = []
    for rid in sorted(ctx.reqs):
        req = ctx.reqs[rid]
        if req.onboard:
            eid = req.elevator
            if eid in plans and ("D", rid) not in plans[eid]:
                missing_d.append(rid)
            continue
        where_p = [eid for eid, pl in plans.items() if ("P", rid) in pl]
        where_d = [eid for eid, pl in plans.items() if ("D", rid) in pl]
        if not where_p:
            for eid in where_d:  # D without P: drop
                plans[eid] = _remove(plans[eid], rid)
            pending.append(rid)
            continue
        eid = where_p[0]
        pl = plans[eid]
        pi = pl.index(("P", rid))
        p_locked = pi < _locked_count(ctx.elevs[eid], pl)
        ok = True
        if known:
            if where_d != [eid] or pl.index(("D", rid)) < pi:
                ok = False
        elif where_d:
            ok = False
        if ok:
            continue
        if p_locked:
            # ASSUMPTION: a locked P cannot move; drop a misplaced D and insert a
            # new D in the same elevator (known-destination mode only).
            for e2 in where_d:
                plans[e2] = tuple(
                    en for k, en in enumerate(plans[e2])
                    if not (en == ("D", rid) and k >= _locked_count(ctx.elevs[e2], plans[e2]))
                )
            if known:
                missing_d.append(rid)
        else:
            for e2 in set(where_p) | set(where_d):
                plans[e2] = _remove(plans[e2], rid)
            pending.append(rid)
    return plans, pending, missing_d


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def plan(obs: dict, params: Optional[dict] = None) -> dict:
    """Return improved stop plans for every elevator.

    Optional input: obs["history"] = [{"t": call time, "s": floor, "n": people}, ...]
    (past calls, used only for parking statistics).

    Output: {"plans": {"<elevator id>": [[kind, id], ...]}, "cost": J,
             "unassigned": [waiting ids that fit in no plan],
             "parking": {"<idle elevator id>": floor to wait at},
             "evaluations": plan evaluations used,
             "budget_exhausted": True if max_count was reached}
    """
    ctx = _build_context(obs, params)
    prm = ctx.prm
    eids = sorted(ctx.elevs)
    raw_plans = {int(e["id"]): e.get("plan", []) for e in obs["elevators"]}
    plans, pending, missing_d = _sanitize(ctx, raw_plans)

    # ASSUMPTION: if a (cleaned) input plan is over capacity, movable requests
    # are removed from it, latest P first, and offered again in step 1.
    for eid in eids:
        e = ctx.elevs[eid]
        while not _capacity_ok(ctx, e, plans[eid]):
            lo = _locked_count(e, plans[eid])
            movable = [rid for k, (kind, rid) in enumerate(plans[eid])
                       if kind == "P" and k >= lo]
            if not movable:
                break
            rid = movable[-1]
            plans[eid] = _remove(plans[eid], rid)
            pending.append(rid)

    # Step 1a: missing D entries (on-board requests, and locked P without D).
    # ASSUMPTION: done before waiting insertions, in id order, only in the
    # elevator that holds the request; the not-yet-inserted ones are exempt from
    # the "must have a D" rule meanwhile.
    remaining = set(missing_d)
    for rid in sorted(missing_d):
        req = ctx.reqs[rid]
        if req.onboard:
            eid = req.elevator
        else:
            eid = next(k for k, pl in plans.items() if ("P", rid) in pl)
        remaining.discard(rid)
        ex = frozenset(remaining)
        zero = {eid: 0.0}  # one elevator: ranking by J(new) equals ranking by delta
        ins = _best_insertion(ctx, rid, "D", plans, zero, [eid], ex, budget="ignore")
        if ins is None:
            raise ValueError(f"cannot insert D entry for request {rid}")
        plans[eid] = ins.plan

    costs: dict[int, float] = {}
    for eid in eids:
        J, _ = evaluate_plan(ctx, ctx.elevs[eid], plans[eid])
        if J == INF:
            # ASSUMPTION: only reachable with inconsistent locked input.
            raise ValueError(f"plan of elevator {eid} cannot be made feasible")
        costs[eid] = J

    # Step 1b: insert unassigned waiting requests in order of call time.
    kind = _insert_kind(ctx)
    unassigned: list[int] = []
    order = sorted(set(pending), key=lambda r: (ctx.reqs[r].t, r))
    overall = ctx.budget.limit
    for k, rid in enumerate(order):
        # The remaining budget is shared evenly by the calls still to insert,
        # so early calls cannot use it all up.
        if overall is not None:
            share = max(overall - ctx.budget.used, 0) // (len(order) - k)
            ctx.budget.limit = ctx.budget.used + share
        # ASSUMPTION: when a call's share is used up, it is placed at the best
        # slot found so far (the end-of-plan slots are always tried); if none
        # is feasible it stays unassigned this time and is offered again at the
        # next call of plan().
        ins = _best_insertion(ctx, rid, kind, plans, costs, eids, budget="end")
        ctx.budget.limit = overall
        if ins is None:
            unassigned.append(rid)
            continue
        plans[ins.eid] = ins.plan
        costs[ins.eid] = ins.cost

    # Step 2: local search. As in the design document, every improving move
    # (J drops by more than eps) is applied immediately; a pass runs all
    # relocates, then all exchanges, and passes repeat until one finds no
    # improvement or max_passes is reached. The search also stops as soon as
    # the evaluation budget (max_count) is used up; the plans are then the best
    # found so far (always feasible, since only improvements are accepted).
    for _ in range(prm.max_passes):
        if not ctx.budget.left():
            break
        improved = False
        movable = _movable(ctx, plans, eids)

        if prm.use_relocate:
            for rid in movable:
                if not ctx.budget.left():
                    break
                a = _locate(plans, rid)
                base_a = _remove(plans[a], rid)
                cost_a, _ = evaluate_plan(ctx, ctx.elevs[a], base_a)
                if cost_a == INF:
                    continue
                tmp_plans = dict(plans)
                tmp_plans[a] = base_a
                tmp_costs = dict(costs)
                tmp_costs[a] = cost_a
                ins = _best_insertion(ctx, rid, kind, tmp_plans, tmp_costs, eids)
                if ins is None:
                    continue
                if (cost_a - costs[a]) + ins.delta < -prm.eps:
                    plans[a], costs[a] = base_a, cost_a
                    plans[ins.eid], costs[ins.eid] = ins.plan, ins.cost
                    improved = True

        if prm.use_exchange:
            for x in range(len(movable)):
                if not ctx.budget.left():
                    break
                for y in range(x + 1, len(movable)):
                    if not ctx.budget.left():
                        break
                    r1, r2 = movable[x], movable[y]
                    a, b = _locate(plans, r1), _locate(plans, r2)
                    if a == b:
                        continue
                    # ASSUMPTION: only requests with the same entry kinds
                    # (both P+D, or both P only) can be exchanged.
                    if _kinds(plans[a], r1) != _kinds(plans[b], r2):
                        continue
                    new_a = _swap_ids(plans[a], r1, r2)
                    new_b = _swap_ids(plans[b], r2, r1)
                    ja, _ = evaluate_plan(ctx, ctx.elevs[a], new_a)
                    jb, _ = evaluate_plan(ctx, ctx.elevs[b], new_b)
                    if ja == INF or jb == INF:
                        continue
                    if ja + jb - costs[a] - costs[b] < -prm.eps:
                        plans[a], costs[a] = new_a, ja
                        plans[b], costs[b] = new_b, jb
                        improved = True

        if not improved:
            break

    # Step 3: parking floor for every elevator left with an empty plan.
    parking = _parking(ctx, plans, eids, obs.get("history", []))

    return {
        "plans": {str(eid): [[k, r] for k, r in plans[eid]] for eid in eids},
        "cost": sum(costs.values()),
        "unassigned": sorted(unassigned),
        "parking": {str(eid): f for eid, f in parking.items()},
        "evaluations": ctx.budget.used,
        "budget_exhausted": not ctx.budget.left(),
    }


def _movable(ctx: Context, plans: dict[int, Plan], eids: list[int]) -> list[int]:
    """Waiting requests whose P entry is not locked, in id order."""
    out: list[int] = []
    for eid in eids:
        pl = plans[eid]
        lo = _locked_count(ctx.elevs[eid], pl)
        for k, (kd, rid) in enumerate(pl):
            if kd == "P" and k >= lo and not ctx.reqs[rid].onboard:
                out.append(rid)
    return sorted(out)


def _locate(plans: dict[int, Plan], rid: int) -> int:
    return next(eid for eid, pl in plans.items() if ("P", rid) in pl)


# ---------------------------------------------------------------------------
# Idle parking
# ---------------------------------------------------------------------------


def _parking(
    ctx: Context, plans: dict[int, Plan], eids: list[int], history: list
) -> dict[int, int]:
    """Choose a parking floor for every elevator whose plan is empty.

    Statistics: calls in ``history`` with now - park_window <= t <= now give a
    demand share q_f per floor (weighted by n) and the mean group size n_bar.

    Expected waiting cost of the next call, with every elevator at a reference
    position (idle: its parking floor x; busy: the end floor of its plan,
    available when the plan ends at time T_end):
        WAIT_next(X) = n_bar * sum_f q_f * ETA_f^p,
        ETA_f = min( min_idle |f - x| * t_floor, min_busy T_end + |f - x_end| * t_floor )

    For an idle elevator at floor x0, moving to x costs
        ENERGY(x) = D + kappa * S = |x - x0| + kappa   (0 if x = x0).
    Each idle elevator (in id order, repeated until nothing changes) takes the
    floor minimizing alpha * WAIT_next + gamma * ENERGY, so it moves only when
    the expected waiting reduction exceeds the energy cost. Ties: stay, then
    the lower floor.

    Returns {elevator id: floor}; a floor equal to the current one means stay.
    """
    prm, cfg, now = ctx.prm, ctx.cfg, ctx.now
    idle = [eid for eid in eids if not plans[eid]]
    if not idle:
        return {}
    # ASSUMPTION: an idle elevator between floors counts as being at the
    # nearest floor.
    stay = {eid: int(round(ctx.elevs[eid].pos)) for eid in idle}

    demand: dict[int, float] = {}
    calls = 0
    for h in history:
        t = float(h["t"])
        if now - prm.park_window <= t <= now:
            f = int(h["s"])
            demand[f] = demand.get(f, 0.0) + int(h.get("n", 1))
            calls += 1
    if not demand:
        # ASSUMPTION: no statistics in the window -> every idle elevator stays.
        return stay
    total = sum(demand.values())
    n_bar = total / calls
    q = {f: w / total for f, w in demand.items()}

    busy: list[tuple[float, float]] = []  # (T_end, end floor)
    for eid in eids:
        if plans[eid]:
            e = ctx.elevs[eid]
            _, _, _, t_end, f_end = _simulate(
                ctx, e, _floors(ctx, plans[eid]), _locked_count(e, plans[eid])
            )
            busy.append((t_end, f_end))

    def wait_next(xs: list[int]) -> float:
        acc = 0.0
        for f, qf in q.items():
            eta = min(
                [abs(f - x) * cfg.t_floor for x in xs]
                + [te + abs(f - fe) * cfg.t_floor for te, fe in busy]
            )
            acc += qf * eta ** prm.p
        return n_bar * acc

    # ASSUMPTION: candidate floors are every floor between the lowest and the
    # highest of the observed call floors and the idle elevators' floors.
    lo = min(min(q), min(stay.values()))
    hi = max(max(q), max(stay.values()))
    pos = dict(stay)

    def score(eid: int, x: int) -> float:
        xs = [pos[k] for k in idle if k != eid] + [x]
        move = 0.0 if x == stay[eid] else abs(x - stay[eid]) + prm.kappa
        return prm.alpha * wait_next(xs) + prm.gamma * move

    for _ in range(2 * len(idle)):
        changed = False
        for eid in idle:
            best_x = pos[eid]
            best = score(eid, best_x)
            if pos[eid] != stay[eid]:
                s0 = score(eid, stay[eid])
                if s0 <= best + prm.eps:
                    best_x, best = stay[eid], s0
            for x in range(lo, hi + 1):
                sx = score(eid, x)
                if sx < best - prm.eps:
                    best_x, best = x, sx
            if best_x != pos[eid]:
                pos[eid] = best_x
                changed = True
        if not changed:
            break
    return pos


def _swap_ids(pl: Plan, old: int, new: int) -> Plan:
    """Put `new`'s entries at the exact indices of `old`'s entries (P with P,
    D with D)."""
    return tuple((k, new) if r == old else (k, r) for k, r in pl)


def _kinds(pl: Plan, rid: int) -> list[str]:
    return sorted(k for k, r in pl if r == rid)


# ---------------------------------------------------------------------------
# Acceptance tests
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # The acceptance numbers below assume alpha = 1 (not the 1/3 default).
    BASE = {"alpha": 1.0, "p": 1.0, "beta": 0.0}

    def cfg(known: bool = False) -> dict:
        return {"num_floors": 100, "capacity": 1000, "t_floor": 1.0,
                "t_stop": 10.0, "destination_known": known}

    def elev(eid: int, pos: float, pl: list, locked: int = 0, busy: float = 100.0) -> dict:
        return {"id": eid, "pos": pos, "load": 0, "locked": locked,
                "busy_until": busy, "plan": pl}

    # Test 1: insertion order
    obs1 = {
        "now": 100.0, "config": cfg(),
        "elevators": [elev(0, 10.0, [["P", 2]])],
        "onboard": [],
        "waiting": [
            {"id": 1, "t": 90.0, "s": 15, "d": None, "n": 2},
            {"id": 2, "t": 80.0, "s": 5, "d": None, "n": 8},
        ],
    }
    out1 = plan(obs1, {**BASE, "gamma": 0.0})
    print("Test 1:", out1)
    assert out1["plans"]["0"] == [["P", 2], ["P", 1]], out1
    assert abs(out1["cost"] - 270.0) < 1e-6, out1
    assert out1["unassigned"] == []

    # Test 2: exchange helps where relocate does not
    obs2 = {
        "now": 100.0, "config": cfg(),
        "elevators": [elev(0, 35.0, [["P", 1]]), elev(1, 65.0, [["P", 2]])],
        "onboard": [],
        "waiting": [
            {"id": 1, "t": 100.0, "s": 95, "d": None, "n": 3},
            {"id": 2, "t": 100.0, "s": 5, "d": None, "n": 3},
        ],
    }
    p2 = {**BASE, "gamma": 30.0, "kappa": 5.0}
    out2a = plan(obs2, {**p2, "use_exchange": False})
    print("Test 2 (no exchange):", out2a)
    assert out2a["plans"] == {"0": [["P", 1]], "1": [["P", 2]]}, out2a
    assert abs(out2a["cost"] - 4260.0) < 1e-6, out2a
    out2b = plan(obs2, {**p2, "use_exchange": True})
    print("Test 2 (exchange):   ", out2b)
    assert out2b["plans"] == {"0": [["P", 2]], "1": [["P", 1]]}, out2b
    assert abs(out2b["cost"] - 2280.0) < 1e-6, out2b

    # Test 3: locked entries stay first and unchanged
    obs3 = {
        "now": 100.0, "config": cfg(),
        "elevators": [
            elev(0, 50.0, [["P", 1], ["P", 2]], locked=1, busy=105.0),
            elev(1, 10.0, []),
        ],
        "onboard": [],
        "waiting": [
            {"id": 1, "t": 99.0, "s": 50, "d": None, "n": 1},
            {"id": 2, "t": 0.0, "s": 90, "d": None, "n": 9},
            {"id": 3, "t": 0.0, "s": 52, "d": None, "n": 9},
            {"id": 4, "t": 50.0, "s": 11, "d": None, "n": 1},
        ],
    }
    for g in (0.0, 1.0, 30.0):
        for ex in (False, True):
            out3 = plan(obs3, {**BASE, "gamma": g, "use_exchange": ex})
            print(f"Test 3 (gamma={g}, exchange={ex}):", out3)
            assert out3["plans"]["0"][0] == ["P", 1], out3
            ids = sorted(r for pl in out3["plans"].values() for _, r in pl)
            assert ids == [1, 2, 3, 4], out3

    # Test 4: parking uses call statistics
    hist = [{"t": 3000.0 + 10 * k, "s": 50, "n": 3} for k in range(10)]
    obs4 = {"now": 3600.0, "config": cfg(), "elevators": [elev(0, 1.0, [], busy=3600.0)],
            "onboard": [], "waiting": [], "history": hist}
    out4 = plan(obs4)
    print("Test 4 (demand at 50, car at 1):", out4)
    assert out4["parking"] == {"0": 50}, out4
    obs4["elevators"] = [elev(0, 48.0, [], busy=3600.0)]
    out4b = plan(obs4, {"alpha": 0.001})  # tiny gain: not worth the energy
    print("Test 4 (low alpha, car at 48):  ", out4b)
    assert out4b["parking"] == {"0": 48}, out4b
    obs4["history"] = []
    out4c = plan(obs4)
    print("Test 4 (no history):            ", out4c)
    assert out4c["parking"] == {"0": 48}, out4c

    # Test 5: plans over capacity score +inf and are never chosen
    obs5 = {"now": 100.0,
            "config": {**cfg(True), "capacity": 10},
            "elevators": [{"id": 0, "pos": 1.0, "load": 8, "locked": 0,
                           "busy_until": 100.0, "plan": [["D", 1]]}],
            "onboard": [{"id": 1, "n": 8, "d": 30, "elevator": 0}],
            "waiting": [{"id": 2, "t": 90.0, "s": 10, "d": 20, "n": 5},
                        {"id": 3, "t": 95.0, "s": 5, "d": 6, "n": 20}]}
    out5 = plan(obs5)
    print("Test 5:", out5)
    pl5 = out5["plans"]["0"]
    assert pl5.index(["P", 2]) > pl5.index(["D", 1]), out5  # boards after drop-off
    assert out5["unassigned"] == [3], out5

    # Test 6: evaluation budget. With a tiny max_count every call is still
    # assigned, plans stay feasible, and the cost is no better than unlimited.
    obs6 = {"now": 100.0, "config": {**cfg(True), "capacity": 20},
            "elevators": [elev(0, 1.0, []), elev(1, 60.0, [])],
            "onboard": [],
            "waiting": [{"id": i, "t": 100.0 - (7 * i) % 60, "s": 1 + (37 * i) % 100,
                         "d": 1 + (53 * i + 11) % 100, "n": 1 + i % 3} for i in range(25)]}
    full = plan(obs6, {"max_count": None})
    cut = plan(obs6, {"max_count": 500})
    print("Test 6: unlimited evals=%d cost=%.0f | max_count=500 evals=%d cost=%.0f exhausted=%s"
          % (full["evaluations"], full["cost"], cut["evaluations"], cut["cost"],
             cut["budget_exhausted"]))
    assert cut["budget_exhausted"] and not full["budget_exhausted"]
    assert cut["unassigned"] == [] and full["unassigned"] == []
    assert cut["cost"] >= full["cost"] - 1e-6
    for pl in cut["plans"].values():
        flat = [tuple(x) for x in pl]
        for i in range(25):
            if ("P", i) in flat:
                assert flat.index(("P", i)) < flat.index(("D", i))

    print("All tests passed.")
