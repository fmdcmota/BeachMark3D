"""The whole analysis as one call."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import replace
from functools import cache, partial
from pathlib import Path

import numpy as np

from . import clashes as clashing
from . import names, shifting
from .checks.base import Context
from .model import GROUND, Mechanism, Origin, Value
from .results import NotAssessed, Ranking
from .sampling import NameClash, Sampler


class InputError(Exception):
    """The input cannot be used. The message is written for the user."""

    def __init__(self, message: str, problems: list[str] | None = None):
        super().__init__(message)
        self.problems = problems or []


class SizeError(InputError):
    """A size that no part can have. `field` says which one."""

    def __init__(self, message: str, part: str, param: str):
        super().__init__(message)
        self.field = {"part": part, "param": param}


def read_design(path: str | Path, shapes: bool = False, params: dict | None = None) -> Mechanism:
    """Read a Partdown assembly, or a mechanism in the neutral JSON format.

    `shapes` also reads what each part of an assembly looks like. `params` changes parameters
    of the parts that an assembly uses, as for `partdown.read`.
    """
    from . import jsonio, partdown
    from .cad import design

    path = Path(path)
    if not path.is_file():
        raise InputError(f"there is no file {path}")
    if path.suffix == ".json":
        try:
            mech = jsonio.load(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, KeyError, TypeError) as error:
            raise InputError(f"{path} is not a mechanism file: {error}") from error
        if params:
            said = f"the parameters of {path.name} cannot be changed"
            raise InputError(design.RESIZE if mech.imported else said)
        design.attach(mech, path.parent, shapes)
        return mech
    if path.suffix.lower() in design.NATIVE:
        raise InputError(design.SAVE_AS)
    if path.suffix.lower() in design.STEP:
        raise InputError(
            f"{path.name} has to be imported first: beachmark import {path.name} -o a-folder"
        )
    if ".asm" not in path.name:
        raise InputError(f"{path.name} is not an assembly. Give the .asm.txt file, or a .json file")
    try:
        return partdown.read(path, params=params, shapes=shapes)
    except partdown.PartdownError as error:
        raise InputError(str(error)) from error


def size_params(mech: Mechanism, table) -> dict:
    """The `params` that a [size] table asks for, or every mistake in it at once."""
    from .loadcase import LoadCaseError, _Reader

    reader = _Reader(mech)
    # A copy such as bolt[1] is changed through the use that made it.
    uses = {re.sub(r"\[\d+\]$", "", name): body for name, body in mech.bodies.items()}
    uses = {name: body for name, body in uses.items() if "." not in name and name != GROUND}
    out: dict = {}
    for given, sizes in reader.table(table, "[size]").items():
        part = re.sub(r"\[\d+\]$", "", given)
        where = f"[size.{given}]"
        sizes = reader.table(sizes, where)
        if not reader.known(part, uses, where, "part"):
            continue
        for name, value in sizes.items():
            if not reader.known(name, uses[part].param_info, where, f"size of {part}"):
                continue
            if isinstance(value, bool) or not isinstance(value, str | int | float):
                reader.error(f"{where}.{name}", "must be a quantity such as '5 mm'")
            else:
                out.setdefault(part, {})[name] = str(value)
    if reader.errors:
        error = LoadCaseError("[size]", reader.errors)
        raise InputError(str(error), error.errors)
    return out


def check_sizes(mech: Mechanism, params: dict, designed) -> None:
    """Refuse a changed size at or below zero where the design has one above it. Angles,
    and sizes whose stated range reaches down to the value, are left alone. `designed()`
    reads the design without the changes."""
    low = []
    for use, changes in params.items():
        body = mech.bodies.get(use) or mech.bodies.get(f"{use}[0]")
        for name in changes if body else ():
            value = body.params.get(name)
            if value is None or value.unit == "deg" or value.nominal > 0:
                continue
            label, least, _ = body.param_info.get(name, ("", None, None))
            if least is None or least > 0 or value.nominal < least:
                low.append((use, body.name, name, label or name))
    if not low:
        return
    bodies = designed().bodies
    for use, body, name, label in low:
        value = bodies[body].params.get(name)
        if value is not None and value.nominal > 0:
            raise SizeError(f"{label} of {use.replace('_', ' ')} must be above zero", use, name)


def sized(path: str | Path, table, shapes: bool = False) -> Mechanism:
    """The design with the sizes of a [size] table put in, before anything is taken from it."""
    mech = read_design(path, shapes)
    if table is None or table == {}:
        return mech
    params = size_params(mech, table)
    changed = read_design(path, shapes, params)
    check_sizes(changed, params, lambda: mech)
    return changed


def shape_mark(body) -> str | None:
    """A short mark of a part's drawn shape, kept with what was weighed from it."""
    if body is None or body.shape is None:
        return None

    def bare(x):  # without the line numbers, so that a new comment changes nothing
        if isinstance(x, dict):
            return {k: bare(v) for k, v in x.items() if k != "line"}
        if isinstance(x, list | tuple):
            return [bare(v) for v in x]
        return round(x, 6) + 0.0 if isinstance(x, float) else x

    text = json.dumps(bare(body.shape), sort_keys=True)
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()[:12]


