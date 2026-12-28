# ruff: noqa: E501, E731, E741, B023 - the lines of a STEP file are long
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
        self.trimmed = False  # circles written as trimmed curves that run against them
        app = self.add("APPLICATION_CONTEXT ( 'automotive_design' )")
        self.pc = self.add(f"PRODUCT_CONTEXT ( 'NONE', #{app}, 'mechanical' )")
        self.dc = self.add(f"PRODUCT_DEFINITION_CONTEXT ( 'part definition', #{app}, 'design' )")

    def add(self, text: str) -> int:
        self.lines.append(text)
        return len(self.lines)

    def text(self) -> str:
        n = len(self.lines)  # SolidWorks writes instances in no useful order, so turn them round
        body = "\n".join(
            f"#{i} {'=' if t[0] == '(' else '= '}{t} ;"
            for i, t in sorted(enumerate(self.lines, 1), key=lambda p: (p[0] * 7919) % (n + 1))
        )
        return (
            "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION (( 'STEP AP214' ),\n    '1' );\n"
            "FILE_NAME ('test.STEP',\n    '2026-12-28T10:00:00',\n    ( '' ),\n    ( '' ),\n"
            "    'own writer',\n    'none',\n    '' );\n"
            f"FILE_SCHEMA (( '{self.schema}' ));\nENDSEC;\n\nDATA;\n{body}\nENDSEC;\nEND-ISO-10303-21;\n"
        )

    # units and frames

    def context(self, unit_name="mm", angle_name="rad") -> int:
        si = self.add("( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( .MILLI., .METRE. ) )")
        length = si
        if unit_name == "inch":
            metre = self.add("( LENGTH_UNIT ( ) NAMED_UNIT ( * ) SI_UNIT ( $, .METRE. ) )")
            size = self.add(
                f"LENGTH_MEASURE_WITH_UNIT ( LENGTH_MEASURE( 0.02539999999999999897 ), #{metre} )"
            )
            dims = self.add("DIMENSIONAL_EXPONENTS ( 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 )")
            length = self.add(
                f"( CONVERSION_BASED_UNIT ( 'INCH', #{size} ) LENGTH_UNIT ( ) NAMED_UNIT ( #{dims} ) )"
            )
        angle = self.add("( NAMED_UNIT ( * ) PLANE_ANGLE_UNIT ( ) SI_UNIT ( $, .RADIAN. ) )")
        if angle_name == "deg":
            size = self.add(
                f"PLANE_ANGLE_MEASURE_WITH_UNIT ( PLANE_ANGLE_MEASURE( 0.01745329251994329 ), #{angle} )"
            )
            dims = self.add("DIMENSIONAL_EXPONENTS ( 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0 )")
            angle = self.add(
                f"( CONVERSION_BASED_UNIT ( 'DEGREE', #{size} ) NAMED_UNIT ( #{dims} ) PLANE_ANGLE_UNIT ( ) )"
            )
        solid = self.add("( NAMED_UNIT ( * ) SI_UNIT ( $, .STERADIAN. ) SOLID_ANGLE_UNIT ( ) )")
        near = self.add(
            f"UNCERTAINTY_MEASURE_WITH_UNIT (LENGTH_MEASURE( 1.000000000000000082E-05 ), #{length}, 'distance_accuracy_value', 'NONE')"
        )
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
        return self.add(
            f"AXIS2_PLACEMENT_3D ( 'NONE', #{self.point(at)}, #{self.way(unit(z))}, #{self.way(unit(x))} )"
        )

    # edges

    def corner(self, p):
        return self.add(f"VERTEX_POINT ( 'NONE', #{self.point(p)} )"), V(p, float)

    def edge(self, a, b, curve: int, same=True):
        return self.add(
            f"EDGE_CURVE ( 'NONE', #{a[0]}, #{b[0]}, #{curve}, {'.T.' if same else '.F.'} )"
        )

    def line(self, a, b):
        d = unit(b[1] - a[1])
        vec = self.add(f"VECTOR ( 'NONE', #{self.way(d)}, 1000.000000000000000 )")
        return self.edge(a, b, self.add(f"LINE ( 'NONE', #{self.point(a[1] - 3 * d)}, #{vec} )"))

    def arc(self, a, b, centre, z, r, back=False):
        """From a to b, anticlockwise about z; with `back` the circle itself runs the other way."""
        if not self.trimmed:
            axis = self.place(centre, -V(z) if back else z)
            return self.edge(a, b, self.add(f"CIRCLE ( 'NONE', #{axis}, {r:.18f} )"), not back)
        # The same curve, written as a piece of the circle that runs the other way, turned round.
        axis = self.place(centre, z if back else -V(z))
        circle = self.add(f"CIRCLE ( 'NONE', #{axis}, {r:.18f} )")
        piece = self.add(
            f"TRIMMED_CURVE ( 'NONE', #{circle}, ( PARAMETER_VALUE( 0.0 ) ), "
            "( PARAMETER_VALUE( 1.0 ) ), .F., .PARAMETER. )"
        )
        return self.edge(a, b, piece, not back)

    def loop(self, *edges) -> int:
        """edges: numbers, negative where they run backwards."""
        turned = [
            self.add(f"ORIENTED_EDGE ( 'NONE', *, *, #{abs(e)}, {'.T.' if e > 0 else '.F.'} )")
            for e in edges
        ]
        return self.add("EDGE_LOOP ( 'NONE', ( " + ", ".join(f"#{e}" for e in turned) + " ) )")

    def face(self, surface: int, loops: list[int], same: bool) -> int:
        bounds = [
            self.add(f"{'FACE_OUTER_BOUND' if i == 0 else 'FACE_BOUND'} ( 'NONE', #{l}, .T. )")
            for i, l in enumerate(loops)
        ]
        return self.add(
            "ADVANCED_FACE ( 'NONE', ( "
            + ", ".join(f"#{b}" for b in bounds)
            + f" ), #{surface}, {'.T.' if same else '.F.'} )"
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
            loops = (
                [self.loop(*e0), self.loop(*back)]
                if outward
                else [self.loop(*[-e for e in reversed(e0)]), self.loop(*e1)]
            )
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

    def solid(
        self,
        name: str,
        faces: list[int],
        unit_name="mm",
        colour=None,
        own_rep=False,
        angle_name="rad",
        voids=(),
        flags="",
        beside=(),
    ) -> tuple[int, int, int]:
        shell = self.add("CLOSED_SHELL ( 'NONE', ( " + ", ".join(f"#{f}" for f in faces) + " ) )")
        if voids:  # each wall is written facing its own void and turned round by the flag
            walls = []
            for n, inside in enumerate(voids):
                flag = flags[n] if flags else "F"
                if flag == "T":  # written facing into the void, and left so
                    for f in inside:
                        head, sense = self.lines[f - 1].rsplit(", ", 1)
                        self.lines[f - 1] = f"{head}, {'.F.' if 'T' in sense else '.T.'} )"
                wall = self.add(
                    "CLOSED_SHELL ( 'NONE', ( " + ", ".join(f"#{f}" for f in inside) + " ) )"
                )
                walls.append(self.add(f"ORIENTED_CLOSED_SHELL ( 'NONE', *, #{wall}, .{flag}. )"))
            brep = self.add(
                f"BREP_WITH_VOIDS ( '{name} body', #{shell}, ( "
                + ", ".join(f"#{w}" for w in walls)
                + " ) )"
            )
        else:
            brep = self.add(f"MANIFOLD_SOLID_BREP ( '{name} body', #{shell} )")
        ctx = self.context(unit_name, angle_name)
        if colour:
            rgb = self.add("COLOUR_RGB ( '', " + ", ".join(f"{c:.16f}" for c in colour) + " )")
            fill = self.add(
                f"FILL_AREA_STYLE ('',( #{self.add(f'FILL_AREA_STYLE_COLOUR ( {chr(39) * 2}, #{rgb} )')} ) )"
            )
            side = self.add(
                f"SURFACE_SIDE_STYLE ('',( #{self.add(f'SURFACE_STYLE_FILL_AREA ( #{fill} )')} ) )"
            )
            use = self.add(f"SURFACE_STYLE_USAGE ( .BOTH. , #{side} )")
            style = self.add(f"PRESENTATION_STYLE_ASSIGNMENT (( #{use} ) )")
            item = self.add(f"STYLED_ITEM ( 'NONE', ( #{style} ), #{brep} )")
            self.add(
                f"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION ( '', ( #{item} ), #{ctx} )"
            )
        origin = self.place((0, 0, 0), (0, 0, 1), (1, 0, 0))
        rep = self.add(
            f"ADVANCED_BREP_SHAPE_REPRESENTATION ( '{name}', ( "
            + ", ".join(f"#{i}" for i in [brep, origin, *beside])
            + f" ), #{ctx} )"
        )
        if own_rep:  # the product points at a plain representation, tied to the one with the solid
            plain = self.add(f"SHAPE_REPRESENTATION ( '{name}', ( #{origin} ), #{ctx} )")
            self.add(f"SHAPE_REPRESENTATION_RELATIONSHIP ( 'NONE', 'NONE', #{plain}, #{rep} )")
            rep = plain
        return self.product(name, rep), rep, origin

    def product(self, name: str, rep: int) -> int:
        p = self.add(f"PRODUCT ( '{name}', '{name}', '', ( #{self.pc} ) )")
        self.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY ( 'part', '', ( #{p} ) )")
        f = self.add(
            f"PRODUCT_DEFINITION_FORMATION_WITH_SPECIFIED_SOURCE ( 'ANY', '', #{p}, .NOT_KNOWN. )"
        )
        d = self.add(f"PRODUCT_DEFINITION ( 'UNKNOWN', '', #{f}, #{self.dc} )")
        s = self.add(f"PRODUCT_DEFINITION_SHAPE ( 'NONE', 'NONE', #{d} )")
        self.add(f"SHAPE_DEFINITION_REPRESENTATION ( #{s}, #{rep} )")
        return d

    def assembly(self, name: str, uses: list, unit_name="mm", swap=False) -> tuple[int, int, int]:
        """uses: [((definition, rep, origin), at, z, x)], in this assembly's unit."""
        origin = self.place((0, 0, 0), (0, 0, 1), (1, 0, 0))
        places = [self.place(at, z, x) for _, at, z, x in uses]
        ctx = self.context(unit_name)
        rep = self.add(
            f"SHAPE_REPRESENTATION ( '{name}', ( "
            + ", ".join(f"#{p}" for p in [origin, *places])
            + f" ), #{ctx} )"
        )
        whole = self.product(name, rep)
        for i, (((part, its_rep, its_origin), *_), at) in enumerate(
            zip(uses, places, strict=True), 1
        ):
            use = self.add(
                f"NEXT_ASSEMBLY_USAGE_OCCURRENCE ( 'NAUO{i}', ' ', ' ', #{whole}, #{part}, $ )"
            )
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
    p = [
        w.corner(c)
        for c in [
            (0, 0, 0),
            (a, 0, 0),
            (a, b, 0),
            (0, b, 0),
            (0, 0, t),
            (a, 0, t),
            (a, b, t),
            (0, b, t),
        ]
    ]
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
        faces += w.tube(
            first,
            last,
            lambda c=(x, y, 0), r=r: w.add(
                f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place(c, z)}, {r:.18f} )"
            ),
            False,
        )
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
    r = [
        w.ring(at(h), z, s)
        for h, s in [
            (0, r1),
            (l1 - f, r1),
            (l1, r1 + f),
            (l1, r2),
            (l1 + l2 - c, r2),
            (l1 + l2, r2 - c),
        ]
    ]
    cyl = lambda h, s: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place(at(h), z)}, {s:.18f} )")  # noqa: E731
    faces = [w.plane(at(0), (0, 0, -1), [w.loop(*[-e for e in reversed(r[0][0])])])]
    faces += w.tube(r[0], r[1], lambda: cyl(5, r1), True)

    def bend(a, b):  # the quarter circle of the fillet, hollow side out
        out = unit(a[1] * V([1, 1, 0]))
        centre = out * (r1 + f) + V(at(l1 - f))
        return w.arc(a, b, centre, np.cross(V(z), out), f)

    # The hollow part of a ring surface: its own normal points away from the tube, into the solid.
    ring = lambda: w.add(
        f"TOROIDAL_SURFACE ( 'NONE', #{w.place(at(l1 - f), z)}, {r1 + f:.18f}, {f:.18f} )"
    )  # noqa: E731
    faces += w.tube(r[1], r[2], ring, True, bend, same=False)
    faces.append(
        w.plane(
            at(l1),
            (0, 0, -1),
            [w.loop(*[-e for e in reversed(r[3][0])]), w.loop(*r[2][0])],
            flip=True,
        )
    )
    faces += w.tube(r[3], r[4], lambda: cyl(l1, r2), True)
    # A cone grows along its axis, and this one shrinks along z, so its axis points down.
    cone = lambda: w.add(
        f"CONICAL_SURFACE ( 'NONE', #{w.place(at(l1 + l2 - c), (0, 0, -1))}, {r2:.18f}, {math.pi / 4:.18f} )"
    )  # noqa: E731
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
        e = [
            w.line(c[0], c[1]),
            w.arc(c[1], c[2], (length, 0, h), z, r),
            w.line(c[2], c[3]),
            w.arc(c[3], c[0], (0, 0, h), z, r),
        ]
        rows.append((c, e))
    (c0, e0), (c1, e1) = rows
    up = [w.line(a, b) for a, b in zip(c0, c1, strict=True)]
    faces = []
    for i in range(4):
        run = w.loop(e0[i], up[(i + 1) % 4], -e1[i], -up[i])
        if i in (0, 2):
            faces.append(w.plane(c0[i][1], (0, 1 if i else -1, 0), [run]))
        else:
            s = w.add(
                f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((length if i == 1 else 0, 0, -4), z)}, {r:.18f} )"
            )
            faces.append(w.face(s, [run], True))
    under, over = [w.loop(*[-e for e in reversed(e0)])], [w.loop(*e1)]
    for x, s in ((0, hole1), (length, hole2)):
        a, b = w.ring((x, 0, 0), z, s), w.ring((x, 0, t), z, s)
        # The hole's axis points down here, so the surface's own frame is upside down.
        faces += w.tube(
            a,
            b,
            lambda x=x, s=s: w.add(
                f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((x, 0, t), (0, 0, -1))}, {s:.18f} )"
            ),
            False,
        )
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
    faces += w.tube(
        low,
        high,
        lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {neck:.18f} )"),
        True,
    )
    s = w.add(f"SPHERICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {r:.18f} )")
    faces.append(w.face(s, [w.loop(*high[0])], True))
    cap = r - drop
    volume = (
        4 / 3 * math.pi * r**3
        - math.pi * cap**2 * (3 * r - cap) / 3
        + math.pi * neck**2 * (length - drop)
    )
    return w.solid(name, faces, **more), volume


