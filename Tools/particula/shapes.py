"""Irregular grains: the shapes file, clump files, and shape settings from image statistics
(docs/FANG_LAB_SPEC.md, section 9.3).

    from particula import shapes as sh
    lib = sh.read_shapes("Output1/Shapes.json")       # every shape, and which shape each grain uses
    spheres = sh.read_clump_file("clumps/ti64.txt")    # x, y, z, r rows (CLUMP, multisphere tools)
    V, err = sh.union_volume(spheres)                  # volume of the union of the spheres
    sh.suggest_settings(aspect=[...], solidity=[...])  # Polyhedron or Clump settings from SEM outlines

Shapes.json (written by the program beside Results.dat when a grain group is a Polyhedron or a
Clump) holds each shape at unit size (volume pi/6, the sphere of diameter 1), centroid at the origin,
in the grain's own frame with Unity's axes (x, y up, z), and the shape each grain uses. A grain's
points in Results.dat's frame are `position + R (scale * p)` with p, R and scale all in Results.dat's
axes: `results_vertices`, `results_spheres` and `rotations` below do the conversion, so the rest of
this module and density.py work in Results.dat's axes (z up) only.

Plain spheres are listed as type "Sphere"; Realistic, Cube and DeformedCube grains are listed with
`described: false` (their meshes are not written) and are treated as spheres of diameter ScaleX.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

import numpy as np

from .tomlio import shown

UNIT_VOLUME = np.pi / 6


# ---------------------------------------------------------------------------
# Shapes.json
# ---------------------------------------------------------------------------
@dataclass
class Shape:
    id: int
    type: str                               # Sphere, Polyhedron, Clump, or a type that is not described
    group: str = ""
    vertices: np.ndarray | None = None      # (n, 3) Results.dat axes, unit size
    faces: np.ndarray | None = None         # (m, 3) outward (right-handed) in Results.dat axes
    spheres: np.ndarray | None = None       # (k, 4) x, y, z, r in Results.dat axes, unit size
    volume: float = UNIT_VOLUME
    inner_radius: float = 0.5
    outer_radius: float = 0.5
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def described(self) -> bool:
        return self.type in ("Sphere", "Polyhedron", "Clump")


@dataclass
class ShapeSet:
    shapes: dict
    grains: dict                            # grain name -> shape id
    path: str | None = None

    def shape_of(self, name: str) -> Shape | None:
        sid = self.grains.get(name)
        return None if sid is None else self.shapes[sid]


def _swap(a):
    a = np.asarray(a, float).copy()
    a[..., [1, 2]] = a[..., [2, 1]]
    return a


def read_shapes(path: str) -> ShapeSet:
    """Read Shapes.json (path of the file or of the folder holding it). Coordinates are converted to
    Results.dat's axes (y and z swapped; faces reordered so they stay outward)."""
    if os.path.isdir(path):
        path = os.path.join(path, "Shapes.json")
    with open(path, encoding="utf-8-sig") as fh:
        doc = json.load(fh)
    if doc.get("version") != 1:
        raise ValueError(f"{path}: unknown Shapes.json version {shown(doc.get('version'))}")
    shapes = {}
    for s in doc["shapes"]:
        sh = Shape(int(s["id"]), s["type"], s.get("group", ""), raw=s)
        if "vertices" in s:
            sh.vertices = _swap(s["vertices"])
            sh.faces = np.asarray(s["faces"], int)[:, [0, 2, 1]]
        if "spheres" in s:
            sp = np.asarray(s["spheres"], float)
            sh.spheres = np.column_stack([_swap(sp[:, :3]), sp[:, 3]])
        sh.volume = float(s.get("volume", UNIT_VOLUME))
        sh.inner_radius = float(s.get("inner_radius", 0.5))
        sh.outer_radius = float(s.get("outer_radius", 0.5))
        shapes[sh.id] = sh
    grains = {str(n): int(i) for n, i in doc["grains"]}
    for n, i in grains.items():
        if i not in shapes:
            raise ValueError(f"{path}: grain {n} uses shape {i}, which is not listed")
    return ShapeSet(shapes, grains, path)


def write_shapes(path: str, shape_set: ShapeSet) -> str:
    """Write a ShapeSet as Shapes.json (the program's format: Unity axes)."""
    out = []
    for sid in sorted(shape_set.shapes):
        s = shape_set.shapes[sid]
        d = {"id": s.id, "type": s.type, "group": s.group}
        if s.type in ("Polyhedron", "Clump", "Sphere"):
            d["volume"] = s.volume
        if s.type in ("Polyhedron", "Clump"):
            d["inner_radius"], d["outer_radius"] = s.inner_radius, s.outer_radius
        if s.vertices is not None:
            d["vertices"] = _swap(s.vertices).tolist()
            d["faces"] = np.asarray(s.faces)[:, [0, 2, 1]].tolist()
        if s.spheres is not None:
            sp = np.asarray(s.spheres, float)
            d["spheres"] = np.column_stack([_swap(sp[:, :3]), sp[:, 3]]).tolist()
        if not s.described:
            d["described"] = False
        out.append(d)
    doc = {"version": 1, "shapes": out, "grains": [[n, i] for n, i in shape_set.grains.items()]}
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(doc, fh, indent=1)
    return path


# ---------------------------------------------------------------------------
# Clump files: x, y, z, r per line
# ---------------------------------------------------------------------------
def _is_number(text: str) -> bool:
    try:
        float(text)          # also nan, inf, infinity
        return True
    except ValueError:
        return False


def read_clump_file(path: str) -> np.ndarray:
    """Spheres of a clump file: rows `x,y,z,r` (commas, spaces, tabs or ';'); '#' starts a comment;
    blank lines are skipped; the first line is a header only when none of its fields is a number (nan
    and inf count as numbers, and a row with them is refused), as the program reads it."""
    rows, first = [], True
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for k, line in enumerate(fh, 1):
            text = line.split("#", 1)[0].strip()
            if not text:
                continue
            parts = [p for p in text.replace(",", " ").replace(";", " ").replace("\t", " ").split(" ") if p]
            try:
                vals = [float(p) for p in parts]
                if len(vals) != 4 or not np.all(np.isfinite(vals)):
                    raise ValueError
            except ValueError:
                if first and not rows and not any(_is_number(p) for p in parts):
                    first = False
                    continue
                raise ValueError(f"{path} line {k}: expected 4 finite numbers x,y,z,r (separated by "
                                 "commas, spaces, tabs or ';'); the line is not shown")
            first = False
            rows.append(vals)
    if not rows:
        raise ValueError(f"{path}: no spheres")
    sp = np.asarray(rows, float)
    if (sp[:, 3] <= 0).any():
        raise ValueError(f"{path}: a radius is 0 or less")
    return sp


def write_clump_file(path: str, spheres, header: str | None = None) -> str:
    sp = np.asarray(spheres, float)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        if header:
            for line in header.splitlines():
                fh.write(f"# {line}\n")
        for x, y, z, r in sp:
            fh.write(f"{x:.9g},{y:.9g},{z:.9g},{r:.9g}\n")
    return path


