"""RunResult: everything about one run, savable for the viewer (spec 8.4)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Union

FORMAT = "elevsim-result"
VERSION = 3   # 2: plans in frames, stop_served events, left_behind; 3: camera


@dataclass
class RunResult:
    scenario: dict
    algorithm: str
    end_reason: str
    final_time: int
    passengers: List[dict]
    elevator_stats: List[dict]
    stop_log: List[list]
    frames: Optional[list] = None
    error: Optional[str] = None
    camera: bool = True
    _metrics: Optional[dict] = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.end_reason == "done"

    def metrics(self, long_wait: int = 60) -> dict:
        from .grader import compute_metrics
        if long_wait == 60 and self._metrics is not None:
            return dict(self._metrics)
        m = compute_metrics(self, long_wait=long_wait)
        if long_wait == 60:
            self._metrics = m
        return dict(m)

    def stop_sequences(self) -> List[list]:
        """Per elevator: ``[time, floor, dir]`` for every door opening."""
        return [list(log) for log in self.stop_log]

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "version": VERSION,
            "scenario": self.scenario,
            "algorithm": self.algorithm,
            "camera": self.camera,
            "end_reason": self.end_reason,
            "error": self.error,
            "final_time": self.final_time,
            "metrics": {k: (None if isinstance(v, float) and v != v else v) for k, v in self.metrics().items()},
            "passengers": self.passengers,
            "elevator_stats": self.elevator_stats,
            "stop_log": self.stop_log,
            "frames": _json_safe_frames(self.frames),
        }

    def save(self, path: Union[str, Path]) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, separators=(",", ":"))
        return path

    @classmethod
    def load(cls, path: Union[str, Path]) -> "RunResult":
        with Path(path).open(encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("format") != FORMAT:
            raise ValueError(f"{path}: not an elevsim result file")
        if not isinstance(data.get("version"), int) or not 1 <= data["version"] <= VERSION:
            raise ValueError(f"{path}: result version {data.get('version')!r} is not supported "
                             f"(this elevsim reads versions 1..{VERSION})")
        return cls(
            scenario=data["scenario"],
            algorithm=data["algorithm"],
            end_reason=data["end_reason"],
            final_time=data["final_time"],
            passengers=data["passengers"],
            elevator_stats=data["elevator_stats"],
            stop_log=data["stop_log"],
            frames=data.get("frames"),
            error=data.get("error"),
            camera=data.get("camera", False),
        )

    def __repr__(self) -> str:
        cam = "" if self.camera else ", no camera"
        return (f"RunResult({self.algorithm}{cam} on {self.scenario.get('name')}: {self.end_reason}, "
                f"t={self.final_time}, passengers={len(self.passengers)})")


def _json_safe(obj):
    """Debug data with NaN/Infinity replaced by None (browsers cannot parse NaN in JSON)."""
    if isinstance(obj, float):
        return obj if obj == obj and obj not in (float("inf"), float("-inf")) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


def _json_safe_frames(frames):
    if frames is None:
        return None
    return [dict(f, debug=_json_safe(f["debug"])) if "debug" in f else f for f in frames]
