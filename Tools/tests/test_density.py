"""Ground-truth tests for particula.density. Every expected value is derived by hand in the
comment above it; nothing on the expected side calls the code under test. All data is made up.

Tolerances
- Spherical-segment volumes are closed form: 1e-12 (rounding).
- A sphere cut by a lateral boundary is integrated numerically; the module documents a
  per-sphere error below 1e-8 of the sphere volume (checked in
  test_cut_sphere_quadrature_converges_to_1e8). A test with cut spheres therefore allows
  1e-8 x (cut-sphere volume / region volume) <= 1e-8 on a fraction.
"""
import json
import time

import numpy as np
import pytest

from particula import density as dn
from particula.results import Container, Pack

PI = np.pi


def make_pack(x, y, z, d, container):
    x, y, z, d = (np.asarray(a, float) for a in (x, y, z, d))
    names = np.array([f"B1-G1-I{i + 1}" for i in range(len(d))])
    return Pack(names, x, y, z, d, container)


def cyl(radius):
    return Container("Cylinder", radius, 0.0, None)


def box(sx, sy, sz=100.0):
    # box with its lower corner at the origin, so its side walls are x, y = 0 and sx, sy
    return Container("Box", None, 0.0, sz, (sx, sy, sz), center=(sx / 2, sy / 2))


# --- one sphere cut by slab faces: segment formula --------------------------------------
@pytest.mark.parametrize("z0, z1, expected", [
    # cap of height h = 0.5 on a unit sphere: pi h^2 (3R - h) / 3 = pi * 0.25 * 2.5 / 3
    (0.5, 1.5, 0.6544984694978736),
    # middle band |z| < 0.5: pi (R^2 * 1 - (0.5^3 + 0.5^3) / 3) = 11 pi / 12
    (-0.5, 0.5, 2.8797932657906435),
    # lower half: 2 pi / 3
    (-3.0, 0.0, 2.0943951023931953),
    # slab entirely above the sphere
    (1.0, 2.0, 0.0),
])
def test_segment_volume_uses_cap_formula_not_centre_counting(z0, z1, expected):
    v = dn.solid_volume([0.0], [0.0], [0.0], [2.0], dn.Region(z0, z1))
    assert v == pytest.approx(expected, abs=1e-12)


def test_slab_with_no_centres_counts_the_caps_that_cross_it():
    # Spheres d = 2 centred at z = 0 and z = 3 on the axis of a cylinder of radius 2.
    # Slab 0.5..2.5 holds no centre; each sphere puts a cap of height 0.5 in it:
    # 2 * pi * 0.25 * 2.5 / 3 = 1.25 pi / 3. Region volume pi * 2^2 * 2 = 8 pi.
    # Fraction = (1.25 / 3) / 8 = 5 / 96. Both spheres lie inside the wall: exact.
    pack = make_pack([0, 0], [0, 0], [0, 3], [2, 2], cyl(2.0))
    assert dn.packing_fraction(pack, 0.5, 2.5) == pytest.approx(5 / 96, abs=1e-12)


def test_diameter_column_is_a_diameter_not_a_radius():
    # Sphere d = 1 (R = 0.5) at z = 0: slab 0..10 holds its upper half, pi/12 = 0.2617993878.
    # Treating d as a radius would give 2 pi / 3.
    v = dn.solid_volume([0.0], [0.0], [0.0], [1.0], dn.Region(0.0, 10.0))
    assert v == pytest.approx(0.2617993877991494, abs=1e-12)


# --- sphere cut by a cylinder: closed-form and independent checks -------------------------
@pytest.mark.parametrize("rc, expected", [
    # Unit sphere, coaxial cylinder radius rc. The part outside the cylinder is the sphere
    # minus a cylinder-with-caps; the inside is 4 pi / 3 * (1 - (1 - rc^2)^1.5).
    (0.6, 2.0441296199357586),   # (1 - 0.36)^1.5 = 0.512 -> 4.18879020 * 0.488
    (0.3, 0.5525656283864714),   # (1 - 0.09)^1.5 = 0.8680852 -> 4.18879020 * 0.1319148
    (1.0, 4.1887902047863905),   # whole sphere: 4 pi / 3
])
def test_coaxial_cylinder_cuts_sphere_as_closed_form(rc, expected):
    # cut-sphere quadrature bound: 1e-8 * sphere volume = 4.2e-8
    v = dn.solid_volume([0.0], [0.0], [0.0], [2.0], dn.Region(-5, 5, radius=rc))
    assert v == pytest.approx(expected, abs=4.2e-8)


