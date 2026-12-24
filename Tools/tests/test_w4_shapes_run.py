"""Polyhedron and Clump grains in the program (docs/FANG_LAB_SPEC.md 9.3).

Hand-derived truth:
- a cube read from a file is scaled to the volume of the sphere of the PSD diameter: its vertices
  are at +-(pi/6)^(1/3)/2 = +-0.40299 about its centre;
- two spheres of radius 1 with centres 1 apart have the union volume 8 pi/3 - 5 pi/12 = 9 pi/4, so a
  clump read from that file is scaled by k = (pi/6 / (9 pi/4))^(1/3) = (2/27)^(1/3) = 0.41997 and its
  centres lie at +-k/2 about the centroid;
- one sphere as a clump has the inertia of a sphere, 0.1 per unit mass at diameter 1; two radius-1
  spheres 1.999 apart (overlap 2e-7 of their volume) have, about the axis through both centres,
  2 x (2/5) m_s r^2 / (2 m_s) = r^2 / 2.5, and across it r^2 (0.4 + (1.999/2)^2), scaled by k^2;
- whatever the type, Volume = pi d^3 / 6 for the PSD diameter d (Sphere included: 1.4-fl before this
  change wrote the faceted mesh's volume, 2 % less), and Mass = density x Volume.
Packs: nothing lost, every grain's centre inside, and every grain's true shape (Shapes.json) inside
the container's floor and wall to within the containment pass's corner tolerance, max(5 % of the
diameter, 3 contact offsets = 0.03) (Containment.CornerTol, CornerRest: the engine lets corners rest
inside its thin floor and wall meshes, measured up to 2.4 % of a diameter here and 2.8 % under 1500
grains and 40 taps; holding them closer made the pack restless).
The corner pass itself: elongated grains fired at the floor at 300 units/s (test option -launchGrain)
put a tip through the floor and leave it there without the pass (seen on 4 of 4 seeds, 0.65 to 1.16
diameters deep); with it every corner stays within the tolerance.
The Rigidbody as the engine holds it (SHAPEBODY lines under -testOptions): mass = density x pi d^3 / 6,
centre of mass at the shape's centroid, and an inertia tensor equal to an independent integration of
the shape (particula.shapes.body_moments, a grid of points inside it) and, for a cube and a sphere, to
the closed forms m a^2 / 6 (edge a = (pi / 6)^(1/3) d) and m d^2 / 10.
"""
import json
import math
import os
import re

import numpy as np
import pytest

from particula import shapes as sh
from particula.params import Params
from particula.results import load_pack
from particula.runner import run

TIMEOUT = 400
CONTACT_OFFSET = 0.01      # Physics.defaultContactOffset (project default)


def corner_tolerance(d):
    """Containment.ShapeSurfaces: max(CornerTol x d, CornerRest x contact offset)."""
    return np.maximum(0.05 * np.asarray(d, float), 3 * CONTACT_OFFSET)


def params(typ, par, n=60, **kv):
    return Params.template().update({"Grain Count Goal": n, "Bed 1 Grain 1 Type": typ,
                                     "Bed 1 Grain 1 Parameters": par, **kv})


def ok(r):
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-3000:]
    return json.load(open(r.run_info_path, encoding="utf-8"))


def shapes_doc(r):
    with open(os.path.join(r.save_folder, "Shapes.json"), encoding="utf-8") as fh:
        return json.load(fh)


def refused(r, words):
    assert not r.timed_out, r.log_text()[-2000:]
    errors = r.events("ERROR")
    assert r.exit_code == 2 and len(errors) == 1, r.log_text()[-2000:]
    assert words in errors[0]["msg"], errors[0]["msg"]
    assert not os.path.exists(r.results_path)


