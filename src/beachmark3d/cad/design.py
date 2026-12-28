"""An imported assembly as a design: a mechanism, its mesh files and the joints a person has
said yes to.

On disk it is a folder: `<name>.json` in the neutral form, and `parts/<part>.mesh`, one for
each distinct part. Nothing that was only proposed is a joint of the mechanism.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import numpy as np

from .. import jsonio
from ..api import InputError
from ..model import GROUND, Body, Frame, Gap, Joint, Mechanism, Proposal
from . import find, meshfile

STEP = (".step", ".stp")
NATIVE = (".sldasm", ".sldprt")
SAVE_AS = (
    "SolidWorks files cannot be read here. In SolidWorks: File, Save As, STEP AP214. "
    "Then open that file."
)
RESIZE = (
    "The sizes of an imported part are changed in SolidWorks. Change them there, save the "
    "STEP file again and open it."
)
KINDS = ("fixed", "revolute", "prismatic", "cylindrical", "ball")
_STATES = ("open", "accepted", "changed", "rejected")
_WORDS = {"fixed": "fixed", "revolute": "turning", "prismatic": "sliding"}
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|conin\$|conout\$|(com|lpt)[0-9¹²³])$")


def _reader():
    """The two halves of the STEP reader."""
    from .solids import solids
    from .step import outline

    return outline, solids


def _outline(name: str, text: str, tell=lambda share, words: None):
    lower = name.lower()
    if lower.endswith(NATIVE):
        raise InputError(SAVE_AS)
    if not lower.endswith(STEP):
        raise InputError(f"{name} is not a STEP file. A STEP file ends in .step or .stp")
    return _reader()[0](text, lambda: tell(0.0, "Reading the file"))


def list_step(name: str, text: str) -> dict:
    """The parts of a STEP assembly, before any shape is made."""
    tree = _outline(name, text)
    counts: dict[str, int] = {}
    for use in tree.uses:
        counts[use.part] = counts.get(use.part, 0) + 1
    return {
        "name": tree.name,
        "writer": tree.writer,
        "parts": [
            {"name": n, "count": c, "faces": tree.faces.get(n, 0)} for n, c in counts.items()
        ],
        "notes": list(tree.notes),
    }


def _file_name(name: str, taken: set) -> str:
    """A part's name as a file name that every system takes."""
    safe = re.sub(r"[^\w\-()\[\] ]+", "_", name).strip(" .")[:60].rstrip(" .") or "part"
    if _RESERVED.match(safe):
        safe = f"part {safe}"
    out, n = safe, 1
    while out.lower() in taken:
        n += 1
        out = f"{safe} {n}"
    taken.add(out.lower())
    return out


def _counted(name: str) -> str:
    """The reader counts copies from 1; a design counts them from 0, as every assembly here
    does, and shows `rod[0]` as "rod 1"."""
    return re.sub(r"\[([1-9]\d*)\]", lambda m: f"[{int(m[1]) - 1}]", name)


