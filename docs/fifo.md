# FIFO (First-In, First-Out) Elevator Scheduling

*Algorithm PBL2 Team 1. FIFO baseline (owner: Chansol). Implementation: [Algorithms/fifo.py](../Algorithms/fifo.py),
running on the shared simulator described in [spec.md](spec.md).*

## 1. Summary

FIFO (also called **FCFS**, First-Come, First-Served) serves calls strictly in the order they were made. It is the
simplest possible scheduler and the standard **baseline** when comparing elevator or disk scheduling algorithms.

The core rule fits in one line, but applying it to **several elevators**, **button-level information** and **travel and
stop times** leaves design choices open. This document fixes those choices for our baseline.

## 2. Background

FIFO comes from **disk scheduling** in operating systems, where a disk head moves across cylinders to serve read/write
requests. The textbook set is FCFS, SSTF, SCAN, C-SCAN, LOOK and C-LOOK (see Silberschatz et al., *Operating System
Concepts*, "Disk Scheduling"). The analogy to elevators is direct:

| Disk scheduling | Elevator scheduling |
|---|---|
| Disk head | Elevator car |
| Cylinder number | Floor |
| I/O request for cylinder *c* | Hall call at floor *s* (the destination is learned later) |
| Seek distance | Travel distance (floors) |
| One head | Two cars in our setting |

The elevator problem differs in three ways:

1. Each trip has **two points** (pick-up and drop-off) instead of one.
2. There can be **several cars**, so the scheduler also decides *which* car serves a call.
3. Each stop costs time (doors, boarding), so the number of stops matters as well as the distance.

## 3. What FIFO sees

The input is the team format `R_i = (t_i, s_i, d_i, n_i)`, but the simulator keeps it hidden (spec section 5). Like a
real controller, FIFO sees only:

- **Hall calls:** a lit up/down button at a floor and the time it was pressed. If a second person arrives at a floor
  whose button is already lit, nothing new is visible.
- **Car calls:** the floor buttons pressed inside each car. A destination is known only after the passenger boards.
- **Car state and load:** position, doors, plan, number of people inside.

So FIFO orders **button presses**, not people. The number of people (`n_i`) and destinations before boarding are never
used. The simulator enforces the online rule: future calls are invisible.

## 4. Definition

**Order key.** Hall calls are served in the order their buttons were pressed (the simulator delivers them in that
order; same-tick presses are ordered by input order).

**Strict FIFO (our baseline).**

1. Every new hall call `(floor, dir)` joins one **global queue**.
2. Whenever a car is **free** (idle: standing still, doors closed, empty plan), the call at the head of the queue is
   given to a free car: the one that can get there first (`elev.eta`), ties to the lower car id.
3. The car goes to the call's floor and opens **with that call's lamp**. Everyone waiting there to go that way boards,
   up to the free capacity.
4. Each rider presses a floor button. The car drops riders off **in the order the buttons were pressed**, opening
   **without a lamp**, so nobody else boards on the way.
5. The car does **not stop for any other hall call** while it has riders, even if it passes people going the same way.
6. After the last drop-off the car is free again **at that floor**. It does not park anywhere else.

In plan terms (spec 4.3) a car's plan is always `[Stop(s, dir)]`, then the riders' floors `[Stop(d1), Stop(d2), …]`.

```python
class Fifo(Algorithm):
    def on_init(self, ctx):          self.queue = deque()
    def on_hall_call(self, ctx, f, d): self.queue.append((f, d))
    def on_car_call(self, ctx, e, f):  e.plan.add(f, None)        # drop off, no lamp
    def on_tick(self, ctx):
        while self.queue:
            free = [e for e in ctx.elevators if e.is_idle]
            if not free:
                break
            f, d = self.queue.popleft()
            min(free, key=lambda e: (e.eta(f), e.id)).plan.add(f, d)
```

(The real file also drops a queued call if its button goes off, which only happens if something else served it.)

## 5. Design choices

"Serve the first call first" leaves the following open. The **bold** option is our baseline.

