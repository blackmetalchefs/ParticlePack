"""Packing fraction of a sphere pack (docs/FANG_LAB_SPEC.md, section 8).

    from particula.results import load_pack
    from particula import density as dn
    pack = load_pack("Output1", drop_outside=True)
    dn.packing_fraction(pack, z0, z1)               # slab of the full container cross-section
    dn.packing_fraction(pack, z0, z1, radius=0.8)   # coaxial cylinder of radius 0.8
    dn.whole_pack(pack)                             # floor to the free surface
    dn.core_region(pack)                            # away from wall, floor and free surface
    dn.slab_profile(pack, thickness=0.5, step=0.25) # table of slabs up the pack

Packing fraction = solid volume inside the region / region volume. Solid volume is computed
from the spheres (centre, diameter = ScaleX), not from the mesh Unity draws.

Exactness
- A slab face cuts a sphere into spherical segments; their volume is the closed-form
  segment formula, exact to rounding.
- A sphere that lies wholly inside (or outside) the lateral boundary is handled exactly.
- A sphere cut by the lateral boundary (cylinder wall of the region, or the side walls of a
  Box) is integrated over height: the cross-section at height z is a disk, and its overlap
  with the region's cross-section (a circle or a rectangle) is a closed-form area. The
  integral over z is split at every height where the overlap changes form (tangencies), and
  each piece uses Gauss-Legendre in a cosine-mapped variable, which removes the (z - z_b)^1.5
  behaviour at the split points. The circle-overlap area is written as two circular
  segments with factored sagittas, so it keeps full precision when the region is much
  wider than the grain. With the default 16 nodes per piece the error per cut sphere is
  below 1e-8 of that sphere's volume; tests/test_density.py checks node doubling over 2000
  random cut spheres, closed-form cases, and a 50-digit mpmath reference for region radius
  / grain radius from 1 to 1e4 (measured worst case 6e-10). So the error in a packing
  fraction is below 1e-8 x (volume of cut spheres / region volume). Beyond a ratio of 1e4
  the bound has not been checked.

Input is checked: Results.dat rows with missing or non-finite positions or diameters, an
empty file and non-spherical grains are errors (see particula.results.load_pack).

Polyhedron and Clump grains (Shapes.json beside Results.dat, docs/FANG_LAB_SPEC.md 9.3) are taken
with their true shapes, and every grain's volume is its Volume column:
- `bulk_fraction`: sum of the Volume column / container volume up to the top: exact.
- A grain wholly inside a region counts its Volume (exact); one wholly outside counts 0. "Wholly" is
  judged on the grain's true extent (its placed vertices, or its spheres).
- A polyhedron cut only by horizontal planes (slab faces, the floor, the top) is clipped exactly
  (`shapes.clip_volume_below`). Slabs of the full cross-section and the whole pack are exact for
  polyhedra except those with a corner past the wall (resting up to about 3 % of d inside the wall
  mesh): the region's lateral boundary cuts them, so they go through the sampling below.
- A clump cut by any boundary, and a polyhedron cut by the lateral boundary of a region (the core
  region's cylinder, a slab of smaller radius), is approximated: the fraction of a regular grid of
  points inside the shape (`shapes.inside_points`, spacing 0.025 of the equal-volume diameter, about
  33 000 points per grain) that falls inside the region, times its Volume. Measured against a brute-
  force count (a lattice of spacing 0.01 d over the region, every point tested against every grain's
  true shape) on a small pack of 36 turned polyhedra and clumps (tests/test_w4_shapes_density.py):
  slabs and a core cylinder that cut 6 to 16 grains agreed with the count to 1e-4 to 3e-4 of the
  fraction, about the count's own spread (it moves by 2.6e-4 between lattice spacings 0.015 and 0.01).
  Per cut grain that is about 1e-3 of its volume, so for a region the error is about
  1e-3 x (volume of the cut grains / region volume).
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, asdict

import numpy as np

from .results import Container, Pack, load_pack

GL_NODES = 16
SAMPLE_SPACING = 0.025      # of the equal-volume diameter, for grains a region cuts (see above)


# ---------------------------------------------------------------------------
# Exact pieces
# ---------------------------------------------------------------------------
def segment_volume(cz, R, z0, z1):
    """Volume of each sphere (centre height cz, radius R) between the planes z0 < z1.

    V = pi * [R^2 u - u^3 / 3] evaluated between u = clip(z - cz, -R, R) at z0 and z1.
    """
    cz, R = np.asarray(cz, float), np.asarray(R, float)
    ua = np.clip(z0 - cz, -R, R)
    ub = np.clip(z1 - cz, -R, R)
    return np.pi * (R * R * (ub - ua) - (ub ** 3 - ua ** 3) / 3.0)


def _segment_area(R, h):
    """Area of the circular segment of a circle of radius R cut off by a chord at sagitta h
    (0 <= h <= 2R): R^2 (t - sin t) / 2 with central angle t. The half-chord sqrt(h (2R - h))
    and t = 2 atan2(half-chord, R - h) carry no cancellation, and t - sin t uses its series
    below t = 0.1, so a thin sliver of a huge circle keeps full relative precision."""
    R, h = np.broadcast_arrays(np.asarray(R, float), np.asarray(h, float))
    h = np.clip(h, 0.0, 2 * R)
    c = np.sqrt(h * (2 * R - h))
    t = 2 * np.arctan2(c, R - h)
    t2 = t * t
    series = t * t2 / 6 * (1 - t2 / 20 * (1 - t2 / 42 * (1 - t2 / 72 * (1 - t2 / 110))))
    f = np.where(t < 0.1, series, t - np.sin(t))
    return 0.5 * R * R * f


def lens_area(rho, dist, Rc):
    """Area of the disk (radius rho, centre at distance dist from the axis) inside the
    circle of radius Rc about the axis. Arrays broadcast.

    Partial overlap = segment of the small disk + segment of the circle, cut by their common
    chord. Sagittas in factored form (no difference of near-equal squares):
    h_disk = (Rc - dist + rho)(Rc + dist - rho) / (2 dist),
    h_circle = (rho - dist + Rc)(rho + dist - Rc) / (2 dist)."""
    rho, dist, Rc = np.broadcast_arrays(np.asarray(rho, float), np.asarray(dist, float),
                                        np.asarray(Rc, float))
    out = np.zeros(rho.shape)
    inside = dist + rho <= Rc
    out[inside] = np.pi * rho[inside] ** 2
    covers = (dist + Rc <= rho) & ~inside
    out[covers] = np.pi * Rc[covers] ** 2
    part = ~inside & ~covers & (dist < rho + Rc) & (rho > 0)
    if part.any():
        r, d, c = rho[part], dist[part], Rc[part]
        h_disk = (c - d + r) * (c + d - r) / (2 * d)
        h_circ = (r - d + c) * (r + d - c) / (2 * d)
        out[part] = _segment_area(r, h_disk) + _segment_area(c, h_circ)
    return out


def _chord_integral(s_lo, s_hi, rho):
    """Integral of sqrt(rho^2 - x^2) dx from s_lo to s_hi (|s| <= rho)."""
    def S(x):
        x = np.clip(x, -rho, rho)
        q = np.sqrt(np.maximum(rho * rho - x * x, 0))
        with np.errstate(invalid="ignore", divide="ignore"):
            a = np.where(rho > 0, np.arcsin(np.clip(x / np.where(rho > 0, rho, 1), -1, 1)), 0)
        return 0.5 * (x * q + rho * rho * a)
    return S(s_hi) - S(s_lo)


def rect_area(rho, cx, cy, x1, x2, y1, y2):
    """Area of the disk (radius rho, centre cx, cy) inside the rectangle [x1,x2] x [y1,y2].

    Closed form: integrate the chord length over x, split where the disk edge crosses
    y = y1 or y = y2; on each piece the chord ends are a constant or +-sqrt(rho^2 - x^2).
    """
    rho, cx, cy = np.broadcast_arrays(np.asarray(rho, float), np.asarray(cx, float),
                                      np.asarray(cy, float))
    shape = rho.shape
    rho, cx, cy = rho.ravel(), cx.ravel(), cy.ravel()
    lx1, lx2 = x1 - cx, x2 - cx           # rectangle in disk coordinates
    ly1, ly2 = y1 - cy, y2 - cy
    lo = np.maximum(lx1, -rho)
    hi = np.minimum(lx2, rho)
    w1 = np.sqrt(np.maximum(rho ** 2 - ly1 ** 2, 0))
    w2 = np.sqrt(np.maximum(rho ** 2 - ly2 ** 2, 0))
    pts = np.stack([lo, hi, -w1, w1, -w2, w2], axis=1)
    pts = np.clip(pts, lo[:, None], np.maximum(hi, lo)[:, None])
    pts.sort(axis=1)
    total = np.zeros(len(rho))
    for j in range(pts.shape[1] - 1):
        a, b = pts[:, j], pts[:, j + 1]
        m = 0.5 * (a + b)
        s = np.sqrt(np.maximum(rho ** 2 - m ** 2, 0))
        top_is_edge = s <= ly2               # upper end of the chord is the disk edge
        bot_is_edge = -s >= ly1
        up = np.where(top_is_edge, s, ly2)
        dn = np.where(bot_is_edge, -s, ly1)
        live = (b > a) & (up > dn)
        I_s = _chord_integral(a, b, rho)
        val = (np.where(top_is_edge, I_s, ly2 * (b - a)) - np.where(bot_is_edge, -I_s, ly1 * (b - a)))
        total += np.where(live, val, 0.0)
    return total.reshape(shape)


def _gl(n):
    x, w = np.polynomial.legendre.leggauss(n)
    u = 0.5 * (x + 1)                         # nodes on [0, 1]
    t = 0.5 * (1 - np.cos(np.pi * u))         # cosine map: dt/du = pi/2 sin(pi u)
    jw = 0.5 * w * 0.5 * np.pi * np.sin(np.pi * u)
    return t, jw


def _quad_volume(cz, R, z0, z1, rho0, area, n=GL_NODES):
    """Integral over z in [z0, z1] of area(rho(z), idx) for spheres cut by a lateral boundary.

    rho0: (m, k) cross-section radii at which the overlap changes form; the integral is split
    at the heights where rho(z) equals each of them.
    area(rho, rows): overlap area, rho of shape (m, q), rows indexes the spheres.
    """
    m = len(cz)
    if m == 0:
        return np.zeros(0)
    lo = np.maximum(z0, cz - R)
    hi = np.minimum(z1, cz + R)
    hi = np.maximum(hi, lo)
    h = np.sqrt(np.maximum(R[:, None] ** 2 - rho0 ** 2, 0))      # where rho(z) = rho0
    pts = np.concatenate([lo[:, None], hi[:, None], cz[:, None] - h, cz[:, None] + h], axis=1)
    pts = np.clip(pts, lo[:, None], hi[:, None])
    pts.sort(axis=1)
    a, b = pts[:, :-1], pts[:, 1:]                                 # (m, panels)
    t, jw = _gl(n)
    z = a[:, :, None] + (b - a)[:, :, None] * t                    # (m, panels, n)
    rho = np.sqrt(np.maximum(R[:, None, None] ** 2 - (z - cz[:, None, None]) ** 2, 0))
    A = area(rho.reshape(m, -1)).reshape(rho.shape)
    return np.einsum("ijk,k,ij->i", A, jw, b - a)


# ---------------------------------------------------------------------------
# Solid volume in a region
# ---------------------------------------------------------------------------
@dataclass
class Region:
    """z0 <= z <= z1 and, laterally, a coaxial cylinder of `radius` about `center`, or the
    rectangle `box` = (x1, x2, y1, y2). radius=None and box=None means no lateral limit."""
    z0: float
    z1: float
    radius: float | None = None
    center: tuple = (0.0, 0.0)
    box: tuple | None = None

    @property
    def volume(self) -> float:
        t = self.z1 - self.z0
        if self.box is not None:
            x1, x2, y1, y2 = self.box
            return (x2 - x1) * (y2 - y1) * t
        if self.radius is None:
            raise ValueError("region without a lateral limit has no volume")
        return np.pi * self.radius ** 2 * t


def solid_volume(x, y, z, d, region: Region, n=GL_NODES) -> float:
    """Volume of the spheres inside `region` (exact, see module docstring)."""
    return float(solid_volume_each(x, y, z, d, region, n).sum())


def solid_volume_each(x, y, z, d, region: Region, n=GL_NODES) -> np.ndarray:
    x, y, z, d = (np.asarray(a, float) for a in (x, y, z, d))
    R = d / 2
    out = np.zeros(len(d))
    hit = (z + R > region.z0) & (z - R < region.z1)
    if region.radius is None and region.box is None:
        out[hit] = segment_volume(z[hit], R[hit], region.z0, region.z1)
        return out
    if region.box is not None:
        x1, x2, y1, y2 = region.box
        full = hit & (x - R >= x1) & (x + R <= x2) & (y - R >= y1) & (y + R <= y2)
        none = (x + R <= x1) | (x - R >= x2) | (y + R <= y1) | (y - R >= y2)
        cut = hit & ~full & ~none
        out[full] = segment_volume(z[full], R[full], region.z0, region.z1)
        if cut.any():
            cx, cy = x[cut], y[cut]
            dx = np.stack([x1 - cx, x2 - cx], 1)
            dy = np.stack([y1 - cy, y2 - cy], 1)
            corners = np.hypot(dx[:, :, None], dy[:, None, :]).reshape(-1, 4)
            rho0 = np.concatenate([np.abs(dx), np.abs(dy), corners], axis=1)

            def area(rho):
                return rect_area(rho, cx[:, None], cy[:, None], x1, x2, y1, y2)
            out[cut] = _quad_volume(z[cut], R[cut], region.z0, region.z1, rho0, area, n)
        return out
    Rc = float(region.radius)
    dist = np.hypot(x - region.center[0], y - region.center[1])
    full = hit & (dist + R <= Rc)
    cut = hit & ~full & (dist - R < Rc)
    out[full] = segment_volume(z[full], R[full], region.z0, region.z1)
    if cut.any():
        dc = dist[cut]
        rho0 = np.stack([np.abs(Rc - dc), Rc + dc], axis=1)

        def area(rho):
            return lens_area(rho, dc[:, None], Rc)
        out[cut] = _quad_volume(z[cut], R[cut], region.z0, region.z1, rho0, area, n)
    return out


# ---------------------------------------------------------------------------
# Pack-level helpers
# ---------------------------------------------------------------------------
def _lateral(pack: Pack, radius):
    c = pack.container
    if c.type == "Box":
        if radius is not None:
            return dict(radius=float(radius), center=c.center)
        sx, sy = c.size[0], c.size[1]
        return dict(box=(c.center[0] - sx / 2, c.center[0] + sx / 2,
                         c.center[1] - sy / 2, c.center[1] + sy / 2))
    r = c.radius if radius is None else float(radius)
    if r is None:
        raise ValueError("container radius unknown: pass radius= or load with diameter=")
    return dict(radius=r, center=c.center)


def packing_fraction(pack: Pack, z0: float, z1: float, radius: float | None = None) -> float:
    """Solid fraction between heights z0 and z1, over the full container cross-section
    (radius=None) or a coaxial cylinder of the given radius."""
    if z1 <= z0:
        raise ValueError("need z1 > z0")
    reg = Region(z0, z1, **_lateral(pack, radius))
    return pack_solid_volume(pack, reg)[0] / reg.volume


def _shaped(pack) -> np.ndarray:
    return pack.shaped if hasattr(pack, "shaped") else np.zeros(len(pack), bool)


def pack_solid_volume(pack: Pack, region: Region, spacing: float = SAMPLE_SPACING) -> tuple[float, int]:
    """(solid volume of the pack inside `region`, number of grains approximated by points).
    Spheres exactly (solid_volume_each); Polyhedron and Clump grains by their true shapes (see the
    module docstring)."""
    shaped = _shaped(pack)
    plain = ~shaped
    total = float(solid_volume_each(pack.x[plain], pack.y[plain], pack.z[plain], pack.d[plain], region).sum())
    if not shaped.any():
        return total, 0
    from . import shapes as sh
    pos, rot, sc = sh.grain_frames(pack)
    vol = pack.volume
    approx = 0
    for i in np.nonzero(shaped)[0]:
        shape = pack.shapes.shapes[pack.shape_id[i]]
        kind, g = sh.placed_shape(shape, pos[i], rot[i], sc[i])
        if kind == "poly":
            zlo, zhi = g[:, 2].min(), g[:, 2].max()
            pts_xy, pad = g[:, :2], np.zeros(len(g))
        else:
            zlo, zhi = (g[:, 2] - g[:, 3]).min(), (g[:, 2] + g[:, 3]).max()
            pts_xy, pad = g[:, :2], g[:, 3]
        if zhi <= region.z0 or zlo >= region.z1:
            continue
        rb = shape.outer_radius * float(np.abs(sc[i]).max())       # bounding sphere about the centre
        if region.box is not None:
            x1, x2, y1, y2 = region.box
            if pos[i][0] + rb <= x1 or pos[i][0] - rb >= x2 or pos[i][1] + rb <= y1 or pos[i][1] - rb >= y2:
                continue
        elif region.radius is not None:
            if np.hypot(pos[i][0] - region.center[0], pos[i][1] - region.center[1]) - rb >= region.radius:
                continue
        lat = _lateral_state(pts_xy, pad, region)
        if lat == "out":
            continue
        z_inside = zlo >= region.z0 and zhi <= region.z1
        if lat == "in" and z_inside:
            total += float(vol[i])
            continue
        if lat == "in" and kind == "poly":
            v, f = g - pos[i], shape.faces
            part = sh.clip_volume_below(v, f, region.z1 - pos[i][2]) - sh.clip_volume_below(v, f, region.z0 - pos[i][2])
            whole = sh.polyhedron_volume(v, f)
            total += float(vol[i]) * part / whole
            continue
        p = sh.place(sh.inside_points(shape, spacing), pos[i], rot[i], sc[i])
        total += float(vol[i]) * float(_in_region(p, region).mean())
        approx += 1
    return total, approx


def _lateral_state(xy, pad, region: Region) -> str:
    """'in', 'out' or 'cut' for a grain's lateral extent (points xy, each with a radius pad; a
    polyhedron's convex hull is inside a convex region when its vertices are)."""
    if region.radius is None and region.box is None:
        return "in"
    if region.box is not None:
        x1, x2, y1, y2 = region.box
        lo = xy - pad[:, None]
        hi = xy + pad[:, None]
        if (lo[:, 0] >= x1).all() and (hi[:, 0] <= x2).all() and (lo[:, 1] >= y1).all() and (hi[:, 1] <= y2).all():
            return "in"
        if hi[:, 0].max() <= x1 or lo[:, 0].min() >= x2 or hi[:, 1].max() <= y1 or lo[:, 1].min() >= y2:
            return "out"
        return "cut"
    rho = np.hypot(xy[:, 0] - region.center[0], xy[:, 1] - region.center[1])
    if (rho + pad <= region.radius).all():
        return "in"
    if pad.any() and (rho - pad >= region.radius).all():
        return "out"
    return "cut"


