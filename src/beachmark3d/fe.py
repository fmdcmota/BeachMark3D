"""Linear elasticity of one solid part, on a grid of box elements cut by its surface.

Lengths in mm, forces in N, stresses in MPa.

The part is given as closed triangles. A grid of boxes is laid over it, and each box is
integrated over the part of it that lies inside the surface, so that a hole or a fillet
keeps its shape and is not turned into steps (a finite cell method). The elements are
eight cornered bricks with the incompatible modes of Wilson and Taylor, which bend as a
beam does with one element through the thickness. The part floats free: its loads are
balanced by the mass of the part itself (inertia relief), so that no support adds a
false stiffness. The equations are solved by conjugate gradients, preconditioned by a
multigrid cycle over coarser grids. `docs/CHECKS.md` gives the tests and the limits.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from . import fe_mesh

SUB = 6  # sample points along each side of a box: 3 parts with 2 Gauss points each
_GAUSS = ((np.arange(3)[:, None] + 0.5 + np.array([-0.5, 0.5]) / np.sqrt(3)) / 3).ravel()
VOID = 1e-3  # stiffness left to the part of a box outside the surface, to keep it solvable
MOST_BOXES = 260_000  # in the grid over the part, empty ones among them
_CORNERS = np.array([[i, j, k] for i in (0, 1) for j in (0, 1) for k in (0, 1)])


class TooFine(ValueError):
    """The grid asked for is too large for the memory to be expected."""


def stiffness(e: float, nu: float) -> np.ndarray:
    """Stress from strain, as [xx yy zz xy yz zx] with engineering shear strains."""
    lame = e * nu / ((1 + nu) * (1 - 2 * nu))
    shear = e / (2 * (1 + nu))
    d = np.zeros((6, 6))
    d[:3, :3] = lame
    d[np.arange(3), np.arange(3)] += 2 * shear
    d[np.arange(3, 6), np.arange(3, 6)] = shear
    return d


_SHEAR = ((3, 0, 1), (4, 1, 2), (5, 2, 0))  # row of B, and the two axes of the shear


def _strain_rows(grad: np.ndarray) -> np.ndarray:
    """(q, n, 3) gradients of n shape functions as the (q, 6, 3n) matrix B."""
    q, n, _ = grad.shape
    b = np.zeros((q, 6, 3 * n))
    for axis in range(3):
        b[:, axis, axis::3] = grad[:, :, axis]
    for row, i, j in _SHEAR:
        b[:, row, i::3] = grad[:, :, j]
        b[:, row, j::3] = grad[:, :, i]
    return b


def _shapes(xi: np.ndarray) -> np.ndarray:
    """(q, 8) trilinear shape functions at (q, 3) places in the unit box."""
    one = np.where(_CORNERS[None] == 1, xi[:, None, :], 1 - xi[:, None, :])
    return one.prod(axis=2)


def _element(xi: np.ndarray, h: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """B of the corners (q, 6, 24) and of the incompatible modes (q, 6, 9)."""
    one = np.where(_CORNERS[None] == 1, xi[:, None, :], 1 - xi[:, None, :])  # (q, 8, 3)
    slope = np.where(_CORNERS == 1, 1.0, -1.0) / h
    grad = np.zeros_like(one)
    for axis in range(3):
        grad[:, :, axis] = slope[:, axis] * np.delete(one, axis, axis=2).prod(axis=2)
    bubble = np.zeros((len(xi), 3, 3))  # modes 4 xi (1 - xi), one along each axis
    for axis in range(3):
        bubble[:, axis, axis] = (4 - 8 * xi[:, axis]) / h[axis]
    return _strain_rows(grad), _strain_rows(bubble)


@dataclass
class _Level:
    """One grid: which boxes are in it, their matrices and their corners."""

    shape: tuple[int, int, int]  # boxes along each axis
    cells: np.ndarray  # (ne, 3)
    nodes: np.ndarray  # (nn, 3) grid places
    edof: np.ndarray  # (ne, 24)
    full: np.ndarray  # indices of the boxes that share the matrix k0
    k0: np.ndarray | None
    cut: np.ndarray  # the other boxes
    k: np.ndarray  # (ncut, 24, 24)

    @property
    def size(self) -> int:
        return 3 * len(self.nodes)

    def apply(self, u: np.ndarray) -> np.ndarray:
        ue = u[self.edof]
        fe = np.empty_like(ue)
        if len(self.full):
            fe[self.full] = ue[self.full] @ self.k0
        for start in range(0, len(self.cut), 4096):
            part = self.cut[start : start + 4096]
            fe[part] = (self.k[start : start + 4096] @ ue[part][:, :, None])[:, :, 0]
        return np.bincount(self.edof.ravel(), fe.ravel(), self.size)

    def matrices(self, which: np.ndarray) -> np.ndarray:
        out = np.empty((len(which), 24, 24))
        at = np.full(len(self.cells), -1)
        at[self.cut] = np.arange(len(self.cut))
        is_cut = at[which] >= 0
        out[is_cut] = self.k[at[which[is_cut]]]
        if self.k0 is not None:
            out[~is_cut] = self.k0
        return out

    def blocks(self) -> np.ndarray:
        """The 3 x 3 matrix of each corner by itself, (nn, 3, 3)."""
        out = np.zeros((len(self.nodes), 3, 3))
        for a in range(8):
            node = self.edof[:, 3 * a] // 3
            block = np.empty((len(self.cells), 3, 3))
            if len(self.full):
                block[self.full] = self.k0[3 * a : 3 * a + 3, 3 * a : 3 * a + 3]
            block[self.cut] = self.k[:, 3 * a : 3 * a + 3, 3 * a : 3 * a + 3]
            np.add.at(out, node, block)
        return out


def _number(shape, cells) -> tuple[np.ndarray, np.ndarray]:
    """The corners of the boxes `cells`, numbered, and each box's 24 unknowns."""
    dims = tuple(n + 1 for n in shape)
    flat = np.ravel_multi_index((cells[:, None, :] + _CORNERS).reshape(-1, 3).T, dims)
    used, one = np.unique(flat, return_inverse=True)
    nodes = np.stack(np.unravel_index(used, dims), axis=1)
    edof = (3 * one.reshape(-1, 8)[:, :, None] + np.arange(3)).reshape(-1, 24)
    return nodes, edof


