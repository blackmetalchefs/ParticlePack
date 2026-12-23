"""particula.shapes without the program: volumes, clipping, files, placement (docs/FANG_LAB_SPEC.md 9.3).

Truth is derived by hand: the union of two spheres has a closed form (the two caps of the lens), a
unit cube and a regular tetrahedron have known volumes and known volumes below a plane, and Unity's
Euler convention is fixed by three quarter turns that Unity documents (Quaternion.Euler(90, 0, 0)
turns +y to +z, Euler(0, 90, 0) turns +z to +x, Euler(0, 0, 90) turns +x to +y).
"""
import json
import math

import numpy as np
import pytest

from particula import shapes as sh


def cube(side=1.0):
    from scipy.spatial import ConvexHull
    c = np.array([[x, y, z] for x in (0, side) for y in (0, side) for z in (0, side)], float)
    f = ConvexHull(c).simplices.copy()
    ctr = c.mean(0)
    for k, t in enumerate(f):
        n = np.cross(c[t[1]] - c[t[0]], c[t[2]] - c[t[0]])
        if n.dot(c[t].mean(0) - ctr) < 0:
            f[k] = t[[0, 2, 1]]
    return c, f


def tetra():
    v = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    f = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    return v, f


@pytest.mark.parametrize("r1, r2, dist", [(1, 1, 1), (1, 0.3, 1.0), (1, 0.5, 1.2), (0.5, 0.5, 0.25), (1, 1, 1.999)])
def test_union_of_two_spheres_matches_closed_form(r1, r2, dist):
    # caps of heights h1 = (r2 - r1 + d)(r2 + r1 - d) / 2d and h2 = (r1 - r2 + d)(r1 + r2 - d) / 2d
    h1 = (r2 - r1 + dist) * (r2 + r1 - dist) / (2 * dist)
    h2 = (r1 - r2 + dist) * (r1 + r2 - dist) / (2 * dist)
    lens = math.pi * h1 ** 2 * (3 * r1 - h1) / 3 + math.pi * h2 ** 2 * (3 * r2 - h2) / 3
    truth = 4 / 3 * math.pi * (r1 ** 3 + r2 ** 3) - lens
    assert sh.two_sphere_union(r1, r2, dist) == pytest.approx(truth, rel=1e-12)
    v, err = sh.union_volume([[0, 0, 0, r1], [dist * 0.6, dist * 0.8, 0, r2]])
    assert abs(v - truth) <= max(err, 1e-6 * truth)
    assert err < 1e-4 * truth


def test_union_of_one_sphere_and_of_nested_spheres():
    v, _ = sh.union_volume([[1, 2, 3, 0.7]])
    assert v == pytest.approx(4 / 3 * math.pi * 0.7 ** 3, rel=1e-5)
    v, _ = sh.union_volume([[0, 0, 0, 1.0], [0.2, 0, 0, 0.3]])
    assert v == pytest.approx(4 / 3 * math.pi, rel=1e-5)


def test_polyhedron_volume_and_clipping_are_exact():
    v, f = cube(2.0)
    assert sh.polyhedron_volume(v, f) == pytest.approx(8.0, rel=1e-12)
    for c in (0.0, 0.3, 1.0, 1.7, 2.0):
        assert sh.clip_volume_below(v, f, c) == pytest.approx(4.0 * c, abs=1e-12)
    t, tf = tetra()
    assert sh.polyhedron_volume(t, tf) == pytest.approx(1 / 6, rel=1e-12)
    for c in (0.1, 0.5, 0.9):
        # the part above z = c is a tetrahedron of edge 1 - c
        assert sh.clip_volume_below(t, tf, c) == pytest.approx(1 / 6 - (1 - c) ** 3 / 6, abs=1e-12)


def test_clipping_a_turned_polyhedron_matches_points():
    rng = np.random.default_rng(3)
    v, f = cube(1.0)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    if np.linalg.det(q) < 0:
        q[:, 0] *= -1
    w = (v - 0.5) @ q.T
    shape = sh.Shape(0, "Polyhedron", vertices=w, faces=f, volume=1.0, outer_radius=float(np.linalg.norm(w, axis=1).max()))
    pts = sh.inside_points(shape, 0.01)
    assert len(pts) * 1e-6 == pytest.approx(1.0, rel=2e-3)
    for c in (-0.4, 0.0, 0.25):
        assert sh.clip_volume_below(w, f, c) == pytest.approx((pts[:, 2] <= c).mean(), abs=3e-3)


