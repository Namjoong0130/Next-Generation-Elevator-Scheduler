# Elevator Simulator & Grader Specification

*Algorithm PBL2 Team 1. Draft v0.7 (hall cameras)*

This document defines the shared simulator, the interface that scheduling algorithms implement, the grader and the
replay viewer. Every algorithm (FIFO, SCAN, LOOK, ours) runs on the same simulator with the same input, so the results
can be compared directly. Everything is written in Python and runs in a single process.

## 1. Goals and principles

1. **Algorithms are swappable.** Every algorithm is a Python class that implements the `Algorithm` interface. No
   simulator code changes when an algorithm is added or replaced.
2. **Algorithms see only what a real elevator controller with hall cameras sees:** lit buttons, car status including
   how many people are inside (a load sensor), and how many people wait at each floor for each direction (a hall
   camera). They never see who the passengers are, destinations before boarding, or future requests. A run can switch
   the cameras off (`camera=False`) to model a conventional controller; the project measures how much the counts help.
3. **The simulator owns time and physics.** Algorithms never command motors or doors. They give each car a **plan**
   (an ordered list of stops) and the simulator drives the car through it, the same way for every algorithm.
4. **The simulation can become more accurate without changing algorithms.** Algorithms ask helpers for times and
   reachability instead of computing them from physics parameters. Helpers and the simulator share one physics module.
5. **Keep the first version minimal.** No acceleration, fixed door time. Capacity is optional. These can be extended
   later (Section 11).

## 2. Architecture

```text
scenario.json ──▶ run(AlgorithmClass, scenario) ──▶ RunResult ──▶ .metrics()  (grader)
                        │                                 └──▶ .save("x.json") ──▶ viewer.html (replay)
                        ▼
                  Simulator ──calls──▶ Algorithm (callbacks + ctx + helpers)
```

| Component | Responsibility |
|---|---|
| Simulator | Time, elevator motion, doors, passengers, buttons, recording. Calls the algorithm every tick |
| `Algorithm` interface | The contract every algorithm implements: callbacks, the `ctx` view, plans, helpers |
| `RunResult` | Everything about one run: passengers, per-tick frames, statistics. Can be saved and loaded |
| Grader | Computes metrics from `RunResult`s and compares them |
| Viewer | Static HTML page that replays a saved `RunResult` like a video |

Repository layout:

```text
elevsim/
  physics.py      # time model, car motion, route timing: shared by the simulator and the helpers
  simulator.py    # simulation engine (passengers, buttons, events, recording)
  algorithm.py    # Algorithm base class, Context, ElevatorView, Plan, Stop, constants
  scenario.py     # scenario loading and validation
  result.py       # RunResult (save / load)
  runner.py       # run() (import it as `from elevsim import run`)
  run.py          # command line entry point (python -m elevsim.run)
  grader.py       # metrics and comparison
  generate.py     # random scenario generator
Algorithms/       # one module per algorithm (fifo.py, scan.py, look.py, ...)
Scenarios/        # scenario JSON files
runs/             # saved results (not committed)
Visualization/    # viewer.html (replay viewer)
Testing/          # test_sim.py (simulator and FIFO tests)
docs/             # spec.md (this file), fifo.md
```

## 3. Input: scenario file

```json
{
  "name": "exam-peak-01",
  "num_floors": 100,
  "num_elevators": 2,
  "start_floors": [1, 1],
  "time_model": { "T_floor": 1, "T_stop": 2, "tick_seconds": 1.0 },
  "max_time": 20000,
  "seed": 0,
  "capacity": 15,
  "requests": [
    [0, 5, 1, 1],
    [1, 3, 8, 2]
  ]
}
```

- `requests` uses the team format `R_i = (t_i, s_i, d_i, n_i)`:
  - `t_i`: call time (integer tick, ≥ 0)
  - `s_i`: departure floor
  - `d_i`: destination floor
  - `n_i`: number of people (≥ 1, optional, default 1). The simulator expands a request into `n_i` passengers with the
    same `t`, `s`, `d`.
- Floors are numbered **1 to `num_floors`**.
- Validation: `1 ≤ s, d ≤ num_floors`, `s ≠ d`, `n ≥ 1`, `t ≥ 0`, `T_floor ≥ 1`, `T_stop ≥ 1`, `tick_seconds > 0`,
  `capacity ≥ 1` (or `null`), and the realistic model's parameters (4.1). Unknown keys (for example a misspelled
  `capacity`, also inside `time_model`) are an error too. Invalid input raises an error before
  the run starts.