def test_cube_file_is_scaled_to_the_equal_volume_sphere(exe, tmp_path):
    os.makedirs(tmp_path / "shapes")
    (tmp_path / "shapes" / "cube.txt").write_text(
        "x,y,z\n" + "\n".join(f"{x},{y},{z}" for x in (0, 2) for y in (0, 2) for z in (0, 2)) + "\n")
    r = run(exe, params("Polyhedron", "File = shapes/cube.txt", 20), str(tmp_path),
            psd={"Mono": [(0.8, 1.0)]}, timeout=TIMEOUT, seed=3)
    ok(r)
    doc = shapes_doc(r)
    poly = [s for s in doc["shapes"] if s["type"] == "Polyhedron"]
    assert len(poly) == 1 and poly[0]["source"] == "shapes/cube.txt"
    v = np.asarray(poly[0]["vertices"])
    half = (math.pi / 6) ** (1 / 3) / 2
    assert len(v) == 8 and np.allclose(np.abs(v), half, rtol=1e-5)
    assert poly[0]["inner_radius"] == pytest.approx(half, rel=1e-5)
    assert poly[0]["sphericity"] == pytest.approx((math.pi / 6) ** (1 / 3), rel=1e-4)   # a cube's
    pack = load_pack(r.results_path, quiet=True)
    assert np.allclose(pack.volume, math.pi / 6 * 0.8 ** 3, rtol=1e-5)


def test_two_sphere_clump_file_reproduces_its_spheres(exe, tmp_path):
    os.makedirs(tmp_path / "clumps")
    (tmp_path / "clumps" / "dumbbell.txt").write_text("# from CLUMP\n10,0,0,1\n11,0,0,1\n")
    (tmp_path / "clumps" / "one.txt").write_text("0 0 0 3\n")
    (tmp_path / "clumps" / "apart.txt").write_text("0,0,0,1\n0,1.999,0,1\n")
    r = run(exe, params("Clump", "File = clumps/dumbbell.txt; clumps/one.txt; clumps/apart.txt", 30), str(tmp_path),
            psd={"Mono": [(1.0, 1.0)]}, timeout=TIMEOUT, seed=4)
    ok(r)
    doc = shapes_doc(r)
    cl = {s["source"]: s for s in doc["shapes"] if s["type"] == "Clump"}
    k = (2 / 27) ** (1 / 3)
    sp = np.asarray(cl["clumps/dumbbell.txt"]["spheres"])
    assert np.allclose(sp[:, 3], k, rtol=2e-4)
    assert np.allclose(sorted(sp[:, 0]), [-k / 2, k / 2], atol=2e-4)      # centroid at the origin
    assert np.allclose(sp[:, 1:3], 0, atol=1e-5)
    assert cl["clumps/dumbbell.txt"]["volume_rel_error"] < 1e-3
    # inertia per unit mass at unit size
    one = cl["clumps/one.txt"]
    assert one["spheres"][0][3] == pytest.approx(0.5, rel=1e-4)
    assert one["inertia"] == pytest.approx([0.1, 0.1, 0.1], rel=1e-3)
    ka = (math.pi / 6 / (8 * math.pi / 3)) ** (1 / 3)                      # overlap negligible
    I = sorted(cl["clumps/apart.txt"]["inertia"])
    assert I[0] == pytest.approx(0.4 * ka ** 2, rel=2e-3)
    assert I[2] == pytest.approx((0.4 + (1.999 / 2) ** 2) * ka ** 2, rel=2e-3)
    # every grain uses one of the three shapes; each clump grain's Volume is pi/6 d^3
    pack = load_pack(r.results_path, quiet=True)
    assert pack.shaped.all()
    assert np.allclose(pack.volume, math.pi / 6, rtol=1e-5)


@pytest.mark.parametrize("typ, par", [
    ("Sphere", ""),
    ("Realistic", "Amplitude = .2, Frequency = 1, Lacunarity = .2, OctaveCount = 6, Persistence = .5, ResizeType = ByVolume"),
    ("Polyhedron", "Corners = 12, Elongation = 1.8, Flatness = 1.3, Variation = 0.3"),
    ("Clump", "Spheres = 4, SizeRatio = 0.5, Spread = 1"),
])
def test_volume_is_the_psd_diameters_sphere_and_mass_follows(exe, tmp_path, typ, par):
    psd = {"Two": [(0.6, 0.5), (1.0, 0.5)]}
    p = params(typ, par, 60, **{"Bed 1 Grain 1 PDF": "Two", "Bed 1 Grain 1 Density": 2000})
    r = run(exe, p, str(tmp_path), psd=psd, timeout=TIMEOUT, seed=5)
    ok(r)
    with open(r.results_path) as fh:
        rows = [ln.split() for ln in fh.read().splitlines()[1:]]
    d = np.array([float(c[7]) for c in rows])
    mass = np.array([float(c[10]) for c in rows])
    vol = np.array([float(c[12]) for c in rows])
    assert set(np.round(d, 6)) <= {0.6, 1.0}
    tol = 2e-4 if typ == "Realistic" else 1e-5          # Realistic: its own size search stops at 1e-5
    assert np.allclose(vol, math.pi / 6 * d ** 3, rtol=tol)
    assert np.allclose(mass, 2000 * vol, rtol=1e-5)


