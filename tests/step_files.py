"""Writes STEP files of our own, laid out as SolidWorks lays them out.

`full` says how a full cylinder is written: "halves" (SolidWorks with "split periodic
faces", seen in a real file), "loops" (one face with two closed circles) or "seam" (one
face whose loop runs along the same line twice, as OpenCascade programs write it).
"""

from __future__ import annotations

import math

import numpy as np

V = np.array


def unit(v):
    return V(v, float) / np.linalg.norm(v)


def across(z):
    return unit(np.cross(z, np.eye(3)[np.argmin(np.abs(z))]))


class Writer:
    def __init__(self, schema="AUTOMOTIVE_DESIGN", full="halves"):
        self.lines: list[str] = []
        self.schema, self.full = schema, full
        app = self.add("APPLICATION_CONTEXT ( 'automotive_design' )")
        self.pc = self.add(f"PRODUCT_CONTEXT ( 'NONE', #{app}, 'mechanical' )")
        self.dc = self.add(f"PRODUCT_DEFINITION_CONTEXT ( 'part definition', #{app}, 'design' )")

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def text(self) -> str:
        n = len(self.lines)  # SolidWorks writes instances in no useful order, so turn them round
        body = "\n".join(
            f"#{i} {'=' if t[0] == '(' else '= '}{t} ;" for i, t in sorted(enumerate(self.lines, 1), key=lambda p: (p[0] * 7919) % (n + 1))
        )
        return (
            "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION (( 'STEP AP214' ),\n    '1' );\n"
            "FILE_NAME ('test.STEP',\n    '2026-12-28T10:00:00',\n    ( '' ),\n    ( '' ),\n"
            "    'own writer',\n    'none',\n    '' );\n"
            f"FILE_SCHEMA (( '{self.schema}' ));\nENDSEC;\n\nDATA;\n{body}\nENDSEC;\nEND-ISO-10303-21;\n"
        )

    # units and frames

    def context(self, unit_name="mm") -> int:
        si = self.add("( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( .MILLI., .METRE. ) )")
        length = si
        if unit_name == "inch":
            metre = self.add("( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( $, .METRE. ) )")
            size = self.add(f"LENGTH_MEASURE_WITH_UNIT ( LENGTH_MEASURE( 0.02539999999999999897 ), #{metre} )")
            dims = self.add("DIMENSIONAL_EXPONENTS ( 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 )")
            length = self.add(f"( CONVERSION_BASED_UNIT ( 'INCH', #{size} ) LENGTH_UNIT ( ) NAMED_UNIT ( #{dims} ) )")
        angle = self.add("( NAMED_UNIT ( * ) PLANE_ANGLE_UNIT ( ) SI_UNIT ( $, .RADIAN. ) )")
        solid = self.add("( NAMED_UNIT ( * ) SI_UNIT ( $, .STERADIAN. ) SOLID_ANGLE_UNIT ( ) )")
        near = self.add(f"UNCERTAINTY_MEASURE_WITH_UNIT (LENGTH_MEASURE( 1.000000000000000082E-05 ), #{length}, 'distance_accuracy_value', 'NONE')")
        return self.add(
            f"( GEOMETRIC_REPRESENTATION_CONTEXT ( 3 ) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT ( ( #{near} ) ) "
            f"GLOBAL_UNIT_ASSIGNED_CONTEXT ( ( #{length}, #{angle}, #{solid} ) ) REPRESENTATION_CONTEXT ( 'NONE', 'WORKASPACE' ) )"
        )

    def point(self, p) -> int:
        return self.add("CARTESIAN_POINT ( 'NONE', ( " + ", ".join(f"{x:.18f}" for x in p) + " ) )")

    def way(self, d) -> int:
        return self.add("DIRECTION ( 'NONE', ( " + ", ".join(f"{x:.18f}" for x in d) + " ) )")

    def place(self, at, z, x=None) -> int:
        x = across(unit(z)) if x is None else x
        return self.add(f"AXIS2_PLACEMENT_3D ( 'NONE', #{self.point(at)}, #{self.way(unit(z))}, #{self.way(unit(x))} )")

    # edges

    def corner(self, p):
        return self.add(f"VERTEX_POINT ( 'NONE', #{self.point(p)} )"), V(p, float)

    def edge(self, a, b, curve: int, same=True):
        return self.add(f"EDGE_CURVE ( 'NONE', #{a[0]}, #{b[0]}, #{curve}, {'.T.' if same else '.F.'} )")

    def line(self, a, b):
        d = unit(b[1] - a[1])
        vec = self.add(f"VECTOR ( 'NONE', #{self.way(d)}, 1000.000000000000000 )")
        return self.edge(a, b, self.add(f"LINE ( 'NONE', #{self.point(a[1] - 3 * d)}, #{vec} )"))

    def arc(self, a, b, centre, z, r, back=False):
        """From a to b, anticlockwise about z; with `back` the circle itself runs the other way."""
        axis = self.place(centre, -V(z) if back else z)
        return self.edge(a, b, self.add(f"CIRCLE ( 'NONE', #{axis}, {r:.18f} )"), not back)

    def loop(self, *edges) -> int:
        """edges: numbers, negative where they run backwards."""
        turned = [self.add(f"ORIENTED_EDGE ( 'NONE', *, *, #{abs(e)}, {'.T.' if e > 0 else '.F.'} )") for e in edges]
        return self.add("EDGE_LOOP ( 'NONE', ( " + ", ".join(f"#{e}" for e in turned) + " ) )")

    def face(self, surface: int, loops: list[int], same: bool) -> int:
        bounds = [self.add(f"{'FACE_OUTER_BOUND' if i == 0 else 'FACE_BOUND'} ( 'NONE', #{l}, .T. )") for i, l in enumerate(loops)]
        return self.add(
            "ADVANCED_FACE ( 'NONE', ( " + ", ".join(f"#{b}" for b in bounds) + f" ), #{surface}, {'.T.' if same else '.F.'} )"
        )

    def plane(self, at, normal, loops, flip=False) -> int:
        """`normal` points out of the solid. With `flip` the plane faces inward and the flag says so."""
        s = self.add(f"PLANE ( 'NONE', #{self.place(at, -V(normal) if flip else normal)} )")
        return self.face(s, loops, not flip)

    def ring(self, centre, z, r):
        """A full circle as ([edges in order about z], [corners])."""
        x = across(unit(z))
        a = self.corner(V(centre) + r * x)
        if self.full != "halves":
            return [self.arc(a, a, centre, z, r)], [a]
        b = self.corner(V(centre) - r * x)
        return [self.arc(a, b, centre, z, r), self.arc(b, a, centre, z, r, back=True)], [a, b]

    def tube(self, low, high, surface, outward: bool, meridian=None, same=None) -> list[int]:
        """The faces between two rings on one axis. `outward` says whether the solid's normal
        points away from the axis, `same` whether that of `surface()` is the solid's."""
        same = outward if same is None else same
        (e0, c0), (e1, c1) = low, high
        join = meridian or (lambda a, b: self.line(a, b))
        if self.full == "loops":
            back = [-e for e in reversed(e1)]
            loops = [self.loop(*e0), self.loop(*back)] if outward else [self.loop(*[-e for e in reversed(e0)]), self.loop(*e1)]
            return [self.face(surface(), loops, same)]
        ups = [join(a, b) for a, b in zip(c0, c1, strict=True)]
        faces = []
        for i in range(len(e0)):
            j = (i + 1) % len(e0)
            run = [e0[i], ups[j], -e1[i], -ups[i]]
            run = run if outward else [-e for e in reversed(run)]
            faces.append(self.face(surface(), [self.loop(*run)], same))
        return faces

    # products

    def solid(self, name: str, faces: list[int], unit_name="mm", colour=None, own_rep=False) -> tuple[int, int, int]:
        shell = self.add("CLOSED_SHELL ( 'NONE', ( " + ", ".join(f"#{f}" for f in faces) + " ) )")
        brep = self.add(f"MANIFOLD_SOLID_BREP ( '{name} body', #{shell} )")
        ctx = self.context(unit_name)
        if colour:
            rgb = self.add("COLOUR_RGB ( '', " + ", ".join(f"{c:.16f}" for c in colour) + " )")
            fill = self.add(f"FILL_AREA_STYLE ('',( #{self.add(f'FILL_AREA_STYLE_COLOUR ( {chr(39) * 2}, #{rgb} )')} ) )")
            side = self.add(f"SURFACE_SIDE_STYLE ('',( #{self.add(f'SURFACE_STYLE_FILL_AREA ( #{fill} )')} ) )")
            use = self.add(f"SURFACE_STYLE_USAGE ( .BOTH. , #{side} )")
            style = self.add(f"PRESENTATION_STYLE_ASSIGNMENT (( #{use} ) )")
            item = self.add(f"STYLED_ITEM ( 'NONE', ( #{style} ), #{brep} )")
            self.add(f"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION ( '', ( #{item} ), #{ctx} )")
        origin = self.place((0, 0, 0), (0, 0, 1), (1, 0, 0))
        rep = self.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION ( '{name}', ( #{brep}, #{origin} ), #{ctx} )")
        if own_rep:  # the product points at a plain representation, tied to the one with the solid
            plain = self.add(f"SHAPE_REPRESENTATION ( '{name}', ( #{origin} ), #{ctx} )")
            self.add(f"SHAPE_REPRESENTATION_RELATIONSHIP ( 'NONE', 'NONE', #{plain}, #{rep} )")
            rep = plain
        return self.product(name, rep), rep, origin

    def product(self, name: str, rep: int) -> int:
        p = self.add(f"PRODUCT ( '{name}', '{name}', '', ( #{self.pc} ) )")
        self.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY ( 'part', '', ( #{p} ) )")
        f = self.add(f"PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE ( 'ANY', '', #{p}, .NOT_KNOWN. )")
        d = self.add(f"PRODUCT_DEFINITION ( 'UNKNOWN', '', #{f}, #{self.dc} )")
        s = self.add(f"PRODUCT_DEFINITION_SHAPE ( 'NONE', 'NONE', #{d} )")
        self.add(f"SHAPE_DEFINITION_REPRESENTATION ( #{s}, #{rep} )")
        return d

    def assembly(self, name: str, uses: list, unit_name="mm", swap=False) -> tuple[int, int, int]:
        """uses: [((definition, rep, origin), at, z, x)], in this assembly's unit."""
        origin = self.place((0, 0, 0), (0, 0, 1), (1, 0, 0))
        places = [self.place(at, z, x) for _, at, z, x in uses]
        ctx = self.context(unit_name)
        rep = self.add(f"SHAPE_REPRESENTATION ( '{name}', ( " + ", ".join(f"#{p}" for p in [origin, *places]) + f" ), #{ctx} )")
        whole = self.product(name, rep)
        for i, (((part, its_rep, its_origin), *_), at) in enumerate(zip(uses, places, strict=True), 1):
            use = self.add(f"NEXT_ASSEMBLY_USAGE_OCCURRENCE ( 'NAUO{i}', ' ', ' ', #{whole}, #{part}, $ )")
            shape = self.add(f"PRODUCT_DEFINITION_SHAPE ( 'NONE', 'NONE', #{use} )")
            a, b = (at, its_origin) if swap else (its_origin, at)
            r, s = (rep, its_rep) if swap else (its_rep, rep)
            move = self.add(f"ITEM_DEFINED_TRANSFORMATION ( 'NONE', 'NONE', #{a}, #{b} )")
            tie = self.add(
                f"( REPRESENTATION_RELATIONSHIP ('NONE','NONE', #{r}, #{s} ) "
                f"REPRESENTATION_RELATIONSHIP_WITH_TRANSFORMATION ( #{move} )SHAPE_REPRESENTATION_RELATIONSHIP( ) )"
            )
            self.add(f"CONTEXT_DEPENDENT_SHAPE_REPRESENTATION ( #{tie}, #{shape} )")
        return whole, rep, origin


# ---- parts, each with its exact volume ---------------------------------------------------


def plate(w: Writer, name, size, holes, k=1.0, **more):
    """A block from (0,0,0) to `size` with round holes (x, y, r) through z. k scales to the unit."""
    a, b, t = V(size, float) * k
    p = [w.corner(c) for c in [(0, 0, 0), (a, 0, 0), (a, b, 0), (0, b, 0), (0, 0, t), (a, 0, t), (a, b, t), (0, b, t)]]
    low = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    top = [w.line(p[4 + i], p[4 + (i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], p[i + 4]) for i in range(4)]
    faces = [
        w.plane(p[i][1], n, [w.loop(low[i], up[(i + 1) % 4], -top[i], -up[i])], flip=i % 2 == 0)
        for i, n in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])
    ]
    under, over = [w.loop(*[-e for e in reversed(low)])], [w.loop(*top)]
    volume = a * b * t
    for x, y, r in V(holes, float).reshape(-1, 3) * k:
        z = (0, 0, 1)
        first, last = w.ring((x, y, 0), z, r), w.ring((x, y, t), z, r)
        faces += w.tube(first, last, lambda c=(x, y, 0), r=r: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place(c, z)}, {r:.18f} )"), False)
        under.append(w.loop(*first[0]))
        over.append(w.loop(*[-e for e in reversed(last[0])]))
        volume -= math.pi * r * r * t
    faces += [w.plane((0, 0, 0), (0, 0, -1), under, flip=True), w.plane((0, 0, t), (0, 0, 1), over)]
    return w.solid(name, faces, **more), volume / k**3


def shaft(w: Writer, name, r1, r2, l1, l2, fillet, chamfer, **more):
    """r1 long l1, then a shoulder of r2 long l2, along z from 0. The corner between them has a
    fillet and the far end of the shoulder a 45 degree chamfer."""
    z, f, c = (0, 0, 1), fillet, chamfer
    at = lambda h: (0, 0, h)  # noqa: E731
    r = [w.ring(at(h), z, s) for h, s in [(0, r1), (l1 - f, r1), (l1, r1 + f), (l1, r2), (l1 + l2 - c, r2), (l1 + l2, r2 - c)]]
    cyl = lambda h, s: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place(at(h), z)}, {s:.18f} )")  # noqa: E731
    faces = [w.plane(at(0), (0, 0, -1), [w.loop(*[-e for e in reversed(r[0][0])])])]
    faces += w.tube(r[0], r[1], lambda: cyl(5, r1), True)

    def bend(a, b):  # the quarter circle of the fillet, hollow side out
        out = unit(a[1] * V([1, 1, 0]))
        centre = out * (r1 + f) + V(at(l1 - f))
        return w.arc(a, b, centre, np.cross(V(z), out), f)

    # The hollow part of a ring surface: its own normal points away from the tube, into the solid.
    ring = lambda: w.add(f"TOROIDAL_SURFACE ( 'NONE', #{w.place(at(l1 - f), z)}, {r1 + f:.18f}, {f:.18f} )")  # noqa: E731
    faces += w.tube(r[1], r[2], ring, True, bend, same=False)
    faces.append(w.plane(at(l1), (0, 0, -1), [w.loop(*[-e for e in reversed(r[3][0])]), w.loop(*r[2][0])], flip=True))
    faces += w.tube(r[3], r[4], lambda: cyl(l1, r2), True)
    # A cone grows along its axis, and this one shrinks along z, so its axis points down.
    cone = lambda: w.add(f"CONICAL_SURFACE ( 'NONE', #{w.place(at(l1 + l2 - c), (0, 0, -1))}, {r2:.18f}, {math.pi / 4:.18f} )")  # noqa: E731
    faces += w.tube(r[4], r[5], cone, True)
    faces.append(w.plane(at(l1 + l2), (0, 0, 1), [w.loop(*r[5][0])]))
    # By Pappus: the fillet adds the square corner less a quarter disc.
    ro = r1 + f
    square = math.pi * (ro**2 - r1**2) * f
    quarter = 2 * math.pi * (math.pi * f * f / 4) * (ro - 4 * f / (3 * math.pi))
    volume = math.pi * r1**2 * l1 + square - quarter
    volume += math.pi * r2**2 * (l2 - c) + math.pi * c / 3 * (r2**2 + r2 * (r2 - c) + (r2 - c) ** 2)
    return w.solid(name, faces, **more), volume