- Requests are processed in order of `t`, and in file order when `t` is the same.
- Defaults: `start_floors` all 1, `time_model` as below, `max_time` (omitted or `null`) = last request time + 10000,
  `seed` 0.
- `max_time`: the simulation stops at this tick even if passengers remain. They count as unserved.
- `seed`: seeds `ctx.rng` (Section 7.2), so algorithms that use randomness are reproducible.
- `capacity`: people per car (integer ≥ 1). Omitted or `null` means unlimited. See 4.5 and 4.6.

## 4. Simulation model

### 4.1 Time

Time advances in integer **ticks**. All durations below are in ticks. `time_model.tick_seconds` (default 1.0) gives the
real-world length of a tick; the simulator itself never uses it in the simple model, but the viewer shows seconds with
it.

The scenario's `time_model` selects one of two models with `kind`. New scenarios use the realistic model with the
values in `config/elevator.json` (4.1.1); a scenario file always keeps its own values.

**`"simple"` (used when `kind` is omitted, and by `generate --simple`).**

| Parameter | Default | Meaning |
|---|---|---|
| `T_floor` | 1 | Ticks to move one floor |
| `T_stop` | 2 | Ticks the doors stay open each time they are opened (doors and boarding together, independent of how many people) |
| `tick_seconds` | 1.0 | Seconds per tick (display only) |

There is no acceleration and no difference between moving up and down. Starting and halting take no time.

**`"realistic"`** ([physics.md](physics.md) has the details, the default values and their sources).

| Parameter | Default | Meaning |
|---|---|---|
| `floor_height` | 4.0 | Storey height in metres: one number, or a list of `num_floors − 1` numbers |
| `v_max` | 1.5 | Maximum speed (m/s) |
| `accel` | 1.0 | Acceleration (m/s²) |
| `decel` | `null` | Deceleration (m/s²); `null` = `accel` |
| `door_open`, `dwell`, `door_close` | 1.8, 3.0, 2.9 | Door opening, fully open and closing times (s) |
| `tick_seconds` | 0.5 | Seconds per tick |

Cars move along trapezoidal speed profiles (accelerate, cruise at `v_max`, brake), sampled every tick; a trip takes its
profile's duration rounded up to whole ticks. One opening keeps the doors busy for
`T_stop = ceil((door_open + dwell + door_close) / tick_seconds)` ticks. A moving car can only halt at floors it can
still brake for (4.4). Everything else in this section is the same for both models; where the text says `T_floor` or
`T_stop`, read "the travel time" and "the door time" for the realistic model.

#### 4.1.1 Elevator config

`config/elevator.json` holds one `time_model` object in the format above. It is the single place to change the
building's floor heights, speed, acceleration, door times and seconds per tick:

```json
{ "time_model": { "kind": "realistic", "floor_height": 4.0, "v_max": 1.5, "accel": 1.0, "decel": null,
                  "door_open": 1.8, "dwell": 3.0, "door_close": 2.9, "tick_seconds": 0.5 } }
```

`elevsim.config.default_time_model()` reads it. `generate` uses it unless it is given `T_floor` / `T_stop` or a
`time_model`; so do `python -m elevsim.generate` (unless `--simple`), `elevsim.bench` and the Live server (read at
every start). Generated scenarios write the values in full, so later edits to the config do not change them. Missing
keys take the defaults of the table above; a missing file means the realistic defaults; unknown keys are an error.
A list `floor_height` only fits buildings with that many floors. The environment variable `ELEVSIM_CONFIG` points to
another file.

### 4.2 Elevator state

| State | Meaning |
|---|---|
| `open` | Halted at a floor with the doors open |
| `moving` | Doors closed, and either in motion or with work left: a movement target or stops left in its plan. It may be halted for a moment (a turnaround, the tick its doors close before it leaves, the tick it arrives at a stop before the doors open) |
| `idle` | Halted at a floor, doors closed, no movement target and an **empty plan**: nothing to do |

So `idle` means "free for new work", and `moving` means "busy with closed doors", not necessarily in motion. Use
`motion` or `is_halted` to know whether the car is physically moving.

Each elevator also has:

- `position`: current position in floors (a float; always an integer while `T_floor = 1` in the simple model)
- `floor`: the floor it is at or passing, or `None` between floors
- `motion`: `UP`, `DOWN` or `None` (halted)
- `target`: the floor it is travelling to, or `None`. Normally the first stop of its plan; when an empty plan makes
  a moving car stop, it is the next stoppable floor (4.3)
