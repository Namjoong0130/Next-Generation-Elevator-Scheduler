"""Shared helpers for testing algorithms against Algorithms/README.md.

* ``load_algorithms()`` finds every module in Algorithms/ that defines plan().
* ``check_output(obs, out)`` lists every way an output breaks the rules in
  Algorithms/README.md (an empty list means the output is valid).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

ALGORITHMS_DIR = Path(__file__).resolve().parent.parent / "Algorithms"


def load_algorithms() -> dict[str, ModuleType]:
    """Return {module name: module} for every Algorithms/*.py with a plan()."""
    found: dict[str, ModuleType] = {}
    for path in sorted(ALGORITHMS_DIR.glob("*.py")):
        if path.name.startswith("_"):
            continue
        mod_name = f"algorithms_{path.stem}"
        module = sys.modules.get(mod_name)
        if module is None:
            spec = importlib.util.spec_from_file_location(mod_name, path)
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module  # dataclasses look the module up
            spec.loader.exec_module(module)
        if callable(getattr(module, "plan", None)):
            found[path.stem] = module
    return found


def load_algorithm(name: str) -> ModuleType:
    """Load one algorithm module by file name (without .py)."""
    return load_algorithms()[name]


def check_output(obs: dict, out: dict) -> list[str]:
    """Return the list of rule violations of ``out`` for input ``obs``."""
    errors: list[str] = []
    if not isinstance(out, dict):
        return ["output is not a dict"]
    plans = out.get("plans")
    unassigned = out.get("unassigned")
    if not isinstance(plans, dict):
        return ["output has no 'plans' dict"]
    if not isinstance(unassigned, list):
        return ["output has no 'unassigned' list"]

    cfg = obs["config"]
    known = bool(cfg["destination_known"])
    capacity = int(cfg["capacity"])
    waiting = {int(r["id"]): r for r in obs.get("waiting", [])}
    onboard = {int(r["id"]): r for r in obs.get("onboard", [])}
    elevators = {int(e["id"]): e for e in obs["elevators"]}

    expected_keys = {str(eid) for eid in elevators}
    if set(plans) != expected_keys:
        errors.append(f"plans keys {sorted(plans)} != elevator ids {sorted(expected_keys)}")
        return errors

    seen_p: dict[int, str] = {}
    seen_d: dict[int, str] = {}
    for key, pl in plans.items():
        e = elevators[int(key)]
        if not isinstance(pl, list):
            errors.append(f"plan of elevator {key} is not a list")
            continue
        entries = []
        for en in pl:
            if (not isinstance(en, (list, tuple)) or len(en) != 2 or en[0] not in ("P", "D")
                    or not isinstance(en[1], int)):
                errors.append(f"elevator {key}: malformed entry {en!r}")
                continue
            entries.append((en[0], en[1]))
        raw = [(str(k), int(r)) for k, r in e.get("plan", [])]
        locked = min(int(e.get("locked", 0)), len(raw))
        if entries[:locked] != raw[:locked]:
            errors.append(f"elevator {key}: locked entries {raw[:locked]} changed to "
                          f"{entries[:locked]}")

        p_pos: dict[int, int] = {}
        for i, (kind, rid) in enumerate(entries):
            if i >= locked and rid not in waiting and rid not in onboard:
                errors.append(f"elevator {key}: entry {kind} {rid} refers to an unknown request")
                continue
            seen = seen_p if kind == "P" else seen_d
            if rid in seen:
                errors.append(f"request {rid}: more than one {kind} entry")
            seen[rid] = key
            if kind == "P":
                p_pos[rid] = i
                if rid in onboard and i >= locked:
                    errors.append(f"elevator {key}: P entry for on-board request {rid}")
            else:
                if rid in onboard and int(onboard[rid]["elevator"]) != int(key):
                    errors.append(f"elevator {key}: D entry for request {rid} riding "
                                  f"elevator {onboard[rid]['elevator']}")
                if rid in waiting:
                    if not known:
                        errors.append(f"elevator {key}: D entry for waiting request {rid} "
                                      f"with unknown destination")
                    elif rid not in p_pos:
                        errors.append(f"elevator {key}: D before P (or without P) for {rid}")

        # capacity: P adds n (waiting requests only), D subtracts n
        load = int(e["load"])
        for kind, rid in entries:
            req = waiting.get(rid) or onboard.get(rid)
            if req is None:
                continue
            if kind == "P" and rid in waiting:
                load += int(req["n"])
                if load > capacity:
                    errors.append(f"elevator {key}: load {load} exceeds capacity {capacity}")
                    break
            elif kind == "D":
                load -= int(req["n"])

    for rid, r in onboard.items():
        if seen_d.get(rid) != str(r["elevator"]):
            errors.append(f"on-board request {rid} has no D entry in elevator {r['elevator']}")
    for rid in waiting:
        if rid in seen_p and rid in unassigned:
            errors.append(f"request {rid} is both assigned and unassigned")
        if rid not in seen_p and rid not in unassigned:
            errors.append(f"waiting request {rid} is neither assigned nor unassigned")
        if known and rid in seen_p and seen_d.get(rid) != seen_p[rid]:
            errors.append(f"request {rid}: P without a D in the same elevator")
        if rid in seen_d and rid in seen_p and seen_d[rid] != seen_p[rid]:
            errors.append(f"request {rid}: P and D in different elevators")
    if len(set(unassigned)) != len(unassigned):
        errors.append("unassigned has duplicates")
    for rid in unassigned:
        if rid not in waiting:
            errors.append(f"unassigned id {rid} is not a waiting request")

    parking = out.get("parking")
    if parking is not None:
        if not isinstance(parking, dict):
            errors.append("parking is not a dict")
        else:
            for key, floor in parking.items():
                if key not in expected_keys or not isinstance(floor, int):
                    errors.append(f"parking entry {key!r}: {floor!r} is invalid")
    return errors