# ---------------------------------------------------------------------------
# Volumes
# ---------------------------------------------------------------------------
def union_volume(spheres, n: int = 600) -> tuple[float, float]:
    """(volume, error estimate) of the union of spheres (rows x, y, z, r).

    Column method, as the program's: on an n x n grid in x, y each column meets the union in z
    intervals that are merged exactly; the grid is a midpoint rule. The error estimate is the change
    from an n/2 grid. For two spheres the closed form `two_sphere_union` checks it."""
    sp = np.asarray(spheres, float)
    lo = sp[:, :2] - sp[:, 3:4]
    hi = sp[:, :2] + sp[:, 3:4]
    x0, y0 = lo.min(0)
    span = float(max(hi[:, 0].max() - x0, hi[:, 1].max() - y0))

    def column(nn):
        h = span / nn
        g = (np.arange(nn) + 0.5) * h
        total = 0.0
        for row in range(nn):
            X = np.full(nn, x0 + g[row])
            Y = y0 + g
            h2 = sp[None, :, 3] ** 2 - (X[:, None] - sp[None, :, 0]) ** 2 - (Y[:, None] - sp[None, :, 1]) ** 2
            cover = h2 > 0
            if not cover.any():
                continue
            hz = np.sqrt(np.where(cover, h2, 0))
            a = np.where(cover, sp[None, :, 2] - hz, np.inf)
            b = np.where(cover, sp[None, :, 2] + hz, -np.inf)
            order = np.argsort(a, axis=1)
            a = np.take_along_axis(a, order, 1)
            b = np.take_along_axis(b, order, 1)
            # union length of sorted intervals: sum of max(0, b_k - max(a_k, max of the b before k))
            run = np.maximum.accumulate(b, axis=1)
            prev = np.concatenate([np.full((len(a), 1), -np.inf), run[:, :-1]], axis=1)
            start = np.maximum(a, prev)
            total += float(np.maximum(b - start, 0).sum())
        return total * h * h

    v = column(n)
    return v, abs(v - column(n // 2))


def two_sphere_union(r1: float, r2: float, dist: float) -> float:
    """Closed-form volume of the union of two spheres with centres `dist` apart."""
    v = 4 / 3 * np.pi * (r1 ** 3 + r2 ** 3)
    if dist >= r1 + r2:
        return v
    if dist <= abs(r1 - r2):
        return 4 / 3 * np.pi * max(r1, r2) ** 3
    lens = np.pi * (r1 + r2 - dist) ** 2 * (dist ** 2 + 2 * dist * (r1 + r2) - 3 * (r1 - r2) ** 2) / (12 * dist)
    return v - lens


def polyhedron_volume(vertices, faces) -> float:
    """Volume of a closed triangle mesh with outward faces (right-handed): sum of a . (b x c) / 6."""
    v = np.asarray(vertices, float)
    f = np.asarray(faces, int)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6)


def clip_volume_below(vertices, faces, c: float) -> float:
    """Volume of a convex polyhedron (outward faces, any frame with z up) below the plane z = c.
    Exact: every face is clipped to z <= c, and the cut is closed by the plane's polygon, which adds
    c x (its area) / 3 to the divergence-theorem sum."""
    v = np.asarray(vertices, float)
    f = np.asarray(faces, int)
    z = v[:, 2]
    if z.max() <= c:
        return polyhedron_volume(v, f)
    if z.min() >= c:
        return 0.0
    total = 0.0
    cut = []
    for tri in f:
        p = v[tri]
        below = p[:, 2] <= c
        if below.all():
            total += np.dot(p[0], np.cross(p[1], p[2])) / 6
            continue
        if not below.any():
            continue
        poly = []
        for k in range(3):
            a, b = p[k], p[(k + 1) % 3]
            if a[2] <= c:
                poly.append(a)
            if (a[2] <= c) != (b[2] <= c):
                t = (c - a[2]) / (b[2] - a[2])
                q = a + t * (b - a)
                q[2] = c
                poly.append(q)
                cut.append(q[:2])
        for k in range(1, len(poly) - 1):
            total += np.dot(poly[0], np.cross(poly[k], poly[k + 1])) / 6
    if len(cut) >= 3:
        pts = np.asarray(cut)
        ctr = pts.mean(0)
        ang = np.arctan2(pts[:, 1] - ctr[1], pts[:, 0] - ctr[0])
        pts = pts[np.argsort(ang)]
        x, y = pts[:, 0], pts[:, 1]
        area = 0.5 * abs(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        total += c * area / 3
    return float(total)


# ---------------------------------------------------------------------------
# Placing shapes: Results.dat rotation and scale
# ---------------------------------------------------------------------------
def _rx(a):
    c, s = np.cos(a), np.sin(a)
    o, z = np.ones_like(a), np.zeros_like(a)
    return np.stack([np.stack([o, z, z], -1), np.stack([z, c, -s], -1), np.stack([z, s, c], -1)], -2)


def _ry(a):
    c, s = np.cos(a), np.sin(a)
    o, z = np.ones_like(a), np.zeros_like(a)
    return np.stack([np.stack([c, z, s], -1), np.stack([z, o, z], -1), np.stack([-s, z, c], -1)], -2)


def _rz(a):
    c, s = np.cos(a), np.sin(a)
    o, z = np.ones_like(a), np.zeros_like(a)
    return np.stack([np.stack([c, -s, z], -1), np.stack([s, c, z], -1), np.stack([z, z, o], -1)], -2)


_P = np.array([[1.0, 0, 0], [0, 0, 1], [0, 1, 0]])


def rotations(eu1, eu2, eu3) -> np.ndarray:
    """(N, 3, 3) rotations in Results.dat's axes from its RotationEu1..3 columns (degrees).

    Results.dat writes Unity's Euler angles (x, y, z) as (Eu1, Eu3, Eu2) = (x, z, y). Unity applies
    them about z, then x, then y: R_u = Ry Rx Rz. In Results.dat's axes (y and z swapped by P) the
    rotation is P R_u P."""
    ex, ey, ez = (np.radians(np.asarray(a, float)) for a in (eu1, eu3, eu2))
    ru = _ry(ey) @ _rx(ex) @ _rz(ez)
    return _P @ ru @ _P


def grain_frames(pack):
    """(positions (N,3), rotations (N,3,3), scales (N,3)) of a pack, in Results.dat's axes."""
    t = pack.table
    pos = np.column_stack([pack.x, pack.y, pack.z])
    rot = rotations(t["RotationEu1"].to_numpy(float), t["RotationEu2"].to_numpy(float),
                    t["RotationEu3"].to_numpy(float))
    sc = np.column_stack([t["ScaleX"].to_numpy(float), t["ScaleY"].to_numpy(float),
                          t["ScaleZ"].to_numpy(float)])
    return pos, rot, sc


def place(points, pos, rot, scale):
    """Body points (k, 3) of one grain to Results.dat coordinates."""
    return pos + (np.asarray(points, float) * scale) @ rot.T


def placed_shape(shape: Shape, pos, rot, scale):
    """('poly', vertices) or ('clump', spheres) or ('sphere', [x, y, z, r]) of one grain."""
    if shape is not None and shape.type == "Polyhedron":
        return "poly", place(shape.vertices, pos, rot, scale)
    if shape is not None and shape.type == "Clump":
        c = place(shape.spheres[:, :3], pos, rot, scale)
        s = float(np.cbrt(np.prod(np.abs(scale))))
        return "clump", np.column_stack([c, shape.spheres[:, 3] * s])
    return "sphere", np.array([*pos, scale[0] / 2])


def extents(pack):
    """Per grain: (lowest z, highest z, largest distance from the container axis) of its true shape;
    spheres and undescribed types as spheres of diameter d."""
    lo = pack.z - pack.d / 2
    hi = pack.z + pack.d / 2
    cx, cy = pack.container.center
    rad = np.hypot(pack.x - cx, pack.y - cy) + pack.d / 2
    if getattr(pack, "shapes", None) is None:
        return lo, hi, rad
    pos, rot, sc = grain_frames(pack)
    for i, sid in enumerate(pack.shape_id):
        if sid < 0:
            continue
        kind, g = placed_shape(pack.shapes.shapes[sid], pos[i], rot[i], sc[i])
        if kind == "poly":
            lo[i], hi[i] = g[:, 2].min(), g[:, 2].max()
            rad[i] = np.hypot(g[:, 0] - cx, g[:, 1] - cy).max()
        elif kind == "clump":
            lo[i], hi[i] = (g[:, 2] - g[:, 3]).min(), (g[:, 2] + g[:, 3]).max()
            rad[i] = (np.hypot(g[:, 0] - cx, g[:, 1] - cy) + g[:, 3]).max()
    return lo, hi, rad


def wall_excursion(pack) -> dict:
    """How far grains reach past the container's floor and (cylinder) wall, from their true shapes:
    per-grain arrays `floor` and `wall` (positive = that far outside) and the counts and largest
    values. A Box container reports the floor only."""
    lo, hi, rad = extents(pack)
    c = pack.container
    floor = c.floor_z - lo
    wall = rad - c.radius if (c.type == "Cylinder" and c.radius is not None) else np.zeros(len(lo))
    return {"floor": floor, "wall": wall, "max_floor": float(floor.max()), "max_wall": float(wall.max()),
            "n_floor": int((floor > 0).sum()), "n_wall": int((wall > 0).sum())}


# ---------------------------------------------------------------------------
class MissingDependency(ValueError):
    """An optional package a feature needs is not installed (the message names both)."""


def _scipy_hull():
    """scipy.spatial's ConvexHull and QhullError; MissingDependency without scipy."""
    try:
        from scipy.spatial import ConvexHull, QhullError
    except ImportError:
        raise MissingDependency("Polyhedron grains, shape files and shape_from need scipy (convex hulls): "
                                "python -m pip install scipy") from None
    return ConvexHull, QhullError


def _inside_convex_polygon(hull, pts):
    """Which points (k, 2) lie inside the convex polygon `hull` (its corners in order)."""
    a = hull
    b = np.roll(hull, -1, axis=0)
    cross = (b[:, 0] - a[:, 0])[None, :] * (pts[:, 1:2] - a[None, :, 1]) - \
            (b[:, 1] - a[:, 1])[None, :] * (pts[:, 0:1] - a[None, :, 0])
    return (cross >= 0).all(1) | (cross <= 0).all(1)


# Points inside a shape (for regions that cut a grain, density.py)
# ---------------------------------------------------------------------------
def inside_points(shape: Shape, spacing: float = 0.025) -> np.ndarray:
    """A regular grid of points inside the unit-size shape (Results.dat axes), offset by a fixed
    quarter cell; each stands for volume shape.volume / count. Cached on the shape, per spacing."""
    cache = shape.__dict__.setdefault("_samples", {})
    if spacing in cache:
        return cache[spacing]
    R = shape.outer_radius
    g = np.arange(-R, R + spacing, spacing) + 0.25 * spacing
    # one x plane at a time: a long grain's full grid (and its faces x points test) would need GBs
    Y, Z = np.meshgrid(g, g, indexing="ij")
    yz = np.column_stack([Y.ravel(), Z.ravel()])
    parts = []
    for x in g:
        q = np.column_stack([np.full(len(yz), x), yz])
        parts.append(q[contains(shape, q)])
    p = np.concatenate(parts) if parts else np.zeros((0, 3))
    cache[spacing] = p
    return p


def body_moments(shape: Shape, spacing: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    """(centroid, inertia tensor per unit mass) of the unit-size shape in Results.dat axes, written
    apart from the program's C# (ShapeLibrary.cs) so a test can compare the two. Multiply the tensor
    by m d^2 for a grain of mass m and scale d. Polyhedron: exact (tetrahedra). Clump: z columns
    through the union of the spheres, intervals exact, midpoint rule in x and y at `spacing` (at
    least 200 x 200 columns); about 1e-4 relative for two overlapping spheres."""
    if shape.type == "Polyhedron":
        # exact: tetrahedra (0, a, b, c) of the outward faces
        v, f = shape.vertices, shape.faces
        a, b, c3 = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
        det = np.einsum("ij,ij->i", a, np.cross(b, c3))
        vol = det.sum() / 6
        c = ((a + b + c3) * det[:, None]).sum(0) / 24 / vol
        s = a + b + c3
        s2 = (np.einsum("k,ki,kj->ij", det, a, a) + np.einsum("k,ki,kj->ij", det, b, b)
              + np.einsum("k,ki,kj->ij", det, c3, c3) + np.einsum("k,ki,kj->ij", det, s, s)) / 120
        m2 = s2 / vol - np.outer(c, c)
    elif shape.type == "Clump":
        # columns in z (the union's intervals in each column, exact), midpoint rule in x, y
        sp = np.asarray(shape.spheres, float)
        x0, y0 = (sp[:, :2] - sp[:, 3:4]).min(0)
        span = float(max((sp[:, 0] + sp[:, 3]).max() - x0, (sp[:, 1] + sp[:, 3]).max() - y0))
        nn = max(200, int(np.ceil(span / spacing)))
        h = span / nn
        g = (np.arange(nn) + 0.5) * h
        acc = np.zeros(10)    # V, Sx, Sy, Sz, Sxx, Syy, Szz, Sxy, Sxz, Syz
        for row in range(nn):
            X = np.full(nn, x0 + g[row])
            Y = y0 + g
            h2 = sp[None, :, 3] ** 2 - (X[:, None] - sp[None, :, 0]) ** 2 - (Y[:, None] - sp[None, :, 1]) ** 2
            cover = h2 > 0
            if not cover.any():
                continue
            hz = np.sqrt(np.where(cover, h2, 0))
            lo = np.where(cover, sp[None, :, 2] - hz, np.inf)
            hi = np.where(cover, sp[None, :, 2] + hz, -np.inf)
            order = np.argsort(lo, axis=1)
            lo = np.take_along_axis(lo, order, 1)
            hi = np.take_along_axis(hi, order, 1)
            prev = np.concatenate([np.full((nn, 1), -np.inf), np.maximum.accumulate(hi, axis=1)[:, :-1]], axis=1)
            st = np.maximum(lo, prev)
            seg = hi > st                              # disjoint pieces that make up the union
            st, en = np.where(seg, st, 0.0), np.where(seg, hi, 0.0)
            L = (en - st).sum(1)
            z1 = ((en ** 2 - st ** 2) / 2).sum(1)
            z2 = ((en ** 3 - st ** 3) / 3).sum(1)
            acc += [L.sum(), (X * L).sum(), (Y * L).sum(), z1.sum(), ((X ** 2 + h * h / 12) * L).sum(),
                    ((Y ** 2 + h * h / 12) * L).sum(), z2.sum(), (X * Y * L).sum(), (X * z1).sum(), (Y * z1).sum()]
        V = acc[0]
        c = acc[1:4] / V
        s2 = np.array([[acc[4], acc[7], acc[8]], [acc[7], acc[5], acc[9]], [acc[8], acc[9], acc[6]]]) / V
        m2 = s2 - np.outer(c, c)
    else:
        c, m2 = np.zeros(3), np.eye(3) * 0.25 / 5          # sphere of radius 1/2: r^2 / 5 per axis
    return c, np.trace(m2) * np.eye(3) - m2


def contains(shape: Shape, p) -> np.ndarray:
    """Which body points (k, 3) lie inside the unit-size shape (Results.dat axes)."""
    p = np.asarray(p, float)
    if shape.type == "Polyhedron":
        v, f = shape.vertices, shape.faces
        n = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        off = np.einsum("ij,ij->i", n, v[f[:, 0]])
        return (p @ n.T <= off).all(1)
    if shape.type == "Clump":
        s = shape.spheres
        d2 = ((p[:, None, :] - s[None, :, :3]) ** 2).sum(-1)
        return (d2 <= s[None, :, 3] ** 2).any(1)
    return (p ** 2).sum(1) <= 0.25


# ---------------------------------------------------------------------------
# Shape settings from 2D image statistics
# ---------------------------------------------------------------------------
def _spread_on_sphere(n, rng):
    """n points on the unit sphere, each the farthest of 12 random candidates from those before."""
    pts = np.empty((n, 3))
    for i in range(n):
        cand = rng.normal(size=(12 if i else 1, 3))
        cand /= np.linalg.norm(cand, axis=1, keepdims=True)
        if i:
            dmin = ((cand[:, None, :] - pts[None, :i]) ** 2).sum(-1).min(1)
            pts[i] = cand[np.argmax(dmin)]
        else:
            pts[i] = cand[0]
    return pts


def make_polyhedron(corners=20, elongation=1.0, flatness=1.0, rng=None) -> np.ndarray:
    """Points of a Polyhedron shape as the program makes them (corners spread over a sphere, stretched
    to semi-axes (E F, F, 1)); the same rule, not the same random stream."""
    rng = np.random.default_rng(rng)
    p = _spread_on_sphere(int(corners), rng)
    return p * np.array([elongation * flatness, flatness, 1.0])


def make_clump(spheres=2, spread=1.0, size_ratio=1.0, rng=None) -> np.ndarray:
    """Spheres (x, y, z, r) of a Clump shape as the program makes them from its settings."""
    rng = np.random.default_rng(rng)
    out = [[0, 0, 0, 1.0]]
    if spheres > 1:
        for d in _spread_on_sphere(spheres - 1, rng):
            dist = min(spread, 0.98 * (1 + size_ratio))
            out.append([*(d * dist), size_ratio])
    return np.asarray(out, float)


def outline_stats(mask: np.ndarray):
    """(aspect, circularity, solidity) of one particle's binary mask: aspect = major / minor axis of the
    ellipse with the same second moments (ImageJ's AR), circularity = 4 pi A / P^2 with P the pixel-edge
    length times pi/4 (so a disk gives about 1; ImageJ's own perimeter gives other values: measure the
    lab's masks with this function so they compare with `suggest_settings`), solidity = A / convex A."""
    ConvexHull, _ = _scipy_hull()
    ys, xs = np.nonzero(mask)
    A = len(xs)
    cx, cy = xs.mean(), ys.mean()
    cov = np.cov(np.vstack([xs - cx, ys - cy])) + np.eye(2) / 12
    ev = np.sort(np.linalg.eigvalsh(cov))
    aspect = float(np.sqrt(ev[1] / ev[0]))
    m = np.pad(mask, 1)
    crack = (m[1:, :] != m[:-1, :]).sum() + (m[:, 1:] != m[:, :-1]).sum()
    perim = crack * np.pi / 4      # the pixel-edge (crack) length of a smooth outline is about 4/pi times its length
    corners = np.column_stack([np.r_[xs, xs + 1, xs, xs + 1], np.r_[ys, ys, ys + 1, ys + 1]])
    hull = ConvexHull(corners)
    solidity = float(A / hull.volume)
    return aspect, float(4 * np.pi * A / perim ** 2), solidity


def projected_stats(kind: str, geom, views: int = 24, pixels: int = 96, rng=0):
    """Median (aspect, circularity, solidity) of the outlines of a shape seen from random directions,
    rasterised at `pixels` across, as an image analysis of SEM pictures would measure them.
    kind 'poly': geom = points (convex hull taken); 'clump': geom = spheres (x, y, z, r)."""
    rng = np.random.default_rng(rng)
    out = []
    for _ in range(views):
        q, _r = np.linalg.qr(rng.normal(size=(3, 3)))
        if kind == "poly":
            ConvexHull, _ = _scipy_hull()
            p2 = (np.asarray(geom) @ q.T)[:, :2]
            hull = p2[ConvexHull(p2).vertices]
            lo, hi = hull.min(0), hull.max(0)
            h = (hi - lo).max() / pixels
            gx = np.arange(lo[0], hi[0] + h, h)
            gy = np.arange(lo[1], hi[1] + h, h)
            X, Y = np.meshgrid(gx, gy)
            mask = _inside_convex_polygon(hull, np.column_stack([X.ravel(), Y.ravel()])).reshape(X.shape)
        else:
            s = np.asarray(geom, float)
            c = s[:, :3] @ q.T
            lo = (c[:, :2] - s[:, 3:4]).min(0)
            hi = (c[:, :2] + s[:, 3:4]).max(0)
            h = (hi - lo).max() / pixels
            gx = np.arange(lo[0], hi[0] + h, h)
            gy = np.arange(lo[1], hi[1] + h, h)
            X, Y = np.meshgrid(gx, gy)
            mask = np.zeros(X.shape, bool)
            for (x, y, _z), r in zip(c, s[:, 3]):
                mask |= (X - x) ** 2 + (Y - y) ** 2 <= r * r
        out.append(outline_stats(mask))
    return tuple(float(v) for v in np.median(np.asarray(out), axis=0))


_TABLE: dict = {}
POOR_MATCH = 3.0     # suggest_settings: a match above this (in tolerance units) is poor


def _table(kind):
    if kind in _TABLE:
        return _TABLE[kind]
    rows = []
    if kind == "poly":
        for corners in (6, 8, 10, 14, 20, 30, 60):
            for e in (1.0, 1.25, 1.5, 2.0, 2.5, 3.0):
                pts = make_polyhedron(corners, e, 1.0, rng=corners * 7 + int(e * 10))
                rows.append(({"Corners": corners, "Elongation": e, "Flatness": 1.0},
                             projected_stats("poly", pts, views=16, rng=1)))
    else:
        for n in (2, 3, 5, 8):
            for q in (0.2, 0.35, 0.5, 0.7, 1.0):
                for spread in (0.8, 1.0, 1.2):
                    if spread >= 1 + q:
                        continue
                    sp = make_clump(n, spread, q, rng=n * 31 + int(q * 100))
                    rows.append(({"Spheres": n, "Spread": spread, "SizeRatio": q},
                                 projected_stats("clump", sp, views=16, rng=1)))
    _TABLE[kind] = rows
    return rows


def suggest_settings(aspect, circularity=None, solidity=None) -> dict:
    """Suggested `Polyhedron` or `Clump` settings from 2D shape statistics of particle outlines (one
    value per particle: aspect ratio = major / minor axis of the fitted ellipse, as ImageJ's AR;
    circularity = 4 pi area / perimeter^2; solidity = area / convex area).

    How rough this is: a 2D outline is one projection of a 3D grain, so the mapping is statistical and
    many 3D shapes give the same outline statistics. The rule used: the medians of the measured values
    are matched to the medians a library shape gives over random viewing directions at about 100
    pixels across (`projected_stats`), searched over a table of settings. Solidity below 0.93 (a
    convex grain's outline has solidity 1) chooses a Clump; otherwise a Polyhedron, with Elongation
    from the aspect ratio and Corners from circularity (or from solidity's absence, 20). Flatness
    cannot be seen in one projection and is left at 1; Variation is set from the spread of the aspect
    ratio. Circularity depends strongly on image resolution and on how the perimeter is measured:
    treat the suggested Corners as a starting point within a factor of 2. Check a suggestion by
    running it and comparing the packing with measurement, not by its outline statistics alone."""
    ar = np.asarray(aspect, float)
    ar = ar[np.isfinite(ar)]
    if len(ar) == 0:
        raise ValueError("no aspect ratios")
    med_ar = float(np.median(ar))
    med_c = None if circularity is None else float(np.median(np.asarray(circularity, float)))
    med_s = None if solidity is None else float(np.median(np.asarray(solidity, float)))
    notes = [f"{len(ar)} outlines; median aspect {med_ar:.3g}"
             + ("" if med_c is None else f", circularity {med_c:.3g}")
             + ("" if med_s is None else f", solidity {med_s:.3g}")]
    if len(ar) < 100:
        notes.append("fewer than 100 outlines: the medians are uncertain by several per cent")
    spread = float(np.std(np.log(ar))) if len(ar) > 1 else 0.0
    kind = "Clump" if (med_s is not None and med_s < 0.93) else "Polyhedron"
    best, err = None, np.inf
    for settings, (a, c, s) in _table("clump" if kind == "Clump" else "poly"):
        e = ((a - med_ar) / 0.1) ** 2
        if med_c is not None:
            e += ((c - med_c) / 0.05) ** 2
        if kind == "Clump" and med_s is not None:
            e += ((s - med_s) / 0.02) ** 2
        if e < err:
            best, err, got = settings, e, (a, c, s)
    settings = dict(best)
    settings["Variation"] = round(min(1.0, 2 * spread), 2)
    # values outside what the table covers, and a poor match
    table = _table("clump" if kind == "Clump" else "poly")
    warn = []
    for name, med, k in (("aspect", med_ar, 0), ("circularity", med_c, 1),
                         ("solidity", med_s if kind == "Clump" else None, 2)):
        if med is None:
            continue
        lo, hi = min(t[1][k] for t in table), max(t[1][k] for t in table)
        if not lo - 0.01 <= med <= hi + 0.01:
            warn.append(f"median {name} {med:.3g} is outside the {kind} table's {lo:.3g} to {hi:.3g}: the nearest "
                        f"shape was used, whose outlines give {name} {got[k]:.3g}")
    if np.sqrt(err) > POOR_MATCH:
        warn.append(f"the closest {kind} in the table matches poorly ({np.sqrt(err):.3g}, 0 is exact, above "
                    f"{POOR_MATCH:g}): give shape_settings yourself, or a shape file")
    text = ", ".join(f"{k} = {v:g}" for k, v in settings.items())
    notes.append(f"the suggested shape's outlines give median aspect {got[0]:.3g}, circularity "
                 f"{got[1]:.3g}, solidity {got[2]:.3g}")
    return {"type": kind, "settings": settings, "parameters": text, "match": float(np.sqrt(err)),
            "notes": notes, "warnings": warn}


# ---------------------------------------------------------------------------
# Shape settings in powder cards and the library (docs/FANG_LAB_SPEC.md, 9.3 and 9.4)
# ---------------------------------------------------------------------------
# The program's names, kinds, ranges and defaults (ShapeLibrary.cs); "Shapes" defaults to 50
# polyhedra, 20 clumps (1 for a clump of one sphere)
SETTINGS = {
    "Polyhedron": {"Corners": (int, 4, 129, 20), "Elongation": (float, 1.0, 10.0, 1.0),
                   "Flatness": (float, 1.0, 10.0, 1.0), "Variation": (float, 0.0, 1.0, 0.0),
                   "Shapes": (int, 1, 200, 50)},
    "Clump": {"Spheres": (int, 1, 64, 2), "SizeRatio": (float, 0.05, 1.0, 1.0),
              "Spread": (float, 0.0, 2.0, 1.0), "Variation": (float, 0.0, 1.0, 0.0),
              "Shapes": (int, 1, 200, 20)},
}
SHAPE_TYPES = {"sphere": "Sphere", "polyhedron": "Polyhedron", "clump": "Clump"}
SHAPE_KEYS = ("shape", "shape_settings", "shape_file", "shape_from")
STAT_KEYS = ("aspect", "circularity", "solidity")


def _norm(name: str) -> str:
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def _nearest(word, choices):
    import difflib
    low = {_norm(c): c for c in choices}
    near = difflib.get_close_matches(_norm(word), list(low), n=1, cutoff=0.5)
    return low[near[0]] if near else None


def check_settings(kind: str, settings: dict, where: str = "shape_settings") -> dict:
    """The settings of a Polyhedron or Clump with the program's names, every one checked against
    the program's range; letter case, '_' and spaces in a name are ignored (`size_ratio` is
    SizeRatio). ValueError names the setting, the nearest valid name or the range. The defaults are
    filled in, so the result is every setting the grains are made with."""
    table = SETTINGS[kind]
    out = {}
    for k, v in settings.items():
        name = next((n for n in table if _norm(n) == _norm(k)), None)
        if name is None:
            if _norm(k) == "file":
                raise ValueError(f"{where}: give a shape file as shape_file = \"<path>\", not in shape_settings")
            near = _nearest(k, table)
            raise ValueError(f"{where}: unknown {kind} setting {shown(k)}"
                             + (f"; did you mean {near!r}?" if near else "")
                             + f" ({kind} takes {', '.join(table)})")
        if name in out:
            raise ValueError(f"{where}: {name} is given twice ({shown(k)})")
        typ, lo, hi, _ = table[name]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not np.isfinite(v):
            raise ValueError(f"{where}: {name} must be a number, not {shown(v)}")
        if typ is int and not float(v).is_integer():
            raise ValueError(f"{where}: {name} must be a whole number, not {shown(v)}")
        if not lo <= v <= hi:
            raise ValueError(f"{where}: {name} = {v:g} is outside {lo:g} to {hi:g}")
        out[name] = int(v) if typ is int else float(v)
    full = {n: out.get(n, d) for n, (_, _, _, d) in table.items()}
    if kind == "Clump":
        if "Shapes" not in out and full["Spheres"] == 1:
            full["Shapes"] = 1
        if full["Spheres"] > 1 and not full["Spread"] < 1 + full["SizeRatio"]:
            raise ValueError(f"{where}: Spread = {full['Spread']:g} must be below 1 + SizeRatio = "
                             f"{1 + full['SizeRatio']:g}, or the satellites do not touch the core sphere")
    return full


def parameters_text(kind: str, settings: dict) -> str:
    """`Name = value, ...` for `Bed x Grain y Parameters`, in the program's order."""
    return ", ".join(f"{n} = {settings[n]:d}" if isinstance(settings[n], int) else f"{n} = {settings[n]:.6g}"
                     for n in SETTINGS[kind] if n in settings)


def read_points_file(path: str) -> np.ndarray:
    """Points of a polyhedron file, rows `x,y,z`, read as the program reads them (as
    `read_clump_file`: '#' comments, blank lines, a header only when none of its fields is a number)."""
    rows, first = [], True
    with open(path, encoding="utf-8-sig", errors="replace") as fh:
        for k, line in enumerate(fh, 1):
            text = line.split("#", 1)[0].strip()
            if not text:
                continue
            parts = [p for p in text.replace(",", " ").replace(";", " ").replace("\t", " ").split(" ") if p]
            try:
                vals = [float(p) for p in parts]
                if len(vals) != 3 or not np.all(np.isfinite(vals)):
                    raise ValueError
            except ValueError:
                if first and not rows and not any(_is_number(p) for p in parts):
                    first = False
                    continue
                raise ValueError(f"{path} line {k}: expected 3 finite numbers x,y,z (separated by "
                                 "commas, spaces, tabs or ';'); the line is not shown")
            first = False
            rows.append(vals)
    if len(rows) < 4:
        raise ValueError(f"{path}: a polyhedron needs at least 4 points, got {len(rows)}")
    return np.asarray(rows, float)


def hull_outer_radius(points) -> float:
    """Outer radius (farthest corner from the centroid) of the convex hull of `points` scaled to
    unit volume (pi/6), as the program computes it (ShapeLibrary.PolyhedronFromPoints). ValueError
    for flat points or a hull of more than 255 faces."""
    ConvexHull, QhullError = _scipy_hull()
    p = np.asarray(points, float)
    try:
        hull = ConvexHull(p)
    except (QhullError, ValueError):
        raise ValueError("the points lie in a plane or on a line: they enclose no volume") from None
    if len(hull.simplices) > 255:
        raise ValueError(f"the convex hull has {len(hull.simplices)} faces; the program takes at most 255 "
                         "(about 129 corners): thin the points")
    v = p[hull.vertices]
    inside = v.mean(0)
    a, b, c = (p[hull.simplices[:, k]] - inside for k in range(3))
    det = np.abs(np.einsum("ij,ij->i", a, np.cross(b, c)))
    vol = det.sum() / 6
    if not vol > 0:
        raise ValueError("the points enclose no volume")
    cen = ((a + b + c) * det[:, None]).sum(0) / 24 / vol + inside
    k = (UNIT_VOLUME / vol) ** (1 / 3)
    return float(np.linalg.norm(v - cen, axis=1).max() * k)


def _union_centroid_volume(sp, nn=96):
    """(volume, centroid) of a union of spheres by the column method at nn x nn columns."""
    sp = np.asarray(sp, float)
    x0, y0 = (sp[:, :2] - sp[:, 3:4]).min(0)
    span = float(max((sp[:, 0] + sp[:, 3]).max() - x0, (sp[:, 1] + sp[:, 3]).max() - y0))
    h = span / nn
    g = (np.arange(nn) + 0.5) * h
    X, Y = np.meshgrid(x0 + g, y0 + g, indexing="ij")
    X, Y = X.ravel(), Y.ravel()
    h2 = sp[None, :, 3] ** 2 - (X[:, None] - sp[None, :, 0]) ** 2 - (Y[:, None] - sp[None, :, 1]) ** 2
    cover = h2 > 0
    hz = np.sqrt(np.where(cover, h2, 0))
    lo = np.where(cover, sp[None, :, 2] - hz, np.inf)
    hi = np.where(cover, sp[None, :, 2] + hz, -np.inf)
    order = np.argsort(lo, axis=1)
    lo, hi = np.take_along_axis(lo, order, 1), np.take_along_axis(hi, order, 1)
    prev = np.concatenate([np.full((len(X), 1), -np.inf), np.maximum.accumulate(hi, axis=1)[:, :-1]], axis=1)
    st = np.maximum(lo, prev)
    seg = hi > st
    st, en = np.where(seg, st, 0.0), np.where(seg, hi, 0.0)
    L = (en - st).sum(1)
    z1 = ((en ** 2 - st ** 2) / 2).sum(1)
    V = L.sum() * h * h
    c = np.array([(X * L).sum(), (Y * L).sum(), z1.sum()]) * h * h / V
    return float(V), c


def clump_outer_radius(spheres, nn=96) -> float:
    """Outer radius (farthest sphere surface from the centroid) of a clump scaled to unit volume
    (pi/6), as the program computes it (ShapeLibrary.ClumpFromSpheres); the union volume and the
    centroid by the column method (about 0.1 % at 96 x 96 columns)."""
    sp = np.asarray(spheres, float)
    V, c = _union_centroid_volume(sp, nn)
    k = (UNIT_VOLUME / V) ** (1 / 3)
    return float((np.linalg.norm(sp[:, :3] - c, axis=1) + sp[:, 3]).max() * k)


FIT_MARGIN = 1.05      # on the sampled outer radius: the program's shapes are another random draw
VARIATION_CLAMP = 2.0  # the program clamps each Variation draw to 2 standard deviations
SLIVER_RATIO = 0.05    # the program draws a polyhedron's points again while its hull has less than
                       # this share of the volume of its ellipsoid (semi-axes e f, f, 1): MinHullShare
BOUND_SAMPLES_MIN = 1000
BOUND_SAMPLES_MAX = 6000
FIT_MARGIN_LOW_CORNERS = 1.10   # polyhedra of 8 corners or fewer: a long tail (program: 1.71 in 1600
                                # Corners 4 shapes; 20 000 drawn here: 99.9 % below 1.62, largest 1.72)
_BOUND_MEMO: dict = {}
BOUND_SAMPLES_PER_SHAPE = 10   # samples per shape the program makes (Shapes x seeds)


def _clamped_normal(r):
    return float(np.clip(r.normal(), -VARIATION_CLAMP, VARIATION_CLAMP))


def _hull_outer_radius_from(p, simplices) -> float:
    """hull_outer_radius for points `p` whose convex hull has these triangles (a stretch keeps them)."""
    inside = p.mean(0)
    a, b, c = (p[simplices[:, k]] - inside for k in range(3))
    det = np.abs(np.einsum("ij,ij->i", a, np.cross(b, c)))
    vol = det.sum() / 6
    cen = ((a + b + c) * det[:, None]).sum(0) / 24 / vol + inside
    verts = np.unique(simplices)
    return float(np.linalg.norm(p[verts] - cen, axis=1).max() * (UNIT_VOLUME / vol) ** (1 / 3))


_TETRA = np.array([[0, 1, 2], [0, 1, 3], [0, 2, 3], [1, 2, 3]])


def draw_polyhedron(s: dict, r, with_radius: bool = False):
    """Points of one Polyhedron drawn from settings `s` by the program's rule (ShapeLibrary.Build):
    corner count round(Corners x exp(0.5 x Variation x g1)) in [4, 129], e = max(1, Elongation x
    exp(0.5 x Variation x g2)), f = max(1, Flatness x exp(0.5 x Variation x g3)), each g a standard
    normal clamped to [-2, 2]; corners spread over the unit sphere and stretched to (e f, f, 1). The
    point set is drawn again (same corner count, e and f) while the hull holds less than SLIVER_RATIO
    of the ellipsoid's volume. with_radius: (points, outer radius at unit volume)."""
    ConvexHull, _ = _scipy_hull()
    v = s["Variation"]
    c = int(np.clip(round(s["Corners"] * np.exp(0.5 * v * _clamped_normal(r))), 4, 129))
    e = max(1.0, s["Elongation"] * np.exp(0.5 * v * _clamped_normal(r)))
    fl = max(1.0, s["Flatness"] * np.exp(0.5 * v * _clamped_normal(r)))
    for _ in range(10000):
        unit = _spread_on_sphere(c, r)
        if c == 4:          # a tetrahedron: every corner is on the hull
            vol, simplices = abs(np.linalg.det(unit[1:] - unit[0])) / 6, _TETRA
        else:
            hull = ConvexHull(unit)
            vol, simplices = hull.volume, hull.simplices
        # the stretch scales hull and ellipsoid alike, so the ratio is the unit sphere's
        if vol >= SLIVER_RATIO * 4.0 / 3.0 * np.pi:
            pts = unit * np.array([e * fl, fl, 1.0])
            return (pts, _hull_outer_radius_from(pts, simplices)) if with_radius else pts
    raise ValueError("no polyhedron of these settings passes the sliver rule in 10000 draws")


def outer_radius_cap(s: dict) -> float:
    """The largest outer radius, at unit volume, a Polyhedron of settings `s` can have under the
    program's rules: corners lie within the ellipsoid (e f, f, 1), so no two points are farther apart
    than 2 e f; the hull holds at least SLIVER_RATIO x 4/3 pi e f^2, so scaling it to pi/6 multiplies
    lengths by at most (2.5 / (e f^2))^(1/3) at 0.05. Hence r <= 2 (0.125 / SLIVER_RATIO)^(1/3)
    e^(2/3) f^(1/3), with e and f at their largest, Elongation x exp(Variation) and Flatness x
    exp(Variation) (the draws are clamped to 2 standard deviations)."""
    e = s["Elongation"] * np.exp(s["Variation"])
    f = s["Flatness"] * np.exp(s["Variation"])
    return float(2 * (0.125 / SLIVER_RATIO) ** (1 / 3) * e ** (2 / 3) * f ** (1 / 3))


def draw_clump(s: dict, r) -> np.ndarray:
    """Spheres (x, y, z, r) of one Clump drawn from settings `s` by the program's rule: satellite
    size and distance each varied by exp(Variation x 0.5 x a normal draw clamped to +/- 2)."""
    v = s["Variation"]
    sp = [[0.0, 0.0, 0.0, 1.0]]
    for d in _spread_on_sphere(s["Spheres"] - 1, r):
        q = float(np.clip(s["SizeRatio"] * np.exp(v * 0.5 * _clamped_normal(r)), 0.05, 1.0))
        dist = min(s["Spread"] * np.exp(v * 0.5 * _clamped_normal(r)), 0.98 * (1 + q))
        sp.append([*(d * dist), q])
    return np.asarray(sp)


def bound_samples(settings: dict, seeds: int = 3) -> int:
    """Shapes drawn for the outer-radius estimate: BOUND_SAMPLES_PER_SHAPE x the shapes the program
    makes over all seeds (Shapes x seeds), between BOUND_SAMPLES_MIN and BOUND_SAMPLES_MAX; the most
    for polyhedra of 8 corners or fewer, whose outer radius has a long tail."""
    n = BOUND_SAMPLES_PER_SHAPE * int(settings.get("Shapes", 50)) * max(1, int(seeds))
    if settings.get("Corners", 99) <= 8:
        n = BOUND_SAMPLES_MAX
    return int(min(BOUND_SAMPLES_MAX, max(BOUND_SAMPLES_MIN, n)))


def outer_radius_bound(kind: str, settings: dict | None = None, files=None, samples: int | None = None,
                       rng=0, seeds: int = 3) -> float:
    """An estimate, at unit size, of the largest outer radius among the shapes the program makes for
    these settings or files: the program's fit rule (spec 9.3) needs the longest grain, 2 x outer
    radius x largest diameter, to fit across the container.

    Files: the exact value of each file's shape, the largest. Settings: `samples` shapes (by default
    `bound_samples`: 10 x Shapes x seeds, 1000 to 6000, 6000 at 8 corners or fewer) are drawn by the
    program's rule (`draw_polyhedron`, `draw_clump`), at every Variation, and the largest outer
    radius x FIT_MARGIN = 1.05 (1.10 at 8 corners or fewer) is returned, for polyhedra at most `outer_radius_cap`. It is an
    estimate, not a bound: the program draws its own shapes from another random stream, and a rare
    one can be longer (up to the cap). Sphere: 0.5."""
    if kind == "Sphere":
        return 0.5
    if files:
        vals = []
        for f in files:
            if kind == "Polyhedron":
                vals.append(hull_outer_radius(read_points_file(f)))
            else:
                vals.append(clump_outer_radius(read_clump_file(f)))
        return float(max(vals))
    s = check_settings(kind, settings or {})
    if kind == "Clump" and s["Spheres"] == 1:
        return 0.5
    n = samples if samples is not None else bound_samples(s, seeds)
    key = (kind, tuple(sorted(s.items())), n, rng)
    if key in _BOUND_MEMO:
        return _BOUND_MEMO[key]
    r = np.random.default_rng(rng)
    worst = 0.0
    for _ in range(n):
        if kind == "Polyhedron":
            worst = max(worst, draw_polyhedron(s, r, with_radius=True)[1])
        else:
            worst = max(worst, clump_outer_radius(draw_clump(s, r), nn=64))
    low = kind == "Polyhedron" and s["Corners"] <= 8
    est = worst * (FIT_MARGIN_LOW_CORNERS if low else FIT_MARGIN)
    if kind == "Polyhedron":
        est = min(est, outer_radius_cap(s))         # never above what the program's rules allow
    _BOUND_MEMO[key] = float(est)
    return _BOUND_MEMO[key]


def check_shape_file(kind: str, path: str) -> int:
    """Read a shape file as the program will and check it: a polyhedron's points enclose a volume
    and their hull has at most 255 faces; a clump has 1 to 64 spheres that overlap into one piece.
    Returns the number of rows. ValueError names the file and the problem."""
    if kind == "Polyhedron":
        p = read_points_file(path)
        try:
            hull_outer_radius(p)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from None
        return len(p)
    sp = read_clump_file(path)
    if len(sp) > 64:
        raise ValueError(f"{path}: a clump of {len(sp)} spheres; the program takes at most 64")
    n, seen, todo = len(sp), {0}, [0]
    while todo:
        i = todo.pop()
        for j in range(n):
            if j not in seen and np.linalg.norm(sp[i, :3] - sp[j, :3]) < sp[i, 3] + sp[j, 3]:
                seen.add(j)
                todo.append(j)
    if len(seen) < n:
        raise ValueError(f"{path}: {n - len(seen)} of the {n} spheres do not overlap the others; a clump must be one piece")
    return n


def _stat_values(v, name, where):
    vals = [v] if isinstance(v, (int, float)) and not isinstance(v, bool) else v
    if not isinstance(vals, list) or not vals or not all(
            isinstance(x, (int, float)) and not isinstance(x, bool) and np.isfinite(x) and x > 0 for x in vals):
        raise ValueError(f"{where}: {name} must be a positive number (the median) or a list of positive "
                         f"numbers (one per outline), not {v!r}")
    return [float(x) for x in vals]


def parse_shape(entry: dict, where: str, base: str, resolve=None) -> dict | None:
    """The grain shape of a powder from its `shape`, `shape_settings`, `shape_file` and `shape_from`
    keys (a card's [[powder]] or a library powder file); None when none is given. Paths are taken
    relative to `base`; `resolve(path)`, when given, turns a shape_file into an absolute path or
    raises ValueError (the caller's containment rule). ValueError names the key and what to change.

    Returns {"type": "Sphere" | "Polyhedron" | "Clump", "settings": {...} (every setting, defaults
    filled in) or None, "files": [absolute paths] or None, "from": the statistics or None,
    "suggested": suggest_settings' answer or None, "parameters": the Parameters text}."""
    if not any(k in entry for k in SHAPE_KEYS):
        return None
    raw = entry.get("shape")
    if raw is not None and (not isinstance(raw, str) or raw.strip().lower() not in SHAPE_TYPES):
        near = _nearest(str(raw), list(SHAPE_TYPES)) if isinstance(raw, str) else None
        raise ValueError(f"{where}: shape = {shown(raw)} is not one of \"sphere\", \"polyhedron\", \"clump\""
                         + (f"; did you mean {near!r}?" if near else ""))
    kind = SHAPE_TYPES[raw.strip().lower()] if raw is not None else None
    settings_in = entry.get("shape_settings")
    if settings_in is not None and not isinstance(settings_in, dict):
        raise ValueError(f"{where}: shape_settings must be a table, e.g. "
                         "shape_settings = { Corners = 12, Elongation = 1.4 }")
    files = entry.get("shape_file")
    stats = entry.get("shape_from")
    out = {"type": kind, "settings": None, "files": None, "from": None, "suggested": None, "parameters": ""}
    if files is not None:
        if stats is not None or settings_in is not None:
            raise ValueError(f"{where}: shape_file gives the shapes by itself; leave out "
                             + " and ".join(k for k in ("shape_settings", "shape_from") if k in entry))
        if kind not in ("Polyhedron", "Clump"):
            raise ValueError(f"{where}: shape_file needs shape = \"polyhedron\" (rows x,y,z) or "
                             "shape = \"clump\" (rows x,y,z,r)")
        names = [files] if isinstance(files, str) else files
        if not isinstance(names, list) or not names or not all(isinstance(f, str) and f.strip() for f in names):
            raise ValueError(f"{where}: shape_file must be a path in quotes or a list of them")
        paths = []
        for f in names:
            fp = resolve(f) if resolve is not None else os.path.normpath(f if os.path.isabs(f) else os.path.join(base, f))
            if not os.path.isfile(fp):
                raise ValueError(f"{where}: shape_file {f!r} not found (looked for {fp})")
            try:
                check_shape_file(kind, fp)
            except ValueError as exc:
                raise ValueError(f"{where}: shape_file: {exc}") from None
            paths.append(fp)
        out["files"] = paths
        out["parameters"] = "File = " + "; ".join(f"shapes/<file {k + 1}>" for k in range(len(paths)))
        return out
    if stats is not None:
        if not isinstance(stats, dict):
            raise ValueError(f"{where}: shape_from must be a table, e.g. shape_from = "
                             "{ aspect = 1.35, circularity = 0.78, solidity = 0.95 }")
        for k in stats:
            if k not in STAT_KEYS + ("outlines",):
                near = _nearest(k, STAT_KEYS + ("outlines",))
                raise ValueError(f"{where}: shape_from: unknown key {shown(k)}" + (f"; did you mean {near!r}?" if near else "")
                                 + " (it takes aspect, circularity, solidity and outlines)")
        if "aspect" not in stats:
            raise ValueError(f"{where}: shape_from needs aspect (major / minor axis of the outlines)")
        vals = {k: _stat_values(stats[k], k, f"{where} shape_from") for k in STAT_KEYS if k in stats}
        if min(vals["aspect"]) < 1:
            raise ValueError(f"{where}: shape_from aspect {min(vals['aspect']):g} is below 1; aspect is the major / "
                             "minor axis of an outline, at least 1 (minor / major was given? use 1 / value)")
        if "solidity" in vals and max(vals["solidity"]) > 1.0:
            raise ValueError(f"{where}: shape_from solidity {max(vals['solidity']):g} is above 1; solidity is area / "
                             "convex area, at most 1 (a percentage? divide by 100)")
        if "circularity" in vals and max(vals["circularity"]) > 1.1:
            raise ValueError(f"{where}: shape_from circularity {max(vals['circularity']):g} is above 1.1; "
                             "circularity is 4 pi area / perimeter^2, at most about 1 (a percentage? divide by 100)")
        if "outlines" in stats:
            n_out = stats["outlines"]
            if isinstance(n_out, bool) or not isinstance(n_out, int) or n_out < 1:
                raise ValueError(f"{where}: shape_from outlines must be the number of outlines measured")
        sug = suggest_settings(vals["aspect"], vals.get("circularity"), vals.get("solidity"))
        if kind is not None and kind != sug["type"]:
            raise ValueError(f"{where}: shape = {raw!r} but the statistics suggest a {sug['type']} "
                             f"(solidity {'below' if sug['type'] == 'Clump' else 'at or above'} 0.93); "
                             "leave shape out, or give shape_settings without shape_from")
        kind = sug["type"]
        merged = dict(sug["settings"])
        given = check_settings(kind, settings_in or {}, f"{where} shape_settings") if settings_in else {}
        for k in (settings_in or {}):
            name = next(n for n in SETTINGS[kind] if _norm(n) == _norm(k))
            merged[name] = given[name]
        out.update(type=kind, settings=check_settings(kind, merged, f"{where} shape_settings"),
                   suggested=sug, overridden=sorted(next(n for n in SETTINGS[kind] if _norm(n) == _norm(k))
                                                    for k in (settings_in or {})),
                   **{"from": {**{k: (v[0] if len(v) == 1 else v) for k, v in vals.items()},
                               **({"outlines": stats["outlines"]} if "outlines" in stats else {})}})
        out["parameters"] = parameters_text(kind, out["settings"])
        return out
    if kind is None:
        raise ValueError(f"{where}: shape_settings needs shape = \"polyhedron\" or \"clump\"")
    if kind == "Sphere":
        if settings_in:
            raise ValueError(f"{where}: shape = \"sphere\" takes no shape_settings")
        return out
    out["settings"] = check_settings(kind, settings_in or {}, f"{where} shape_settings")
    out["parameters"] = parameters_text(kind, out["settings"])
    return out
