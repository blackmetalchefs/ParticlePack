"""Cohesion between the member spheres of Clump grains (docs/FANG_LAB_SPEC.md 9.1, 9.3;
ContactPhysics.Geometry, ShapedWallForces). Polyhedron cohesion is refused (test_w4_int_clumps).

Rule under test: the size of the pull keeps the convention of spheres, F = C R* (1 - h / delta)
(h <= 0: C R*), with R* = R1 R2 / (R1 + R2) of the equal-volume radii (R = d / 2 = 0.5 for d = 1, so
R* = 0.25 between two grains and R = 0.5 against a wall), but the gap h and the line of action come from
the true surfaces, and the force acts at the closest points, so it turns a grain when its line misses
the centre. Every case is in zero gravity (-gravity 0,0,0) in a Box 6 x 6 x 6, the grains put in place
at rest (-placeGrains, with Euler angles). In the physics step the last grain is placed, the pull is
computed from the placed positions and logged before the engine's step (-contactDiag 0.01), so the
logged velocity of each grain is J / m and its spin I^-1 (r x J), J = F dt (dt = 0.01). C = 1000,
Cohesion Range delta = 0.05, density 4500, so m = 4500 pi / 6 for d = 1 (also read from the log).

Shapes (from files, scaled by the program to the volume of the sphere of d = 1, centroid at the origin):
- dumbbell "0,0,0,1 / 1.999,0,0,1": two member spheres of radius k with centres +-a on the x axis,
  a = 1.999 k / 2, k = (pi/6 / V)^(1/3), V the union volume (shapes.two_sphere_union). The program
  measures V on a grid (to 1e-3), so k and a are read back from Shapes.json and every gap below is
  computed from them. Inertia across the axis: m k^2 (0.4 + (1.999/2)^2) (two spheres, overlap 2e-7
  of their volume; test_w4_shapes_run checks the engine holds it).
The equal-volume-sphere rule these replace gives other answers in every case (stated per test).
out/snap cannot run these at all (it refuses the 12-number -placeGrains form), so each test was
checked against mutants of this source instead:
- eq: grain-to-grain cohesion between equal-volume spheres about the centres (Geometry returns the
  centre-line gap), fails tips, side by side, off-centre, sphere and clump, size ratio 5, bound pair;
- notorque: the pull changes no spin (Push without the I^-1 (r x J) term), fails off-centre, side
  wall, lid, sphere and clump, size ratio 5, bound pair;
- wall: no pull from floor, wall or lid for shaped grains (ShapedWallForces returns at once), fails
  floor lying flat, side wall, lid.
Every test here fails on at least one of them.
Momentum and angular momentum about the pair's centre of mass (CONTACT line, p= and l=) are kept: both
grains feel the same J on one line.
"""
import json
import math
import os

import numpy as np
import pytest

from particula import shapes as sh
from particula.params import Params
from particula.runner import run

C, DELTA, DT, RHO = 1000.0, 0.05, 0.01, 4500.0
M = RHO * math.pi / 6
Y0 = 3.0                                  # height of the centres above the floor
DUMBBELL = "0,0,0,1\n1.999,0,0,1\n"


def go(exe, tmp_path, typ, text, places, n=2, extra_kv=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "shape.txt").write_text(text)
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": n,
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 0.3, "Cohesion": C, "Cohesion Range": DELTA,
                                  "Bed 1 Grain 1 Type": typ, "Bed 1 Grain 1 Parameters": "File = shape.txt",
                                  "Bed 1 Grain 1 Density": RHO, **(extra_kv or {})})
    places = [tuple(q) + (0,) * (12 - len(q)) for q in places]     # unturned unless Euler angles are given
    place = ";".join(",".join(f"{v:.7f}" for v in q) for q in places)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", place, "-contactDiag", "0.01"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    return r


def kv(line, skip):
    return dict(item.split("=", 1) for item in line.split()[skip:])


