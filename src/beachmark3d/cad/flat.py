"""Triangles of an outline with holes in the plane.

Points are (x, y) tuples and a loop is a list of their numbers. The outline is swept once from
top to bottom and cut into pieces whose two sides only go down, which are then easy to fill:
n log n for any number of holes. `refine` then adds points inside and makes the triangles
well shaped without crossing the outline.
"""

from __future__ import annotations

import math
from bisect import insort

import numpy as np


def turn(a, b, c) -> float:
    """Twice the area of the triangle abc, positive where it runs anticlockwise."""
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def area(points, loop) -> float:
    total, (px, py) = 0.0, points[loop[-1]]
    for i in loop:
        x, y = points[i]
        total += px * y - x * py
        px, py = x, y
    return total / 2


def triangles(points, loops, tick=lambda: None) -> list[tuple[int, int, int]]:
    """Anticlockwise triangles of the outline loops[0] less the holes. ValueError if the
    loops cross."""
    out_of: dict[int, int] = {}  # the next corner, with the inside on the left
    into: dict[int, int] = {}
    for n, loop in enumerate(loops):
        if len(loop) < 3:
            if n == 0:
                raise ValueError("its outline has no area")
            continue
        if (area(points, loop) > 0) != (n == 0):
            loop = loop[::-1]
        for a, b in zip(loop, loop[1:] + loop[:1], strict=True):
            if a in out_of:
                raise ValueError("its outline touches itself")
            out_of[a], into[b] = b, a
    cuts = _cuts(points, out_of, into, tick)
    result: list[tuple[int, int, int]] = []
    for n, piece in enumerate(_pieces(points, out_of, cuts)):
        if not n % 256:
            tick()
        _fill(points, piece, result)
    if len(result) != len(out_of) + 2 * (sum(len(lo) >= 3 for lo in loops) - 1) - 2:
        raise ValueError("its outline crosses itself")
    return result


def _cuts(points, out_of, into, tick) -> list[tuple[int, int]]:
    """The cuts that leave only pieces with two sides going down (de Berg et al.)."""
    order = sorted(out_of, key=lambda i: (-points[i][1], points[i][0]))
    key = {v: n for n, v in enumerate(order)}
    edges: list[int] = []  # edges with the inside to their right, by their first corner, left first
    helper: dict[int, int] = {}
    merge: set[int] = set()
    cuts: list[tuple[int, int]] = []

    def place(p) -> int:
        """How many of the edges lie left of p."""
        low, high = 0, len(edges)
        while low < high:
            mid = (low + high) // 2
            a = edges[mid]
            if turn(points[out_of[a]], points[a], p) < 0:
                low = mid + 1
            else:
                high = mid
        return low

    def join(v, edge):
        if helper[edge] in merge:
            cuts.append((v, helper[edge]))

    def close(v, edge):
        join(v, edge)
        edges.remove(edge)

    def left_of(v) -> int:
        n = place(points[v])
        if not n:
            raise ValueError("a hole lies outside its face")
        return edges[n - 1]

    def open_(v):
        edges.insert(place(points[v]), v)
        helper[v] = v

    for n, v in enumerate(order):
        if not n % 1024:
            tick()
        u, w = into[v], out_of[v]
        above_u, above_w = key[u] < key[v], key[w] < key[v]
        if above_u != above_w:
            if above_u:  # going down: the inside is to the right
                if u not in helper:
                    raise ValueError("its outline crosses itself")
                close(v, u)
                open_(v)
            else:
                e = left_of(v)
                join(v, e)
                helper[e] = v
            continue
        convex = turn(points[u], points[v], points[w]) > 0
        if not above_u:  # both neighbours below
            if not convex:  # a split: cut up to the corner that last saw this stretch
                e = left_of(v)
                cuts.append((v, helper[e]))
                helper[e] = v
            open_(v)
        else:  # both above
            if u not in helper or u not in edges:
                raise ValueError("its outline crosses itself")
            close(v, u)
            if not convex:
                merge.add(v)
                e = left_of(v)
                join(v, e)
                helper[e] = v
    return cuts