| Question | Options | Notes |
|---|---|---|
| Which car gets the head call when several are free? | **Earliest arrival (`eta`), tie: lower id** / always car 0 / round-robin | For free cars `eta` is the travel time, so this is "nearest". It costs nothing |
| What if no car is free? | **The call waits in the queue** / pre-assign to the car that will be free first | Pre-assigning is already a dispatching strategy, not plain FIFO |
| Stop for other calls on the way? | **No** / yes, if same direction and there is room | "Yes" turns FIFO into collective control, close to SCAN/LOOK |
| Who boards at the call floor? | **Everyone waiting there for that direction, up to capacity** | Not a choice: the button does not tell how many people there are, so the car takes whoever is there |
| Drop-off order | **Button press order** / nearest first | Nearest first would already be an optimization |
| Idle behavior | **Stay at the last floor** / return to lobby | Parking strategies belong to our own algorithm (predictive parking) |

### Same floor, same direction

Because FIFO sees buttons, everyone waiting behind one lit button is served by **one** stop: the first person's press
puts the call in the queue, later arrivals at the same button are invisible, and they all board together when the car
opens. People who arrive while the doors are still open also board. This is the only "batching" FIFO does.

### Capacity

If more people are waiting than the car can take, the first arrivals board and the rest are **left behind**. Once the
full car has left they press the button again. FIFO cannot tell this press from a new one, so the call goes to the
**end of the queue**. The `left_behind` metric counts how often this happens. A free FIFO car is always empty, so it
never arrives at a call already full.

## 6. Time model

All algorithms share the simulator's time model (spec 4.1): `T_floor` ticks per floor, `T_stop` ticks per door
opening, no acceleration. The defaults are `T_floor = 1`, `T_stop = 2`; the final values are still a team decision.

A moving car cannot stop at the floor it is passing; deciding at the moment a car arrives or its doors close costs no
time (spec 4.3, 4.9).

### Complexity

- Each hall call is queued and dequeued once: `O(1)`.
- Choosing a car: `O(m)` `eta` calls for `m` cars.
- Total: `O(c·m)` for `c` hall calls. FIFO's computation cost is negligible. Its weakness is schedule quality, not
  speed.

## 7. Worked example

Setup: 2 elevators (A = car 0, B = car 1), both at floor 1 at time 0, `T_floor = 1`, `T_stop = 2`, one person per
request ([Scenarios/example.json](../Scenarios/example.json)).

| Request | t | s | d | Button |
|---|---|---|---|---|
| R1 | 0 | 5 | 1 | 5 DOWN |
| R2 | 1 | 3 | 8 | 3 UP |
| R3 | 2 | 5 | 9 | 5 UP |
| R4 | 3 | 6 | 2 | 6 DOWN |

Timeline:

| Time | Event |
|---|---|
| 0 | 5 DOWN pressed. A and B are both free at floor 1, equally far, so the tie goes to **A**. |
| 1 | 3 UP pressed. B is free, so **B** takes it. |
| 2, 3 | 5 UP and 6 DOWN pressed. No car is free, so they wait in the queue. |
| 3 | B opens at floor 3 (UP); R2 boards and presses 8. Doors close at 5. |
| 4 | A opens at floor 5 (DOWN); R1 boards and presses 1. Doors close at 6. |
| 7 | B **passes floor 5**, where 5 UP has been lit since t = 2. Strict FIFO does not stop. |
| 10 | A drops off R1 at floor 1. B drops off R2 at floor 8. Both are free at 12, when their doors close. |
| 12 | Head of queue: 5 UP. A is 4 floors away and B is 3, so **B** takes it. **A** takes 6 DOWN. |
| 15 | B opens at floor 5 (UP); R3 boards. |
| 17 | A opens at floor 6 (DOWN); R4 boards. |
| 21 | B drops off R3 at floor 9. |
| 23 | A drops off R4 at floor 2. |

Stop sequences (`result.stop_sequences()`, `[time, floor, lamp]`):