def first_step(r, n=2):
    """Velocities and spins of every grain in the first logged step with all n grains, in the order the
    grains were made, and the CONTACT line of that step."""
    text = r.log_text().splitlines()
    order = [ln.split()[2] for ln in text if ln.startswith("CONTACT placed")]
    assert len(order) == n, order
    rows, contact = {}, {}
    for ln in text:
        if ln.startswith("CONTACTGRAIN"):
            f = kv(ln, 1)
            rows.setdefault(float(f["t"]), {})[f["name"]] = f
        elif ln.startswith("CONTACT t="):
            f = kv(ln, 1)
            contact[float(f["t"])] = f
    t = min(t for t, v in rows.items() if len(v) == n)
    g = [{k: float(rows[t][name][k]) for k in ("vx", "vy", "vz", "wx", "wy", "wz")} for name in order]
    masses = [float(kv(ln, 3)["mass"]) for ln in text if ln.startswith("CONTACT placed")]
    return g, contact[t], masses


def vec(s):
    return np.array([float(x) for x in s.split(",")])


def dumbbell_geometry(r):
    doc = json.load(open(os.path.join(r.save_folder, "Shapes.json")))
    sp = np.asarray([s for s in doc["shapes"] if s["type"] == "Clump"][0]["spheres"])
    k = float(sp[:, 3].mean())
    a = float(np.abs(sp[:, 0]).mean())
    assert np.allclose(np.abs(sp[:, 0]), a, rtol=1e-5) and np.allclose(sp[:, 1:3], 0, atol=1e-5)
    return k, a


def force(h, rstar=0.25):
    return C * rstar * (1 - h / DELTA if h > 0 else 1.0)


def k_nominal():
    return (math.pi / 6 / sh.two_sphere_union(1.0, 1.0, 1.999)) ** (1 / 3)


# --------------------------------------------------------------------------- clumps

def test_clump_tips_attract_along_their_axis(exe, tmp_path):
    """Two dumbbells on the x axis, inner member spheres h = 0.02 apart (gap from Shapes.json's k, a):
    each gets J = F dt along x towards the other, no spin. Equal-volume spheres about the centres
    would be 2 (a + k) + h - 1 = 0.61 apart: no pull."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    x = a0 + k0 + 0.01
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(-x, Y0, 0, 0, 0, 0), (x, Y0, 0, 0, 0, 0)])
    k, a = dumbbell_geometry(r)
    h = 2 * x - 2 * a - 2 * k
    assert 0.015 < h < 0.025
    g, line, masses = first_step(r)
    assert masses == [pytest.approx(M, rel=1e-5)] * 2
    j = force(h) * DT
    assert g[0]["vx"] * M == pytest.approx(j, rel=2e-3)
    assert g[1]["vx"] * M == pytest.approx(-j, rel=2e-3)
    for q in g:
        assert abs(q["vy"]) < 1e-6 and abs(q["vz"]) < 1e-6
        assert max(abs(q["wx"]), abs(q["wy"]), abs(q["wz"])) < 1e-6


def test_clump_side_by_side_is_one_pull_at_the_middle(exe, tmp_path):
    """Two parallel dumbbells one above the other, both member pairs h apart: one pull F (not one per
    pair), acting at the middle of the two contacts, so no spin. Equal-volume spheres would overlap by
    1 - (2k + h) = 0.19 and pull with C R* = 250 instead of F = 150 (h = 0.02)."""
    k0 = k_nominal()
    dy = 2 * k0 + 0.02
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(0, Y0, 0, 0, 0, 0), (0, Y0 + dy, 0, 0, 0, 0)])
    k, a = dumbbell_geometry(r)
    h = dy - 2 * k
    g, line, _ = first_step(r)
    j = force(h) * DT
    assert g[0]["vy"] * M == pytest.approx(j, rel=2e-3)
    assert g[1]["vy"] * M == pytest.approx(-j, rel=2e-3)
    for q in g:
        assert max(abs(q["wx"]), abs(q["wy"]), abs(q["wz"])) < 1e-6


def test_clump_pull_off_centre_turns_the_grain_and_keeps_angular_momentum(exe, tmp_path):
    """Dumbbell A along x at the origin; dumbbell B standing on end (Euler z = 90) over A's right member
    sphere, gap h. The pull is vertical through x = a: A gets v_y = J / m and w_z = a J / I (I = m k^2
    (0.4 + 0.9995^2)), B gets -J / m and no spin (the line passes through its axis). Angular momentum
    about the common centre: orbit -a J, spin +a J, sum 0. Equal-volume spheres: centres
    sqrt(a^2 + (2k + h + a)^2) = 1.26 apart, no pull at all."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    yb = Y0 + 2 * k0 + 0.02 + a0
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(0, Y0, 0, 0, 0, 0), (a0, yb, 0, 0, 0, 0, 0, 0, 0, 0, 0, 90)])
    k, a = dumbbell_geometry(r)
    h = (yb - a) - Y0 - 2 * k
    g, line, _ = first_step(r)
    j = force(h) * DT
    inertia = M * k * k * (0.4 + (1.999 / 2) ** 2)
    assert g[0]["vy"] * M == pytest.approx(j, rel=2e-3)
    assert g[1]["vy"] * M == pytest.approx(-j, rel=2e-3)
    assert g[0]["wz"] == pytest.approx(a * j / inertia, rel=5e-3)
    assert abs(g[0]["wx"]) < 1e-6 and abs(g[0]["wy"]) < 1e-6
    assert max(abs(g[1]["wx"]), abs(g[1]["wy"]), abs(g[1]["wz"])) < 1e-3 * abs(g[0]["wz"])
    p, l = vec(line["p"]), vec(line["l"])
    assert np.abs(p).max() < 1e-4 * j
    assert np.abs(l).max() < 2e-3 * a * j


