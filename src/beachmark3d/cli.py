"""Command line: init, show and run."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .api import InputError, analyse, read_design
from .model import GROUND


def _init(args) -> int:
    from .loadcase import template

    out = Path(args.output or Path(args.design).parent / "loadcase.toml")
    if out.exists() and not args.force:
        raise InputError(f"{out} exists already. Use --force to replace it")
    out.write_text(template(read_design(args.design)), encoding="utf-8", newline="\n")
    print(f"Wrote {out}. Fill in the blanks, then run:\n  beachmark run {args.design} {out}")
    return 0


def _show(args) -> int:
    mech = read_design(args.design)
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
        print(f"  ! {gap.where}: {gap.reason}. {gap.effect}".rstrip())
    return 0


def _run(args) -> int:
    from . import report

    ctx, ranking = analyse(
        args.design, args.loadcase, samples=args.samples, steps=args.steps, seed=args.seed
    )
    result = report.to_dict(ctx, ranking)
    if args.json:
        text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False)
        if args.json == "-":
            print(text)
        else:
            Path(args.json).write_text(text + "\n", encoding="utf-8", newline="\n")
    if args.html:
        Path(args.html).write_text(report.to_html(result), encoding="utf-8", newline="\n")
    if args.json != "-":
        print(report.to_text(result))
        for path in filter(None, (args.json, args.html)):
            print(f"Wrote {path}")
    return 0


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

    show = commands.add_parser("show", help="list the parts and joints that were read")
    show.add_argument("design")
    show.set_defaults(do=_show)

    run = commands.add_parser("run", help="rank the failures")
    run.add_argument("design")
    run.add_argument("loadcase", help="the .toml file")
    run.add_argument("--json", metavar="FILE", help="write the result as JSON; - prints it")
    run.add_argument("--html", metavar="FILE", help="write the report as one HTML file")
    run.add_argument("--samples", type=int, default=1000, help="default 1000")
    run.add_argument("--steps", type=int, default=72, help="steps through one cycle, default 72")
    run.add_argument("--seed", type=int, default=1, help="same seed, same answer")
    run.set_defaults(do=_run)
    return parser


def main(argv: list[str] | None = None) -> int:
    # Windows consoles may not be UTF-8; a unit symbol must not end the run.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = _parser().parse_args(argv)
    try:
        return args.do(args)
    except InputError as error:
        print(f"beachmark: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
