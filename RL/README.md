# RL

Reinforcement-learning experiments. To be written next week.

Planned uses:
1. **RL-based scheduling algorithm**: the comparison approach in the project plan. Its trained policy is served through [Algorithms/rl_policy.py](../Algorithms/rl_policy.py) with the same `plan(obs, params)` interface as the other algorithms.
2. **Hyperparameter tuning**: compare against the RL results to fine-tune `alpha`, `beta`, `gamma` of [Algorithms/free_route_insertion.py](../Algorithms/free_route_insertion.py).

| File | Purpose |
| --- | --- |
| `env.py` | RL environment that wraps the team simulator (state, action, reward) |
| `train.py` | Training script for the RL policy |
| `evaluate.py` | Runs trained policies and the other algorithms on the same request data |
| `tune_weights.py` | Tunes `alpha`, `beta`, `gamma` of free_route_insertion using the RL results |