def test_same_seed_same_shapes_and_sizes_as_spheres(exe, tmp_path):
    par = "Corners = 9, Elongation = 1.5, Variation = 0.5, Shapes = 12"
    psd = {"Mono": [(0.7, 0.5), (1.0, 0.5)]}
    wide = {"Modify Scale Automatically": False, "Container Scale": [6, 10, 6]}   # the longest shapes fit
    a = run(exe, params("Polyhedron", par, 40, **wide), str(tmp_path / "a"), psd=psd, timeout=TIMEOUT, seed=21)
    b = run(exe, params("Polyhedron", par, 40, **wide), str(tmp_path / "b"), psd=psd, timeout=TIMEOUT, seed=21)
    c = run(exe, params("Polyhedron", par, 40, **wide), str(tmp_path / "c"), psd=psd, timeout=TIMEOUT, seed=22)
    s = run(exe, params("Sphere", "", 40, **wide), str(tmp_path / "s"), psd=psd, timeout=TIMEOUT, seed=21)
    for r in (a, b, c, s):
        ok(r)
    sa, sb, sc = (shapes_doc(r) for r in (a, b, c))
    assert sa["shapes"] == sb["shapes"] and sa["grains"] == sb["grains"]
    verts = [np.asarray(x["vertices"]) for x in sa["shapes"]]
    assert len(verts) == 12
    assert len({v.round(5).tobytes() for v in verts}) == 12               # 12 distinct shapes
    assert len({len(v) for v in verts}) > 1                                 # Variation changes the corners
    assert sa["shapes"] != sc["shapes"]
    used = {i for _, i in sa["grains"]}
    assert len(used) > 6                                                    # grains draw from the library
    # the library has its own random stream: sizes come in the same order as for spheres (to the
    # last float digit: placing a grain in its group goes through the turned grain's world matrix)
    size = lambda r: {ln.split()[0]: float(ln.split()[7]) for ln in open(r.results_path).read().splitlines()[1:]}
    da, ds = size(a), size(s)
    assert da.keys() == ds.keys()
    assert all(abs(da[k] - ds[k]) <= 1e-6 * ds[k] for k in ds)


@pytest.mark.parametrize("typ, par", [
    ("Polyhedron", "Corners = 8"),
    ("Polyhedron", "Corners = 20, Elongation = 3"),
    ("Clump", "Spheres = 2, SizeRatio = 1, Spread = 1"),
    ("Clump", "Spheres = 6, SizeRatio = 0.4, Spread = 1.1"),
])
def test_nothing_lost_and_every_grain_inside(exe, tmp_path, typ, par):
    p = params(typ, par, 250, **{"Tap Count": 5, "Tap Height": 1.0, "Save Rock File": True})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.4, 0.3), (1.0, 0.7)]}, timeout=TIMEOUT, seed=8)
    info = ok(r)
    assert info["lost_grains"] == 0 and r.events("LOST") == []
    pack = load_pack(r.results_path, quiet=True)
    assert len(pack) == info["requested_grains"]
    assert not pack.outside(tol=0).any()
    ex = sh.wall_excursion(pack)
    worst = np.maximum(ex["floor"], ex["wall"])
    assert (worst < corner_tolerance(pack.d)).all(), (ex["max_floor"], ex["max_wall"])
    # the STL export draws the true shapes where Shapes.json puts them
    text = open(os.path.join(r.save_folder, "MeshData.stl")).read()
    stl = np.array([[float(v) for v in m.split()] for m in re.findall(r"vertex ([^\n]+)", text)])
    pos, rot, scale = sh.grain_frames(pack)
    for i in range(0, len(pack), 25):
        kind, g = sh.placed_shape(pack.shapes.shapes[pack.shape_id[i]], pos[i], rot[i], scale[i])
        if kind == "poly":
            near = np.sqrt(((g[:, None, :] - stl[None]) ** 2).sum(-1)).min(1)
            assert near.max() < 1e-4
        else:
            for x, y, z, rr in g:
                dist = np.sqrt(((stl - [x, y, z]) ** 2).sum(1))
                assert (np.abs(dist - rr) < 1e-3 * max(rr, 0.1)).sum() >= 100


