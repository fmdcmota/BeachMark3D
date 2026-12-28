# Scripts and batches

## One table for many designs

    beachmark check designs/gearbox designs/lift --at-least 1.5 --csv results.csv

Each argument is a design file, or a folder with `main.asm.txt` in it. The load case is the
`loadcase.toml` beside it. There is a row for each design: its name, the lowest load reserve
and what has it, what fails or is below `--at-least` (1 if not given), and what was not assessed.

The command ends with one of these codes:

| Code | Meaning |
|---|---|
| 0 | every design passed: nothing fails, no reserve is below the one asked, nothing left unassessed |
| 1 | something fails or is below the reserve asked |
| 2 | a design could not be read or run; its row says why |
| 3 | nothing is below, but something was not assessed, which is not a pass |

`--allow-gaps` allows every gap. `--allow-gap parts` lets one kind of thing stay unassessed. It is the word before the colon in
the list, and may be given more than once. The command line never looks for parts that hit each
other (the app does), so a check that ends with 0 needs at least `--allow-gap parts`.
Nothing allows a failure.

The reserve is the one at typical values. The spread and the share of samples that fail are in
the report of `beachmark run`; a design can pass here and still fail in a good share of samples.

`beachmark run design.asm.txt loadcase.toml --at-least 1.5` prints its usual report and ends
with the same codes.

## From Python

`beachmark3d.scripting` has `open_design(design, loadcase=None)`. A design has `set(key, value)`
for a value of the load case, `set_size(part, name, value)` for a size the design names, and
`run(samples=1000, steps=72, seed=1)`. A result has `verdict`, `works`, `reserves` (weakest
first), `lowest`, `not_assessed`, `problems(at_least, allow)`, `to_dict()` and `to_text()`.
Nothing is written to your files. These three examples are run by the tests.

Run a design and read it:

```python
from beachmark3d import scripting

result = scripting.open_design("examples/slider_crank").run(samples=100)
print(result.verdict)
for name, reserve in list(result.reserves.items())[:3]:
    print(f"{name}: {reserve:.2f}")
```

Try three lengths of a bush:

```python
from beachmark3d import scripting

for length in ("8 mm", "12 mm", "16 mm"):
    design = scripting.open_design("examples/slider_crank")
    design.set("joint.crank_pin.length", length)
    result = design.run(samples=100)
    print(length, f"{result.reserves['crank_pin.bush_wear']:.2f}")
```

Stop a build where a change makes the design weaker than you accept:

```python
from beachmark3d import scripting

result = scripting.open_design("examples/slider_crank").run(samples=100)
below, gaps = result.problems(1.5, allow=("parts",))
for line in below:
    print("fails:", line)
for line in gaps:
    print("not assessed:", line)
# in a real build script: raise SystemExit(1 if below or gaps else 0)
```