def lever(w: Writer, name, length, r, hole1, hole2, t, **more):
    """Two round ends of radius r joined by straight sides, a hole in each end, z from 0 to t."""
    z, volume = (0, 0, 1), (2 * r * length + math.pi * r * r - math.pi * (hole1**2 + hole2**2)) * t
    rows = []
    for h in (0, t):
        c = [w.corner(p) for p in [(0, -r, h), (length, -r, h), (length, r, h), (0, r, h)]]
        e = [w.line(c[0], c[1]), w.arc(c[1], c[2], (length, 0, h), z, r), w.line(c[2], c[3]), w.arc(c[3], c[0], (0, 0, h), z, r)]
        rows.append((c, e))
    (c0, e0), (c1, e1) = rows
    up = [w.line(a, b) for a, b in zip(c0, c1, strict=True)]
    faces = []
    for i in range(4):
        run = w.loop(e0[i], up[(i + 1) % 4], -e1[i], -up[i])
        if i in (0, 2):
            faces.append(w.plane(c0[i][1], (0, 1 if i else -1, 0), [run]))
        else:
            s = w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((length if i == 1 else 0, 0, -4), z)}, {r:.18f} )")
            faces.append(w.face(s, [run], True))
    under, over = [w.loop(*[-e for e in reversed(e0)])], [w.loop(*e1)]
    for x, s in ((0, hole1), (length, hole2)):
        a, b = w.ring((x, 0, 0), z, s), w.ring((x, 0, t), z, s)
        # The hole's axis points down here, so the surface's own frame is upside down.
        faces += w.tube(a, b, lambda x=x, s=s: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((x, 0, t), (0, 0, -1))}, {s:.18f} )"), False)
        under.append(w.loop(*a[0]))
        over.append(w.loop(*[-e for e in reversed(b[0])]))
    faces += [w.plane((0, 0, 0), (0, 0, -1), under), w.plane((0, 0, t), (0, 0, 1), over)]
    return w.solid(name, faces, **more), volume