def _in_region(p, region: Region) -> np.ndarray:
    ok = (p[:, 2] >= region.z0) & (p[:, 2] <= region.z1)
    if region.box is not None:
        x1, x2, y1, y2 = region.box
        ok &= (p[:, 0] >= x1) & (p[:, 0] <= x2) & (p[:, 1] >= y1) & (p[:, 1] <= y2)
    elif region.radius is not None:
        ok &= np.hypot(p[:, 0] - region.center[0], p[:, 1] - region.center[1]) <= region.radius
    return ok


def brute_force_volume(pack: Pack, region: Region, spacing: float = 0.01, offset=(0.3, 0.6, 0.1)) -> float:
    """Reference solid volume for checking: a lattice of the given spacing (absolute units) over the
    region's bounding box, each point counted once if it lies inside the region and inside any grain's
    true shape (spheres, polyhedra by their face planes, clumps by their spheres). Slow: for small packs."""
    from . import shapes as sh
    if region.box is not None:
        x1, x2, y1, y2 = region.box
    else:
        cx, cy = region.center
        x1, x2, y1, y2 = cx - region.radius, cx + region.radius, cy - region.radius, cy + region.radius
    o = np.asarray(offset, float) * spacing
    gx = np.arange(x1 + o[0], x2, spacing)
    gy = np.arange(y1 + o[1], y2, spacing)
    gz = np.arange(region.z0 + o[2], region.z1, spacing)
    filled = np.zeros((len(gx), len(gy), len(gz)), bool)
    have = getattr(pack, "shapes", None) is not None
    if have:
        pos, rot, sc = sh.grain_frames(pack)
    for i in range(len(pack)):
        shape = pack.shapes.shapes[pack.shape_id[i]] if (have and pack.shape_id[i] >= 0) else None
        R = pack.d[i] / 2 if shape is None or shape.type not in ("Polyhedron", "Clump") else shape.outer_radius * np.abs(sc[i]).max()
        c = np.array([pack.x[i], pack.y[i], pack.z[i]])
        ix = slice(*np.searchsorted(gx, [c[0] - R, c[0] + R]))
        iy = slice(*np.searchsorted(gy, [c[1] - R, c[1] + R]))
        iz = slice(*np.searchsorted(gz, [c[2] - R, c[2] + R]))
        X, Y, Z = np.meshgrid(gx[ix], gy[iy], gz[iz], indexing="ij")
        if X.size == 0:
            continue
        p = np.column_stack([X.ravel(), Y.ravel(), Z.ravel()])
        if shape is None or shape.type not in ("Polyhedron", "Clump"):
            inside = ((p - c) ** 2).sum(1) <= R * R
        else:
            body = ((p - pos[i]) @ rot[i]) / sc[i]          # back to the shape's frame
            inside = sh.contains(shape, body)
        filled[ix, iy, iz] |= inside.reshape(X.shape)
    X, Y = np.meshgrid(gx, gy, indexing="ij")
    if region.box is not None:
        lateral = (X >= x1) & (X <= x2) & (Y >= y1) & (Y <= y2)
    else:
        lateral = np.hypot(X - region.center[0], Y - region.center[1]) <= region.radius
    zok = (gz >= region.z0) & (gz <= region.z1)
    return float((filled & lateral[:, :, None] & zok[None, None, :]).sum() * spacing ** 3)