def test_clump_on_the_floor_lying_flat(exe, tmp_path):
    """A dumbbell lying along x, both member spheres h above the floor: pull C R (1 - h / delta) down,
    R = 0.5, at the middle of the two contacts: no spin. The equal-volume sphere about the centre
    (radius 0.5 > k) would sink 0.5 - k - h = 0.08 into the floor and pull with C R = 500."""
    k0 = k_nominal()
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(0, k0 + 0.02, 0, 0, 0, 0)], n=1)
    k, a = dumbbell_geometry(r)
    h = k0 + 0.02 - k
    g, line, _ = first_step(r, n=1)
    j = force(h, 0.5) * DT
    assert g[0]["vy"] * M == pytest.approx(-j, rel=2e-3)
    assert max(abs(g[0]["wx"]), abs(g[0]["wy"]), abs(g[0]["wz"])) < 1e-6


def test_clump_against_the_side_wall_turns_it(exe, tmp_path):
    """A dumbbell turned 10 degrees about z (right member up) with its right member h = 0.02 from the
    +x wall of the 6-wide box (inner face x = 3): centre x = 3 - h - k - a cos 10, y = 3 (far from the
    floor and the open top). Only that member is in range (the left one is 2 a cos 10 + h = 0.80
    further): the pull C R (1 - h / delta), R = 0.5, acts along +x at the member's point nearest the
    wall, arm r = (a cos 10 + k, a sin 10, 0) from the centre, so v_x = J / m and
    w_z = (r x J)_z / I = -a sin 10 J / I (I = m k^2 (0.4 + 0.9995^2), z stays a principal axis).
    The equal-volume sphere about the centre is 3 - x - 0.5 = 0.31 from the wall: no pull."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    t = math.radians(10)
    x = 3 - 0.02 - k0 - a0 * math.cos(t)
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(x, 3.0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 10)], n=1)
    k, a = dumbbell_geometry(r)
    h = 3 - (x + a * math.cos(t) + k)
    g, _, _ = first_step(r, n=1)
    j = force(h, 0.5) * DT
    inertia = M * k * k * (0.4 + (1.999 / 2) ** 2)
    assert g[0]["vx"] * M == pytest.approx(j, rel=2e-3)
    assert abs(g[0]["vy"]) < 1e-4 * j / M and abs(g[0]["vz"]) < 1e-4 * j / M
    assert g[0]["wz"] == pytest.approx(-a * math.sin(t) * j / inertia, rel=5e-3)
    assert abs(g[0]["wx"]) < 1e-6 and abs(g[0]["wy"]) < 1e-6


def test_clump_under_the_closed_lid_turns_it(exe, tmp_path):
    """The lid closes when the tap starts (Lid During Agitation), its underside at the box's inner
    height 6 above the floor. A dumbbell turned 10 degrees about z (right member up), at rest in zero
    gravity with the top of its right member h = 0.02 under the lid: centre y = 6 - h - k - a sin 10.
    In the first step with the lid closed the pull C R (1 - h / delta), R = 0.5, acts along +y at the
    member's top, arm r = (a cos 10, a sin 10 + k, 0): v_y = J / m and w_z = a cos 10 J / I. The tap
    has lifted the container by less than 1e-3 by then (Tap Height 0.01), which changes h and so J by
    under 3 % but not the arm: w_z I / (v_y m) = a cos 10 to 0.5 %. Before the lid closes the grain is
    out of every surface's range and stays at rest. The equal-volume sphere about the centre is
    6 - y - 0.5 = 0.29 from the lid: no pull, no spin."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    t = math.radians(10)
    y = 6 - 0.02 - k0 - a0 * math.sin(t)
    r = go(exe, tmp_path, "Clump", DUMBBELL, [(0, y, 0, 0, 0, 0, 0, 0, 0, 0, 0, 10)], n=1,
           extra_kv={"Settle Max Time": 0.3, "Tap Count": 1, "Tap Height": 0.01, "Lid During Agitation": True})
    assert "Lid During Agitation: lid closed" in r.log_text()
    k, a = dumbbell_geometry(r)
    h = 6 - (y + a * math.sin(t) + k)
    rows = [kv(ln, 1) for ln in r.log_text().splitlines() if ln.startswith("CONTACTGRAIN")]
    moving = [f for f in rows if abs(float(f["vy"])) > 1e-9]
    assert moving and float(moving[0]["t"]) >= 0.3 - 1e-6, rows[:3]
    still = [f for f in rows if float(f["t"]) < float(moving[0]["t"])]
    assert len(still) > 10 and all(float(f["wz"]) == 0 for f in still)
    f = {q: float(moving[0][q]) for q in ("vx", "vy", "vz", "wx", "wy", "wz")}
    j = force(h, 0.5) * DT
    inertia = M * k * k * (0.4 + (1.999 / 2) ** 2)
    assert f["vy"] * M == pytest.approx(j, rel=3e-2)
    assert f["wz"] * inertia / (f["vy"] * M) == pytest.approx(a * math.cos(t), rel=5e-3)
    assert abs(f["vx"]) < 1e-3 * f["vy"] and abs(f["wx"]) < 1e-6 and abs(f["wy"]) < 1e-6