def test_clump_file_round_trip(tmp_path):
    sp = np.array([[0, 0, 0, 1], [0.5, -0.25, 1e-3, 0.3]])
    path = sh.write_clump_file(str(tmp_path / "c.txt"), sp, header="made by a test")
    text = open(path).read()
    assert text.startswith("# made by a test")
    assert np.array_equal(sh.read_clump_file(path), sp)
    (tmp_path / "h.txt").write_text("x,y,z,r\n0 0 0 1\n1\t0\t0\t0.5\n")
    assert sh.read_clump_file(str(tmp_path / "h.txt")).shape == (2, 4)
    (tmp_path / "bad.txt").write_text("0,0,0,1\n0,0,1\n")
    with pytest.raises(ValueError, match="line 2"):
        sh.read_clump_file(str(tmp_path / "bad.txt"))


def _unity_to_results(v):
    return np.array([v[0], v[2], v[1]], float)


@pytest.mark.parametrize("euler, before, after", [
    ((90, 0, 0), (0, 1, 0), (0, 0, 1)),      # Unity Euler (x, y, z); points in Unity axes
    ((0, 90, 0), (0, 0, 1), (1, 0, 0)),
    ((0, 0, 90), (1, 0, 0), (0, 1, 0)),
])
def test_rotations_follow_unitys_euler_convention(euler, before, after):
    ex, ey, ez = euler
    R = sh.rotations([ex], [ez], [ey])[0]          # Results.dat writes (Eu1, Eu2, Eu3) = (x, z, y)
    got = R @ _unity_to_results(before)
    assert np.allclose(got, _unity_to_results(after), atol=1e-12)


def test_rotation_order_is_z_then_x_then_y():
    # Unity: Euler(x, y, z) = Ry(y) Rx(x) Rz(z). With x = y = z = 90 degrees +x goes (Rz) to +y,
    # (Rx) to +z, (Ry) to +x: back to +x. And +y goes to -x, then -x, then +z.
    R = sh.rotations([90], [90], [90])[0]
    assert np.allclose(R @ _unity_to_results((1, 0, 0)), _unity_to_results((1, 0, 0)), atol=1e-12)
    assert np.allclose(R @ _unity_to_results((0, 1, 0)), _unity_to_results((0, 0, 1)), atol=1e-12)
    assert abs(np.linalg.det(R) - 1) < 1e-12


def test_suggestions_tell_round_angular_and_clumped_outlines_apart():
    round_ = sh.suggest_settings(aspect=np.full(120, 1.05), circularity=np.full(120, 0.95))
    assert round_["type"] == "Polyhedron" and round_["settings"]["Elongation"] <= 1.25
    long_ = sh.suggest_settings(aspect=np.full(120, 2.4))
    assert long_["type"] == "Polyhedron" and long_["settings"]["Elongation"] >= 2.0
    clump = sh.suggest_settings(aspect=np.full(120, 1.6), solidity=np.full(120, 0.85))
    assert clump["type"] == "Clump"
    assert "Spheres" in clump["parameters"]
    few = sh.suggest_settings(aspect=[1.2, 1.3])
    assert any("fewer than 100" in n for n in few["notes"])


def test_outline_stats_of_a_disk_and_a_square():
    g = np.arange(200) + 0.5
    X, Y = np.meshgrid(g, g)
    disk = (X - 100) ** 2 + (Y - 100) ** 2 <= 80 ** 2
    a, c, s = sh.outline_stats(disk)
    assert a == pytest.approx(1.0, abs=0.01) and c == pytest.approx(1.0, abs=0.06) and s > 0.98
    square = (np.abs(X - 100) <= 60) & (np.abs(Y - 100) <= 60)
    a, c, s = sh.outline_stats(square)
    # an axis-aligned square's pixel edges are its true edges, so the pi/4 correction makes it 4/pi
    assert c == pytest.approx(4 * math.pi * 1 / (math.pi / 4 * 4) ** 2, rel=0.03)
    assert s > 0.99


