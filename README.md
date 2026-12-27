# BeachMark3D

**What breaks first?** Give it a mechanism and the job it has to do. It works out the load on every joint through one full cycle, checks each one, and ranks what is likely to fail first, how, when, and what to change.

Beach marks are the rings that a fatigue crack leaves on a broken part.

It reads assemblies written in Partdown, the CAD language behind 3D Builds. That tool tests one part at a time. This one covers what happens between the parts: friction at one joint loads the next, a bush wears out, a motor stalls.

> Results are estimates for comparing designs. They are not a certification.

## Try it

You need Python 3.11 or newer. It runs on Windows, WSL, Linux and macOS.

```
git clone https://github.com/fmdcmota/BeachMark3D
cd BeachMark3D
python -m pip install .
beachmark run examples/slider_crank/main.asm.txt examples/slider_crank/loadcase.toml --html report.html
```

The sample is a small press: a motor turns a crank, and a rod pushes a ram. It takes about five seconds, and the answer starts like this (shortened):

```
Most likely to fail first: bush wears past its limit (crank_pin) ... 2 things could not be
assessed, and one of those could fail earlier.
Confidence: leaning

RANKING (wanted life 200 h)
#   part: how it fails                leads  fails  reserve (5 to 95)
1   rod: bush wears past its limit    51%    58%    0.731 (0.0529 to 6.04)
2   rod: bearing surface overheats    24%    22%    1.74 (0.57 to 7.09)
3   motor: motor stalls               19%    3%     1.36 (1.05 to 1.82)

WHAT TO CHANGE
  increase crank_pin.length from 8 to 17 mm: lowers the pressure
```

The wide ranges are honest. The wear rate of printed PLA on steel is not known to better than about ten times, and the report says that measuring it would settle the most.

## Use your own design

1. **Get the source.** You need the `.asm.txt` file and the `.part.txt` files it uses, in one folder. STEP and STL will not do, because they have no joints.
2. **Look at what was read:** `beachmark show main.asm.txt`
3. **Write a load case:** `beachmark init main.asm.txt` makes a draft. Fill in the drive, the loads, how long it should last, and the size of each joint.
4. **Run it:** `beachmark run main.asm.txt loadcase.toml --html report.html --json report.json`

The JSON holds the same results, plus a list of changes as parameter, from, to and reason, so a script or an assistant can apply them and run again.

## Reading the result

- **Reserve** is how many times larger the loads could be before that failure happens within the life you asked for. Below 1, it fails.
- **Leads** is how often that failure came first when the uncertain inputs were varied together. Where nothing failed, it counts the one that came nearest.
- **Fails** is how often it happened within the life you asked for.
- **Could not be assessed** means nobody has checked it. It is never counted as a pass.
- **What this rests on** starts with the inputs that would change the ranking. The HTML and JSON list every assumed number. Measure those first.

## What it checks

| Where | What can go wrong |
|---|---|
| Plain pin or bush | crushing, pin shear, bending and fatigue, wear, overheating |
| Slider | crushing, wear, overheating, jamming |
| Ball or roller bearing | rating life, static load |
| Spur gears | tooth bending, fatigue, surface pressure, wear |
| Link, shaft | yielding, fatigue, buckling, pin eyes |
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