def two_groups(p, specs):
    """Bed 1 with one grain group per spec (keys of 'Bed 1 Grain k' without the prefix), equal shares;
    every other key copied from Grain 1."""
    base = [(key[len("Bed 1 Grain 1 "):], value) for _, key, value in list(p.items()) if key.startswith("Bed 1 Grain 1 ")]
    for k, spec in enumerate(specs, start=1):
        for name, value in base:
            p.set(f"Bed 1 Grain {k} {name}", value)
        p.set(f"Bed 1 Grain {k} Proportion", 1.0 / len(specs))
        for name, value in spec.items():
            p.set(f"Bed 1 Grain {k} {name}", value)
    return p.update({"Bed 1 Number of Grains": len(specs)})


def go_mixed(exe, tmp_path, specs, psd, places, extra_kv=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "shape.txt").write_text(DUMBBELL)
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": len(places),
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 0.3, "Cohesion": C, "Cohesion Range": DELTA, "Bed 1 Grain 1 Density": RHO,
                                  **(extra_kv or {})})
    two_groups(p, specs)
    places = [tuple(q) + (0,) * (12 - len(q)) for q in places]
    place = ";".join(",".join(f"{v:.7f}" for v in q) for q in places)
    r = run(exe, p, str(tmp_path), psd=psd, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", place, "-contactDiag", "0.01"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    return r


def placed(r):
    """(serial, radius, outer) of each placed grain, in the order made."""
    return [(int(f["serial"]), float(f["radius"]), float(f["outer"])) for f in
            (kv(ln, 3) for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed"))]


def test_sphere_and_clump(exe, tmp_path):
    """A Sphere (d = 1) and a dumbbell (d = 1), which one is made first unknown, so the places work
    either way: P1 = (0, Y0, 0), P2 = (a, Y0 + k + 0.5 + h, 0), h = 0.02. Dumbbell at P1: its right
    member (at x = a) is under the sphere; sphere at P1: the dumbbell's left member (x = a - a = 0) is
    over the sphere. Either way the pull C R* (1 - h / delta), R* = 0.25, is vertical through that
    member, at arm a along x from the dumbbell's centre on the side of the sphere: the dumbbell gets
    w_z = +a J / I in both cases ((a,0,0) x (0,J,0) and (-a,0,0) x (0,-J,0)), each grain v_y = J / m
    towards the other, the sphere no spin, and its mass is the true one, m = 4500 pi / 6, from the
    step it is made in (the prefab's is 200). Its other member is 0.31 from the sphere. The
    equal-volume sphere about the dumbbell's centre overlaps the sphere (centres 0.99 apart): a pull
    of C R* along the slanted line instead."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    h0 = 0.02
    r = go_mixed(exe, tmp_path, [{"Type": "Sphere"}, {"Type": "Clump", "Parameters": "File = shape.txt"}],
                 {"Mono": [(1.0, 1.0)]}, [(0, Y0, 0, 0, 0, 0), (a0, Y0 + k0 + 0.5 + h0, 0, 0, 0, 0)])
    k, a = dumbbell_geometry(r)
    h = h0 + k0 - k
    g, line, masses = first_step(r)
    assert masses == [pytest.approx(M, rel=1e-5)] * 2
    kinds = ["clump" if outer > 0.6 else "sphere" for _, _, outer in placed(r)]
    assert sorted(kinds) == ["clump", "sphere"]
    j = force(h) * DT
    inertia = M * k * k * (0.4 + (1.999 / 2) ** 2)
    low, high = g[0], g[1]                      # the first made is at P1, below
    assert low["vy"] * M == pytest.approx(j, rel=2e-3)
    assert high["vy"] * M == pytest.approx(-j, rel=2e-3)
    clump, sphere = (g[0], g[1]) if kinds[0] == "clump" else (g[1], g[0])
    assert clump["wz"] == pytest.approx(a * j / inertia, rel=5e-3)
    assert max(abs(sphere["wx"]), abs(sphere["wy"]), abs(sphere["wz"])) < 1e-6
    assert np.abs(vec(line["p"])).max() < 1e-4 * j


def test_clump_pair_size_ratio_5(exe, tmp_path):
    """A dumbbell of d = 1 (group Big) and one of d = 0.2 (group Fine): k_s = 0.2 k, a_s = 0.2 a,
    m_s = 0.008 m, R* = 0.5 x 0.1 / 0.6 = 1/12. A first run with the two far apart gives the order the
    grains are made in (the same seed makes them in the same order). Then the big one lies along x at
    (0, Y0, 0) and the small one stands on end (Euler z = 90) over the big one's right member, h = 0.01:
    centre (a, Y0 + k + h + k_s + a_s, 0). The pull J = C R* (1 - h / delta) dt is vertical through the
    big one's member at arm a and through the small one's axis: big v_y = J / m, w_z = a J / I,
    small v_y = -J / m_s and no spin. The next closest member pair is 2 a_s = 0.16 further. The
    equal-volume spheres (radii 0.5 and 0.1) are 0.10 apart, beyond delta = 0.05: no pull."""
    specs = [{"Type": "Clump", "Parameters": "File = shape.txt", "PDF": "Big"},
             {"Type": "Clump", "Parameters": "File = shape.txt", "PDF": "Fine"}]
    psd = {"Big": [(1.0, 1.0)], "Fine": [(0.2, 1.0)]}
    first = go_mixed(exe, tmp_path / "order", specs, psd, [(-2, 2, 0, 0, 0, 0), (2, 2, 0, 0, 0, 0)])
    sizes = [rad for _, rad, _ in placed(first)]
    assert sorted(sizes) == [pytest.approx(0.1, rel=1e-4), pytest.approx(0.5, rel=1e-4)]
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    h0 = 0.01
    big = (0, Y0, 0, 0, 0, 0)
    small = (a0, Y0 + k0 + h0 + 0.2 * k0 + 0.2 * a0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 90)
    places = [big, small] if sizes[0] > sizes[1] else [small, big]
    r = go_mixed(exe, tmp_path / "pair", specs, psd, places)
    assert [rad for _, rad, _ in placed(r)] == sizes
    k, a = dumbbell_geometry(r)
    h = h0 + 1.2 * (k0 - k) + 0.2 * (a0 - a)
    g, line, masses = first_step(r)
    ib, isml = (0, 1) if sizes[0] > sizes[1] else (1, 0)
    assert masses[ib] == pytest.approx(M, rel=1e-5) and masses[isml] == pytest.approx(0.008 * M, rel=1e-4)
    j = C * (1 / 12) * (1 - h / DELTA) * DT
    inertia = M * k * k * (0.4 + (1.999 / 2) ** 2)
    assert g[ib]["vy"] * M == pytest.approx(j, rel=2e-3)
    assert g[isml]["vy"] * 0.008 * M == pytest.approx(-j, rel=2e-3)
    assert g[ib]["wz"] == pytest.approx(a * j / inertia, rel=5e-3)
    assert max(abs(g[isml]["wx"]), abs(g[isml]["wy"]), abs(g[isml]["wz"])) < 1e-2 * abs(g[ib]["wz"])
    assert np.abs(vec(line["p"])).max() < 1e-4 * j


def test_bound_clump_pair_at_the_limit_stays_bound(exe, tmp_path):
    """Two dumbbells crossing at 30 degrees, at rest at half the range (h = delta / 2 = 0.01, Cohesion
    Range 0.02) between B's left member and A's right one: B's centre (a + a cos 30, Y0 + 2k + h,
    -a sin 30), Euler y = 30, so B's left member sits over A's right member. Cohesion at a step ratio
    of 0.048, just under the Clump limit of 0.05: C = 0.048 delta / dt^2 x m / R*, R* = 0.25. Zero
    gravity, 6 s. The pair starts with E0 = ke + pe = -C R* (delta - h)^2 / (2 delta) = -W / 4, W the
    well depth C R* delta / 2 (the first logged step, before any move, has pe = -W / 4). It must stay bound (pe < 0 in every logged step: the closest members
    never more than delta apart), gain less than W of energy (the limit's criterion; an exact
    integrator gains none), and keep momentum 0 (equal and opposite impulses). Equal-volume spheres
    about the centres (mutant eq) have a gap of 0.11, beyond the range: pe = 0, so this fails there;
    without the spin change (mutant notorque) it fails too."""
    k0 = k_nominal()
    a0 = 1.999 * k0 / 2
    delta, h0 = 0.02, 0.01
    c = 0.048 * delta / DT ** 2 * M / 0.25
    t = math.radians(30)
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "shape.txt").write_text(DUMBBELL)
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 2,
                                  "Container Type": "Box", "Container Scale": [10, 10, 10], "Sleep Threshold": 0,
                                  "Settle Max Time": 6, "Settle Hold Time": 20, "Cohesion": c, "Cohesion Range": delta,
                                  "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": "File = shape.txt",
                                  "Bed 1 Grain 1 Density": RHO, "Max Angular Velocity": 100})
    places = [(0, Y0, 0) + (0,) * 9, (a0 + a0 * math.cos(t), Y0 + 2 * k0 + h0, -a0 * math.sin(t)) + (0,) * 6 + (0, 30, 0)]
    place = ";".join(",".join(f"{v:.7f}" for v in q) for q in places)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", place, "-contactDiag", "0.01"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    info = json.load(open(r.run_info_path))
    assert info["cohesion_step_ratio"] == pytest.approx(0.048, rel=1e-4)
    assert info["cohesion_step_limit"] == pytest.approx(0.05)
    rows = [kv(ln, 1) for ln in r.log_text().splitlines() if ln.startswith("CONTACT t=")]
    rows = [f for f in rows if f["grains"] == "2"]
    assert float(rows[-1]["t"]) - float(rows[0]["t"]) > 5.5
    well = c * 0.25 * delta / 2
    e = np.array([float(f["ke"]) + float(f["ke_rot"]) + float(f["pe_cohesion"]) for f in rows])
    pe = np.array([float(f["pe_cohesion"]) for f in rows])
    assert pe[0] == pytest.approx(-well / 4, rel=0.02)
    assert np.all(pe < 0)
    assert e.max() + well / 4 < well
    mom = np.array([vec(f["p"]) for f in rows])
    assert np.abs(mom).max() < 1e-3 * math.sqrt(2 * M * well)