def ball_end(w: Writer, name, r, neck, length, **more):
    """A ball of radius r on a round neck that goes down `length` from the ball's centre."""
    z = (0, 0, 1)
    drop = math.sqrt(r * r - neck * neck)
    low, high = w.ring((0, 0, -length), z, neck), w.ring((0, 0, -drop), z, neck)
    faces = [w.plane((0, 0, -length), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])])]
    faces += w.tube(low, high, lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {neck:.18f} )"), True)
    s = w.add(f"SPHERICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {r:.18f} )")
    faces.append(w.face(s, [w.loop(*high[0])], True))
    cap = r - drop
    volume = 4 / 3 * math.pi * r**3 - math.pi * cap**2 * (3 * r - cap) / 3 + math.pi * neck**2 * (length - drop)
    return w.solid(name, faces, **more), volume


def wave(w: Writer, name, a, b, heights, **more):
    """A block a by b whose top is a free-form surface: a cubic in x with these four heights."""
    n = len(heights) - 1
    poles = [(a * i / n, h) for i, h in enumerate(heights)]
    p = [w.corner(c) for c in [(0, 0, 0), (a, 0, 0), (a, b, 0), (0, b, 0)]]
    q = [w.corner(c) for c in [(0, 0, heights[0]), (a, 0, heights[-1]), (a, b, heights[-1]), (0, b, heights[0])]]
    low = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], q[i]) for i in range(4)]

    def curve(y):
        at = ", ".join(f"#{w.point((x, y, h))}" for x, h in poles)
        return w.add(f"B_SPLINE_CURVE_WITH_KNOTS ( 'NONE', 3, ( {at} ), .UNSPECIFIED., .F., .F., ( 4, 4 ), ( 0.0, 1.0 ), .UNSPECIFIED. )")

    front, back = w.edge(q[0], q[1], curve(0)), w.edge(q[3], q[2], curve(b))
    right, left = w.line(q[1], q[2]), w.line(q[3], q[0])
    top = [front, right, -back, left]
    faces = [w.plane(p[i][1], m, [w.loop(low[i], up[(i + 1) % 4], -top[i], -up[i])]) for i, m in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])]
    faces.append(w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low)])]))
    net = ", ".join("( " + ", ".join(f"#{w.point((x, y, h))}" for y in (0, b)) + " )" for x, h in poles)
    s = w.add(f"B_SPLINE_SURFACE_WITH_KNOTS ( 'NONE', 3, 1, ( {net} ), .UNSPECIFIED., .F., .F., .F., ( 4, 4 ), ( 2, 2 ), ( 0.0, 1.0 ), ( 0.0, 1.0 ), .UNSPECIFIED. )")
    faces.append(w.face(s, [w.loop(*top)], True))
    # x is linear in the parameter, so the area under a cubic Bezier curve is the mean height.
    return w.solid(name, faces, **more), a * b * sum(heights) / 4