def surface_height(pack: Pack, cell: float | None = None) -> float:
    """Height of the free surface: the median, over xy cells of side `cell` (default two
    volume-weighted mean diameters) whose centres lie inside the container, of the highest
    grain top (z + d/2) among grains centred in that cell."""
    d = pack.d
    dv = float((d ** 4).sum() / (d ** 3).sum())
    cell = 2 * dv if cell is None else float(cell)
    c = pack.container
    ix = np.floor((pack.x - c.center[0]) / cell).astype(int)
    iy = np.floor((pack.y - c.center[1]) / cell).astype(int)
    top = pack.z + d / 2
    if _shaped(pack).any():
        from .shapes import extents
        top = extents(pack)[1]          # a Polyhedron's or Clump's own top
    key = ix * 100003 + iy
    order = np.lexsort((top, key))
    k_sorted = key[order]
    last = np.r_[k_sorted[1:] != k_sorted[:-1], True]
    sel = order[last]
    cxs = (ix[sel] + 0.5) * cell
    cys = (iy[sel] + 0.5) * cell
    if c.type == "Cylinder" and c.radius is not None:
        ok = np.hypot(cxs, cys) <= c.radius
    elif c.type == "Box":
        ok = (np.abs(cxs) <= c.size[0] / 2) & (np.abs(cys) <= c.size[1] / 2)
    else:
        ok = np.ones(len(sel), bool)
    if not ok.any():
        ok[:] = True
    return float(np.median(top[sel][ok]))


