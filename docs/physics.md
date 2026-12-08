# Realistic time model

`elevsim` has two time models, chosen per scenario in `time_model` (spec 3 and 4.1):

| `kind` | Positions | Motion | Doors |
|---|---|---|---|
| `"simple"` | Integer units, `T_floor` per floor | One unit per tick, no acceleration | `T_stop` ticks |
| `"realistic"` (used for new scenarios) | Metres (floor heights) | Trapezoidal speed profile: acceleration, maximum speed, braking | Opening + dwell + closing, in seconds |

New scenarios use the realistic model with the values in **[config/elevator.json](../config/elevator.json)**, the one
file to edit when the team measures the library's elevators (spec 4.1.1). The simple model is unchanged; a scenario
file without `kind` (such as `Scenarios/example.json`) and `generate --simple` use it. This page describes the
realistic model, the values in the config and where they come from.

## 1. Scenario format

```json
"time_model": {
  "kind": "realistic",
  "floor_height": 4.0,
  "v_max": 1.5,
  "accel": 1.0,
  "decel": null,
  "door_open": 1.8,
  "dwell": 3.0,
  "door_close": 2.9,
  "tick_seconds": 0.5
}
```

| Key | Default | Unit | Meaning |
|---|---|---|---|
| `floor_height` | 4.0 | m | Storey height: one number, or a list of `num_floors − 1` numbers (entry `i` is the height from floor `i + 1` to floor `i + 2`) |
| `v_max` | 1.5 | m/s | Rated (maximum) speed |
| `accel` | 1.0 | m/s² | Acceleration |
| `decel` | `null` | m/s² | Deceleration (braking); `null` = same as `accel` |
| `door_open` | 1.8 | s | Doors opening, from level at the floor to fully open |
| `dwell` | 3.0 | s | Doors fully open |
| `door_close` | 2.9 | s | Doors closing, from starting to close to locked |
| `tick_seconds` | 0.5 | s | Real-world length of one tick |

Every key except `kind` is optional. `tick_seconds` also exists in the simple model (default 1.0) and only labels
ticks with seconds there (the viewer shows seconds with it). Unknown keys and an unknown `kind` are errors.

**Time stays in integer ticks.** Request times `t`, `max_time`, every helper result (`eta`, `route_times`,
`travel_time`, `stop_duration`) and every grader metric are in ticks. Multiply by `tick_seconds` for seconds. Note that
the grader's long-wait threshold (default 60) is in ticks too, so it is 30 s with `tick_seconds = 0.5`.

## 2. Motion

- A **move** goes from a halt (or the current speed) to a halt at a goal floor along the fastest trapezoidal profile:
  accelerate at `accel` up to `v_max` (or less on short trips), cruise, brake at `decel` to stop exactly at the goal.
  Jerk is not modelled (section 4).
- The profile is continuous in time. The car's state is sampled once per tick: the position shown at tick `t` is the
  profile's position at `t · tick_seconds` after the move started. The move ends (the car is halted at the goal) at
  the first tick at or after the profile's end, so a trip takes `ceil(duration / tick_seconds)` ticks.
- **Stoppable floors.** A moving car can halt only at floors strictly ahead of it that are at least its braking
  distance `v² / (2 · decel)` away, plus the floor it is already braking for. `next_stoppable_floor()` is the nearest
  such floor, `can_stop_at(f)` tells whether `f` is one.
- **Changing the target while moving.** When the first stop of the plan changes to a floor the car can still brake
  for, the car replans from its current position and speed to that floor (it may speed up again for a farther floor,
  or brake for a nearer one). Otherwise (the floor is behind, or too close to brake for) the car halts at its next
  stoppable floor and travels back from there: the turnaround of spec 4.3. An empty plan makes the car halt at its next
  stoppable floor.
- **Doors.** One opening keeps the doors busy for `T_stop = ceil((door_open + dwell + door_close) / tick_seconds)`
  ticks (16 ticks = 8 s with the defaults). As in the simple model, passengers get off and board at the tick the
  doors open, and the car can leave in the step after they have closed. `ctx.stop_duration()` returns this value.

Everything else (plans, passengers, capacity, events, the order of operations) is the same in both models.

### Worked numbers (defaults)

| Trip | Profile | Seconds | Ticks (0.5 s) |
|---|---|---|---|
| 1 → 2 (4 m) | 1.5 s up to 1.5 m/s (1.125 m), 1.75 m cruise (1.17 s), 1.5 s braking | 4.17 | 9 |
| 1 → 6 (20 m) | 1.5 s + 17.75 m / 1.5 m/s + 1.5 s | 14.83 | 30 |
| Door cycle | 1.8 + 3.0 + 2.9 | 7.7 | 16 |

The braking distance at 1.5 m/s is 1.125 m, so a car cruising between floors can no longer stop at a floor less than
1.125 m ahead of it.

## 3. Values and sources

The POSTECH library's own figures are not known yet. The values in `config/elevator.json` (the same as the defaults)
are typical values for a low-rise passenger elevator; replace them there once the real ones are measured (the rated
speed is on the car's nameplate and in the national elevator registry; acceleration can be measured with a phone's
accelerometer; door times with a stopwatch).

