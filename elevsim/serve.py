"""Local server for the viewer's Live tab (spec section 10).

    python -m elevsim.serve [--port 8000] [--no-browser]

Serves the viewer at http://127.0.0.1:<port>/ and runs live simulations: the page picks algorithms and a
building, people are added while it runs, and every algorithm gets exactly the same people. Only the
standard library is used. The server listens on 127.0.0.1 only.

API (JSON):
    GET  /api/info            algorithms (module:Class) that can be used
    POST /api/live/start      {"algorithms": [...], "floors", "cars", "capacity", "camera", "speed"}
    POST /api/live/control    {"action": "pause" | "resume" | "step", "speed": times real time (1 = real time)}

The building uses the time model in config/elevator.json (read again at every start).
    POST /api/live/people     {"s": floor, "d": floor, "n": people}
    POST /api/live/save       save every run as a result file under runs/ (open them in the Replay tab)
    GET  /api/live/stream     server-sent events: "init" once, then "tick" with every run's frame
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import json
import queue
import sys
import threading
import time
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .algorithm import Algorithm
from .config import default_time_model
from .result import _json_safe
from .scenario import Scenario
from .simulator import Simulator

ROOT = Path.cwd()


# ---------------------------------------------------------------------- algorithms
def find_algorithms() -> list:
    """Every Algorithm subclass defined in Algorithms/*.py, as {"id": "module:Class", "name"}."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    found = []
    for path in sorted((ROOT / "Algorithms").glob("*.py")):
        if path.stem.startswith("_"):
            continue
        module_name = f"Algorithms.{path.stem}"
        try:
            module = importlib.import_module(module_name)
        except Exception:           # a broken or unfinished file must not stop the server
            continue
        for _, cls in inspect.getmembers(module, inspect.isclass):
            if issubclass(cls, Algorithm) and cls is not Algorithm and cls.__module__ == module_name:
                found.append({"id": f"{module_name}:{cls.__name__}", "name": cls.display_name()})
    return found


def load_class(spec: str):
    module_name, class_name = spec.split(":", 1)
    return getattr(importlib.import_module(module_name), class_name)


# ---------------------------------------------------------------------- live session
class Live:
    """Several simulators of the same building, stepped together; added people go to all of them."""

    def __init__(self):
        self.lock = threading.RLock()
        self.sims: list = []
        self.labels: list = []
        self.running = False
        self.speed = 2.0            # times real time
        self.tick_seconds = 1.0
        self.subscribers: list = []
        self.init_msg = None
        threading.Thread(target=self._loop, daemon=True).start()

    # -- control (called from request threads)
    def start(self, cfg: dict) -> dict:
        specs = list(cfg.get("algorithms") or [])
        if not 1 <= len(specs) <= 4:
            raise ValueError("pick 1 to 4 algorithms")
        camera = bool(cfg.get("camera", True))
        floors, cars = int(cfg.get("floors", 10)), int(cfg.get("cars", 2))
        capacity = cfg.get("capacity")
        scenario = Scenario(name="live", num_floors=floors, num_elevators=cars, requests=[],
                            capacity=None if capacity in (None, "", 0) else int(capacity), max_time=10 ** 9,
                            time_model=default_time_model())
        sims, labels = [], []
        for spec in specs:
            sim = Simulator(scenario, load_class(spec)(), record=True, camera=camera)
            sim.open_ended = True
            sims.append(sim)
            labels.append(sim.result().algorithm + ("" if camera else " (no camera)"))
        with self.lock:
            self.sims, self.labels = sims, labels
            self.tick_seconds = scenario.time_model.tick_seconds
            self.running = False
            self.speed = max(0.1, min(100.0, float(cfg.get("speed", self.speed))))
            self.init_msg = {"scenario": scenario.to_dict(), "runs": labels, "camera": camera}
            self._publish("init", self.init_msg)
            self._publish_tick()
        return self.init_msg

    def control(self, cfg: dict) -> dict:
        with self.lock:
            if "speed" in cfg:
                self.speed = max(0.1, min(100.0, float(cfg["speed"])))
            action = cfg.get("action")
            if action == "pause":
                self.running = False
            elif action == "resume":
                self.running = bool(self.sims)
            elif action == "step":
                self.running = False
                self._step()
            self._publish("status", self.status())
            return self.status()

    def add_people(self, cfg: dict) -> dict:
        s, d, n = int(cfg["s"]), int(cfg["d"]), int(cfg.get("n", 1))
        with self.lock:
            if not self.sims:
                raise ValueError("start a live run first")
            for sim in self.sims:
                if not sim.done:
                    sim.add_people(s, d, n)
            self._publish("people", {"t": self.sims[0].time, "s": s, "d": d, "n": n})
        return {"ok": True}

    def save(self) -> dict:
        with self.lock:
            out = []
            stamp = time.strftime("%Y%m%d-%H%M%S")
            for sim in self.sims:
                result = sim.result()
                suffix = "" if result.camera else "__nocam"
                out.append(str(result.save(ROOT / "runs" / f"live-{stamp}__{result.algorithm}{suffix}.json")
                               .relative_to(ROOT)).replace("\\", "/"))
            return {"files": out}

    def status(self) -> dict:
        return {"running": self.running, "speed": self.speed, "t": self.sims[0].time if self.sims else None}

    # -- stepping and streaming
    def _loop(self):
        next_at = time.monotonic()
        while True:
            with self.lock:
                running, ticks_per_s = self.running and bool(self.sims), self.speed / self.tick_seconds
            if not running:
                time.sleep(0.05)
                next_at = time.monotonic()
                continue
            next_at += 1.0 / ticks_per_s
            with self.lock:
                if self.running:
                    self._step()
            now = time.monotonic()
            if next_at < now - 0.5:      # too far behind (a slow algorithm): do not rush to catch up
                next_at = now
            time.sleep(max(0.0, next_at - now))

    def _step(self):
        for sim in self.sims:
            if not sim.done:
                sim.step()
        self._publish_tick()

    def _publish_tick(self):
        frames, stats = [], []
        for sim in self.sims:
            frames.append(_json_safe(sim.frames[-1] if sim.frames else sim._frame(None)))
            boarded = [p for p in sim.passengers if p.board is not None]
            stats.append({
                "waiting": sum(len(ps) for ps in sim.waiting.values()),
                "riding": sum(len(r) for r in sim.riders),
                "delivered": sum(p.alight is not None for p in sim.passengers),
                "people": sum(p.t < sim.time for p in sim.passengers),
                "wait_mean": sum(p.board - p.t for p in boarded) / len(boarded) if boarded else None,
                "error": sim.error.strip().splitlines()[-1] if sim.error else None,
            })
        self._publish("tick", {"t": self.sims[0].time if self.sims else 0, "frames": frames, "stats": stats,
                               **self.status()})

    def _publish(self, event: str, data) -> None:
        msg = f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()
        for q in list(self.subscribers):
            try:
                q.put_nowait(msg)
            except queue.Full:          # a stalled page: drop it
                self.subscribers.remove(q)


LIVE: Live = None


# ---------------------------------------------------------------------- HTTP
class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, fmt, *args):      # keep the console quiet
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/Visualization/viewer.html")
            self.end_headers()
        elif self.path == "/api/info":
            self._json({"algorithms": find_algorithms(), "live": True})
        elif self.path == "/api/live/stream":
            self._stream()
        else:
            super().do_GET()

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
            cfg = json.loads(self.rfile.read(length) or b"{}")
            route = {"/api/live/start": LIVE.start, "/api/live/control": LIVE.control,
                     "/api/live/people": LIVE.add_people, "/api/live/save": lambda _: LIVE.save()}.get(self.path)
            if route is None:
                return self._json({"error": "not found"}, 404)
            self._json(route(cfg))
        except (ValueError, KeyError, RuntimeError) as e:
            self._json({"error": str(e)}, 400)
        except Exception:
            self._json({"error": traceback.format_exc().strip().splitlines()[-1]}, 500)

    def _stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        q: queue.Queue = queue.Queue(maxsize=2000)
        with LIVE.lock:
            LIVE.subscribers.append(q)
            if LIVE.init_msg:
                q.put(f"event: init\ndata: {json.dumps(LIVE.init_msg)}\n\n".encode())
                LIVE._publish_tick()
        try:
            while True:
                try:
                    msg = q.get(timeout=15)
                except queue.Empty:
                    msg = b": keep-alive\n\n"
                self.wfile.write(msg)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            if q in LIVE.subscribers:
                LIVE.subscribers.remove(q)


def main(argv=None) -> int:
    global LIVE, ROOT
    ap = argparse.ArgumentParser(prog="python -m elevsim.serve", description="Viewer with live simulation.")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser")
    ap.add_argument("--root", default=".", help="project folder (default: the current folder)")
    args = ap.parse_args(argv)
    ROOT = Path(args.root).resolve()
    if not (ROOT / "Visualization" / "viewer.html").exists():
        print("Run this from the project root (the folder with Visualization/ and Algorithms/).", file=sys.stderr)
        return 1
    LIVE = Live()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.daemon_threads = True
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Viewer with live mode: {url}  (Ctrl+C to stop)")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