def test_cylinder_in_sphere_interior_gives_cylinder_volume():
    # Cylinder radius 0.5 centred 0.3 off the sphere centre, slab -0.3..0.4: every point of
    # the cylinder is within 0.8 of the axis line and 0.4 of the centre plane, so within
    # sqrt(0.8^2 + 0.4^2) = 0.894 < 1 of the centre: the region lies wholly in the sphere.
    # Solid volume = region volume = pi * 0.25 * 0.7 = 0.5497787143782138.
    v = dn.solid_volume([0.0], [0.0], [0.0], [2.0], dn.Region(-0.3, 0.4, 0.5, center=(0.3, 0)))
    assert v == pytest.approx(0.5497787143782138, abs=4.2e-8)


@pytest.mark.parametrize("rc, dist, expected", [
    # Unit sphere, centre at distance `dist` from the axis of a cylinder of radius rc (all z).
    # Expected values: 50-digit mpmath integral over z of the exact circle-overlap area,
    # split at the tangency heights (scratch script, not this code). Tolerance: the
    # documented 1e-8 of the sphere volume, 4.2e-8. The old r^2 acos + c^2 acos - sqrt/2
    # form missed these by 4e-6 (rc 2000) to 2.5e-5 (rc 1e4).
    (1e4, 1e4, 2.0943558324850174387),
    (2000.0, 2000.3, 1.1800290614330303147),
    (500.0, 499.5, 3.5338496171777342794),
])
def test_wide_region_cut_keeps_precision_far_from_the_grain_size(rc, dist, expected):
    v = dn.solid_volume([dist], [0.0], [0.0], [2.0], dn.Region(-5, 5, radius=rc))
    assert v == pytest.approx(expected, abs=4.2e-8)


def test_off_axis_cut_matches_independent_monte_carlo():
    # Unit sphere at the origin, cylinder radius 0.8 centred at (0.9, 0), slab -0.5..0.7.
    # Monte Carlo with 2e6 uniform points in the cube [-1, 1]^3 (volume 8), fixed seed.
    # Tolerance 5 standard errors: 5 * 8 * sqrt(p (1 - p) / N).
    rng = np.random.default_rng(12345)
    n = 2_000_000
    p = rng.uniform(-1, 1, (n, 3))
    inside = ((p ** 2).sum(1) < 1) & (p[:, 2] > -0.5) & (p[:, 2] < 0.7) \
        & (np.hypot(p[:, 0] - 0.9, p[:, 1]) < 0.8)
    frac = inside.mean()
    mc, se = 8 * frac, 8 * np.sqrt(frac * (1 - frac) / n)
    v = dn.solid_volume([0.0], [0.0], [0.0], [2.0], dn.Region(-0.5, 0.7, 0.8, center=(0.9, 0)))
    assert abs(v - mc) < 5 * se


def test_cut_sphere_quadrature_converges_to_1e8():
    # The documented bound: per cut sphere, 16 nodes per piece differ from 64 nodes by less
    # than 1e-8 of the sphere volume, for a cylinder and for a box, over 2000 random spheres.
    rng = np.random.default_rng(3)
    m = 2000
    x, y = rng.uniform(-1.5, 1.5, m), rng.uniform(-1.5, 1.5, m)
    z, d = rng.uniform(-1, 1, m), rng.uniform(0.2, 1.5, m)
    vol = PI / 6 * d ** 3
    for reg in (dn.Region(-0.3, 0.4, 1.0), dn.Region(-0.3, 0.4, box=(-0.8, 0.9, -0.5, 1.1))):
        a = dn.solid_volume_each(x, y, z, d, reg, 16)
        b = dn.solid_volume_each(x, y, z, d, reg, 64)
        assert np.max(np.abs(a - b) / vol) < 1e-8


# --- lattices in regions where the answer is exact --------------------------------------
def test_simple_cubic_lattice_in_box_slab_is_pi_over_6():
    # Touching spheres d = 1 on the integer lattice, centres on the box walls (so wall
    # spheres are cut into halves and quarters). Box 4 x 4, slab 0.3..1.3: one lattice period
    # in every direction, so the solid fraction is exactly that of the unit cell, pi / 6.
    g = np.arange(0, 5)
    zs = np.arange(-1, 4)
    X, Y, Z = np.meshgrid(g, g, zs, indexing="ij")
    pack = make_pack(X.ravel(), Y.ravel(), Z.ravel(), np.ones(X.size), box(4, 4))
    assert dn.packing_fraction(pack, 0.3, 1.3) == pytest.approx(0.5235987755982988, abs=1e-8)


