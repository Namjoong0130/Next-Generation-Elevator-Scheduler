# RL

Reinforcement learning that finds the best parameters (α, β, γ, p, κ) of the score J for each Postech situation (exam
period, non-exam period and Postech Visitation) and each algorithm that uses J:
[free_route_insertion.py](../Algorithms/free_route_insertion.py) and
[look_early_reversal.py](../Algorithms/look_early_reversal.py) (which also has its reversal penalty R).

| File | Purpose |
| --- | --- |
| `env.py` | The environment: action (parameters), reward (measured results), objective of each situation |
| `tune_weights.py` | Training (REINFORCE), choice of the best run and final check |
| `evaluate.py` | Compares the tuned and default parameters and the other algorithms on unseen scenarios |
| `report.py` | Draws the results page, `report.html` |
| `results/<algorithm>.json`, `report.html` | Written by the training: parameters with every number, and the results page |
| `train.py`, [rl_policy.py](../Algorithms/rl_policy.py) | Placeholders for an RL algorithm that dispatches the cars itself (the comparison approach); not written yet |

## How it works

- **Episode:** one simulated run of 30 minutes. The agent picks the parameters at the start and gets one reward at the
  end.
- **Action:** β, γ, p and κ (and R for LookEarlyReversal), with α fixed at 1 because only the ratios of α, β and γ
  matter (R is counted in units of α for the same reason). All but p are searched on a logarithmic scale.
- **Reward:** minus the cost, a weighted average of results relative to FreeRouteInsertion with default parameters on
  the same people (1.0 = as good as that, 0.9 = 10% better), for both algorithms, so their costs can be compared. It
  never uses the score J, which changes with the parameters.
- **Scenarios:** training, choosing the best restart, and the final evaluation each use different people.
- **Check:** random search gets as many training runs as one restart, to see whether learning helps.

Time matters most in the exam period and for Postech Visitation, energy outside the exam period. The exact shares are an
assumption (`OBJECTIVES` in `env.py`); after changing them, train again:

| Situation | Average wait | Average ride | Energy (D + 5·S) |
| --- | --- | --- | --- |
| Exam period | 40% | 40% | 20% |
| Non-exam period | 20% | 20% | 60% |
| Postech Visitation | 40% | 40% | 20% |

## Run

Standard library only. No GPU: the time goes into the simulator, which is plain Python.

```text
python RL/tune_weights.py                  # FreeRouteInsertion, all three situations; opens the results page
python RL/tune_weights.py --algorithm look # LookEarlyReversal
python RL/tune_weights.py exam             # one situation, keeping the results of the others
python RL/tune_weights.py --workers 2      # fewer CPU cores: quieter but slower (default: half of them)
python RL/evaluate.py                      # repeat the final check for everything saved (after tuning both)
python RL/report.py                        # open the results page again
```

On a Mac, `taskpolicy -b python RL/tune_weights.py` runs it in the background: slowest and quietest.

The results page follows the training (it reloads every 5 seconds) and shows the best algorithm of each situation and,
for each algorithm and situation, the change against its default parameters, the tuned values, the learning curves and a comparison with the other algorithms. Each finished
situation is saved, so you can stop with Ctrl+C and train the remaining ones later.

To see it in the simulator, start `python -m elevsim.serve`, open the Live tab, then ⚙ Parameters and "Run RL": it replays
the saved training and can apply the tuned values. It does not train anything.
