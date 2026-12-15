"""LOOK: each car keeps its direction while it has stops ahead, then turns.

A new hall call goes to the car that can reach it in the fewest floors.
The algorithm only sees button states (hall up/down, car buttons) and car load.
"""

from elevsim import Algorithm, UP, DOWN


class Look(Algorithm):
    name = "LOOK"

    def on_init(self, ctx):
        self.dir = {e.id: None for e in ctx.elevators}
        self.owner = {}                                   # (floor, dir) -> car id

    def on_hall_call(self, ctx, floor, dir):
        cars = [e for e in ctx.elevators if not e.is_full] or ctx.elevators
        best = min(cars, key=lambda e: (self.cost(e, floor, dir), e.id))
        self.owner[(floor, dir)] = best.id

    def on_hall_call_cleared(self, ctx, floor, dir):
        self.owner.pop((floor, dir), None)

    def on_tick(self, ctx):
        for e in ctx.elevators:
            e.plan = self.look_plan(e)

    def stops_of(self, e):
        calls = [(f, None) for f in e.car_calls]
        if not e.is_full:
            calls += [call for call, car in self.owner.items() if car == e.id]
        return calls

    def cost(self, e, floor, dir):
        d, pos = self.dir[e.id], e.position
        if d is None:
            return abs(pos - floor)
        if (floor - pos) * (1 if d == UP else -1) >= 0 and dir == d:
            return abs(pos - floor)
        floors = [f for f, _ in self.stops_of(e)] or [pos]
        turn = max(floors) if d == UP else min(floors)
        return abs(pos - turn) + abs(turn - floor)

    def look_plan(self, e):
        calls = self.stops_of(e)
        if not calls:
            self.dir[e.id] = None
            return []

        pos = e.position
        if self.dir[e.id] is None:
            nearest = min(calls, key=lambda c: abs(c[0] - pos))[0]
            self.dir[e.id] = UP if nearest >= pos else DOWN

        plan = self.sweep(e, calls, self.dir[e.id])
        if not plan:                                      # nothing ahead: the LOOK turn
            self.dir[e.id] = DOWN if self.dir[e.id] == UP else UP
            plan = self.sweep(e, calls, self.dir[e.id])
        return plan

    def sweep(self, e, calls, d):
        sign = 1 if d == UP else -1
        pos = e.position
        ahead = lambda f: (f - pos) * sign >= 0 and e.can_stop_at(f)

        if not any(ahead(f) for f, _ in calls):
            return []
        leg1 = {f: dr for f, dr in calls if ahead(f) and dr in (d, None)}
        back = DOWN if d == UP else UP
        leg2 = {f: dr for f, dr in calls if f not in leg1 and dr in (back, None)}
        leg3 = {f: dr for f, dr in calls if f not in leg1 and f not in leg2}

        plan = [(f, leg1[f]) for f in sorted(leg1, key=lambda f: f * sign)]
        plan += [(f, leg2[f]) for f in sorted(leg2, key=lambda f: -f * sign)]
        plan += [(f, leg3[f]) for f in sorted(leg3, key=lambda f: f * sign)]
        return [(f, dr, True) for f, dr in plan]
