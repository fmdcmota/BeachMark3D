"""One .part file: parameters, named frames, material, mass and gear facts.

No solids are built. A face is known only as the cap of a plain extrusion of a
sketch on a principal plane, where its plane follows from the numbers alone.
"""

from __future__ import annotations

import difflib
import math
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

import numpy as np

from ..model import Frame, Gap, Origin, Value
from ..units import ANGLE, DENSITY, LENGTH, MASS, NONE, Quantity
from .expressions import Leftover, Parser, evaluate, make_frame, si, vector
from .tokens import PartdownError, Refused, follow, load, tokens

FACES = ("top", "bottom", "start", "end")
MOST_PARTS = 500  # in one design
MOST_USES = 2000  # files read one for another, so that a few small files cannot multiply

# Sketch axes u, v and the plane normal, in part coordinates.
_PLANES = {
    "xy": np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float),
    "xz": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float),
    "yz": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], float),
}


@dataclass
class Part:
    params: dict[str, Value] = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    frames: dict[str, Frame] = field(default_factory=dict)
    sets: dict[str, int] = field(default_factory=dict)  # frame set name -> count
    failed: dict[str, str] = field(default_factory=dict)  # frame name -> why
    caps: dict[str, tuple] = field(default_factory=dict)  # feature -> (axes, lower, upper, down)
    teeth: tuple | None = None  # as `Body.teeth`
    taken: dict[str, tuple] = field(default_factory=dict)  # frame key -> (feature, frame name)
    declared: dict[str, tuple] = field(default_factory=dict)  # param -> (label, low, high) in SI
    missing: str = ""  # why the whole part could not be read
    material: str | None = None
    made_by: str | None = None
    mass: Value | None = None
    mass_follows: bool = False  # written from other values, so a changed size changes it
    com: np.ndarray | None = None
    gaps: list[Gap] = field(default_factory=list)


@dataclass
class Budget:
    """How many more files a design may use."""

    left: int = MOST_USES
    # What this reading of a design has worked out, so each file is read once for each set
    # of parameters. Copies are handed out, since what is read is changed later.
    seen: dict = field(default_factory=dict)

    def spend(self, uses: int = 1) -> None:
        self.left -= uses
        if self.left < 0:
            raise Refused(
                f"the design uses files more than {MOST_USES} times, one inside another; "
                "use each part fewer times"
            )


def inside(folder: Path, name: str) -> Path | None:
    """`folder / name` if it stays in `folder`, or else None."""
    # Windows rules on every platform: no drive, share or leading slash. They are refused
    # before the disk is asked, since looking at a share already reaches its server.
    spelled = PureWindowsPath(name)
    if spelled.drive or spelled.root or ".." in spelled.parts:
        return None
    try:
        stays = (folder / name).resolve().is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return None
    return folder / name if stays else None


class Missing(ValueError):
    """A file that the design names and that is not there."""

    def __init__(self, name: str):
        super().__init__(f"the file '{name}' is not beside the design")
        self.file = name


def part_file(folder: Path, name: str) -> Path:
    """The file a `use` or `import` names, which must stay inside `folder`."""
    for spelled in (name, f"{name}.txt"):
        candidate = inside(folder, spelled)
        if candidate is None:
            raise ValueError(f"'{name}' points outside the design folder")
        if candidate.is_file():
            return candidate
    raise Missing(name)


def face_x(normal: np.ndarray, hint: np.ndarray | None = None) -> np.ndarray:
    """The x direction on a face with this outward normal, for drawn faces and joint frames."""
    if abs(normal[2]) > 0.999:
        x = np.array([1.0, 0, 0])
    elif np.max(np.abs(normal)) > 0.999 or hint is None:
        x = np.cross((0, 0, 1), normal)
    else:
        x = hint
    x = x - normal * (x @ normal)
    return x / np.linalg.norm(x)


def face_frame(part: Part, feature: str, face: str, at=None, x=None) -> Frame:
    """The frame on a cap. `at` is in sketch coordinates; z points out of the solid."""
    if feature not in part.caps:
        raise ValueError(f"the face '{feature}.{face}' needs solid geometry")
    axes, lower, upper, down = part.caps[feature]
    u, v, normal = axes
    # On an upright sketch top and bottom are sides, whose place depends on the outline.
    if face in ("top", "bottom") and abs(normal[2]) < 0.999:
        raise ValueError(f"the face '{feature}.{face}' needs solid geometry")
    # start is where the sweep begins, which is the upper cap when it runs downwards.
    high = face == "top" or face == ("start" if down else "end")
    z = normal if high else -normal
    # A mirrored part has mirrored sketch axes: take the directions before mirroring.
    plane = next(p for p in _PLANES.values() if np.array_equal(np.abs(p), np.abs(axes)))
    flip = (axes * plane).sum(axis=0)
    first = face_x(flip * z)
    across, up = flip * first, flip * np.cross(flip * z, first)
    point = np.zeros(3) if at is None else np.asarray(at, float)
    if len(point) == 3:
        point = point - normal * (point @ normal)
    else:
        point = across * point[0] + up * point[1]
    return make_frame(point + normal * (upper if high else lower), z, across if x is None else x)


