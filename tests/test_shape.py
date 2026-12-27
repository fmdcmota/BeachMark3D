import json
import math
import struct
from pathlib import Path

import numpy as np
import pytest

from beachmark3d.partdown.shape import read_shape

DESIGNS = Path(__file__).parent / "designs"


# A small evaluator of the tree, so that positions can be checked without a kernel.


def area(points):
    p = np.array(points)
    q = np.roll(p, -1, axis=0)
    return abs(float(np.sum(p[:, 0] * q[:, 1] - q[:, 0] * p[:, 1]))) / 2


def in_loop(points, q):
    hit = False
    for a, b in zip(points, points[1:] + points[:1], strict=True):
        if (a[1] > q[1]) != (b[1] > q[1]):
            hit ^= q[0] < a[0] + (b[0] - a[0]) * (q[1] - a[1]) / (b[1] - a[1])
    return hit


def turn(degrees):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return np.array([[c, -s], [s, c]])


def inside2(r, q):
    op = r["op"]
    if op == "circle":
        return math.dist(q, r["at"]) <= r["r"]
    if op == "polygon":
        return in_loop(r["points"], q)
    if op == "union":
        return any(inside2(x, q) for x in r["of"])
    if op == "intersect":
        return all(inside2(x, q) for x in r["of"])
    if op == "cut":
        return inside2(r["of"][0], q) and not any(inside2(x, q) for x in r["of"][1:])
    places = r["places"] if op == "repeat" else [[*r["at"], r["turn"]]]
    return any(inside2(r["of"], turn(-t) @ (np.array(q) - [x, y])) for x, y, t in places)


def local(frame, p):
    m = np.array(frame).reshape(3, 4)
    return m[:, :3].T @ (p - m[:, 3])


def inside_loft(node, p):
    sections = node["sections"]
    pairs = list(zip(sections[:-1], sections[1:], strict=True))
    if node.get("closed"):
        pairs.append((sections[-1], sections[0]))
    for a, b in pairs:
        za, zb = local(a["frame"], p)[2], local(b["frame"], p)[2]
        if za * zb > 0 or za == zb:
            continue
        t = za / (za - zb)
        ma, mb = np.array(a["frame"]).reshape(3, 4), np.array(b["frame"]).reshape(3, 4)
        ends = [
            [m[:, :3] @ [*u, 0] + m[:, 3] for u in s["loops"][0]] for m, s in ((ma, a), (mb, b))
        ]
        # Compare across the direction of travel, so that mitred ends are handled.
        along = np.mean(ends[1], axis=0) - np.mean(ends[0], axis=0)
        across = np.linalg.svd(along.reshape(1, 3))[2][1:]
        q = across @ p
        loops = []
        for la, lb in zip(a["loops"], b["loops"], strict=True):
            here = [
                (1 - t) * (ma[:, :3] @ [*u, 0] + ma[:, 3]) + t * (mb[:, :3] @ [*v, 0] + mb[:, 3])
                for u, v in zip(la, lb, strict=True)
            ]
            loops.append([(across @ x).tolist() for x in here])
        if in_loop(loops[0], q) and not any(in_loop(h, q) for h in loops[1:]):
            return True
    return False


def inside(node, p):
    p = np.asarray(p, float)
    op = node["op"]
    if op == "extrude":
        x, y, z = local(node["frame"], p)
        s = 1 + (node.get("scale", 1) - 1) * z / node["height"]
        return 0 <= z <= node["height"] and inside2(node["region"], (x / s, y / s))
    if op == "revolve":
        x, y, z = local(node["frame"], p)
        angle = math.degrees(math.atan2(y, x)) % 360
        return angle <= node["angle"] and inside2(node["region"], (math.hypot(x, y), z))
    if op == "loft":
        return inside_loft(node, p)
    if op == "union":
        return any(inside(n, p) for n in node["of"])
    if op == "intersect":
        return all(inside(n, p) for n in node["of"])
    if op == "cut":
        return inside(node["of"][0], p) and not any(inside(n, p) for n in node["of"][1:])
    if op == "place":
        return inside(node["of"], local(node["frame"], p))
    if op == "repeat":
        return any(inside(node["of"], local(f, p)) for f in node["frames"])
    assert op == "mirror"
    n = np.array(node["normal"])
    return inside(node["of"], p - 2 * (n @ p - node["offset"]) * n)


