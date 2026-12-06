# Elevator-Scheduler

2026-2 CSED331 Algorithm PBL2, Team 1

## Project overview

Design an elevator scheduling algorithm for the POSTECH Library that can adjust its performance objectives based on usage patterns.

## Problem setting

The current problem formulation assumes that the library elevators operate using the SCAN algorithm. Since SCAN may be inefficient under different demand conditions, we explore operating and dispatching methods that are better suited to each situation.

> The assumption that the library uses SCAN is based on our inference.

## Research goals

- Propose an elevator scheduling algorithm applicable to the POSTECH Library.
- Compare the existing approach, an RL-based approach, and our proposed algorithm using the same system configuration and request data.
- Consider different objectives for different situations, such as reducing waiting time or energy consumption.

## Scenarios

| Scenario | Key characteristics | Primary objective | Initial idea |
| --- | --- | --- | --- |
| Exam period | High student usage and potentially irregular call patterns | Time efficiency and shorter waiting times | Scheduling that responds to congested requests |
| Non-exam period | Relatively routine demand | Energy savings | Scheduling that reduces unnecessary travel |
| Event days, such as high school student visits | Movement patterns may vary depending on the event | Predictable and efficient operation | Consider using the LOOK algorithm to serve requests in one direction |
| Other situations | Requires further investigation | Depends on the situation | Define later |

## Algorithm design and comparison plan

- **Existing approach:** SCAN, assumed to be the library's current operating method
- **Comparison approach:** RL-based algorithm
- **Proposed approach:** our team's own algorithm
- **Predictive parking:** choose where elevators wait based on anticipated demand when requests are sparse or elevators are idle.
- Keep experimental conditions (number of elevators, number of floors, capacity, request data) the same across comparisons.
- Scenario-specific performance scores and detailed evaluation metrics will be defined later.

### Algorithms and owners

| Algorithm | Owner | File |
| --- | --- | --- |
| Our Algorithm: free-route cost-based insertion | Namjoong | [Algorithms/free_route_insertion.py](Algorithms/free_route_insertion.py) |
| Our Algorithm 2: LOOK with cost-based early reversal | Junho | [Algorithms/look_early_reversal.py](Algorithms/look_early_reversal.py) |
| LOOK | Aditi | TBD |
| FIFO | Chansol | [Algorithms/fifo.py](Algorithms/fifo.py) ([notes](docs/fifo.md)) |
| SCAN | Jooyeong | TBD |

## Simulator

The shared simulator (`elevsim/`), grader and replay viewer are specified in [docs/spec.md](docs/spec.md). It runs at
button level: algorithms see lit hall and car buttons and each car's load, never the number of people waiting or their
destinations before they board (`nᵢ` is used only by the simulator, for capacity). Each algorithm is a subclass of
`elevsim.Algorithm` that edits each car's plan of stops; the simulator drives the cars.

Algorithms written for the `plan(obs)` interface ([Algorithms/README.md](Algorithms/README.md)) run on the simulator
through a bridge ([elevsim/obs_bridge.py](elevsim/obs_bridge.py)): [Algorithms/sim_bridge.py](Algorithms/sim_bridge.py)
wraps `free_route_insertion` and `look_early_reversal` as `FreeRouteInsertion` and `LookEarlyReversal`. The bridge
builds `obs` from the buttons only: each lit hall button is a waiting request with `n = 1` and an unknown destination
(`destination_known = false`), and each lit car button is an on-board request.

```python
from elevsim import run
from Algorithms.fifo import Fifo

result = run(Fifo, "Scenarios/example.json")
print(result.metrics())
result.save("runs/example__FIFO.json")
```

Command line (from the repository root):

```text
python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo --out runs/
python -m elevsim.run Scenarios/example.json Algorithms.sim_bridge:FreeRouteInsertion Algorithms.sim_bridge:LookEarlyReversal --out runs/
python -m elevsim.grader "runs/*.json" --csv runs/table.csv
python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.02 --pattern uniform --seed 1 --capacity 15 -o Scenarios/u1.json
```

Replay: open [Visualization/viewer.html](Visualization/viewer.html) in a browser and drag a saved result file onto it.

## Input format

Each request is `Rᵢ = (tᵢ, sᵢ, dᵢ, nᵢ)`:

- `tᵢ`: call occurrence time
- `sᵢ`: departure floor
- `dᵢ`: destination floor
- `nᵢ`: number of people waiting for the request

Only the simulator knows `dᵢ` and `nᵢ`. As in a real elevator, an algorithm learns a destination only when the
passenger has boarded and pressed a car button, and it never sees `nᵢ` (it sees how many people are in each car).

## Initial system conditions

- Two elevators
- Each floor has separate up and down call buttons
- 100 floors in the initial simulation
- The elevators are adjacent; the distance between them is not considered
- Requests that exceed the maximum capacity are excluded from the input

These are initial assumptions and may change as needed.

## Items to decide

- The number of floors and elevator configuration to use when comparing against actual library conditions
- Scenario-specific optimization objectives and performance scoring functions
- Evaluation metrics for measuring waiting time, travel time, and energy savings
- Demand patterns for each event and the prediction method for predictive parking
- The RL algorithm and its training and evaluation conditions

## Repository layout

```
Elevator-Scheduler/
├── README.md          this file
├── elevsim/           shared simulator, grader and scenario generator (see docs/spec.md)
├── Algorithms/        one file per scheduling algorithm (see Algorithms/README.md)
├── Scenarios/         scenario JSON files
├── docs/              simulator specification and algorithm notes
├── RL/                reinforcement-learning training, evaluation and weight tuning (see RL/README.md)
├── Testing/           common tests run on every algorithm (see Testing/README.md)
└── Visualization/     tools for visualizing simulations and comparing results (see Visualization/README.md)
```

- **Algorithms/**: only the decision logic. Each file takes the current state and returns the stop plan of every elevator, through the shared interface described in [Algorithms/README.md](Algorithms/README.md). No simulator, request generator, or metrics code goes here.
- **RL/**: training and evaluation of the RL-based comparison algorithm, and tuning of our algorithm's weights against it. See [RL/README.md](RL/README.md).
- **Testing/**: tests kept out of the algorithm files. The common tests run every algorithm on the same scenarios and check the rules of [Algorithms/README.md](Algorithms/README.md); each algorithm can also have its own test file. See [Testing/README.md](Testing/README.md).
- **Visualization/**: code that shows how elevators move and compares the algorithms' results. See [Visualization/README.md](Visualization/README.md).

## References

- Elevator Scheduling Algorithms: FCFS, SSTF, SCAN and LOOK
- The Elevator Problem