def _pieces(points, out_of, cuts):
    if not cuts:
        done: set[int] = set()
        for start in out_of:
            if start not in done:
                piece, v = [], start
                while v not in done:
                    done.add(v)
                    piece.append(v)
                    v = out_of[v]
                yield piece
        return
    ways: dict[int, list[int]] = {v: [w] for v, w in out_of.items()}
    for a, b in cuts:
        ways[a].append(b)
        ways[b].append(a)
    angle = {}
    for v, nexts in ways.items():
        if len(nexts) > 1:
            x, y = points[v]
            angle[v] = sorted((math.atan2(points[w][1] - y, points[w][0] - x), w) for w in nexts)
    used: set[tuple[int, int]] = set()
    for first, nexts in ways.items():
        for second in nexts:
            if (first, second) in used:
                continue
            piece, a, b = [], first, second
            while (a, b) not in used:
                used.add((a, b))
                piece.append(a)
                around = angle.get(b)
                if around is None:
                    c = ways[b][0]
                else:  # the first way clockwise from the way back
                    x, y = points[b]
                    back = math.atan2(points[a][1] - y, points[a][0] - x)
                    c = around[-1][1]
                    for direction, w in around:
                        if direction >= back:
                            break
                        c = w
                    if c == a:
                        others = [w for _, w in around if w != a]
                        c = others[-1] if others else a
                a, b = b, c
            yield piece


def _fill(points, piece, out):
    """Triangles of an anticlockwise piece whose two sides only go down."""
    n = len(piece)
    if n < 3:
        raise ValueError("its outline crosses itself")
    if n == 3:
        out.append(tuple(piece))
        return
    key = [(-points[v][1], points[v][0]) for v in piece]
    top = min(range(n), key=key.__getitem__)
    bottom = max(range(n), key=key.__getitem__)
    # Going on from the top is down the left side.
    left = [(key[i % n], piece[i % n], True) for i in range(top + 1, top + (bottom - top) % n)]
    right = [
        (key[i % n], piece[i % n], False) for i in range(top - 1, top - (top - bottom) % n, -1)
    ]
    run = left
    for item in right:
        insort(run, item)
    stack = [(piece[top], None), (run[0][1], run[0][2])]
    for _, v, side in run[1:]:
        if side != stack[-1][1]:
            for (a, _), (b, _) in zip(stack, stack[1:], strict=False):
                out.append((v, b, a) if side else (v, a, b))
            stack = [stack[-1], (v, side)]
        else:
            last = stack.pop()[0]
            while stack:
                a = stack[-1][0]
                if side:
                    if turn(points[a], points[last], points[v]) <= 0:
                        break
                    out.append((a, last, v))
                elif turn(points[v], points[last], points[a]) <= 0:
                    break
                else:
                    out.append((v, last, a))
                last = stack.pop()[0]
            stack += [(last, side), (v, side)]
    v = piece[bottom]
    side = stack[-1][1]
    for (a, _), (b, _) in zip(stack, stack[1:], strict=False):
        out.append((v, a, b) if side else (v, b, a))


def zipped(points, loop):
    """Triangles of an outline made of one run of points forward in x and one back, such as
    half a cylinder, each reaching no further in x than it must; None for any other outline."""
    n = len(loop)
    if area(points, loop) < 0:
        loop = loop[::-1]
    x = [points[i][0] for i in loop]
    y = [points[i][1] for i in loop]
    left = min(range(n), key=lambda i: (round(x[i], 9), y[i]))  # the lower corner of the left
    right = max(range(n), key=lambda i: (round(x[i], 9), -y[i]))
    low = [(left + i) % n for i in range((right - left) % n + 1)]
    high = [(left - i) % n for i in range((left - right) % n + 1)]
    for run in (low, high):
        for a, b in zip(run, run[1:], strict=False):
            if x[b] < x[a] - 1e-9:
                return None
    out, i, j = [], 0, 0
    while i < len(low) - 1 or j < len(high) - 1:
        a, b = low[i], high[j]
        up = i == len(low) - 1 or (j < len(high) - 1 and x[high[j + 1]] < x[low[i + 1]] - 1e-9)
        c = high[j + 1] if up else low[i + 1]
        if a != b and c not in (a, b):
            if (x[c] - x[a]) * (y[b] - y[a]) - (y[c] - y[a]) * (x[b] - x[a]) <= 1e-12:
                return None
            out.append((loop[a], loop[c], loop[b]))
        i, j = (i, j + 1) if up else (i + 1, j)
    return out if len(out) == n - 2 else None


