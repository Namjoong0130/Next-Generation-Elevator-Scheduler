# Testing

Tests for the simulator and the algorithms in [Algorithms/](../Algorithms/). The algorithm files contain only the
algorithm; every test lives here.

## Run

From the repository root:

```
python -m pytest            # every test (python -m pip install pytest)
python -m pytest -q Testing/test_algorithms.py    # only the algorithm tests
```

Python 3.10+. The algorithm tests also run without pytest: `python -m unittest discover -s Testing -v` (the pytest
files are skipped then).

## Files

| File | Purpose |
| --- | --- |
| `test_algorithms.py` | Common tests run on every algorithm, plus tests specific to free_route_insertion and look_early_reversal (unittest) |
| `test_sim.py` | Simulator, plans, capacity, hall cameras, route timing, grader and FIFO (pytest) |
| `test_config.py` | `config/elevator.json`: the project file is valid, values and mistakes, missing file, `generate` and its command line use it |
| `test_realistic.py` | Realistic time model: travel times by hand, braking and stoppable floors, `route_times` against the simulation on random plans and parameters, every algorithm delivers everyone, scenario format (pytest) |

## Common tests (every algorithm)

Every `elevsim.Algorithm` subclass defined in an `Algorithms/*.py` file is picked up automatically. On every standard
scenario, with and without hall cameras, it must:

- **Finish without an error** and **deliver everyone**.
- **Be deterministic:** two runs on the same scenario give the same stops.

Our two algorithms are also checked to drop riders off before picking up when the car is full (nobody left behind).

Standard scenarios (`standard_scenarios()` in `test_algorithms.py`):

- the worked example ([Scenarios/example.json](../Scenarios/example.json));
- four traffic patterns (uniform, up peak, down peak, lunch), each with unlimited capacity and with capacity 3;
- three cars with slow floors and doors;
- 100 floors with capacity 10;
- the three Postech tests (exam, non-exam, Postech Visitation): floors 1–6, 2 cars, capacity 12
  (`postech_scenario()` in [elevsim/generate.py](../elevsim/generate.py)).

## Adding tests for an algorithm

Add a `unittest.TestCase` to `test_algorithms.py`, or create `Testing/test_<file name>.py`. Get the class from
`ALGORITHMS["<class name>"]` (or import it), run it with `elevsim.run`, and check the result: `end_reason`,
`metrics()`, `stop_sequences()`, `passengers`, and `frames` (each frame's `debug` holds what the algorithm passed to
`ctx.debug`). See the `FreeRouteInsertionTests` and `LookEarlyReversalTests` classes for examples.