- `indicator`: the direction lamp while the doors are open (`UP`, `DOWN` or `None`)
- `car_calls`: set of floors whose buttons are lit inside the car
- `plan`: its remaining stops (4.3)

### 4.3 Plans

Algorithms control cars only through plans. A **plan** is an ordered list of stops:

```python
Stop(floor, dir=None, open=True)
#  open=True,  dir=UP/DOWN : open the doors with that lamp (pick up and drop off)
#  open=True,  dir=None    : open the doors without a lamp (drop off only)
#  open=False              : halt there with the doors closed, or pass by (park, reposition)
```

The algorithm edits `elev.plan` during a tick (add, insert, remove, reorder, replace). When the algorithm returns,
the simulator takes the new plans and **drives** every car one tick along its plan:

1. If the car is halted at the first stop's floor, the stops there that one opening can serve are taken together
   (consecutive stops at that floor with the same lamp, no lamp, or not opening). They are removed from the plan
   (`stop_served`, one per stop). If any of them opens, the doors open with that lamp; the next stop waits until the
   doors have closed. If the doors are already open with a compatible lamp, they are not reopened. A following stop at
   the same floor that needs a different lamp reopens the doors with the new lamp one tick later.
2. Otherwise, if the doors are open, the car waits for them to close.
3. Otherwise the car travels toward the first stop's floor:
   - target **reachable ahead** (strictly ahead in the direction of motion): it continues and halts there;
   - target **behind or at the floor it is passing**: **turnaround.** It halts at its next stoppable floor (doors stay
     closed, no extra time), then travels to the target.
4. If the plan is **empty**, a moving car halts at its next stoppable floor with the doors closed and becomes `idle`. So
   clearing the plan is the way to stop a car. A car with open doors finishes its opening and then stays `idle`.

Consequences:

- The car's motion depends only on its current state and its plan. There is no hidden "previous target".
- Editing the plan while the doors are open costs no time: the doors close at `t`, the simulator reads the plan in
  the same tick, and the car leaves in the step from `t` to `t + 1`.
- Each opening from closed doors counts as one **stop** in the metrics; a reopen at the same floor does not.
- `route_times(plan)` (7.3) predicts exactly when each stop will be served, as long as the plan is not changed.

**Invalid stops.** A stop with a floor out of range, an invalid `dir`, a non-boolean `open`, or an opening stop with
`UP` on the top floor or `DOWN` on floor 1 is a bug in the algorithm. `Plan` checks every stop when it is put in
(`add`, `append`, `insert`, `extend`, `+=`, item or slice assignment, `elev.plan = [...]`) and raises `ValueError`
(`TypeError` for something that is not a stop at all) at that line. The run then ends with `algorithm_error`, and the
traceback points at the line that added the stop (7.4). The simulator checks the plans again when it takes them, in
case something bypassed `Plan`.

There are no commands to hold the doors open longer or to open without a stop. (They can be added later as `Stop`
fields if an algorithm needs them.)

### 4.4 Stoppable floors

A moving car **cannot halt at the floor it is currently passing.** In the simple model, the next stoppable floor of a
moving car is the next floor ahead in its direction of motion. In the realistic model it is the nearest floor ahead
that is at least the braking distance `v² / (2 · decel)` away (or the floor the car is already braking for), so a fast
car may skip several floors. A halted car can go to any floor.

Algorithms must use the helpers `next_stoppable_floor()` and `can_stop_at()` instead of computing this themselves. A
stop at a floor the car cannot stop at is still valid: the car halts at its next stoppable floor and turns around for
it (4.3). In the realistic model, a car whose first stop changes to a floor it can still brake for replans from its
current speed (it may brake earlier, or speed up again for a farther floor).

### 4.5 Opening the doors

When a car opens its doors at floor `f` with lamp `dir`:

1. The state becomes `open`.
2. Passengers whose destination is `f` get off. The car button for `f` turns off (`car_call_off`).
3. If `dir` is not `None`: passengers waiting at `f` to go in direction `dir` board **in arrival order, up to the
   free capacity**. The hall button `(f, dir)` turns off (`hall_call_off`), even if some people could not board. Each
   boarding passenger presses their destination button. Buttons that turn on emit `car_call_on`, in boarding order.
4. While the doors stay open, new passengers arriving at `f` who want to go `dir` board directly without pressing the
   hall button, if there is room.
5. When the doors close, the car continues with its plan, or stays `idle` at `f` if the plan is empty.

If two cars are open at the same floor with the same lamp, arriving passengers board the car with the lower id that
has room.

