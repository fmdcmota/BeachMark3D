"""A newer STEP file of an assembly that was already imported: what the person did is kept.

Parts are matched by their name and path, and copies of one part by where they are, since
their numbers follow the order of the file. A part whose name is gone is only ever offered a
match by its shape. A decided joint is kept while its two parts are there and their holes
still line up; it moves with them, and what no longer fits is asked again with the reason.
The setup follows the new names. Sizes in it that were read from the old drawing are read
again from the new one, and those that were typed are kept and pointed out.
"""

from __future__ import annotations

import copy
import math
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import measure
from .. import names as words_of
from ..api import InputError
from ..model import GROUND, Mechanism, Proposal
from . import design, find, meshfile

_ADDED = "You added this joint"
SAME_PLACE = 0.1  # mm
SAME_AXIS = math.cos(math.radians(0.5))
SAME_SHAPE = 0.005  # of the volume; cylinders must agree within 0.05 mm too
CHANGED_VOLUME = 0.01  # a typed mass was for another shape beyond this
_ORDER = {"look": 0, "moved": 1, "kept": 2}


@dataclass
class _Shape:
    volume: float  # mm3
    cylinders: list  # (radius, length, hole), mm, sorted
    centre: np.ndarray  # in the assembly, mm
    rot: np.ndarray

    def like(self, other: _Shape) -> bool:
        if abs(self.volume - other.volume) > SAME_SHAPE * max(self.volume, other.volume):
            return False
        if len(self.cylinders) != len(other.cylinders):
            return False
        return all(
            a[2] == b[2] and abs(a[0] - b[0]) <= 0.05 and abs(a[1] - b[1]) <= 0.05
            for a, b in zip(self.cylinders, other.cylinders, strict=True)
        )


def _shapes(mech: Mechanism, folder: Path) -> dict[str, _Shape]:
    out, read = {}, {}
    for name, body in mech.bodies.items():
        if body.drawing and body.drawing not in read:
            read[body.drawing] = design._drawing(Path(folder).resolve(), body.drawing)
        found = read.get(body.drawing)
        origin, rot = body.placement.origin * 1000, body.placement.rot
        if found is None:
            out[name] = _Shape(0.0, [], origin, rot)
            continue
        cylinders = sorted(
            (c.radius * 1000, (c.end - c.start) * 1000, bool(c.hole)) for c in found.cylinders
        )
        out[name] = _Shape(found.volume, cylinders, origin + rot @ found.com, rot)
    return out


def family(name: str) -> str:
    """A name without the numbers of copies, which follow the order of the file."""
    return re.sub(r"\[\d+\]", "", name)


def _read_shapes(uses, parts: dict) -> dict[str, _Shape]:
    out = {}
    for use in uses:
        part = parts[use.part]
        volume, com, _ = meshfile.mass_properties(part.points, part.triangles)
        cylinders = sorted((c.radius, c.end - c.start, bool(c.hole)) for c in part.cylinders)
        rot = np.asarray(use.frame.rot, float)
        centre = np.asarray(use.frame.origin, float) * 1000 + rot @ com
        out[use.name] = _Shape(volume, cylinders, centre, rot)
    return out


def _keep_names(old: Mechanism, shapes_old: dict, uses: list, parts: dict, said: dict) -> None:
    """Give each part of the newer file the name it had before. A file numbers copies in the
    order it lists them, which says nothing about which copy is which; where they are does."""
    shapes = _read_shapes([u for u in uses if u.part in parts and len(parts[u.part].triangles)],
                          parts)  # fmt: skip
    # A match that a person made across names is left as they made it.
    across = {a: b for a, b in said.items() if family(a) != family(b)}
    to, _ = match(shapes_old, shapes, across)
    names = {b: a for a, b in to.items() if family(a) == family(b)}
    taken = set(names.values()) | set(old.bodies) | set(old.imported.get("left_at", {}))
    final = {}
    for use in uses:
        now = names.get(use.name)
        if now is None:
            now = use.name
            # A part that was left out before goes by its old name again.
            if now in taken and now not in old.imported.get("left_at", {}):
                stem, n = re.sub(r"\[\d+\]$", "", now), 0
                while (now := f"{stem}[{n}]") in taken or (n == 0 and stem in taken):
                    n += 1
        taken.add(now)
        final[use.name] = now
    for use in uses:
        use.name = final[use.name]