def volume_weighted_diameter(pack: Pack) -> float:
    """sum(d^4) / sum(d^3): the mean diameter weighted by grain volume (D[4,3])."""
    return float((pack.d ** 4).sum() / (pack.d ** 3).sum())


@dataclass
class Measure:
    name: str
    z0: float
    z1: float
    radius: float | None
    region_volume: float
    solid_volume: float
    fraction: float
    margins: dict | None = None      # core only: wall, floor and surface margins used
    warning: str | None = None       # core only: set when the region is too small to trust
    approx_grains: int = 0           # Polyhedron or Clump grains cut by the region and approximated


def _measure(pack, name, z0, z1, radius=None) -> Measure:
    if not (np.isfinite(z0) and np.isfinite(z1)) or z1 <= z0:
        raise ValueError(f"{name}: need z1 > z0 (got z0 = {z0:g}, z1 = {z1:g})")
    reg = Region(z0, z1, **_lateral(pack, radius))
    vs, approx = pack_solid_volume(pack, reg)
    return Measure(name, float(z0), float(z1), reg.radius, reg.volume, vs, vs / reg.volume,
                   approx_grains=approx)


def bulk_fraction(pack: Pack, top: float | None = None) -> float:
    """Sum of the grains' Volume column / volume of the container from the floor to `top` (default:
    surface_height): the apparent packing fraction a graduated cylinder gives, every grain counted
    whole. Exact for every type. Spheres count pi d^3 / 6, not their Volume column: builds before
    1.4 wrote the faceted sphere mesh's volume there, 2.2 % low. Other grains count their Volume
    column (Polyhedron, Clump: the true volume), or pi d^3 / 6 when there is none."""
    top = surface_height(pack) if top is None else float(top)
    c = pack.container
    vol = np.pi / 6 * pack.d ** 3
    if getattr(pack, "volume", None) is not None:
        vol = np.where(_true_spheres(pack), vol, pack.volume)
    area = c.size[0] * c.size[1] if c.type == "Box" else np.pi * c.radius ** 2
    return float(np.sum(vol) / (area * (top - c.floor_z)))