| Parameter | Value | Basis |
|---|---|---|
| Storey height | 4.0 m | The CTBUH height calculator assumes 3.9 m floor-to-floor for offices and 3.1 m for residential buildings [1]; university libraries usually have office-like or taller storeys. A per-floor list can be given once the library's real heights are measured (a taller ground floor is common). |
| Rated speed | 1.5 m/s | Low-rise passenger elevators are typically rated around 1.0–1.75 m/s; speed is chosen by the number of floors served [2], and e.g. Mitsubishi's low-rise NEXIEZ-MRL line runs at 1.0 m/s with a mode up to 1.6 m/s [3]. Korean elevators are often specified as 60 / 90 / 105 m/min (1.0 / 1.5 / 1.75 m/s). |
| Acceleration and deceleration | 1.0 m/s² | Industry practice limits acceleration and deceleration to about 1.2 m/s² for passenger comfort [4]; 1.0 m/s² is a common, slightly conservative choice. |
| Jerk | not modelled | Typical values are 1.0–2.0 m/s³. Ride quality is measured by ISO 18738-1 [5], which uses jerk and acceleration as performance parameters. See section 4 for the effect. |
| Door opening | 1.8 s | Typical opening time of an 1100 mm door (cars of 1000–3000 kg) in the Elevate traffic-analysis software, which refers to CIBSE Guide D Table 7.1 [6]. 800 mm doors: 1.5 s. |
| Door closing | 2.9 s | Same source [6]. 800 mm doors: 2.0 s. |
| Dwell (doors fully open) | 3.0 s | ADA Standards §407.3.5: doors stay fully open at least 3 s in response to a car call [7]. For hall calls, §407.3.4 requires at least 5 s from the arrival signal to the start of closing [7]; 3 s of full opening plus the 1.8 s opening is close to that. |
| Tick | 0.5 s | Fine enough that rounding each trip up to a whole tick changes trip times by at most 0.5 s, coarse enough to keep runs fast. Use 0.1 for smoother replays (runs are about 5× longer in ticks). |

Sources:

1. CTBUH Tall Building Height Calculator (typical floor-to-floor heights by function), copy at
   <https://pdfcoffee.com/ctbuh-tall-building-height-calculator-pdf-free.html>.
2. Mitsubishi Electric, NEXWAY elevator design catalogue (speed selection by number of floors served),
   <https://co.mitsubishielectric.com/es/products-solutions/building/pdf/catalogo_nexway_design.pdf>.
3. Mitsubishi Electric, NEXIEZ-MRL catalogue, <https://in.mitsubishielectric.com/en/data-center/elevators/pdf/Nexiez-MRL.pdf>.
4. Elevator World, "Elevator Car Plunges, Does a = g?" (industry practice of 1.2 m/s²), <https://elevatorworld.com/?p=111481>.
5. ISO 18738-1:2012, Measurement of ride quality — Part 1: Lifts (elevators), <https://www.iso.org/standard/33586.html>.
6. Elevate, "Door Operation Times" (typical door times by capacity and door width; refers to CIBSE Guide D 2020 Table 7.1),
   <https://elevate-desktop.freshdesk.com/support/solutions/articles/203000003184-door-times>.
7. U.S. Access Board, Guide to the ADA Standards, Chapter 4: Elevators and Platform Lifts (§407.3.4, §407.3.5),
   <https://www.access-board.gov/ada/guides/chapter-4-elevators-and-platform-lifts/>.

CIBSE Guide D itself (tables of door times, kinematics in its appendix) is the standard reference for these values
but is not freely available; check it if the team gets access.

## 4. Simplifications

- **No jerk.** Acceleration switches on and off instantly. A jerk limit `j` adds about `a / j` seconds per change of
  acceleration, i.e. about `2a/j` ≈ 1–2 s per trip with `a = 1.0 m/s²` and `j = 1.0–2.0 m/s³`. Add it to the door or
  trip times by raising `door_open` / `door_close` if needed. (With jerk, a car replanning from mid-acceleration has no
  simple closed form, which is why it was left out.)
- **Doors and boarding.** Boarding takes no time of its own, as in the simple model: the whole door cycle is fixed and
  does not depend on how many people board. A reopen (lamp change at the same floor) costs a full door cycle.
- **Start delay, levelling and door pre-opening** are not modelled (pre-opening is 0 s in [6]).
- **Same speed up and down**, and the speed does not depend on the load.

## 5. Implementation notes

All of this lives in [elevsim/physics.py](../elevsim/physics.py): `RealisticTimeModel`, `Segment` (one trapezoidal
move) and the realistic branches of `advance`, `next_stoppable_floor`, `can_stop_at` and `route_times`. The simulator
and the algorithm helpers call the same functions, so `route_times` equals what the simulator does exactly, including
replanning while moving and turnarounds (tested on random plans with random parameters in
[Testing/test_realistic.py](../Testing/test_realistic.py)). Positions are metres internally; `elev.position` and the
frames' `pos` are in floor units as before. Realistic frames also carry each car's `speed` in m/s.