def wave(w: Writer, name, a, b, heights, **more):
    """A block a by b whose top is a free-form surface: a cubic in x with these four heights."""
    n = len(heights) - 1
    poles = [(a * i / n, h) for i, h in enumerate(heights)]
    p = [w.corner(c) for c in [(0, 0, 0), (a, 0, 0), (a, b, 0), (0, b, 0)]]
    q = [
        w.corner(c)
        for c in [(0, 0, heights[0]), (a, 0, heights[-1]), (a, b, heights[-1]), (0, b, heights[0])]
    ]
    low = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], q[i]) for i in range(4)]

    def curve(y):
        at = ", ".join(f"#{w.point((x, y, h))}" for x, h in poles)
        return w.add(
            f"B_SPLINE_CURVE_WITH_KNOTS ( 'NONE', 3, ( {at} ), .UNSPECIFIED., .F., .F., ( 4, 4 ), ( 0.0, 1.0 ), .UNSPECIFIED. )"
        )

    front, back = w.edge(q[0], q[1], curve(0)), w.edge(q[3], q[2], curve(b))
    right, left = w.line(q[1], q[2]), w.line(q[3], q[0])
    top = [front, right, -back, left]
    faces = [
        w.plane(p[i][1], m, [w.loop(low[i], up[(i + 1) % 4], -top[i], -up[i])])
        for i, m in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])
    ]
    faces.append(w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low)])]))
    net = ", ".join(
        "( " + ", ".join(f"#{w.point((x, y, h))}" for y in (0, b)) + " )" for x, h in poles
    )
    s = w.add(
        f"B_SPLINE_SURFACE_WITH_KNOTS ( 'NONE', 3, 1, ( {net} ), .UNSPECIFIED., .F., .F., .F., ( 4, 4 ), ( 2, 2 ), ( 0.0, 1.0 ), ( 0.0, 1.0 ), .UNSPECIFIED. )"
    )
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
        at = lambda t, side=side: V(
            [side * math.sqrt(r * r - (a * math.cos(t)) ** 2), a * math.cos(t), h + a * math.sin(t)]
        )  # noqa: E731
        slope = lambda t, side=side: V(
            [
                side
                * a
                * a
                * math.cos(t)
                * math.sin(t)
                / math.sqrt(r * r - (a * math.cos(t)) ** 2),
                -a * math.sin(t),
                a * math.cos(t),
            ]
        )  # noqa: E731
        c = [w.corner(at(0)), w.corner(at(math.pi))]
        halves[side] = []
        for start, (p, q) in ((0, c), (math.pi, c[::-1])):
            n = 24
            t = start + np.linspace(0, math.pi, n + 1)
            d = math.pi / n / 3
            poles = [at(t[0])]
            for i in range(n):
                poles += [
                    at(t[i]) + d * slope(t[i]),
                    at(t[i + 1]) - d * slope(t[i + 1]),
                    at(t[i + 1]),
                ]
            times = [4, *[3] * (n - 1), 4]
            curve = w.add(
                "B_SPLINE_CURVE_WITH_KNOTS ( 'NONE', 3, ( "
                + ", ".join(f"#{w.point(x)}" for x in poles)
                + " ), .UNSPECIFIED., .F., .F., ( "
                + ", ".join(map(str, times))
                + " ), ( "
                + ", ".join(f"{i / n:.18f}" for i in range(n + 1))
                + " ), .UNSPECIFIED. )"
            )
            halves[side].append(w.edge(p, q, curve))
        ends[side] = c
    faces = w.tube(
        low,
        high,
        lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {r:.18f} )"),
        True,
    )
    # Seen from +x the curves run anticlockwise, so from outside they are holes when turned round.
    windows = {1: w.loop(*[-e for e in reversed(halves[1])]), -1: w.loop(*halves[-1])}
    for f, side in zip(
        faces if len(faces) == 2 else faces * 2, (-1, 1), strict=True
    ):  # the first half goes from +y by -x to -y
        bound = w.add(f"FACE_BOUND ( 'NONE', #{windows[side]}, .T. )")
        w.lines[f - 1] = w.lines[f - 1].replace(" ), #", f", #{bound} ), #", 1)
    across_ = [w.line(p, q) for p, q in zip(ends[-1], ends[1], strict=True)]
    for i in (0, 1):
        s = w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, h), (1, 0, 0))}, {a:.18f} )")
        run = [halves[-1][i], across_[1 - i], -halves[1][i], -across_[i]]
        faces.append(w.face(s, [w.loop(*[-e for e in reversed(run)])], False))
    faces += [
        w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])]),
        w.plane((0, 0, length), z, [w.loop(*high[0])]),
    ]
    t = (np.arange(200000) + 0.5) / 200000 * math.pi  # y = a cos t across the hole
    hole = float(
        np.mean(4 * a * np.sin(t) * np.sqrt(r * r - (a * np.cos(t)) ** 2) * a * np.sin(t)) * math.pi
    )
    return w.solid(name, faces, **more), math.pi * r * r * length - hole