def _true_spheres(pack: Pack) -> np.ndarray:
    """Grains that are spheres: listed as Sphere in Shapes.json, or, for a grain Shapes.json does not
    list (or a pack without it), equal ScaleX, ScaleY, ScaleZ (within 1e-6 relative)."""
    n = len(pack)
    t = pack.table
    if t is not None and all(k in t for k in ("ScaleX", "ScaleY", "ScaleZ")):
        sc = t[["ScaleX", "ScaleY", "ScaleZ"]].to_numpy(float)
        round_ = (sc.max(axis=1) - sc.min(axis=1)) <= 1e-6 * sc.max(axis=1)
    else:
        round_ = np.ones(n, bool)
    if pack.shapes is None or pack.shape_id is None:
        return round_
    kind = np.array([pack.shapes.shapes[i].type if i >= 0 else "" for i in pack.shape_id], object)
    return np.where(kind == "", round_, kind == "Sphere")


def whole_pack(pack: Pack, top: float | None = None) -> Measure:
    """Floor to `top` (default: surface_height), full cross-section."""
    top = surface_height(pack) if top is None else float(top)
    return _measure(pack, "whole", pack.container.floor_z, top)


def default_core_margins(pack: Pack, top: float | None = None) -> dict:
    """Default core margins.

    wall = min(2 D43, R / 2): ordering against a flat or curved wall in a random sphere pack
    dies out within about two diameters of the grains that carry most of the volume (D43 =
    volume-weighted mean diameter). The cap at half the radius (half the smaller half-width
    of a Box) keeps a core of at least a quarter of the cross-section in narrow containers,
    such as an inner diameter of 2.5 with grains up to 1.
    floor = surface = min(2 D43, H / 4), H = top - floor: the same reasoning, capped so that
    at least half the pack height remains.
    """
    dv = volume_weighted_diameter(pack)
    c = pack.container
    half = c.radius if c.type != "Box" else min(c.size[0], c.size[1]) / 2
    top = surface_height(pack) if top is None else float(top)
    h = max(top - c.floor_z, 0.0)
    return {"wall": min(2 * dv, half / 2), "floor": min(2 * dv, h / 4),
            "surface": min(2 * dv, h / 4)}