def match(old: dict, new: dict, said: dict) -> tuple[dict, list]:
    """({old name: new name}, [(old, new) offered by shape only]). `said` holds the matches
    that a person has confirmed."""
    found = {a: b for a, b in said.items() if a in old and b in new}

    def pairs(wanted):
        ranked = sorted(
            (
                (not o.like(n), float(np.linalg.norm(o.centre - n.centre)),
                 float(np.abs(o.rot - n.rot).max()), a, b)
                for a, o in old.items() if a not in found
                for b, n in new.items() if b not in found.values() and wanted(a, o, b, n)
            ),
        )  # fmt: skip
        left, taken = set(), set()
        for *_, a, b in ranked:
            if a not in left and b not in taken:
                left.add(a)
                taken.add(b)
                yield a, b

    found.update(list(pairs(lambda a, o, b, n: family(a) == family(b))))
    offered = list(pairs(lambda a, o, b, n: o.like(n) and o.volume > 0))
    return found, offered


# Joints


def _moved(p, at, axis) -> bool:
    """Whether the line of a joint is somewhere else than before."""
    if p is None or at is None:
        return False
    old_at, old_axis = p
    if abs(old_axis @ axis) < SAME_AXIS:
        return True
    off = at - old_at
    return float(np.linalg.norm(off - (off @ old_axis) * old_axis)) > SAME_PLACE


def _relative(shapes: dict, a: str, b: str):
    p, q = shapes[a], shapes[b]
    return p.rot.T @ (q.centre - p.centre), p.rot.T @ q.rot


def _as_before(old: dict, new: dict, pair, mapped) -> bool:
    """Whether two parts are as they were, to themselves and to each other."""
    a, b = (_relative(old, *pair), _relative(new, *mapped))
    same = np.linalg.norm(a[0] - b[0]) <= SAME_PLACE and np.abs(a[1] - b[1]).max() < 0.01
    return bool(same) and all(old[x].like(new[y]) for x, y in zip(pair, mapped, strict=True))


def _coaxial(a, b, line) -> str:
    """Why a pin and a hole that are still on one axis are no longer a joint."""
    at, axis = line
    for p, q in ((a, b), (b, a)):
        for hole in (r for r in p.rounds if r.hole):
            for pin in (r for r in q.rounds if not r.hole):
                off = [x.at - at for x in (hole, pin)]
                near = all(np.linalg.norm(o - (o @ axis) * axis) <= 1.0 for o in off)
                if near and abs(hole.axis @ axis) >= SAME_AXIS:
                    return (f"The hole of {p.name} is now {hole.d:.2f} mm for the {pin.d:.2f} mm "
                            f"pin of {q.name}, which no longer fits.")  # fmt: skip
    return f"There is no longer a pin in a hole between {a.name} and {b.name} where this joint was."


def _fits(was: Proposal, pair, placed: dict, old: dict, new: dict, names) -> tuple:
    """(whether it still lines up, at (m), axis, why not)"""
    a, b = placed.get(names[0]), placed.get(names[1])
    carried = None  # where the old line would be, had it moved with one of its parts
    if was.at is not None and was.axis is not None:
        carried = []
        for x, y in zip(pair, names, strict=True):
            turn = new[y].rot @ old[x].rot.T
            at = new[y].centre + turn @ (was.at * 1000 - old[x].centre)
            carried.append((at, turn @ was.axis))
    if a is None or b is None:
        return False, None, None, f"One of {names[0]} and {names[1]} has no solid any more."
    pins = find._pins(a, b)
    if carried:
        along = [c for c in pins if abs(c["axis"] @ carried[0][1]) >= SAME_AXIS
                 or abs(c["axis"] @ carried[1][1]) >= SAME_AXIS]  # fmt: skip
        if was.kind == "fixed":
            along = along or pins
        if along:

            def gap(c):
                return min(np.linalg.norm(np.cross(c["at"] - at, axis)) for at, axis in carried)

            best = min(along, key=gap)
            axis = best["axis"] if best["axis"] @ carried[0][1] > 0 else -best["axis"]
            return True, best["at"] * 1e-3, axis, ""
    if _as_before(old, new, pair, names) or (
        was.kind == "fixed" and find._faces(a, b) and not pins and _resting(old, new, pair, names)
    ):
        at, axis = carried[0] if carried else (None, None)
        return True, None if at is None else at * 1e-3, axis, ""
    line = carried[0] if carried else (b.low, np.array([0.0, 0.0, 1.0]))
    return False, None, None, _coaxial(a, b, line)