### 4.6 Passengers (only their number at each floor is visible)

1. A passenger appears at `s` at time `t`.
2. If a car is open at `s` with a matching lamp, they board at once (4.5, step 4).
3. Otherwise they press the hall button for their direction. If that button is already lit, nothing visible happens.
4. They wait until a car opens at `s` with a matching lamp, then board and press `d` inside the car.
5. They get off when the car opens at `d` (any lamp).

**Left behind (capacity).** If a car opens for them but is full, they stay at `s` and press the hall button again
once that car **has left** (a new `hall_call_on` with a new `since`). "Left" is defined on the car's state, not on tick
counts, so it stays valid if the physics changes (for example acceleration):

- the car has started moving, or is no longer at `s` (checked at the start of a tick); or
- after the algorithm has decided in a tick, the car still stands at `s` idle with closed doors, so people never wait
  forever for a car that stays.

A car with stops left in its plan is `moving` in the tick its doors close, even while it still stands at `s`, so it
has not left yet. With the defaults the doors close at `t`, the car starts moving during the step from `t` to `t + 1`,
and the button lights at `t + 1`. If the car has nothing left in its plan at `t`, the button lights at `t`. A
passenger who arrives while a full car is open at `s` also waits for it to leave (and counts as left behind). If any
car opens for them in the meantime, they try to board it.

Turning back for these people, or reopening a full car, is the algorithm's decision. Use `elev.load` / `elev.is_full`
to avoid stops where nobody can board. The result counts how many times each passenger was left behind.

Passengers never give up and never switch cars.

**Hall cameras.** With cameras on (the default), the number of people at each floor for each direction is visible to
the algorithm (Section 5). It counts everyone standing there, including people left behind by a full car before they
press again, and is reported with a `waiting_changed` event whenever it changes. With `camera=False` the count and the
event are hidden; the passengers move exactly the same way.

### 4.7 Order of operations in one tick

For each tick `t = 0, 1, 2, …`:

1. **Arrivals:** passengers left behind by a full car that has left press the button again; then passengers with
   `t_i = t` appear (4.6). With cameras, one `waiting_changed` event follows for each place whose count changed.
2. **Decide:** the simulator builds `ctx` for time `t` and calls the algorithm: one callback per event since the
   previous tick, in event order, then `on_tick`. The algorithm edits plans during these calls.
3. **Drive:** the simulator takes the edited plans (checking them again) and drives every car along its plan (4.3).
   Doors opened now open at time `t`. Then people left behind by a full car that stays idle at their floor press the
   button again (4.6), and, with cameras, `waiting_changed` reports the counts that boarding changed.
4. **Record** the frame for time `t`.
5. **Step:** every car advances from `t` to `t + 1`. A car with open doors counts down its door time and does not move.
   Otherwise it moves toward its target: one floor per `T_floor` ticks (simple model), or one tick along its speed
   profile (realistic model).

Events produced in step 3 (for example `stop_served`, or `car_call_on` after boarding) have time `t` and are delivered
at tick `t + 1`.

### 4.8 Termination

The run ends at the start of the first tick at which every request has appeared and every passenger has been
delivered, or when `t` reaches `max_time`.

### 4.9 Example timing

One car idle at floor 1, `T_floor = 1`, `T_stop = 2`. A passenger at floor 5 presses DOWN at `t = 0`.

| t | Position | Algorithm | State |
|---|---|---|---|
| 0 | 1 | `on_hall_call(5, DOWN)`: plan = `[Stop(5, DOWN)]` | idle → moving |
| 1, 2, 3 | 2, 3, 4 | | moving |
| 4 | 5 | | open (stop served; passenger boards, presses 1) |
| 5 | 5 | `on_car_call(1)`: plan = `[Stop(1)]` | open |
| 6 | 5 | | doors closed → moving (still at 5) |
| 7 … 10 | 4 … 1 | | open at 10 (passenger gets off) |

The doors open in the same tick the car arrives, and the car leaves in the step right after the doors close.

## 5. Information visible to algorithms

| Category | Visible | Not visible |
|---|---|---|
| Configuration | `num_floors`, `num_elevators`, start floors, `capacity` | Physics parameters (use helpers) |
| Hall | Lit hall buttons: floor, direction, time pressed. **Number of people waiting** at each floor for each direction (hall camera; hidden with `camera=False`) | Their destinations, which request each person came from |
| Car | Position, floor, motion, state, lamp, target, plan, lit car buttons, **load** (number of people inside, as a load sensor would report) | Who is inside, where each rider goes beyond the lit buttons |
| Time | Current tick | Future requests |

