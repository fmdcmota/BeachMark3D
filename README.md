# BeachMark3D

**What breaks first?** Give it a mechanism and the job it has to do. It works out the load on every joint through one full cycle, checks each one, and ranks what is likely to fail first, how, when, and what to change.

![A small press in the app: the crank pin glows red, and the list beside it says that it overheats first](docs/images/press.webp)

Beach marks are the rings that a fatigue crack leaves on a broken part.

It reads assemblies written in Partdown, the CAD language behind 3D Builds. That tool tests one part at a time. This one covers what happens between the parts: friction at one joint loads the next, a bush wears out, a motor stalls.

> Results are estimates for comparing designs. They are not a certification.

## Try it

You need Python 3.11 or newer. It runs on Windows, WSL, Linux and macOS.

```
git clone https://github.com/fmdcmota/BeachMark3D
cd BeachMark3D
python -m pip install .
beachmark ui
```

This opens the app in your browser. Try one of the samples, or drop in your own design. Then:

- **Watch it move**, cut it open, pull it apart, or look through it.
- **Say what it does:** what drives it, what it works against, and how long it should last. Pins, bores, guides and gears are measured from the parts, and the app asks only for the rest.
- **Test it.** The parts take the colour of how near they are to failing, the forces move with the mechanism, and the list says what goes first and why.
- **Play its whole life** to see wear and heat build up until something gives.
- **Apply a suggested change**, or drag a size, and test again.

Everything runs on your computer, and no file leaves it.

![The geared winch pulled apart and cut open](docs/images/winch.webp)

The same test from the command line:

```
beachmark run examples/slider_crank/main.asm.txt examples/slider_crank/loadcase.toml --html report.html
```

The sample is a small press: a motor turns a crank, and a rod pushes a ram. It takes a few seconds, and the answer starts like this (shortened):

```
Most likely to fail first: bearing surface overheats (crank_pin), after about 7.1 minutes of
running (first in 62% of the samples where something fails). Something fails within the wanted
200 hours in 82% of samples. 2 things could not be assessed, and one of those could fail earlier.
Confidence: leaning

RANKING (wanted life 200 h)
#   part: how it fails                leads  fails  reserve (5 to 95)
1   rod: bearing surface overheats    62%    58%    0.883 (0.367 to 3.05)
2   rod: bush wears past its limit    27%    58%    0.731 (0.0529 to 6.03)
3   base: bearing surface overheats   7%     32%    1.31 (0.556 to 4.69)

WHAT TO CHANGE
  increase crank_pin.length from 8 to 19 mm: more area to cool. Tried: the reserve goes from
    0.73 to 1.6.
```

The app gives figures a little different from these, because it also weighs the parts from their shapes.

The wide ranges are honest. The friction of printed PLA on steel is not known to better than about four times, nor its wear rate to better than about ten. The report says that measuring those two would settle the most.

## Use your own design

In the app, drop the files on the page. From the command line:

1. **Get the source.** You need the `.asm.txt` file and the `.part.txt` files it uses, in one folder. STEP and STL will not do, because they have no joints.
2. **Look at what was read:** `beachmark show main.asm.txt`
3. **Write a load case:** `beachmark init main.asm.txt` makes a draft with the sizes it could measure. Guesses are marked, and stay out until you agree. Fill in the drive, the loads and how long it should last.
4. **Run it:** `beachmark run main.asm.txt loadcase.toml --html report.html --json report.json`

The JSON holds the same results, plus a list of changes as parameter, from, to and reason, so a script or an assistant can apply them and run again.

## Reading the result

- **Reserve** is how many times larger the loads could be before that failure happens within the life you asked for. Below 1, it fails.
- **Leads** is how often that failure came first when the uncertain inputs were varied together. It is counted among the samples in which something failed. If most samples survive, it is counted among those instead, and shows which failure is nearest.
- **Fails** is how often it happened within the life you asked for.
- **Tried** means that the change was put in and the whole mechanism worked out again. If it brings another failure close, the report says which. Changes that do not help are left out.
- **Could not be assessed** means nobody has checked it. It is never counted as a pass.
- **What this rests on** starts with the inputs that would change the ranking. The HTML and JSON list every assumed number. Measure those first.

## What it checks

| Where | What can go wrong |
|---|---|
| Plain pin or bush | crushing, pin shear, bending and fatigue, wear, overheating |
| Slider | crushing, wear, overheating, jamming |
| Ball or roller bearing | rating life, static load |
| Spur gears | tooth bending, fatigue, surface pressure, wear, overheating of plastic teeth |
| Link, shaft | yielding, fatigue, buckling, tearing and fatigue of pin eyes |
| Screw, lead screw, press fit | yielding, stripped threads, wear, slipping, split hub |
| Cam contact, with a force you give | surface yielding |
| Drive | stalling, with friction in the joints and gear teeth; friction lock |

Formulas, limits and sources are in [docs/CHECKS.md](docs/CHECKS.md). It does not cover impact, backlash, motion driven by a cam, or helical, bevel and worm gears.

## More

- Two more samples: a [geared winch](examples/geared_winch) and a [lid on two hinges](examples/hinged_lid)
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
