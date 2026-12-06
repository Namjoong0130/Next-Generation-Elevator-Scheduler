# Visualization

[viewer.html](viewer.html) replays a saved simulator run. Open it in a browser (no server or installation needed) and
drag a result file onto it, for example one saved with:

```text
python -m elevsim.run Scenarios/example.json Algorithms.fifo:Fifo --out runs/
```

It shows the building with each car's position, doors, direction lamp, riders and capacity, the lit hall and car
buttons, each car's plan, the events of every tick, the algorithm's debug output and the run's metrics. Play, pause,
step and seek with the controls or the keyboard.

See [docs/spec.md](../docs/spec.md) section 10 for details.
