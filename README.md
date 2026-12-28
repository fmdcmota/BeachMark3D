# BeachMark3D

**What breaks first?** Give BeachMark3D a mechanism and the job it has to do. It works out the load on every joint through one full cycle, says whether the mechanism works at all, and ranks what is likely to fail first, how, when, and what to change.

![The app after testing a small press: the model in the middle with the parts coloured by how near they are to failing, the design and its properties on the left, and the ranked failures on the right, led by "Crank pin overheats first".](docs/images/app.webp)

Beach marks are the rings that a fatigue crack leaves on a broken part.

It opens assemblies from SolidWorks and other CAD programs, saved as STEP, and those written in Partdown, the CAD language behind 3D Builds. You can also draw a mechanism in it. CAD programs mostly test one part at a time. This one covers what happens between the parts: friction at one joint loads the next, a bush wears out, a motor stalls.

> Results are estimates for comparing designs. They are not a certification.

## Try it

You need Python 3.11 or newer. It runs on Windows, WSL and Linux. It should run on macOS too, but nobody has tried it there. The package is about 2 MB, and the only thing it needs besides is numpy.

```
git clone https://github.com/fmdcmota/BeachMark3D
cd BeachMark3D
python -m pip install .
beachmark ui
```

This opens the program in a window of its own. `beachmark shortcut` puts it in the Start menu or applications menu (`--desktop` on the desktop too), and from then on no terminal is needed.

If Windows doesn't recognise `beachmark`, Python's folder for commands is not on your PATH. `python -m beachmark3d ui` starts it all the same, and `python -m beachmark3d shortcut` makes the shortcut.

### Installing on Windows

To hand BeachMark3D to somebody without git, make a folder for them in this one:

```
python installer/build.py -o ../BeachMark3D-setup
```

They copy the folder and double click **Install.cmd**. It installs for that person only, with no
administrator rights: the program, a Start menu entry, `.beach` files, "Open with" for `.step` and
`.stp` (a CAD program that owns them keeps them), and an entry under **Settings > Apps** that removes
what it put there; files of yours stay. Settings and recent designs are kept; `install.ps1 -Remove -Everything` takes those too.

| Built with | The other computer needs | Size, about |
|---|---|---|
| (nothing more) | 64-bit Python 3.11 or newer, and a network once, for numpy (it asks first) | 2 MB |
| `--numpy` | the same Python version as yours, and no network | 14 MB |
| `--python C:\path\to\Python311` | nothing | 63 MB, 21 MB zipped |

`--python` takes a Python as python.org installs it, of the version your numpy is for, and puts the
licences to pass on (Python's, numpy's and ours) in the folder's `licences`. Nothing is signed, so
Windows may warn before the first run.

![The start page: a button for your own files, and the examples, among them a walking leg, a planetary gearbox and a scissor lift.](docs/images/start.webp)

For a first test, pick **Slider crank press** and press **Run test**. Then try the others, drop in your own design, or draw one with **New mechanism**. The automatic gearbox and the skateboard are large: a test of either takes a few minutes, and shows how many are left.

**Set it up**
- Say what drives it, what it works against, and how long it should last. Click the part where a load pushes. Pins, bores, guides and gears are measured from the parts.
- Give it several jobs, each with its own speed, loads and share of the time, and count starts and stops.
- Pick bearings, screws, dowel pins, bushes and round bar from tables of standard parts, search for a bearing that lasts, or add your own materials.
- Before the test you see what was typed, what is assumed and what will not be checked.

**Test it**
- It says first whether the mechanism moves at all: whether the motor can start it, whether friction locks it, whether parts run into each other.
- Then the parts take the colour of how near they are to failing, and the list says what goes first, when and why.
- **Whole life** plays wear and heat until something gives. **Run-up** follows the start, a landing or an end stop through time. **Stress** colours one part under the loads that the mechanism puts on it. **Every gear** tests a gearbox in each gear.
- **If it jams** says what the motor breaks when something blocks it. **It broke** starts from a part that did fail, and asks whether the test saw it coming.

**Make it better**
- Every suggested change was tried on the whole mechanism first. Apply it and test again.
- Set targets for reserve and mass. Study one size over a range, two at once, or a part in every material.
- Choose a motor from a table of real motors and servos, with the makers' figures, each judged on your mechanism.
- Where friction or wear decides the answer, it says how to measure them at home, and uses what you found.