def test_simple_cubic_lattice_with_spheres_touching_walls_is_pi_over_6():
    # Centres at half-integers: spheres touch the walls but are not cut by them. Slab
    # 0.25..2.25 is two periods in z: fraction pi / 6, all segments closed form.
    g = np.arange(0.5, 4, 1.0)
    zs = np.arange(-0.5, 4, 1.0)
    X, Y, Z = np.meshgrid(g, g, zs, indexing="ij")
    pack = make_pack(X.ravel(), Y.ravel(), Z.ravel(), np.ones(X.size), box(4, 4))
    assert dn.packing_fraction(pack, 0.25, 2.25) == pytest.approx(0.5235987755982988, abs=1e-12)


def test_fcc_lattice_in_box_slab_is_0_7405():
    # FCC with cubic cell a = 1: 4 spheres per cell, touching along face diagonals, d = 1/sqrt2.
    # Fraction = 4 * (pi/6) * d^3 = pi / (3 sqrt 2) = 0.7404804896930610. Box 2 x 2 (two cells
    # with walls through lattice sites), slab 0.37..1.37 (one period, arbitrary offset).
    basis = np.array([[0, 0, 0], [0.5, 0.5, 0], [0.5, 0, 0.5], [0, 0.5, 0.5]])
    cells = np.array([[i, j, k] for i in range(-1, 3) for j in range(-1, 3) for k in range(-1, 3)])
    pts = (cells[:, None, :] + basis[None, :, :]).reshape(-1, 3)
    d = np.full(len(pts), 1 / np.sqrt(2))
    pack = make_pack(pts[:, 0], pts[:, 1], pts[:, 2], d, box(2, 2))
    assert dn.packing_fraction(pack, 0.37, 1.37) == pytest.approx(0.7404804896930610, abs=1e-8)


# --- invariants -------------------------------------------------------------------------
def random_pack(n=400, seed=0, radius=2.0):
    rng = np.random.default_rng(seed)
    rho = radius * np.sqrt(rng.uniform(0, 1, n))
    th = rng.uniform(0, 2 * PI, n)
    return make_pack(rho * np.cos(th), rho * np.sin(th), rng.uniform(0, 4, n),
                     rng.uniform(0.1, 0.6, n), cyl(radius))


def test_adjacent_slabs_add_up_to_their_union():
    # Solid volume is additive in z: V(0.3, 1.7) + V(1.7, 3.1) = V(0.3, 3.1), for the full
    # cross-section (wall-cut spheres integrated) and for a core radius.
    p = random_pack()
    for radius in (None, 1.3):
        a = dn.packing_fraction(p, 0.3, 1.7, radius) * 1.4
        b = dn.packing_fraction(p, 1.7, 3.1, radius) * 1.4
        c = dn.packing_fraction(p, 0.3, 3.1, radius) * 2.8
        assert a + b == pytest.approx(c, abs=1e-9)


def test_region_enclosing_every_sphere_holds_their_whole_volume():
    # A cylinder wider and taller than the pack holds sum(pi/6 d^3) of solid.
    p = random_pack()
    reg = dn.Region(-10, 10, radius=10.0)
    expected = float((PI / 6 * p.d ** 3).sum())
    assert dn.solid_volume(p.x, p.y, p.z, p.d, reg) == pytest.approx(expected, rel=1e-12)


def test_core_volume_per_sphere_lies_between_zero_and_its_unclipped_slab_volume():
    # Clipping to a cylinder can only remove solid: 0 <= inside <= unclipped, per sphere.
    p = random_pack(seed=5)
    inside = dn.solid_volume_each(p.x, p.y, p.z, p.d, dn.Region(1.0, 2.5, radius=1.1))
    total = dn.solid_volume_each(p.x, p.y, p.z, p.d, dn.Region(1.0, 2.5))
    assert np.all(inside <= total + 1e-12)
    assert np.all(inside >= -1e-12)


# --- pack-level helpers ------------------------------------------------------------------
def test_whole_pack_divides_by_container_volume_up_to_top():
    # Two spheres d = 1 inside a cylinder radius 1, top = 2: solid = 2 * pi/6 = pi/3,
    # region = pi * 1 * 2 = 2 pi, fraction = 1/6.
    pack = make_pack([0, 0], [0, 0], [0.5, 1.5], [1, 1], cyl(1.0))
    assert dn.whole_pack(pack, top=2.0).fraction == pytest.approx(1 / 6, abs=1e-12)


