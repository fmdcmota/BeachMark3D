# Design

Claims are tagged: **[C]** checked on 27 December 2026, with a link; **[B]** taken from the project brief and not rechecked; **[J]** judgement.

## Recommendation

Build it, as a new project. Make it a small Python library with a visual app and a command line, Apache-2.0, with numpy as its only dependency. Read joints straight from the Partdown source with our own reader. Take loads, speeds and sizes from one short file that the user writes. Prescribe the motion, solve for the force at every joint, and let friction depend on those forces. Check each interface with closed-form formulas. Turn every result into one number, the **load reserve**: how many times larger the loads could be before that failure happens within the wanted life. Vary the uncertain inputs together and count which failure comes first. Try each suggested change on the whole mechanism before giving it.

What makes it different is the interaction: friction at one joint raises the load at the next, and the ranking covers every joint, not one part.

**The biggest reason it might fail:** the answer is only as good as the sizes, loads and wear rates people type in. If filling in the load case takes longer than printing the part and trying it, nobody will use it. So the tool measures what it can from the shapes of the parts and asks only for the rest. In the sample that settles 25 answers, guesses 12 more, and leaves four to the user: speed, motor torque, load and wanted life. Wear rates are still the weak point, because no drawing holds them.

## What changed from the starting position

| Starting position | Now | Why |
|---|---|---|
| PartUp for solids and mass | Optional, for mass only | None of its 13 releases has a file to download, so it needs a Rust toolchain [[C]](https://api.github.com/repos/pzfreo/partup/releases). That breaks "works in a few minutes" |
| Parse `.asm` for joints | Parse `.asm` **and** the frames in `.part` | Joints name frames that live in the part files. In 1,766 public parts, 90% of frames are plain coordinates, so no CAD kernel is needed [C, our own count] |
| Report how often each failure comes first | That, plus the load reserve | When nothing fails, "how often first" has no answer. The reserve still ranks |
| Sample the uncertain inputs | Also sample how joints share load | Every flat linkage is three times overconstrained once it is drawn in 3D, so some reactions are never unique [J, standard mechanics] |
| CLI, then a skill | A local app with a 3D view, and a CLI with JSON that lists changes to make | A ranking is hard to trust until you see where it points. The JSON already carries what an assistant needs, so a skill is a wrapper for later |
| Measured sizes need a CAD kernel | The shapes are read from the source, and a small solid library in the browser builds them | Of 1,766 public parts, 94% were read in full and none crashed the reader [C, our own count] |

## The ten decisions

### 1. Is it worth building?

**Choice:** yes, as a new project.
**Main reason:** no tool was found that goes from the joints of a mechanism to a ranked list of failures. That is a failed search and not proof: search limits cut it short [C].
**Neighbours:**

- [EngineLab](https://github.com/jeremygideonbareh/enginelab) predicts life for engines and guesses joints from STEP geometry [C]. Its life model is an engine cycle, so extending it means replacing the core.
- [PartCAD](https://github.com/partcad/partcad/pull/823) can pass joint loads from a simulation into the FEA of one chosen part [C]. This is the closest pipeline. It uses the loads at the end of a run, and no ranking, fatigue or wear was seen.
- [PartdownCAD](https://github.com/KrustyLeBot/PartdownCAD), [open-partdown](https://github.com/3d-builds/open-partdown) and [open-3d-builds](https://github.com/3d-builds/open-3d-builds) move assemblies or stress one part [C].
- [machdesign](https://github.com/1nkz-coder/machdesign) has sound formulas for shafts, gears and press fits, but no wear and no thread stripping [C, by reading]. It is a useful cross-check, not a base.

**Strongest alternative:** a PartCAD plugin. It has users and a simulator, but its 3D Builds import drops the joints [C].
**What would change this:** 3D Builds adding its own check across joints, or PartCAD ranking failures.

### 2. Input path

**Choice:** our own reader for `.asm` and for the parameters, materials, frames and shapes of `.part`. No geometry kernel in Python.
**Main reason:** the joint graph exists only in the source. STEP drops it [B], and PartUp keeps it internal and exports a still snapshot [C].
**Partdown 3:** the forces need only parameters, frames, materials and gears, so features it does not know are skipped. A frame that depends on geometry becomes a named gap that the user can fill.
**Shapes:** each part becomes a tree of extrusions, turned shapes, cuts and patterns, which says what is drawn without building it. Pin and bore sizes are read straight from its cylinders. A fillet or chamfer on all edges of a plain block or disc is drawn. Other finishing, such as shells, is left out of the picture and listed as a gap. The meaning of some statements was worked out from the PartUp guide and from public designs, and not checked against a kernel [J].
**Closures:** public designs also write `close x = revolute(...)` and `close x = fixed(...)`, beyond the three in the brief [C].
**STEP:** not in version 1. It has no joints, so they would be guesses.
**build123d:** not in version 1, but the way in exists. The tool also reads its own neutral JSON, so an exporter is one short script.
**Strongest alternative:** a joint export in PartUp. Its [clean-room policy](https://github.com/pzfreo/partup/blob/main/CLEAN_ROOM.md) shuts out contributors who have read private Partdown references [C]. Anyone who has worked from Anthropic's manual should ask before sending compiler code. Opening an issue that asks for joints in the JSON is fine.
**What would change this:** PartUp publishing wheels and joint data.

### 3. Internal model

**Choice:** plain typed dataclasses in [model.py](../src/beachmark3d/model.py), also readable and writable as JSON. They hold bodies, joints, interfaces, gears, members, a drive, loads and a duty. Nothing in them mentions Partdown.
**Main reason:** every number is a `Value` with its spread and its origin: user, design, geometry, table or default. The report can then list what it assumed without any extra bookkeeping.
**Strongest alternative:** URDF or MJCF. Neither can hold fits, wear limits or where a number came from.
**What would change this:** a second importer that needs something the model cannot express.

### 4. Missing information

**Choice:** one TOML file. The user must give the drive, the wanted life, at least one load (or say there is none), and the type and size of each joint. `beachmark init` writes a draft.

| May be defaulted, and is then listed | Never defaulted |
|---|---|
| friction, wear rate, wear limit, cooling, ambient temperature, layer direction, spread of a load | joint type and size, material, drive speed, wanted life, external load, motor torque |

Without the motor torque the tool still runs, and lists stalling under "could not be assessed".
**Strongest alternative:** a questionnaire. Easier once, but it cannot be kept beside the design or changed by a script.
**What would change this:** watching three people fill it in and seeing where they stop.

### 5. Load solver

**Choice:** our own inverse dynamics in numpy.
**Main reason:** the motion is known, so the forces come from linear algebra at each step, exactly and in milliseconds.

- **Closed loops** are solved as exact constraints. MuJoCo treats them as soft [[C]](https://github.com/google-deepmind/mujoco/blob/4.2.0/doc/computation/index.rst).
- **Friction** depends on the reactions, and the reactions on friction. The solver takes the balance that is reached as friction grows from zero to its full value. If the forces grow without limit before that, the mechanism has locked itself, which is reported as a jam. Simply repeating the sum until it settles is not enough: it runs away in some mechanisms that do not lock, such as a lift held up beside its rail. MuJoCo's joint friction ignores the load [[C]](https://github.com/google-deepmind/mujoco/blob/4.2.0/doc/computation/index.rst).
- **Overconstrained joints**, such as a door on two hinges: take the split that rigid parts on equally stiff joints would give, vary the stiffnesses between samples, name the joints, and say how far it moves their loads. Loads that statics does fix stay exact.
- **Doubtful loads are said, not passed.** A dead point, a peak that moves with the steps, a joint past its limit or a loop drawn open is reported. [CHECKS.md](CHECKS.md) gives the rules.
- **Geared mechanisms** are followed for as many turns of the motor as it takes every part to come back to where it began. One turn of a motor behind 3 to 1 gears shows only a third of what the crank does. The steps are chosen so that a fast shaft is not seen at the same angle every time.

**Strongest alternative:** Project Chrono. It reports joint reactions [[C]](https://api.projectchrono.org/classchrono_1_1_ch_link_base.html), but its Python package comes through conda, and `pip install pychrono` fetches an unrelated scheduling package [[C]](https://pypi.org/project/pychrono/).
**What would change this:** needing impact, backlash or a motor that slows under load. Then the motion is an unknown and Chrono earns its place.

### 6. Failure checks

**Choice:** closed-form checks for each kind of interface. Formulas, limits and sources are in [CHECKS.md](CHECKS.md).
**Printed plastics:** strength across layers is a fraction of strength along them. If the layer direction is unknown, the fraction becomes an uncertain input and the report says so.
**Strongest alternative:** wrapping machdesign. It would add a days-old dependency for about a third of the checks.
**What would change this:** the physical test in [VALIDATION.md](VALIDATION.md) disagreeing with the wear model.

### 7. Ranking

**Choice:** two numbers for each failure.

- **Reserve:** the factor on the loads at which this failure just happens within the wanted life. For overload it is the safety factor. For wear it is limit ÷ depth, because depth grows in step with load. For stalling it is available ÷ needed torque. Below 1 means it fails.
- **Lead share:** how often it happens before anything else, as a share of all samples. If something fails in fewer than half of the samples, it is instead how often it is nearest to failing in one that survives. Mixing the two would let a failure that is often near, but seldom happens, pass for the one that happens first. Among failures, the earliest wins. If two fail on the first cycle, the one with the lower reserve wins, because the load builds up until the weakest gives. The shares add up to the share of samples that fail (or survive), so there is one order. The share of samples in which each one fails is given beside it.

All inputs are drawn together, so parts that share a material or a friction value move together. Each input's effect is how far the ranking shifts between its low third and its high third. The report lists those first, and says "too close to call" when it is. When it is close to even whether anything fails at all, the verdict says that before it names a failure.

**Suggested changes** come from the formula of the failure, which does not know what else the size does. So each one is put into the mechanism, the loads are found again and every check is run again. The report gives the new reserve and any failure that the change brings close. A change that does not help, or that makes the weakest place weaker, is dropped.
**Strongest alternative:** sorting by nominal safety factor. It gives one order and hides how weak it is. In the [worked example](WORKED_EXAMPLE.md) it would name wear at the crank pin, after 144 hours, when the same pin is likely to overheat within minutes.
**What would change this:** strong interaction between failures, such as wear that raises clearance and then impact. That needs a simulation through time.

### 8. FEA

**Choice:** none in version 1.
**Main reason:** 3D Builds already tests single parts [B]. Its weak spot is knowing the loads, and that is what this tool gives.
**Strongest alternative:** scikit-fem on the two or three worst parts.
**What would change this:** a part with no closed-form section turning up as the likely first failure in real use.

### 9. Form

**Choice:** one Python library, used in two ways: a desktop app that runs on the user's own computer (`beachmark ui`), and a command line that writes text, JSON and one self-contained HTML file.
**Main reason:** the answer is a place on a moving machine, so it should be shown there. All outputs come from one dictionary, so they cannot disagree. The JSON lists changes as parameter, from, to and reason, so a CAD assistant can apply them.
**How the app is made:** a small server from Python's standard library, and plain JavaScript modules with [three.js](https://threejs.org) for the view and [Manifold](https://github.com/elalish/manifold) for the solids. Both are kept in the repository, so it installs with `pip`, needs no build step and works offline. It listens only on this computer, refuses requests from other web pages and from programs without the key it makes at each start, and keeps only the chosen theme: every request carries the design with it.

**The window:** on Windows a Win32 window that Python opens with `ctypes`, filled by the WebView2 runtime that is already installed, so it adds a few tens of kilobytes and no dependency. A packaged browser (Electron and the like) would add about 100 MB. On Linux it is WebKitGTK through the system's bindings, and where neither is there, an installed browser without tabs or address bar.
**What can be kept:** the report (HTML), the setup (TOML) with any changed sizes, the changed part files (zip), a picture (PNG) and an 8 s film of the view. The page makes the picture and the film itself.
**What the picture is:** the shapes, the motion and the forces are worked out. The colours show the calculated reserve of a whole part or joint, spread over its surface near the place that fails. They are not a stress map. Playing the whole life, and a part snapping, are illustrations of the median estimate, and say so.
**How it is laid out:** parts and setup on the left, the model in the middle with its tools on it and time below, the results on the right. Controls are ink on graphite or bone, and colour is kept for three things: the parts, the scale of reserves, and red or amber for what fails or is close. Nothing is ever green, because an estimate is not a pass. `style.css` holds the colours, sizes and controls of both themes, `icons.js` the icons, and each panel has one script and one style sheet of its own. Every number and unit goes through `text.js`. One font is bundled (35 KB), nothing is fetched from the web, and a test keeps the package under 1.1 MB.

**Strongest alternative:** a hosted web page, with Python running in the browser. Nothing to install, but the first visit downloads tens of megabytes. The app keeps no state, so it can move there later.
**What would change this:** people asking for it inside 3D Builds. Then wrap the same command as a skill.

### 10. Licensing

**Choice:** Apache-2.0, with numpy (BSD) as the only runtime dependency.
**Shipped with the app:** three.js (MIT), Manifold (Apache-2.0) and the font Hanken Grotesk (SIL OFL 1.1), with their licences beside them.
**What that rules out in the core:** Gmsh, CalculiX, Tamaas and `bpy`. Gmsh 5.0.0 is stated as GPL in its [source](https://gitlab.onelab.info/gmsh/gmsh/-/raw/gmsh_5_0_0/LICENSE.txt) and as AGPL on [PyPI](https://pypi.org/project/gmsh/), so treat it as AGPL until that is settled [C].
**How to isolate them:** run them as separate programs that the user installs, passing files both ways. Never import them, and never ship them.
**Partdown:** no Anthropic file, manual text, solver or kernel is included. The reader is new code, but it was **not** written under clean-room rules: part of Anthropic's Partdown manual was read while planning it, beside PartUp's Apache-2.0 reference and public designs. Do not offer it to PartUp. The licence of the language itself is still unknown [B].

## Architecture

```mermaid
flowchart LR
    ASM[".asm and .part source"] --> READ["partdown<br/>joints, frames, materials"]
    JSON["neutral JSON"] --> MODEL
    READ --> MODEL["model<br/>Mechanism"]
    READ --> SHAPES["shape trees<br/>and cylinders"] --> MEASURE["measure<br/>drafts the load case"] --> TOML
    SHAPES --> APP["app<br/>draws, moves, asks, shows"]
    TOML["loadcase.toml"] --> LC["loadcase"] --> MODEL
    PU["PartUp, optional"] -.-> MODEL
    MODEL --> SOLVE["solver<br/>reactions, friction, drive effort"]
    TABLE[("material table")] --> SOLVE
    TABLE --> CHECKS
    SOLVE --> CHECKS["checks<br/>pins, gears, links, screws"]
    CHECKS --> RANK["ranking<br/>first failure, influences"]
    RANK --> TRIAL["trial<br/>suggested changes"]
    TRIAL -.->|"solve again"| SOLVE
    TRIAL --> OUT["report<br/>text, JSON, HTML"]
    OUT --> APP
    APP -->|"setup, and mass from the drawn solids"| LC
```

| Module | Job |
|---|---|
| `partdown` | Reads the CAD source into a `Mechanism`, with a shape tree for each part. Records what it could not resolve |
| `measure` | Drafts a load case from the shapes. Marks each answer as measured, from the design, or a guess |
| `loadcase` | Adds what the CAD cannot know. Reports all mistakes at once |
| `jsonio` | The neutral format, for other CAD tools |
| `kinematics` | Positions and speeds from the joints, loops and gears |
| `solver` | One full cycle, and every joint reaction in every sample |
| `checks` | One function for each failure mode. A missing input gives "can't assess" |
| `sampling` | Draws the uncertain inputs and remembers them |
| `clashes` | Turns parts that the app found running into each other into reasons why it does not work |
| `works` | Whether it works at all, from the results of kind `works`, said before what fails first |
| `ranking` | Reserve, lead share, influences and the verdict |
| `trial` | Puts each suggested change into the mechanism and works it out again |
| `report` | One dictionary, three outputs |
| `web` | The app: a server for this computer only, the scene to draw, and the page in `web/static`. `clash.js` there tests the solids of every pair of parts over the motion, in a worker |
| `desktop` | The window around the app, its icon and its shortcuts |

### The model, shortened

```text
class Value:      nominal: float; unit: str; origin: Origin; source: str; low: float|None; high: float|None
class Body:       name; material; mass: Value|None; com; inertia; build_dir; frames: dict[str, Frame]
class Joint:      name; kind; parent; child; frame_parent; frame_child; closure; follows; ratio; lead
class Interface:  joint; kind; dims: dict[str, Value]; materials: dict[str, str]; options
class GearMesh:   joint_a; joint_b; part_a; part_b; dims; materials; internal
class Member:     body; kind; start; end; dims          # a link or a shaft
class Drive:      joint; mode; speed; start; stop; stroke_time; effort: Value|None
class Load:       body; size: Value; point; kind; direction; schedule
class Duty:       life: Value; ambient: Value
class Mechanism:  bodies; joints; interfaces; gears; members; drive; loads; duty; gaps
```

Everything is in SI. `gaps` holds what was found but could not be used, so nothing drops out quietly.

### A load case

The full file is [examples/slider_crank/loadcase.toml](../examples/slider_crank/loadcase.toml).

```toml
[drive]
joint = "main_bearing"
speed = "60 rpm"
motor_torque = "0.8 N*m"

[duty]
life = "200 h"

[[load]]
name = "press force"
body = "ram"
at = "face"
force = "30 N"
direction = "against_motion"

[joint.crank_pin]
type = "plain_pin"
d = "=crank.pin_d"        # read from the design
length = "=rod.thick"
pin = "hardened steel"
bush = "PLA"
```

Two more tables belong to a setup saved in the app. `[size.<part>]` changes parameters of a part that the main assembly uses:

```toml
[size.rod]
thick = "10 mm"
```

The sizes are put into the design before anything is read from it, so `=rod.thick` above is then 10 mm. They take the same units as in the app, and a part or size that is not there is an error. `[measured.<part>]` holds `volume_mm3`, `com` (mm) and `inertia_mm5` of a drawn shape. The app writes it so that `beachmark run` weighs the parts as the app did, since the command line draws none; it gives the mass of a part that has none otherwise, and the centre of mass and inertia that go with a mass given without them. Take it out if you change a size by hand.

## Assumptions made while planning

1. A user has the `.part` and `.asm` text. Asking for the files in the 3D Builds chat should work, but this was not tried.
2. Most first users print in PLA or PETG and run small, slow mechanisms.
3. The motor holds its speed. A motor that slows under load changes the inertia forces, which are small at these speeds.
