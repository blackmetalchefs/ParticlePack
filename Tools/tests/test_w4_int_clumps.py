"""Cohesion limits per grain type, the Polyhedron refusal, Clump cohesion through a tap, the true mass
of a sphere in the step it is made, and a one-grain run that saves in its first step
(docs/FANG_LAB_SPEC.md 9.1; BuildWorld.CheckContactParameters, ContactPhysics.Ratios, LoadState,
ShapedWallForces; BuildWorld.StepSettle).

Units: d = 1 grains of density 4500 have m = M = 4500 pi / 6; dt = 0.01, Cohesion Range delta = 0.02
unless stated. Step ratio s = (C R* / m) dt^2 / delta, R* = R / 2 = 0.25 for an equal pair of d = 1, so
C = s delta / dt^2 x M / 0.25. Limits: Clump 0.05, the other types 0.5, every type 0.005 with a
Bounciness above 0 (ContactPhysics.MaxStepRatio*).
"""
import json
import math
import os
import re

import numpy as np
import pytest

from particula.params import Params
from particula.runner import run

M = 4500 * math.pi / 6
DT, DELTA = 0.01, 0.02
CLUMP = "Spheres = 3, SizeRatio = 0.6, Spread = 1"
POLY = "Corners = 10, Elongation = 1.5"
DUMBBELL = "0,0,0,1\n1.999,0,0,1\n"
CHAIN = "".join(f"{1.6 * i},0,0,1\n" for i in range(5))


def c_at(s, m=M, rstar=0.25, delta=DELTA, dt=DT):
    return s * delta / (dt * dt) * m / rstar


def groups(p, specs):
    base = [(key[len("Bed 1 Grain 1 "):], value) for _, key, value in list(p.items()) if key.startswith("Bed 1 Grain 1 ")]
    for k, spec in enumerate(specs, start=1):
        for name, value in base:
            p.set(f"Bed 1 Grain {k} {name}", value)
        p.set(f"Bed 1 Grain {k} Proportion", 1.0 / len(specs))
        for name, value in spec.items():
            p.set(f"Bed 1 Grain {k} {name}", value)
    return p.update({"Bed 1 Number of Grains": len(specs)})


def small(kv, specs=None):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 20,
                                  "Container Scale": [4, 10, 4], "Settle Max Time": 0})
    p.update(kv)
    return groups(p, specs) if specs else p


def kv(line, skip):
    return dict(item.split("=", 1) for item in line.split()[skip:])


# --------------------------------------------------------------------------- refusal and limits