def drilled_rod(w: Writer, name, r, length, a, **more):
    """A rod of radius r along z with a hole of radius a right through it along x, half way up.
    The hole's edges are free curves lying in both cylinders, as they are in a real file."""
    z, h = (0, 0, 1), length / 2
    low, high = w.ring((0, 0, 0), z, r), w.ring((0, 0, length), z, r)
    ends, halves = {}, {}
    for side in (1, -1):
        at = lambda t, side=side: V([side * math.sqrt(r * r - (a * math.cos(t)) ** 2), a * math.cos(t), h + a * math.sin(t)])  # noqa: E731
        slope = lambda t, side=side: V([side * a * a * math.cos(t) * math.sin(t) / math.sqrt(r * r - (a * math.cos(t)) ** 2), -a * math.sin(t), a * math.cos(t)])  # noqa: E731
        c = [w.corner(at(0)), w.corner(at(math.pi))]
        halves[side] = []
        for start, (p, q) in ((0, c), (math.pi, c[::-1])):
            n = 24
            t = start + np.linspace(0, math.pi, n + 1)
            d = math.pi / n / 3
            poles = [at(t[0])]
            for i in range(n):
                poles += [at(t[i]) + d * slope(t[i]), at(t[i + 1]) - d * slope(t[i + 1]), at(t[i + 1])]
            times = [4, *[3] * (n - 1), 4]
            curve = w.add(
                "B_SPLINE_CURVE_WITH_KNOTS ( 'NONE', 3, ( " + ", ".join(f"#{w.point(x)}" for x in poles) + " ), .UNSPECIFIED., .F., .F., ( "
                + ", ".join(map(str, times)) + " ), ( " + ", ".join(f"{i / n:.18f}" for i in range(n + 1)) + " ), .UNSPECIFIED. )"
            )
            halves[side].append(w.edge(p, q, curve))
        ends[side] = c
    faces = w.tube(low, high, lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {r:.18f} )"), True)
    # Seen from +x the curves run anticlockwise, so from outside they are holes when turned round.
    windows = {1: w.loop(*[-e for e in reversed(halves[1])]), -1: w.loop(*halves[-1])}
    for f, side in zip(faces if len(faces) == 2 else faces * 2, (-1, 1), strict=True):  # the first half goes from +y by -x to -y
        bound = w.add(f"FACE_BOUND ( 'NONE', #{windows[side]}, .T. )")
        w.lines[f - 1] = w.lines[f - 1].replace(" ), #", f", #{bound} ), #", 1)
    across_ = [w.line(p, q) for p, q in zip(ends[-1], ends[1], strict=True)]
    for i in (0, 1):
        s = w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, h), (1, 0, 0))}, {a:.18f} )")
        run = [halves[-1][i], across_[1 - i], -halves[1][i], -across_[i]]
        faces.append(w.face(s, [w.loop(*[-e for e in reversed(run)])], False))
    faces += [w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])]), w.plane((0, 0, length), z, [w.loop(*high[0])])]
    t = (np.arange(200000) + 0.5) / 200000 * math.pi  # y = a cos t across the hole
    hole = float(np.mean(4 * a * np.sin(t) * np.sqrt(r * r - (a * np.cos(t)) ** 2) * a * np.sin(t)) * math.pi)
    return w.solid(name, faces, **more), math.pi * r * r * length - hole
