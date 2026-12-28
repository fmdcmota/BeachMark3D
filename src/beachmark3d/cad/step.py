"""The parts of a STEP assembly and where they are, without making any shape."""

from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..api import InputError
from ..model import Frame
from .text import File, Ref, damaged

MOST_USES = 5000
MOST_DEPTH = 60
MOST_NESTING = 8  # copies inside copies
MOST_VISITS = 1_000_000  # things looked at while finding solids
_PREFIX = {
    None: 1000.0,
    "MILLI": 1.0,
    "CENTI": 10.0,
    "DECI": 100.0,
    "MICRO": 1e-3,
    "NANO": 1e-6,
    "KILO": 1e6,
}
SOLIDS = ("MANIFOLD_SOLID_BREP", "BREP_WITH_VOIDS", "FACETED_BREP")
SURFACES = ("SHELL_BASED_SURFACE_MODEL", "FACE_BASED_SURFACE_MODEL", "GEOMETRIC_CURVE_SET",
            "GEOMETRIC_SET")  # fmt: skip
POINTS_ELSEWHERE = "This file points to other STEP files. Save it again as one file."


@dataclass
class Use:
    name: str
    part: str
    frame: Frame  # in the assembly, SI


@dataclass
class Body:
    """One solid as the file has it, before any shape is made of it."""

    shells: list[tuple[int, bool]]  # shell, and whether it is the wall of a void
    scale: float  # mm in the file's unit of length
    angle: float  # rad in the file's unit of angle
    rot: np.ndarray  # where it lies in its part
    at: np.ndarray  # mm
    item: int = 0


@dataclass
class Tree:
    name: str
    writer: str
    uses: list[Use]
    faces: dict[str, int]
    notes: list[str]
    file: File | None = field(default=None, repr=False)
    bodies: dict[str, list[Body]] = field(default_factory=dict, repr=False)
    colors: dict[str, str] = field(default_factory=dict, repr=False)
    unread: dict[str, list[str]] = field(default_factory=dict, repr=False)


def units(f: File, rep: int) -> tuple[float, float]:
    """(mm, rad) in one unit of a representation's lengths and angles."""
    given = None
    context = f[f[rep][1][-1]][1]
    if isinstance(context, dict):
        given = context.get("GLOBAL_UNIT_ASSIGNED_CONTEXT")
    length, angle = None, 1.0
    for u in given[0] if given else []:
        size, types = 1.0, f[u][1]
        for _ in range(4):
            if "CONVERSION_BASED_UNIT" not in types:
                break
            kind, args = f[types["CONVERSION_BASED_UNIT"][1]]
            factor, base = (args if kind else args["MEASURE_WITH_UNIT"])[:2]
            size, types = size * factor[1][0], f[base][1]
        if "LENGTH_UNIT" in types:
            length = size * _PREFIX[types["SI_UNIT"][0]]
        elif "PLANE_ANGLE_UNIT" in types:
            angle = size
    if not length or not 1e-6 < length < 1e9:
        raise InputError("The file does not say its unit of length. Save it again as STEP AP214.")
    return length, angle


def frame(f: File, key: int, scale: float) -> tuple[np.ndarray, np.ndarray]:
    """(origin in mm, rotation) of an AXIS2_PLACEMENT_3D, or of an AXIS1_PLACEMENT."""
    args = f[key][1]
    ax, ay, az = f.triple(args[1])
    zx, zy, zz = f.triple(args[2]) if len(args) > 2 and args[2] else (0.0, 0.0, 1.0)
    size = math.sqrt(zx * zx + zy * zy + zz * zz)
    if not size > 0:
        raise damaged("a direction of no length")
    zx, zy, zz = zx / size, zy / size, zz / size
    given = f.triple(args[3]) if len(args) > 3 and args[3] else None
    for x, y, z in (*([given] if given else []), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)):
        along = x * zx + y * zy + z * zz
        x, y, z = x - along * zx, y - along * zy, z - along * zz
        size = math.sqrt(x * x + y * y + z * z)
        if size > 1e-6:
            break
    x, y, z = x / size, y / size, z / size
    rot = np.array([[x, zy * z - zz * y, zx], [y, zz * x - zx * z, zy], [z, zx * y - zy * x, zz]])
    return np.array([ax * scale, ay * scale, az * scale]), rot