# What each word names. Parts and frames share their names, since a joint finds either by one.
_NAMED = {"use": "part", "frame": "frame", "joint": "joint", "close": "joint"}


def once(taken: dict, name: str, word: str, file: str, line: int) -> None:
    """Refuse a second thing of one name, which would replace the first."""
    kind = _NAMED[word]
    first, at = taken.setdefault((kind == "joint", name), (kind, line))
    if at == line:
        return
    both = f"two {kind}s are" if first == kind else f"a {first} and a {kind} are both"
    raise Refused(
        f"{file}:{line}: {both} called '{name}' (lines {at} and {line}); give each its own name"
    )


def unknown_param(name: str, declared) -> str:
    close = difflib.get_close_matches(name, list(declared), n=1)
    hint = f" (did you mean '{close[0]}'?)" if close else ""
    return f"no such parameter '{name}'{hint}"


def read_part(
    path: Path,
    overrides: dict,
    depth: int = 0,
    chain: tuple[Path, ...] = (),
    budget: Budget | None = None,
) -> Part:
    budget = budget or Budget()
    chain = follow(chain, path)
    # The depth is in the key because a part may be too deep in one place and not another.
    key = ("part", path.resolve(), depth, repr(sorted(overrides.items())))
    if key in budget.seen:
        part, uses = budget.seen[key]
        budget.spend(uses)  # the limit counts every use, read again or not
        return deepcopy(part)
    before = budget.left
    part = _read_part(path, overrides, depth, chain, budget)
    budget.seen[key] = deepcopy(part), before - budget.left
    return part


