# Testing

Tests for the algorithms in [Algorithms/](../Algorithms/). The algorithm files contain only the algorithm; every test lives here.

## Run

From the repository root:

```
python -m unittest discover -s Testing -v
```

Python 3.10+, standard library only.

The simulator and FIFO tests use pytest (`python -m pip install pytest`). `python -m pytest` runs them together with
the tests above; without pytest, unittest discovery skips them.

## Files

| File | Purpose |
| --- | --- |
| `contract.py` | Finds every `Algorithms/*.py` that defines `plan` (`load_algorithms`), and checks an output against the rules of [Algorithms/README.md](../Algorithms/README.md) (`check_output`) |
| `scenarios.py` | Standard input scenarios (`standard_scenarios`), each in both destination-known and destination-unknown mode |
| `test_contract.py` | Common tests, run on every algorithm and every scenario |
| `test_checker.py` | Tests of the checker itself: deliberately broken outputs must be reported |
| `test_sim.py` | Simulator, plans, capacity, route timing, grader and FIFO (pytest) |
| `test_sim_bridge.py` | The `plan(obs)` algorithms running on the simulator through `elevsim/obs_bridge.py`: everyone is delivered, every output follows the rules, and `obs` is built correctly |
| `test_<algorithm>.py` | Tests specific to one algorithm (its own numbers and behaviour) |

## Common tests (every algorithm)

A new algorithm file is picked up automatically as soon as it defines `plan(obs, params)`. On every scenario it must:

- **Follow the rules:** return an output that satisfies [Algorithms/README.md](../Algorithms/README.md):
  - the required keys are present;
  - locked entries are kept first and unchanged;
  - every on-board request has its `D`;
  - each request has at most one `P` and one `D`, with `P` before `D`, in one elevator;
  - capacity is never exceeded;
  - every waiting request is either assigned or unassigned.
- **Leave out groups that can never fit:** a group larger than the capacity is in `unassigned`.
- **Be deterministic:** the same input gives the same output.
- **Be stateless:** an unrelated call in between does not change the output.
- **Leave the input alone:** `obs` is not modified.

Scenarios covered:
- an empty building
- a single call
- many calls
- plans from an earlier call
- passengers on board without a plan
- a locked pickup
- a locked drop-off of a passenger who has already left
- tight capacity
- an oversize group
- a moving car
- idle cars with call history

## Adding tests for an algorithm

Create `Testing/test_<file name>.py`. Load the algorithm with `contract.load_algorithm("<file name>")` and write `unittest` tests for its own behaviour. See [test_free_route_insertion.py](test_free_route_insertion.py) for an example.