def make(tmp_path, body, name="part.part"):
    path = tmp_path / name
    path.write_text(f'partdown 2\npart "test" {{\n{body}\n}}\n', encoding="utf-8")
    return path


def shape(tmp_path, body):
    return read_shape(make(tmp_path, body))


def solid(tmp_path, body):
    made = shape(tmp_path, body)
    assert made.complete, made.gaps
    json.dumps(made.tree, allow_nan=False)
    return made


def checks(made, filled, empty):
    for p in filled:
        assert inside(made.tree, p), f"{p} should be material"
    for p in empty:
        assert not inside(made.tree, p), f"{p} should be empty"


def round_surfaces(made):
    """(radius, hole, two end points) of each cylinder, in mm."""
    out = []
    for c in made.cylinders:
        ends = sorted(
            tuple(np.round((c.origin + c.axis * t) * 1000, 3) + 0.0) for t in (c.start, c.end)
        )
        out.append((round(c.radius * 1000, 3), c.hole, ends))
    return sorted(out, key=str)


def test_plate_with_regions(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy {
          bar = rect(20, 10)
          big = circle(r: 4, center: [10, 0])
          small = circle(d: 2, center: [-5, 0])
          outline = bar + big - small
        }
        plate = extrude(s, 3)
        """,
    )
    checks(made, [(0, 0, 1), (13, 0, 1), (-9, 4, 2.9)], [(-5, 0, 1), (13, 4, 1), (0, 0, 3.1)])
    # The boss is a shaft; the drilled circle is a hole; both run 0 to 3 mm in z.
    assert round_surfaces(made) == [
        (1.0, True, [(-5, 0, 0), (-5, 0, 3)]),
        (4.0, False, [(10, 0, 0), (10, 0, 3)]),
    ]
    assert made.tree["id"] == "plate" and made.tree["line"] == 10


def test_cut_depths(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy { b = rect(40, 20) }
        block = extrude(s, 10)
        sketch a on xy(10) { c = circle(d: 4, center: [-15, 0]) }
        blind = cut(a, depth: 3)
        sketch b on xy(4) { c = circle(d: 4, center: [-5, 0]) }
        through = cut(b)
        sketch d on xy(10) { c = circle(d: 4, center: [5, 0]) }
        buried = cut(d, depth: 2, from: 3)
        sketch e on xy(5) { c = circle(d: 4, center: [15, 0]) }
        middle = cut(e, depth: 4, both: true)
        """,
    )
    # blind z 7..10, through all, buried z 5..7, middle z 3..7
    checks(
        made,
        [(-15, 0, 6.5), (5, 0, 8), (5, 0, 4), (15, 0, 8), (15, 0, 2)],
        [(-15, 0, 8), (-5, 0, 0.5), (-5, 0, 9.5), (5, 0, 6), (15, 0, 4), (15, 0, 6)],
    )
    spans = {round(c.origin[0] * 1000): c for c in made.cylinders}
    assert all(c.hole for c in spans.values())
    for x, low, high in ((-15, 7, 10), (-5, 0, 10), (5, 5, 7), (15, 3, 7)):
        ends = sorted(
            spans[x].origin[2] + spans[x].axis[2] * np.array([spans[x].start, spans[x].end])
        )
        np.testing.assert_allclose(ends, [low / 1000, high / 1000])


