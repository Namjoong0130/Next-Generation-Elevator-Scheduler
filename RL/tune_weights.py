"""Find FreeRouteInsertion's best parameters for each Postech situation with reinforcement learning.

    python RL/tune_weights.py                    # exam, non_exam and event
    python RL/tune_weights.py exam --iterations 10 --restarts 1

RL/report.html opens in the browser and follows the training; RL/results.json keeps the parameters and every number
in the report. Each finished situation is saved, so training can be stopped and continued with the remaining ones.

Method: REINFORCE (policy gradient) with a Gaussian policy over the parameters (see env.py for the action and the
reward).

Exploration: the first iterations sample the whole range evenly, and the best few sets are run again on new
scenarios; the policy starts at the winner. (Starting at the defaults instead got stuck near them: in the exam
period random search then found better parameters.) After that, each iteration:

1. sample ``batch`` parameter sets from the policy N(mu, sigma);
2. run each one on the same few new scenarios; reward = -cost;
3. advantage = the reward's rank in the batch, scaled to mean 0 and variance 1 (ranks, so that a few very bad sets
   do not decide the direction);
4. move mu and sigma along the natural policy gradient, towards the parameter sets that did better.

Training repeats from ``restarts`` random seeds. The final mu of each restart is compared on validation scenarios
that training never saw, and the best is kept (or the defaults, if nothing beats them). As a check that learning
helps, random search gets as many training runs as one restart and is scored on the same validation scenarios.
Then evaluate.py measures the result on a third, untouched set.
"""

from __future__ import annotations

import argparse
import math
import random
import time
import webbrowser
from pathlib import Path

import report
from env import DEFAULT, OBJECTIVES, SPACE, TRAIN, VALIDATION, TuningEnv, mean, to_params
from evaluate import evaluate

SIGMA_START, SIGMA_MIN, SIGMA_MAX = 0.15, 0.03, 0.4
EXPLORE = 0.2              # share of the iterations that explore the whole range
FINALISTS = 8              # sets run again after exploring
LR_MU, LR_SIGMA = 1.0, 0.3
SEEDS_PER_RESTART = 50_000


def advantages(rewards):
    """Ranks of the rewards (best highest), scaled to mean 0 and variance 1."""
    n = len(rewards)
    order = sorted(range(n), key=lambda i: rewards[i])
    adv = [0.0] * n
    for rank, i in enumerate(order):
        adv[i] = (rank - (n - 1) / 2) / math.sqrt((n * n - 1) / 12)
    return adv