@pytest.mark.parametrize("par, words", [
    ("File = ../outside.txt", "not a file inside the project folder"),
    ("File = {abs}", "not a file inside the project folder"),
    ("File = clumps/missing.txt", "does not exist"),
    ("File = clumps/bad.txt", "line 2"),
    ("File = clumps/apart.txt", "do not overlap"),
    ("File = clumps/x~1.txt", "'~' and a digit"),
    ("Spheres = 3, Wobble = 2", "unknown setting 'Wobble'"),
    ("Spheres = 3, Spread = 1.6, SizeRatio = 0.5", "clear of the core"),
    ("Spheres = 0", "Spheres = 0 is outside"),
    ("Spheres = 2, File = clumps/ok.txt", "leave out Spheres"),
    ("File = clumps/nanfirst.txt", "line 1"),          # a bad first row is not taken as a header
    ("File = clumps/short.txt", "line 1"),
    ("File = clumps/inf.txt", "line 2"),
    ("Spheres = 2, Shapes = 201", "Shapes = 201 is outside [1, 200]"),
])
def test_bad_clump_settings_and_files_are_exit_2(exe, tmp_path, par, words):
    outside = tmp_path / "outside.txt"
    outside.write_text("0,0,0,1\n")
    work = tmp_path / "work"
    os.makedirs(work / "clumps")
    (work / "clumps" / "bad.txt").write_text("0,0,0,1\n0,0,1\n")
    (work / "clumps" / "apart.txt").write_text("0,0,0,1\n0,0,3,1\n")
    (work / "clumps" / "ok.txt").write_text("0,0,0,1\n")
    (work / "clumps" / "nanfirst.txt").write_text("0,0,0,nan\n0.5,0,0,1\n1,0,0,1\n")
    (work / "clumps" / "short.txt").write_text("0,0,0\n0.5,0,0,1\n1,0,0,1\n")
    (work / "clumps" / "inf.txt").write_text("x,y,z,r\n0,0,0,inf\n0.5,0,0,1\n")
    par = par.replace("{abs}", str(outside))
    r = run(exe, params("Clump", par, 20), str(work), psd={"Mono": [(1.0, 1.0)]}, timeout=120)
    refused(r, words)


@pytest.mark.parametrize("par, words", [
    ("Corners = 3", "Corners = 3 is outside"),
    ("Elongation = 0.5", "Elongation = 0.5 is outside"),
    ("Corners = 10, Roundness = 1", "unknown setting 'Roundness'"),
    ("File = ../p.txt", "not a file inside the project folder"),
    ("Corners = 130", "Corners = 130 is outside [4, 129]"),
    ("Shapes = 201", "Shapes = 201 is outside [1, 200]"),
    ("File = ball.txt", "faces"),                       # 200 points on a sphere: 396 faces
    ("File = flat.txt", "lie in a plane"),
    ("File = same.txt", "lie in a plane"),
    ("File = nanfirst.txt", "line 1"),
])
def test_bad_polyhedron_settings_are_exit_2(exe, tmp_path, par, words):
    (tmp_path / "p.txt").write_text("0,0,0\n1,0,0\n0,1,0\n0,0,1\n")
    work = tmp_path / "work"
    os.makedirs(work)
    g = np.random.default_rng(1).normal(size=(200, 3))
    g /= np.linalg.norm(g, axis=1, keepdims=True)
    (work / "ball.txt").write_text("\n".join(",".join(f"{c:.6f}" for c in q) for q in g) + "\n")
    (work / "flat.txt").write_text("0,0,0\n1,0,0\n0,1,0\n1,1,0\n0.5,0.5,0\n")
    (work / "same.txt").write_text("1,1,1\n" * 6)
    (work / "nanfirst.txt").write_text("0,0,nan\n1,0,0\n0,1,0\n0,0,1\n")
    r = run(exe, params("Polyhedron", par, 20), str(work), psd={"Mono": [(1.0, 1.0)]}, timeout=120)
    refused(r, words)