# ---- shapes that need more than planes and cylinders ---------------------------------------


def nums(values) -> str:
    return ", ".join(f"{v:.18f}" for v in values)


def refs(ids) -> str:
    return "( " + ", ".join(f"#{i}" for i in ids) + " )"


def spline_curve(w: Writer, poles, degree, mults, knots, weights=None) -> int:
    at = refs(w.point(p) for p in poles)
    kn = f"( {', '.join(map(str, mults))} ), ( {nums(knots)} ), .UNSPECIFIED."
    if weights is None:
        return w.add(
            f"B_SPLINE_CURVE_WITH_KNOTS ( 'NONE', {degree}, {at}, .UNSPECIFIED., .F., .F., {kn} )"
        )
    return w.add(
        f"( BOUNDED_CURVE ( ) B_SPLINE_CURVE ( {degree}, {at}, .UNSPECIFIED., .F., .F. ) "
        f"B_SPLINE_CURVE_WITH_KNOTS ( {kn} ) CURVE ( ) GEOMETRIC_REPRESENTATION_ITEM ( ) "
        f"RATIONAL_B_SPLINE_CURVE ( ( {nums(weights)} ) ) REPRESENTATION_ITEM ( '' ) )"
    )


def spline_surface(w: Writer, net, degrees, mults, knots, weights=None) -> int:
    """net[i][j]: i along u, j along v."""
    at = "( " + ", ".join(refs(w.point(p) for p in row) for row in net) + " )"
    kn = f"( {', '.join(map(str, mults[0]))} ), ( {', '.join(map(str, mults[1]))} ), ( {nums(knots[0])} ), ( {nums(knots[1])} ), .UNSPECIFIED."
    du, dv = degrees
    if weights is None:
        return w.add(
            f"B_SPLINE_SURFACE_WITH_KNOTS ( 'NONE', {du}, {dv}, {at}, .UNSPECIFIED., .F., .F., .F., {kn} )"
        )
    table = "( " + ", ".join(f"( {nums(row)} )" for row in weights) + " )"
    return w.add(
        f"( BOUNDED_SURFACE ( ) B_SPLINE_SURFACE ( {du}, {dv}, {at}, .UNSPECIFIED., .F., .F., .F. ) "
        f"B_SPLINE_SURFACE_WITH_KNOTS ( {kn} ) GEOMETRIC_REPRESENTATION_ITEM ( ) "
        f"RATIONAL_B_SPLINE_SURFACE ( {table} ) REPRESENTATION_ITEM ( '' ) SURFACE ( ) )"
    )