def explore(env, iterations, batch, scenarios, rng, first):
    """Start action: the best of evenly sampled ones, confirmed on new scenarios. Uses ``iterations`` iterations."""
    tried = []
    for it in range(iterations - 1):
        actions = [[rng.random() for _ in SPACE] for _ in range(batch)]
        begin = first + it * scenarios
        tried += zip(env.rewards([to_params(a) for a in actions], range(begin, begin + scenarios)), actions)
    finalists = [a for _, a in sorted(tried, reverse=True)[:FINALISTS]]
    begin, count = first + (iterations - 1) * scenarios, max(1, scenarios * batch // max(1, len(finalists)))
    rewards = env.rewards([to_params(a) for a in finalists], range(begin, begin + count))
    return list(max(zip(rewards, finalists))[1])


def reinforce(env, iterations, batch, scenarios, seed, log=print, progress=None):
    """Train one policy. Returns (mu, sigma, history); ``progress(history)`` is called after every iteration."""
    rng = random.Random(f"{env.situation}-{seed}")
    first = TRAIN + seed * SEEDS_PER_RESTART        # every restart has its own scenarios
    exploring = max(2, round(EXPLORE * iterations))
    mu = explore(env, exploring, batch, scenarios, rng, first)
    if log:
        log(f"    explored, start at {to_params(mu)}")
    first += SEEDS_PER_RESTART // 2
    sigma, history = [SIGMA_START] * len(SPACE), []
    for it in range(max(0, iterations - exploring)):
        noise = [[rng.gauss(0, 1) for _ in mu] for _ in range(batch)]
        params = [to_params([m + s * z for m, s, z in zip(mu, sigma, zs)]) for zs in noise]
        begin = first + it * scenarios              # new scenarios every iteration
        rewards = env.rewards(params, range(begin, begin + scenarios))
        adv = advantages(rewards)
        for j in range(len(mu)):
            # natural gradient: d log pi / d mu = z / sigma and d log pi / d log sigma = z^2 - 1, times the
            # inverse Fisher information (sigma^2 and 1/2)
            g_mu = sigma[j] * mean([a * zs[j] for a, zs in zip(adv, noise)])
            g_sigma = mean([a * (zs[j] ** 2 - 1) for a, zs in zip(adv, noise)]) / 2
            mu[j] = min(max(mu[j] + LR_MU * g_mu, 0.0), 1.0)
            sigma[j] = min(max(sigma[j] * math.exp(LR_SIGMA * g_sigma), SIGMA_MIN), SIGMA_MAX)
        history.append({"iteration": exploring + it + 1, "mean_cost": round(-mean(rewards), 4),
                        "params": to_params(mu), "sigma": [round(s, 3) for s in sigma]})
        if progress:
            progress(history)
        if log and (exploring + it + 1) % 5 == 0:
            log(f"    iteration {exploring + it + 1:3d}  batch cost {-mean(rewards):.3f}  {to_params(mu)}")
    return mu, sigma, history


def random_search(env, iterations, batch, scenarios):
    """The best uniformly random parameter set of every batch (same number of training runs as reinforce)."""
    rng, best = random.Random(f"{env.situation}-random"), []
    for it in range(iterations):
        params = [to_params([rng.random() for _ in SPACE]) for _ in range(batch)]
        first = TRAIN + 500_000 + it * scenarios
        rewards = env.rewards(params, range(first, first + scenarios))
        best.append(params[max(range(batch), key=rewards.__getitem__)])
    return best


def tune(situation, args, show) -> dict:
    """Train, choose and evaluate. ``show(partial result)`` updates the report."""
    started = time.time()
    val = range(VALIDATION, VALIDATION + args.validation)
    restarts = []

    def status(text):
        show({"status": text, "objective": OBJECTIVES[situation], "restarts": restarts})
        print(f"  {text}")

    with TuningEnv(situation, args.workers) as env:
        for k in range(args.restarts):
            text = f"Training, run {k + 1} of {args.restarts}"
            status(text)
            progress = lambda history: show({"status": f"{text}, iteration {history[-1]['iteration']} of {args.iterations}",
                                             "objective": OBJECTIVES[situation],
                                             "restarts": restarts + [{"history": history}]})
            mu, _, history = reinforce(env, args.iterations, args.batch, args.scenarios, k, progress=progress)
            restarts.append({"params": to_params(mu), "history": history})
        status("Random search, for comparison")
        picks = random_search(env, args.iterations, args.batch, args.scenarios)
        status("Choosing the best run on validation scenarios")
        costs = [-r for r in env.rewards([r["params"] for r in restarts] + picks, val)]
        for r, c in zip(restarts, costs):
            r["validation_cost"] = round(c, 4)
            print(f"    RL             cost {c:.3f}  {r['params']}")
        c, p = min(zip(costs[len(restarts):], picks), key=lambda x: x[0])
        print(f"    random search  cost {c:.3f}  {p}")
        best = min(range(len(restarts)), key=lambda i: restarts[i]["validation_cost"])
        improved = restarts[best]["validation_cost"] < 1.0
        params = restarts[best]["params"] if improved else DEFAULT
        status("Final check on unseen scenarios")
        test = evaluate(env, params, args.test)
        print(f"  {env.runs} simulations, {(time.time() - started) / 60:.0f} min")
    return {"params": params, "kept_restart": best if improved else None,
            "validation_cost": restarts[best]["validation_cost"] if improved else 1.0,
            "objective": OBJECTIVES[situation], "default": DEFAULT, "space": SPACE,
            "simulations": env.runs,
            "random_search": {"params": p, "validation_cost": round(c, 4)},
            "restarts": restarts, "test": test}


def main() -> None:
    ap = argparse.ArgumentParser(description="Tune FreeRouteInsertion for each Postech situation with RL.")
    ap.add_argument("situations", nargs="*", help=f"any of {', '.join(OBJECTIVES)} (default: all)")
    ap.add_argument("--iterations", type=int, default=30)
    ap.add_argument("--batch", type=int, default=32, help="parameter sets per iteration")
    ap.add_argument("--scenarios", type=int, default=6, help="scenarios per iteration")
    ap.add_argument("--restarts", type=int, default=3, help="independent training runs")
    ap.add_argument("--validation", type=int, default=40, help="validation scenarios")
    ap.add_argument("--test", type=int, default=200, help="test scenarios")
    ap.add_argument("--workers", type=int, default=None,
                    help="CPU cores to use: fewer is quieter, more is faster (default: half of them)")
    ap.add_argument("--out", type=Path, default=report.FOLDER, help="folder for results.json and report.html")
    ap.add_argument("--no-browser", action="store_true", help="do not open the report")
    args = ap.parse_args()
    unknown = set(args.situations) - set(OBJECTIVES)
    if unknown:
        ap.error(f"unknown situation {', '.join(sorted(unknown))}")
    results = report.load(args.out)
    page = report.write(results, args.out)
    if not args.no_browser:
        webbrowser.open(page.as_uri())
    try:
        for situation in args.situations or OBJECTIVES:
            print(situation)
            results[situation] = tune(situation, args,
                                      lambda partial: report.write({**results, situation: partial}, args.out))
            report.save(results, args.out)
            report.write(results, args.out)
    except KeyboardInterrupt:
        report.write(results, args.out)
        raise SystemExit("\nstopped; finished situations are saved")
    print(f"report: {page}")


if __name__ == "__main__":
    main()