def test_faces(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy { b = rect(20, 10) }
        block = extrude(s, 8)
        sketch t on block.top { c = circle(d: 2, center: [6, 2]) }
        on_top = extrude(t, 1)
        sketch u on block.bottom { c = circle(d: 2, center: [6, 2]) }
        under = extrude(u, 1)
        sketch f on block.front { c = circle(d: 2, center: [3, 5]) }
        front = extrude(f, 1)
        sketch k on block.back { c = circle(d: 2, center: [3, 5]) }
        back = extrude(k, 1)
        sketch r on block.right { c = circle(d: 2, center: [2, 6]) }
        right = extrude(r, 1)
        sketch l on block.left { c = circle(d: 2, center: [2, 6]) }
        left = extrude(l, 1)
        sketch p on block.top { c = rect(4, 4, center: [-5, 0]) }
        pocket = cut(p, depth: 3)
        sketch q on pocket.floor { c = circle(d: 2, center: [-5, 0]) }
        boss = extrude(q, 1)
        """,
    )
    # Bottom reverses local y; back and left reverse local x.
    checks(
        made,
        [(6, 2, 8.5), (6, -2, -0.5), (3, -5.5, 5), (-3, 5.5, 5), (10.5, 2, 6), (-10.5, -2, 6)],
        [(6, -2, 8.5), (6, 2, -0.5), (-3, -5.5, 5), (3, 5.5, 5)],
    )
    checks(made, [(-5, 0, 5.5), (-5, 0, 4)], [(-6.5, 0, 6), (-5, 0, 6.5)])


def test_named_and_placed_planes(tmp_path):
    made = solid(
        tmp_path,
        """
        frame slope = place(origin: [10, 0, 0], z: [1, 0, 1], x: [0, 1, 0])
        sketch s on slope { r = rect(4, 6) }
        block = extrude(s, 2)
        sketch t on place(origin: [0, 0, 20], z: [1, 0, 0]) { c = circle(d: 4) }
        rod = extrude(t, 5)
        """,
    )
    half = math.sqrt(0.5)
    checks(
        made, [(10 + half, 0, half), (10 + half, 1.9, half), (4, 0, 21)], [(9, 0, 0), (-1, 0, 20)]
    )


def test_revolved_hub_and_groove(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xz { wall = rect(4, 10, center: [5, 5]) }
        hub = revolve(s, axis: y)
        sketch g on xz { slot = rect(2, 2, center: [7, 5]) }
        groove = cut(g, axis: y, angle: 180 deg)
        """,
    )
    # A positive turn about local y goes from +x towards the sketch normal, which is -y.
    checks(
        made,
        [(5, 0, 1), (0, -5, 9), (-6.5, 0, 1), (0, 6.5, 5)],
        [(0, 0, 5), (7.5, 0, 1), (0, -6.5, 5)],
    )
    surfaces = round_surfaces(made)
    assert (3.0, True, [(0, 0, 0), (0, 0, 10)]) in surfaces
    assert (7.0, False, [(0, 0, 0), (0, 0, 10)]) in surfaces
    assert (6.0, False, [(0, 0, 4), (0, 0, 6)]) in surfaces  # bottom of the groove


def test_partial_turn_about_x(tmp_path):
    made = solid(tmp_path, "sketch s on xy { r = rect(4, 2, center: [0, 5]) }\n"
                           "a = revolve(s, axis: x, angle: 90 deg)")  # fmt: skip
    checks(made, [(0, 5, 0.1), (0, 0.1, 5), (1.9, 3.6, 3.6)], [(0, -5, 0.1), (2.1, 3.6, 3.6)])