Consequences:

- The algorithm sees the number of people waiting, not the requests: a group of `n_i` people and `n_i` separate
  arrivals at the same floor and direction look the same. Counts are per floor and direction, summed over requests.
- `d_i` is **not** visible before boarding. A destination becomes known when a rider presses a car button; if that
  button is already lit, the algorithm learns nothing.
- With cameras, a second person arriving at a lit button raises the count (`waiting_changed`). Without cameras the
  algorithm learns nothing, as with a conventional controller.
- When people are left behind by a full car, the count stays above zero while the button is off; the button lights up
  again once the car has left.

**Enforcement.** The algorithm only receives `ctx`, which is rebuilt every tick from copies of the visible state.
The only thing the simulator reads back is each `elev.plan`; changing anything else has no effect. Do not keep
`ElevatorView` or `Plan` objects across ticks; keep elevator ids. Editing a plan from an earlier tick raises (7.2).
**Algorithms must not import or inspect simulator internals.** This is a team rule; the code does not try to prevent
deliberate access.

## 6. Events

| Event | Fields | When |
|---|---|---|
| `hall_call_on` | `floor`, `dir` | A hall button turns on |
| `hall_call_off` | `floor`, `dir` | A hall button turns off (a car opened there with that lamp) |
| `waiting_changed` | `floor`, `dir`, `count` | The number of people waiting there changed (people arrived or boarded). Cameras only |
| `car_call_on` | `elevator`, `floor` | A car button turns on |
| `car_call_off` | `elevator`, `floor` | A car button turns off (the car opened at that floor) |
| `stop_served` | `elevator`, `floor`, `dir`, `open` | A stop was taken from the plan and served (4.3) |

Every event has a `time`. Events are delivered in the order they happened. Events at the same moment are ordered by
elevator id.

## 7. Algorithm interface

Every algorithm subclasses `Algorithm` and overrides the callbacks it needs. `run` creates a **new instance for every
run**, so state from a previous run never leaks.

### 7.1 Callbacks

All callbacks are optional.

| Callback | Called when |
|---|---|
| `on_init(ctx)` | Once, before the first tick (not called if the scenario has no requests: the run ends at t = 0) |
| `on_hall_call(ctx, floor, dir)` | `hall_call_on` |
| `on_hall_call_cleared(ctx, floor, dir)` | `hall_call_off` |
| `on_waiting_changed(ctx, floor, dir, count)` | `waiting_changed` (cameras only) |
| `on_car_call(ctx, elev, floor)` | `car_call_on` |
| `on_car_call_cleared(ctx, elev, floor)` | `car_call_off` |
| `on_stop(ctx, elev, stop)` | `stop_served` |
| `on_tick(ctx)` | Every tick, after all event callbacks of that tick |

`elev` is an `ElevatorView` of the current tick. Plans can be edited in any callback; all edits of a tick are taken
together when the algorithm returns. There are no idle or door events: a free car is one with `elev.is_idle` (standing
still, doors closed, empty plan).

### 7.2 Context, state and plans

```text
ctx.time                    current tick
ctx.num_floors, ctx.num_elevators
ctx.capacity                people per car, or None for unlimited
ctx.hall_calls              list of HallCall(floor, dir, since, waiting), sorted by (since, floor)
                            waiting: people there (None without cameras)
ctx.has_hall_call(floor, dir)
ctx.camera                  True when the hall cameras are on
ctx.waiting(floor, dir)     people waiting there (0 if nobody), or None without cameras
ctx.waiting_counts          {(floor, dir): people} for every place with someone waiting, or None without cameras
ctx.elevators               list of ElevatorView
ctx.rng                     random.Random seeded from the scenario seed
ctx.debug(obj)              attach JSON-serializable debug data to this tick's frame

ElevatorView
  .id, .position, .floor, .motion, .state, .indicator, .target, .car_calls
  .load                     people inside
  .is_idle, .is_moving, .is_open, .is_halted, .is_full
  .plan                     Plan: the remaining stops, editable (a list of Stop)
  .plan = [...]             replace the whole plan

Plan (a list subclass)
  .add(floor, dir=None, open=True)    append a stop (chainable)
  .discard(floor, dir=...)            remove the stops at a floor (with that lamp if given)
  .to_json()                          compact form for ctx.debug
  plus every list operation: insert, del, pop, clear, slicing, ...
```

Constants: `UP = "up"`, `DOWN = "down"`. `None` means no direction.