# A circle of radius 1 as a rational quadratic: nine poles, the corners weighted.
CIRCLE_POLES = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0)]
CIRCLE_WEIGHTS = [1, math.sqrt(0.5)] * 4 + [1]
CIRCLE_KNOTS = ([3, 2, 2, 2, 3], [0, 0.25, 0.5, 0.75, 1])


def caps(w: Writer, low, high, height) -> list[int]:
    """The two flat ends of something round that stands from z = 0 to `height`."""
    return [
        w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])]),
        w.plane((0, 0, height), (0, 0, 1), [w.loop(*high[0])]),
    ]


def nurbs_cylinder(w: Writer, name, r, h, offset=0.0, **more):
    """A cylinder whose side is a rational spline; with `offset`, the offset of a thinner one."""
    base = r - offset
    net = [[(base * x, base * y, z) for z in (0, h)] for x, y in CIRCLE_POLES]
    weights = [[g, g] for g in CIRCLE_WEIGHTS]

    def side():
        s = spline_surface(
            w, net, (2, 1), (CIRCLE_KNOTS[0], [2, 2]), (CIRCLE_KNOTS[1], [0, 1]), weights
        )
        return w.add(f"OFFSET_SURFACE ( 'NONE', #{s}, {offset:.18f}, .F. )") if offset else s

    low, high = w.ring((0, 0, 0), (0, 0, 1), r), w.ring((0, 0, h), (0, 0, 1), r)
    faces = w.tube(low, high, side, True) + caps(w, low, high, h)
    return w.solid(name, faces, **more), math.pi * r * r * h


def offset_cylinder(w: Writer, name, r, h, offset, **more):
    low, high = w.ring((0, 0, 0), (0, 0, 1), r), w.ring((0, 0, h), (0, 0, 1), r)

    def side():
        s = w.add(
            f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), (0, 0, 1))}, {r - offset:.18f} )"
        )
        return w.add(f"OFFSET_SURFACE ( 'NONE', #{s}, {offset:.18f}, .F. )")

    faces = w.tube(low, high, side, True) + caps(w, low, high, h)
    return w.solid(name, faces, **more), math.pi * r * r * h


def closed_loft(w: Writer, name, h, radii, **more):
    """A tube through a closed cubic spline, as a loft gives, with flat ends."""
    n = len(radii)
    ring = [
        (radii[i % n] * math.cos(2 * math.pi * i / n), radii[i % n] * math.sin(2 * math.pi * i / n))
        for i in range(n)
    ]
    poles = [*ring, *ring[:3]]  # unclamped and wrapped round: closed and smooth
    count = len(poles)
    mults, knots = [1] * (count + 4), list(range(count + 4))
    low_u, high_u = knots[3], knots[count]

    def at(u):
        i = min(int(u), count - 1)
        t = u - i
        b = [
            (1 - t) ** 3 / 6,
            (3 * t**3 - 6 * t**2 + 4) / 6,
            (-3 * t**3 + 3 * t**2 + 3 * t + 1) / 6,
            t**3 / 6,
        ]
        return sum(b[k] * V(poles[i - 3 + k]) for k in range(4))

    ends = {}
    for z in (0, h):
        curve = lambda z=z: spline_curve(w, [(x, y, z) for x, y in poles], 3, mults, knots)  # noqa: E731
        middle = (low_u + high_u) / 2
        a, b = w.corner((*at(low_u), z)), w.corner((*at(middle), z))
        if w.full == "halves":  # two edges that are stretches of one closed curve
            c = curve()
            ends[z] = ([w.edge(a, b, c), w.edge(b, a, c)], [a, b])
        else:
            ends[z] = ([w.edge(a, a, curve())], [a])
    net = [[(x, y, z) for z in (0, h)] for x, y in poles]
    side = lambda: spline_surface(w, net, (3, 1), (mults, [2, 2]), (knots, [0, 1]))  # noqa: E731
    faces = w.tube(ends[0], ends[h], side, True)
    faces += caps(w, ends[0], ends[h], h)
    outline = V([at(u) for u in np.linspace(low_u, high_u, 20001)[:-1]])
    x, y = outline.T
    area = (x @ np.roll(y, -1) - y @ np.roll(x, -1)) / 2
    return w.solid(name, faces, **more), float(area) * h


def slant(w: Writer, name, r, h, **more):
    """A rod cut off at 45 degrees: its top edge is an ellipse. Mean height h."""
    z = (0, 0, 1)
    low = w.ring((0, 0, 0), z, r)
    centre, normal, x = (0, 0, h), unit((-1, 0, 1)), unit((1, 0, 1))

    def ellipse():
        return w.add(
            f"ELLIPSE ( 'NONE', #{w.place(centre, normal, x)}, {r * math.sqrt(2):.18f}, {r:.18f} )"
        )

    # The top is cut where the bottom is, at y = +r and -r, a quarter turn along the ellipse.
    corners = [w.corner((0, r, h))]
    if w.full == "halves":
        corners.append(w.corner((0, -r, h)))
        a, b = corners
        high = ([w.edge(a, b, ellipse()), w.edge(b, a, ellipse())], corners)
    else:
        high = ([w.edge(corners[0], corners[0], ellipse())], corners)
    side = lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {r:.18f} )")  # noqa: E731
    faces = w.tube(low, high, side, True)
    faces.append(w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])]))
    faces.append(w.plane(centre, normal, [w.loop(*high[0])]))
    return w.solid(name, faces, **more), math.pi * r * r * h


def cone(w: Writer, name, r, h, angle_name="rad", **more):
    """A cone that ends in a point. `full` = halves: two faces up to the tip; seam: one face
    with a line to the tip used twice; loops: one face of a circle and the tip."""
    z = (0, 0, 1)
    low = w.ring((0, 0, 0), z, r)
    tip = w.corner((0, 0, h))
    angle = math.atan(r / h)
    if angle_name == "deg":
        angle = math.degrees(angle)
    side = lambda: w.add(
        f"CONICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), (0, 0, -1))}, {r:.18f}, {angle:.18f} )"
    )  # noqa: E731
    faces = [w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low[0])])])]
    if w.full == "loops":
        at = w.add(f"VERTEX_LOOP ( 'NONE', #{tip[0]} )")
        faces.append(w.face(side(), [w.loop(*low[0]), at], True))
    else:
        ups = [w.line(c, tip) for c in low[1]]
        for i, edge in enumerate(low[0]):
            faces.append(w.face(side(), [w.loop(edge, ups[(i + 1) % len(ups)], -ups[i])], True))
    return w.solid(name, faces, angle_name=angle_name, **more), math.pi * r * r * h / 3


