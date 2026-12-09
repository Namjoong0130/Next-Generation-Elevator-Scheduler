# Elevator-Scheduler

2026-2 CSED331 Algorithm PBL2, Team 1

## Project overview

Design an elevator scheduling algorithm for the POSTECH Library that can adjust its performance objectives based on usage patterns.

## Problem setting

The current problem formulation assumes that the library elevators operate using the SCAN algorithm. Since SCAN may be inefficient under different demand conditions, we explore operating and dispatching methods that are better suited to each situation.

> The assumption that the library uses SCAN is based on our inference.

A conventional elevator controller sees only its buttons, so it cannot tell how many people are waiting behind a lit
hall button. We assume hall cameras that count the people waiting at each floor for each direction, and measure how
much scheduling improves when the algorithm can use these counts.

## Research goals

- Propose an elevator scheduling algorithm applicable to the POSTECH Library.
- Compare the existing approach, an RL-based approach, and our proposed algorithm using the same system configuration and request data.
- Consider different objectives for different situations, such as reducing waiting time or energy consumption.
- Measure how much knowing the number of people waiting (from hall cameras) improves the results, compared with conventional controllers that see only the buttons.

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
| SCAN | Jooyeong | [Algorithms/scan.py](Algorithms/scan.py) |

## Simulator

The shared simulator (`elevsim/`), grader and replay viewer are specified in [docs/spec.md](docs/spec.md). Algorithms
see lit hall and car buttons, each car's load, and the number of people waiting at each floor for each direction (hall
cameras), but never anyone's destination before they board. Running with `camera=False` (`--no-camera`) hides the
waiting counts, as in a conventional controller. Each algorithm is a subclass of `elevsim.Algorithm` that edits each
car's plan of stops; the simulator drives the cars.

**Elevator values in one place.** [config/elevator.json](config/elevator.json) holds the building's floor height,
maximum speed, acceleration, door times and seconds per tick. New scenarios (`elevsim.generate`, `elevsim.bench`, the
Live tab) use the realistic time model with these values: acceleration, braking distance and times in seconds. Edit
the file to change them; each scenario file keeps the values it was made with, so old scenarios and results do not
change. `--simple` gives the simple model instead (one floor per `T_floor` ticks, no acceleration), which
[Scenarios/example.json](Scenarios/example.json) uses. See [docs/physics.md](docs/physics.md) for the parameters,
the values and their sources. Run tables show wait and journey times in seconds.

See [Algorithms/README.md](Algorithms/README.md) for the rules every algorithm file follows.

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
python -m elevsim.run Scenarios/example.json Algorithms.free_route_insertion:FreeRouteInsertion Algorithms.look_early_reversal:LookEarlyReversal --out runs/
python -m elevsim.run Scenarios/example.json Algorithms.free_route_insertion:FreeRouteInsertion --no-camera --out runs/
python -m elevsim.grader "runs/*.json" --csv runs/table.csv
python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.02 --pattern uniform --seed 1 --capacity 15 -o Scenarios/u1.json
```

Viewer: open [Visualization/viewer.html](Visualization/viewer.html) in a browser and drag saved result files onto it
to replay and compare them. For the Live tab (add people by dragging and watch the algorithms react), run
`python -m elevsim.serve` and open the address it prints. See [Visualization/README.md](Visualization/README.md).

## Input format

Each request is `Rᵢ = (tᵢ, sᵢ, dᵢ, nᵢ)`:

- `tᵢ`: call occurrence time
- `sᵢ`: departure floor
- `dᵢ`: destination floor
- `nᵢ`: number of people waiting for the request

The algorithm never sees the requests themselves. Hall cameras show how many people are waiting at each floor for each
direction (the sum of `nᵢ` over the requests still waiting there). A destination `dᵢ` becomes known only when the
passenger has boarded and pressed a car button.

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
├── config/          elevator.json: floor heights, speed, acceleration, door times (see docs/physics.md)
├── elevsim/           shared simulator, grader, scenario generator, benchmark and live server (see docs/spec.md)
├── Algorithms/        one file per scheduling algorithm (see Algorithms/README.md)
├── Scenarios/         scenario JSON files
├── docs/              simulator specification and algorithm notes
├── RL/                reinforcement-learning training, evaluation and weight tuning (see RL/README.md)
├── Testing/           common tests run on every algorithm (see Testing/README.md)
└── Visualization/     viewer: replay, live mode and analysis (see Visualization/README.md)
```

- **Algorithms/**: only the decision logic. Each file defines an `elevsim.Algorithm` subclass that sees the buttons and car states and edits each elevator's plan of stops, as described in [Algorithms/README.md](Algorithms/README.md). No simulator, request generator, or metrics code goes here.
- **RL/**: training and evaluation of the RL-based comparison algorithm, and tuning of our algorithm's weights against it. See [RL/README.md](RL/README.md).
- **Testing/**: tests kept out of the algorithm files. The common tests run every algorithm on the same scenarios; each algorithm can also have its own tests. See [Testing/README.md](Testing/README.md).
- **Visualization/**: code that shows how elevators move and compares the algorithms' results. See [Visualization/README.md](Visualization/README.md).

## References

- Elevator Scheduling Algorithms: FCFS, SSTF, SCAN and LOOK
- The Elevator Problem