def _still_fitting(design, data: dict) -> tuple[dict, list[str]]:
    """The [measured] tables that were taken from the parts as they are now, and a note on
    those that were not."""
    measured = data.get("measured", {})
    if not isinstance(measured, dict):
        raise InputError("[measured]: must be a table")
    marked = {n: t["shape"] for n, t in measured.items() if isinstance(t, dict) and "shape" in t}
    if not marked:
        return measured, []
    bodies = sized(design, data.get("size"), shapes=True).bodies
    stale = [n for n, mark in marked.items() if n in bodies and shape_mark(bodies[n]) != mark]
    if not stale:
        return measured, []
    note = f"the saved weight of {', '.join(stale)} was not used, since the shape has changed "
    note += "since the setup was saved; save the setup again from the app"
    return {n: t for n, t in measured.items() if n not in stale}, [note]


def analyse(
    design: str | Path, loadcase: str | Path, *, samples: int = 1000, steps: int = 72, seed: int = 1
) -> tuple[Context, Ranking]:
    """Find the loads through one cycle, check every interface, and rank the failures."""
    from .loadcase import LoadCaseError, read

    try:
        data = read(Path(loadcase))
    except LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    measured, notes = _still_fitting(design, data)
    mech = sized(design, data.get("size"))
    if mech.imported:
        from .cad.design import weigh

        measured = {**weigh(mech, Path(design).parent), **measured}
    return analyse_mechanism(
        mech,
        Path(loadcase),
        samples=samples,
        steps=steps,
        seed=seed,
        folder=Path(design).parent,
        masses=measured,
        notes=notes,
        shapes=lambda: sized(design, data.get("size"), shapes=True),
    )