def sphere_faces(w: Writer, centre, r, style="lunes"):
    """The faces of a whole ball, facing out of it."""
    c = V(centre, float)
    surface = lambda: w.add(
        f"SPHERICAL_SURFACE ( 'NONE', #{w.place(c, (0, 0, 1), (1, 0, 0))}, {r:.18f} )"
    )  # noqa: E731
    south, north = w.corner(c - (0, 0, r)), w.corner(c + (0, 0, r))
    if style == "vertex":
        return [w.face(surface(), [w.add(f"VERTEX_LOOP ( 'NONE', #{north[0]} )")], True)]
    if style == "caps":  # two halves met at the equator
        x = c + (r, 0, 0)
        a, b = w.corner(x), w.corner(c - (r, 0, 0))
        e = [w.arc(a, b, c, (0, 0, 1), r), w.arc(b, a, c, (0, 0, 1), r)]
        return [
            w.face(surface(), [w.loop(*e)], True),
            w.face(surface(), [w.loop(*[-i for i in reversed(e)])], True),
        ]
    # Half circles from pole to pole. Anticlockwise about -y runs up the +x side.
    east = w.arc(south, north, c, (0, -1, 0), r)
    west = w.arc(south, north, c, (0, 1, 0), r)
    if style == "seam":
        return [w.face(surface(), [w.loop(east, -east)], True)]
    return [
        w.face(surface(), [w.loop(east, -west)], True),
        w.face(surface(), [w.loop(west, -east)], True),
    ]


def ball(w: Writer, name, r, style="lunes", **more):
    return w.solid(name, sphere_faces(w, (0, 0, 0), r, style), **more), 4 / 3 * math.pi * r**3


def box_faces(w: Writer, low, high):
    """The faces of a block, facing out of it."""
    (x0, y0, z0), (x1, y1, z1) = low, high
    p = [
        w.corner(c)
        for c in [
            (x0, y0, z0),
            (x1, y0, z0),
            (x1, y1, z0),
            (x0, y1, z0),
            (x0, y0, z1),
            (x1, y0, z1),
            (x1, y1, z1),
            (x0, y1, z1),
        ]
    ]
    b = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    t = [w.line(p[4 + i], p[4 + (i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], p[i + 4]) for i in range(4)]
    faces = [
        w.plane(p[i][1], n, [w.loop(b[i], up[(i + 1) % 4], -t[i], -up[i])])
        for i, n in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])
    ]
    faces.append(w.plane((x0, y0, z0), (0, 0, -1), [w.loop(*[-e for e in reversed(b)])]))
    faces.append(w.plane((x0, y0, z1), (0, 0, 1), [w.loop(*t)]))
    return faces


def hollow(w: Writer, name, side, r, style="lunes", **more):
    """A cube with a ball-shaped void in it and a square one."""
    outer = box_faces(w, (0, 0, 0), (side, side, side))
    round_void = sphere_faces(w, (side * 0.3,) * 3, r, style)
    square_void = box_faces(w, (side * 0.6,) * 3, (side * 0.8,) * 3)
    volume = side**3 - 4 / 3 * math.pi * r**3 - (side * 0.2) ** 3
    return w.solid(name, outer, voids=(round_void, square_void), **more), volume


def bent_rod(w: Writer, name, big, r, whole=False, **more):
    """A rod of radius r bent into half a circle of radius `big` about z, or a whole ring."""
    surface = lambda: w.add(
        f"TOROIDAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), (0, 0, 1), (1, 0, 0))}, {big:.18f}, {r:.18f} )"
    )  # noqa: E731
    ends = []
    for side, axis in ((1, (0, -1, 0)), (-1, (0, 1, 0))):
        centre = (side * big, 0, 0)
        a = w.corner((side * (big + r), 0, 0))
        if w.full != "halves":
            ends.append(([w.arc(a, a, centre, axis, r)], [a]))
        else:
            b = w.corner((side * (big - r), 0, 0))
            ends.append(([w.arc(a, b, centre, axis, r), w.arc(b, a, centre, axis, r)], [a, b]))
    (e0, c0), (e1, c1) = ends
    # Each circle turns the way the tube's own v runs.
    rails = lambda p, q: w.arc(p, q, (0, 0, p[1][2]), (0, 0, 1), math.hypot(p[1][0], p[1][1]))  # noqa: E731
    faces = []
    halves = (1,) if not whole else (1, -1)
    for half in halves:
        first, last = (e0, c0), (e1, c1)
        if half == -1:
            first, last = (e1, c1), (e0, c0)
        (f, fc), (g, gc) = first, last
        if w.full == "loops":
            faces.append(w.face(surface(), [w.loop(*[-e for e in reversed(f)]), w.loop(*g)], True))
            continue
        along = [rails(p, q) for p, q in zip(fc, gc, strict=True)]
        for i in range(len(f)):
            j = (i + 1) % len(f)
            run = [along[i], g[i], -along[j], -f[i]]
            faces.append(w.face(surface(), [w.loop(*run)], True))
    volume = math.pi * r * r * math.pi * big * (2 if whole else 1)
    if not whole:
        faces.append(w.plane((big, 0, 0), (0, -1, 0), [w.loop(*e0)]))
        faces.append(w.plane((-big, 0, 0), (0, -1, 0), [w.loop(*[-e for e in reversed(e1)])]))
    return w.solid(name, faces, **more), volume


def backwards(w: Writer, curve: int) -> int:
    """`curve`, which runs the other way, written as a piece of it that is turned round."""
    return w.add(
        f"TRIMMED_CURVE ( 'NONE', #{curve}, ( PARAMETER_VALUE( 0.0 ) ), "
        "( PARAMETER_VALUE( 1.0 ) ), .F., .PARAMETER. )"
    )


def vase(w: Writer, name, radii, h, **more):
    """A spline (or, with two radii, a straight line) turned about z."""
    n = len(radii) - 1
    poles = [(r, h * i / n) for i, r in enumerate(radii)]

    def profile(angle=0.0):
        at = [(r * math.cos(angle), r * math.sin(angle), z) for r, z in poles]
        if n == 1:
            vec = w.add(f"VECTOR ( 'NONE', #{w.way(unit(V(at[1]) - V(at[0])))}, 1.0 )")
            return w.add(f"LINE ( 'NONE', #{w.point(at[0])}, #{vec} )")
        return spline_curve(w, at, n, [n + 1, n + 1], [0, 1])

    def side():
        axis = w.add(f"AXIS1_PLACEMENT ( 'NONE', #{w.point((0, 0, 0))}, #{w.way((0, 0, 1))} )")
        curve = profile()
        if w.trimmed:
            back = [(r, 0, z) for r, z in poles[::-1]]
            curve = backwards(w, spline_curve(w, back, n, [n + 1, n + 1], [0, 1]))
        return w.add(f"SURFACE_OF_REVOLUTION ( 'NONE', #{curve}, #{axis} )")

    low, high = w.ring((0, 0, 0), (0, 0, 1), radii[0]), w.ring((0, 0, h), (0, 0, 1), radii[-1])
    join = lambda a, b: w.edge(a, b, profile(math.atan2(a[1][1], a[1][0])))  # noqa: E731
    faces = w.tube(low, high, side, True, join) + caps(w, low, high, h)
    t = (np.arange(200000) + 0.5) / 200000
    r = sum(math.comb(n, i) * t**i * (1 - t) ** (n - i) * radii[i] for i in range(n + 1))
    return w.solid(name, faces, **more), float(math.pi * h * np.mean(r * r))