def core_region(pack: Pack, wall: float | None = None, floor: float | None = None,
                surface: float | None = None, top: float | None = None) -> Measure:
    """Coaxial cylinder kept `wall` from the container wall, from `floor` above the floor
    to `surface` below the free surface. Margins left as None take default_core_margins.
    The margins used are in the result's `margins`. Raises ValueError when the core is
    empty."""
    top = surface_height(pack) if top is None else float(top)
    dm = default_core_margins(pack, top)
    wall = dm["wall"] if wall is None else float(wall)
    floor = dm["floor"] if floor is None else float(floor)
    surface = dm["surface"] if surface is None else float(surface)
    c = pack.container
    if c.type == "Box":
        r = min(c.size[0], c.size[1]) / 2 - wall
    else:
        r = c.radius - wall
    z0, z1 = c.floor_z + floor, top - surface
    if r <= 0 or z1 <= z0:
        raise ValueError(f"core region is empty (radius {r:.4g}, z {z0:.4g}..{z1:.4g} with "
                         f"margins wall {wall:.4g}, floor {floor:.4g}, surface {surface:.4g})")
    m = _measure(pack, "core", z0, z1, r)
    m.margins = {"wall": wall, "floor": floor, "surface": surface}
    d43 = volume_weighted_diameter(pack)
    if r < 2 * d43:
        # a core about one coarse grain wide samples a handful of grains: measured 5 to 8 points
        # high, with a spread of up to 18 points, on the lab's 2.5-wide containers
        m.warning = (f"core radius {r:.3g} is under 2 volume-weighted grain diameters ({d43:.3g}); "
                     "the value is noisy and reads high. Use a wider container or the whole-pack value.")
    elif z1 - z0 < 2 * d43:
        # a core a fraction of a grain tall samples one layer of grains: a monosized pack read 63 %
        # in such a core against 48 % for the whole pack
        m.warning = (f"core height {z1 - z0:.3g} is under 2 volume-weighted grain diameters ({d43:.3g}); "
                     "the value samples about one layer and is not to be trusted. Use a taller pack "
                     "or the whole-pack value.")
    return m