def read_step(
    name: str,
    text: str,
    leave_out=(),
    tell: Callable[[float, str], None] | None = None,
    keep: dict | None = None,
    rename: Callable[[list, dict], None] | None = None,
    mates: tuple[str, str] | None = None,
) -> tuple[Mechanism, dict[str, str], list[dict]]:
    """(the design with every joint still open, its files, its parts) from a STEP file.

    `keep` is filled with the uses of the parts and the shapes that were read, by name.
    `rename` may give the uses other names before anything is made of them. `mates` is the
    (name, text) of the file that the SolidWorks macro wrote (see mates.py)."""
    tell = tell or (lambda share, words: None)
    tell(0.0, "Reading the file")
    tree = _outline(name, text, tell)
    leave_out = set(leave_out)
    uses = [u for u in tree.uses if u.part not in leave_out]
    if not uses:
        raise InputError("there is no part left to read")
    parts = _reader()[1](tree, leave_out=leave_out, tell=lambda s, w: tell(0.05 + 0.75 * s, w))
    if keep is not None:
        keep["parts"] = parts
    stem = PurePosixPath(name.replace("\\", "/")).name.rsplit(".", 1)[0]
    stem = _file_name(stem, set())
    mech = Mechanism(stem, source=f"imported from {name}")
    files, drawings, taken = {}, {}, set()
    for key, part in parts.items():
        if not len(part.triangles):
            continue
        path = f"parts/{_file_name(key, taken)}.mesh"
        files[path] = meshfile.write(part)
        drawings[key] = path
    uses = [SimpleNamespace(name=_counted(u.name), part=u.part, frame=u.frame) for u in uses]
    for use in uses:
        if use.name == GROUND:  # the name of what nothing moves
            use.name = f"{GROUND} part"
    uses = [u for u in uses if u.name not in leave_out]
    if rename:
        rename(uses, parts)
    if keep is not None:
        keep["uses"] = uses
    for use in uses:
        part = use.name
        frame = Frame(np.asarray(use.frame.origin, float), np.asarray(use.frame.rot, float))
        mech.bodies[part] = Body(
            part, placement=frame, drawing=drawings.get(use.part, ""), source=mech.source
        )
        if use.part not in drawings:
            why = "no solid was found for it"
            mech.gaps.append(Gap(part, why, "it is not drawn, weighed or joined"))
    tell(0.82, "Looking for joints")
    found, remarks, ground = find.find([u for u in uses if u.part in drawings], parts)
    mech.proposals = found
    listed = []
    for key in dict.fromkeys(u.part for u in uses):
        part = parts.get(key)
        listed.append(
            {
                "name": key,
                "count": sum(u.part == key for u in uses),
                "faces": tree.faces.get(key, 0),
                "gaps": [{"what": w, "effect": e} for w, e in part.gaps] if part else [],
            }
        )
    mech.imported = {
        "file": name,
        "writer": tree.writer,
        "sha1": hashlib.sha1(text.encode("utf-8", "replace"), usedforsecurity=False).hexdigest(),
        "left_out": sorted(leave_out),
        "remarks": [*tree.notes, *remarks],
        "likely_ground": ground,
        "ground": "",
    }
    if mates:
        from . import mates as from_solidworks

        data = from_solidworks.read(mates[1])
        from_solidworks.apply(mech, data, uses, parts, mates[0])
    files = {f"{stem}.json": to_text(mech), **files}
    tell(1.0, "Done")
    return mech, files, listed


def to_text(mech: Mechanism) -> str:
    return json.dumps(jsonio.dump(mech), indent=1, ensure_ascii=False) + "\n"


def attach(mech: Mechanism, folder: Path, shapes: bool) -> None:
    """Give each body with a mesh file what it looks like."""
    read: dict[str, meshfile.Drawing | None] = {}
    root = Path(folder).resolve()
    for name, body in mech.bodies.items():
        if not body.drawing:
            continue
        if body.drawing not in read:
            read[body.drawing] = _drawing(root, body.drawing)
        found = read[body.drawing]
        if found is None:
            mech.missing.setdefault(body.drawing, []).append(name)
            mech.gaps.append(Gap(name, f"{body.drawing} was not given", "it is not drawn"))
        elif shapes:
            body.shape, body.color = found.node, found.color
            body.mesh = (found.points, found.triangles)
            body.cylinders, body.shape_gaps = list(found.cylinders), list(found.gaps)


