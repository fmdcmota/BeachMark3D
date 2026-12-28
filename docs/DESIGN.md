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
**STEP:** read for its parts and where they stand, by our own reader, so that assemblies from SolidWorks and other CAD can be tested. It holds no mates (a SolidWorks macro can write them beside it, see `cad/mates.py`), so without them the joints are proposed from the shapes, each with its reason, and none counts until the user accepts it. A joint that the shapes cannot settle is asked, never guessed. The area and volume of every face are also worked out from its own surface, and a part where the two ways differ is not weighed. Small faults can pass: coil springs of a few turns come out about 1% light, and shallow ball caps up to 12%, which there is a few cubic millimetres.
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

**Through time:** a second solver (`dynamics.py`) takes the loads as given and finds the motion, for run-ups, landings and end stops, on the same constraint rows. The screen is `static/dynamics.js`, in the lower pane of Results. See [CHECKS.md](CHECKS.md).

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

**Since:** Results has "Stress", a finite element run of one part with the loads of one moment, written in numpy (`fe.py`, `fe_mesh.py`, `fe_part.py`). It colours the part and takes no part in the ranking; [CHECKS.md](CHECKS.md) gives its tests and limits.

### 9. Form

**Choice:** one Python library, used in two ways: a desktop app that runs on the user's own computer (`beachmark ui`), and a command line that writes text, JSON and one self-contained HTML file.
**Main reason:** the answer is a place on a moving machine, so it should be shown there. All outputs come from one dictionary, so they cannot disagree. The JSON lists changes as parameter, from, to and reason, so a CAD assistant can apply them.
**How the app is made:** a small server from Python's standard library, and plain JavaScript modules with [three.js](https://threejs.org) for the view and [Manifold](https://github.com/elalish/manifold) for the solids. Both are kept in the repository, so it installs with `pip`, needs no build step and works offline. It listens only on this computer, refuses requests from other web pages and from programs without the key it makes at each start, and keeps only the chosen theme: every request carries the design with it.

**The window:** on Windows a Win32 window that Python opens with `ctypes`, filled by the WebView2 runtime that is already installed, so it adds a few tens of kilobytes and no dependency. A packaged browser (Electron and the like) would add about 100 MB. On Linux it is WebKitGTK through the system's bindings, and where neither is there, an installed browser without tabs or address bar.
**What can be kept:** the report (HTML), the setup (TOML) with any changed sizes, the changed part files (zip), a picture (PNG) and an 8 s film of the view. The page makes the picture and the film itself.
**What the picture is:** the shapes, the motion and the forces are worked out. The colours show the calculated reserve of a whole part or joint, spread over its surface near the place that fails. They are not a stress map. Playing the whole life, and a part snapping, are illustrations of the median estimate, and say so.
**How it is laid out:** tabs and a bar of commands at the top, the design and the properties of what is chosen on the left, the model in the middle with motion, messages and tests below it, the answer on the right. The section "The frame and its panes" below says what each place is for. Controls are ink on graphite or bone, and colour is kept for three things: the parts, the scale of reserves, and red or amber for what fails or is close. Nothing is ever green, because an estimate is not a pass. `style.css` holds the colours, sizes and controls of both themes, `icons.js` the small icons and `icons-large.js` those of the command bar, and each pane has one script and one style sheet of its own. Every number and unit goes through `text.js`. One font is bundled (35 KB), nothing is fetched from the web, and a test keeps the package under 1.2 MB.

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
| `checks/helical`, `bevel`, `worm`, `belt` | What these drives add: the force between two shafts for the load solver (a gear mesh is one row of its equations, a belt too), and their checks. `web/static/belts.js` is the belt form |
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
| `build` | A mechanism drawn on a plane (`web/static/build.js`): follows its motion, lays the parts in layers so that no pin or part crosses another, and writes ordinary `.asm` and `.part` text with a load case. The drawing rides in a comment of the assembly, so it opens in the plane again |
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