def analyse_mechanism(
    mech: Mechanism,
    loadcase: dict | Path,
    *,
    samples: int = 1000,
    steps: int = 72,
    seed: int = 1,
    folder: Path | None = None,
    masses: dict | None = None,
    notes: list[str] | None = None,
    shapes: Callable[[], Mechanism] | None = None,
    clashes: dict | Callable[[], dict | None] | None = None,
    tell: Callable[[float, str], None] | None = None,
) -> tuple[Context, Ranking]:
    """`analyse` for a mechanism in memory. It is changed: the load case is added to it.

    `folder` holds the part files, for PartUp. `masses` is {body: {volume_mm3, com (mm),
    inertia_mm5 (9 numbers, about com, at unit density)}} measured from the drawn shapes,
    and is used only for bodies that the design and the load case give no mass. `clashes` is
    what the app found by testing the solids of the parts (see `clashes.judge`), or a
    function that gives it once the rest is done. `tell(share, words)` hears how far the work
    is, from 0 to 1, and may raise to stop it.
    """
    from . import cases
    from .ranking import answer
    from .solver import SolveError
    from .trial import try_changes

    tell = tell or (lambda share, words: None)
    given = {"folder": folder, "masses": masses, "notes": notes, "shapes": shapes}
    try:
        ctx, modes, missed = assess(
            mech, loadcase, Sampler(samples, seed), steps, tell=tell, **given
        )
    except SolveError as error:
        raise InputError(f"the mechanism cannot be solved: {error}") from error
    except (NameClash, ValueError) as error:
        raise InputError(str(error)) from error
    motion = ctx.motion
    several = cases.given(loadcase) is not None
    ranking = answer(ctx, modes, missed)
    other = _stage(tell, "Lying another way", 0.57, 0.75)
    down = "" if motion.blocked or several else _other_down(ctx, steps, other)
    stops = [m for c in ranking.works.checks for m in (c.mode, *c.also)]
    if not several:  # a change would be tried in one job and not the others
        try_changes(ctx, ranking.standings, steps, stops, _stage(tell, "Trying changes", 0.75, 1))
    if callable(clashes):
        clashes = clashes()
    ranking = _with_clashes(ctx, ranking, modes, missed, clashes)
    ranking.down = down
    if down:
        ranking.verdict += f" {down}"
        if ranking.confidence == "clear":
            ranking.confidence = "leaning"
    return ctx, ranking


def judge_motors(
    mech: Mechanism,
    loadcase: dict,
    *,
    steps: int = 72,
    folder: Path | None = None,
    masses: dict | None = None,
) -> dict:
    """Every motor of the table on this mechanism: see `motors.judge`. `mech` is changed."""
    from . import loadcase as loadcases
    from . import motors, partup
    from .library import Library

    try:
        mech = loadcases.apply(mech, loadcase)
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    library = Library.load()
    library.own(mech.own_materials)
    _fill_measured(mech, masses or {}, library)
    if folder:
        partup.fill_mass(mech, folder, library)
    return motors.judge(mech, library, steps)


def assess(
    mech: Mechanism,
    loadcase: dict | Path,
    sampler: Sampler,
    steps: int,
    *,
    folder: Path | None = None,
    masses: dict | None = None,
    notes: list[str] | None = None,
    shapes: Callable[[], Mechanism] | None = None,
    tell: Callable[[float, str], None] | None = None,
    compare: bool = True,
) -> tuple[Context, list, list[NotAssessed]]:
    """The loads and every check, before anything is ranked: what a whole test and each point
    of a sweep share. The arguments are those of `analyse_mechanism` and `solver.solve`."""
    from . import cases

    if cases.given(loadcase):
        given = {"folder": folder, "masses": masses, "notes": notes, "shapes": shapes}
        given["compare"] = compare
        return cases.assess(assess, mech, loadcase, sampler, steps, tell, **given)
    from . import experiments, infill, partup
    from . import loadcase as loadcases
    from .checks.run import run_checks
    from .library import Library
    from .solver import Stuck, Undriven, blocked, solve
    from .weight import unweighed

    _refuse_loose(mech)
    designed = {name: body.material for name, body in mech.bodies.items()}
    try:
        mech = loadcases.apply(mech, loadcase)
    except loadcases.LoadCaseError as error:
        raise InputError(str(error), error.errors) from error
    if wrong := shifting.problem(mech):
        raise InputError(wrong)
    unseen = []
    if shapes:
        shapes = cache(shapes)  # the design is read once for all that ask
        unseen = _from_drawing(mech, shapes)
        _drawn_parts(mech, shapes)
    tell = tell or (lambda share, words: None)
    library = Library.load()
    library.own(mech.own_materials)
    kept_typed = experiments.use(mech, library)
    _refuse_layers(mech, library)
    tell(0.02, "Reading the design")
    weighed = _fill_measured(mech, masses or {}, library)
    warnings = partup.fill_mass(mech, folder, library) if folder else []
    weighed += infill.weigh(mech, library)
    _without_mass(mech, loadcase)
    loads = _stage(tell, "Loads through the cycle", 0.03, 0.48)
    try:
        motion = _within_play(partial(solve, compare=compare), mech, sampler, library, steps, loads)
    except (Stuck, Undriven) as error:
        motion = blocked(mech, sampler, steps, error)
    kept = _kept_masses(mech, designed)
    said = [*shifting.said(mech), *(notes or []), *kept_typed, *weighed, *kept, *warnings, *unseen]
    motion.notes.extend([*said, *_runs(mech)])
    ctx = Context(mech, motion, sampler, library)
    modes, missed = run_checks(ctx, tell=_stage(tell, "Checking each joint", 0.48, 0.57))
    _say_open(mech, missed)
    _say_unconfirmed(mech, motion.notes, missed)
    unweighed(ctx, modes, missed, shapes)
    lacking = _lacking(mech, folder)
    if lacking:
        modes, missed = _without(lacking, modes, missed)
    return ctx, modes, missed


