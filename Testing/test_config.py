"""Tests for config/elevator.json: the elevator values new scenarios use (docs/physics.md section 1)."""

import json
import os
import unittest
from pathlib import Path

from elevsim import RealisticTimeModel, TimeModel
from elevsim.config import CONFIG_PATH, default_time_model, load_config
from elevsim.generate import generate, main as generate_main

ROOT = Path(__file__).resolve().parent.parent


class ConfigFile(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("ELEVSIM_CONFIG")
        self.tmp = ROOT / "runs" / "_test_config"
        self.tmp.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        if self.old is None:
            os.environ.pop("ELEVSIM_CONFIG", None)
        else:
            os.environ["ELEVSIM_CONFIG"] = self.old
        for p in self.tmp.glob("*"):
            p.unlink()
        self.tmp.rmdir()

    def use(self, data) -> Path:
        path = self.tmp / "elevator.json"
        path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        os.environ["ELEVSIM_CONFIG"] = str(path)
        return path

    def test_project_config_is_valid_and_realistic(self):
        self.assertEqual(CONFIG_PATH, ROOT / "config" / "elevator.json")
        os.environ.pop("ELEVSIM_CONFIG", None)
        tm = default_time_model()
        self.assertIsInstance(tm, RealisticTimeModel)
        self.assertEqual(tm.to_dict(), json.loads(CONFIG_PATH.read_text(encoding="utf-8"))["time_model"])

    def test_values_come_from_the_file(self):
        self.use({"time_model": {"kind": "realistic", "v_max": 2.5, "dwell": 4.0, "floor_height": [5.0, 3.5, 3.5]}})
        tm = default_time_model()
        self.assertEqual((tm.v_max, tm.dwell, tm.floor_height), (2.5, 4.0, (5.0, 3.5, 3.5)))
        self.assertEqual(tm.accel, RealisticTimeModel().accel)      # missing keys keep their defaults

    def test_simple_model_can_be_configured(self):
        self.use({"time_model": {"kind": "simple", "T_floor": 2, "T_stop": 3}})
        tm = default_time_model()
        self.assertIsInstance(tm, TimeModel)
        self.assertEqual((tm.T_floor, tm.T_stop), (2, 3))

    def test_missing_file_means_realistic_defaults(self):
        os.environ["ELEVSIM_CONFIG"] = str(self.tmp / "none.json")
        self.assertEqual(load_config(), {})
        self.assertEqual(default_time_model(), RealisticTimeModel())

    def test_mistakes_are_errors(self):
        for bad in ({"time_modl": {}}, {"time_model": {"kind": "realistic", "vmax": 2}},
                    {"time_model": {"kind": "fast"}}, "[1, 2]", "{not json"):
            self.use(bad)
            with self.assertRaises(ValueError, msg=bad):
                default_time_model()

    def test_generate_uses_the_config_unless_told_otherwise(self):
        self.use({"time_model": {"kind": "realistic", "v_max": 2.0, "tick_seconds": 0.25}})
        sc = generate(10, 2, 100, 0.05, seed=1)
        self.assertEqual((sc.time_model.kind, sc.time_model.v_max, sc.time_model.tick_seconds), ("realistic", 2.0, 0.25))
        self.assertEqual(generate(10, 2, 100, 0.05, seed=1, T_floor=2).time_model, TimeModel(2, 2))
        self.assertEqual(generate(10, 2, 100, 0.05, time_model=TimeModel()).time_model, TimeModel())

    def test_generate_cli(self):
        self.use({"time_model": {"kind": "realistic", "v_max": 2.0}})
        out = self.tmp / "s.json"
        generate_main(["--floors", "10", "--duration", "50", "-o", str(out)])
        tm = json.loads(out.read_text(encoding="utf-8"))["time_model"]
        self.assertEqual((tm["kind"], tm["v_max"], tm["tick_seconds"]), ("realistic", 2.0, 0.5))   # written in full
        generate_main(["--floors", "10", "--duration", "50", "--tick-seconds", "0.1", "-o", str(out)])
        self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["time_model"]["tick_seconds"], 0.1)
        generate_main(["--floors", "10", "--duration", "50", "--simple", "--t-floor", "3", "-o", str(out)])
        tm = json.loads(out.read_text(encoding="utf-8"))["time_model"]
        self.assertEqual((tm.get("kind", "simple"), tm["T_floor"], tm["T_stop"]), ("simple", 3, 2))


if __name__ == "__main__":
    unittest.main()
