# Algorithms

Each file in this folder implements one elevator scheduling algorithm. All files use the same input and output format, so the team's simulator can run any of them on the same request data and compare the results fairly.

## Algorithms to implement

| Algorithm | Owner | File | Role in the comparison |
| --- | --- | --- | --- |
| SCAN | Jooyeong | TBD | Existing approach (assumed current library operation): sweeps end to end, serving calls on the way |
| LOOK | Aditi | TBD | Like SCAN but reverses at the last request instead of the end floor; candidate for event days |
| FIFO | Chansol | [fifo.py](fifo.py) ([notes](../docs/fifo.md)) | Simple baseline: serves calls in arrival order |
| Our Algorithm: free-route cost-based insertion | Namjoong | [free_route_insertion.py](free_route_insertion.py) | Proposed approach |
| Our Algorithm 2: LOOK with cost-based early reversal | Junho | [look_early_reversal.py](look_early_reversal.py) | Proposed approach |
| RL-based algorithm | TBD | [rl_policy.py](rl_policy.py) (training in [RL/](../RL/)) | Comparison approach |

> **Shared simulator.** The simulator in [elevsim/](../elevsim/) uses a different interface: a subclass of
> `elevsim.Algorithm` that sees buttons and car state and edits each car's plan of stops (see
> [docs/spec.md](../docs/spec.md) section 7 and [fifo.py](fifo.py)). The `plan(obs)` rules below describe the earlier
> interface. Algorithms written for it run on the simulator through [elevsim/obs_bridge.py](../elevsim/obs_bridge.py)
> (wrappers in [sim_bridge.py](sim_bridge.py)), which turns the lit buttons into requests with `n = 1` and unknown
> destinations, and the returned P/D entries into stops.

## Rules every algorithm file must follow

### 1. One file, one entry point

Each algorithm is a single Python file named after the algorithm in `snake_case` (for example `scan.py`, `look.py`, `fifo.py`). It exposes one function:

```python
def plan(obs: dict, params: dict | None = None) -> dict
```

The simulator calls `plan` at every event (a new call arrives, an elevator reaches a stop, boarding finishes) and follows the plans it returns.

### 2. Input `obs`

```json
{
  "now": 120.0,
  "config": {
    "num_floors": 100,
    "capacity": 10,
    "t_floor": 1.0,
    "t_stop": 10.0,
    "destination_known": true
  },
  "elevators": [
    {"id": 0, "pos": 35.0, "load": 3, "locked": 0, "busy_until": 120.0,
     "plan": [["P", 7], ["D", 7]]}
  ],
  "onboard": [{"id": 4, "n": 3, "d": 52, "elevator": 0}],
  "waiting": [{"id": 7, "t": 110.0, "s": 20, "d": 3, "n": 2}],
  "history": [{"t": 95.0, "s": 20, "n": 2}]
}
```

| Field | Meaning |
| --- | --- |
| `now` | Current time in seconds |
| `config.t_floor`, `config.t_stop` | Seconds to travel one floor, and seconds per stop (doors and boarding) |
| `config.destination_known` | `true`: waiting requests carry `d`. `false`: `d` is `null` until the passenger boards |
| `elevators[].pos` | Current floor (may be fractional while moving) |
| `elevators[].load` | People on board |
| `elevators[].plan` | Current ordered stop entries: `["P", id]` = pick up request `id` at floor `s`, `["D", id]` = drop it off at floor `d` |
| `elevators[].locked` | Number of leading plan entries that must not change (doors are open for them) |
| `elevators[].busy_until` | Time the doors close if `locked > 0`, otherwise `now` |
| `onboard` | Requests already in a car; their `d` is always known |
| `waiting` | Requests not yet boarded, assigned or not; `t` is the call time |
| `history` | Optional: past calls, for algorithms that use demand statistics (such as predictive parking) |

Requests follow the project format `Rᵢ = (tᵢ, sᵢ, dᵢ, nᵢ)`.

### 3. Output

```json
{
  "plans": {"0": [["P", 7], ["D", 7], ["D", 4]], "1": []},
  "unassigned": [9]
}
```

| Key | Required | Meaning |
| --- | --- | --- |
| `plans` | yes | The full new plan for every elevator id (keys are strings) |
| `unassigned` | yes | Waiting request ids that were not put in any plan; the simulator offers them again at the next event |
| `parking` | no | `{"<elevator id>": floor}` for idle elevators that should move to a waiting floor |
| other keys | no | Algorithm-specific information (for example `cost`); the simulator ignores keys it does not know |

### 4. Constraints the output must satisfy

