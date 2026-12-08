"""The building's elevator values (floor heights, speed, acceleration, door times), kept in one file.

``config/elevator.json`` at the project root holds a ``time_model`` object in the same format as a scenario's
(spec 3, docs/physics.md). New scenarios take it from there: ``generate`` (unless it is given ``T_floor`` /
``T_stop`` or a time model), ``python -m elevsim.generate``, ``python -m elevsim.bench`` and the Live server.
A scenario file keeps the values it was made with, so changing the config never changes old scenarios or results.

Set the environment variable ``ELEVSIM_CONFIG`` to use another file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from .physics import AnyTimeModel, RealisticTimeModel, time_model_from_dict

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "elevator.json"


def config_path() -> Path:
    return Path(os.environ.get("ELEVSIM_CONFIG") or CONFIG_PATH)


def load_config() -> dict:
    """The config file as a dict; {} when there is none."""
    path = config_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"{path}: not valid JSON ({e})") from None
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a JSON object")
    unknown = sorted(set(data) - {"time_model"})
    if unknown:
        raise ValueError(f"{path}: unknown keys {unknown}")
    return data


def default_time_model() -> AnyTimeModel:
    """The time model new scenarios use: the config's, or the realistic defaults when there is no config file."""
    data = load_config().get("time_model")
    if data is None:
        return RealisticTimeModel()
    try:
        return time_model_from_dict(data)
    except (TypeError, ValueError) as e:
        raise ValueError(f"{config_path()}: time_model: {e}") from None