def _read_part(
    path: Path, overrides: dict, depth: int, chain: tuple[Path, ...], budget: Budget
) -> Part:
    budget.spend()
    version, kind, _, statements = load(path)
    part = Part()
    if kind != "part":
        part.gaps.append(Gap(path.name, "not a part file", "the body has no data", path.name))
        return part
    sketches: dict[str, tuple] = {}  # name -> (axes, offset) or None
    gears: list[tuple] = []  # (arguments, options, source)
    toothed: set[str] = set()  # the sketches that have a gear in them
    unused = set(overrides)
    used: dict[str, str] = {}  # `use` name -> file
    taken: dict = {}
    for line, text in statements:
        source = f"{path.name}:{line}"
        toks = tokens(text)
        if not toks:
            continue
        word = toks[0][1]
        name = toks[1][1] if len(toks) > 1 else ""
        if word == "frame":
            once(taken, name, word, path.name, line)
        # A solid that is assigned again loses its faces until the new step is read.
        assigns = len(toks) > 2 and toks[1][1] == "="
        old = part.caps.pop(word, None) if assigns else None
        for file in _imports(toks, used):
            # Drawing reads these later; one that uses itself must be refused first.
            _walk(path.parent, file, depth, chain, budget)
        try:
            if word == "param":
                unused.discard(name)
                _param(part, toks, overrides.get(name), source)
            elif word == "let" and toks[3][1] != "formula":
                p = Parser(toks, 3)
                node = p.expr()
                p.done()
                part.env[name] = evaluate(node, part.env)
            elif word == "use":
                p = Parser(toks, 3)
                _, _, args, options = p.expr()
                p.done()
                if depth >= 8:
                    raise ValueError("parts are used inside each other too deeply")
                values = {k: (evaluate(n, part.env), source) for k, n in options.items()}
                used[name] = evaluate(args[0], part.env)
                sub = read_part(
                    part_file(path.parent, used[name]), values, depth + 1, chain, budget
                )
                part.env[name] = sub.env
            elif word == "material":
                part.material = toks[1][1]
                if len(toks) > 2:
                    p = Parser([("name", "m", None), *toks[2:]])
                    _, _, _, options = p.postfix()  # reads "(density: ...)" as a call
                    p.done()
                    if "density" in options:
                        density = evaluate(options["density"], part.env)
                        part.params["density"] = Value(
                            _density(density), "kg/m3", Origin.DESIGN, source
                        )
            elif word == "mass":
                p = Parser(toks, 1)
                node = p.expr()
                p.done()
                mass = evaluate(node, part.env)
                part.mass_follows = not _constant(node)
                si_mass = float(mass.si if mass.dims == MASS else si(mass, NONE) * 1e-3)
                if si_mass > 0:
                    part.mass = Value(si_mass, "g", Origin.DESIGN, source)
                else:
                    part.mass = None
                    part.gaps.append(
                        Gap(
                            f"{path.stem} mass",
                            f"the mass is {si_mass * 1000:g} g, but must be above zero; write "
                            "the real mass, for example 'mass 20 g', or remove the line",
                            "the mass is treated as not given",
                            source,
                        )
                    )
            elif word == "com":
                p = Parser(toks, 1)
                node = p.expr()
                p.done()
                part.com = vector(evaluate(node, part.env))
            elif word == "bought":
                part.made_by = part.made_by or "bought"
            elif word == "made":
                part.made_by = part.made_by or " ".join(text.split()[2:])
            elif word == "frame":
                _frame(part, name, Parser(toks, 3))
            elif word == "sketch":
                before = len(gears)
                _sketch(part, sketches, gears, toks, source)
                if len(gears) > before:
                    toothed.add(name)
            elif said := _not_drawn(toks, assigns):
                why, effect = said
                part.gaps.append(Gap(f"{path.stem} line {line}", why, effect, source))
            elif assigns and toks[2][1] == "extrude":
                _extrude(part, sketches, word, Parser(toks, 2), toothed)
        except Refused:
            raise
        except Exception as error:  # one bad statement must not stop the import
            if word == "frame":
                part.failed[name] = str(error)
            elif word in ("param", "let", "use", "material", "mass", "com"):
                reason, effect = str(error), f"'{word}' was not used"
                if isinstance(error, Leftover):
                    reason = f"cannot read '{' '.join(text.split())}': {error}"
                # Nothing may keep an earlier or half-read value.
                if word in ("param", "let", "use"):
                    part.env.pop(name, None)
                    part.params.pop(name, None)
                    effect += f"; '{name}' and what depends on it is unknown"
                elif word == "material":
                    part.params.pop("density", None)
                    effect = "the rest of the 'material' line was not used"
                elif word == "mass":
                    part.mass, name = None, "mass"
                    effect += "; the mass is unknown"
                else:
                    part.com, name = None, "com"
                part.gaps.append(Gap(f"{path.stem} {name}", reason, effect, source))
            # Other statements only shape the solid; a frame that needs them says so.
        if old is not None and word not in part.caps:
            _forget(part, word, " ".join(text.split()), path.stem, source)
    for name in sorted(unused):
        why = unknown_param(name, part.declared)
        part.gaps.append(Gap(f"{path.stem} {name}", why, "override ignored", path.name))
    if len(gears) == 1:
        _gear(part, *gears[0])
    return part


_OUTLINED = ("extrude", "revolve", "cut")
_OPTIONS = {"height", "depth", "from", "down", "both", "draft", "outside", "wrap"}
_FORMS = {"import", "loft", "along", "axis", "above", "below", "sew", "surface", "skin"}


def _not_drawn(toks: list, assigns: bool) -> tuple[str, str] | None:
    """A step that would change the solid and is written in a way that is not read, with what
    to write instead. Such a step must not pass in silence: the part would be the wrong part."""
    start = 2 if assigns else 0
    if len(toks) <= start + 1:
        return None
    try:
        node = Parser(toks, start).expr()
    except Exception:
        return None
    left_out = "that step is left out of the part"
    if node[0] == "bin":
        if not (_builds(node[2]) or _builds(node[3])):
            return None
        how = "solids cannot be added or taken away with + or -"
        return f"{how}; write 'b = difference(a, c)' or 'b = union(a, c)'", left_out
    if node[0] != "call" or node[1][0] != "name" or node[1][1] not in _OUTLINED:
        return None
    word, args, options = node[1][1], node[2], node[3]
    if not assigns:
        return f"'{word}(...)' has no name; write 'name = {word}(...)'", left_out
    if args and args[0][0] == "call":
        return (
            f"'{word}({args[0][1][-1]}(...))' is not read; draw the outline first, as "
            f"'sketch s on xy {{ outline = ... }}', then write '{word}(s, ...)'",
            left_out,
        )
    unknown = sorted(set(options) - _OPTIONS)
    if word != "revolve" and unknown and not set(options) & _FORMS:
        close = difflib.get_close_matches(unknown[0], _OPTIONS, n=1)
        hint = f"; did you mean '{close[0]}'?" if close else ""
        return f"'{word}' has no '{unknown[0]}'{hint}", "that option is not used"
    return None


