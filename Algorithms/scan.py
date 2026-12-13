
"""Dual SCAN elevator scheduling algorithm.

Owner: Jooyeong.

Elevators sweep between the terminal floors and serve hall calls
matching their sweep direction. Shared hall calls are assigned
according to their estimated arrival times.

Passenger counts from hall cameras are not used.
"""

from elevsim import Algorithm, Stop, UP, DOWN


class Scan(Algorithm):
    name = "SCAN"

    def on_init(self, ctx):
        self.direction = {}
        self.active = set()

        for e in ctx.elevators:
            if e.floor == 1:
                self.direction[e.id] = UP
            elif e.floor == ctx.num_floors:
                self.direction[e.id] = DOWN
            else:
                self.direction[e.id] = UP if e.id % 2 == 0 else DOWN

    @staticmethod
    def reverse(direction):
        return DOWN if direction == UP else UP

    def endpoint(self, ctx, direction):
        return ctx.num_floors if direction == UP else 1

    # Update sweep directions only at terminal floors.
    def update_direction(self, ctx, e):
        direction = self.direction[e.id]
        end = self.endpoint(ctx, direction)

        if e.is_halted and e.floor == end:
            self.direction[e.id] = self.reverse(direction)
            self.active.discard(e.id)

    # Construct the current and future SCAN sweeps.
    def build_route(self, ctx, e, calls):
        direction = self.direction[e.id]
        start = e.next_stoppable_floor()

        waiting = set(calls)
        dropoffs = set(e.car_calls)
        full = e.is_full

        stops = []
        pickup_indices = {}
        first_sweep_length = 0

        # Three sweeps cover calls in either direction,
        # including calls already passed in this sweep.
        for sweep in range(3):
            end = self.endpoint(ctx, direction)

            low = min(start, end)
            high = max(start, end)

            floors = {
                f for f in dropoffs
                if low <= f <= high
            }

            floors.update(
                f for f, d in waiting
                if d == direction and low <= f <= high
            )

            floors = sorted(
                floors,
                reverse=(direction == DOWN)
            )

            for floor in floors:
                dropoff = floor in dropoffs
                call = (floor, direction)

                # At least one seat becomes available
                # after a known drop-off.
                if dropoff:
                    dropoffs.remove(floor)
                    full = False

                pickup = call in waiting and not full

                if pickup:
                    pickup_indices[call] = len(stops)
                    stops.append(Stop(floor, direction))
                    waiting.remove(call)

                elif dropoff:
                    stops.append(Stop(floor))

            # Unlike LOOK, SCAN must reach the endpoint.
            if not stops or stops[-1].floor != end:
                stops.append(Stop(end, open=False))

            if sweep == 0:
                first_sweep_length = len(stops)

            start = end
            direction = self.reverse(direction)

        return stops, pickup_indices, first_sweep_length

    # Estimate the pickup time along the SCAN route.
    def eta(self, ctx, e, assigned, call):
        stops, indices, _ = self.build_route(
            ctx, e, assigned | {call}
        )

        if call not in indices:
            return float("inf")

        index = indices[call]

        times = e.route_times(stops[:index + 1])

        return times[index].arrive - ctx.time

    # Order hall calls before assigning them. Subclasses can override this
    # policy without changing SCAN's route or elevator-selection rules.
    def order_calls(self, ctx):
        return sorted(
            ctx.hall_calls,
            key=lambda h: (h.since, h.floor, h.dir)
        )

    # Assign shared hall calls according to the current sweep.
    def dispatch(self, ctx):
        assigned = {
            e.id: set() for e in ctx.elevators
        }

        calls = self.order_calls(ctx)

        for h in calls:
            call = (h.floor, h.dir)

            current_sweep = []
            future_sweep = []

            for e in ctx.elevators:
                stops, indices, length = self.build_route(
                    ctx, e, assigned[e.id] | {call}
                )

                if call not in indices:
                    continue

                index = indices[call]

                times = e.route_times(stops[:index + 1])
                eta = times[index].arrive - ctx.time

                # Check whether the call can be served
                # during the current sweep.
                if (
                    self.direction[e.id] == h.dir
                    and index < length
                    and e.can_stop_at(h.floor)
                ):
                    position = (
                        -e.position if h.dir == UP
                        else e.position
                    )

                    current_sweep.append(
                        (position, eta, e.id)
                    )

                else:
                    future_sweep.append(
                        (eta, e.id)
                    )

            # Prefer the leading car in the current sweep.
            if current_sweep:
                _, _, elevator_id = min(current_sweep)

            # Otherwise, use the earliest future pickup.
            elif future_sweep:
                _, elevator_id = min(future_sweep)

            else:
                continue

            assigned[elevator_id].add(call)

        return assigned


    # Separate two idle elevators at the same endpoint.
    def park(self, ctx):
        cars = ctx.elevators

        if len(cars) != 2:
            return

        if ctx.hall_calls or self.active:
            return

        if any(e.car_calls for e in cars):
            return

        if not all(e.is_halted for e in cars):
            return

        if cars[0].floor != cars[1].floor:
            return

        if cars[0].floor not in (1, ctx.num_floors):
            return

        car = max(cars, key=lambda e: e.id)
        self.active.add(car.id)

    def on_tick(self, ctx):
        # 1. Reverse only at the terminal floors.
        for e in ctx.elevators:
            self.update_direction(ctx, e)

        # 2. Reassign currently active hall calls.
        assigned = self.dispatch(ctx)

        # 3. Activate elevators with assigned requests.
        for e in ctx.elevators:
            if assigned[e.id]:
                self.active.add(e.id)

            elif any(f != e.floor for f in e.car_calls):
                self.active.add(e.id)

        # 4. Distribute idle elevators between endpoints.
        self.park(ctx)

        # 5. Update each elevator's current SCAN sweep.
        for e in ctx.elevators:
            if e.id not in self.active:
                e.plan = [
                    Stop(f) for f in sorted(e.car_calls)
                ]
                continue

            stops, _, length = self.build_route(
                ctx, e, assigned[e.id]
            )

            e.plan = stops[:length]

        # 6. Debug information for the simulator viewer.
        ctx.debug({
            "direction": {
                str(k): v
                for k, v in self.direction.items()
            },
            "active": sorted(self.active),
            "assigned": {
                str(k): sorted(v)
                for k, v in assigned.items()
            }
        })