def oval(w: Writer, name, a, b, h, **more):
    """An ellipse drawn along z."""
    z = (0, 0, 1)
    ellipse = lambda at: w.add(
        f"ELLIPSE ( 'NONE', #{w.place(at, z, (1, 0, 0))}, {a:.18f}, {b:.18f} )"
    )  # noqa: E731
    ends = []
    for level in (0, h):
        p, q = w.corner((a, 0, level)), w.corner((-a, 0, level))
        c = ellipse((0, 0, level))
        ends.append(([w.edge(p, q, c), w.edge(q, p, c)], [p, q]))

    def side():
        vec = w.add(f"VECTOR ( 'NONE', #{w.way(z)}, 1.0 )")
        curve = ellipse((0, 0, 0))
        if w.trimmed:
            turned = w.place((0, 0, 0), (0, 0, -1), (1, 0, 0))
            curve = backwards(w, w.add(f"ELLIPSE ( 'NONE', #{turned}, {a:.18f}, {b:.18f} )"))
        return w.add(f"SURFACE_OF_LINEAR_EXTRUSION ( 'NONE', #{curve}, #{vec} )")

    faces = w.tube(ends[0], ends[1], side, True) + caps(w, ends[0], ends[1], h)
    return w.solid(name, faces, **more), math.pi * a * b * h


def swept_wave(w: Writer, name, a, b, heights, **more):
    """The block with a free-form top, its top written as a curve drawn along y."""
    d, volume = wave(w, name, a, b, heights, **more)
    n = len(heights) - 1
    poles = [(a * i / n, 0, h) for i, h in enumerate(heights)]
    old = next(i for i, t in enumerate(w.lines) if t.startswith("B_SPLINE_SURFACE_WITH_KNOTS"))
    curve = spline_curve(w, poles, n, [n + 1, n + 1], [0, 1])
    vec = w.add(f"VECTOR ( 'NONE', #{w.way((0, 1, 0))}, 1.0 )")
    w.lines[old] = f"SURFACE_OF_LINEAR_EXTRUSION ( 'NONE', #{curve}, #{vec} )"
    return d, volume


def one(build, *args, full="halves", unit_name="mm", **more) -> tuple[str, float]:
    """A file of one part, used once, and its exact volume in mm3."""
    w = Writer(full=full)
    part, volume = build(w, "part", *args, **more)
    w.assembly("all", [(part, V((0, 0, 0)), (0, 0, 1), (1, 0, 0))], unit_name)
    return w.text(), volume


def rounded_box(w: Writer, name, size, r, tilt=(0, 0, 1), **more):
    """A block with every edge rounded: flats, quarter cylinders and an eighth of a ball at each
    corner. `tilt` is the axis of the balls' own frames, which a CAD program picks as it likes."""
    a, b, c = size
    inner = [(r, a - r), (r, b - r), (r, c - r)]  # where the flats end
    outer = [(0, a), (0, b), (0, c)]
    corners, edges = {}, {}

    def corner(sign, axis):
        """The point of corner `sign` (0 or 1 each way) that lies on the face across `axis`."""
        key = sign, axis
        if key not in corners:
            corners[key] = w.corner(
                [outer[k][sign[k]] if k == axis else inner[k][sign[k]] for k in range(3)]
            )
        return corners[key]

    def normal(axis, side):
        return V([(2 * side - 1) if k == axis else 0 for k in range(3)])

    def centre(sign):
        return V([inner[k][sign[k]] for k in range(3)])

    def arc(sign, i, j):
        """The quarter circle at a corner from the face across i to the face across j."""
        key = "arc", sign, frozenset((i, j))
        if key not in edges:
            z = unit(np.cross(normal(i, sign[i]), normal(j, sign[j])))
            edges[key] = (w.arc(corner(sign, i), corner(sign, j), centre(sign), z, r), i)
        e, first = edges[key]
        return e if first == i else -e

    def line(one, two, axis):
        """The straight edge on the face across `axis` between two corners."""
        key = "line", frozenset((one, two)), axis
        if key not in edges:
            edges[key] = (w.line(corner(one, axis), corner(two, axis)), one)
        e, first = edges[key]
        return e if first == one else -e

    faces = []
    for axis in range(3):
        i, j = (axis + 1) % 3, (axis + 2) % 3
        for side in (0, 1):
            turn = [(0, 0), (1, 0), (1, 1), (0, 1)] if side else [(0, 0), (0, 1), (1, 1), (1, 0)]
            signs = []
            for u, v in turn:
                s = [0, 0, 0]
                s[axis], s[i], s[j] = side, u, v
                signs.append(tuple(s))
            run = [line(signs[n], signs[(n + 1) % 4], axis) for n in range(4)]
            at = [outer[k][side] if k == axis else 0 for k in range(3)]
            faces.append(w.plane(at, normal(axis, side), [w.loop(*run)]))
    for along in range(3):  # the rounded edges
        i, j = (along + 1) % 3, (along + 2) % 3
        for u in (0, 1):
            for v in (0, 1):
                low, high = [0, 0, 0], [0, 0, 0]
                low[i] = high[i] = u
                low[j] = high[j] = v
                high[along] = 1
                low, high = tuple(low), tuple(high)
                # Anticlockwise seen from outside, whichever quarter this is.
                p, q = (i, j) if (u + v) % 2 == 0 else (j, i)
                run = [line(low, high, p), arc(high, p, q), line(high, low, q), arc(low, q, p)]
                at = centre(low)
                s = w.add(
                    f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place(at, [1 if k == along else 0 for k in range(3)])}, {r:.18f} )"
                )
                faces.append(w.face(s, [w.loop(*run)], True))
    for n in range(8):
        sign = (n & 1, n >> 1 & 1, n >> 2 & 1)
        order = (0, 1, 2) if sum(sign) % 2 == 1 else (0, 2, 1)
        i, j, k = order
        run = [arc(sign, i, j), arc(sign, j, k), arc(sign, k, i)]
        s = w.add(f"SPHERICAL_SURFACE ( 'NONE', #{w.place(centre(sign), unit(tilt))}, {r:.18f} )")
        faces.append(w.face(s, [w.loop(*run)], True))
    x, y, z = a - 2 * r, b - 2 * r, c - 2 * r
    volume = (
        x * y * z
        + 2 * r * (x * y + y * z + z * x)
        + math.pi * r * r * (x + y + z)
        + 4 / 3 * math.pi * r**3
    )
    return w.solid(name, faces, **more), volume


