# Changes

Newest first. One line for each thing that a person using the program would notice.

- Belts, helical gears and bearings judge more carefully: a V belt grips by its maker's figure, a belt close to breaking is not passed, a planet needs one hand, and a bearing tilted by a thrust is not passed.
- The exploded view comes apart one step after another, the last part assembled first, and can be saved as a film (Report, Coming apart).
- Results has "Stress": the stresses of one part under the loads the mechanism puts on it, in colour on the part, with the worst place, the bent shape and a second, finer pass to show how sure the peak is.
- Springs: a [spring.NAME] table adds a push, pull or twist spring. Its force is in every load, and the spring is checked for set, fatigue, closed coils and folding.
- Fixed: the eyes of a link are now weakened by their hole, not by the pin in it. A clearance hole made them read stronger than they are.
- Inch units (Units in the Design tab): lengths, forces, masses and stresses on screen, in the parts list, charts, entry and the saved report are in inches and pounds; °C, power and time stay, and files are left as written.
- Save a view (camera, cut, hidden parts) and pin a note to a place on a part; chosen ones go at the end of the report.
- A project file, `name.beach`, holds the design, setup, the last ten tests, views and notes; New, Open project, Save (Ctrl+S) and Save as, a mark in the title while unsaved, and a copy kept in case the program stops.
- Run-up and impact (Results): how fast it gets going, whether it stalls, and what a landing or an end stop does to each joint.
- "Play at the output" says how loose the machine is, new and after so many hours of wear.
- "It broke": say what broke and when, and see whether the test saw it coming and what each input would have to be.
- The program needs about 80 MB of memory where it took nearly 600.
- A [wear test you can run](../experiments/bush_wear/README.md): a printed bush under a weight, and `beachmark compare-test results.csv` puts your measurement beside the prediction.
- Printed parts can have walls and infill, and they carry and weigh that much less.
- The report says which way up to print each part, with the reserve each way.
- Weigh it against SolidWorks: each imported part's volume and mass beside SolidWorks' own, from the macro's file or typed.
- For SolidWorks: a sheet of the changes a test asks for, ticked off when the newer STEP file gives the new size, and an offer to read a watched file again once it is saved.
- `python -m beachmark3d` starts the program where Windows doesn't recognise `beachmark`.
- Parts of one shape in an import share one line for their material, and a part named frame, base or housing is offered first as what stands still.
- Belts and chains: a [belt.NAME] table gives the pull on both shafts, and checks slip, breaking and tooth jump.
- A Windows installer: Start menu entry, project and STEP files, removed again from Settings > Apps.
- A STEP or project file can be named when the program is started, and a window that is already open takes it.
- Helical gears: give a gear pair a helix angle, and the push along the shafts reaches the bearings.
- The eyes of an imported part, and the faces under its pin heads, are measured from its shape, so nothing has to be typed for them.
- A SolidWorks macro writes the mates, materials and masses beside your STEP file, and the joints are then proposed from the mates. It has not yet been run in SolidWorks.
- A setup can hold several jobs, each with its own speed, loads and share of the running time, and `[duty] starts` counts starts and stops for cracking.
- A page, [PROOF.md](PROOF.md), puts 50 answers from outside the program beside its own, and says where they differ, why, and where it is on the unsafe side.
- New mechanism: draw pivots, links, slides and gears on a plane, watch them move, and test what you drew. Six starters to change, and "Change it here" to come back.

- "If it jams" says how hard the motor pushes when something blocks the output, and what that breaks.
- Standard parts to choose from, a search for the bearing that lasts, materials of your own, and a gauge that finds your printer's fit.
- F1 opens help on the command, field or failure in use; ? shows every key, to change or print, and what stands in the quick toolbar; a two-minute tour is offered once.
- Clutches, brakes and one-way clutches, and gears that engage them: a table to tick, the gear beside Run test, and a test of every gear.
- An STL that doesn't look like the part it is named after is asked about before it takes the part's place.
- With a joint of an imported assembly undecided, the answer is "Can't say", and it names that joint first.
- Clicking the end of a pin to place a load takes its axis, and offers the parts that turn on it.
- A turned or extruded STEP surface over a curve trimmed the other way round is read and weighed.
- F6 after a test goes to the results; every motor torque is in N·m; a message names the Thrust face field.
- The study says beside its answer what a test reads for the design as it is, where the two differ, and "now" follows a value you take over.
- A click that places a load no longer chooses which way it pushes.
- A page opened without its key asks for the whole address instead of reporting a crash.
- A refused STL is no longer mentioned after a good one is added; the steps of a STEP import are under a tab called Import.
- The saved report lists alike changes once, as the app does.
- The steps of an import, and what comes before a test, are under tabs named for them; notes name Gravity as the app does.
- Starts and stops now load a screw's thread in full, each run counts as a start, and the swing between jobs is said to be left out.