def _lacking(mech: Mechanism, folder: Path | None) -> list[tuple[str, list[str], set[str]]]:
    """For each file that the design names and was not given: the file, the parts it would
    draw, and the joints that hold them."""
    # A design may name "arm.part" for the file arm.part.txt.
    ending = ".txt" if folder and any(folder.rglob("*.part.txt")) else ""
    out = []
    for name, bodies in mech.missing.items():
        joints = {
            n
            for n, joint in mech.joints.items()
            if joint.kind != "fixed" and not {joint.parent, joint.child}.isdisjoint(bodies)
        }
        out.append((name if name.lower().endswith(".txt") else name + ending, bodies, joints))
    return out


def _without(lacking: list, modes: list, missed: list[NotAssessed]) -> tuple[list, list]:
    """What can be said with parts missing. Nothing at them or at their joints is ranked, and
    each file is a gap that keeps the verdict from saying that the machine works."""
    lost: set[str] = set()
    gaps = []
    for file, bodies, joints in lacking:
        lost.update(bodies, joints)
        what = " and ".join(names.plain(b) for b in bodies)
        verb = "are" if len(bodies) > 1 else "is"
        reason = f"{file} is missing, so {what} {verb} not drawn"
        where = ", ".join([*bodies, *sorted(joints)])
        about = (*bodies, *sorted(joints))
        gap = NotAssessed(where, "a missing part", reason, names=about, works=True, lacks=file)
        gaps.append(gap)
    kept = [m for m in modes if m.kind == "works" or not {m.where, m.part} & lost]
    return kept, [*gaps, *missed]


def _within_play(solve, mech: Mechanism, sampler: Sampler, library, steps: int, tell):
    """`solve`, and where the parts lock as if rigid, again with the play at their joints."""
    from .solver import Stuck

    try:
        return solve(mech, sampler, library, steps, tell=tell)
    except Stuck as error:
        mech.slack = True
        try:
            return solve(mech, sampler, library, steps, tell=tell)
        except Stuck:
            mech.slack = False
            raise error from None


def _runs(mech: Mechanism) -> list[str]:
    """What to say where the machine stands between runs."""
    duty = mech.duty
    if not duty or not duty.rests_for:
        return []

    def said(seconds: float) -> str:
        value, unit = (seconds, "s")
        if seconds >= 7200:
            value, unit = seconds / 3600, "h"
        elif seconds >= 120:
            value, unit = seconds / 60, "min"
        return f"{float(f'{value:.3g}'):g} {unit}"

    return [
        f"tested as runs of {said(duty.runs_for)} with {said(duty.rests_for)} of rest. Life counts "
        "running time only"
    ]


def _stage(tell, words: str, start: float, end: float) -> Callable[[float], None]:
    """`tell` for one stage of the work, which says how far that stage is, from 0 to 1."""
    return lambda done: tell(start + (end - start) * done, words)