def bead(w: Writer, name, r, a, tilt=(0, 0, 1), **more):
    """A ball of radius r with a hole of radius a right through it, along z."""
    half = math.sqrt(r * r - a * a)
    z = (0, 0, 1)
    low, high = w.ring((0, 0, -half), z, a), w.ring((0, 0, half), z, a)
    hole = lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), z)}, {a:.18f} )")  # noqa: E731
    faces = w.tube(low, high, hole, False)
    s = w.add(f"SPHERICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), unit(tilt))}, {r:.18f} )")
    loops = [w.loop(*low[0]), w.loop(*[-e for e in reversed(high[0])])]
    faces.append(w.face(s, loops, True))
    return w.solid(name, faces, **more), math.pi * (2 * half) ** 3 / 6


def gripper(full="halves", swap=False, own_rep=False, schema="AUTOMOTIVE_DESIGN"):
    """A plate in mm, a shaft drawn in inches, a lever used twice, once two assemblies down
    through one drawn in inches. Returns the text and each part's exact volume in mm3."""
    w = Writer(schema, full)
    k = 1 / 25.4
    base, v1 = plate(
        w,
        "base plate",
        (120, 60, 10),
        [(20, 30, 4.05), (90, 30, 4.05), (55, 12, 2.5)],
        colour=(0.79, 0.82, 0.93),
        own_rep=own_rep,
    )
    pin, v2 = shaft(
        w, "shaft", 4 * k, 7 * k, 25 * k, 5 * k, 0.8 * k, 0.5 * k, unit_name="inch", own_rep=own_rep
    )
    arm, v3 = lever(w, "lever", 50, 9, 4.1, 3.0, 6, own_rep=own_rep)
    knob, v4 = ball_end(w, "ball", 6, 2.95, 14)
    top, v5 = wave(w, "cover", 40, 20, [6, 12, 2, 9], own_rep=own_rep)
    inner = w.assembly(
        "arm with ball",
        [
            (arm, V((0, 0, 0)), (0, 0, 1), (1, 0, 0)),
            (knob, V((50 * k, 0, 0)), (0, 0, -1), (1, 0, 0)),
        ],
        "inch",
        swap,
    )
    turn = (math.cos(math.radians(30)), math.sin(math.radians(30)), 0)
    side = w.assembly("side", [(inner, V((5, 0, 0)), (0, 0, 1), turn)], "mm", swap)
    w.assembly("gripper", [
        (base, V((0, 0, 0)), (0, 0, 1), (1, 0, 0)),
        (pin, V((20, 30, -9)), (0, 0, 1), (1, 0, 0)),
        (pin, V((90, 30, -9)), (0, 0, 1), (0, 1, 0)),
        (arm, V((20, 30, 10)), (0, 0, 1), (0, 1, 0)),
        (side, V((85, 30, 10)), (0, 0, 1), (1, 0, 0)),
        (top, V((0, 70, 0)), (0, 0, 1), (1, 0, 0)),
    ], "mm", swap)  # fmt: skip
    return w.text(), {"base plate": v1, "shaft": v2 * 25.4**3, "lever": v3, "ball": v4, "cover": v5}


def block_faces_but_top(w: Writer, a, b, h):
    """(the other five faces of a block from (0,0,0), the loop of its top)."""
    faces = box_faces(w, (0, 0, 0), (a, b, h))
    top = faces.pop()
    bound = int(w.lines[top - 1].split("( #")[1].split(" )")[0])
    loop = int(w.lines[bound - 1].split("#")[1].split(",")[0])
    return faces, loop


def dimple(w: Writer, name, r, style="caps", **more):
    """A block with half a ball hollowed out of its top: a face that looks inwards."""
    a, h = 4 * r, 2 * r
    faces, top = block_faces_but_top(w, a, a, h)
    c = V((2 * r, 2 * r, h))
    surface = lambda: w.add(
        f"SPHERICAL_SURFACE ( 'NONE', #{w.place(c, (0, 0, 1), (1, 0, 0))}, {r:.18f} )"
    )
    east, west = w.corner(c + (r, 0, 0)), w.corner(c - (r, 0, 0))
    rim = [w.arc(east, west, c, (0, 0, 1), r), w.arc(west, east, c, (0, 0, 1), r)]
    faces.append(w.plane((0, 0, h), (0, 0, 1), [top, w.loop(*[-e for e in reversed(rim)])]))
    if style == "caps":  # one face: the whole bowl
        faces.append(w.face(surface(), [w.loop(*rim)], False))
    else:  # two quarters met along a half circle under the rim
        under = w.arc(east, west, c, (0, 1, 0), r)  # through the bottom
        faces.append(w.face(surface(), [w.loop(rim[0], -under)], False))
        faces.append(w.face(surface(), [w.loop(under, rim[1])], False))
    return w.solid(name, faces, **more), a * a * h - 2 / 3 * math.pi * r**3


def countersunk(w: Writer, name, r, deep, **more):
    """A block with a countersink of 90 degrees ending in a hole of radius r right through."""
    a, h = 6 * r, 3 * r
    z = (0, 0, 1)
    square = [(0, 0), (a, 0), (a, a), (0, a)]
    p = [w.corner((x, y, level)) for level in (0, h) for x, y in square]
    low = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    top = [w.line(p[4 + i], p[4 + (i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], p[i + 4]) for i in range(4)]
    faces = [
        w.plane(p[i][1], n, [w.loop(low[i], up[(i + 1) % 4], -top[i], -up[i])])
        for i, n in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])
    ]
    x, y = 3 * r, 3 * r
    rings = [
        w.ring((x, y, 0), z, r),
        w.ring((x, y, h - deep), z, r),
        w.ring((x, y, h), z, r + deep),
    ]
    bore = lambda: w.add(f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((x, y, 0), z)}, {r:.18f} )")
    sink = lambda: w.add(
        f"CONICAL_SURFACE ( 'NONE', #{w.place((x, y, h - deep), z)}, {r:.18f}, {math.pi / 4:.18f} )"
    )
    faces += w.tube(rings[0], rings[1], bore, False) + w.tube(rings[1], rings[2], sink, False)
    under = [w.loop(*[-e for e in reversed(low)]), w.loop(*rings[0][0])]
    over = [w.loop(*top), w.loop(*[-e for e in reversed(rings[2][0])])]
    faces += [w.plane((0, 0, 0), (0, 0, -1), under), w.plane((0, 0, h), z, over)]
    wide = r + deep
    sunk = math.pi * deep / 3 * (r * r + r * wide + wide * wide) - math.pi * r * r * deep
    return w.solid(name, faces, **more), a * a * h - math.pi * r * r * h - sunk


def wave_turned(w: Writer, name, a, b, heights, **more):
    """The block with a free-form top, its surface written facing into the block."""
    d, volume = wave(w, name, a, b, heights, **more)
    i = next(i for i, t in enumerate(w.lines) if t.startswith("B_SPLINE_SURFACE_WITH_KNOTS"))
    head, rows = w.lines[i].split(", 3, 1, ( ", 1)
    net, tail = rows.split(" ), .UNSPECIFIED.", 1)
    turned = ", ".join(reversed([r + ")" for r in net.rstrip(")").split("), ")]))
    w.lines[i] = f"{head}, 3, 1, ( {turned} ), .UNSPECIFIED.{tail}"
    face = next(
        j for j, t in enumerate(w.lines) if t.startswith("ADVANCED_FACE") and f"#{i + 1}, .T." in t
    )
    w.lines[face] = w.lines[face].replace(f"#{i + 1}, .T.", f"#{i + 1}, .F.")
    return d, volume