### Seeing it move, and the view

- As soon as the driven joint is known the mechanism is shown moving, at 15 rpm or a stroke in 4 s where no speed has been typed. The places of the parts do not depend on the speed. The chart says so, the setup is not touched and a test still asks for the speed.
- Dragging a part follows the motion that is already known: the step at which the point taken hold of lies nearest to the pointer on the screen, never more than a sixth of a turn away in one move. Escape goes back. There is no dragging with two free movements and no force while dragging.
- Parts that no chain of joints ties to what stands still are drawn faded and named under the view.
- The mouse follows CAD habit: left drag on a moving part moves it, left or middle drag beside it turns, Ctrl+middle or right drag moves the view, the wheel zooms to the pointer, a double click centres a place. Number keys 1 to 4 choose how the parts are drawn, so the standard views are on Alt+1 to 7.

## The frame and its panes

`index.html` holds one grid with a place for everything. `layout.js` decides what stands where, `ribbon.js` draws the two rows at the top, `commands.js` is the one table of commands, and `actions.js` says what each does. A pane is one script with `mount(root, app)`, called once from `app.js`, and one style sheet.

**What a pane is given.** `root` is its own element in the grid. It has a size already and keeps it: the pane fills it (`display: flex`, a column), scrolls inside a `.scroll`, and never sets its own width or height. A `ResizeObserver` on `root` tells it of a new size. An empty `root` has no tab and takes no room, so a pane is there as soon as it draws something.

| Pane | `root` | Where | Tab, or when it is shown |
|---|---|---|---|
| Design tree | `.tree-pane` | left, above | Design |
| Properties | `.setup-pane` | left, below; in the place of the tree in a low window | Properties |
| Bar over the view | `.strip` | over the model, top centre | always |
| Model | `.view` | middle | always |
| Beside what is chosen | `.beside` | a layer over the model, as large as it; only its children take the pointer | something is chosen |
| Motion | `.bottom` | lower pane | Motion |
| Sweep, its chart | `.sweep-pane` | lower pane | Sweep, in Study only |
| Messages | `.messages-pane` | lower pane | Messages |
| Tests | `.tests-pane` | lower pane; in a window of 1200 px or more, a strip 57 px high along the whole bottom (`root.closest(".foot")`) | Tests |
| Clutches: what each gear engages | `.shift-pane` | lower pane; `shift.js` also puts the gear beside Run test and what is engaged over the model | Clutches, in Set up, once there is a clutch |
| A test of every gear | `.everygear-pane` | lower pane | Every gear, in Results, where there are gears |
| Joints read from SolidWorks | `.import-pane` | right | Design, for as long as something is drawn in it. Before the other two |
| Before the test | `.before-pane` | right | Design and Set up, until there is a result |
| Results | `.results-pane`; `results.js` still mounts in `.right-in` inside it | right | whenever nothing else is |
| Study, its settings and answer | `.study-pane` | right | Study |
| Contents of the report | `.contents-pane` | right | Report |
| Report on screen | `.sheet` | over the model and the lower pane | Report |

**The head of a pane.** Its first child is `<div class="pane-head"><h2 class="grow">Name</h2>…tools…</div>`, 28 px. Where panes share a place, the frame lays their tabs over the left end of the head, hides the `h2` and leaves room, so the pane does not have to know. A number for its tab goes in `root.dataset.count`.

**What it can ask and hear.**