def test_holes(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy { b = rect(40, 30) }
        plate = extrude(s, 10)
        a = hole(plate.top, at: ring(center: [0, 0], d: 16, count: 4), d: 2)
        b = hole(plate.top, at: [-15, 0], d: 3, counterbore_d: 6, counterbore_depth: 4)
        c = hole(plate.bottom, at: [15, 0], d: 3, depth: 5, countersink_d: 7)
        d = hole(plate.top, at: grid(center: [0, 0], count: [2, 2], step: [30, 20]), thread: "M4")
        """,
    )
    checks(
        made,
        [(15, 0, 6), (-15, 2.5, 5), (17.9, 0, 1), (0, 0, 5)],
        [(8, 0, 5), (0, -8, 5), (-15, 2.5, 7), (15, 0, 4), (17.8, 0, 0.5), (15, 10, 5)],
    )
    surfaces = round_surfaces(made)
    assert len(surfaces) == 4 + 2 + 1 + 4 and all(hole for _, hole, _ in surfaces)
    assert (1.5, True, [(15, 0, 0), (15, 0, 5)]) in surfaces  # blind, from below
    assert (3.0, True, [(-15, 0, 6), (-15, 0, 10)]) in surfaces
    assert (1.65, True, [(15, 10, 0), (15, 10, 10)]) in surfaces  # M4 tapping drill, 3.3


def test_copies(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy { b = rect(40, 40) }
        plate = extrude(s, 4)
        sketch p on xy(4) { c = circle(d: 2, center: [12, 3]) }
        pin = extrude(p, 5)
        row = repeat(pin, count: 3, by: [0, 4, 0])
        other = mirror(row, across: yz)
        sketch h on xy(4) { c = circle(d: 3, center: [6, 0]) }
        port = cut(h)
        ports = spin(port, count: 4)
        """,
    )
    checks(
        made,
        [(12, 3, 8), (12, 7, 8), (12, 11, 8), (-12, 3, 8), (-12, 11, 8)],
        [(12, 15, 8), (6, 0, 2), (0, 6, 2), (-6, 0, 2), (0, -6, 2)],
    )
    surfaces = round_surfaces(made)
    assert sum(1 for r, hole, _ in surfaces if r == 1 and not hole) == 6
    assert sum(1 for r, hole, _ in surfaces if r == 1.5 and hole) == 4
    assert (1.5, True, [(0, -6, 0), (0, -6, 4)]) in surfaces


def test_tube_sweep_and_helix(tmp_path):
    made = solid(
        tmp_path,
        """
        pipe = tube(along: [[0, 0, 0], [20, 0, 0], [20, 15, 0]], d: 6, wall: 1, bend: 5)
        sketch s on xy(30) { bar = rect(4, 2) }
        rail = sweep(s, along: [[0, 0, 30], [0, 0, 40], [12, 0, 40]])
        coil = tube(along: helix(d: 10, pitch: 4, turns: 2, about: place(origin: [50, 0, 0])), d: 1)
        """,
    )
    # The bend of radius 5 is centred at (15, 5); its middle is 45 degrees round.
    mid = 15 + 7.5 * math.sqrt(0.5), 5 - 7.5 * math.sqrt(0.5)
    checks(
        made, [(10, 2.5, 0), (20, 10, 2.5), (*mid, 0)], [(10, 0, 0), (21.5, -1.5, 0), (10, 3.5, 0)]
    )
    checks(made, [(1.9, 0.9, 35), (0.5, 0.9, 39), (8, 0.9, 41.9)], [(0, 1.1, 35), (8, 0, 42.1)])
    checks(made, [(55, 0, 0.1), (45, 0, 2), (55, 0, 4)], [(55, 0, 2), (50, 0, 0)])


def test_straight_tube_is_measured(tmp_path):
    made = solid(tmp_path, "pipe = tube(along: [[1, 2, 0], [1, 2, 7]], d: 6, wall: 1)")
    assert round_surfaces(made) == [
        (2.0, True, [(1, 2, 0), (1, 2, 7)]),
        (3.0, False, [(1, 2, 0), (1, 2, 7)]),
    ]


