# Roadmap

## Version 0.1

The smallest release that another developer would find useful: point it at an assembly and a load case, and get a ranked list of failures with its assumptions.

**In:** an app in its own window that draws the mechanism, moves it, asks for what the design does not say, and shows the likely failures on the parts. Mechanisms can be drawn in it, read from Partdown 2 and 3, or imported from STEP, with a SolidWorks macro that brings the mates. Several jobs for one machine, starts and stops, run-up and landings. Pins, bushes, slides, ball joints, bearings, gears (spur, helical, bevel, worm, ring), belts and chains, clutches, springs, links, shafts, screws and press fits. Stress colours, drawing sheets, project files, inches. Reports as HTML and JSON.

**Left out, and why:**

| Left out | Why |
|---|---|
| Shells, lofts and most fillets in the picture | Need a CAD kernel. They are listed as gaps, and an STL can stand in for the drawing of a part |
| Bevel and worm gears, and slipping clutches, in Run-up | The place where the teeth touch, and the slip, have to be followed step by step |
| Swings between one job and the next | Need the order of the jobs, which nobody is asked for. The report says that they are not counted |
| Bending of the parts in the motion | The parts are stiff in the load solver. Stress shows how far one part bends |
| A cord on a drum | Its force stays put while the drum turns. Give the force at the drum's axis and the torque, as in `examples/geared_winch`. Belts and chains between two shafts are worked out |
| Spiral bevel and hypoid gears | Need their own forces and test cases |

## Milestones

Ordered so that the riskiest assumption is tested first.

| # | Risk it tests | Deliverable | Done when | State |
|---|---|---|---|---|
| 1 | Joints can be placed from the text alone | Partdown reader, and a count over public designs | At least 80% of joints in public assemblies resolve without a CAD kernel | **just short:** all 29 assemblies read without a crash, and 78% of 991 joints were placed where the part files were at hand. The rest are listed as gaps. Issue 2 covers most of them |
| 2 | Loads can be found exactly, with friction | Solver | Matches closed-form slider-crank and four-bar loads within 0.5% | **done** |
| 3 | Unlike failures can be ranked together | Ranking and the worked example | The program reproduces [the hand calculation](WORKED_EXAMPLE.md) | **done**, within 0.5%, and 2% for rod fatigue |
| 4 | The ranking matches reality | The [bush wear test](../experiments/bush_wear/README.md) | Measured wear ratio falls inside the predicted range | drawn and written out, with a command that compares the results. **Not run yet**, needs a printer |
| 5 | People can fill in the load case | Three people try it on their own design | Each gets a report within ten minutes without help | not started |
| 6 | Sizes do not have to be typed | Pin, bore, guide, gear and link sizes read from the shapes | The sample runs with no `d` or `length` typed | **done** for parts made of extrusions and turned shapes. A pin that is not drawn is a guess to confirm |
| 7 | The answer can be seen, not just read | The app | A new user opens a design, tests it and applies a change without the manual | built; nobody else has tried it yet |

## First issues

Each is meant to fit in one sitting.

1. **Run the SolidWorks macro in SolidWorks.** It was written from the published interface and never run.
   *Done when* an assembly with eight kinds of mates comes over with its joints, materials and masses, on two versions of SolidWorks.
2. **Open files that CAD programs saved.** The STEP reader has seen only files that we wrote.
   *Done when* ten assemblies from three CAD programs open, and each volume is within 0.1% of what the CAD program says, or the part is named as not read.
3. **Run the wear test.** Print the bush, hang the weight, and put the results in the sheet.
   *Done when* `beachmark compare-test results.csv` has a real answer in it.
4. **Check the drawn shapes against PartUp.** Build the same parts with both and compare volume, centre and size.
   *Done when* 100 public parts are compared, and every difference above 1% is explained by a listed gap or fixed.
5. **Place frames on simple faces and holes.** Resolve `axis(hole, at: face)` and `place(face, at: ...)` where the face belongs to a plain extrude.
   *Done when* the share of resolved joints rises on the public designs and no frame is off by more than 1 µm in a hand-made test part.
6. **Weigh the parts on the command line too.** The app takes mass, centre and inertia from the drawn solids. `beachmark run` needs PartUp, typed values or a setup saved in the app. Work them out for plain extrusions and turned shapes in Python.
   *Done when* five shapes match hand results to 0.1%, and any other shape is still reported as missing.
7. **Export from build123d.** A script that turns a build123d assembly with joints into the neutral JSON.
   *Done when* a slider-crank drawn in build123d gives the same ranking as the sample.
8. **Drive a mechanism with a cam.** Support `rides(...)` for a cam given as a table of radius against angle.
   *Done when* a circular eccentric matches the exact follower motion and contact force.
9. **Compare two designs.** `beachmark compare before.json after.json` shows what moved in the ranking.
    *Done when* it names the failure that improved most and any that became worse.
10. **Try it with three users.** Watch, do not help, and write down where they stop.
    *Done when* the notes are in the issue, with one fix for each place someone got stuck.