def _resting(old: dict, new: dict, pair, names) -> bool:
    """Whether two parts keep the way they are turned to each other, if not their place."""
    a, b = _relative(old, *pair), _relative(new, *names)
    return bool(np.abs(a[1] - b[1]).max() < 0.01)


def _drop_answered(new: Mechanism) -> None:
    """A question about what holds a part is no question once a kept joint holds it."""
    held = set(new.bodies) - set(design.loose(new))
    asked = ("Nothing in the file holds", "only touch")
    new.proposals = [
        p for p in new.proposals
        if not (p.state == "open" and not p.kind and held >= set(p.parts)
                and any(words in p.why for words in asked))
    ]  # fmt: skip


def _carry_joints(old, new, shapes_old, shapes_new, placed, to, offered, changes) -> None:
    fresh = list(new.proposals)
    taken: set[int] = set()
    ids = {p.id for p in fresh}
    guess = dict(offered)
    for was in old.proposals:
        decided = was.state != "open"
        mapped = [to.get(n) for n in was.parts]
        sure = all(mapped)
        if not sure:
            mapped = [to.get(n) or guess.get(n) for n in was.parts]
        if not all(mapped) or len(set(mapped)) < 2:
            if decided and was.state != "rejected":
                gone = " and ".join(n for n in was.parts if n not in to)
                changes.append(_entry("look", "joint", design.said(was),
                                      f"The joint is gone with {gone}."))  # fmt: skip
            continue
        same = [i for i, p in enumerate(fresh)
                if i not in taken and set(p.parts) == set(mapped)]  # fmt: skip
        if not decided:
            continue
        fits, at, axis, why = _fits(was, was.parts, placed, shapes_old, shapes_new, mapped)
        if was.state == "rejected" and not fits:
            continue
        kept = copy.deepcopy(was)
        kept.parts = mapped
        kept.holder = (to.get(was.holder) or guess.get(was.holder, "")) if was.holder else ""
        kept.holders = [to[n] for n in was.holders if n in to]
        expected = None
        if was.at is not None and was.axis is not None:
            expected = (was.at * 1000, was.axis)
        found = fresh[same[0]] if same else None
        moved = False
        # Why it is a joint is read from the shapes as they are now.
        if not was.why.startswith(_ADDED):
            kept.why = (
                found.why if found else "Kept from the file before, where the shapes gave it."
            )
            if found:
                kept.trust, kept.holders = found.trust, list(found.holders)
        if fits:
            if at is not None:
                kept.at, kept.axis = at, axis
                moved = _moved(expected, at * 1000, axis)
            suggests = found.kind if found else ""
            if was.state == "accepted" and suggests and suggests != was.kind:
                fits = False
                why = f"The shapes now suggest a {suggests} joint here, not {was.kind}."
                kept.kind = suggests
        if fits and not sure:
            fits = False
            old_names = " and ".join(n for n in was.parts if n not in to)
            new_names = " and ".join(guess[n] for n in was.parts if n not in to)
            why = (f"You {was.state} this for {old_names}, which is gone; {new_names} has the "
                   "same shape, so accept it only if it is the same part.")  # fmt: skip
        if not fits:
            kept.state, kept.why = "open", why
            kept.trust = "check"
            if found is not None and found.at is not None:
                kept.at, kept.axis = found.at, found.axis
        entry = _entry(
            "look" if not fits else "moved" if moved else "kept",
            "joint",
            design.said(kept),
            why if not fits else
            f"The joint moved with its holes to {_at(kept.at)}." if moved else
            f"Still {'not a joint' if was.state == 'rejected' else was.state}.",
        )  # fmt: skip
        if same:
            kept.id = found.id
            fresh[same[0]] = kept
            taken.update(same)
            for i in same[1:]:
                fresh[i] = None
        else:
            n, key = 1, kept.id
            while key in ids:
                n += 1
                key = f"{kept.id}-{n}"
            kept.id = key
            ids.add(key)
            taken.add(len(fresh))
            fresh.append(kept)
        entry["proposal"], entry["parts"] = kept.id, list(kept.parts)
        changes.append(entry)
        _holder_disagrees(kept, new.proposals, changes)
    new.proposals = [p for p in fresh if p is not None]