# ---- shapes that once were read wrongly ---------------------------------------------------


def cut_ball(w: Writer, name, big, tilt, top=None, bottom=None, hole=None, **more):
    """A ball about the origin with flats at z = `top` and z = -`bottom`, or with a hole through
    it along z that leaves it `hole` high each way. The ball's own frame leans along `tilt`."""
    surface = w.add(f"SPHERICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), unit(tilt))}, {big:.18f} )")
    cap = lambda h: math.pi * (big - h) ** 2 * (2 * big + h) / 3  # noqa: E731
    volume = 4 / 3 * math.pi * big**3
    faces, loops = [], []
    if hole:
        r = math.sqrt(big**2 - hole**2)
        low, high = w.ring((0, 0, -hole), (0, 0, 1), r), w.ring((0, 0, hole), (0, 0, 1), r)
        axis = lambda: w.add(  # noqa: E731
            f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), (0, 0, 1), (1, 0, 0))}, {r:.18f} )"
        )
        faces += w.tube(low, high, axis, False)
        loops = [w.loop(*[-e for e in reversed(high[0])]), w.loop(*low[0])]
        volume = 4 / 3 * math.pi * hole**3
    else:
        for h, way in ((top, 1), (bottom, -1)):
            if h is None:
                continue
            edges = w.ring((0, 0, way * h), (0, 0, 1), math.sqrt(big**2 - h**2))[0]
            back = [-e for e in reversed(edges)]
            faces.append(
                w.plane((0, 0, way * h), (0, 0, way), [w.loop(*(edges if way > 0 else back))])
            )
            loops.append(w.loop(*(back if way > 0 else edges)))
            volume -= cap(h)
    faces.append(w.face(surface, loops, True))
    return w.solid(name, faces, **more), volume


def slotted_tube(w: Writer, name, count, rows=1, phase=0.3, shift=0.0, **more):
    """A tube with `rows` rings of `count` windows each; `shift` turns every other ring by that
    share of a pitch, so that no straight line along the tube misses them all."""
    big, small, high = 20.0, 18.0, 60.0
    at = lambda r, t, z: (r * math.cos(t), r * math.sin(t), z)  # noqa: E731
    up = (0, 0, 1)
    ends = {(r, z): w.ring((0, 0, z), up, r)[0] for r in (big, small) for z in (0.0, high)}
    holes: dict = {big: [], small: []}
    faces = []
    wide = math.pi / count
    tall = high / rows / 2
    for row in range(rows):
        for n in range(count):
            t0 = 2 * math.pi * (n + phase + shift * (row % 2)) / count
            t1, z0 = t0 + wide, high * (row + 0.25) / rows
            z1 = z0 + tall
            marks = [(t0, z0), (t1, z0), (t1, z1), (t0, z1)]
            o = [w.corner(at(big, t, z)) for t, z in marks]
            i = [w.corner(at(small, t, z)) for t, z in marks]
            arc = lambda c, a, b, z, r: w.arc(c[a], c[b], (0, 0, z), up, r)  # noqa: E731
            ao0, ao1 = arc(o, 0, 1, z0, big), arc(o, 3, 2, z1, big)
            ai0, ai1 = arc(i, 0, 1, z0, small), arc(i, 3, 2, z1, small)
            uo0, uo1 = w.line(o[0], o[3]), w.line(o[1], o[2])
            ui0, ui1 = w.line(i[0], i[3]), w.line(i[1], i[2])
            k = [w.line(i[j], o[j]) for j in range(4)]
            holes[big].append(w.loop(uo0, ao1, -uo1, -ao0))
            holes[small].append(w.loop(ai0, ui1, -ai1, -ui0))
            side = lambda t, way: (-way * math.sin(t), way * math.cos(t), 0)  # noqa: E731
            faces += [
                w.plane((0, 0, z0), (0, 0, 1), [w.loop(k[0], ao0, -k[1], -ai0)]),
                w.plane((0, 0, z1), (0, 0, -1), [w.loop(ai1, k[2], -ao1, -k[3])]),
                w.plane(at(small, t0, z0), side(t0, 1), [w.loop(ui0, k[3], -uo0, -k[0])]),
                w.plane(at(small, t1, z0), side(t1, -1), [w.loop(k[1], uo1, -k[2], -ui1)]),
            ]
    back = lambda edges: [-e for e in reversed(edges)]  # noqa: E731
    for r, outward in ((big, True), (small, False)):
        surface = w.add(
            f"CYLINDRICAL_SURFACE ( 'NONE', #{w.place((0, 0, 0), up, (1, 0, 0))}, {r:.18f} )"
        )
        low, top = ends[r, 0.0], ends[r, high]
        rim = [w.loop(*(low if outward else back(low))), w.loop(*(back(top) if outward else top))]
        faces.append(w.face(surface, rim + holes[r], outward))
    for z, way in ((0.0, -1), (high, 1)):
        outer, inner = ends[big, z], ends[small, z]
        outer, inner = (outer, back(inner)) if way > 0 else (back(outer), inner)
        faces.append(w.plane((0, 0, z), (0, 0, way), [w.loop(*outer), w.loop(*inner)]))
    volume = (
        math.pi * (big**2 - small**2) * high - count * rows * wide / 2 * (big**2 - small**2) * tall
    )
    return w.solid(name, faces, **more), volume


def bumpy_plate(w: Writer, name, seed, poles=15, side=60.0, thick=4.0, **more):
    """A square plate whose top is one spline face with bumps of several sizes."""
    random = np.random.default_rng(seed)
    degree = 2
    knots = list(np.linspace(0, 1, poles - degree + 1))
    every = [0] * degree + knots + [1] * degree
    mults = [degree + 1] + [1] * (len(knots) - 2) + [degree + 1]
    xs = [side * (every[i + 1] + every[i + 2]) / 2 for i in range(poles)]  # x runs evenly with u
    share = np.array([(every[i + degree + 1] - every[i]) / (degree + 1) for i in range(poles)])
    z = np.full((poles, poles), thick)
    for _ in range(9):
        i, j = random.integers(2, poles - 2, 2)
        z[i, j] += random.uniform(2, 14)
    net = [[(xs[i], xs[j], z[i, j]) for j in range(poles)] for i in range(poles)]
    top = spline_surface(w, net, (degree, degree), (mults, mults), (knots, knots))
    corners = [(0, 0), (side, 0), (side, side), (0, side)]
    p = [w.corner((x, y, 0)) for x, y in corners]
    q = [w.corner((x, y, thick)) for x, y in corners]
    low = [w.line(p[i], p[(i + 1) % 4]) for i in range(4)]
    high = [w.line(q[i], q[(i + 1) % 4]) for i in range(4)]
    up = [w.line(p[i], q[i]) for i in range(4)]
    faces = [
        w.plane(p[i][1], n, [w.loop(low[i], up[(i + 1) % 4], -high[i], -up[i])])
        for i, n in enumerate([(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)])
    ]
    faces.append(w.plane((0, 0, 0), (0, 0, -1), [w.loop(*[-e for e in reversed(low)])]))
    faces.append(w.face(top, [w.loop(*high)], True))
    return w.solid(name, faces, **more), side**2 * float(share @ z @ share)
