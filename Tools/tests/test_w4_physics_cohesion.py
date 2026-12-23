"""Cohesion (docs/FANG_LAB_SPEC.md 9.1, ContactPhysics.cs).

Pull-off from a flat wall: a grain touching a Box wall, gravity pointing straight away from the wall
(test option -gravity 9.81,0,0, the grain on the -x wall), feels the pull-off force C R (reduced
radius against a flat wall = R) against its weight m g. Bond number Bo = C R / (m g): above 1 it
stays on the wall, below 1 it falls across the box to the +x wall. m is the grain's Rigidbody mass
(density x the true volume of the sphere it collides, pi/6 for d = 1: m = 4500 pi / 6 = 2356.194,
also read from the CONTACT placed line), so the threshold is exact. Bo = 2 and 0.5 leave a factor 2
either side.

Size: at the same C, Bo scales as R / R^3 = 1 / R^2: a grain of d = 0.2 has 25 times the Bond
number of a grain of d = 1, so C chosen for Bo = 0.5 at d = 1 gives Bo = 12.5 at d = 0.2.

Energy: two grains in zero gravity, gap 0.05 inside a range of 0.1, bounciness 0.8: they attract,
collide, rebound and collide again and again. At each widest separation they are momentarily at
rest, so the energy there is the cohesion energy of that gap alone: a widest gap that grew would be
energy made from nothing. The widest gaps must not grow by more than 0.001 (the sampling error of a
peak taken at whole steps: half the relative acceleration x dt^2, 2 x 3.9 x 1e-4 / 2 = 4e-4) and must
end below 0.9 x the first. C = 36000 gives a cohesion step ratio of 0.0039, under the limit with
bounciness (0.005).

Step ratio: s = (C R* / m) dt^2 / Cohesion Range for an equal pair of the smallest grain (R* = R / 2,
m the Rigidbody mass) is written to RunInfo.json and, above 0.5 (0.005 with a bounciness above 0),
refused with exit 2 before the save folder is made; the message gives the highest Cohesion, the
Fixed Delta Time and the Cohesion Range that pass, and each of them does pass.
"""
import os
import json
import math

import numpy as np
import pytest

from particula.params import Params
from particula.runner import run

G = 9.81
M1 = 4500 * math.pi / 6  # Rigidbody mass, d = 1, density 4500: the true sphere's volume (checked against the log)


def go(exe, tmp_path, kv, extra, psd=((1.0, 1.0),), settle=3.0, n=1):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Grain Count Goal": n, "Container Type": "Box", "Container Scale": [4, 4, 4],
                                  "Sleep Threshold": 0, "Settle Max Time": settle}).update(kv)
    r = run(exe, p, str(tmp_path), psd={"Mono": list(psd)}, timeout=300, seed=1, extra_args=["-testOptions"] + extra)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    return r