def _coarsen(fine: _Level) -> tuple[_Level, np.ndarray]:
    """The grid of boxes twice as long, with matrices that do on it what the fine ones do,
    and for each fine corner the 8 coarse corners whose mean it takes."""
    shape = tuple((n + 1) // 2 for n in fine.shape)
    home = np.ravel_multi_index((fine.cells // 2).T, shape)
    used, parent = np.unique(home, return_inverse=True)
    parent = parent.reshape(-1)
    cells = np.stack(np.unravel_index(used, shape), axis=1)
    nodes, edof = _number(shape, cells)
    k = np.zeros((len(cells), 24, 24))
    octant = (fine.cells % 2) @ np.array([4, 2, 1])
    for o in range(8):
        xi = (_CORNERS[o] + _CORNERS) / 2  # the child's corners in the coarse box
        p = np.kron(_shapes(xi), np.eye(3))
        which = np.flatnonzero(octant == o)
        for start in range(0, len(which), 4096):
            part = which[start : start + 4096]
            k[parent[part]] += p.T @ fine.matrices(part) @ p
    none = np.zeros(0, int)
    level = _Level(shape, cells, nodes, edof, none, None, np.arange(len(cells)), k)
    dims = tuple(n + 1 for n in shape)
    number = np.full(int(np.prod(dims)), -1)
    number[np.ravel_multi_index(nodes.T, dims)] = np.arange(len(nodes))
    above = (fine.nodes[:, None, :] + _CORNERS) // 2
    parents = number[np.ravel_multi_index(above.reshape(-1, 3).T, dims)].reshape(-1, 8)
    return level, parents


def _rigid(nodes: np.ndarray, h: np.ndarray) -> np.ndarray:
    """(3 nn, 6) orthonormal movements that strain nothing."""
    x = nodes * h
    x = x - x.mean(0)
    x /= np.abs(x).max() or 1.0
    modes = np.zeros((len(x), 3, 6))
    modes[:, :, :3] = np.eye(3)
    modes[:, 0, 4], modes[:, 0, 5] = x[:, 2], -x[:, 1]
    modes[:, 1, 3], modes[:, 1, 5] = -x[:, 2], x[:, 0]
    modes[:, 2, 3], modes[:, 2, 4] = x[:, 1], -x[:, 0]
    return np.linalg.qr(modes.reshape(-1, 6))[0]


class _Multigrid:
    def __init__(self, fine: _Level, h: np.ndarray, coarsest: int = 2500):
        self.levels, self.parents = [fine], []
        while self.levels[-1].size > coarsest and max(self.levels[-1].shape) > 2:
            level, parents = _coarsen(self.levels[-1])
            self.levels.append(level)
            self.parents.append(parents)
        self.inverse_blocks, self.most = [], []
        for level in self.levels[:-1]:
            inverse = np.linalg.inv(level.blocks())
            self.inverse_blocks.append(inverse)
            x = np.random.default_rng(1).standard_normal(level.size)
            for _ in range(8):
                x /= np.linalg.norm(x)
                x = _block_times(inverse, level.apply(x))
            self.most.append(1.1 * float(np.linalg.norm(x)))
        last = self.levels[-1]
        a = np.zeros((last.size, last.size))
        np.add.at(
            a,
            (last.edof[:, :, None], last.edof[:, None, :]),
            last.matrices(np.arange(len(last.cells))),
        )
        r = _rigid(last.nodes, h * 2 ** (len(self.levels) - 1))
        a += r @ r.T * float(np.mean(np.diag(a)))
        self.dense = np.linalg.inv(a)

    def _smooth(self, i: int, b: np.ndarray, x: np.ndarray | None) -> np.ndarray:
        """Two steps of Chebyshev's method on the errors that the coarser grid misses."""
        level, inverse, most = self.levels[i], self.inverse_blocks[i], self.most[i]
        middle, half = most * (1 + 0.1) / 2, most * (1 - 0.1) / 2
        r = b if x is None else b - level.apply(x)
        x = np.zeros_like(b) if x is None else x.copy()
        step = _block_times(inverse, r) / middle
        rho = half / middle
        for turn in range(2):
            x += step
            if turn == 1:
                break
            r = r - level.apply(step)
            new = 1 / (2 * middle / half - rho)
            step = new * rho * step + 2 * new / half * _block_times(inverse, r)
            rho = new
        return x

    def cycle(self, b: np.ndarray, i: int = 0) -> np.ndarray:
        if i == len(self.levels) - 1:
            return self.dense @ b
        level, parents = self.levels[i], self.parents[i]
        coarse = self.levels[i + 1]
        x = self._smooth(i, b, None)
        r = (b - level.apply(x)).reshape(-1, 3)
        down = np.stack(
            [
                np.bincount(parents.ravel(), np.repeat(r[:, c] / 8, 8), len(coarse.nodes))
                for c in range(3)
            ],
            axis=1,
        )
        up = self.cycle(down.ravel(), i + 1).reshape(-1, 3)
        x += up[parents].mean(axis=1).ravel()
        return self._smooth(i, b, x)


def _block_times(blocks: np.ndarray, v: np.ndarray) -> np.ndarray:
    return (blocks @ v.reshape(-1, 3, 1)).ravel()


def _conjugate_gradients(level, mg, rigid, f, tell, tolerance=1e-5, most=400):
    """u with K u = f, both free of rigid movement. Returns u, steps and the last residual."""

    def clean(v):
        return v - rigid @ (rigid.T @ v)

    f = clean(f)
    size = np.linalg.norm(f)
    u = np.zeros_like(f)
    if size == 0:
        return u, 0, 0.0
    r = f.copy()
    z = clean(mg.cycle(r))
    p = z.copy()
    rz = r @ z
    left, step = 1.0, 0
    while step < most:
        step += 1
        kp = level.apply(p)
        alpha = rz / (p @ kp)
        u += alpha * p
        r = clean(r - alpha * kp)
        left = float(np.linalg.norm(r) / size)
        tell(min(np.log10(max(left, tolerance)) / np.log10(tolerance), 1.0))
        if left < tolerance:
            break
        z = clean(mg.cycle(r))
        rz, old = r @ z, rz
        p = z + (rz / old) * p
    return clean(u), step, left


@dataclass
class Grid:
    """The boxes over a part and how much of each is inside it."""

    origin: np.ndarray
    h: np.ndarray
    shape: tuple[int, int, int]
    cells: np.ndarray  # (ne, 3) boxes with any material
    inside: np.ndarray  # (ne, 216) which sample points are in the part

    @property
    def share(self) -> np.ndarray:
        return self.inside.mean(axis=1)

    def places(self) -> np.ndarray:
        """(ne, 8, 3) in each box, where its stress is read: a Gauss point where an eighth
        of the box is all material, else the middle of the material in that eighth."""
        half = SUB // 2
        low = 0.5 - 0.5 / np.sqrt(3)
        out = np.empty((len(self.cells), 8, 3))
        eighths = self.inside.reshape(-1, 2, half, 2, half, 2, half).transpose(0, 1, 3, 5, 2, 4, 6)
        eighths = eighths.reshape(len(self.cells), 8, half**3)
        x = np.array(
            [[a, b, c] for a in _GAUSS[:half] for b in _GAUSS[:half] for c in _GAUSS[:half]]
        )
        sample = _CORNERS[:, None, :] * 0.5 + x[None]  # (8, 27, 3)
        count = eighths.sum(axis=2)
        middle = np.einsum("egs,gsc->egc", eighths * 1.0, sample) / np.maximum(count, 1)[:, :, None]
        gauss = np.where(_CORNERS == 1, 1 - low, low)
        out[:] = np.where(((count == 0) | (count == half**3))[:, :, None], gauss, middle)
        return out

    def eighths(self) -> np.ndarray:
        """(ne, 8) the share of each eighth of each box that is material."""
        cut = self.inside.reshape(-1, 2, 3, 2, 3, 2, 3)
        return cut.mean(axis=(2, 4, 6)).reshape(-1, 8)


def divide(points: np.ndarray, size: float) -> np.ndarray:
    """Boxes along each axis so that none is longer than `size`, two at least and three
    where the part is thin, filling its bounding box exactly."""
    span = np.ptp(points, axis=0)
    return np.maximum(np.ceil(span / size - 1e-6).astype(int), np.where(span < 6 * size, 3, 2))


def grid(points: np.ndarray, triangles: np.ndarray, size: float) -> Grid:
    lo, hi = points.min(0), points.max(0)
    count = divide(points, size)
    h = (hi - lo) / count
    if np.prod(count) > MOST_BOXES:
        raise TooFine("the part is too large for boxes this small")
    at = [lo[a] + h[a] * (np.arange(count[a])[:, None] + _GAUSS).ravel() for a in range(3)]
    inside = fe_mesh.inside_grid(points, triangles, *at)
    inside = inside.reshape(count[0], SUB, count[1], SUB, count[2], SUB)
    inside = inside.transpose(0, 2, 4, 1, 3, 5).reshape(-1, SUB**3)
    used = np.flatnonzero(inside.any(axis=1))
    cells = np.stack(np.unravel_index(used, tuple(count)), axis=1)
    return Grid(lo, h, tuple(int(n) for n in count), cells, inside[used])


@dataclass
class Load:
    """Forces on the surface: at points, N. `inward` points into the part at each."""

    at: np.ndarray
    force: np.ndarray
    inward: np.ndarray


def _quadratic(d: np.ndarray) -> np.ndarray:
    """The ten terms of a quadratic in the three directions, on a new last axis."""
    x, y, z = np.moveaxis(d, -1, 0)
    return np.stack([np.ones_like(x), x, y, z, x * x, y * y, z * z, x * y, y * z, z * x], -1)


@dataclass
class Solution:
    grid: Grid
    level: _Level
    u: np.ndarray  # (nn, 3) mm
    stress: np.ndarray  # (ne, 8, 6) at the Gauss points of each box
    steps: int
    residual: float
    relief: np.ndarray  # (6,) acceleration (mm/s2) and angular (1/s2) that balance the loads

    def stress_at(self, points: np.ndarray) -> np.ndarray:
        """(m, 6) at points of the surface: a curved surface fitted to the stresses of the
        boxes round each point, so that it can be read at the face itself."""
        g = self.grid
        number = np.full(g.shape, -1)
        number[tuple(g.cells.T)] = np.arange(len(g.cells))
        # Each sample stands for the material of its eighth of the box.
        eighth = g.eighths()
        eighth = np.where(g.share[:, None] > 0.02, eighth, eighth * 1e-3)
        place = g.cells[:, None, :] + g.places()  # (ne, 8, 3) in box lengths
        around = np.array([[i, j, k] for i in (-1, 0, 1) for j in (-1, 0, 1) for k in (-1, 0, 1)])
        rel = (points - g.origin) / g.h
        top = np.array(g.shape) - 1
        home = np.clip(np.floor(rel).astype(int), 0, top)
        # One fitted surface for each box that has points, read at all of them.
        keys, one = np.unique(np.ravel_multi_index(tuple(home.T), g.shape), return_inverse=True)
        boxes = np.stack(np.unravel_index(keys, g.shape), axis=1)
        fit = np.empty((len(keys), 10, 6))
        # Where the points do not fix a term (a wall one box thick), it is left near nought.
        ridge = np.diag([0, 1, 1, 1, 10, 10, 10, 10, 10, 10]) * 1e-4
        for start in range(0, len(keys), 1000):
            near = boxes[start : start + 1000, None, :] + around
            valid = ((near >= 0) & (near <= top)).all(axis=2)
            near = np.clip(near, 0, top)
            box = np.where(valid, number[tuple(near.transpose(2, 0, 1))], -1)  # (m, 27)
            d = (place[box] - (boxes[start : start + 1000] + 0.5)[:, None, None, :]).reshape(
                len(box), -1, 3
            )
            w = (eighth[box] * (box >= 0)[:, :, None]).reshape(len(box), -1)
            w = w * np.exp(-(d**2).sum(axis=2) / 2.0)
            basis = _quadratic(d)
            weighted = (basis * w[:, :, None]).transpose(0, 2, 1)
            a = weighted @ basis
            a += ridge * a[:, :1, :1] + 1e-12 * np.eye(10)
            fit[start : start + 1000] = np.linalg.solve(
                a, weighted @ self.stress[box].reshape(len(box), -1, 6)
            )
        basis = _quadratic(rel - (home + 0.5))
        return np.einsum("mb,mbs->ms", basis, fit[one.reshape(-1)])

    def displacement_at(self, points: np.ndarray) -> np.ndarray:
        """(m, 3) mm, from the corners of the box each point is in, or the nearest one."""
        g = self.grid
        number = np.full(g.shape, -1)
        number[tuple(g.cells.T)] = np.arange(len(g.cells))
        rel = (points - g.origin) / g.h
        box, cell = _home(g, number, rel)
        xi = rel - cell
        return np.einsum("ma,mac->mc", _shapes(xi), self.u[self.level.edof[box, ::3] // 3])


def _home(g: Grid, number: np.ndarray, rel: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """For places in box lengths: the number and place of a box with material at or by each."""
    top = np.array(g.shape) - 1
    cell = np.clip(np.floor(rel).astype(int), 0, top)
    box = number[tuple(cell.T)]
    lost = np.flatnonzero(box < 0)
    for i in lost:
        d = np.linalg.norm(g.cells + 0.5 - rel[i], axis=1)
        box[i] = int(d.argmin())
    cell[lost] = g.cells[box[lost]]
    return box, cell


def solve(
    g: Grid,
    e: float,
    nu: float,
    load: Load,
    spin: np.ndarray | None = None,
    about: np.ndarray | None = None,
    density: float = 1e-9,
    tell: Callable[[float], None] = lambda share: None,
) -> Solution:
    """The part under `load`, floating. What the loads do not balance is taken up by the
    part's own mass as a rigid acceleration; `spin` (rad/s, about the point `about`) adds
    the pull of turning. `density` is in t/mm3 and matters only with a spin."""
    h = g.h
    xi = np.array([[a, b, c] for a in _GAUSS for b in _GAUSS for c in _GAUSS])
    bc, bi = _element(xi, h)
    d = stiffness(e, nu)
    volume = float(np.prod(h))
    dq = volume / len(xi)
    kcc = (bc.transpose(0, 2, 1) @ d @ bc).reshape(len(xi), -1) * dq
    kci = (bc.transpose(0, 2, 1) @ d @ bi).reshape(len(xi), -1) * dq
    kii = (bi.transpose(0, 2, 1) @ d @ bi).reshape(len(xi), -1) * dq
    sum_bc = bc.reshape(len(xi), -1) * dq
    sum_bi = bi.reshape(len(xi), -1) * dq

    def matrices(weight):
        n = len(weight)
        # The modes must do no work against an even stress, so their mean is taken off.
        total = weight.sum(1) * dq
        mean = (weight @ sum_bi).reshape(n, 6, 9) / total[:, None, None]
        k = (weight @ kcc).reshape(n, 24, 24)
        ci = (weight @ kci).reshape(n, 24, 9) - (weight @ sum_bc).reshape(n, 6, 24).transpose(
            0, 2, 1
        ) @ d @ mean
        ii = (weight @ kii).reshape(n, 9, 9) - total[:, None, None] * (
            mean.transpose(0, 2, 1) @ d @ mean
        )
        back = -np.linalg.solve(ii, ci.transpose(0, 2, 1))  # the modes, from the corners
        return k + ci @ back, back, mean

    whole = g.inside.all(axis=1)
    full, cut = np.flatnonzero(whole), np.flatnonzero(~whole)
    k0, back0, mean0 = (m[0] for m in matrices(np.ones((1, len(xi)))))
    k = np.empty((len(cut), 24, 24))
    back = np.empty((len(g.cells), 9, 24))
    mean = np.empty((len(g.cells), 6, 9))
    back[full], mean[full] = back0, mean0
    for start in range(0, len(cut), 2000):
        part = cut[start : start + 2000]
        weight = VOID + (1 - VOID) * g.inside[part]
        k[start : start + 2000], back[part], mean[part] = matrices(weight)
    nodes, edof = _number(g.shape, g.cells)
    level = _Level(g.shape, g.cells, nodes, edof, full, k0, cut, k)

    # Surface forces onto the corners.
    number = np.full(g.shape, -1)
    number[tuple(g.cells.T)] = np.arange(len(g.cells))
    rel = (load.at - g.origin) / h
    box, cell = _home(g, number, rel + 1e-4 * load.inward / np.linalg.norm(h / h.min()))
    share = _shapes(rel - cell)
    f = np.zeros(level.size)
    np.add.at(f, edof[box], (share[:, :, None] * load.force[:, None, :]).reshape(len(box), 24))

    # The mass of the part takes up what is left, as acceleration plus turning faster.
    shapes = _shapes(xi)
    m0 = np.zeros((len(g.cells), 8))
    m1 = np.zeros((len(g.cells), 8, 3))
    for start in range(0, len(g.cells), 4000):
        inside = g.inside[start : start + 4000] * (volume / len(xi))
        m0[start : start + 4000] = inside @ shapes
        for axis in range(3):
            m1[start : start + 4000, :, axis] = inside @ (shapes * (xi[:, axis] * h[axis])[:, None])
    corner = g.origin + g.cells * h
    total = m0.sum()
    centre = (np.einsum("ea,ec->c", m0, corner) + m1.sum((0, 1))) / total

    def body(a, gradient):
        """Corner forces of the force a + gradient (x - centre) per unit volume."""
        base = a + (corner - centre) @ gradient.T  # at each box's first corner
        fe = m0[:, :, None] * base[:, None, :] + m1 @ gradient.T
        return np.bincount(edof.ravel(), fe.ravel(), level.size)

    where = g.origin + nodes * h - centre
    size = float(np.ptp(where, axis=0).max())

    def wrench(forces):
        forces = forces.reshape(-1, 3)
        return np.concatenate([forces.sum(0), np.cross(where, forces).sum(0) / size])

    if spin is not None and np.linalg.norm(spin) > 0:
        # Turning flings every bit of mass outwards from the axis.
        w2 = float(spin @ spin)
        outward = density * (w2 * np.eye(3) - np.outer(spin, spin))
        origin = np.zeros(3) if about is None else about
        f += body(outward @ (centre - origin), outward)
    skew = [np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]]) for v in np.eye(3)]
    unit = [body(v, np.zeros((3, 3))) for v in np.eye(3)]
    unit += [body(np.zeros(3), s / size) for s in skew]
    system = np.stack([wrench(u) for u in unit], axis=1)
    x = np.linalg.solve(system, -wrench(f))
    for amount, u in zip(x, unit, strict=True):
        f += amount * u
    relief = np.concatenate([-x[:3], -x[3:] / size]) / density

    tell(0.05)
    mg = _Multigrid(level, h)
    tell(0.2)
    u, steps, residual = _conjugate_gradients(
        level, mg, _rigid(nodes, h), f, lambda s: tell(0.2 + 0.75 * s)
    )

    stress = np.empty((len(g.cells), 8, 6))
    place = g.places()
    for start in range(0, len(g.cells), 2000):
        n = len(place[start : start + 2000])
        bc8, bi8 = _element(place[start : start + 2000].reshape(-1, 3), h)
        bc8, bi8 = bc8.reshape(n, 8, 6, 24), bi8.reshape(n, 8, 6, 9)
        ue = u[edof[start : start + 2000]]
        modes = np.einsum("eij,ej->ei", back[start : start + 2000], ue)
        strain = np.einsum("egij,ej->egi", bc8, ue) + np.einsum("egij,ej->egi", bi8, modes)
        strain -= np.einsum("eij,ej->ei", mean[start : start + 2000], modes)[:, None, :]
        stress[start : start + 2000] = strain @ d
    return Solution(g, level, u.reshape(-1, 3), stress, steps, residual, relief)


def von_mises(s: np.ndarray) -> np.ndarray:
    """From (..., 6) [xx yy zz xy yz zx]."""
    xx, yy, zz, xy, yz, zx = np.moveaxis(s, -1, 0)
    normal = (xx - yy) ** 2 + (yy - zz) ** 2 + (zz - xx) ** 2
    return np.sqrt(normal / 2 + 3 * (xy**2 + yz**2 + zx**2))