def test_core_region_keeps_its_margins_from_wall_floor_and_surface():
    # Container radius 2, top 4, margins 0.5 / 0.25 / 1.0 -> radius 1.5, z 0.25..3.0.
    pack = make_pack([0], [0], [1], [1], cyl(2.0))
    m = dn.core_region(pack, wall=0.5, floor=0.25, surface=1.0, top=4.0)
    assert (m.radius, m.z0, m.z1) == (1.5, 0.25, 3.0)


def test_core_region_refuses_margins_that_leave_nothing():
    pack = make_pack([0], [0], [1], [1], cyl(1.0))
    with pytest.raises(ValueError):
        dn.core_region(pack, wall=1.0, floor=0.1, surface=0.1, top=3.0)


def test_surface_height_is_top_of_a_flat_layer_not_its_centres():
    # A square layer of d = 0.5 spheres centred at z = 0.75: tops at exactly 1.0.
    g = np.arange(-1.75, 2.0, 0.5)
    X, Y = np.meshgrid(g, g)
    keep = np.hypot(X, Y) < 1.75
    n = int(keep.sum())
    pack = make_pack(X[keep], Y[keep], np.full(n, 0.75), np.full(n, 0.5), cyl(2.0))
    assert dn.surface_height(pack) == pytest.approx(1.0, abs=1e-12)


def test_slab_profile_steps_and_stops_below_the_top():
    # thickness 1, step 0.5, start 0, stop 2.6 -> slabs at 0, 0.5, 1.0, 1.5 (1.5 + 1 = 2.5 <= 2.6).
    pack = make_pack([0], [0], [1], [1], cyl(1.0))
    rows = dn.slab_profile(pack, 1.0, 0.5, 0.0, 2.6)
    assert [r.z0 for r in rows] == [0.0, 0.5, 1.0, 1.5]


def test_six_thousand_grains_analyse_in_seconds():
    p = random_pack(n=6000, seed=1, radius=1.25)
    # CPU time of this process, not wall-clock time, so other programs on the PC do not count.
    # About 0.15 s on an idle PC.
    t = time.process_time()
    dn.whole_pack(p)
    dn.slab_profile(p, 0.5)
    dn.core_region(p, 0.3, 0.3, 0.3)
    assert time.process_time() - t < 5.0


def test_cli_prints_table_and_json(tmp_path, capsys):
    f = tmp_path / "Results.dat"
    f.write_text("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 "
                 "ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea\n"
                 "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 1 0.5 0\n"
                 "B1-G1-I2 0 0 1.5 0 0 0 1 1 1 1 1 0.5 0\n")
    assert dn.main([str(f), "--diameter", "2", "--top", "2", "--margin", "0.1", "--json"]) == 0
    import json
    out = json.loads(capsys.readouterr().out)
    # whole: 2 * pi/6 / (pi * 1 * 2) = 1/6
    assert out["whole"]["fraction"] == pytest.approx(1 / 6, abs=1e-12)
    assert dn.main([str(f), "--diameter", "2", "--top", "2", "--slab", "1"]) == 0
    assert "slab2" in capsys.readouterr().out


# --- argument checks (review items 2, 3, 4, 7) ------------------------------------------
@pytest.mark.parametrize("thickness, step", [(0.5, 0.0), (0.5, -0.25), (0.0, None), (-0.5, None)])
def test_slab_profile_rejects_nonpositive_step_or_thickness_instead_of_looping(thickness, step):
    pack = make_pack([0], [0], [1], [1], cyl(1.0))
    with pytest.raises(ValueError):
        dn.slab_profile(pack, thickness, step, 0.0, 2.0)


@pytest.mark.parametrize("top", [0.0, -1.0])
def test_whole_pack_rejects_top_at_or_below_floor(top):
    pack = make_pack([0], [0], [1], [1], cyl(1.0))
    with pytest.raises(ValueError, match="z1 > z0"):
        dn.whole_pack(pack, top=top)


def write_two_spheres(tmp_path):
    f = tmp_path / "Results.dat"
    f.write_text("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 "
                 "ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea\n"
                 "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 1 0.5 0\n"
                 "B1-G1-I2 0 0 1.5 0 0 0 1 1 1 1 1 0.5 0\n")
    return str(f)


@pytest.mark.parametrize("args", [["--slab", "0"], ["--slab", "0.5", "--step", "0"],
                                  ["--slab", "-0.5"], ["--top", "0"], ["--top", "-1"]])
def test_cli_refuses_degenerate_slabs_and_tops(tmp_path, args):
    f = write_two_spheres(tmp_path)
    with pytest.raises(SystemExit) as e:
        dn.main([f, "--diameter", "2"] + args)
    assert e.value.code == 2