class _Reader:
    def __init__(self, f: File, tick=lambda: None):
        self.f, self.tick = f, tick
        self.notes: list[str] = []
        self.shape_of: dict[int, list[int]] = {}  # definition or use -> definition shapes
        for k in f.all("PRODUCT_DEFINITION_SHAPE"):
            self.shape_of.setdefault(f[k][1][2], []).append(k)
        self.reps_of: dict[int, list[int]] = {}
        for k in f.all("SHAPE_DEFINITION_REPRESENTATION"):
            shape, rep = f[k][1]
            self.reps_of.setdefault(shape, []).append(rep)
        self.beside: dict[int, list[int]] = {}  # representations that are one thing twice
        for k in f.all("SHAPE_REPRESENTATION_RELATIONSHIP"):
            a, b = f[k][1][2:4]
            self.beside.setdefault(a, []).append(b)
            self.beside.setdefault(b, []).append(a)
        self.uses: dict[int, list[int]] = {}
        for k in f.all("NEXT_ASSEMBLY_USAGE_OCCURRENCE"):
            self.uses.setdefault(f[k][1][3], []).append(k)
        self.move_of: dict[int, dict] = {}
        for k in f.all("CONTEXT_DEPENDENT_SHAPE_REPRESENTATION"):
            tie, shape = f[k][1]
            self.move_of[f[shape][1][2]] = f[tie][1]
        self.tree = Tree("", f.writer, [], {}, self.notes, f)
        self.part_of: dict[object, str] = {}
        self.numbers: dict[str, int] = {}
        self.parts_reps: set[int] = set()
        self.visits = 0
        self.held_items: dict[int, set] = {}
        self.held: dict[int, tuple] = {}
        self.count = 0

    def reps(self, definition: int) -> list[int]:
        todo = [r for s in self.shape_of.get(definition, []) for r in self.reps_of.get(s, [])]
        seen: dict[int, None] = {}
        queue = deque(todo)
        while queue:
            r = queue.popleft()
            if r not in seen:
                seen[r] = None
                queue.extend(self.beside.get(r, ()))
        return list(seen)

    def name(self, definition: int) -> str:
        formation = self.f[self.f[definition][1][2]][1]
        product = self.f[formation[2]][1]
        return str(product[1] or product[0] or "part")[:120]

    def bodies(self, reps: list[int]) -> tuple[list[Body], int]:
        """The solids of some representations, and how many things of other kinds they hold."""
        found: list[Body] = []
        other = 0
        unread: list[str] = []
        for r in reps:
            other += self._items(r, self.items(r), np.eye(3), np.zeros(3), found, (r,), unread)
        # One solid named by two representations of the same thing is one solid.
        once = {
            (b.item, tuple(np.round(b.rot, 9).ravel()), tuple(np.round(b.at, 6))): b for b in found
        }
        return list(once.values()), other, unread

    def items(self, rep) -> list:
        args = self.f[rep][1]
        return args[1] if isinstance(args, list) else args.get("REPRESENTATION", [0, []])[1]

    def _items(self, rep, items, rot, at, found, above, unread) -> int:
        f, other, units_ = self.f, 0, None
        self.tick()
        self.visits += len(items)
        if self.visits > MOST_VISITS or len(found) > MOST_USES:
            raise InputError(
                "The shapes are copied inside one another too many times to be read here. "
                "Save a smaller part of the assembly."
            )
        for item in items:
            kind = f.kind(item)
            solid = _solid_of(f, item, kind)
            if solid:
                units_ = units_ or units(f, rep)
                found.append(Body(solid, *units_, rot, at, item))
            elif kind in SURFACES:
                other += 1
            elif kind == "MAPPED_ITEM":
                source, target = f[item][1][1:3]
                origin, inner = f[source][1]
                if inner in self.parts_reps:
                    continue  # a part of an assembly: it is drawn where the assembly puts it
                if inner in above:
                    raise damaged("a shape holds a copy of itself")
                if len(above) > MOST_NESTING:
                    unread.append("copies nested too deep")
                    continue
                if f.kind(target) != "AXIS2_PLACEMENT_3D" or f.kind(origin) != "AXIS2_PLACEMENT_3D":
                    self.notes.append("a mirrored or scaled copy could not be placed: left out")
                    other += 1
                    continue
                a = frame(f, origin, units(f, inner)[0])
                b = frame(f, target, units(f, rep)[0])
                r = b[1] @ a[1].T
                other += self._items(
                    inner,
                    self.items(inner),
                    rot @ r,
                    rot @ (b[0] - r @ a[0]) + at,
                    found,
                    (*above, inner),
                    unread,
                )
            else:
                name = _unread_solid(f, item, kind)
                if name:
                    unread.append(name)
        return other

    def part(self, key, name: str, bodies: list[Body], other: int, unread=()) -> str:
        """The part's key: one for each distinct definition, however often it is used."""
        if key in self.part_of:
            return self.part_of[key]
        shown, n = name, self.numbers.get(name, 1)
        while shown in self.tree.faces:
            n += 1
            shown = f"{name} ({n})"
        self.numbers[name] = n
        self.part_of[key] = shown
        faces = 0
        for body in bodies:
            for shell, _ in body.shells:
                kind, args = self.f[shell]
                if kind == "ORIENTED_CLOSED_SHELL":
                    args = self.f[args[2]][1]
                faces += len(args[1])
        self.tree.faces[shown] = faces
        self.tree.bodies[shown] = bodies
        if unread:
            self.tree.unread[shown] = sorted(set(unread))
        if not bodies:
            why = "only surfaces" if other else "no solid"
            self.notes.append(f"no solid was found for {shown}: it has {why} in the file")
        elif other:
            self.notes.append(f"{shown} also has surfaces that are part of no solid: left out")
        return shown

    def use(self, name: str, part: str, rot, at):
        self.count += 1
        if self.count > MOST_USES:
            raise InputError(
                f"The assembly has more than {MOST_USES} parts, too many to read here. "
                "Save a smaller part of it."
            )
        if not (np.isfinite(rot).all() and np.isfinite(at).all()):
            raise damaged("a place is not a number")
        self.tree.uses.append(Use(name, part, Frame(at * 1e-3, rot)))

    def mapped(self, use: int, nth: int):
        """The place of a use written as a mapped copy of its part, or None."""
        f = self.f
        parent, child = f[use][1][3:5]
        reps = set(self.reps(child))

        def of_child(rep):
            for item in self.items(rep):
                if f.kind(item) == "MAPPED_ITEM" and f[f[item][1][1]][1][1] in reps:
                    yield rep, item

        # Named for this use, or else the copies in the assembly's list, one for each in turn.
        own = [
            found
            for shape in self.shape_of.get(use, [])
            for rep in self.reps_of.get(shape, [])
            for found in of_child(rep)
        ]
        if not own:
            own = [found for rep in self.reps(parent) for found in of_child(rep)][nth:]
        if not own:
            return None
        rep, item = own[0]
        source, target = f[item][1][1:3]
        origin, inner = f[source][1]
        if f.kind(target) != "AXIS2_PLACEMENT_3D" or f.kind(origin) != "AXIS2_PLACEMENT_3D":
            return None
        above = self.reps(parent)
        a = frame(f, origin, units(f, inner)[0])
        b = frame(f, target, units(f, above[0] if above else rep)[0])
        r = b[1] @ a[1].T
        return r, b[0] - r @ a[0]

    def placement(self, use: int, nth: int):
        """Where a use puts its part, in the assembly it is used in, in mm. Which of the two
        representations is the part's is read from the file and not from their order."""
        f = self.f
        parent, child = f[use][1][3:5]
        tie = self.move_of.get(use)
        if tie is None:
            return self.mapped(use, nth)
        r1, r2 = tie["REPRESENTATION_RELATIONSHIP"][2:4]
        move = tie["REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION"][0]
        if f.kind(move) != "ITEM_DEFINED_TRANSFORMATION":
            raise InputError(
                f"{self.name(child)} is placed by a mirrored or scaled copy, which cannot be "
                "read. In the CAD program make it a part of its own, and save again."
            )
        i1, i2 = f[move][1][2:4]
        reps = set(self.reps(child))
        if r1 not in reps and r2 in reps:
            r1, r2, i1, i2 = r2, r1, i2, i1

        def holds(r, i):
            if r not in self.held_items:
                self.held_items[r] = set(f[r][1][1])
            return i in self.held_items[r]

        if holds(r1, i2) and holds(r2, i1) and not (holds(r1, i1) and holds(r2, i2)):
            i1, i2 = i2, i1
        a, b = (frame(f, i, units(f, r)[0]) for i, r in ((i1, r1), (i2, r2)))
        rot = b[1] @ a[1].T
        return rot, b[0] - rot @ a[0]

    def walk(self, definition, path: str, shown: str, rot, at, above: tuple):
        if definition in above:
            raise damaged(f"{self.name(definition)} is used inside itself")
        if len(above) > MOST_DEPTH:
            raise InputError(
                f"The assembly is more than {MOST_DEPTH} levels deep, too deep to read here."
            )
        self.tick()
        uses = self.uses.get(definition, [])
        if definition not in self.held:  # looked through once, however often it is used
            self.held[definition] = self.bodies(self.reps(definition))
        bodies, other, unread = self.held[definition]
        if bodies or other or unread or not uses:
            part = self.part(definition, self.name(definition), bodies, other, unread)
            self.use(shown, part, rot, at)
        names = [self.name(self.f[u][1][4]) for u in uses]
        total: dict[str, int] = {}
        for own in names:
            total[own] = total.get(own, 0) + 1
        seen: dict[str, int] = {}
        for u, own in zip(uses, names, strict=True):
            seen[own] = seen.get(own, 0) + 1
            label = own if total[own] == 1 else f"{own}[{seen[own]}]"
            label = f"{path}.{label}" if path else label
            child = self.f[u][1][4]
            place = self.placement(u, seen[own] - 1)
            if place is None:
                self.notes.append(f"no place is given for {label}: left out")
                continue
            r, p = place
            self.walk(child, label, label, rot @ r, rot @ p + at, (*above, definition))

    def read(self) -> Tree:
        f, tree = self.f, self.tree
        definitions = [
            *f.all("PRODUCT_DEFINITION"),
            *f.all("PRODUCT_DEFINITION_WITH_ASSOCIATED_DOCUMENTS"),
        ]
        used = {f[u][1][4] for uses in self.uses.values() for u in uses}
        self.parts_reps = {r for d in used for r in self.reps(d)}
        tops = [d for d in definitions if d not in used]
        # A product with no shape at all beside real parts is a note or a document.
        shaped = [d for d in tops if self.reps(d) or d in self.uses]
        tops = shaped or tops
        if definitions and not tops:
            raise damaged("an assembly is used inside itself")
        for top in tops:
            tree.name = tree.name or self.name(top)
            label = "" if self.uses.get(top) else self.name(top)
            self.walk(top, "", label or self.name(top), np.eye(3), np.zeros(3), ())
        if not any(tree.bodies.values()):
            self._loose_solids()
        if not any(tree.bodies.values()):
            raise InputError(self._why_nothing())
        self._outside()
        self._unique()
        self._colors()
        return tree

    def _loose_solids(self):
        """A file with solids and no products: each representation is a part."""
        if self.tree.uses:
            return
        reps = [
            *self.f.all("ADVANCED_BREP_SHAPE_REPRESENTATION"),
            *self.f.all("FACETED_BREP_SHAPE_REPRESENTATION"),
        ]
        for n, rep in enumerate(reps, 1):
            bodies, other, unread = self.bodies([rep])
            if bodies:
                name = str(self.f[rep][1][0] or f"part {n}")[:120]
                self.use(name, self.part(rep, name, bodies, other, unread), np.eye(3), np.zeros(3))
                self.tree.name = self.tree.name or name

    def _outside(self):
        """Parts whose shape is in another file."""
        f = self.f
        external = f.all("APPLIED_EXTERNAL_IDENTIFICATION_ASSIGNMENT") or f.all("DOCUMENT_FILE")
        if external and any(not b for b in self.tree.bodies.values()):
            raise InputError(POINTS_ELSEWHERE)

    def _why_nothing(self) -> str:
        f = self.f
        if f.all("APPLIED_EXTERNAL_IDENTIFICATION_ASSIGNMENT") or f.all("DOCUMENT_FILE"):
            return POINTS_ELSEWHERE
        if any(f.all(k) for k in SURFACES) or f.all("MANIFOLD_SURFACE_SHAPE_REPRESENTATION"):
            return (
                "The file holds only surfaces and no solid. In the CAD program knit them into "
                "a solid, and save again."
            )
        if any(k.startswith("TESSELLATED") for k in f.kinds):
            return (
                "The file holds triangles only, not exact surfaces. Save it as STEP AP214 instead."
            )
        return "No solid was found in the file. Save the parts or the assembly as STEP AP214."

    def _unique(self):
        seen: set[str] = set()
        for use in self.tree.uses:
            name, n = use.name, 1
            while name in seen:
                n += 1
                name = f"{use.name}[{n}]"
            use.name = name
            seen.add(name)

    def _colors(self):
        f, styled = self.f, {}
        for kind in ("STYLED_ITEM", "OVER_RIDING_STYLED_ITEM"):
            for k in f.all(kind):
                styled[f[k][1][2]] = f[k][1][1]
        if not styled:
            return

        looked: dict[int, object] = {}

        def colour(refs, depth=0):
            for r in refs:
                if isinstance(r, Ref):
                    if r in looked:
                        if looked[r]:
                            return looked[r]
                        continue
                    looked[r] = None  # also stops a style that names itself
                    kind, args = f[r]
                    if kind == "COLOUR_RGB":
                        looked[r] = "#" + "".join(
                            f"{round(255 * min(max(float(c), 0), 1)):02x}" for c in args[1:4]
                        )
                        return looked[r]
                    if depth < 20 and kind not in ("CURVE_STYLE", ""):
                        found = looked[r] = colour(args, depth + 1)
                        if found:
                            return found
                elif isinstance(r, (list, tuple)) and depth < 20:
                    found = colour(r[1] if isinstance(r, tuple) else r, depth + 1)
                    if found:
                        return found
            return None

        for name, bodies in self.tree.bodies.items():
            found = next(
                (c for b in bodies if b.item in styled and (c := colour(styled[b.item]))), None
            )
            if not found:  # colours on faces: the one that most faces have
                votes: dict[str, int] = {}
                for body in bodies:
                    for shell, _ in body.shells:
                        args = f[shell][1]
                        if isinstance(args[1], list):
                            for face in args[1][:2000]:
                                if face in styled and (c := colour(styled[face])):
                                    votes[c] = votes.get(c, 0) + 1
                found = max(votes, key=votes.get) if votes else None
            if found:
                self.tree.colors[name] = found