- Plan edits take effect after the algorithm returns (4.7, step 3). The car's state (`position`, `target`, ...) still
  shows the start of the tick. Items may be given as `Stop`, a tuple `(floor, dir, open)` or a bare floor number; the
  plan stores them as `Stop`, so reading it always gives `Stop` objects.
- The algorithm may keep its own bookkeeping (queues, assignments), but the car's plan lives in the simulator: read it
  from `elev.plan` every tick. A `Plan` belongs to one tick: once the simulator has taken it, every edit (including
  `elev.plan = ...` on an old view) raises `RuntimeError` at that line, which ends the run as `algorithm_error`. The
  same holds for a plan replaced by `elev.plan = ...` in the same tick (edits to it would be lost). Reading an old
  plan is allowed but shows old data.
- Physical state (`position`, `motion`, `target`, doors) is the state at the start of the tick. `state`, `is_idle` and
  `is_moving` also look at the plan **as it is now**, so a car becomes `moving` (not free) as soon as a stop is
  added to it in this tick.
- Event callbacks run in the tick they are delivered (`ctx.time`). Events from arrivals (step 1 of 4.7: a new hall
  call, someone walking into open doors, a re-press after a full car left) happen in that same tick. Events from
  driving (step 3: `stop_served`, the button changes when doors open, a re-press because a full car stays idle)
  happened in the previous tick.
- `ctx.debug` data is saved in the frame for the viewer (for example a queue or assignment table). The simulator
  ignores it.

### 7.3 Route timing helpers

Helpers use the same physics module as the simulator. **Algorithms must use them instead of computing times or
distances from physics parameters.**

| Helper | Returns |
|---|---|
| `elev.next_stoppable_floor()` | The nearest floor where the car could halt if its plan changed now (its current floor if halted) |
| `elev.can_stop_at(floor)` | Whether the car can halt at `floor` without a turnaround |
| `elev.eta(floor)` | Tick at which the car would arrive at `floor` if its plan were only that floor |
| `elev.route_times(stops=None)` | List of `StopTime(arrive, depart)`, one per stop of `stops` (default: the current plan) |
| `ctx.travel_time(a, b)` | Ticks to travel from a halt at `a` to a halt at `b` (including acceleration and braking in the realistic model) |
| `ctx.stop_duration()` | Ticks the doors stay open after one opening (`T_stop`) |

In the realistic model, travel times are not proportional to the distance (`travel_time(1, 3)` is less than
`2 · travel_time(1, 2)`), so do not derive one from another: ask the helpers.

**`eta(floor)` definition.** The earliest tick at which the car would be halted at `floor` if its plan were
`[Stop(floor, open=False)]` from now: it includes the remaining door time and a turnaround if needed, and ignores
every other planned stop. If the car is already halted at `floor`, `eta` is `ctx.time`.

**`route_times(stops)` definition.** The arrival and departure ticks of each stop if the car, starting from its current
state now, has the plan `stops`, driven exactly as in 4.3:

- `arrive`: tick at which the car is halted at the stop's floor (and the doors open, for an opening stop).
- `depart`: tick at which the car is halted with the doors closed, ready to leave (`arrive + T_stop` for an opening
  stop, `arrive` for a non-opening stop). If the doors are already open at that floor, the car cannot leave before
  they close, so `depart` is that closing tick for either kind of stop.
- Consecutive stops at the same floor that can be served by one opening (same lamp, or no lamp, or not opening) are
  merged and share their times. A following stop at the same floor that needs a different lamp reopens the doors one
  tick later.
- If the doors are open now and the first stop is the current floor, the open doors serve it when the lamp is
  compatible (no reopen).

`eta(f)` equals `route_times([Stop(f, open=False)])[0].arrive`. Insertion costs for ETA-based or cost-based dispatching
are computed by comparing `route_times` of a plan with and without the new stop.

### 7.4 Errors

If an algorithm raises an exception, the run stops. The result records `algorithm_error` and the traceback. An invalid
stop raises where it is added (4.3), so it is reported the same way.

### 7.5 Example

```python
from elevsim import Algorithm

class NaiveDispatcher(Algorithm):
    """Idle cars serve hall calls in press order, then drop riders off."""

    def on_init(self, ctx):
        self.calls = []                                  # (floor, dir) in press order

    def on_hall_call(self, ctx, floor, dir):
        self.calls.append((floor, dir))

    def on_car_call(self, ctx, elev, floor):
        elev.plan.add(floor, None)                       # drop off, no lamp

    def on_tick(self, ctx):
        for e in ctx.elevators:
            if e.is_idle and self.calls:                 # free: halted, doors closed, empty plan
                floor, dir = self.calls.pop(0)
                e.plan.add(floor, dir)
```