def _builds(node: tuple) -> bool:
    return node[0] == "call" and node[1][0] == "name" and node[1][1] in _OUTLINED


def _imports(toks: list, used: dict[str, str]):
    """The files named by `import(...)` and `import: ...` in a statement."""
    for i in range(len(toks) - 2):
        if toks[i][:2] == ("name", "import") and toks[i + 1][1] in ("(", ":"):
            kind, text, _ = toks[i + 2]
            file = text if kind == "str" else used.get(text)
            if isinstance(file, str):
                yield file


def _walk(folder: Path, file: str, depth: int, chain: tuple, budget: Budget) -> None:
    """Follow an imported part, only to refuse a design that cannot be drawn in good time."""
    if depth >= 8 or not file.lower().removesuffix(".txt").endswith(".part"):
        return
    try:
        read_part(part_file(folder, file), {}, depth + 1, chain, budget)
    except Refused:
        raise
    except (PartdownError, ValueError):
        pass  # the drawing says what is wrong with it


def _forget(part: Part, feature: str, step: str, stem: str, source: str) -> None:
    """Drop the frames on a solid that a later step changes in a way that is not read."""
    gone = {key: name for key, (on, name) in part.taken.items() if on == feature}
    for key, name in gone.items():
        del part.taken[key]
        part.frames.pop(key, None)
        part.sets.pop(name, None)
    for name in dict.fromkeys(gone.values()):
        part.failed[name] = (
            f"the frame '{name}' is on '{feature}', which '{step}' changes in a way that is "
            "not read; give the frame in numbers, for example place(origin: [x, y, z])"
        )
        part.gaps.append(Gap(f"{stem} {name}", part.failed[name], "the frame is unknown", source))


def _constant(node: tuple) -> bool:
    """Whether an expression is a plain number, with no name in it."""
    try:
        evaluate(node, {})
    except Exception:  # whatever it is that needs a name
        return False
    return True


def _density(q: Quantity) -> float:
    if q.dims == DENSITY:
        return float(q.si)
    raise ValueError("density needs a unit such as kg/m3")


def _param(part: Part, toks: list, override, source: str) -> None:
    name, kind, start = toks[1][1], None, 3
    if toks[2][1] == ":":
        kind, start = toks[3][1], 5
    declaration = toks, start
    if override is None:
        p = Parser(toks, start)
        node = p.expr()
        p.param_tail()
        value = evaluate(node, part.env)
    else:
        value, source = override
    if isinstance(value, Quantity):
        if kind is None:
            kind = {LENGTH: "length", ANGLE: "angle"}.get(value.dims)
        dims = {"length": LENGTH, "angle": ANGLE}.get(kind, value.dims)
        value = Quantity(si(value, dims), dims)
        unit = {LENGTH: "mm", ANGLE: "deg"}.get(dims, "")
        part.params[name] = Value(value.si, unit, Origin.DESIGN, source)
    part.env[name] = value
    part.declared[name] = _described(*declaration, value, part.env)


def _described(toks: list, start: int, value, env: dict) -> tuple:
    """The label and the limits written after a parameter's value, where they can be read."""
    label, low, high = "", None, None
    try:
        p = Parser(toks, start)
        p.expr()
        if p.peek() == "in":
            p.take()
            node = p.ranged()
            low, high = limits(node, env, value.dims)
        if p.pos < len(toks) and toks[p.pos][0] == "str":
            label = toks[p.pos][1]
    except Exception:  # they only describe the parameter
        pass
    return label, low, high


def limits(node: tuple, env: dict, dims) -> tuple[float, float]:
    """The SI ends of a `low..high` range."""
    if node[0] != "range":
        raise ValueError("a limit must be written low..high")
    low, high = node[1], node[2]
    # In `-1..1 rad` the unit belongs to both ends.
    value = evaluate(low, env)
    top = evaluate(high, env)
    plain = low[0] == "num" and low[2] is None or low[0] == "neg" and low[1][0] == "num"
    if plain and high[0] == "num" and high[2] is not None and value.dims == NONE:
        scale = top.si / high[1] if high[1] else evaluate(("num", 1.0, high[2]), env).si
        value = Quantity(value.si * scale, top.dims)
    return si(value, dims), si(top, dims)