**Take it away**
- A report, a drawing sheet with sizes and balloons, a parts list with mass and cost, a film of it moving or coming apart, or the results as data.
- One project file, `name.beach`, keeps the design, the setup, the last tests, views and notes. Millimetres or inches.

Press **F1** on anything to have it explained.

![The whole life of a planetary gearbox: the pins of the planets glow red on the model, and under it a time line from one second to beyond the wanted 100 hours shows when each failure comes.](docs/images/life.webp)

![A sweep of one size: the reserve of each failure drawn over the thickness of the rod, and the answer that from 11.5 mm everything checked holds, but the rod and the base run into each other there.](docs/images/study.webp)

![A three speed automatic gearbox cut open in first gear: two planetary sets on one shaft inside the clutch packs, with the forward clutch and the low brake marked as engaged.](docs/images/gearbox-cut.webp)

The **Automatic gearbox** example has three clutch packs and a band. **Test every gear** shows that first to third hold and that the low brake slips in reverse.

![A skateboard with its two trucks and four wheels taken apart along their axles, the bearings and spacers in a row.](docs/images/skateboard-exploded.webp)

The **Skateboard** example gives each thing a rider does its share of the time. With 8 mm axles of 4140 steel, see which part gives first.

Everything runs on your computer, and no file leaves it.

The window on Windows is drawn by WebView2, which comes with Windows 11 and with Edge. On Linux it uses WebKitGTK if Python can reach it. Without these the app opens in an Edge, Chrome or Chromium window, or else in your web browser, which `beachmark ui --browser` asks for directly.

## The command line

The same first test, run in the BeachMark3D folder:

```
beachmark run examples/slider_crank/main.asm.txt examples/slider_crank/loadcase.toml --html report.html
```

The sample is a small press: a motor turns a crank, and a rod pushes a ram. It takes a few seconds, and the answer starts like this (shortened):

```
Slider crank press: It runs at first, by this estimate, if no parts run into each other, which only the
app checks. The motor's gearbox takes 2.6 times what it is asked for. [...] Most likely to fail
first: crank pin overheats, typically after about 3.3 minutes (first in 53% of samples).
Something fails within the wanted 200 hours in 82% of samples. 4 things could not be assessed,
and any of them could fail earlier.
Confidence in what fails first: leaning
Estimate for comparing designs, not a certification.

RANKING (wanted life 200 h)
#   failure                             first fails reserve (5 to 95)    time to failure
1   Crank pin overheats                 53%   58%   0.88 (0.37 to 3)     3.31 min
2   Crank pin bush wears past its limit 23%   58%   0.73 (0.053 to 6)    146 h
3   Main bearing overheats              6%    32%   1.3 (0.56 to 4.7)    beyond the wanted life

WHAT TO CHANGE
  increase crank_pin.length from 8 to 19 mm: more area to cool. With typical values the reserve
    goes from 0.73 to 1.6.
```

The app gives figures a little different from these, because it also weighs the parts from their shapes.

The wide ranges are honest. The friction of printed PLA on steel is not known to better than about four times, nor its wear rate to better than about ten. The report says that measuring those two would settle the most.

## Use your own design

In the app, drop the files on the page. From the command line:

1. **Get the source.** You need the `.asm.txt` file and the `.part.txt` files it uses, in one folder.
2. **Look at what was read:** `beachmark show main.asm.txt`
3. **Write a load case:** `beachmark init main.asm.txt` makes a draft with the sizes it could measure. Its guesses are commented out: remove the `#` from those you agree with. Then fill in the drive, the loads and how long it should last.
4. **Run it:** `beachmark run main.asm.txt loadcase.toml --html report.html --json report.json`

To try another size without editing a part, give it in the load case, as `thick = "10 mm"` under `[size.rod]`. **File > Save the setup** in the app writes such a file, `<design> setup.toml`, with the sizes you changed there; its first lines give the command that repeats the test. Kept beside the design, it is the setup that the app opens. **File > Save the changed parts** gives a zip of the design files with the new sizes written into them.

### From SolidWorks and other CAD

In SolidWorks: **File > Save As > STEP AP214**, for the whole assembly. Then press **SolidWorks** in the app and choose the file, or run `beachmark import machine.step -o machine`.