- Workspace: `app.state.workspace` is `design`, `setup`, `results`, `study` or `report`; `app.go(id)` opens one; the event `workspace` brings `{from, to}`. A workspace is an arrangement of panes and commands and never a mode: nothing chosen, typed or shown changes with it. Only the first test of a design opens Results by itself.
- What is chosen: `app.state.selected` is `{kind, name}` or null, with `kind` one of `body`, `joint`, `gear`, `mesh`, `mode`; `app.select(ref)` and the event `select`; `app.hover(ref)` and `hover` for the pointer.
- Layout: `app.layout.open(name)` brings a pane into sight, by its `data-pane` name (`design`, `properties`, `import`, `motion`, `sweep`, `messages`, `tests`, `before`, `results`, `study`, `contents`); `app.layout.isOpen(name)`; `app.layout.low`, `.narrow` and `.tall` say what the window has room for; the event `layout` follows every change. A pane that is not open keeps drawing into its hidden `root`, or waits for `layout`.
- `app.emit("ask", {path})` opens Properties at that field, from anywhere.
- `app.open()` lists the paths of the answers that are still needed.

**Commands.** Nothing on the page does anything of its own that a command does too.

- `app.do(id)` does it, or says why not; `app.can(id)`, `app.why(id)` ("" when it can), `app.isOn(id)`, `app.has(id)`. The event `commands` comes when any of these may have changed.
- In a pane, `button(app, id, "small" | "bare" | "large", word)` of `buttons.js` gives the HTML of a command's button: icon, name for a screen reader, tip, grey and pressed states. Any other element with `data-do="<id>"` does the command when pressed.
- `app.provide(id, run)` or `app.provide(id, {run, can, on, items, tip})` says what a command does. The last to provide it wins, so a new pane takes over from what `actions.js` does in the meantime. A command whose `needs` names a part that is still to come (`MODULES`) is shown nowhere until that part provides it; then its button, menu line, key and line in the search appear by themselves. A new command is one row in the table and one place in `BAR` or `MENUS`.

**There and back with SolidWorks** (`roundtrip.js`): "For SolidWorks" is a sheet of part, size, from, to and why, kept by the window; only a length measured from the drawing ticks itself off (within 0.02 mm). A STEP file that was dropped, or picked for watching, is looked at every 2 s; a newer saving is offered, never read by itself.

**Finding things.** Ctrl+K (`search.js`) looks through the names and tips of all commands, the parts, joints, gear pairs and failures, and every size and setting. A value typed behind a name, as in "face width 12", sets it in one step that Undo takes back; a value with a range is opened in Properties instead, so that no range is lost unseen. What cannot be done now is listed after the rest, with the reason.

**Help, tour and your own keys.** F1 (`help.js`) opens a pane over the right side about the command under the pointer, the field, the failure chosen or what was not assessed, else the contents with a search. It reads the checks from `docs/CHECKS.md` (served as `help/checks.md`; `setup.py` puts a copy into the package) and the commands from their table, so a new check or command is in it by being there; a check is matched to its heading by name (`HEADINGS`), else by where the document writes `.<name>` in backticks. `customise.js` is the page of shortcuts, where keys are changed and commands put in the quick toolbar, with a sheet to print; `tour.js` is the tour on the slider-crank, offered once on the start page.

**The status bar** (`status.js`) says at the left what is under the pointer, or else what is chosen, or else the next sensible step, which a click takes; then what the program last did; at the right the last answer, units and grid, and the three buttons that fold the panes.

**By keyboard.** F6 goes round the areas: tabs, command bar, tree, properties, bar over the model, model, lower pane, right pane, status bar. A row of buttons is one stop for Tab, and the arrows move inside it. Ctrl+PageUp and Ctrl+PageDown change the tab. Every key is in the command table and on the page of shortcuts (?).

**Sizes.** Tabs 30, command bar 88 or 34 in one row, status bar 24, seams 1. Left 300, right 392, lower pane 188; from 1900 px wide 360 and 480, from 1200 high 240; below 1240 wide 280 and 340. Below 820 px of height the command bar is one row and Properties takes the place of the tree. Below 1100 px of width the right pane becomes a tab of the left one. Rows of a list 24, small rows and tables 12/16, body and tree 13/18, heads of columns 11/14. Corners 3 for controls, 4 for menus and what floats, 0 for panes. Only menus and tips have a shadow.

