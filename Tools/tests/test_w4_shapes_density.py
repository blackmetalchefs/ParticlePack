"""Packing fraction of packs with Polyhedron and Clump grains (density.py, docs/FANG_LAB_SPEC.md 9.3).

A small pack is written by hand (Results.dat, Shapes.json, RunInfo.json): turned polyhedra and clumps
on a lattice in a cylinder, some cut by the slab faces, the core cylinder and the top. The reference
is a brute-force count: a lattice of spacing 0.015 over the region, every point tested against every
grain's true shape. Measured on this pack (the count moves by up to 2.6e-4 of the fraction between
lattice spacings 0.015 and 0.01, which limits how closely it checks):
- the whole container: every grain whole, the Volume column alone, agreement to 1e-6; tolerance 1e-3;
- slabs and the core cylinder that cut polyhedra (exactly clipped by planes, by grid points at the
  core's side) and clumps (grid points): agreement to 1e-4 to 3e-4; the tolerance is 2e-3;
- polyhedra cut by planes only, against a finer count (0.008): tolerance 5e-4;
- bulk_fraction is the Volume column's sum over the container volume: exact.
"""
import json
import math
import os

import numpy as np
import pytest

from particula import density as dn
from particula import shapes as sh
from particula.results import load_pack

R_CONT = 3.3


def unity_euler_from_matrix(R):
    """Unity Euler (x, y, z) in degrees of a rotation R = Ry Rx Rz (Unity axes)."""
    x = math.asin(max(-1.0, min(1.0, -R[1, 2])))
    y = math.atan2(R[0, 2], R[2, 2])
    z = math.atan2(R[1, 0], R[1, 1])
    return [math.degrees(a) % 360 for a in (x, y, z)]


def make_pack(folder, seed=4):
    rng = np.random.default_rng(seed)
    from scipy.spatial import ConvexHull
    # one polyhedron (8 corners, stretched) and one clump, at unit size, Unity axes
    pts = sh.make_polyhedron(8, 1.6, 1.0, rng=5)
    hull = ConvexHull(pts)
    v = pts[hull.vertices]
    hull = ConvexHull(v)
    f = hull.simplices.copy()
    for k, t in enumerate(f):
        n = np.cross(v[t[1]] - v[t[0]], v[t[2]] - v[t[0]])
        if n.dot(v[t].mean(0) - v.mean(0)) < 0:
            f[k] = t[[0, 2, 1]]
    vol = sh.polyhedron_volume(v, f)
    # centroid by tetrahedra, then unit size
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    det = np.einsum("ij,ij->i", a, np.cross(b, c))
    cen = ((a + b + c) * det[:, None]).sum(0) / 24 / vol
    v = (v - cen) * (np.pi / 6 / vol) ** (1 / 3)
    sp = np.array([[0, 0, 0, 1.0], [0.9, 0, 0, 0.6], [-0.3, 0.8, 0, 0.5]])
    V, _ = sh.union_volume(sp, n=800)
    # centroid of the union by points
    probe = sh.Shape(1, "Clump", spheres=sp, outer_radius=2.0)
    cp = sh.inside_points(probe, 0.01).mean(0)
    sp[:, :3] -= cp
    sp *= (np.pi / 6 / V) ** (1 / 3)
    doc_shapes = [
        {"id": 0, "type": "Polyhedron", "group": "B1-G1", "volume": np.pi / 6,
         "inner_radius": 0.1, "outer_radius": float(np.linalg.norm(v, axis=1).max()),
         "vertices": v.tolist(), "faces": f.tolist()},
        {"id": 1, "type": "Clump", "group": "B1-G2", "volume": np.pi / 6, "inner_radius": 0.1,
         "outer_radius": float((np.linalg.norm(sp[:, :3], axis=1) + sp[:, 3]).max()), "spheres": sp.tolist()},
    ]
    rows, grains = [], []
    k = 0
    # bounding spheres (outer radius x d, at most 0.77) never meet: the grains do not overlap
    for z in (0.8, 2.35, 3.9):
        for x in np.arange(-2.4, 2.41, 1.6):
            for y in np.arange(-2.4, 2.41, 1.6):
                if math.hypot(x, y) > R_CONT - 0.75:
                    continue
                k += 1
                shape = k % 2
                d = 0.9 + 0.1 * rng.random()
                q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
                if np.linalg.det(q) < 0:
                    q[:, 0] *= -1
                ex, ey, ez = unity_euler_from_matrix(q)
                name = f"B1-G{shape + 1}-I{k}"
                # Results.dat: position (x, y, z up); rotation (Eu1, Eu2, Eu3) = Unity (x, z, y)
                rows.append(f"{name} {x:.9g} {y:.9g} {z:.9g} {ex:.9g} {ez:.9g} {ey:.9g} {d} {d} {d} 1 1 "
                            f"{np.pi / 6 * d ** 3:.9g} 0")
                grains.append([name, shape])
    with open(os.path.join(folder, "Results.dat"), "w") as fh:
        fh.write("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY "
                 "ScaleZ Mass Density Volume SurfaceArea\n" + "\n".join(rows) + "\n")
    with open(os.path.join(folder, "Shapes.json"), "w") as fh:
        json.dump({"version": 1, "shapes": doc_shapes, "grains": grains}, fh)
    with open(os.path.join(folder, "RunInfo.json"), "w") as fh:
        json.dump({"container": {"type": "Cylinder", "inner_diameter": 2 * R_CONT, "height": 6.0, "floor_z": 0.0}}, fh)
    return load_pack(folder, quiet=True)