def test_a_cube_given_in_metres_is_the_same_cube(exe, tmp_path):
    """The flat-points limit is relative to the points' size: a cube of side 2e-5 is not 'in a plane'."""
    (tmp_path / "m.txt").write_text("\n".join(f"{x * 2e-5!r},{y * 2e-5!r},{z * 2e-5 + 1e-3!r}"
                                             for x in (0, 1) for y in (0, 1) for z in (0, 1)) + "\n")
    r = run(exe, params("Polyhedron", "File = m.txt", 10), str(tmp_path), psd={"Mono": [(0.8, 1.0)]},
            timeout=TIMEOUT, seed=3)
    ok(r)
    v = np.asarray([s for s in shapes_doc(r)["shapes"] if s["type"] == "Polyhedron"][0]["vertices"])
    assert len(v) == 8 and np.allclose(np.abs(v), (math.pi / 6) ** (1 / 3) / 2, rtol=1e-4)


def test_a_shape_file_in_the_save_folder_is_refused_and_kept(exe, tmp_path):
    """Emptying the save folder (Override Output Folder = True) would delete the file after reading it."""
    out = tmp_path / "Output1"
    out.mkdir()
    (out / "s.txt").write_text("0,0,0,1\n0.5,0,0,1\n")
    p = params("Clump", "File = Output1/s.txt", 20, **{"Save Folder Name": "Output1", "Override Output Folder": True})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=3)
    refused(r, "inside the save folder")
    assert (out / "s.txt").read_text() == "0,0,0,1\n0.5,0,0,1\n"


def test_a_stretched_clump_is_refused(exe, tmp_path):
    """The engine scales a SphereCollider by the largest axis: a Clump takes only a uniform Scale."""
    p = params("Clump", "Spheres = 1", 20, **{"Bed 1 Grain 1 Scale": [1, 1, 2]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=3)
    refused(r, "uniform scale")


STICK = "\n".join(f"{x},{y},{z}" for x in (-2, 2) for y in (-0.5, 0.5) for z in (-0.5, 0.5)) + "\n"
# a 4 x 1 x 1 box scaled to volume pi/6: k = (pi / 24)^(1/3); outer radius k sqrt(4.5); for d = 1 the
# longest grain is 2 k sqrt(4.5)
STICK_LONG = 2 * (math.pi / 24) ** (1 / 3) * math.sqrt(4.5)


@pytest.mark.parametrize("ctype, cscale, width", [("Cylinder", [2, 10, 2], 2.0), ("Box", [4, 10, 2], 2.0)])
def test_a_grain_longer_than_the_container_is_wide_is_refused(exe, tmp_path, ctype, cscale, width):
    (tmp_path / "stick.txt").write_text(STICK)
    p = params("Polyhedron", "File = stick.txt", 20, **{"Container Type": ctype, "Container Scale": cscale,
                                                       "Modify Scale Automatically": False})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=3)
    refused(r, "does not fit")
    msg = r.events("ERROR")[0]["msg"]
    longest = float(re.search(r"longest grain is ([0-9.]+)", msg).group(1))
    assert longest == pytest.approx(STICK_LONG, rel=1e-4)
    assert f"is {width:g}" in msg and not os.path.exists(r.save_folder)


def test_a_grain_longer_than_half_the_width_is_warned_about(exe, tmp_path):
    (tmp_path / "stick.txt").write_text(STICK)
    p = params("Polyhedron", "File = stick.txt", 15, **{"Container Type": "Cylinder", "Container Scale": [3.5, 10, 3.5],
                                                       "Modify Scale Automatically": False})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=TIMEOUT, seed=3)
    ok(r)
    assert "SHAPES WARNING Bed 1 Grain 1" in r.log_text()


