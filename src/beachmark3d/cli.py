"""Command line: import, init, show, run, check, sweep, compare-test, ui and shortcut."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
from pathlib import Path

from . import __version__, _threads  # noqa: F401  (_threads before numpy)
from .api import InputError, analyse, read_design
from .kinematics import open_loops
from .model import GROUND


def _quoted(path) -> str:
    """A path as it can be pasted into a command."""
    return f'"{path}"' if " " in str(path) else str(path)


def _write(path: str | Path, text: str) -> None:
    """Write a whole file or none of it, if the run is stopped on the way."""
    path = Path(path)
    if path.exists() and not path.is_file():  # a pipe or a device cannot be swapped in
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    try:
        part.write_text(text, encoding="utf-8", newline="\n")
        os.replace(part, path)
    finally:
        part.unlink(missing_ok=True)


def _gap(gap) -> str:
    return f"  ! {gap.where}: {gap.reason}. {gap.effect}".rstrip()


def _say_unread(design: str) -> None:
    """A mistake in the design can make the load case look wrong, so it is said first."""
    try:
        gaps = read_design(design).gaps
    except InputError:
        return  # the design is what stopped the run, and the message says so
    if gaps:
        said = ["beachmark: not all of the design could be read, which may be the cause:"]
        print("\n".join(said + [_gap(g) for g in gaps]), file=sys.stderr)


def _init(args) -> int:
    from .loadcase import template
    from .measure import suggest

    out = Path(args.output or Path(args.design).parent / "loadcase.toml")
    if out.exists() and not args.force:
        raise InputError(f"{out} exists already. Use --force to replace it")
    mech = read_design(args.design, shapes=True)
    draft = suggest(mech)
    text = template(mech, draft)
    try:
        _write(out, text)
    except OSError as error:
        raise InputError(f"cannot write {out}: {error.strerror}") from error
    command = f"beachmark run {_quoted(args.design)} {_quoted(out)}"
    found = sum(n["from"] != "guess" for n in draft.notes)
    guessed = len(draft.notes) - found
    print(f"Wrote {out}. The design gave {found} answers, and {guessed} more are guesses to check.")
    print(f"Fill in the blanks, then run:\n  {command}")
    return 0


def _step(path: str):
    """A STEP file read and not yet saved: (mechanism, files, parts)."""
    from .cad import design

    file = Path(path)
    if file.suffix.lower() in design.NATIVE:
        raise InputError(design.SAVE_AS)
    try:
        text = file.read_bytes().decode("utf-8", "replace")
    except OSError as error:
        raise InputError(f"cannot read {file}: {error.strerror}") from error
    return design.read_step(file.name, text, tell=None, mates=_mates_beside(file))


def _mates_beside(file: Path) -> tuple[str, str] | None:
    """What the SolidWorks macro wrote beside a STEP file, found by its name."""
    beside = file.with_name(f"{file.stem}.mates.json")
    if not beside.is_file():
        return None
    try:
        return beside.name, beside.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise InputError(f"cannot read {beside}: {error.strerror}") from error


def _say_proposals(mech) -> None:
    from .cad.design import said, unconfirmed

    if not mech.proposals:
        return
    open_ = len(unconfirmed(mech))
    print(f"Proposed joints: {len(mech.proposals)}, {open_} not confirmed by anybody.")
    for found in sorted(mech.proposals, key=lambda p: ("ask", "check", "likely").index(p.trust)):
        state = found.trust if found.state == "open" else found.state
        print(f"  [{state}] {said(found)}: {found.why}")


def _design_in(folder: Path, stem: str) -> Path:
    """The design that was imported into `folder`."""
    found = []
    for path in sorted(folder.glob("*.json")):
        try:
            if read_design(path).imported:
                found.append(path)
        except InputError:
            continue
    named = [p for p in found if p.stem == stem]
    if len(named or found) != 1:
        what = "several imported designs" if found else "no imported design"
        raise InputError(f"there is {what} in {folder}")
    return (named or found)[0]


def _update(args, out: Path) -> int:
    """A newer STEP file into the folder of its design. What was there is kept beside it."""
    from .cad import design, update
    from .loadcase import LoadCaseError, read, to_toml

    main = _design_in(out, Path(args.design).stem)
    file = Path(args.design)
    if file.suffix.lower() in design.NATIVE:
        raise InputError(design.SAVE_AS)
    try:
        text = file.read_bytes().decode("utf-8", "replace")
    except OSError as error:
        raise InputError(f"cannot read {file}: {error.strerror}") from error
    setup = out / "loadcase.toml"
    try:
        case = read(setup) if setup.is_file() else {}
    except LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    mech, files, found = update.update(main, file.name, text, case, mates=_mates_beside(file))
    try:
        for old in [main, *([setup] if case else [])]:
            _write(old.with_name(f"{old.name}.before"), old.read_text(encoding="utf-8"))
        for name, content in files.items():
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            _write(out / name, content)
        if case:
            _write(setup, to_toml(found["loadcase"]))
    except OSError as error:
        raise InputError(f"cannot write in {out}: {error.strerror}") from error
    print(f"Updated {main} from {file.name}. The design before it is in {main.name}.before")
    words = {"look": "Needs a look", "moved": "Moved or changed", "kept": "Kept"}
    for status, heading in words.items():
        listed = [c for c in found["changes"] if c["status"] == status]
        if listed:
            print(f"{heading}:")
            for c in listed:
                print(f"  {c['name']}: {c['words']}")
    _say_proposals(mech)
    return 0


def _import(args) -> int:
    out = Path(args.output or Path(args.design).with_suffix(""))
    if args.update:
        return _update(args, out)
    mech, files, _ = _step(args.design)
    there = [n for n in files if (out / n).exists()]
    if there and not args.force:
        raise InputError(f"{out / there[0]} exists already. Use --force to replace it")
    try:
        for name, text in files.items():
            (out / name).parent.mkdir(parents=True, exist_ok=True)
            _write(out / name, text)
    except OSError as error:
        raise InputError(f"cannot write in {out}: {error.strerror}") from error
    main = out / next(iter(files))
    print(f"Wrote {main} and {len(files) - 1} mesh files. No joint is confirmed yet.")
    if said := mech.imported.get("mates"):
        print(f"Read {said['read']} mates from {said['file']}.")
        for note in said["notes"]:
            print(f"  ! {note}")
    _say_proposals(mech)
    print(f"Confirm them in the app:\n  beachmark ui {_quoted(main)}")
    return 0


def _show(args) -> int:
    step = Path(args.design).suffix.lower() in (".step", ".stp", ".sldasm", ".sldprt")
    mech = _step(args.design)[0] if step else read_design(args.design)
    print(f"{mech.name}: {len(mech.bodies)} parts, {len(mech.joints)} joints")
    for joint in mech.joints.values():
        ends = f"{joint.parent} -> {joint.child}"
        extra = " (closes a loop)" if joint.closure else ""
        if joint.follows:
            extra += f" (follows {joint.follows}, ratio {joint.ratio:g})"
        print(f"  {joint.name:24} {joint.kind:12} {ends}{extra}")
    for body in mech.bodies.values():
        if body.name != GROUND:
            print(f"  part {body.name:19} {body.material or 'no material'}")
    for gap in mech.gaps:
        print(_gap(gap))
    for said in open_loops(mech):
        print(f"  ! {said}")
    for remark in mech.imported.get("remarks", []):
        print(f"  ! {remark}")
    _say_proposals(mech)
    return 0


def _run(args) -> int:
    from . import report

    try:
        ctx, ranking = analyse(
            args.design, args.loadcase, samples=args.samples, steps=args.steps, seed=args.seed
        )
    except InputError:
        _say_unread(args.design)
        raise
    result = report.to_dict(ctx, ranking)
    piped = args.json == "-"
    if piped and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # JSON is UTF-8, even redirected on Windows
    files = []  # (path, text)
    if args.json:
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        if piped:
            print(text)
        else:
            files.append((args.json, text + "\n"))
    if args.html:
        files.append((args.html, report.dated(report.to_html(result), datetime.date.today())))
    written, failed = [], []
    for path, text in files:
        try:
            _write(path, text)
            written.append(path)
        except OSError as error:
            failed.append(f"cannot write {path}: {error.strerror}")
    if not piped:
        print(report.to_text(result))
        for path in written:
            print(f"Wrote {path}")
    sys.stdout.flush()
    if failed:
        print(f"beachmark: {'; '.join(failed)}", file=sys.stderr)
        return 1
    if args.at_least is None:
        return 0
    return _asked(ctx, ranking, args, sys.stderr if piped else sys.stdout)


def _asked(ctx, ranking, args, out) -> int:
    from . import scripting

    below, gaps = scripting.Result(ctx, ranking).problems(args.at_least, _allowed(args))
    for label, lines in (("fails", below), ("not assessed", gaps)):
        for line in lines:
            print(f"{label}: {line}", file=out)
    return scripting.BELOW if below else scripting.GAPS if gaps else scripting.PASSED


def _sweep(args) -> int:
    """Test the machine at each value of a range, and print what that says."""
    from . import loadcase as loadcases
    from . import sweep
    from .api import _still_fitting, size_params, sized

    try:
        data = loadcases.read(Path(args.loadcase))
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    masses, notes = _still_fitting(args.design, data)
    given = data.pop("size", None)
    data.pop("measured", None)
    mech = sized(args.design, given)
    params = size_params(read_design(args.design), given) if given else {}

    def design(sizes: dict, shapes: bool):
        return read_design(args.design, shapes, sizes or None)

    listed = sweep.variables(mech, data)
    variable = sweep.find(listed, args.value)

    def test(at: dict) -> dict:
        return sweep.point(
            design,
            data,
            at,
            listed,
            params=params,
            folder=Path(args.design).parent,
            masses=masses,
            steps=args.steps,
        )

    low = variable["low"] if args.low is None else args.low
    high = variable["high"] if args.high is None else args.high
    key = variable["key"]
    if args.against:
        up = sweep.find(listed, args.against[0])
        try:
            bottom, top = float(args.against[1]), float(args.against[2])
        except ValueError:
            raise InputError("--against takes a value and two numbers") from None
        side = sweep.SIDE if args.points is None else args.points
        across_values = sweep.spaced(low, high, side, variable["now"])
        up_values = sweep.spaced(bottom, top, side, up["now"])
        points = [test({key: x, up["key"]: y}) for y in up_values for x in across_values]
        rows = [[f"{variable['label']} ({variable['unit']})", f"{up['label']} ({up['unit']})"]]
        rows[0] += ["Lowest reserve (×)", "Set by", "Note"]
        for p in points:
            found = sorted((r["reserve"], r["title"]) for r in p.get("results", {}).values())
            first = [f"{found[0][0]:.3g}", found[0][1]] if found else ["", ""]
            at = [f"{p['at'][k]:g}" for k in (key, up["key"])]
            rows.append([*at, *first, p.get("gap", "")])
        said = sweep.map_sentence(points, variable, up)
    elif args.at_least is not None:
        points = []
        want = "largest" if args.largest else "smallest"
        search = (low, high, args.at_least, want, args.only)
        while (x := sweep.nearer(points, key, *search)) is not None:
            points.append(test({key: x}))
        answer = sweep.best(points, variable, *search)
        said = " ".join([answer["headline"], *answer["sides"]])
        rows = sweep.table(points, variable)
    else:
        count = sweep.POINTS if args.points is None else args.points
        values = sweep.spaced(low, high, count, variable["now"])
        points = [test({key: x}) for x in values]
        said = sweep.sentence(points, variable)
        rows = sweep.table(points, variable)

    if args.csv:
        try:
            _write(args.csv, sweep.to_csv(rows))
        except OSError as error:
            raise InputError(f"cannot write {args.csv}: {error.strerror}") from error
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip())
    print(f"\n{said}")
    missed = sorted({m for p in points for m in p.get("missed", [])})
    if missed:
        print("Not assessed: " + "; ".join(missed) + ".")
    print(f"{sweep.CAPTION} {sweep.NOBODY_LOOKED}")
    if variable["group"] == "Sizes of the parts" and masses:
        print(sweep.WEIGHTS_KEPT)
    for note in notes:
        print(f"Note: {note}.")
    if args.csv:
        print(f"Wrote {args.csv}")
    return 0


def _allowed(args) -> list[str]:
    return ["all"] if args.allow_gaps else args.allow_gap


def _check(args) -> int:
    from . import scripting

    run = {"samples": args.samples, "steps": args.steps, "seed": args.seed}
    rows, code = scripting.table(args.designs, args.at_least, _allowed(args), **run)
    if args.csv:
        try:
            _write(args.csv, scripting.to_csv(rows))
        except OSError as error:
            raise InputError(f"cannot write {args.csv}: {error.strerror}") from error
    widths = [max(len(row[i]) for row in rows) for i in range(4)]
    for row in rows:
        print("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=False)).rstrip())
    for row in rows[1:]:
        first = "why" if row[1] == "could not be run" else "fails or below"
        for label, said in ((first, row[4]), ("not assessed", row[5])):
            if said:
                print(f"\n{row[0]}, {label}: {said}")
    return code


def _compare_test(args) -> int:
    from .weartest import compare

    said, inside = compare(args.results, args.design, args.loadcase)
    print(said)
    return 0 if inside else 1


def _ui(args) -> int:
    if args.design and Path(args.design).suffix.lower() in (".sldasm", ".sldprt"):
        raise InputError(
            f"{Path(args.design).name} cannot be read: save it in your CAD program as STEP"
        )
    try:
        if args.browser or args.no_browser:
            from .desktop import state
            from .web.server import serve

            serve(args.port, not args.no_browser, args.design, state.data_folder())
        else:
            from .desktop import open_app

            open_app(args.design, args.port)
    except OSError as error:
        raise InputError(f"cannot start the app on port {args.port}: {error.strerror}") from error
    return 0


def _shortcut(args) -> int:
    from .desktop import shortcut

    try:
        if args.remove:
            changed, done = shortcut.remove(), "Removed"
        else:
            changed, done = shortcut.install(desktop=args.desktop), "Made"
    except OSError as error:
        raise InputError(f"cannot change the shortcut: {error.strerror or error}") from error
    for file in changed:
        print(f"{done} {file}")
    if not changed:
        print("There was no shortcut to remove.")
    return 0


# Memory grows with the samples: the geared winch example takes about 2 MB for each.
MOST_SAMPLES = 20000


def _at_least(low: int, most: int | None = None):
    def read(text: str) -> int:
        try:
            number = int(text)
        except ValueError:
            number = None
        if number is None or number < low:
            raise argparse.ArgumentTypeError(f"give a whole number, {low} or more (not {text!r})")
        if most is not None and number > most:
            raise argparse.ArgumentTypeError(f"the largest is {most} (not {number})")
        return number

    return read


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="beachmark", description="Estimate which part or joint of a mechanism fails first."
    )
    parser.add_argument("--version", action="version", version=f"beachmark {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="write a load case to fill in")
    init.add_argument("design", help="the .asm.txt file, or a mechanism .json")
    init.add_argument("-o", "--output", help="default: loadcase.toml beside the design")
    init.add_argument("--force", action="store_true", help="replace an existing file")
    init.set_defaults(do=_init)

    step = commands.add_parser("import", help="make a design from an assembly saved as STEP")
    step.add_argument("design", help="the .step or .stp file")
    step.add_argument("-o", "--output", help="the folder; default: the file's name")
    again = step.add_mutually_exclusive_group()
    again.add_argument("--force", action="store_true", help="replace existing files")
    again.add_argument(
        "--update", action="store_true", help="a newer file: keep what was decided in the folder"
    )
    step.set_defaults(do=_import)

    show = commands.add_parser("show", help="list the parts and joints that were read")
    show.add_argument("design")
    show.set_defaults(do=_show)

    run = commands.add_parser("run", help="rank the failures")
    run.add_argument("design")
    run.add_argument("loadcase", help="the .toml file")
    run.add_argument("--json", metavar="FILE", help="write the result as JSON; - prints it")
    run.add_argument("--html", metavar="FILE", help="write the report as one HTML file")
    run.add_argument(
        "--samples",
        type=_at_least(100, MOST_SAMPLES),
        default=1000,
        help=f"default 1000, at most {MOST_SAMPLES}",
    )
    run.add_argument(
        "--steps", type=_at_least(24), default=72, help="steps through one cycle, default 72"
    )
    run.add_argument("--seed", type=_at_least(0), default=1, help="same seed, same answer")
    run.add_argument(
        "--at-least", type=float, metavar="RESERVE", help="end with an error code if below it"
    )
    run.add_argument("--allow-gaps", action="store_true", help="what was not assessed may pass")
    run.add_argument(
        "--allow-gap", action="append", default=[], metavar="KIND", help="one kind, such as parts"
    )
    run.set_defaults(do=_run)

    check = commands.add_parser("check", help="test many designs and give one table")
    check.add_argument("designs", nargs="+", help="design files, or folders with main.asm.txt")
    check.add_argument("--at-least", type=float, default=1.0, metavar="RESERVE", help="default 1")
    check.add_argument("--allow-gaps", action="store_true", help="what was not assessed may pass")
    check.add_argument(
        "--allow-gap", action="append", default=[], metavar="KIND", help="one kind, such as parts"
    )
    check.add_argument("--csv", metavar="FILE", help="write the table")
    check.add_argument("--samples", type=_at_least(100, MOST_SAMPLES), default=1000)
    check.add_argument("--steps", type=_at_least(24), default=72)
    check.add_argument("--seed", type=_at_least(0), default=1)
    check.set_defaults(do=_check)

    sweeps = commands.add_parser("sweep", help="change one value over a range and test each")
    sweeps.add_argument("design", help="the .asm.txt file, or a mechanism .json")
    sweeps.add_argument("loadcase", help="the .toml file")
    sweeps.add_argument("value", help="a size such as rod.thick, or a setting such as drive.speed")
    sweeps.add_argument("low", nargs="?", type=float, help="default: the range of the design")
    sweeps.add_argument("high", nargs="?", type=float)
    sweeps.add_argument("--points", type=_at_least(2, 25), help="default 9, or 7 a side for a map")
    sweeps.add_argument(
        "--against", nargs=3, metavar=("VALUE", "LOW", "HIGH"), help="a second value: a map"
    )
    sweeps.add_argument("--at-least", type=float, metavar="RESERVE", help="find the best value")
    sweeps.add_argument(
        "--largest", action="store_true", help="the largest that does, not smallest"
    )
    sweeps.add_argument(
        "--only", metavar="PLACE", help="judge one joint or part, such as crank_pin"
    )
    sweeps.add_argument("--csv", metavar="FILE", help="write the table")
    sweeps.add_argument("--steps", type=_at_least(24), default=72, help="steps through one cycle")
    sweeps.set_defaults(do=_sweep)

    bench = commands.add_parser("compare-test", help="put a bench wear test beside its prediction")
    bench.add_argument("results", help="the filled-in results.csv")
    bench.add_argument("--design", help="default: main.asm.txt beside the results")
    bench.add_argument("--loadcase", help="default: loadcase.toml beside the results")
    bench.set_defaults(do=_compare_test)

    ui = commands.add_parser("ui", aliases=["app"], help="open the app")
    ui.add_argument("design", nargs="?", help="an .asm.txt, .step, .stp or .beach file to open")
    ui.add_argument("--port", type=_at_least(0), default=0, help="default: any free port")
    where = ui.add_mutually_exclusive_group()
    where.add_argument("--browser", action="store_true", help="open it in a web browser tab")
    where.add_argument("--no-browser", action="store_true", help="only print the address")
    ui.set_defaults(do=_ui)

    shortcut = commands.add_parser("shortcut", help="put BeachMark3D in the Start or app menu")
    shortcut.add_argument("--desktop", action="store_true", help="on the desktop as well")
    shortcut.add_argument("--remove", action="store_true", help="take the shortcuts away")
    shortcut.set_defaults(do=_shortcut)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows consoles may not be UTF-8; a unit symbol must not end the run.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    try:
        return args.do(args)
    except KeyboardInterrupt:
        print("beachmark: stopped", file=sys.stderr)
        return 130
    except InputError as error:
        print(f"beachmark: {error}", file=sys.stderr)
        return 2
    except MemoryError:
        print("beachmark: not enough memory; give fewer --samples or --steps", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