def _drawing(root: Path, named: str):
    path = (root / named).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return None
    try:
        return meshfile.read(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as error:
        raise InputError(f"{named} cannot be read: {error}") from error


def weigh(mech: Mechanism, folder: Path) -> dict:
    """What each wholly drawn imported part measures, as [measured] has it."""
    out, read = {}, {}
    for name, body in mech.bodies.items():
        if not body.drawing:
            continue
        if body.drawing not in read:
            read[body.drawing] = _drawing(Path(folder).resolve(), body.drawing)
        found = read[body.drawing]
        if found and found.closed and not found.gaps and found.volume > 0:
            out[name] = {
                "volume_mm3": found.volume,
                "com": found.com.tolist(),
                "inertia_mm5": found.inertia.ravel().tolist(),
            }
    return out


# Joints


def loose(mech: Mechanism) -> list[str]:
    """The parts that no joint connects to the ground."""
    reached, grew = {GROUND}, True
    while grew:
        grew = False
        for j in mech.joints.values():
            if (j.parent in reached) != (j.child in reached):
                reached |= {j.parent, j.child}
                grew = True
    return [n for n in mech.bodies if n not in reached]


def unconfirmed(mech: Mechanism) -> list[Proposal]:
    return [p for p in mech.proposals if p.state == "open"]


def said(found: Proposal) -> str:
    """A proposed joint in a few words."""
    a, b = found.parts
    return f"{b} on {a}" + (f" ({_WORDS.get(found.kind, found.kind)})" if found.kind else "")


def _point(key: str, given) -> np.ndarray:
    try:
        out = np.array(given, float).reshape(3)
    except (TypeError, ValueError):
        raise InputError(f"{key}: at and axis must be three numbers each") from None
    if not np.isfinite(out).all():
        raise InputError(f"{key}: at and axis must be three numbers each")
    return out


def _answer(mech: Mechanism, key: str, answer: dict) -> None:
    by_id = {p.id: p for p in mech.proposals}
    found = by_id.get(key)
    if not isinstance(answer, dict) or answer.get("state") not in _STATES:
        raise InputError(f"{key}: the answer must give a state: {', '.join(_STATES)}")
    parts = answer.get("parts")
    if parts is not None:
        known = isinstance(parts, list) and len(parts) == 2
        if not known or not all(isinstance(n, str) and n in mech.bodies for n in parts):
            raise InputError(f"{key}: a joint is between two parts of the design")
        if parts[0] == parts[1]:
            raise InputError(f"{key}: a joint is between two different parts")
    added = found is None
    if added:
        if parts is None:
            raise InputError(f"there is no proposed joint {key!r}")
        found = Proposal(key, list(parts), "", "ask", "You added this joint.", like=key)
        mech.proposals.append(found)
    state, kind, holder = answer["state"], answer.get("kind"), answer.get("holder")
    changed = added
    if kind and kind != found.kind:
        if kind not in KINDS:
            raise InputError(f"{key}: the kind must be one of {', '.join(KINDS)}")
        found.kind, found.limit, changed = kind, None, True
    if parts is not None:
        changed |= set(parts) != set(found.parts)
        found.parts = list(parts)
        if holder:
            if holder not in parts:
                raise InputError(f"{key}: {holder} is not one of the two parts")
            changed |= bool(found.holder) and holder != found.holder
            found.holder = holder
    elif holder and holder != found.holder:
        if holder not in found.holders:
            raise InputError(f"{key}: {holder} cannot hold that part")
        _rehold(mech, found, holder)
        changed = True
    for name in ("at", "axis"):
        if answer.get(name) is None:
            continue
        given, was = _point(key, answer[name]), getattr(found, name)
        if name == "axis" and np.linalg.norm(given) < 1e-6:
            raise InputError(f"{key}: the axis has no direction")
        changed |= was is None or not np.allclose(given, was, atol=1e-5)
        setattr(found, name, given)
        if changed:
            found.limit = None
    if state in ("accepted", "changed") and not found.kind:
        raise InputError(f"choose what kind of joint {said(found)} is before accepting it")
    if state == "accepted" and (changed or found.state == "changed"):
        state = "changed"
    found.state = state


def _rehold(mech: Mechanism, found: Proposal, holder: str) -> None:
    """Give a loose pin to another part, and let what turned on that part turn on the first."""
    pin, old = found.parts[0] if found.parts[1] == found.holder else found.parts[1], found.holder
    for other in mech.proposals:
        if other is not found and set(other.parts) == {pin, holder}:
            other.parts = [old if n == holder else n for n in other.parts]
    found.parts = [holder, pin]
    found.holder = holder


def _axes(z) -> np.ndarray:
    z = np.asarray(z, float)
    z = z / np.linalg.norm(z)
    x = np.cross(np.eye(3)[np.argmin(np.abs(z))], z)
    x = x / np.linalg.norm(x)
    return np.column_stack([x, np.cross(z, x), z])


def _names(mech: Mechanism) -> dict[str, str]:
    """A joint name for each proposal, the same whatever has been accepted."""
    out, taken = {}, set()
    for found in mech.proposals:
        a, b = found.parts
        name, n = f"{b} on {a}", 1
        while name in taken:
            n += 1
            name = f"{b} on {a} {n}"
        taken.add(name)
        out[found.id] = name
    return out


def leave_out(mech: Mechanism, names: list[str]) -> None:
    """Take parts out of an imported design, with what was proposed about them."""
    for name in names:
        if name not in mech.bodies:
            raise InputError(f"there is no part called {name!r}")
    gone = set(names)
    # Where each was, so that it is left out again when a newer file numbers it differently.
    places = mech.imported.setdefault("left_at", {})
    for name in gone:
        places[name] = [round(float(x), 6) for x in mech.bodies[name].placement.origin]
    mech.bodies = {n: b for n, b in mech.bodies.items() if n not in gone}
    if not mech.bodies:
        raise InputError("there would be no part left")
    mech.proposals = [p for p in mech.proposals if not gone.intersection(p.parts)]
    for found in mech.proposals:
        found.holders = [n for n in found.holders if n not in gone]
    mech.joints = {n: j for n, j in mech.joints.items() if not gone & {j.parent, j.child}}
    mech.gaps = [g for g in mech.gaps if g.where not in gone]
    mech.imported["left_out"] = sorted(set(mech.imported.get("left_out", [])) | gone)
    if mech.imported.get("ground") in gone:
        mech.imported["ground"] = ""


def _rank(found: Proposal, reached: list[str]) -> tuple:
    """Rigid joints first, so that a loop is closed by a joint that moves."""
    return found.kind != "fixed", min(reached.index(n) for n in found.parts if n in reached)


def settle(mech: Mechanism, ground: str, answers: dict) -> Mechanism:
    """Take a person's answers, and make the joints from the part that stands still outwards.

    A joint that meets a part already placed closes a loop. A joint between two parts that
    nothing connects to the ground is left out until something does.
    """
    if ground and ground not in mech.bodies:
        raise InputError(f"there is no part called {ground!r}")
    if not isinstance(answers, dict):
        raise InputError("answers must be an object {proposal: {state: ...}}")
    for key, answer in answers.items():
        _answer(mech, key, answer)
    names = _names(mech)
    ours = ("proposal ", "ball bearing ", "stands still")
    mech.joints = {n: j for n, j in mech.joints.items() if not j.source.startswith(ours)}
    mech.imported["ground"] = ground
    if not ground:
        return mech

    def joint(name, kind, parent, child, world, source, closure=False) -> None:
        frames = []
        for body in (parent, child):
            placed = Frame() if body == GROUND else mech.bodies[body].placement
            frames.append(placed.inverse() @ world)
        mech.joints[name] = Joint(name, kind, parent, child, *frames, closure, source=source)

    still = mech.bodies[ground].placement
    joint(f"{ground} stands still", "fixed", GROUND, ground, still, "stands still")
    left = [p for p in mech.proposals if p.state in ("accepted", "changed")]
    reached = [GROUND, ground]
    reached += [n for j in mech.joints.values() for n in (j.parent, j.child) if n not in reached]

    def add(found: Proposal, closure: bool) -> None:
        a, b = found.parts
        parent, child = (a, b) if a in reached else (b, a)
        world = Frame(
            np.asarray(found.at if found.at is not None else mech.bodies[a].placement.origin),
            _axes(found.axis if found.axis is not None else (0, 0, 1)),
        )
        source = f"proposal {found.id}"
        if found.bearing and found.kind == "revolute":
            source = f"ball bearing {found.bearing}, {source}"
        joint(names[found.id], found.kind, parent, child, world, source, closure)
        if found.limit:  # from a mate, measured from the holder to the other part
            low, high = found.limit
            turned = found.parts[0] != parent
            mech.joints[names[found.id]].limit = (-high, -low) if turned else (low, high)

    while True:
        edge = [p for p in left if (p.parts[0] in reached) != (p.parts[1] in reached)]
        if not edge:
            break
        # Rigid joints first, so that a loop is closed by a joint that moves.
        found = min(edge, key=lambda p: _rank(p, reached))
        add(found, False)
        reached += [n for n in found.parts if n not in reached]
        left.remove(found)
    for found in left:
        if found.parts[0] in reached and found.parts[1] in reached:
            add(found, True)
    return mech