def _with_clashes(ctx: Context, ranking: Ranking, modes, missed, clashes) -> Ranking:
    """The answer with what the search for parts that hit each other found, which may come last."""
    from .ranking import answer

    try:
        hits, untested, remarks = clashing.judge(ctx.mech, clashes, ctx.sampler.n)
        ctx.motion.notes.extend(remarks)
        if hits or untested:
            ranking = answer(ctx, [*modes, *hits], [*missed, *untested])
    except ValueError as error:
        raise InputError(str(error)) from error
    return ranking


_OTHER_WAYS = {
    "+x": (1, 0, 0),
    "-x": (-1, 0, 0),
    "+y": (0, 1, 0),
    "-y": (0, -1, 0),
    "+z": (0, 0, 1),
}


def _other_down(ctx: Context, steps: int, tell: Callable[[float], None]) -> str:
    """Where nobody said which way is down, what another way would change, at nominal values."""
    from .checks.run import run_checks
    from .ranking import named, rank
    from .solver import SolveError, solve

    mech = ctx.mech
    still = {GROUND, *mech.fixed_to(GROUND)}
    if mech.down_given or all(b.mass is None for n, b in mech.bodies.items() if n not in still):
        return ""

    def answer(way, done: float) -> tuple[bool, object, dict]:
        """Whether something fails, which failure leads, and every failure by its id."""
        turned = replace(mech, gravity=9.80665 * np.array(way, float))
        sampler = Sampler(0)
        motion = solve(
            turned,
            sampler,
            ctx.library,
            steps,
            ctx.motion.path,
            compare=False,
            tell=lambda _: tell(done),
        )
        near = Context(turned, motion, sampler, ctx.library)
        found = rank(near, *run_checks(near, tell=lambda _: tell(done)))
        first = found.standings[0] if found.standings else None
        lead = first.mode if first and first.lead_share else None
        return found.survive_share == 0, lead, {s.mode.id: s.mode for s in found.standings}

    fails, lead, _ = answer((0, 0, -1), 0)
    changed = []
    for i, (way, vector) in enumerate(_OTHER_WAYS.items()):
        done = (i + 1) / (len(_OTHER_WAYS) + 1)
        tell(done)
        try:
            other_fails, other, modes = answer(vector, done)
        except SolveError:
            continue
        # Two that stay within 5%, as equal pins do, swap places without it meaning much.
        was = modes.get(lead.id) if lead else None
        level = was and other and was.reserve[0] <= 1.05 * other.reserve[0]
        level = level and was.cycles[0] <= 1.05 * other.cycles[0]
        if other_fails != fails or (other and other.id) != (lead and lead.id) and not level:
            worst = float(other.reserve[0]) if other else np.inf
            changed.append((not other_fails, worst, way, other))
    if not changed:
        return ""
    survives, _, way, mode = min(changed, key=lambda c: c[:2])
    if not survives:
        then = f"{named(mode)} would fail first"
    elif mode:
        then = f"nothing would fail, and {named(mode)} would be nearest its limit"
    else:
        then = "nothing would fail"
    return (
        f"Which way is down was not given and changes this: with weight along {way} instead "
        f"of -z, {then}. Give [gravity] if -z is not down."
    )