**Where a value comes from.** `inputs.js` lists every value that a test will use as typed, from the design, assumed or missing, and says what will be left out of the test and what would let it in. Properties and Before the test both draw from it, so a mark in a field and a number on the right never differ. A value that stands in for a blank is written there once, as docs/CHECKS.md has it, and a test compares the two. The fields are in `setup.js`, one function for each page; `properties.js` picks the page (`pageOf(state, path)`). A size or choice that the schema of the load case gains shows up under More without a change here.

**What each pane shows.** The frame joins two drawings. A is the classic one: command bar, one tree, scale beside the model, fixed answer over tabs. B is the one of workspaces: properties under the tree, sizes typed in the model, tests with the change that led to each.

| Pane | From A | From B |
|---|---|---|
| Design tree | One tree: Parts, Joints, Gear pairs, Setup, Results; filter; marks at the lower right of the icon (amber triangle: an answer is needed; red disc: fails; amber disc: close; ring: not assessed), the worst one on a folded branch; reserve at the right, then the eye. No columns of its own for material: quiet text after the name | Copies fold into one line ("Planet pin ×3") that shows the worst of them; `=` drawn and `≈` assumed on a setup line; F2 renames |
| Properties | Groups that fold and say in a phrase what they hold; rows of 24 with label, field and unit in the field | Always there under the tree, never a page with a tick and a cross: a change shows at once and Undo takes it back. A mark in the field says where its value comes from. Alike joints change together. Nothing chosen: the design and the test |
| Before the test | The rows of what the test will use, each as given, from the design, assumed or needed | The four numbers on top, what will not be assessed, and Run test as the only strong button |
| View | Bar over the model at the top centre; the scale of reserves standing at the left; cube with its axes; numbered callouts | The bar beside what is chosen, with its sizes to type and "more"; what Section and Exploded can be set to, under the bar |
| Results | Verdict, figure and scale fixed on top; under them the tabs Failures, Does it work?, Not assessed, Changes, Compare; one line of 24 for each failure, its detail under it | The change to apply beside the reason; everything turns grey when a value was changed since, and stays readable |
| Motion, Messages, Tests | The three tabs; the player at the right end of their row; Messages lists all that the program assumed, could not read or found, each leading to its place | Tests, oldest first: number, reserve on one scale, and the change that led to it; right click goes back to it |
| Study | The curve in the lower pane | What to vary, limits and goal at the right; a point of the curve can be looked at and taken over |
| Report | | The sheet as it will be printed, in the middle; its contents at the right |

The Windows installer is a PowerShell script (`installer/install.ps1`), so that nothing has to be
downloaded to build or run it. It writes only below its own folder, the Start menu and
`HKEY_CURRENT_USER\Software`; `-RegistryFile` and the folder options let it be tried without touching
the real ones.

A `.step`, `.stp` or `.beach` file named at the start (a double click) reaches the page whole, in the
answer to `start`, and is opened there as a dropped file is, so there is one way in (`web/opening.py`).

`[case.<name>]` tables are the jobs of one machine (`cases.py`): each is a whole test of its own, and only the results are joined. See CHECKS.md. In Set up the Jobs pane (`static/duty.js`) edits them and the starts in an hour; in Results the failures stand against the jobs below the list.

**Parts, materials and the printer** (`library.js`, `standard.py`). Three dialogs: standard parts, the materials library and the printer's gauge. A setup writes the sizes of a chosen part and says `standard = "608"`; it carries its own materials as `[[material]]` tables and the gauge's reading as `[printer]`, so that it gives the same answer on another computer. Both are also kept in the data folder of this one.

`beachmark check` and `scripting.py` run designs for scripts: what was not assessed ends with its own
exit code and is never a pass unless it is named as allowed. See SCRIPTING.md.