def slab_profile(pack: Pack, thickness: float, step: float | None = None,
                 start: float | None = None, stop: float | None = None,
                 radius: float | None = None) -> list[Measure]:
    """Slabs [start + k*step, start + k*step + thickness] while the slab top <= stop.

    Defaults: step = thickness, start = floor, stop = surface_height(pack).
    thickness and step must be positive and finite.
    """
    thickness = float(thickness)
    step = thickness if step is None else float(step)
    if not (np.isfinite(thickness) and thickness > 0):
        raise ValueError(f"slab thickness must be positive, got {thickness:g}")
    if not (np.isfinite(step) and step > 0):
        raise ValueError(f"slab step must be positive, got {step:g}")
    start = pack.container.floor_z if start is None else float(start)
    stop = surface_height(pack) if stop is None else float(stop)
    out = []
    k = 0
    while start + k * step + thickness <= stop + 1e-12:
        z0 = start + k * step
        out.append(_measure(pack, f"slab{k + 1}", z0, z0 + thickness, radius))
        k += 1
    return out


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def _finite(obj):
    """Copy of obj with every non-finite float replaced by None (JSON has no NaN)."""
    if isinstance(obj, dict):
        return {k: _finite(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_finite(v) for v in obj]
    if isinstance(obj, (float, np.floating)):
        return float(obj) if np.isfinite(obj) else None
    if isinstance(obj, np.integer):
        return int(obj)
    return obj


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m particula.density",
                                 description="Packing fraction of a Particula sphere pack.")
    ap.add_argument("results", help="Results.dat or the folder holding it")
    ap.add_argument("--container", choices=["cylinder", "box"],
                    help="container type (when there is no RunInfo.json)")
    ap.add_argument("--diameter", type=float, help="cylinder inner diameter")
    ap.add_argument("--size", type=float, nargs=2, metavar=("X", "Y"), help="box inner size")
    ap.add_argument("--params", help="parameter file to read Container Type and Container "
                    "Scale from (ignored when Modify Scale Automatically = True)")
    ap.add_argument("--allow-nonspheres", action="store_true",
                    help="treat non-spherical grains as spheres of equal volume")
    ap.add_argument("--top", type=float, help="top of the whole-pack region "
                    "(default: free-surface height)")
    ap.add_argument("--core", action="store_true",
                    help="require a core region (exit 1 if it is empty)")
    ap.add_argument("--margin", type=float, help="core margin from wall, floor and surface "
                    "(default: see default_core_margins); implies --core")
    ap.add_argument("--slab", type=float, help="slab thickness; adds a height profile")
    ap.add_argument("--step", type=float, help="slab step (default: the thickness)")
    ap.add_argument("--start", type=float, help="first slab bottom (default: floor)")
    ap.add_argument("--radius", type=float, help="slab radius (default: container radius)")
    ap.add_argument("--keep-outside", action="store_true",
                    help="keep grains whose centres are outside the container")
    ap.add_argument("--json", action="store_true", help="print JSON instead of a table")
    a = ap.parse_args(argv)
    if a.container == "box" and a.size is None:
        ap.error("--container box needs --size X Y")
    if a.container == "cylinder" and a.diameter is None:
        ap.error("--container cylinder needs --diameter")

    try:
        pack = load_pack(a.results, diameter=a.diameter, container=a.container, size=a.size,
                         params=a.params, allow_nonspheres=a.allow_nonspheres, quiet=True)
        n_out = int(pack.outside().sum())
        if not a.keep_outside:
            pack = pack.inside()
        top = surface_height(pack) if a.top is None else a.top
        whole = whole_pack(pack, top)
        slabs = []
        if a.slab is not None:
            slabs = slab_profile(pack, a.slab, a.step, a.start, top, a.radius)
    except ValueError as e:
        ap.error(str(e))
    asked_core = a.core or a.margin is not None
    core, core_reason = None, None
    try:
        core = core_region(pack, a.margin, a.margin, a.margin, top)
    except ValueError as e:
        core_reason = str(e)
    c = pack.container
    cont = {"type": c.type, "radius": c.radius, "size": None if c.size is None else list(c.size),
            "floor_z": c.floor_z, "source": c.source}
    head = {"results": pack.path, "grains": len(pack),
            "dropped_outside": 0 if a.keep_outside else n_out, "container": cont,
            "notes": pack.notes, "surface_height": top}
    code = 1 if (asked_core and core is None) else 0
    if a.json:
        doc = {**head, "whole": asdict(whole), "core": None if core is None else asdict(core),
               "core_reason": core_reason, "slabs": [asdict(r) for r in slabs]}
        print(json.dumps(_finite(doc), indent=2, allow_nan=False))
        return code
    for note in pack.notes:
        print(f"note: {note}")
    shape = (f"radius {c.radius:.4f}" if c.type != "Box"
             else f"box {c.size[0]:.4g} x {c.size[1]:.4g}")
    print(f"{pack.path}: {len(pack)} grains ({head['dropped_outside']} outside dropped), "
          f"container {shape} ({c.source}), surface {top:.4f}")
    print(f"{'region':<8} {'z0':>9} {'z1':>9} {'radius':>9} {'fraction':>9}")
    for r in [whole] + ([core] if core else []) + slabs:
        rr = "box" if r.radius is None else f"{r.radius:.4f}"
        print(f"{r.name:<8} {r.z0:9.4f} {r.z1:9.4f} {rr:>9} {r.fraction:9.4f}")
    if core is not None:
        mg = core.margins
        if core.warning:
            print("warning: " + core.warning, file=sys.stderr)
        print(f"core margins: wall {mg['wall']:.4g}, floor {mg['floor']:.4g}, "
              f"surface {mg['surface']:.4g}")
    else:
        print(f"core: none ({core_reason})")
    return code


if __name__ == "__main__":
    sys.exit(main())
