"""The plan(obs) algorithms of this folder, wrapped to run on the shared simulator.

Owner of the wrappers: Chansol. The algorithms themselves are unchanged; see
elevsim/obs_bridge.py for how the simulator's button-level view is turned into
``obs`` and how the returned plans become stops.

    python -m elevsim.run Scenarios/example.json Algorithms.sim_bridge:FreeRouteInsertion Algorithms.sim_bridge:LookEarlyReversal

This module defines no ``plan`` function, so the plan(obs) contract tests skip it.
"""

from elevsim.obs_bridge import ObsBridge

from Algorithms import free_route_insertion as _fri
from Algorithms import look_early_reversal as _ler


class FreeRouteInsertion(ObsBridge):
    """Our Algorithm (Namjoong): free-route cost-based insertion."""

    name = "FreeRouteInsertion"
    plan_fn = staticmethod(_fri.plan)


class LookEarlyReversal(ObsBridge):
    """Our Algorithm 2 (Junho): LOOK with cost-based early reversal."""

    name = "LookEarlyReversal"
    plan_fn = staticmethod(_ler.plan)