- The first `locked` entries of each input plan are kept unchanged and first.
- Every on-board request has a `D` entry in the plan of the elevator carrying it.
- Each request appears in at most one elevator, with at most one `P` and one `D`; `P` comes before `D`.
- With `destination_known = true`, an assigned waiting request has both its `P` and its `D`, in the same elevator.
- Every waiting request is either in a plan or in `unassigned`, never both.
- Simulated load never exceeds `capacity` (`P` adds `n`, `D` subtracts `n`).
- With `destination_known = false`, only `P` entries are inserted for waiting requests; their `D` is added once they appear in `onboard`.

### 5. Coding rules

- **Algorithm only.** No simulator, request generator, metrics, or plotting code in these files. Those belong to the simulator and to [Visualization/](../Visualization/).
- **Same conditions for everyone.** Read the system settings (floors, capacity, timing) from `obs["config"]`; do not hard-code them.
- **Stateless.** `plan` must not keep information between calls (no global mutable state). Anything an algorithm needs to remember, such as SCAN's sweep direction, must be recoverable from `obs` (for example from the current plan).
- **Deterministic.** The same `obs` and `params` give the same result, so comparisons can be reproduced. The RL algorithm may use randomness during training, but `plan` itself must be deterministic.
- **Tunable values go in `params`**, with defaults, never as constants buried in the code.
- **Python 3.10+, standard library only**, unless the team agrees otherwise (for example for the RL model).
- **No tests in the algorithm file.** Tests live in [Testing/](../Testing/): the common tests run automatically on every file here that defines `plan`, and algorithm-specific tests go in `Testing/test_<file name>.py`.
- **Header docstring.** Start each file with a short docstring: algorithm name, owner, and a one-paragraph description.

## free_route_insertion.py (Our Algorithm, Namjoong)

**Score function:** the algorithm minimizes, over all elevators,

```
J = α · Σ_waiting n·(w + ETA)^p  +  β · Σ_onboard n·(remaining ride time)  +  γ · (D + κ·S)
```

where `w` is the time already waited, `ETA` the planned time until boarding, `D` the floors traveled, and `S` the number of stops. Plans that exceed capacity score `+∞` and are never chosen.

**Steps:**

1. **Insert:** each new call goes to the elevator and position with the smallest increase in `J`.
2. **Local search:** two kinds of moves, each applied as soon as it lowers `J`:
   - **Relocate:** move one call to any position of any elevator.
   - **Exchange:** swap two calls between elevators.
3. **Budget:** the search stops after `max_count` plan evaluations and keeps the best plans found so far.
4. **Parking:** when an elevator is idle, it uses the call statistics in `history` to choose a waiting floor. It moves there only if the expected reduction in waiting cost is larger than the energy cost of moving. The chosen floor is returned in `parking`.

**Parameters** (pass in `params`):

| Parameter | Default | Meaning |
| --- | --- | --- |
| `alpha`, `beta`, `gamma` | 1/3 each | Weights of waiting, in-car time, and energy. These are hyperparameters, to be tuned separately |
| `p` | 2.0 | Waiting-time exponent; larger values penalize long waits more |
| `kappa` | 5.0 | Energy cost of one stop, in floors |
| `max_count` | 20000 | Plan evaluations per call (about 0.2 s); `None` for no limit |
| `max_passes` | 10 | Maximum local-search passes |
| `use_relocate`, `use_exchange` | `true` | Enable each local-search move |
| `park_window` | 3600 | Seconds of `history` used for the parking statistics |

Starting values per scenario (to be tuned):

| Scenario | `p` | `gamma` |
| --- | --- | --- |
| Exam period | 2 | 1 |
| Non-exam period | 1 | 5 |
| Event days | 2 | 3 |

Its tests are in [Testing/test_free_route_insertion.py](../Testing/test_free_route_insertion.py).

## look_early_reversal.py (Our Algorithm 2, Junho)

Ported from Junho's original script to the shared interface.

- **LOOK:** each car keeps its direction while it has stops ahead, boards only calls going its way, and reverses at the last stop.
- **Dispatch:** a new call goes to the car whose forecast cost rises least. The forecast cost is waiting person-seconds plus `ride_weight` × riding person-seconds.
- **Early reversal:** a car heading away from the call may turn back to fetch it directly, boarding only that call on the way. This is chosen when it picks the call up sooner and is still cheapest after adding `reversal_penalty`.
- **Stateless:** each call rebuilds the cars' direction and any reversal in progress from the input plans. When plain LOOK would take the same route as a reversal in progress, the plan cannot show the difference and the car is treated as running plain LOOK.

| Parameter | Default | Meaning |
| --- | --- | --- |
| `ride_weight` | 1.0 | Weight of riding time against waiting time in the forecast cost |
| `reversal_penalty` | 60.0 | Extra cost (person-seconds) of an early reversal |

Extra output: `cost` (total forecast cost) and `reversal_targets` (`{"<elevator id>": request id}` for cars currently reversing early).

Its tests are in [Testing/test_look_early_reversal.py](../Testing/test_look_early_reversal.py).