def test_loft_and_draft(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch a on xy { r = rect(10, 10) }
        sketch b on xy(10) { r = rect(4, 4) }
        cone = loft([a, b])
        sketch c on xy(20) { r = rect(10, 10, center: [30, 0]) }
        wedge = extrude(c, 5, draft: 45 deg)
        sketch d on xy(20) { r = rect(10, 10, center: [-30, 0]) }
        under = extrude(d, 4, down: true, draft: 45 deg)
        """,
    )
    # Half width at z=5 of the loft is (5+2)/2 = 3.5.
    checks(made, [(3.4, 0, 5), (30, 0, 24.9), (-30, 0, 16.1)], [(3.6, 0, 5)])
    # 45 degrees draft narrows each side by the distance travelled.
    checks(made, [(33.9, 0, 21), (-33.9, 0, 19)], [(34.1, 0, 21), (-34.1, 0, 19), (-32, 0, 16.5)])


def test_gear(tmp_path):
    made = solid(tmp_path, "sketch s on xy { g = gear(20, module: 2) - circle(d: 8) }\n"
                           "wheel = extrude(s, 4)")  # fmt: skip
    outline = made.tree["region"]["of"][0]["points"]
    radii = [math.hypot(*p) for p in outline]
    # Pitch radius 20, so the tip is at 22 and the root at 20 - 2.5.
    assert max(radii) == pytest.approx(22, abs=1e-4)
    assert min(radii) == pytest.approx(17.5, abs=1e-4)
    # A tooth is half a pitch thick on the pitch circle: 4.5 degrees either side of its middle.
    for angle, filled in ((4.4, True), (4.6, False), (18 - 4.4, True)):
        p = 20 * math.cos(math.radians(angle)), 20 * math.sin(math.radians(angle)), 2
        assert inside(made.tree, p) == filled
    # Twenty teeth fill about half of the ring between root and tip.
    assert math.pi * 17.5**2 < area(outline) < math.pi * 22**2


def extruded_area(tmp_path, outline):
    made = solid(tmp_path, f"sketch s on xy {{ {outline} }}\na = extrude(s, 1)")
    return made.tree["region"]


@pytest.mark.parametrize(
    "outline, expected",
    [
        # half disc of radius 3 on an 8 by 6 rectangle
        ("p = path([0,-3], line([8,-3]), arc([8,3], through: [11,0]), line([0,3]))", 48 + 14.137),
        ("p = path([0,0], line([4,0]), arc([0,4], center: [0,0], way: ccw))", 12.566),
        ("p = path([0,4], arc([4,0], radius: 4, way: cw), line([0,0]))", 12.566),
        # a parabola 4 wide and 3 high
        ("p = spline([[-2,0], [0,3], [2,0]])", 8),
        ("p = ellipse(10, 6)", math.pi * 15),
        # flats 12 apart
        ("p = ngon(6, across: 12)", 124.708),
        ("p = rect(12, 8, corner: 2)", 96 - (4 - math.pi) * 4),
        ("p = round(rect(12, 8), 1)", 96 - (4 - math.pi)),
        ("p = polygon([[0,0], [6,0], [0,4]])", 12),
    ],
)
def test_outline_areas(tmp_path, outline, expected):
    region = extruded_area(tmp_path, outline)
    assert area(region["points"]) == pytest.approx(expected, rel=0.01)


def test_slot_stroke_and_moves(tmp_path):
    region = extruded_area(tmp_path, "p = slot(from: [0,0], to: [10,0], width: 4, end_width: 2)")
    assert inside2(region, (-1.9, 0)) and inside2(region, (10.9, 0))
    assert not inside2(region, (11.1, 0)) and not inside2(region, (5, 1.6))
    region = extruded_area(tmp_path, "p = stroke([0,0], line([10,0]), line([10,8]), width: 2)")
    assert inside2(region, (5, 0.9)) and inside2(region, (10.9, 5)) and not inside2(region, (5, 2))
    region = extruded_area(
        tmp_path, "p = move(mirror(turn(rect(4,2,center:[3,0]), 90 deg), across: x), by: [1,2])"
    )
    # turned to sit on +y at 3, mirrored to -y, then moved
    assert inside2(region, (1, -1)) and not inside2(region, (1, 5))


def test_patterns_formulas_and_spread(tmp_path):
    made = solid(
        tmp_path,
        """
        let pad = formula(x, w, is: rect(w, w, center: [x, 0]))
        let pts = plot(i, from: 0, to: 2, count: 3, at: [10 * i, 20])
        sketch s on xy {
          two = pad(0, 4) + pad(10, 2)
          dots = repeat(circle(r: 1), at: pts)
          spun = spin(circle(r: 1, center: [0, -10]), count: 4)
          sides = repeat(circle(r: 1), at: mirrored([[30, 5]], across: both))
          field = rect(16, 12, center: [50, 0])
          vents = repeat(circle(r: 0.5), at: spread(field, step: 4, margin: 1, stagger: true))
        }
        a = extrude(s, 1)
        """,
    )
    checks(
        made,
        [(1.9, 0, 0.5), (10.9, 0, 0.5), (20, 20, 0.5), (10, 0, 0.5), (-10, 0, 0.5), (-30, -5, 0.5)],
        [(3, 0, 0.5), (20, 0, 0.5), (50, 6, 0.5)],
    )
    # Rows of 4, 3 and 4 openings in a 16 by 12 field with step 4.
    assert sum(1 for c in made.cylinders if 0.0004 < c.radius < 0.0006) == 11


def test_split_and_clipping(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch s on xy { c = circle(d: 10) }
        rod = extrude(s, 20)
        lower = split(by: xy(2), half: 1)
        upper = cut(above: xy(15))
        side = cut(below: yz(0))
        """,
    )
    checks(made, [(1, 0, 3), (1, 0, 14)], [(1, 0, 1), (1, 0, 16), (-1, 0, 3)])
    assert round_surfaces(made) == [(5.0, False, [(0, 0, 2), (0, 0, 15)])]