def test_the_corner_pass_keeps_tips_out_of_the_floor(exe, tmp_path):
    """Elongated grains fired at the floor at 300 units/s: without Containment.ShapeSurfaces a tip goes
    through the floor and stays (0.65 to 1.16 d deep on 4 of 4 seeds); with it none is past the tolerance."""
    p = params("Polyhedron", "Corners = 30, Elongation = 5", 20,
               **{"Modify Scale Automatically": False, "Container Scale": [4, 8, 4]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=TIMEOUT, seed=5,
            extra_args=["-testOptions", "-launchGrain", "0,-300,0,3"])
    info = ok(r)
    # A grain is launched when its centre first drops below the launch height; one that comes to rest
    # on the pile above it never is, and how many do differs between the Windows and Linux builds
    assert len(r.log_text().split("WALL launched")) - 1 >= 15
    assert info["lost_grains"] == 0
    pack = load_pack(r.results_path, quiet=True)
    ex = sh.wall_excursion(pack)
    worst = np.maximum(ex["floor"], ex["wall"])
    assert (worst < corner_tolerance(pack.d)).all(), (ex["max_floor"], ex["max_wall"])


def bodies(r):
    out = {}
    for m in re.finditer(r"SHAPEBODY (.+)", r.log_text()):
        kv = dict(item.split("=", 1) for item in m.group(1).split())
        out[int(kv["shape"])] = {k: np.array([float(x) for x in v.split(",")]) for k, v in kv.items()}
    return out


def tensor(b):
    """Engine inertia (principal values, rotation) as a full tensor, in Results.dat axes."""
    x, y, z, w = b["rotation"]
    R = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    T = R @ np.diag(b["inertia"]) @ R.T
    P = np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]])
    return P @ T @ P


@pytest.mark.parametrize("typ, files", [
    ("Clump", {"one.txt": "0 0 0 3\n", "dumbbell.txt": "10,0,0,1\n11,0,0,1\n", "tri.txt": "0,0,0,1\n1,0,0,0.6\n0,0.8,0.5,0.5\n"}),
    ("Polyhedron", {"cube.txt": "\n".join(f"{x},{y},{z}" for x in (0, 1) for y in (0, 1) for z in (0, 1)) + "\n",
                    "wedge.txt": "0,0,0\n3,0,0\n0,1,0\n0,0,2\n3,1,0\n"}),
])
def test_the_engine_holds_the_shapes_mass_centre_and_inertia(exe, tmp_path, typ, files):
    for name, text in files.items():
        (tmp_path / name).write_text(text)
    d, rho = 0.8, 2000.0
    p = params(typ, "File = " + "; ".join(files), 30, **{"Bed 1 Grain 1 Density": rho})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(d, 1.0)]}, timeout=TIMEOUT, seed=6, extra_args=["-testOptions"])
    ok(r)
    lib = sh.read_shapes(r.save_folder)
    got = bodies(r)
    by_source = {s.raw["source"]: s for s in lib.shapes.values() if s.type == typ}
    assert set(got) == {s.id for s in by_source.values()}
    m = rho * math.pi / 6 * d ** 3
    for source, shape in by_source.items():
        b = got[shape.id]
        assert np.allclose(b["scale"], d, rtol=1e-6)
        assert b["mass"][0] == pytest.approx(m, rel=1e-5)
        assert np.abs(b["com"]).max() < 1e-4 * d                      # the centroid is the origin
        c, unit = sh.body_moments(shape, 0.015)
        assert np.abs(c).max() < 2e-3                                  # the grid agrees
        T = tensor(b)
        assert np.allclose(T, unit * m * d ** 2, atol=1e-2 * np.trace(T) / 3), (source, T, unit * m * d ** 2)
        if source == "one.txt":
            assert np.allclose(T, np.eye(3) * m * d ** 2 / 10, rtol=1e-3)
        if source == "cube.txt":
            a = (math.pi / 6) ** (1 / 3) * d
            assert np.allclose(T, np.eye(3) * m * a ** 2 / 6, rtol=1e-4, atol=1e-6 * m * a ** 2)