def _holder_disagrees(kept: Proposal, found: list, changes: list) -> None:
    if kept.kind != "fixed" or not kept.holder or kept.state == "open":
        return
    held = next(n for n in kept.parts if n != kept.holder)
    for other in found:
        theirs = other.kind == "fixed" and other.holder and other.holder != kept.holder
        if theirs and held in other.parts and held != other.holder and other.trust == "likely":
            changes.append(_entry(
                "look", "joint", design.said(kept),
                f"You have {kept.holder} holding {held}; the new shapes suggest {other.holder}.",
            ))  # fmt: skip
            return


def _at(point) -> str:
    return "x {:.1f}, y {:.1f}, z {:.1f} mm".format(*(np.asarray(point) * 1000))


def _entry(status: str, what: str, name: str, words: str, parts=()) -> dict:
    """One line of what became of the person's work. `name` and `words` are to be read;
    `parts` holds the names of the parts of the new design that it is about."""
    return {"status": status, "what": what, "name": name, "words": words, "parts": list(parts)}


# The setup


def _suggest(mech: Mechanism, folder: Path) -> dict:
    """What the drawing gives for each joint and part of a settled design."""
    mech = copy.deepcopy(mech)
    mech.joints = dict(mech.joints)
    design.attach(mech, folder, True)
    try:
        return measure.suggest(mech).loadcase
    except Exception:  # a guess that fails leaves what the person had
        return {}


def _rename_setup(
    case: dict, parts: dict, joints: dict, bodies, names, aside: set, changes: list
) -> dict:
    """The setup with the new names of its parts and joints. `bodies` and `names` are the
    parts and the possible joint names of the new design. What belongs to a part in `aside`,
    which has a match still to be confirmed, is left out without a word here: the entry for
    the part says it."""
    case = copy.deepcopy(case)
    case.pop("measured", None)  # weighed from the old shapes
    case.pop("size", None)

    def joint_of(name):
        new = joints.get(name, name)
        return new if new in names else None

    def part_of(name):
        new = parts.get(name, name)
        return new if new in bodies else None

    def lost(what, name, part=""):
        if aside.intersection([part, name]) or any(
            name.startswith(f"{a} on ") or name.endswith(f" on {a}") for a in aside
        ):
            return
        words = f"{what} {name} has nowhere to go, since it is no longer in the assembly."
        changes.append(_entry("look", "setup", name, words))

    for table, rename, what in (
        ("joint", joint_of, "What was set for"),
        ("part", part_of, "What was set for"),
    ):
        out = {}
        for name, value in case.get(table, {}).items():
            new = rename(name)
            if new is None:
                lost(what, name)
                continue
            if table == "part":
                value = {k: joint_of(v) or v if k in ("from", "to") else v
                         for k, v in value.items()}  # fmt: skip
            out[new] = value
        if table in case:
            case[table] = out
    for table in ("drive", "output"):
        given = case.get(table)
        if isinstance(given, dict) and "joint" in given:
            new = joint_of(given["joint"])
            if new is None:
                lost(f"The {table} of", given.pop("joint"))
            else:
                given["joint"] = new
    loads = []
    for load in case.get("load", []):
        load = dict(load)
        if "body" in load:
            new = part_of(load["body"])
            if new is None:
                lost(f"The load {load.get('name', '')} on", load["body"])
                continue
            load["body"] = new
        if "pull_of" in load:
            load["pull_of"] = joint_of(load["pull_of"]) or load["pull_of"]
        loads.append(load)
    if "load" in case:
        case["load"] = loads
    for gear in [*case.get("gear", {}).values(), *case.get("belt", {}).values()]:
        for key in ("joint_a", "joint_b"):
            if key in gear:
                gear[key] = joint_of(gear[key]) or gear[key]
        for key in ("part_a", "part_b"):
            if key in gear:
                gear[key] = part_of(gear[key]) or gear[key]
    for table, what in (("spring", "The spring"), ("clutch", "The clutch")):
        kept = {}
        for name, value in case.get(table, {}).items():
            gone = []
            for key in ("a", "b", "joint"):
                old = value.get(key)
                if old is None or old == GROUND:
                    continue
                new = joint_of(old) if key == "joint" else part_of(old)
                if new is None:
                    gone.append(old)
                else:
                    value[key] = new
            if gone:
                lost(f"{what} {name} on", gone[0])
            else:
                kept[name] = value
        if table in case:
            case[table] = kept
    return case