def test_named_booleans_and_outside(tmp_path):
    made = solid(
        tmp_path,
        """
        sketch a on xy { r = rect(6, 4) }
        left = extrude(a, 2)
        sketch b on xy { r = rect(6, 4, center: [4, 0]) }
        right = extrude(b, 2)
        common = intersection(left, right)
        sketch k on xy { c = circle(r: 2, center: [2, 0]) }
        keep = cut(k, outside: true)
        """,
    )
    checks(made, [(2, 0, 1), (2.9, 0, 1)], [(0, 0, 1), (4, 0, 1), (1.1, 1.9, 1)])


def test_imports(tmp_path):
    corners = [(0, 0, 0), (6, 0, 0), (0, 6, 0), (0, 0, 6)]
    faces = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
    data = bytes(80) + struct.pack("<I", 4)
    for face in faces:
        data += struct.pack("<12fH", 0, 0, 0, *(v for i in face for v in corners[i]), 0)
    (tmp_path / "tet.stl").write_bytes(data)
    (tmp_path / "pin.part").write_text((DESIGNS / "shape_pin.part").read_text(), encoding="utf-8")
    made = solid(
        tmp_path,
        """
        use thin = part("pin.part", dia: 4)
        stock = import("tet.stl")
        peg = import(thin)
        """,
    )
    mesh, placed = made.tree["of"]
    assert len(mesh["of"]["vertices"]) == 4 and len(mesh["of"]["triangles"]) == 4
    assert inside(placed, (1.9, 0, 10)) and not inside(placed, (2.1, 0, 10))
    assert (2.0, False, [(0, 0, 2), (0, 0, 14)]) in round_surfaces(made)


def test_what_cannot_be_drawn(tmp_path):
    made = shape(
        tmp_path,
        "sketch s on xy { r = rect(10, 10) }\nb = extrude(s, 4)\nc = chamfer(edges(b.top), 1)",
    )
    assert made.complete and made.gaps[0].effect == "drawn with sharp edges"
    made = shape(
        tmp_path,
        "sketch s on xy { r = rect(10, 10) }\nb = extrude(s, 4)\n"
        "h = shell(open: b.top, wall: 1)\nsketch t on h.top { r = circle(d: 2) }\n"
        "p = extrude(t, 1)",
    )
    assert made.tree and not made.complete
    assert made.gaps[0].what == "hollowed walls (shell)" and made.gaps[0].line == 5