A STEP file holds the parts and where they stand, but not the mates. A macro for SolidWorks, [beachmark3d-mates.swb](src/beachmark3d/solidworks/beachmark3d-mates.swb), writes them to a file beside it, with the materials and masses, and the joints are then proposed from your mates. **The macro has not yet been run in SolidWorks**, so tell us what happens. Without it, the program looks for joints in the shapes (a pin in a hole, a block in a slot) and shows what it found and why. You accept, change or refuse each one, and nothing counts as a joint until you do. Then come the materials and what drives it. When the design changes, save it again and open it over the old one: your answers stay with the parts they belong to. **For SolidWorks**, in Results, lists the changes to make there, and ticks them off when the new file has them.

It does not find gears, screws, belts, springs or cams in a STEP file; add gears and screws by hand. It has been tried only with files that we wrote ourselves, not yet with one that a CAD program saved, so check the volumes and joints that it shows. A part whose shape it cannot read for certain is not weighed, and says so.

### Results as data

The JSON holds the same results, plus a list of changes as parameter, from, to and reason, so a script or an assistant can apply them and run again. [Scripting](docs/SCRIPTING.md) shows how to test a hundred versions from Python.

## Reading the result

- **Reserve** is how many times larger the loads could be before that failure happens within the life you asked for. Below 1, it fails.
- **First** is how often that failure came before every other when the uncertain inputs were varied together, as a share of all samples. If most samples survive, it is how often that failure was the nearest to happening.
- **Fails** is how often it happened within the life you asked for.
- **Suggested changes** were each put in and the whole mechanism worked out again, with typical values. If one brings another failure close, the report says which. Changes that do not help are left out.
- **Could not be assessed** means nobody has checked it. It is never counted as a pass.
- **What this rests on** starts with the inputs that would change the ranking. The HTML and JSON list every assumed number. Measure those first.

## What it checks

| Where | What can go wrong |
|---|---|
| Plain pin or bush | crushing, pin shear, bending and fatigue, wear, overheating |
| Slider | crushing, wear, overheating, jamming |
| Ball or roller bearing | rating life, static load |
| Spur and helical gears | tooth bending, fatigue, surface pressure, wear, overheating of plastic teeth |
| Bevel gears | tooth bending, and the push on both shafts |
| Worm and wheel | tooth bending, surface pressure, wear, overheating, whether it holds the load |
| Belts and chains | slipping, breaking, a toothed belt that jumps |
| Clutches and brakes | slipping, pressure on the lining |
| Springs | set, fatigue, coils that close, folding, hooks |
| Link, shaft | yielding, fatigue, buckling, tearing and fatigue of pin eyes; printed parts with their walls and infill |
| A part of any shape | yielding and fatigue, from cuts through the shape along the way the load takes |
| Screw, lead screw, press fit | yielding, stripped threads, wear, slipping, split hub |
| Cam contact, with a force you give | surface yielding |
| Drive | stalling, with friction in the joints and gear teeth; friction lock; too slow, too hot, or a gearbox past its limit |
| The whole | parts that run into each other, joints with too little play, a joint that does not reach what you asked for |

Formulas, limits and sources are in [docs/CHECKS.md](docs/CHECKS.md).

## What it cannot do

- **Nothing in it has yet been compared with a part broken on the bench.** [Proof](docs/PROOF.md) puts 50 of its answers beside published ones: 43 agree within 0.5 %, and the page says where the other 7 differ, one of them on the unsafe side (a lead screw with a collar). There is a [wear test you can run](experiments/bush_wear/README.md).
- In the test of one cycle the motion is as you give it: a motor too weak for it is reported, not slowed. **Run-up** does slow it, but treats parts as stiff, holds clutches closed, and does not follow bevel or worm gears.
- **Stress** is one part at a time, in a material that springs back, with a coarse mesh. It says how sure its peak is, and it does not replace a stress program for a part that decides the design.
- Swings between one job and the next are not counted for cracking. It says so.
- It does not check cords on drums, idlers, spiral bevel gears, or clutch heat.
- It does not read SolidWorks' own files (`.sldasm`, `.sldprt`), only STEP. An STL can stand in for the shape of one part.
- It is not a certification.

## More

- The files of the examples are in [examples/](examples), with two pumps that are not on the start page: a [radial pump](examples/radial_pump) and a [Scotch yoke pump](examples/scotch_yoke_pump)
- [Design and decisions](docs/DESIGN.md)
- [A slider-crank worked by hand](docs/WORKED_EXAMPLE.md)
- [Validation, and a test that could prove it wrong](docs/VALIDATION.md)
- [Roadmap and first issues](docs/ROADMAP.md)

## Develop

```
python -m pip install -e ".[dev]"
pytest
ruff check .
```

Apache-2.0. Not connected with Anthropic.
