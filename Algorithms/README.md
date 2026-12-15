# Algorithms

Each file in this folder implements one elevator scheduling algorithm on the shared simulator ([elevsim/](../elevsim/),
specified in [docs/spec.md](../docs/spec.md)). They all see the same information and run on the same request data, so
their results can be compared fairly.

## Algorithms to implement

| Algorithm | Owner | File | Role in the comparison |
| --- | --- | --- | --- |
| SCAN | Jooyeong | [scan.py](scan.py) | Existing approach (assumed current library operation): sweeps end to end, serving calls on the way |
| LOOK | Aditi | TBD | Like SCAN but reverses at the last request instead of the end floor; candidate for Postech Visitation |
| FIFO | Chansol | [fifo.py](fifo.py) ([notes](../docs/fifo.md)) | Simple baseline: serves calls in arrival order |
| Our Algorithm: free-route cost-based insertion | Namjoong | [free_route_insertion.py](free_route_insertion.py) | Proposed approach |
| Our Algorithm 2: LOOK with cost-based early reversal | Junho | [look_early_reversal.py](look_early_reversal.py) | Proposed approach |
| RL-based algorithm | TBD | [rl_policy.py](rl_policy.py) (training in [RL/](../RL/)) | Comparison approach |

## Rules every algorithm file must follow

### 1. One file, one class

Each algorithm is a single Python file named after the algorithm in `snake_case` (for example `scan.py`, `look.py`),
defining a subclass of `elevsim.Algorithm`:

```python
from elevsim import Algorithm

class Scan(Algorithm):
    def on_hall_call(self, ctx, floor, dir): ...
    def on_car_call(self, ctx, elev, floor): ...
    def on_tick(self, ctx): ...
```

Run it with `python -m elevsim.run Scenarios/example.json Algorithms.scan:Scan`.

### 2. What an algorithm sees and does

Spec section 7 has the details. In short:

- **Callbacks** for button, camera and stop events: `on_init`, `on_hall_call`, `on_hall_call_cleared`,
  `on_waiting_changed`, `on_car_call`, `on_car_call_cleared`, `on_stop`, and `on_tick` every tick, after the events.
- **What it sees:** what a real controller with hall cameras knows.
  - Lit hall buttons (`ctx.hall_calls`, with the time each was pressed).
  - The number of people waiting at each floor for each direction (`ctx.waiting(floor, dir)`, `ctx.waiting_counts`,
    `HallCall.waiting`).
  - For each car (`ctx.elevators`): its position, motion, doors, lit car buttons (`elev.car_calls`), number of
    people inside (`elev.load`, `elev.is_full`) and its plan.
  - **Not** anyone's destination before they board.
- **Without cameras** (`run(..., camera=False)` or `--no-camera`) the waiting counts are `None` and
  `on_waiting_changed` is never called. The project compares both: an algorithm should still work when
  `ctx.camera` is `False` (for example by counting one person per call).
- **What it does:** edit each car's plan, an ordered list of stops (`elev.plan`). The simulator drives the car through
  it.
  - `Stop(floor, dir)` opens the doors with that lamp, so people going `dir` board.
  - `Stop(floor)` opens without a lamp, so riders get off.
  - `Stop(floor, open=False)` halts with the doors closed (parking).
  - An empty plan stops the car.
- **Times:** use the helpers (`elev.route_times(stops)`, `elev.eta(floor)`, `elev.can_stop_at(floor)`, ...). They give
  exactly what the simulator will do.

### 3. Coding rules

- **Algorithm only.** No simulator, request generator, metrics or plotting code in these files. Those belong to
  [elevsim/](../elevsim/) and [Visualization/](../Visualization/).
- **Use only `ctx`.** Never import or inspect simulator internals.
- **Same conditions for everyone.** Read floors, capacity and timing from `ctx` (`ctx.num_floors`, `ctx.capacity`,
  `ctx.travel_time`, `ctx.stop_duration`). Do not hard-code them.
- **State is allowed.** An algorithm may remember things between ticks in `self`, for example SCAN's sweep direction.
  Keep the elevator id, never the `ElevatorView` object: views and plans are rebuilt every tick.
- **Deterministic.** The same scenario gives the same result, so comparisons can be reproduced. Use `ctx.rng` if you
  need randomness.
- **Tunable values are constructor parameters** with defaults, never constants buried in the code. Example:
  `FreeRouteInsertion(gamma=1)`. Use `run(lambda: FreeRouteInsertion(gamma=1), scenario)` to run with other values.
- **Python 3.10+, standard library only**, unless the team agrees otherwise (for example for the RL model).
- **No tests in the algorithm file.** Tests live in [Testing/](../Testing/).
  - The common tests run every `Algorithm` subclass here automatically.
  - Algorithm-specific tests go in `Testing/test_algorithms.py` or `Testing/test_<file name>.py`.
- **Header docstring.** Start each file with a short docstring: algorithm name, owner, and a one-paragraph
  description.
- **Debug output.** `ctx.debug({...})` attaches any JSON data to the tick. The replay viewer shows it.
- **Live parameters (optional).** A class attribute `live_params` lists the constructor parameters the viewer's Live
  tab may set: `{name: default}` or `{name: {"default", "min", "max", "symbol", "help"}}`. An optional
  `live_formula` (`{"terms": [{"expr", "label"}], "notes": [...]}`, with `{name}` marking a parameter) is drawn in
  the parameter window. See `FreeRouteInsertion` for an example. Nothing else in the algorithm changes.