**If it jams** (Results tab) opens a panel over the results, so that the model stays in view. It
says what the motor pushes with when the output is blocked at each step of the cycle, and what that
breaks. A click on its chart or on a failure shows the machine at that moment. Nothing is worked out
until it is asked for, and it never changes the verdict.

The exploded view takes the design apart along the joints' axes, in the order of assembly backwards; copies of one part go together, and a dashed line runs from each joint to where its part has gone. The slider runs from together to apart, and the film of it holds the view still while the parts go out and come back.

**It broke** (Results tab) asks what broke, how and after how long, and answers beside the model:
whether the test saw it coming, what each input would have to be on its own, and what the test does
not look at there. It never says which input it was.

**Play at the output** (Results tab) says how loose the machine is at its output, new and after so
many hours, with a chart through the cycle and what each joint adds.
Targets are typed in one small box (the Targets command) and answered at the top of the results, under the verdict: met, not met or can't say, with one line for each. No tick and no colour for met.

Balloons are numbered as the parts list numbers its lines, one for each kind of part, on the copy where it shows. They stand on a ring outside the model, placed so that no two leaders cross, and a part that cannot be seen from here is named at the foot of the view instead.

The drawing sheet (Report, Drawing) is one SVG in mm, A4 or A3, in first or third angle. Its lines are the drawn solids’ sharp edges and the outlines of their round sides; what lies behind something is found on a picture of depths at 8 pixels to a mm of paper and left out, so a line may end up to 0.2 mm early or late. Overall sizes are those of the solids in the position shown. Diameters are of the circles of edges that share a joint’s axis. No tolerances are given.

**Numbers and reasons.** In Report: one table of every input with its value, range and source, the lowest reserve with it at each end, and a line for the person's own reason, kept in the setup.

**The report.** A title block that the person fills in (all optional), a list of contents, page numbers where the browser gives them, A4 or Letter as the printer is set, Ctrl+P, and a one-page form that never leaves out what was not looked at.

**The working.** From an opened failure, or "Show the working": a dialog that sets out one result as a calculation, with a list to go to any other, a way from each input to its field, and a copy as text. `working.py` writes it from the same loads as the check and leaves it out where it does not come to the same reserve.

## Assumptions made while planning

1. A user has the `.part` and `.asm` text. Asking for the files in the 3D Builds chat should work, but this was not tried.
2. Most first users print in PLA or PETG and run small, slow mechanisms.
3. The motor holds its speed. A motor that slows under load changes the inertia forces, which are small at these speeds.

## The project file

`name.beach` is a zip (`project.py`): `project.json` with the setup, sizes, views and notes, the design
files under `files/`, one JSON file for each of the last ten tests, and the STL shapes. `beachmark ui
name.beach` opens it. A file from somebody else is untrusted: the sizes are capped, names are checked as
those of any design, nothing is written to disk, and the report of a stored test is built again from the
tags a report uses. A test keeps the version that worked it out; a test made with other design files
shows as out of date. Unsaved work is copied to the data folder every few seconds, one copy for each
window, and offered at every start until it is recovered or discarded; a window that is still open is
known by a lock its program holds. A project that fails to open leaves the one before on screen. Save
writes only to the file that the design on screen came from, and asks where after another design was
opened. Double click on a `.beach` file does not open it yet: that needs a file association.

Views and notes (`notes.js`) are in the lower pane. A note's place is kept in its part's own frame, so
it moves with the part. Views and notes marked "In the report" are drawn at its end.

## Inch units

Only what is shown and typed changes (`web/static/inch.js`); the calculation and every file stay in SI. 1 in = 25.4 mm, 1 lbf = 4.4482216152605 N, 1 lb = 453.59237 g, 1 psi = 6894.757293168 Pa. A bare number typed in a field is of the unit shown beside it and is stored with that unit written out (`2 in`). Data exports (JSON, study CSV), the measure-it-yourself sheet, the screen for drawing a mechanism, the materials and bearings library, the weighing sheet and Run-up and impact stay metric.