def placed_mass(r):
    lines = [ln for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed")]
    assert lines, "the grain was not placed (-placeGrains)"
    return [float(dict(kv.split("=", 1) for kv in ln.split()[3:])["mass"]) for ln in lines]


def final_x(r):
    with open(r.results_path) as fh:
        return [float(ln.split()[1]) for ln in fh.read().splitlines()[1:]]


@pytest.mark.parametrize("bond,stays", [(2.0, True), (0.5, False), (0.0, False)])
def test_cohesion_pull_off_from_wall(exe, tmp_path, bond, stays):
    """d = 1 on the -x wall of a 4-wide box (inner faces at x = -2 and +2), centre at x = -1.5."""
    c = bond * M1 * G / 0.5
    r = go(exe, tmp_path, {"Cohesion": c}, ["-gravity", "9.81,0,0", "-placeGrains", "-1.5,2,0,0,0,0", "-contactDiag", "0.5"])
    assert placed_mass(r)[0] == pytest.approx(M1, rel=1e-5)
    x = final_x(r)[0]
    if stays:
        assert x == pytest.approx(-1.5, abs=0.005)
    else:
        assert x == pytest.approx(1.5, abs=0.005)     # fell across the box onto the +x wall


@pytest.mark.parametrize("d,stays", [(0.2, True), (1.0, False)])
def test_cohesion_bond_number_scales_with_size(exe, tmp_path, d, stays):
    """The same Cohesion (Bo = 0.5 at d = 1): the fine grain (Bo = 12.5) stays on the wall, the coarse one falls."""
    c = 0.5 * M1 * G / 0.5
    rr = d / 2
    r = go(exe, tmp_path, {"Cohesion": c}, ["-gravity", "9.81,0,0", "-placeGrains", f"{-2 + rr},2,0,0,0,0"], psd=((d, 1.0),))
    m = placed_mass(r)[0]
    assert m == pytest.approx(M1 * d ** 3, rel=1e-4)
    bond = c * rr / (m * G)
    assert (bond > 1) == stays
    x = final_x(r)[0]
    assert x == pytest.approx(-2 + rr if stays else 2 - rr, abs=0.005)


def test_cohesion_energy_does_not_grow(exe, tmp_path):
    c = 36000.0               # F0 = C x 0.25 = 9000: impact speed about 0.15 each from a gap of 0.05
    r = go(exe, tmp_path, {"Cohesion": c, "Cohesion Range": 0.1, "Bounce Threshold": 0.01,
                           "Bed 1 Grain 1 Bounciness": 0.8},
           ["-gravity", "0,0,0", "-placeGrains", "-0.525,2,0,0,0,0;0.525,2,0,0,0,0", "-contactDiag", "0.01"], n=2)
    pos = {}
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            pos.setdefault(float(f["t"]), []).append(float(f["x"]))
    gaps = np.array([(t, max(x) - min(x) - 1.0) for t, x in sorted(pos.items()) if len(x) == 2])
    g = gaps[:, 1]
    peaks = [g[i] for i in range(1, len(g) - 1) if g[i] >= g[i - 1] and g[i] > g[i + 1]]
    assert len(peaks) >= 8, peaks                 # they bounced many times
    assert peaks[0] <= 0.05 + 0.001
    for p0, p1 in zip(peaks, peaks[1:]):
        assert p1 <= p0 + 0.001, peaks
    assert peaks[-1] < 0.9 * peaks[0], peaks
    assert g.min() > -0.02                        # they never sank into each other


@pytest.mark.parametrize("gap,factor", [(0.02, 0.6), (-0.01, 1.0)])
def test_cohesion_force_between_unequal_grains(exe, tmp_path, gap, factor):
    """A grain of d = 0.2 and one of d = 1 (two levels of the search grid apart: cells 0.25 and 4.0
    wide at Cohesion Range 0.05) in zero gravity, surfaces at gap h. In the step the second grain is
    put in place the pull is computed from the placed positions, so each grain's velocity logged in
    that step is F dt / m, F = C R* (1 - h / delta) (h <= 0: C R*), R* = 0.5 x 0.1 / 0.6, along the line
    of centres. Checked to 0.2 % (float32 velocities and masses)."""
    c, delta, dt = 1000.0, 0.05, 0.01
    r_small, r_big = 0.1, 0.5
    # Fining Upward: the first grain made is the big one, the second the small one (the program
    # counts the grain before sampling: 1.000001 - 1/2 picks d = 1, 1.000001 - 2/2 picks d = 0.2)
    x_small = gap + r_small
    r = go(exe, tmp_path, {"Cohesion": c, "Cohesion Range": delta, "Bed 1 Grain 1 Deposition Type": "FiningUpward"},
           ["-gravity", "0,0,0", "-placeGrains", f"{-r_big},2,0,0,0,0;{x_small},2,0,0,0,0", "-contactDiag", "0.01"],
           psd=((0.2, 0.5), (1.0, 0.5)), n=2, settle=0.5)
    placed = [dict(kv.split("=", 1) for kv in ln.split()[3:]) for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed")]
    radii = [float(p["radius"]) for p in placed][::-1]
    masses = [float(p["mass"]) for p in placed][::-1]      # small, big
    assert radii == [pytest.approx(r_small, rel=1e-5), pytest.approx(r_big, rel=1e-5)]
    rows = {}
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            rows.setdefault(float(f["t"]), []).append((float(f["x"]), float(f["vx"]), float(f["vy"])))
    first = sorted((t, v) for t, v in rows.items() if len(v) == 2)[0][1]
    small = [v for v in first if v[0] > 0][0]
    big = [v for v in first if v[0] < 0][0]
    rstar = r_small * r_big / (r_small + r_big)
    force = c * rstar * factor
    assert masses[0] * -small[1] == pytest.approx(force * dt, rel=2e-3)    # pulled towards -x
    assert masses[1] * big[1] == pytest.approx(force * dt, rel=2e-3)       # pulled towards +x
    assert abs(small[2]) < 1e-6 and abs(big[2]) < 1e-6


def test_cohesive_pack_settles(exe, tmp_path):
    """300 grains of d = 1 at Bo = 10 in a cylinder: the pack settles (attraction does not keep a
    resting pack moving) and nothing is lost."""
    c = 10 * M1 * G / 0.25
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Grain Count Goal": 300, "Container Scale": [6, 20, 6], "Cohesion": c})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=3)
    assert r.exit_code == 0, r.log_text()[-2000:]
    info = json.load(open(r.run_info_path))
    assert info["settled"] is True
    assert info["lost_grains"] == 0
    assert info["saved_grains"] == 300


def test_contact_values_refused(exe, tmp_path):
    """Negative coefficients, a range of 0, a Max Angular Velocity of 0 or less: exit 2 before anything
    runs (the save folder is not made)."""
    for i, kv in enumerate(({"Rolling Resistance": -0.1}, {"Cohesion": -1}, {"Cohesion Range": 0}, {"Cohesion Range": -0.01},
                            {"Max Angular Velocity": 0}, {"Max Angular Velocity": -1})):
        p = Params.template().update({"Grain Count Goal": 5}).update(kv)
        r = run(exe, p, str(tmp_path / f"case{i}"), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=1)
        assert r.exit_code == 2, (kv, r.log_text()[-800:])
        msg = r.events("ERROR")[0]["msg"]
        assert list(kv)[0] in msg and "unknown key" not in msg, msg     # refused for its value, not as a key
        assert not os.path.exists(r.save_folder), os.listdir(r.save_folder)


def step_ratio(c, d, delta=0.02, dt=0.01):
    m, radius = M1 * d ** 3, d / 2
    return c * (radius / 2) / m * dt * dt / delta


def small_run(exe, folder, kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 20,
                                  "Container Scale": [4, 10, 4], "Settle Max Time": 0}).update(kv)
    return run(exe, p, str(folder), psd={"Mono": [(0.5, 0.5), (1.0, 0.5)]}, timeout=300, seed=1)


def test_cohesion_step_ratio_written(exe, tmp_path):
    """Smallest grain d = 0.5 (m = M1 / 8, R = 0.25): s = C x 0.125 / m x 1e-4 / 0.02; null without cohesion."""
    c = 3e4
    r = small_run(exe, tmp_path / "on", {"Cohesion": c})
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    assert info["cohesion_step_ratio"] == pytest.approx(step_ratio(c, 0.5), rel=1e-4)
    r = small_run(exe, tmp_path / "off", {})
    assert r.exit_code == 0
    assert json.load(open(r.run_info_path))["cohesion_step_ratio"] is None


@pytest.mark.parametrize("bounce", [0.0, 0.3])
def test_cohesion_step_ratio_refused(exe, tmp_path, bounce):
    """Twice the limit: exit 2, the save folder untouched, and each of the three values the message gives
    (highest Cohesion, Fixed Delta Time, Cohesion Range) runs."""
    import re
    limit = 0.005 if bounce > 0 else 0.5
    c = 2 * limit / step_ratio(1.0, 0.5)
    kv = {"Cohesion": c, "Bed 1 Grain 1 Bounciness": bounce}
    r = small_run(exe, tmp_path / "refused", kv)
    assert r.exit_code == 2, r.log_text()[-1500:]
    msg = r.events("ERROR")[0]["msg"]
    assert not os.path.exists(r.save_folder)
    assert "Cohesion =" in msg and "step ratio" in msg, msg
    num = r"([0-9.eE+-]+)"
    c_max = float(re.search(r"Lower Cohesion to at most " + num, msg).group(1).rstrip(","))
    dt_max = float(re.search(r"Fixed Delta Time to at most " + num, msg).group(1).rstrip(","))
    range_min = float(re.search(r"Cohesion Range to at least " + num, msg).group(1).rstrip(","))
    assert c_max == pytest.approx(c / 2, rel=1e-3)
    assert dt_max == pytest.approx(0.01 / math.sqrt(2), rel=1e-3)
    assert range_min == pytest.approx(0.04, rel=1e-3)
    for i, fix in enumerate(({"Cohesion": c_max}, {"Fixed Delta Time": dt_max}, {"Cohesion Range": range_min})):
        ok = small_run(exe, tmp_path / f"fix{i}", {**kv, **fix})
        assert ok.exit_code == 0, (fix, ok.log_text()[-1500:])
        assert json.load(open(ok.run_info_path))["cohesion_step_ratio"] <= limit