@pytest.mark.parametrize(
    "body",
    [
        "sketch s on xy { r = rect(10, -1) }\nb = extrude(s, 4)",
        "b = extrude(nothing, 4)",
        "sketch s on xy { r = rect(10, 10) }\nb = extrude(s, 0)",
        "sketch s on xy { r = repeat(circle(r: 1), at: row(from: [0,0], to: [1,0], count: 1e9)) }\n"
        "b = extrude(s, 4)",
        "let f = formula(x, is: f(x))\nsketch s on xy { r = f(1) }\nb = extrude(s, 4)",
        "b = sculpt([ball([0,0,0], d: 4)], blend: 1, detail: 1)",
        "b = = (",
    ],
)
def test_bad_input_never_raises(tmp_path, body):
    made = shape(tmp_path, body)
    assert made.tree is None and not made.complete and made.gaps


def test_unreadable_file(tmp_path):
    path = tmp_path / "x.part"
    path.write_text("not partdown", encoding="utf-8")
    made = read_shape(path)
    assert made.tree is None and made.gaps


def test_bracket():
    made = read_shape(DESIGNS / "shape_bracket.part", {})
    assert made.complete and made.color == "#3a7bd5"
    assert [g.what for g in made.gaps] == ["rounded edges (fillet)"]
    checks(
        made,
        # plate, wall, plate beside a screw, two pegs on the wall at z = 30
        [(59, 19, 1), (2, 0, 39), (30, 4.5, 2), (14, 0, 30), (14, 12, 30)],
        [(30, 0, 2), (33.5, 0, 4.9), (6, 0, 20), (14, 6, 30), (16, 0, 30)],
    )
    surfaces = round_surfaces(made)
    assert (2.0, True, [(30, 0, 0), (30, 0, 5)]) in surfaces
    assert (3.0, False, [(5, 12, 30), (15, 12, 30)]) in surfaces


def test_internal_ring_gear(tmp_path):
    # Taken out of a disc: teeth reach in to one module inside the pitch circle, gaps out to 1.25.
    made = shape(
        tmp_path,
        "sketch s on xy { r = circle(d: 134) - gear(54, module: 2, inside: true) }\n"
        "b = extrude(s, 8)",
    )
    assert made.complete and not made.gaps
    radii = [math.hypot(x, y) for x, y in _points(made.tree)]
    assert min(radii) == pytest.approx(52, abs=1e-3)
    assert max(radii) == pytest.approx(56.5, abs=1e-3)
    # Used as it stands, it is a ring, and it says that its outer size is not known.
    made = shape(
        tmp_path, "sketch s on xy { r = gear(54, module: 2, inside: true) }\nb = extrude(s, 8)"
    )
    assert not made.complete
    assert made.gaps[0].what == "the outer size of an internal ring gear"
    assert inside(made.tree, (60, 0, 4)) and not inside(made.tree, (30, 0, 4))


def _points(node):
    if isinstance(node, dict):
        yield from node.get("points", [])
        for value in node.values():
            yield from _points(value)
    elif isinstance(node, list):
        for value in node:
            yield from _points(value)


def test_every_edge_of_a_block_is_rounded_or_bevelled(tmp_path):
    for finish in ("fillet(body.edges, r: 2 mm)", "chamfer(edges(body), d: 2 mm)"):
        made = shape(
            tmp_path,
            "sketch s on xy { r = rect(40, 20) }\nbody = extrude(s, 10)\nsoft = " + finish,
        )
        assert made.complete and not made.gaps, finish
        assert inside(made.tree, (0, 0, 5)) and inside(made.tree, (19.9, 0, 5))
        assert not inside(made.tree, (19.9, 9.9, 5)), finish  # the upright edge
        assert not inside(made.tree, (19.9, 0, 9.9)), finish  # and one of the top
    # With a hole already in it, which edges are meant cannot be told, and it says so.
    made = shape(
        tmp_path,
        "sketch s on xy { r = rect(40, 20) - circle(d: 5) }\nbody = extrude(s, 10)\n"
        "soft = fillet(body.edges, r: 2 mm)",
    )
    assert made.gaps[0].effect == "drawn with sharp edges"