def _frame(part: Part, name: str, parser: Parser) -> None:
    part.taken = {k: v for k, v in part.taken.items() if v[1] != name}
    node = parser.expr()
    parser.done()
    if node[0] != "call" or node[1][0] != "name":
        raise ValueError("this kind of frame is not supported")
    _, (_, function), args, options = node
    if function == "place" and args and args[0][0] == "attr" and args[0][2] in FACES:
        feature = args[0][1]
        if feature[0] != "name":
            raise ValueError("this face needs solid geometry")
        at = evaluate(options["at"], part.env) if "at" in options else None
        x = vector(evaluate(options["x"], part.env), NONE) if "x" in options else None
        if set(options) - {"at", "x"}:
            raise ValueError("this form of place(...) needs solid geometry")
        points = at if isinstance(at, list) and at and isinstance(at[0], list) else None
        for k, p in enumerate(points or [at]):
            if p is not None:
                p = vector(p, LENGTH, len(p))
            key = name if points is None else f"{name}[{k}]"
            part.frames[key] = face_frame(part, feature[1], args[0][2], p, x)
            part.taken[key] = (feature[1], name)
        if points:
            part.sets[name] = len(points)
    elif function == "place":
        part.frames[name] = evaluate(node, part.env)
    elif function == "spin":
        if len(args) != 1 or set(options) - {"count", "about"}:
            raise ValueError("this form of spin(...) is not supported")
        base = evaluate(args[0], part.env)
        count = int(si(evaluate(options["count"], part.env), NONE))
        if not 0 <= count <= 1000:
            raise ValueError("unreasonable spin count")
        i = "xyz".index(options["about"][1]) if "about" in options else 2
        part.sets[name] = count
        for k in range(count):
            angle = 2 * math.pi * k / count
            turn = np.eye(3)
            a, b = (i + 1) % 3, (i + 2) % 3
            turn[a, a] = turn[b, b] = math.cos(angle)
            turn[b, a], turn[a, b] = math.sin(angle), -math.sin(angle)
            part.frames[f"{name}[{k}]"] = Frame(turn @ base.origin, turn @ base.rot)
    else:
        raise ValueError(f"{function}(...) frames need solid geometry")


def _sketch(part: Part, sketches: dict, gears: list, toks: list, source: str) -> None:
    name = toks[1][1]
    sketches[name] = None
    brace = next(i for i, t in enumerate(toks) if t[1] == "{")
    for i in range(brace, len(toks) - 1):
        if toks[i][:2] == ("name", "gear") and toks[i + 1][1] == "(":
            _, _, args, options = Parser(toks, i).postfix()
            gears.append((args, options, source))
    plane = toks[3][1]
    if plane in _PLANES:
        offset = 0.0
        if brace > 4:
            _, _, args, _ = Parser(toks[:brace], 3).postfix()
            offset = si(evaluate(args[0], part.env), LENGTH)
        sketches[name] = (_PLANES[plane], offset)


def _extrude(part: Part, sketches: dict, name: str, parser: Parser, toothed: set) -> None:
    _, _, args, options = parser.expr()
    if set(options) - {"height", "down", "both", "draft"} or not args:
        return
    sketch = sketches.get(args[0][1]) if args[0][0] == "name" else None
    height = options.get("height", args[1] if len(args) > 1 else None)
    if sketch is None or height is None:
        return
    axes, offset = sketch
    h = si(evaluate(height, part.env), LENGTH)
    down = "down" in options and evaluate(options["down"], part.env)
    if "both" in options and evaluate(options["both"], part.env):
        lower, upper = offset - h / 2, offset + h / 2
    elif down:
        lower, upper = offset - h, offset
    else:
        lower, upper = offset, offset + h
    part.caps[name] = (axes, min(lower, upper), max(lower, upper), bool(down) != (h < 0))
    if args[0][1] in toothed:
        part.teeth = (axes[2] * (lower + upper) / 2, axes[2])


def _gear(part: Part, args: list, options: dict, source: str) -> None:
    facts = {
        "teeth": (args[0] if args else options.get("teeth"), NONE, ""),
        "module": (options.get("module"), LENGTH, "mm"),
        "pressure_angle": (options.get("pressure_angle"), ANGLE, "deg"),
    }
    for key, (node, dims, unit) in facts.items():
        if node is None:
            continue
        try:
            number = si(evaluate(node, part.env), dims)
        except Exception as error:  # as above
            part.gaps.append(Gap(f"gear.{key}", str(error), "gear size unknown", source))
            continue
        part.params[f"gear.{key}"] = Value(number, unit, Origin.DESIGN, source)