def _from_drawing(mech: Mechanism, shapes: Callable[[], Mechanism]) -> list[str]:
    """Note the clearance of each pin that the load case gives none for, where it is drawn,
    and the faces that could take a thrust along a pin.

    `shapes` reads the design with what its parts look like.
    """
    from . import measure

    pins = {
        name: item
        for name, item in mech.interfaces.items()
        if item.kind == "plain_pin" and name in mech.joints
    }
    bare = {name: item for name, item in pins.items() if "clearance" not in item.dims}
    faceless = [name for name, item in pins.items() if "thrust_od" not in item.dims]
    if not bare and not faceless and not mech.gears:
        return []
    drawn = shapes()
    if mech.gears:
        # The shapes are of the design; the gears are from the load case.
        for name, found in measure.tooth_overlap(replace(drawn, gears=mech.gears)).items():
            mesh = mech.gears[name]
            mesh.drawn_overlap = found
            width = mesh.dims.get("face_width")
            if width and 0 < found[0] < 0.99 * width.nominal:
                mesh.covered = found[0] / width.nominal
    for name, gap in measure.clearances(drawn, list(bare)).items():
        bare[name].drawn_clearance = Value(gap, "mm", Origin.DESIGN, "the drawing")
    for name, faces in measure.thrust_faces(drawn, faceless).items():
        pins[name].drawn_faces = faces
    hidden = [name for name, mesh in mech.gears.items() if mesh.drawn_overlap is None]
    if not hidden:
        return []
    return [
        f"where the teeth of {', '.join(hidden)} sit along the shafts could not be seen in "
        "the drawing, so it is not checked that they are side by side"
    ]


def _drawn_parts(mech: Mechanism, shapes: Callable[[], Mechanism]) -> None:
    """Give each part that is checked from its shape what it is drawn as, and each link
    its drawn holes."""
    bare = [n for n, m in mech.members.items() if m.kind in ("shape", "link")]
    bare = [n for n in bare if mech.bodies[n].mesh is None]
    if not bare:
        return
    drawn = shapes().bodies
    for name in bare:
        keys = ("mesh", "cylinders", "shape_gaps")
        for key in keys if mech.members[name].kind == "shape" else ("cylinders",):
            setattr(mech.bodies[name], key, getattr(drawn[name], key))


def _refuse_loose(mech: Mechanism) -> None:
    """An imported part that no accepted joint holds would be tested as if it stood still."""
    if not mech.imported:
        return
    from .cad.design import loose

    if names := loose(mech):
        shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" * (len(names) > 6))
        why = "no part stands still yet" if not mech.imported.get("ground") else "nothing holds"
        raise InputError(
            f"{why}: {shown}. Say what stands still, and accept or change the joints that hold "
            "each part, or leave the part out when the STEP file is opened"
        )


def _say_unconfirmed(mech: Mechanism, notes: list[str], missed: list[NotAssessed]) -> None:
    """Joints that the shapes suggest and nobody has said yes or no to are not in the test."""
    if not mech.proposals:
        return
    from .cad.design import said, unconfirmed

    open_ = unconfirmed(mech)
    if not open_:
        return
    listed = ", ".join(said(p) for p in open_[:4])
    listed += f" and {len(open_) - 4} more" * (len(open_) > 4)
    many = len(open_) > 1
    them = "them" if many else "it"
    count = f"{len(open_)} joints are" if many else "1 joint is"
    reason = f"{count} undecided, so the test is without {them}: {listed}"
    notes.append(f"{reason}.")
    missed.insert(
        0,
        NotAssessed(
            "joints",
            "whether every joint is there",
            reason,
            tuple(f"proposal.{p.id}" for p in open_),
            tuple(dict.fromkeys(n for p in open_ for n in p.parts)),
            works=True,
            undecided=them,
        ),
    )


def _say_open(mech: Mechanism, missed: list[NotAssessed]) -> None:
    """A table without a type is not used, and the report says which and what to do."""
    why = (
        "its type is still open in the load case: take out the # in front of a guess to "
        "agree, or choose one"
    )
    for i, found in enumerate(missed):
        if found.where in mech.open_joints and found.title == "moving joint":
            missed[i] = replace(found, reason=why)
    missed += [NotAssessed(n, "bar checks", why, (f"[part.{n}].type",)) for n in mech.open_parts]