```text
A: [4, 5, "down"], [10, 1, None], [17, 6, "down"], [23, 2, None]
B: [3, 3, "up"],   [10, 8, None], [15, 5, "up"],   [21, 9, None]
```

Metrics:

| Request | Wait (`board - t`) | Journey (`alight - t`) |
|---|---|---|
| R1 | 4 | 10 |
| R2 | 2 | 9 |
| R3 | 13 | 19 |
| R4 | 14 | 20 |

If B had been allowed to stop for 5 UP at t = 7, R3's wait would have dropped from 13 to 5, and B could have carried R2
and R3 in one trip. This is the inefficiency that SCAN and LOOK fix.

This example is a regression test (`Testing/test_sim.py::test_fifo_matches_worked_example`).

## 8. Properties

**Strengths**

- **No starvation.** Every call is eventually served, and the waiting order is predictable.
- **Fair in order:** no call is overtaken by a later one (except people left behind by a full car, who must press
  again). It is not fair in waiting time: a short trip can wait behind a long one.
- **Simple and easy to verify,** which makes it a reliable baseline and a good test of the shared simulator.
- **Works well at very low load.** When calls rarely overlap, every call is served at once by the nearest free car,
  which is about as good as any algorithm can do.

**Weaknesses**

- **One hall call per trip:** only the people behind one button share a trip, so throughput is low.
- **Ignores people on the way,** as in the worked example.
- **Zigzag motion:** long empty trips between unrelated calls waste time and energy.
- **Unstable under heavy load:** when calls arrive faster than cars can serve them, the queue grows without bound and
  wait times keep increasing.

### Rough capacity estimate

For uniformly random floors on `N` floors, the average distance between two random floors is about `N/3`. Serving one
call with one rider takes an empty trip to the call (about `N/3`), a loaded trip (about `N/3`) and two door openings:

```text
service time ≈ (2N/3)·T_floor + 2·T_stop
```

With `N = 100`, `T_floor = 1`, `T_stop = 2`, this is about **71 ticks per call per car**. Two cars handle about
**1 call every 35 ticks**. Above that rate FIFO's queue keeps growing. Calls with several riders take longer (one more
stop per extra destination). This is useful for choosing the request rates of each test scenario (for example, the
exam-period scenario should exceed it).

## 9. Expected behavior in our scenarios

| Scenario | Expected FIFO behavior |
|---|---|
| Exam period (heavy, irregular) | Worst case. The queue grows and wait times rise sharply. Shows the gap to SCAN, LOOK and ours most clearly. |
| Non-exam period (light, routine) | Wait times close to the other algorithms. Uses more energy, because it never shares trips between floors. |
| Event days (bursts, e.g. many people from the lobby going up) | A crowd behind one button boards together up to capacity, but the riders' many destinations are visited one by one and the people left behind go to the end of the queue. |

## 10. Role in the project

- **Lower-bound baseline** for SCAN, LOOK and our algorithm.
- **First test of the shared simulator and grader,** because its expected output can be checked by hand (Section 7).
- Optional variant: **FIFO that stops on the way for same-direction calls when there is room,** to show how much is
  gained just by sharing trips.

## 11. Open questions for the team

1. **Time model:** final values of `T_floor` and `T_stop`, shared by all algorithms.
2. **Capacity** of the library elevator.
3. **Initial positions** of the cars (default: all at floor 1).

Settled by the shared simulator: online rule (future calls are invisible), output format (per-car stop sequences with
times), tie-breaks (lower car id), and the shared grader.

## References

- A. Silberschatz, P. B. Galvin, G. Gagne, *Operating System Concepts*, "Mass-Storage Structure: Disk Scheduling"
  (FCFS, SSTF, SCAN, C-SCAN, LOOK).
- G. Barney, *Elevator Traffic Handbook: Theory and Practice* (traffic patterns, handling capacity, collective control).
- Team Notion references: "Elevator Scheduling Algorithms: FCFS, SSTF, SCAN and LOOK" and "The Elevator Problem".