@pytest.mark.parametrize("text, line", [
    ("0,0,0,nan\n0.5,0,0,1\n", 1),        # nan is a number: a bad row, not a header
    ("0,0,0\n0.5,0,0,1\n", 1),            # radius missing on the first row
    ("x,y,z,r\n0,0,0,inf\n", 2),
])
def test_a_bad_first_row_is_an_error_not_a_header(tmp_path, text, line):
    p = tmp_path / "c.txt"
    p.write_text(text)
    with pytest.raises(ValueError, match=f"line {line}:"):
        sh.read_clump_file(str(p))


def test_a_header_line_is_skipped(tmp_path):
    p = tmp_path / "c.txt"
    p.write_text("x, y, z, radius\n0,0,0,1\n")
    assert sh.read_clump_file(str(p)).tolist() == [[0, 0, 0, 1]]


def test_body_moments_of_a_cube_and_a_sphere():
    v, f = cube(1.0)
    k = (math.pi / 6) ** (1 / 3)
    c = sh.Shape(0, "Polyhedron", vertices=(v - 0.5) * k, faces=f, outer_radius=math.sqrt(3) / 2 * k)
    ctr, T = sh.body_moments(c, 0.015)
    assert np.abs(ctr).max() < 1e-3
    assert np.allclose(T, np.eye(3) * k ** 2 / 6, rtol=5e-3, atol=1e-4)
    s = sh.Shape(1, "Clump", spheres=np.array([[0, 0, 0, 0.5]]), outer_radius=0.5)
    assert np.allclose(sh.body_moments(s, 0.015)[1], np.eye(3) / 10, rtol=5e-3, atol=1e-4)


HEADER = ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 "
          "ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea\n")


def write_pack(folder, volume, kind="Sphere"):
    with open(folder / "Results.dat", "w", newline="\n") as fh:
        fh.write(HEADER)
        for i in range(4):
            fh.write(f"B1-G1-I{i + 1} {i - 1.5} 0 0.5 0 0 0 1 1 1 1 2650 {volume} 0\n")
    (folder / "RunInfo.json").write_text(json.dumps({
        "container": {"type": "Cylinder", "inner_diameter": 6.0, "height": 10.0, "floor_z": 0.0},
        "parameters": {"Bed 1 Grain 1 Type": kind}}))


def test_bulk_fraction_counts_true_spheres_as_pi_d3_over_6(tmp_path):
    """Builds before 1.4 wrote the faceted mesh's volume (0.5123) for a sphere of d = 1."""
    from particula import density as dn
    from particula.results import load_pack
    write_pack(tmp_path, 0.5123)
    pack = load_pack(str(tmp_path), quiet=True)
    assert dn.bulk_fraction(pack, top=1.0) == pytest.approx(4 * math.pi / 6 / (math.pi * 9), rel=1e-12)


def test_shaped_pack_without_shapes_json_is_refused_unless_asked(tmp_path):
    from particula.results import load_pack
    write_pack(tmp_path, math.pi / 6, kind="Clump")
    with pytest.raises(ValueError, match="Shapes.json"):
        load_pack(str(tmp_path), quiet=True)
    pack = load_pack(str(tmp_path), quiet=True, shapes_as_spheres=True)
    assert any("Shapes.json missing" in n and "Bed 1 Grain 1 (Clump)" in n for n in pack.notes)


def test_the_runner_removes_a_stale_shapes_file(tmp_path):
    """A Shapes.json left by an earlier run would be read beside a new run's Results.dat."""
    import sys
    from particula.params import Params
    from particula.runner import OUTPUT_FILES, run
    assert "Shapes.json" in OUTPUT_FILES
    out = tmp_path / "Output1"
    out.mkdir()
    (out / "Shapes.json").write_text("{}")
    run(sys.executable, Params.template(), str(tmp_path), timeout=60)
    assert not (out / "Shapes.json").exists()