def _without_mass(mech: Mechanism, loadcase: dict | Path) -> None:
    """Refuse a typed centre of mass or inertia that no mass goes with: neither is used.
    And refuse to leave a part without weight where its drawn shape was to give it."""
    from . import loadcase as loadcases

    data = loadcase if isinstance(loadcase, dict) else loadcases.read(loadcase)
    problems = [
        f'[part.{name}].mass = "shape": nothing here has weighed the drawn shape. Save the '
        "setup from the app, which writes what it weighs, or give the mass"
        for name, table in data.get("part", {}).items()
        if table.get("mass") == "shape" and mech.bodies[name].mass is None
    ]
    problems = problems or [
        f"[part.{name}].{key} needs a mass too: add mass to the same table"
        for name, table in data.get("part", {}).items()
        for key in ("com", "inertia")
        if table.get(key) is not None and mech.bodies[name].mass is None
    ]
    if problems:
        error = loadcases.LoadCaseError("the load case", problems)
        raise InputError(str(error), error.errors)


def _kept_masses(mech: Mechanism, designed: dict) -> list[str]:
    """What to say of each part that was changed while the design's mass for it stayed."""
    still = {GROUND, *mech.fixed_to(GROUND)}
    out = []
    for name, body in mech.bodies.items():
        if name in still or body.mass is None or body.mass.origin != Origin.DESIGN:
            continue
        changed = ["size"] if body.resized else []
        changed += ["material"] if body.material != designed[name] else []
        if changed:
            out.append(
                f"the design gives {name} a mass of {body.mass.nominal * 1000:.4g} g, which "
                f"stays although its {' and '.join(changed)} changed. To weigh the drawn shape "
                f'instead, write mass = "shape" under [part.{name}] in the setup'
            )
    return out


def _refuse_layers(mech: Mechanism, library) -> None:
    for member in mech.members.values():
        name = mech.bodies[member.body].material
        material = library.get(name) if name else None
        if "infill" in member.dims and material and not material.printed:
            raise InputError(
                f"[part.{member.body}].infill: {material.name} is not printed. Take it out, or "
                "give the printed material of the part"
            )
        if "layer_factor" in member.dims and material and not material.printed:
            raise InputError(
                f"[part.{member.body}].layer_factor: {material.name} is not printed, so it has "
                "no layers. Take it out, or give the printed material of the part"
            )


def _fill_measured(mech: Mechanism, masses: dict, library) -> list[str]:
    """Take what the drawn shape says where nothing else does, and say where a mass that
    was given is spread as the shape is."""
    typed = []
    for name, found in masses.items():
        body = mech.bodies.get(name)
        if body is None or all(x is not None for x in (body.mass, body.com, body.inertia)):
            continue
        try:
            volume = float(found["volume_mm3"]) * 1e-9
            com = np.array(found["com"], float).reshape(3) * 1e-3
            inertia = np.array(found["inertia_mm5"], float).reshape(3, 3) * 1e-15
        except (KeyError, TypeError, ValueError):
            raise InputError(
                f"the measured mass of {name} needs volume_mm3, com [x, y, z] and "
                "inertia_mm5 (9 numbers)"
            ) from None
        if not (np.isfinite([volume, *com, *inertia.ravel()]).all() and volume > 0):
            continue
        if body.mass is None:
            density = body.params.get("density")
            if density is None:
                material = library.get(body.material) if body.material else None
                density = material.props.get("density") if material else None
            if density is None:
                continue
            low = None if density.low is None else volume * density.low
            high = None if density.high is None else volume * density.high
            source = "measured from the drawn shape"
            body.mass = Value(
                volume * density.nominal,
                "g",
                Origin.GEOMETRY,
                source,
                low,
                high,
                "volume x density",
            )
        else:
            typed.append(name)
        if body.com is None:
            body.com = com
        if body.inertia is None:
            body.inertia = inertia * (body.mass.nominal / volume)
    if not typed:
        return []
    return [
        f"{', '.join(typed)}: the centre of mass and inertia are those of the drawn shape, "
        "as if the mass given is spread evenly through it"
    ]
