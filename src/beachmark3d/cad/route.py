"""A way across a face that goes round a surface, between the holes in it.

A face that goes right round is laid flat by cutting it open. Where no straight cut misses
every hole, the cut is led between them over a grid of small cells.
"""

from __future__ import annotations

import numpy as np

COLUMNS, ROWS = 360, 240


def route(loops, period, one, two, pole=None, wrap=None):
    """(i, j, corners): a way from point i of `one` to point j of `two`, or to the line at
    `pole` (j is then None), through none of `loops`. Every point is (along, across); `along`
    repeats every `period`, and `across` every `wrap`, if given. None if there is no way."""
    everything = np.vstack([np.array(loop, float) for loop in loops])
    low, high = float(everything[:, 1].min()), float(everything[:, 1].max())
    if pole is not None:
        low, high = min(low, pole), max(high, pole)
    if not high > low:
        return None
    cell = np.array([period / COLUMNS, (high - low) / (ROWS - 1)])

    def cells(p):
        c = np.floor((p[:, 0]) / cell[0]).astype(int) % COLUMNS
        r = np.clip(np.round((p[:, 1] - low) / cell[1]).astype(int), 0, ROWS - 1)
        return c, r

    blocked = np.zeros((COLUMNS, ROWS), bool)
    for loop in loops:
        a = np.array(loop, float)
        # A loop that goes round ends a whole turn from where it began.
        turns = np.round((a[0, 0] - a[-1, 0]) / period)
        b = np.roll(a, -1, axis=0)
        b[-1, 0] -= turns * period
        d = b - a
        many = np.ceil(2 * np.abs(d / cell).max(1)).clip(1, 5000).astype(int)
        for n in np.unique(many):
            chosen = many == n
            t = np.linspace(0, 1, n + 1)[None, :, None]
            blocked[cells((a[chosen, None] + t * d[chosen, None]).reshape(-1, 2))] = True
        if not turns:  # a hole: its inside too
            count = np.zeros((COLUMNS, ROWS + 1), int)
            for (ax, ay), (bx, by) in zip(a, b, strict=True):
                lo, hi = sorted((ax, bx))
                first = int(np.ceil(lo / cell[0] - 0.5))
                last = int(np.ceil(hi / cell[0] - 0.5))
                for c in range(first, last):
                    x = (c + 0.5) * cell[0]
                    y = ay + (x - ax) / (bx - ax) * (by - ay)
                    r = int(np.clip(np.ceil((y - low) / cell[1]), 0, ROWS))
                    count[c % COLUMNS, r] += 1
            blocked |= np.cumsum(count[:, :ROWS], axis=1) % 2 == 1

    def beside(points, towards):
        """The first open cell next to each point, on the side of `towards`."""
        out = {}
        c, r = cells(points)
        for n in range(len(points)):
            for step in range(1, 5):
                at = r[n] + towards * step
                if 0 <= at < ROWS and not blocked[c[n], at]:
                    out.setdefault((int(c[n]), int(at)), n)
                    break
        return out

    a = np.array(one, float)
    if pole is not None:
        ahead = 1 if pole > a[:, 1].mean() else -1
        goal = {(c, ROWS - 1 if ahead > 0 else 0): None for c in range(COLUMNS)}
    else:
        b = np.array(two, float)
        ahead = 1 if b[:, 1].mean() > a[:, 1].mean() else -1
        goal = beside(b, -ahead)
    start = beside(a, ahead)
    came = dict.fromkeys(start)
    open_ = (~blocked).tolist()
    ring, found = list(start), None
    while ring and found is None:
        after = []
        for at in ring:
            if at in goal:
                found = at
                break
            c, r = at
            for near in (
                (c, r + ahead),
                ((c + 1) % COLUMNS, r),
                ((c - 1) % COLUMNS, r),
                (c, r - ahead),
            ):
                if 0 <= near[1] < ROWS and near not in came and open_[near[0]][near[1]]:
                    came[near] = at
                    after.append(near)
        ring = after
    if found is None:
        return None
    way = [found]
    while came[way[-1]] is not None:
        way.append(came[way[-1]])
    way.reverse()
    i, j = start[way[0]], goal[found]
    # The cells as points, with no jump of a period from one to the next.
    points = [np.array(one[i], float)]
    for c, r in way:
        x = (c + 0.5) * cell[0]
        x += period * np.round((points[-1][0] - x) / period)
        points.append(np.array([x, low + r * cell[1]]))
    if j is not None:
        end = np.array(two[j], float)
        end[0] += period * np.round((points[-1][0] - end[0]) / period)
    else:
        end = np.array([points[-1][0], pole])
    points.append(end)

    def clear(p, q):
        many = int(np.ceil(3 * np.abs((q - p) / cell).max())) + 1
        return not blocked[cells(p + np.linspace(0, 1, many + 1)[1:-1, None] * (q - p))].any()

    straight, n = [points[0]], 0
    while n < len(points) - 1:
        reach = 1
        while n + 2 * reach < len(points) and clear(points[n], points[n + 2 * reach]):
            reach *= 2
        far = min(n + reach, len(points) - 1)
        while far < len(points) - 1 and clear(points[n], points[far + 1]):
            far += 1
        straight.append(points[far])
        n = far
    return i, j, [p.tolist() for p in straight]
