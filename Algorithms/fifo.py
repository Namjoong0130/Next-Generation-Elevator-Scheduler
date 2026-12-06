"""Strict FIFO on hall buttons (baseline).

- Hall calls are served in the order their buttons were pressed.
- A free car (idle: standing still with an empty plan) takes the oldest unassigned hall call. If
  several cars are free, the one that can get there first takes it (ties: lower id).
- At the hall call the car opens with that call's lamp, so only people going
  that way board. It then drops its riders off in the order they pressed their
  buttons, opening without a lamp so nobody else boards.
- A car never stops on the way for other calls. Only after it has delivered
  everyone does it take the next hall call.
- With a capacity, people who do not fit press the button again once the car
  has left; that press joins the end of the queue like any other.

See docs/fifo.md for the design choices and a worked example.
"""

from collections import deque

from elevsim import Algorithm


class Fifo(Algorithm):
    name = "FIFO"

    def on_init(self, ctx):
        self.queue = deque()                               # (floor, dir), oldest first

    def on_hall_call(self, ctx, floor, dir):
        self.queue.append((floor, dir))

    def on_hall_call_cleared(self, ctx, floor, dir):
        # Normally the call was already taken from the queue when it was assigned.
        if (floor, dir) in self.queue:
            self.queue.remove((floor, dir))

    def on_car_call(self, ctx, elev, floor):
        elev.plan.add(floor, None)                         # drop off only

    def on_tick(self, ctx):
        while self.queue:
            free = [e for e in ctx.elevators if e.is_idle]
            if not free:
                break
            floor, dir = self.queue.popleft()
            car = min(free, key=lambda e: (e.eta(floor), e.id))
            car.plan.add(floor, dir)

        ctx.debug({"queue": [list(c) for c in self.queue]})