class Net:
    """Triangles that can take more points and be made Delaunay between them, without ever
    crossing the edges of the outline."""

    def __init__(self, points, tris, loops, tick=lambda: None):
        self.p = list(points)
        self.tick = tick  # called now and then, to stop a long job
        ends = [
            (points[a], points[b])
            for loop in loops
            for a, b in zip(loop, loop[1:] + loop[:1], strict=True)
        ]
        self.sides = np.array(ends, float).reshape(-1, 4).T
        self.fixed = {
            (a, b) if a < b else (b, a)
            for loop in loops
            for a, b in zip(loop, loop[1:] + loop[:1], strict=True)
        }
        self.tris = dict(enumerate(tris))
        self.next = len(tris)
        self.owner = {}
        for i, t in self.tris.items():
            self._own(i, t)

    def _own(self, i, t):
        a, b, c = t
        self.owner[a, b] = self.owner[b, c] = self.owner[c, a] = i

    def _add(self, t):
        self.tris[self.next] = t
        self._own(self.next, t)
        self.next += 1

    def _drop(self, i):
        a, b, c = self.tris.pop(i)
        for edge in ((a, b), (b, c), (c, a)):
            self.owner.pop(edge, None)

    def _inside(self, q):
        """Whether q is within the outline and outside every hole."""
        ax, ay, bx, by = self.sides
        x, y = q
        over = (ay > y) != (by > y)
        ax, ay, bx, by = ax[over], ay[over], bx[over], by[over]
        return np.count_nonzero(ax + (y - ay) / (by - ay) * (bx - ax) > x) % 2 == 1

    def _holder(self, q, near):
        """The triangle that holds q, looked for outwards from `near`; None if there is none."""
        if not self._inside(q):
            return None
        p, seen, ring = self.p, {near}, [near]
        while ring:  # each triangle is looked at once
            self.tick()
            after = []
            for i in ring:
                t = self.tris[i]
                if min(turn(p[t[k]], p[t[k - 2]], q) for k in range(3)) >= -1e-12:
                    return i
                for k in range(3):
                    j = self.owner.get((t[k - 2], t[k]))
                    if j is not None and j not in seen:
                        seen.add(j)
                        after.append(j)
            ring = after
        return None

    def insert(self, q, start):
        """Put q in the triangle that holds it, found by walking from `start`."""
        p, qx, qy = self.p, q[0], q[1]
        i = start if start in self.tris else next(iter(self.tris))
        for _ in range(len(self.tris) + 1):
            t = self.tris[i]
            worst, at = 1e300, 0
            for k in range(3):
                ax, ay = p[t[k]]
                bx, by = p[t[k - 2]]
                side = (bx - ax) * (qy - ay) - (by - ay) * (qx - ax)
                if side < worst:
                    worst, at = side, k
            if worst >= -1e-12:
                break
            j = self.owner.get((t[at - 2], t[at]))
            if j is None:  # the straight way there leaves the outline: it may come back
                i = self._holder(q, i)
                if i is None:
                    return start
                t = self.tris[i]
                at = min(range(3), key=lambda k: turn(p[t[k]], p[t[k - 2]], q))
                worst = turn(p[t[at]], p[t[at - 2]], q)
                break
            i = j
        else:
            return start
        if worst < 1e-9:  # on an edge, whose two triangles become four
            a, b = t[at], t[at - 2]
            j = self.owner.get((b, a))
            if j is None or ((a, b) if a < b else (b, a)) in self.fixed:
                return i
            c, d = (next(x for x in self.tris[k] if x != a and x != b) for k in (i, j))
            if min(math.dist(q, p[x]) for x in (a, b, c, d)) < 1e-6:
                return i
            n = len(p)
            p.append(q)
            self._drop(i)
            self._drop(j)
            around = [(b, c), (c, a), (a, d), (d, b)]
        else:
            n = len(p)
            p.append(q)
            self._drop(i)
            around = [(t[0], t[1]), (t[1], t[2]), (t[2], t[0])]
        for x, y in around:
            self._add((x, y, n))
        self.settle(around)
        return self.next - 1

    def settle(self, edges=None):
        """Flip edges until each pair of triangles is Delaunay."""
        todo = list(self.owner) if edges is None else list(edges)
        owner, tris, p, fixed = self.owner, self.tris, self.p, self.fixed
        # Flipping ends by itself, after at most some n * n / 2 flips; this is above that.
        spent, most = 0, 100 * (len(p) + 10) + 2 * len(p) ** 2
        while todo:
            spent += 1
            if spent > most:
                raise ValueError("its triangles did not settle")
            if not spent % 4096:
                self.tick()
            a, b = todo.pop()
            i, j = owner.get((a, b)), owner.get((b, a))
            if i is None or j is None or ((a, b) if a < b else (b, a)) in fixed:
                continue
            t, u = tris[i], tris[j]
            c = t[0] + t[1] + t[2] - a - b
            d = u[0] + u[1] + u[2] - a - b
            if c == d:
                continue
            (ax, ay), (bx, by), (cx, cy), (dx, dy) = p[a], p[b], p[c], p[d]
            ax, ay, bx, by, cx, cy = ax - dx, ay - dy, bx - dx, by - dy, cx - dx, cy - dy
            sa, sb, sc = ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy
            det = ax * (by * sc - cy * sb) - ay * (bx * sc - cx * sb) + sa * (bx * cy - cx * by)
            if det <= 1e-10 * (sa + sb + sc) ** 2:
                continue
            if turn(p[c], p[a], p[d]) <= 0 or turn(p[d], p[b], p[c]) <= 0:
                continue
            self._drop(i)
            self._drop(j)
            self._add((c, a, d))
            self._add((d, b, c))
            todo += [(a, d), (d, b), (b, c), (c, a)]