## 8. Running

### 8.1 Python

```python
from elevsim import run, RunResult
from Algorithms.fifo import Fifo

result = run(Fifo, "Scenarios/example.json")   # class, or a factory returning an instance
print(result.metrics())                        # dict of metrics (Section 9)
result.save("runs/example__fifo.json")         # for the viewer or later analysis

same = RunResult.load("runs/example__fifo.json")
```

- `scenario` can be a file path, a dict, or a `Scenario` object.
- `run(..., camera=False)` hides the waiting counts (Section 5), to compare against a conventional controller. The
  result records it in `result.camera`.
- `run(..., record=False)` skips per-tick frames. Metrics still work, but the viewer needs frames. Use it for
  parameter sweeps and RL training.
- If the algorithm raises, `run` returns a result with `end_reason = "algorithm_error"` and the traceback in
  `result.error`.

### 8.2 Step-by-step use (RL)

```python
from elevsim.simulator import Simulator

sim = Simulator(scenario, agent, record=False)   # camera=False hides the waiting counts
while not sim.done:
    sim.step()                        # one tick, including the algorithm's callbacks
result = sim.result()
```

A training wrapper may read hidden simulator data (for example `sim.passengers`) to compute rewards. The **observation
must be built from `ctx` only**, so that the trained policy can run as a normal algorithm.

### 8.3 Command line

```text
python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo [more algorithms] --out runs/ [--no-camera]
python -m elevsim.grader runs/*.json [--csv table.csv]
python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.05 --pattern uniform --seed 1 -o Scenarios/u1.json
python -m elevsim.generate ... --simple [--t-floor 1 --t-stop 2]      # simple model instead of config/elevator.json
python -m elevsim.bench Algorithms.fifo:Fifo [more algorithms] --floors 20 100 --rates 0.02 0.05 --seeds 2 -o runs/bench.json
python -m elevsim.serve [--port 8000]
```

`elevsim.bench` runs every algorithm, with and without cameras, on generated scenarios (every combination of
`--floors`, `--patterns`, `--rates` and `--seeds`) and saves one file of metrics for the viewer's Analysis tab.
`elevsim.serve` serves the viewer on 127.0.0.1 with its Live tab (Section 10).

`generate`'s `--duration` and `--rate` are in ticks (0.5 s with the config's values). `elevsim.run` and
`elevsim.grader` print wait and journey times in seconds (ticks × `tick_seconds`); the metrics themselves stay in ticks,
with `tick_seconds` added to them.

`elevsim.run` runs every algorithm on the scenario, prints a comparison table and saves each result as
`<out>/<scenario>__<Algorithm>.json` (`__nocam` is added with `--no-camera`; a repeated algorithm name gets `-2`,
`-3`, ... instead of overwriting). The exit code is 1 if any run ended in `algorithm_error`.

### 8.4 Result file

A saved `RunResult` is one JSON file:

| Key | Contents |
|---|---|
| `format` | `"elevsim-result"`, `version` (3; version 1 files had commands instead of plans and still open in the viewer) |
| `scenario` | The full scenario |
| `algorithm` | Algorithm name |
| `camera` | Whether the waiting counts were visible (files before version 3: `false`) |
| `end_reason`, `error`, `final_time` | How the run ended (`done`, `max_time`, `algorithm_error`) |
| `passengers` | One record per passenger: `id, t, s, d, board, alight, car, left_behind` |
| `elevator_stats` | Per car: floors travelled, stops, reversals |
| `stop_log` | Per car: `[time, floor, dir]` for every door opening |
| `metrics` | Metrics at save time (for convenience) |
| `frames` | One per tick (if recorded): cars (with their plans), hall calls, waiting counts, events, debug (NaN and infinities saved as `null`). Each car's `pos` is in floor units (1 = floor 1) in both time models; realistic runs add each car's `speed` in m/s; each car's `stops` is its door openings so far |

`RunResult.load` rejects files that are not `elevsim-result` or whose `version` is newer than this elevsim.

## 9. Grader

### 9.1 Per-passenger metrics (in ticks)

| Metric | Definition |
|---|---|
| Wait time | `board − t` |
| Ride time | `alight − board` |
| Journey time | `alight − t` |