def test_polyhedron_cohesion_refused(exe, tmp_path):
    """Cohesion > 0 with a Polyhedron group is exit 2 before the save folder exists, alone or beside a
    Sphere group (the message names that group, says cohesion between polyhedra is not supported and
    points to Clump grains). The same Polyhedron group with Cohesion 0 runs. out/snap runs all three."""
    for name, kv_, specs, where in (("alone", {"Cohesion": 1000, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": POLY}, None, "Bed 1 Grain 1"),
                                    ("mixed", {"Cohesion": 1000}, [{}, {"Type": "Polyhedron", "Parameters": POLY}], "Bed 1 Grain 2")):
        r = run(exe, small(kv_, specs), str(tmp_path / name), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
        assert r.exit_code == 2, r.log_text()[-1500:]
        assert not os.path.exists(r.save_folder)
        msg = r.events("ERROR")[0]["msg"]
        assert where in msg and "Polyhedron" in msg and "not supported" in msg and "Clump" in msg, msg
    ok = run(exe, small({"Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": POLY}), str(tmp_path / "zero"),
             psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
    assert ok.exit_code == 0, ok.log_text()[-1500:]


def test_cohesion_step_ratio_and_limit_are_the_binding_groups(exe, tmp_path):
    """RunInfo cohesion_step_ratio and cohesion_step_limit are both the binding group's, the one with the
    largest ratio / limit, so ratio <= limit in every accepted run. s = C (d / 4) / (M d^3) dt^2 / delta
    for a group whose smallest grains have diameter d (R* = d / 4, mass M d^3; a Clump's volume and
    radius are its PSD sphere's), so s goes as 1 / d^2.
    - Spheres of d = 0.5 only, C = 300: s = 300 x 0.125 / (M / 8) x 1e-4 / 0.02 = 6.4e-4, limit 0.5.
    - The same spheres beside Clumps of d = 1, C = 300: the spheres have s = 6.4e-4 (ratio / limit 1.3e-3),
      the clumps a quarter of it, 1.6e-4 (ratio / limit 3.2e-3): the clumps bind, 1.6e-4 with 0.05.
    - Spheres of d = 0.3 beside Clumps of d = 1, C = 84814.5: the spheres have s = 84814.5 x 0.075 /
      (0.027 M) x 1e-4 / 0.02 = 0.49995 (ratio / limit 0.9999), the clumps 0.09 of it, 0.045 (0.9): the
      spheres bind, 0.49995 with 0.5 (the build before this rule wrote 0.49995 with 0.05).
    - Spheres of d = 0.5 with a Bounciness above 0: 6.4e-4 with 0.005. Cohesion 0: both null."""
    c = 300.0
    s_fine = c * 0.125 / (M / 8) * DT * DT / DELTA
    c3 = 84814.5
    s3 = c3 * 0.075 / (0.027 * M) * DT * DT / DELTA
    mixed = [{"PDF": "Fine"}, {"Type": "Clump", "Parameters": CLUMP, "PDF": "Big"}]
    cases = (("sphere", {"Cohesion": c}, None, {"Mono": [(0.5, 1.0)]}, s_fine, 0.5),
             ("clump", {"Cohesion": c}, mixed, {"Fine": [(0.5, 1.0)], "Big": [(1.0, 1.0)]}, s_fine / 4, 0.05),
             ("fine_sphere", {"Cohesion": c3}, mixed, {"Fine": [(0.3, 1.0)], "Big": [(1.0, 1.0)]}, s3, 0.5),
             ("bouncy", {"Cohesion": c, "Bed 1 Grain 1 Bounciness": 0.3}, None, {"Mono": [(0.5, 1.0)]}, s_fine, 0.005),
             ("none", {}, None, {"Mono": [(0.5, 1.0)]}, None, None))
    assert s3 == pytest.approx(0.49995, abs=1e-5)
    for name, kv_, specs, psd, ratio, limit in cases:
        r = run(exe, small(kv_, specs), str(tmp_path / name), psd=psd, timeout=300, seed=1)
        assert r.exit_code == 0, (name, r.log_text()[-1500:])
        info = json.load(open(r.run_info_path))
        assert "cohesion_step_limit" in info, sorted(info)
        if limit is None:
            assert info["cohesion_step_limit"] is None and info["cohesion_step_ratio"] is None
            continue
        assert info["cohesion_step_limit"] == pytest.approx(limit), (name, info["cohesion_step_limit"])
        assert info["cohesion_step_ratio"] == pytest.approx(ratio, rel=1e-4), (name, info["cohesion_step_ratio"])
        assert info["cohesion_step_ratio"] <= info["cohesion_step_limit"]


def test_zero_share_groups_do_not_count(exe, tmp_path):
    """A group with Proportion 0 makes no grains, so it neither refuses nor binds. Spheres of d = 1 with
    Cohesion at s = 0.2 (under their limit of 0.5) beside a Clump group of share 0 (at s = 0.2 it would
    be over the Clump limit of 0.05: refused) or a Polyhedron group of share 0 (refused with any
    Cohesion): both run, and RunInfo holds the spheres' 0.2 with 0.5."""
    for name, spec in (("clump", {"Type": "Clump", "Parameters": CLUMP}), ("poly", {"Type": "Polyhedron", "Parameters": POLY})):
        p = small({"Cohesion": c_at(0.2)}, [{"Proportion": 1.0}, {**spec, "Proportion": 0.0}])
        r = run(exe, p, str(tmp_path / name), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
        assert r.exit_code == 0, (name, r.log_text()[-1500:])
        info = json.load(open(r.run_info_path))
        assert info["cohesion_step_ratio"] == pytest.approx(0.2, rel=1e-4)
        assert info["cohesion_step_limit"] == pytest.approx(0.5)


def test_container_bounciness_alone_takes_the_bouncy_limit_and_each_remedy_passes(exe, tmp_path):
    """Container Bounciness 0.3 with every grain group at Bounciness 0 still makes the limit 0.005 (the
    container bounces grains too). Spheres of d = 1 at s = 0.01: refused (exit 2, before the save
    folder exists), the message naming the limit of 0.005 and three remedies: a lower Cohesion, a
    shorter Fixed Delta Time, a wider Cohesion Range. Each, applied alone, runs (exit 0) with ratio
    <= 0.005: the remedies are a factor 1 - 1e-4 inside the limit, so they pass after rounding."""
    kv0 = {"Cohesion": c_at(0.01), "Container Bounciness": 0.3}
    r = run(exe, small(kv0), str(tmp_path / "refused"), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
    assert r.exit_code == 2, r.log_text()[-1500:]
    assert not os.path.exists(r.save_folder)
    msg = r.events("ERROR")[0]["msg"]
    assert "limit of 0.005" in msg, msg
    m = re.search(r"Lower Cohesion to at most ([0-9.eE+-]+), or Fixed Delta Time to at most ([0-9.eE+-]+), "
                  r"or raise Cohesion Range to at least ([0-9.eE+-]+)", msg)
    assert m, msg
    remedies = {"cohesion": {"Cohesion": float(m.group(1))}, "dt": {"Fixed Delta Time": float(m.group(2))},
                "range": {"Cohesion Range": float(m.group(3))}}
    for name, change in remedies.items():
        r = run(exe, small({**kv0, **change}), str(tmp_path / name), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=1)
        assert r.exit_code == 0, (name, r.log_text()[-1500:])
        info = json.load(open(r.run_info_path))
        assert info["cohesion_step_limit"] == pytest.approx(0.005)
        assert info["cohesion_step_ratio"] <= 0.005


def test_clump_variation_draws_are_clamped(exe, tmp_path):
    """Clumps from settings with Variation = 1: each satellite's radius is SizeRatio x exp(0.5 g) and
    its distance Spread x exp(0.5 g) (in core radii), g a Gauss clamped to +-2 (Gauss2), so the radius
    ratio is at least 0.5 / e and the distance at least 1 / e (and the radius is clamped to 1, the
    distance to 0.98 (1 + radius)). 50 shapes x 2 satellites draw 200 Gauss numbers: unclamped, the
    chance that none passes -2 in the 100 that set a radius is 0.977^100 = 1e-1, and in all 200 1e-2,
    so a build without the clamp breaks a bound here (it did: a mutant with Gauss2 returning the bare
    Gauss). Shapes.json lists each clump's spheres, the core first; ratios and distances do not change
    when the program scales and centres the shape."""
    p = small({"Grain Count Goal": 3, "Settle Max Time": 0, "Bed 1 Grain 1 Type": "Clump",
               "Bed 1 Grain 1 Parameters": "Spheres = 3, SizeRatio = 0.5, Spread = 1, Variation = 1, Shapes = 50"})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=5)
    assert r.exit_code == 0, r.log_text()[-1500:]
    doc = json.load(open(os.path.join(r.save_folder, "Shapes.json")))
    clumps = [np.asarray(s["spheres"], float) for s in doc["shapes"] if s["type"] == "Clump"]
    assert len(clumps) == 50
    ratios, dists = [], []
    for sp in clumps:
        core = sp[0]
        for sat in sp[1:]:
            ratio = sat[3] / core[3]
            dist = np.linalg.norm(sat[:3] - core[:3]) / core[3]
            ratios.append(ratio)
            dists.append(dist)
            assert ratio <= 1 + 1e-5 and dist <= 0.98 * (1 + ratio) + 1e-4
    e = math.e
    assert min(ratios) >= 0.5 / e * (1 - 1e-4), min(ratios)
    assert min(dists) >= 1 / e * (1 - 1e-4), min(dists)


@pytest.mark.parametrize("shape,scale", [("cl3", [5, 14, 5]), ("chain", [9, 22, 9])])
def test_clump_pack_settles_at_the_limit(exe, tmp_path, shape, scale):
    """120 Clumps (3-sphere clumps from settings, or the 5-sphere chain from a file) poured with
    Cohesion at a step ratio of 0.049, just under the Clump limit of 0.05, settle within Settle Max
    Time 12 (poured_settled true). The measurement behind the limit (ContactPhysics header) had 5 of 5
    seeds settle at 0.05 and 0.1, and 5 of 5 without cohesion. RunInfo carries ratio 0.049 and limit
    0.05 (out/snap: no limit)."""
    c = c_at(0.049)
    kv_ = {"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 120, "Container Scale": scale,
           "Cohesion": c, "Bed 1 Grain 1 Type": "Clump", "Settle Max Time": 12, "Max Angular Velocity": 100}
    if shape == "chain":
        (tmp_path / "shape.txt").write_text(CHAIN)
        kv_["Bed 1 Grain 1 Parameters"] = "File = shape.txt"
    else:
        kv_["Bed 1 Grain 1 Parameters"] = CLUMP
    r = run(exe, Params.template().update(kv_), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=1500, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    assert info["cohesion_step_ratio"] == pytest.approx(0.049, rel=1e-4)
    assert info["cohesion_step_limit"] == pytest.approx(0.05)
    assert info["poured_settled"] is True


# --------------------------------------------------------------------------- tap

def heights(r):
    """(t, y above the floor in the container frame, phase) of the one grain, from CONTACTGRAIN lines."""
    phase_at, out = [], []
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACT t="):
            f = kv(ln, 1)
            phase_at.append((float(f["t"]), f["phase"]))
        elif ln.startswith("CONTACTGRAIN"):
            f = kv(ln, 1)
            out.append((float(f["t"]), float(f["y"])))
    phases = dict(phase_at)
    return [(t, y, phases.get(t, "")) for t, y in out]


def tap_run(exe, tmp_path, c, gravity):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "shape.txt").write_text(DUMBBELL)
    k = (math.pi / 6 / (8 / 3 * math.pi)) ** (1 / 3)       # member radius (overlap 2e-7 of the volume)
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 1,
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 1.0, "Cohesion": c, "Bed 1 Grain 1 Type": "Clump",
                                  "Bed 1 Grain 1 Parameters": "File = shape.txt", "Tap Count": 1, "Tap Height": 0.5,
                                  "Lid During Agitation": False})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", gravity, "-placeGrains", f"0,{k + 0.001:.7f},0,0,0,0,0,0,0,0,0,0", "-contactDiag", "0.01"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    return heights(r), k


def test_clump_floor_pull_follows_the_tapped_floor(exe, tmp_path):
    """A dumbbell lying on the floor, alone in the box, one tap of height 0.5 in zero gravity (the tap
    still moves as for g = 9.81): without cohesion the lift
    throws the grain off the floor (it leaves by more than the range); with a pull C R = 2 m 9.81, above
    the largest deceleration of the lift (9.81) and of the fall (9.81), it stays within 1e-3 of the
    resting height k at every logged step of the tap. Without the shaped grains' pull to the walls
    (ShapedWallForces doing nothing: a mutant of this source) it leaves the floor as without cohesion."""
    a, k = tap_run(exe, tmp_path / "coh", 4 * M * 9.81, "0,0,0")
    b, _ = tap_run(exe, tmp_path / "none", 0.0, "0,0,0")
    tap = [i for i, (_, _, ph) in enumerate(a) if ph == "tap"]
    assert len(tap) > 50
    ya, yb = np.array([y for _, y, _ in a]), np.array([y for _, y, _ in b])
    assert np.abs(ya[tap] - k).max() < 1e-3
    assert yb[tap].max() > k + 0.02


# --------------------------------------------------------------------------- spheres and start-up

def test_sphere_gets_its_true_mass_in_the_step_it_is_made(exe, tmp_path):
    """Three Spheres (d = 1) put in place as each is made, zero gravity: the second 1.01 from the first
    (gap h = 0.01, half of delta = 0.02), the third far off. In the step the second is made it is
    pulled with J = C R* (1 - h / delta) dt = 1000 x 0.25 x 0.5 x 0.01 = 1.25 towards the first, and
    the first the other way: v = J / m with m = M, its mass from its Start (the prefab's is 200, which
    would give it 11.8 times the speed and break the momentum balance). The CONTACT placed line gives
    mass M for each."""
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 3,
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 0.03, "Cohesion": 1000.0, "Cohesion Range": DELTA})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", "0,3,0,0,0,0;1.01,3,0,0,0,0;-2,1,0,0,0,0",
                        "-contactDiag", "0.01"])
    assert r.exit_code == 0, r.log_text()[-1500:]
    lines = r.log_text().splitlines()
    masses = [float(kv(ln, 3)["mass"]) for ln in lines if ln.startswith("CONTACT placed")]
    assert masses == [pytest.approx(M, rel=1e-5)] * 3
    rows = {}
    for ln in lines:
        if ln.startswith("CONTACTGRAIN"):
            f = kv(ln, 1)
            rows.setdefault(float(f["t"]), {})[f["name"]] = float(f["vx"])
    t = min(t for t, v in rows.items() if len(v) >= 2)
    vx = sorted(rows[t].values())
    j = 1000.0 * 0.25 * 0.5 * DT
    assert vx[0] * M == pytest.approx(-j, rel=2e-3) and vx[-1] * M == pytest.approx(j, rel=2e-3)


def test_one_grain_saved_in_its_first_step(exe, tmp_path):
    """One grain and Settle Max Time 0: the run saves in the step the grain is made, before the
    container has built its walls (they come in the container's Start). The save waits for the walls
    and the run ends with exit 0 and the grain saved (out/snap: exit 4, a null reference in
    RunReport.ContainerJson)."""
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 1,
                                  "Container Scale": [4, 10, 4], "Settle Max Time": 0})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    assert info["saved_grains"] == 1
    assert os.path.getsize(r.results_path) > 0