def _solid_of(f: File, item: int, kind: str) -> list:
    """The shells of a solid that can be read, each with whether it walls a void."""
    if kind in SOLIDS:
        args = f[item][1]
        outer, voids = args[1], args[2] if kind == "BREP_WITH_VOIDS" else []
    elif kind == "" and "MANIFOLD_SOLID_BREP" in f[item][1]:  # written as several types
        parts = f[item][1]
        outer = parts["MANIFOLD_SOLID_BREP"][-1]
        voids = parts["BREP_WITH_VOIDS"][-1] if "BREP_WITH_VOIDS" in parts else []
    else:
        return []
    return [(outer, False), *[(s, True) for s in voids]]


# What a representation may hold that is no solid.
NO_SOLID = (
    "AXIS", "CARTESIAN", "DIRECTION", "VECTOR", "LINE", "CIRCLE", "ELLIPSE", "B_SPLINE_CURVE",
    "POLYLINE", "TRIMMED", "COMPOSITE", "VERTEX", "EDGE", "GEOMETRIC_CURVE", "GEOMETRIC_SET",
    "DESCRIPTIVE", "MEASURE", "VALUE_REPRESENTATION", "INTEGER_REPRESENTATION",
    "REAL_REPRESENTATION", "POINT", "PLACEMENT", "ANNOTATION", "DRAUGHTING", "COMPOUND",
)  # fmt: skip


def _unread_solid(f: File, item: int, kind: str) -> str:
    """The name of what may be a solid that cannot be read, or ""."""
    names = [kind] if kind else list(f[item][1])
    if any(name.startswith(NO_SOLID) or name in SURFACES for name in names):
        return ""
    return " ".join(names).lower().replace("_", " ")[:60]


def outline(text: str, tell=lambda: None) -> Tree:
    """The parts of a STEP file and their places. No shape is made yet.

    `tell` is called a few times a second; what it raises stops the reading."""
    stopped: list[BaseException] = []
    then = [time.monotonic()]

    def tick():
        if time.monotonic() - then[0] > 0.3:
            then[0] = time.monotonic()
            try:
                tell()
            except BaseException as error:
                stopped.append(error)
                raise

    try:
        return _Reader(File(text, tick), tick).read()
    except InputError:
        raise
    except MemoryError:
        raise InputError("The file needs more memory than there is to read it.") from None
    except Exception as error:  # a file can be wrong in more ways than can be named
        if stopped:
            raise
        raise damaged(type(error).__name__) from error