Each is reported as mean, median, 95th percentile and maximum, over **delivered passengers**. The grader also reports
the **long-wait ratio**: the share of delivered passengers whose wait exceeds a threshold (default 60 ticks).
Undelivered passengers are reported separately; a run with any of them should not be ranked on time metrics alone.
The metrics also carry `tick_seconds` (from the scenario) to turn them into seconds; the comparison tables do that
for wait and journey times.

### 9.2 System metrics

| Metric | Definition |
|---|---|
| Delivered / undelivered | Passengers delivered / not delivered by the end |
| Makespan | Time of the last drop-off |
| Floors travelled | Total floors moved by all cars (energy proxy) |
| Stops | Total door openings from closed (energy and wear proxy) |
| Reversals | Times a car starts moving opposite to its previous travel direction |
| Left behind | Total times passengers were left behind by a full car |

### 9.3 Output

- A comparison table (one row per run, with a `camera` column) printed to the console and optionally saved as CSV.
- The **stop sequence** of each elevator, `[(time, floor, dir), …]` (`stop_log`). This is the "array of scheduled
  results" from the team's original format.
- Scenario-specific score functions (e.g. weighting wait time against energy) are not fixed yet. They will be added once
  the team defines them.

## 10. Viewer

`Visualization/viewer.html` is one page with three tabs. Every tab shows one column per algorithm: the building with
its cars (riders, doors, direction, full cars outlined in red), the people waiting at each floor, each car's plan (a
line through its planned stops) and two headline numbers. Replay and Analysis work by opening the file in a browser;
Live needs the local server. The columns sit in the middle of the page and the floors fill its height; when a
floor would be shorter than 30 px the building scrolls instead (the row of names and numbers stays at the top).

- **Replay:** drag one or more result files onto the page (or use the button). Runs of the same scenario (other
  algorithms, or the same algorithm with and without cameras) play side by side on one timeline; files of another
  scenario are refused. A strip under the building plots the people waiting over time; click it to jump. "Details"
  opens a panel with the whole-run metrics, the selected run's plans, recent events and debug data. When served over
  http, `viewer.html?run=a.json&run=b.json` loads files directly.
- **Live:** `python -m elevsim.serve` (from the project root) serves the page and runs the chosen algorithms (up to
  four) on the same building. Drag from one floor to another to add people (or click the start floor, then the
  destination); every algorithm gets exactly the same people, through `Simulator.add_people`. The first people start
  the clock; after that only the Start/Pause button does. The building uses `config/elevator.json`; the speed is a
  multiple of real time (1× = real time). "Save" writes every run as a result file under `runs/` for the Replay tab.
  The controls sit in a sidebar of four boxes: Test, Algorithms (with a parameter window for algorithms that declare
  `live_params`, showing the score formula), Run, and Add people. The Test box chooses **General** (any number of
  floors, cars and any capacity; people come only from drags and "Random rush") or **Postech**: exam period,
  non-exam period, or Postech Visitation (이공계대탐험). A Postech test fixes the building to floors 1–6 with 2 cars of 12
  people each, and people arrive
  by themselves (`elevsim.generate.POSTECH`, the same patterns as `generate(..., pattern="exam")` and
  `postech_scenario`); every algorithm gets the same people, and the same seed gives the same people. Each column shows the people
  waiting now, the average wait and **energy** = floors travelled + 5 × door openings (D + κ·S, κ = 5 for every
  algorithm); Replay shows the same energy number, computed from the frames.
- **Analysis (draft):** opens a file made by `python -m elevsim.bench` (many generated scenarios × algorithms × camera
  on/off, metrics only) and draws a few first charts. Which metrics to compare and how is not decided yet.

If the scenario's `time_model` has `tick_seconds`, times are shown in seconds.

## 11. Planned extensions (algorithms do not change)

Acceleration, maximum speed, braking distance and real floor heights are done: the realistic time model (4.1,
[physics.md](physics.md)). So are the scenario generators for the exam period, non-exam period and Postech
Visitation (`POSTECH` and `postech_scenario` in `generate.py`).

| Extension | Where it changes |
|---|---|
| Boarding time per passenger | Simulator only |
| Jerk-limited (S-curve) motion | `physics.py` (simulator and helpers) |

## 12. Open questions

1. Capacity value of the library elevator (12 assumed in the Postech tests).
2. The library's real storey heights, rated speed, acceleration and door times, to put in `config/elevator.json`
   (current values and their sources in [physics.md](physics.md)). The long-wait threshold (60 ticks, which is 30 s at 0.5 s per tick).
3. Start floors of the elevators (default: all at floor 1).
4. Scenario-specific score functions.