@pytest.fixture(scope="module")
def pack(tmp_path_factory):
    return make_pack(str(tmp_path_factory.mktemp("w4pack")))


def test_shapes_are_read_and_marked(pack):
    assert pack.shaped.all() and len(pack) >= 30
    outer = np.array([pack.shapes.shapes[i].outer_radius for i in pack.shape_id]) * pack.d
    assert outer.max() < 0.8
    assert any("Polyhedron or Clump" in n for n in pack.notes)


def test_bulk_fraction_is_the_volume_column_over_the_container(pack):
    top = 5.0
    expect = pack.volume.sum() / (math.pi * R_CONT ** 2 * top)
    assert dn.bulk_fraction(pack, top) == pytest.approx(expect, rel=1e-12)


@pytest.mark.parametrize("z0, z1, radius, tol", [
    (0.0, 6.0, None, 1e-3),         # every grain whole: the Volume column alone
    (1.9, 2.6, None, 2e-3),         # cuts polyhedra (exact) and clumps (points)
    (0.0, 1.0, None, 2e-3),
    (0.4, 4.2, 1.9, 2e-3),          # core cylinder cuts both kinds at its side
])
def test_region_volumes_match_a_brute_force_count(pack, z0, z1, radius, tol):
    reg = dn.Region(z0, z1, radius=R_CONT if radius is None else radius)
    got, approx = dn.pack_solid_volume(pack, reg)
    ref = dn.brute_force_volume(pack, reg, spacing=0.015)
    assert abs(got - ref) / reg.volume < tol, (got, ref, reg.volume, approx)
    if z0 == 0.0 and z1 == 6.0:
        assert approx == 0 and got == pytest.approx(pack.volume.sum(), rel=1e-12)


def test_polyhedra_cut_by_planes_only_are_clipped_exactly(pack):
    only_poly = pack.subset(pack.shape_id == 0)
    reg = dn.Region(1.9, 2.6, radius=R_CONT)
    got, approx = dn.pack_solid_volume(only_poly, reg)
    assert approx == 0
    ref = dn.brute_force_volume(only_poly, reg, spacing=0.008)
    assert abs(got - ref) / reg.volume < 5e-4, (got, ref)


def test_surface_height_uses_the_true_tops(pack):
    lo, hi, rad = sh.extents(pack)
    assert (hi > pack.z).all() and (lo < pack.z).all()
    assert dn.surface_height(pack) <= hi.max() + 1e-12
    # the top layer's true tops, not centre + d/2: the surface lies among them
    top_layer = pack.z > 3.5
    h = dn.surface_height(pack)
    assert hi[top_layer].min() <= h <= hi[top_layer].max()
    as_spheres = pack.subset(np.ones(len(pack), bool))
    as_spheres.shapes = None
    assert abs(dn.surface_height(as_spheres) - h) > 0.02
