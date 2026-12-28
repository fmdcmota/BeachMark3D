# Validation

Two questions, kept apart: does the program compute what it claims, and does what it computes match real mechanisms? Tests answer the first. Only a physical test answers the second, and none has been done yet.

## Against published answers

[PROOF.md](PROOF.md) puts textbook and published answers beside the program's, case by case, with those that differ.

## Benchmarks

Each has an answer that does not come from this program. They run with `pytest`.

| Case | Known answer | Tolerance | Test |
|---|---|---|---|
| Slider-crank, no friction | Closed form at every step | 0.1% | `test_solver.py` |
| Slider-crank with friction 0.3 everywhere | Separate planar force balance | 0.5% | `test_solver.py` |
| Slider with mass at speed | Exact acceleration | 0.1% | `test_solver.py` |
| Four-bar | Separate planar solution | 0.5% | `test_solver.py` |
| Energy over one cycle | Work in equals work out | 0.5% | `test_solver.py` |
| Door on two hinges | Horizontal forces from moments; vertical split must be reported as not unique | 0.1% | `test_solver.py` |
| Slider pushed at a steep angle | Locks when µ·tan φ > 1 | changes side at the limit | `test_solver.py` |
| Lift beside its rail, µ from 0.1 to 0.4 | Lifting force 10 (1 + 10µ)/(1 + 6µ) N, by moments. It goes up at any µ and locks on the way down from µ = 1/6 | 0.1% | `test_solver.py` |
| Nut pushed along its screw | 293.9 N by the friction angle; locks when that is above the lead angle | 0.2% | `test_solver.py` |
| T8 lead screw, 8 mm lead and 2 mm pitch | Raising torque from the 7 mm pitch diameter | 0.1% | `test_solver.py` |
| Spur pair | Tooth force T/(r·cos α), pushing the gears apart both ways round | 0.1% | `test_solver.py` |
| Spur pair with its shafts 0.5 mm too far apart | Same ratio and same normal force, because the base circles do not change | 0.1% | `test_solver.py` |
| Pinion inside a ring gear | Torque ratio, and the push along the line of centres | 0.1% | `test_solver.py` |
| Gear on a hub, or pressed on its shaft | Tilting moment at the bearing, and torque through the fit | exact | `test_solver.py` |
| Shaft on three bearings | 10 N at each end and none in the middle when all are alike | exact | `test_solver.py` |
| Each failure check | Hand calculation, or a published example where an open one exists | 1% unless the test says otherwise | `test_pin.py` and the others |
| Heat over time | Time to reach a temperature on an exponential curve | 0.1% | `test_base.py` |
| Suggested changes | Reserve after the change, by proportion | rounding | `test_trial.py` |
| Ranking of a certain and an uncertain failure | Shares worked out from the lognormal distribution | sampling error | `test_ranking.py` |
| Crank behind 3 to 1 gears | A third of the ungeared torque, over three turns of the motor | 0.5% | `test_solver.py` |
| Crank turning 6 and 72 times for each turn of the motor | 6 and 72 times the ungeared torque | 0.5% | `test_solver.py` |
| Geared winch | Tooth force, bearing loads, shaft bending and tooth friction by hand | 0.5% to 2% | `test_example_winch.py` |
| Hinged lid | Hinge loads by moments, drive torque with friction | 0.3% to 2% | `test_example_lid.py` |
| Shapes of ordinary parts | Volume and size by hand | 0.1% to 1% | `test_shape.py`, `tests/web/solid.test.mjs` |
| Sizes measured from the samples | The sizes in their hand-written load cases | exact, or a listed reason | `test_measure.py` |
| The whole sample | [The hand calculation](WORKED_EXAMPLE.md) | 0.5%, and 2% for rod fatigue | `test_worked_example.py` |

## A cheap test that could prove the ranking wrong

**Idea.** Wear rates are uncertain by a factor of ten, so a test of how many hours a bush lasts proves little. The *ratio* between two bushes in one mechanism does not depend on the wear rate at all, because they share the material, the load and the running time. If the ratio comes out wrong, the load and sliding model is wrong, and so is the ranking.

**Prediction.** In the sample slider-crank both pins carry nearly the same force. The crank pin turns right round in the rod once per turn. The wrist pin only rocks through ±14.5°. So the crank-pin bush should wear faster by about

π ÷ (2 × 14.48° in radians) = 3.1416 ÷ 0.5054 = **6.2 times**.

The [full calculation](WORKED_EXAMPLE.md) gives 6.4, because the force is a little lower at the two ends of the stroke, where the wrist pin rocks fastest.

**Build.** Print the crank, rod, ram and frame of `examples/slider_crank` in PLA, all in one batch. Use two 5 mm steel dowel pins. Load the ram with a cord over a pulley to a weight on each side, or a rubber band, so that it always resists. Drive the crank with a drill or a geared motor at 60 rpm. Cost: a few pounds of filament and pins.

**Heat first.** The report expects this crank pin to overheat within minutes, which would spoil the wear test. So check that first, because it is a test too. Tape a thermocouple to the end of the steel crank pin, which is about as hot as the bore, and run for 15 minutes. The rise is 34 °C by hand, and 9 to 59 °C in nine out of ten samples. A rise outside that means the heat model is wrong. If the pin goes above 45 °C, halve the speed for the wear test, because its answer is a ratio and does not depend on speed.

**Measure.** Before starting, and then every 10 hours, take the rod off and measure both bores along the rod and across it. Drill shanks in 0.05 mm steps work as plug gauges, or photograph the bores beside a scale. Weigh the rod to 0.01 g if you can. Stop when the crank-pin bore has grown by 0.3 mm. Run three rods.

**Judge.**

| Measured ratio of bore growth | Meaning |
|---|---|
| 4 to 9 | The model of load and sliding holds |
| 2 to 4, or 9 to 15 | Something is missing: running-in, debris, or heat at the busier pin |
| Below 2, or the wrist pin wears faster | The ranking is wrong for this kind of joint |
| The rod cracks, or the motor stalls first | Compare with the report: did it list that failure, and at what reserve? |

The bands are judgement: a factor of 1.5 for measuring small bores, and a factor of 2.4 before calling the model wrong.

**A second use.** The same run gives a wear rate for your own printer and filament. Put it in the load case as `wear_rate`, and the largest uncertainty in the ranking mostly goes away.
