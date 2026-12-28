# Roadmap

## Version 0.1

The smallest release that another developer would find useful: point it at an assembly and a load case, and get a ranked list of failures with its assumptions.

**In:** an app in its own window that draws the mechanism, moves it, asks for what the design does not say, and shows the likely failures on the parts. Sizes can be changed, tested again and saved. Exploded and section views, pictures and short films. Eight example mechanisms, six of them on the start page. Partdown 2 and 3 joints, loop closures and gear facts. Plain pins, sliders, ball and roller bearings, spur gears (external and ring), links, shafts, screws, lead screws, press fits and given cam contacts. Friction that depends on load. Text, JSON and HTML reports.

**Left out, and why:**

| Left out | Why |
|---|---|
| Shells, lofts and most fillets in the picture | Need a CAD kernel. They are listed as gaps, and an STL can stand in for the drawing of a part |
| Wear and backlash that change the motion | The picture of the whole life is an illustration of the median estimate |
| FEA | 3D Builds already tests single parts. The missing piece is the loads |
| Impact, backlash, and motion that slows with the motor | The motion is prescribed, so they need a different solver. A motor too slow for it is reported |
| A cord on a drum | Its force stays put while the drum turns. Give the force at the drum's axis and the torque, as in `examples/geared_winch`. Belts and chains between two shafts are worked out |
| Spiral bevel and hypoid gears | Need their own forces and test cases |
| Motion driven by a cam | Needs the cam's outline. The contact check works if you give the force |
| Mates from SolidWorks | STEP does not hold them. The joints are proposed from the shapes, and nothing counts until it is accepted |

## Milestones

Ordered so that the riskiest assumption is tested first.

| # | Risk it tests | Deliverable | Done when | State |
|---|---|---|---|---|
| 1 | Joints can be placed from the text alone | Partdown reader, and a count over public designs | At least 80% of joints in public assemblies resolve without a CAD kernel | **just short:** all 29 assemblies read without a crash, and 78% of 991 joints were placed where the part files were at hand. The rest are listed as gaps. Issue 2 covers most of them |
| 2 | Loads can be found exactly, with friction | Solver | Matches closed-form slider-crank and four-bar loads within 0.5% | **done** |
| 3 | Unlike failures can be ranked together | Ranking and the worked example | The program reproduces [the hand calculation](WORKED_EXAMPLE.md) | **done**, within 0.5%, and 2% for rod fatigue |
| 4 | The ranking matches reality | The bush wear test in [VALIDATION.md](VALIDATION.md) | Measured wear ratio falls inside the predicted range | not started, needs a printer |
| 5 | People can fill in the load case | Three people try it on their own design | Each gets a report within ten minutes without help | not started |
| 6 | Sizes do not have to be typed | Pin, bore, guide, gear and link sizes read from the shapes | The sample runs with no `d` or `length` typed | **done** for parts made of extrusions and turned shapes. A pin that is not drawn is a guess to confirm |
| 7 | The answer can be seen, not just read | The app | A new user opens a design, tests it and applies a change without the manual | built; nobody else has tried it yet |

## First issues

Each is meant to fit in one sitting.

1. **Check the drawn shapes against PartUp.** Build the same parts with both and compare volume, centre and size.
   *Done when* 100 public parts are compared, and every difference above 1% is explained by a listed gap or fixed.
2. **Place frames on simple faces and holes.** Resolve `axis(hole, at: face)` and `place(face, at: ...)` where the face belongs to a plain extrude.
   *Done when* the share of resolved joints rises on the public designs and no frame is off by more than 1 µm in a hand-made test part.
3. **Weigh the parts on the command line too.** The app takes mass, centre and inertia from the drawn solids. `beachmark run` needs PartUp, typed values or a setup saved in the app. Work them out for plain extrusions and turned shapes in Python.
   *Done when* five shapes match hand results to 0.1%, and any other shape is still reported as missing.
4. **Export from build123d.** A script that turns a build123d assembly with joints into the neutral JSON.
   *Done when* a slider-crank drawn in build123d gives the same ranking as the sample.
5. **Let users add materials.** Read an extra TOML table with `--materials`, checked like the built-in one.
   *Done when* a new pair overrides the built-in value and the report names the file as its source.
6. **Check the parts at stall.** When a motor stalls, its full torque passes through the mechanism. Add this as a second load state.
   *Done when* a crank pin that survives running but not stall torque is reported as failing at stall.
7. **Report lost motion from wear.** Turn bush wear at each joint into play at a chosen output point.
   *Done when* a four-bar with one worn bush matches a hand calculation, and a limit on output play can be set.
8. **Drive a mechanism with a cam.** Support `rides(...)` for a cam given as a table of radius against angle.
   *Done when* a circular eccentric matches the exact follower motion and contact force.
9. **Account for infill.** Reduce the section of a printed part from its wall count and infill.
   *Done when* a hollow link gives a lower reserve than a solid one, with the assumed section in the report.
10. **Count starts and stops.** Add a number of starts to the duty, for fatigue from load that comes on and off.
    *Done when* a shaft that turns slowly but starts often is limited by starts.
11. **Compare two designs.** `beachmark compare before.json after.json` shows what moved in the ranking.
    *Done when* it names the failure that improved most and any that became worse.
12. **Try it with three users.** Watch, do not help, and write down where they stop.
    *Done when* the notes are in the issue, with one fix for each place someone got stuck.