def _read_again(case: dict, before: dict, after: dict, parts, joints, changes: list) -> None:
    """Sizes that came from the old drawing are taken from the new one; typed ones stay."""
    for table, rename in (("joint", joints), ("part", parts)):
        for old_name, was in before.get(table, {}).items():
            name = rename.get(old_name, old_name)
            mine = case.get(table, {}).get(name)
            now = after.get(table, {}).get(name, {})
            if mine is None:
                continue
            for key, value in was.items():
                if key in ("from", "to", "type", "material", "pin", "bush", "runner", "rail"):
                    continue
                new = now.get(key)
                if key not in mine or new == value:
                    continue
                label = f"{key.replace('_', ' ')} of {name}"
                if mine[key] != value:
                    then = f"the drawing now gives {new}" if new else "the drawing has changed"
                    words = f"You typed {mine[key]} for the {label}; {then}."
                    changes.append(_entry("look", "setup", name, words))
                elif new is None:
                    words = f"The {label} ({value}) was read from the old drawing; check it."
                    changes.append(_entry("look", "setup", name, words))
                else:
                    mine[key] = new
                    words = f"The {label} is now {new} in the drawing (it was {value})."
                    changes.append(_entry("moved", "setup", name, words))


def _parts(case, old, new, shapes_old, shapes_new, to, offered, changes) -> None:
    for a, b in to.items():
        was, now = shapes_old[a], shapes_new[b]
        table = case.get("part", {}).get(b, {})
        resized = abs(now.volume - was.volume) > CHANGED_VOLUME * max(was.volume, 1e-9)
        if "mass" in table and table["mass"] != "shape" and resized:
            words = (f"The mass {table['mass']} was typed for the older shape of {b}: its "
                     f"volume went from {was.volume:.0f} to {now.volume:.0f} mm3.")  # fmt: skip
            changes.append(_entry("look", "part", b, words, [b]))
        sizes = [k for k in ("width", "thickness", "eye_width", "edge", "d", "com", "inertia")
                 if k in table]  # fmt: skip
        if sizes and resized:
            words = f"{', '.join(sizes)} of {b} were set on the older shape; check them."
            changes.append(_entry("look", "part", b, words, [b]))
        points = [x for x in case.get("load", []) if x.get("body") == b and "at" in x]
        if points and not now.like(was):
            words = f"The point where a load acts on {b} was set on the older shape; check it."
            changes.append(_entry("look", "part", b, words, [b]))
        moved = float(np.linalg.norm(now.centre - was.centre))
        turned = np.abs(now.rot - was.rot).max() > 0.01
        renamed = f"{a} is now {b}. " if a != b else ""
        if not now.like(was):
            words = f"{renamed}The shape of {b} changed."
        elif moved > SAME_PLACE or turned:
            words = f"{renamed}{b} is {moved:.1f} mm from where it was."
        else:
            material = table.get("material")
            words = f"{renamed}{b} is unchanged" + (f", {material}." if material else ".")
            changes.append(_entry("kept", "part", b, words, [b]))
            continue
        changes.append(_entry("moved", "part", b, words, [b]))
    by = dict(offered)
    for a in old.bodies:
        if a in to:
            continue
        if a in by:
            words = (f"{a} is gone, and {by[a]} is new and has the same shape. Say they are the "
                     "same part to move its material and loads across.")  # fmt: skip
        else:
            words = f"{a} is no longer in the assembly."
        changes.append(_entry("look", "part", a, words, [by[a]] if a in by else []))
    for b in new.bodies:
        if b not in to.values() and b not in by.values():
            words = f"{b} is new: say what holds it and what it is made of."
            changes.append(_entry("look", "part", b, words, [b]))