def test_json_output_never_contains_nan(tmp_path, capsys):
    assert dn._finite({"a": float("nan"), "b": [1.0, float("inf")], "c": np.float64(2)}) == \
        {"a": None, "b": [1.0, None], "c": 2.0}
    f = write_two_spheres(tmp_path)
    assert dn.main([f, "--diameter", "2", "--top", "2", "--json"]) == 0

    def refuse(name):
        raise AssertionError(f"JSON contains {name}")
    json.loads(capsys.readouterr().out, parse_constant=refuse)


def test_default_core_survives_a_narrow_container():
    # Container radius 1.25 (inner diameter 2.5), two grains d = 1 -> D43 = 1.
    # wall = min(2 * 1, 1.25 / 2) = 0.625; top 4: floor = surface = min(2, 4 / 4) = 1.
    # Core: radius 1.25 - 0.625 = 0.625, z 1..3.
    pack = make_pack([0, 0.5], [0, 0], [0.5, 1.5], [1, 1], cyl(1.25))
    m = dn.core_region(pack, top=4.0)
    assert (m.radius, m.z0, m.z1) == (0.625, 1.0, 3.0)
    assert m.margins == {"wall": 0.625, "floor": 1.0, "surface": 1.0}


def test_cli_reports_empty_core_as_null_and_fails_only_when_asked(tmp_path, capsys):
    f = write_two_spheres(tmp_path)
    assert dn.main([f, "--diameter", "2", "--top", "2", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["core"]["margins"] is not None          # default core exists and says its margins
    assert dn.main([f, "--diameter", "2", "--top", "2", "--margin", "5", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["core"] is None and "empty" in out["core_reason"]


# --- behaviour the review found unprotected (item 8) -----------------------------------
def flat_layer():
    # d = 0.5 spheres centred at z = 0.75 (tops at 1.0) on a 0.5 grid inside radius 1.75.
    g = np.arange(-1.75, 2.0, 0.5)
    X, Y = np.meshgrid(g, g)
    keep = np.hypot(X, Y) < 1.75
    return X[keep], Y[keep]


def test_surface_height_takes_the_median_cell_not_the_highest_grain():
    # Flat layer (tops 1.0) plus one grain on top in one cell (top 3.0). With cell = 1 there
    # are 12+ cells at 1.0 and one at 3.0: median 1.0, max 3.0.
    x, y = flat_layer()
    n = len(x)
    pack = make_pack(np.r_[x, 0.25], np.r_[y, 0.25], np.r_[np.full(n, 0.75), 2.75],
                     np.full(n + 1, 0.5), cyl(2.0))
    assert dn.surface_height(pack, cell=1.0) == pytest.approx(1.0, abs=1e-12)


def test_surface_height_ignores_cells_outside_the_container():
    # Flat layer inside radius 2 (tops 1.0) plus 48 grains on a ring of radius 3.5 (outside the
    # container, tops 3.0). Ring cells (about 24) outnumber inside cells (12): without the
    # inside-the-container filter the median would be 3.0.
    x, y = flat_layer()
    n = len(x)
    t = np.linspace(0, 2 * PI, 48, endpoint=False)
    pack = make_pack(np.r_[x, 3.5 * np.cos(t)], np.r_[y, 3.5 * np.sin(t)],
                     np.r_[np.full(n, 0.75), np.full(48, 2.75)], np.full(n + 48, 0.5), cyl(2.0))
    assert dn.surface_height(pack, cell=1.0) == pytest.approx(1.0, abs=1e-12)


def test_volume_weighted_diameter_is_d43_not_the_mean():
    # d = 1 and 2: sum d^4 / sum d^3 = (1 + 16) / (1 + 8) = 17/9; the plain mean is 1.5.
    pack = make_pack([0, 0], [0, 0], [1, 3], [1, 2], cyl(2.0))
    assert dn.volume_weighted_diameter(pack) == pytest.approx(17 / 9, abs=1e-12)


def test_core_warns_when_it_is_about_one_grain_wide():
    # grains up to 0.6 across (volume-weighted diameter about 0.5) in a container of radius 1.25:
    # the default core radius is 0.625, under two such diameters, so the result carries a warning.
    # In a container of radius 5 the core radius is 4 and there is none.
    narrow = random_pack(n=60, seed=3, radius=1.25)
    wide = random_pack(n=400, seed=3, radius=5.0)
    assert "noisy" in (dn.core_region(narrow).warning or "")
    assert dn.core_region(wide).warning is None