def rectangle(points, loop):
    """Triangles of an outline that is a rectangle with many points along its sides: a grid
    about one unit apart inside, stitched to the sides. The most common face that bends both
    ways, and far quicker than adding points one by one.

    Returns (triangles, points made, numbered after those given), or None where the outline is
    not such a rectangle.
    """
    if area(points, loop) < 0:
        loop = loop[::-1]
    xs, ys = [points[i][0] for i in loop], [points[i][1] for i in loop]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    n = len(loop)
    near = 1e-6 * max(x1 - x0, y1 - y0, 1.0)

    def corner(x, y):
        found = [k for k in range(n) if abs(xs[k] - x) <= near and abs(ys[k] - y) <= near]
        return found[0] if len(found) == 1 else None

    corners = [corner(x0, y0), corner(x1, y0), corner(x1, y1), corner(x0, y1)]
    if None in corners:
        return None
    sides = []
    for k, (value, coords) in enumerate(((y0, ys), (x1, xs), (y1, ys), (x0, xs))):
        a, b = corners[k], corners[(k + 1) % 4]
        run = [(a + m) % n for m in range((b - a) % n + 1)]
        along = xs if coords is ys else ys
        sense = 1 if k < 2 else -1
        if any(abs(coords[m] - value) > near for m in run) or any(
            (along[q] - along[p]) * sense < -near for p, q in zip(run, run[1:], strict=False)
        ):
            return None
        sides.append([loop[m] for m in run])
    if sum(len(s) - 1 for s in sides) != n:
        return None
    nx, ny = math.ceil(x1 - x0 - 1e-9) - 1, math.ceil(y1 - y0 - 1e-9) - 1
    if nx < 1 or ny < 1 or nx * ny > 40_000:
        return None
    gx = [x0 + (x1 - x0) * (i + 1) / (nx + 1) for i in range(nx)]
    gy = [y0 + (y1 - y0) * (j + 1) / (ny + 1) for j in range(ny)]
    base = len(points)
    made = [(x, y) for y in gy for x in gx]
    grid = [[base + j * nx + i for i in range(nx)] for j in range(ny)]
    out = []
    for j in range(ny - 1):
        low, high = grid[j], grid[j + 1]
        for i in range(nx - 1):
            out.append((low[i], low[i + 1], high[i + 1]))
            out.append((low[i], high[i + 1], high[i]))
    inner = [grid[0], [row[-1] for row in grid], grid[-1][::-1], [row[0] for row in grid][::-1]]
    every = lambda i: points[i] if i < base else made[i - base]  # noqa: E731
    for k, (outside, inside) in enumerate(zip(sides, inner, strict=True)):
        axis, sense = (0, 1)[k % 2], 1 if k < 2 else -1
        i = j = 0
        while i < len(outside) - 1 or j < len(inside) - 1:
            step = i < len(outside) - 1 and (
                j == len(inside) - 1
                or every(outside[i + 1])[axis] * sense <= every(inside[j + 1])[axis] * sense
            )
            if step:
                out.append((outside[i], outside[i + 1], inside[j]))
                i += 1
            else:
                out.append((outside[i], inside[j + 1], inside[j]))
                j += 1
    return out, made