def update(
    main: Path,
    name: str,
    text: str,
    case: dict,
    leave_out=None,
    matches=None,
    tell=None,
    mates=None,
) -> tuple[Mechanism, dict[str, str], dict]:
    """(new design, its files, {loadcase, changes, matches, parts}) from the design file at
    `main` and a newer STEP file of the same assembly."""
    from ..api import read_design

    main = Path(main)
    old = read_design(main)
    if not old.imported:
        raise InputError(f"{main.name} was not imported from a STEP file")
    if old.missing:
        raise InputError(f"{', '.join(old.missing)} of the old design was not given")
    given = old.imported.get("left_out", []) if leave_out is None else leave_out
    keep: dict = {}
    shapes_old = _shapes(old, main.parent)

    def numbered(uses, parts):
        _keep_names(old, shapes_old, uses, parts, matches or {})

    new, files, listed = design.read_step(name, text, [], tell, keep, numbered, mates)
    # Parts that were left out before: by the reader's name, or by name and place.
    left = old.imported.get("left_at", {})
    gone = {n for n in given if n not in left and n in {u.part for u in keep["uses"]}}
    gone = {
        u.name for u in keep["uses"] if u.part in gone or u.name in given and u.name not in left
    }
    for old_name, place in left.items():
        near = sorted(
            (np.linalg.norm(new.bodies[n].placement.origin - place), n)
            for n in new.bodies
            if family(n) == family(old_name) and n not in gone
        )
        if old_name in given and near:
            gone.add(near[0][1])
    if gone:
        design.leave_out(new, sorted(gone))
    new.name = old.name
    placed = {
        u.name: find._placed(u, keep["parts"][u.part])
        for u in keep["uses"]
        if u.name in new.bodies and len(keep["parts"][u.part].triangles)
    }
    shapes_new = _read_shapes([u for u in keep["uses"] if u.name in new.bodies], keep["parts"])
    to, offered = match(shapes_old, shapes_new, matches or {})

    changes: list[dict] = []
    _carry_joints(old, new, shapes_old, shapes_new, placed, to, offered, changes)
    ground = old.imported.get("ground", "")
    stands = to.get(ground, "") if ground else ""
    if ground and not stands:
        changes.append(_entry("look", "ground", ground, f"{ground} stood still and is gone: "
                              "say what stands still now."))  # fmt: skip
    elif ground:
        changes.append(_entry("kept", "ground", stands, f"{stands} still stands still."))
    design.settle(new, stands, {})
    _drop_answered(new)
    design.settle(new, stands, {})

    before_names, after_names = design._names(old), design._names(new)
    joints = {}
    for was in old.proposals:
        mapped = {to.get(n) for n in was.parts}
        now = next((p for p in new.proposals if set(p.parts) == mapped), None)
        if now is not None:
            joints[before_names[was.id]] = after_names[now.id]
    for a, b in to.items():
        joints[f"{a} stands still"] = f"{b} stands still"
    possible = set(after_names.values()) | set(new.joints)
    aside = {a for a, _ in offered}
    renamed = _rename_setup(case, to, joints, new.bodies, possible, aside, changes)

    files.pop(next(iter(files)))  # the design file, which is written under its old name
    before = _suggest(old, main.parent)
    with tempfile.TemporaryDirectory(prefix="beachmark-") as temp:
        for path, content in files.items():
            (Path(temp) / path).parent.mkdir(parents=True, exist_ok=True)
            (Path(temp) / path).write_text(content, encoding="utf-8")
        after = _suggest(new, Path(temp))
    _read_again(renamed, before, after, to, joints, changes)
    _parts(renamed, old, new, shapes_old, shapes_new, to, offered, changes)
    stays = [words for key, words in (("drive", "the drive"), ("load", "the loads"),
             ("duty", "the running time"), ("gravity", "which way is down"))
             if renamed.get(key)]  # fmt: skip
    if stays:
        words = f"Kept from your setup: {', '.join(stays)}."
        changes.append(_entry("kept", "setup", "setup", words))
    changes.sort(key=lambda c: _ORDER[c["status"]])
    for c in changes:  # copies are read as "lever 1", as everywhere
        c["name"], c["words"] = words_of.plain(c["name"]), words_of.plain(c["words"])
    new.imported["ground"] = stands
    files = {main.name: design.to_text(new), **files}
    return (
        new,
        files,
        {
            "loadcase": renamed,
            "changes": changes,
            "matches": [{"old": a, "new": b} for a, b in offered],
            "parts": listed,
        },
    )