## free_route_insertion.py (Our Algorithm, Namjoong)

**Score function:** the algorithm minimizes, over all elevators,

```
J = α · Σ_pickups n·(w + ETA)^p  +  β · Σ_dropoffs n·ETA  +  γ · (D + κ·S)
```

- `w` is the time a call has already waited.
- `ETA` is the planned time until the stop (from `elev.route_times`).
- `D` is the floors travelled, including a moving car's turnaround.
- `S` is the number of door openings.
- A pickup's `n` is the number of people waiting there (`ctx.waiting`), or 1 without cameras. Riders' destinations
  are unknown, so the car's load is split evenly over its lit car buttons.
- Capacity check: a pickup reserves one place. New riders' destinations are unknown, and counting all `n` of them
  until the end of the plan made cars look full and refuse calls (mean wait +21 ticks over 48 scenarios). A plan that
  reaches a pickup with a full car scores `+∞` and is never chosen.

**Steps** (whenever a button, camera or stop event happened):

1. **Drop-offs:** each new car button gets a drop-off stop at the cheapest position in its own car.
2. **Insert:** each new hall call goes to the elevator and position with the smallest increase in `J`.
3. **Local search:** two kinds of moves, each applied as soon as it lowers `J`:
   - **Relocate:** move one pickup to any position of any elevator.
   - **Exchange:** swap two pickups between elevators.
4. **Budget:** the search stops after `max_count` plan evaluations and keeps the best plans found so far.
5. **Parking:** an elevator with nothing to do uses the recent hall calls to choose a waiting floor. It moves there
   (doors closed) only if the expected reduction in waiting cost is larger than the energy cost of moving.

**Parameters** (constructor keyword arguments):

| Parameter | Default | Meaning |
| --- | --- | --- |
| `alpha`, `beta`, `gamma` | 1/3 each | Weights of waiting, in-car time, and energy. These are hyperparameters, to be tuned separately |
| `p` | 2.0 | Waiting-time exponent; larger values penalize long waits more |
| `kappa` | 5.0 | Energy cost of one stop, in floors |
| `max_count` | 20000 | Plan evaluations per decision; `None` for no limit |
| `max_passes` | 10 | Maximum local-search passes |
| `use_relocate`, `use_exchange` | `True` | Enable each local-search move |
| `park_window` | 3600 | Ticks of past hall calls used for the parking statistics |

Starting values per scenario (to be tuned):

| Scenario | `p` | `gamma` |
| --- | --- | --- |
| Exam period | 2 | 1 |
| Non-exam period | 1 | 5 |
| Postech Visitation | 2 | 3 |

Debug output: `cost` (total J), `pending` (calls that fit in no car yet), `evaluations`, `parking`.

In the viewer's Live tab, "⚙ Parameters" sets α, β, γ, p and κ (with the score formula shown); the column title shows
the values that differ from the defaults.

## look_early_reversal.py (Our Algorithm 2, Junho)

- **LOOK:** each car keeps its direction while it has stops ahead, picks up only calls going its way (from the
  button's direction), and reverses at the last stop.
- **Dispatch:** a new hall call goes to the car whose score J rises least. J is FreeRouteInsertion's score (the
  shared function `score` in free_route_insertion.py) of the car's stops in LOOK order, with the same parameters α, β,
  γ, p and κ. The times come from `elev.route_times`.
- **Early reversal:** a car heading away from the call may turn back to fetch it directly, picking up only that call
  on the way. This is chosen when it picks the call up sooner and is still cheapest after adding α × `reversal_penalty`.
- **State:** the calls assigned to each car and any reversal in progress are kept between ticks.
- **People:** a pickup's cost counts the people waiting there (`ctx.waiting`), or one person without cameras. A pickup
  reserves one place in the capacity check.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `alpha`, `beta`, `gamma`, `p`, `kappa` | as FreeRouteInsertion | The score J |
| `reversal_penalty` | 300.0 | Extra cost of an early reversal, times α (R in the viewer) |

In the viewer's Live tab, "⚙ Parameters" sets these, and "Run RL" replays their tuning (see [RL/](../RL/)).

Debug output: `cost` (total J), `pending`, and `reversal_targets` (`{"<elevator id>": [floor, dir]}` for
cars currently reversing early).

Tests for both are in [Testing/test_algorithms.py](../Testing/test_algorithms.py).


## scan.py (SCAN, Jooyeong)

- **SCAN:** Each elevator maintains its sweep direction until it reaches the terminal floor, serving car calls and matching directional hall calls along the way.
- **Dispatch:** Hall calls are shared among elevators and dynamically reassigned at every tick. The leading elevator is preferred when multiple elevators can serve a call during their current sweep. Otherwise, the earliest ETA is used.
- **Overtaking:** Hall call assignments are updated when the relative positions of elevators change.
- **Capacity:** Full elevators skip pickup-only stops. Boarding, alighting, and repeated hall calls are handled by the simulator.
- **People:** Hall camera information is not used.
- **Parking:** Idle elevators at the same terminal floor are distributed between the terminal floors.

Debug output: `direction`, `active`, `assigned`.