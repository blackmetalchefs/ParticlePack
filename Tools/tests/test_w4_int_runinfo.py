"""Cohesion step ratio of every grain type, poured_settled, the scope of rolling resistance, and same-seed
runs with every contact feature on (docs/FANG_LAB_SPEC.md 3, 9.1; ContactPhysics.Ratios,
TrueVolumeAt, BuildWorld.CheckContactParameters, RunReport).

Step ratio s = (C R* / m) dt^2 / delta for an equal pair of the smallest grain of each group, R* = R / 2,
with m = density x V the Rigidbody's mass and R the radius of the sphere of equal volume. A Clump is
scaled to the volume of the sphere of its PSD diameter d (its Scale is uniform): V = pi/6 d^3,
m = M1 d^3 (M1 = 4500 pi / 6 at the template density 4500), R = d / 2 (as for a sphere). The template's
dt = 0.01 and delta = 0.02. A build that leaves Clumps out of the ratio (out/snap: no prefab to read)
writes null or the other group's value, so these tests fail there.
"""
import json
import math
import os
import re

import numpy as np
import pytest

from particula.params import Params
from particula.runner import run

M1 = 4500 * math.pi / 6
DT, DELTA = 0.01, 0.02
CLUMP = "Spheres = 3, SizeRatio = 0.6, Spread = 1"


def ratio(c, m, radius, dt=DT, delta=DELTA):
    return c * (radius / 2) / m * dt * dt / delta


def groups(p, specs):
    """Bed 1 with one grain group per spec (a dict of 'Bed 1 Grain k' keys without the prefix), equal
    proportions; every other key copied from Grain 1."""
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


def info_of(r):
    assert r.exit_code == 0, r.log_text()[-1500:]
    return json.load(open(r.run_info_path))


def test_step_ratio_of_shaped_grains(exe, tmp_path):
    """Clump, PSD d = 0.5 and 1: the smallest, d = 0.5, sets s, with m = M1 / 8 and R = 0.25 (a Clump's
    Scale is uniform). C = 1e4: s = 0.021, under the Clump limit of 0.05. (A Polyhedron with Cohesion
    is refused: test_w4_int_clumps.)"""
    c = 1e4
    p = small({"Cohesion": c, "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": CLUMP})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 0.5), (1.0, 0.5)]}, timeout=300, seed=1)
    assert info_of(r)["cohesion_step_ratio"] == pytest.approx(ratio(c, M1 / 8, 0.25), rel=1e-4)


def test_step_ratio_takes_the_worst_group(exe, tmp_path):
    """Sphere group of d = 1 (s = ratio(M1, 0.5)) and Clump group of d = 0.5 (s = ratio(M1/8, 0.25),
    4 times larger): the Clump group sets s and is the one the start-up line names. C = 1e4: s = 0.021."""
    c = 1e4
    p = small({"Cohesion": c}, [{"PDF": "Big"}, {"Type": "Clump", "Parameters": CLUMP, "PDF": "Fine"}])
    r = run(exe, p, str(tmp_path), psd={"Big": [(1.0, 1.0)], "Fine": [(0.5, 1.0)]}, timeout=300, seed=1)
    assert info_of(r)["cohesion_step_ratio"] == pytest.approx(ratio(c, M1 / 8, 0.25), rel=1e-4)
    line = [ln for ln in r.log_text().splitlines() if ln.startswith(f"Cohesion = {c:g}: cohesion step ratio")]
    assert len(line) == 1 and "Bed 1 Grain 2" in line[0], line


def test_step_ratio_refused_for_clumps(exe, tmp_path):
    """Clump d = 0.5 at twice the Clump limit 0.05: C = 2 x 0.05 / ratio(1, M1/8, 0.25). Exit 2 before
    the save folder exists, the message names the group and the Clump limit, and its highest Cohesion
    (C / 2) runs. The limit of the other types (0.5) would let this run."""
    c = 2 * 0.05 / ratio(1.0, M1 / 8, 0.25)
    kv = {"Cohesion": c, "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": CLUMP}
    r = run(exe, small(kv), str(tmp_path / "refused"), psd={"Mono": [(0.5, 0.5), (1.0, 0.5)]}, timeout=300, seed=1)
    assert r.exit_code == 2, r.log_text()[-1500:]
    msg = r.events("ERROR")[0]["msg"]
    assert not os.path.exists(r.save_folder)
    assert "step ratio" in msg and "Bed 1 Grain 1" in msg and "limit of 0.05 for Clump grains" in msg, msg
    c_max = float(re.search(r"Lower Cohesion to at most ([0-9.eE+-]+)", msg).group(1).rstrip(","))
    assert c_max == pytest.approx(c / 2, rel=1e-3)
    ok = run(exe, small({**kv, "Cohesion": c_max}), str(tmp_path / "ok"), psd={"Mono": [(0.5, 0.5), (1.0, 0.5)]}, timeout=300, seed=1)
    assert info_of(ok)["cohesion_step_ratio"] <= 0.05


def test_poured_settled(exe, tmp_path):
    """poured_settled is the first settle's verdict. 30 grains in a column 30 tall need about
    sqrt(2 x 30 / 9.81) = 2.5 s to fall, so a first settle of Settle Max Time 1.5 s ends unsettled
    (poured_settled false, SAVED state=poured ... settled=false); a short pour with the default settle
    settles (true). 'settled' keeps its meaning: the verdict of the last settle."""
    base = {"Modify Scale Automatically": False, "Save Rock File": False, "Save Poured State": True,
            "Tap Count": 2, "Tap Rate": 0.2}
    p = Params.template().update({**base, "Grain Count Goal": 30, "Container Scale": [4, 30, 4],
                                  "Settle Max Time": 1.5, "Settle Hold Time": 0.5})
    r = run(exe, p, str(tmp_path / "short"), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=1)
    info = info_of(r)
    assert info["poured_settled"] is False, info
    assert isinstance(info["settled"], bool)
    poured = [e for e in r.events("SAVED") if e.get("state") == "poured"]
    assert len(poured) == 1 and poured[0]["settled"] == "false", r.events("SAVED")
    p = Params.template().update({**base, "Grain Count Goal": 20, "Container Scale": [4, 10, 4]})
    r = run(exe, p, str(tmp_path / "long"), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=1)
    info = info_of(r)
    assert info["poured_settled"] is True and info["settled"] is True, info
    poured = [e for e in r.events("SAVED") if e.get("state") == "poured"]
    assert poured[0]["settled"] == "true"
    assert "settled" not in [e for e in r.events("SAVED") if e.get("state") != "poured"][0]


def test_rolling_resistance_leaves_a_clump_alone(exe, tmp_path):
    """A Sphere and a one-sphere Clump (File '0,0,0,1': a sphere of d = 1, as a Clump), touching, in zero
    gravity, held by Cohesion, spinning at +2 and -2 rad/s about z (rolling on each other, no slip).
    Rolling resistance acts between Sphere grains only, so this pair keeps its spins: over 1 s each
    changes by less than 1 % (the engine's own angular damping is 0). Treating the Clump as a sphere
    (out/snap) slows both at mu R* N / I = 0.1 x 0.25 x 0.25 C / (0.1 M1) = 4.1 rad/s^2: stopped by
    0.5 s. The start-up line names the Clump group."""
    mu, c = 0.1, 61480.0
    (tmp_path / "one.txt").write_text("0,0,0,1\n")
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 2,
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 2.0, "Settle Hold Time": 5, "Rolling Resistance": mu, "Cohesion": c})
    groups(p, [{}, {"Type": "Clump", "Parameters": "File = one.txt"}])
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", "-0.5,3,0,0,0,0,0,0,2;0.5,3,0,0,0,0,0,0,-2",
                        "-contactDiag", "0.02"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    text = r.log_text().splitlines()
    named = [ln for ln in text if ln.startswith("Rolling Resistance = 0.1 acts on Sphere grains of uniform scale only")]
    assert len(named) == 1 and "Bed 1 Grain 2" in named[0] and "Type Clump" in named[0], named
    rows = {}
    for ln in text:
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            rows.setdefault(float(f["t"]), []).append((float(f["x"]), float(f["wz"])))
    both = sorted((t, sorted(v)) for t, v in rows.items() if len(v) == 2)
    t0 = both[0][0]
    span = [v for t, v in both if t0 + 0.05 <= t <= t0 + 1.0]
    assert len(span) > 20
    left = np.array([v[0][1] for v in span])
    right = np.array([v[1][1] for v in span])
    assert np.all(np.abs(left - 2) < 0.02) and np.all(np.abs(right + 2) < 0.02), (left[-3:], right[-3:])


def test_rolling_resistance_changes_nothing_in_a_clump_pack(exe, tmp_path):
    """A pack of Clumps only, poured and tapped with Rolling Resistance 0.2 and 0, seed 2: the same
    Results.dat to the byte (no grain gets the resistance, and attaching the contact script changes
    nothing else). A build that gives clumps rolling resistance (out/snap) packs them differently."""
    out = []
    for mu in (0, 0.2):
        p = Params.template().update({"Grain Count Goal": 120, "Modify Scale Automatically": False, "Container Scale": [5, 12, 5],
                                      "Save Rock File": False, "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": CLUMP,
                                      "Tap Count": 3, "Rolling Resistance": mu})
        r = run(exe, p, str(tmp_path / f"mu{mu}"), psd={"Mono": [(1.0, 1.0)]}, timeout=900, seed=2)
        assert r.exit_code == 0, r.log_text()[-1500:]
        out.append(open(r.results_path, "rb").read())
    assert out[0] == out[1]


def test_same_seed_same_pack_with_every_feature_on(exe, tmp_path):
    """Sphere and Clump groups with Cohesion, Rolling Resistance and Max Angular Velocity 20, poured and
    tapped, twice with seed 5: the same Results.dat, Results_poured.dat and fractions. The step ratio is
    the Clump group's (d = 0.5: ratio(C, M1/8, 0.25) = 0.042, under its limit 0.05), which only a build
    that measures shaped grains writes. The start-up line names the Clump group: it gets no rolling
    resistance. (A Polyhedron group cannot have Cohesion.)"""
    c = 2e4
    kv = {"Grain Count Goal": 120, "Container Scale": [5, 12, 5], "Cohesion": c, "Rolling Resistance": 0.2,
          "Max Angular Velocity": 20, "Settle Max Time": 6, "Save Poured State": True, "Tap Count": 3}
    p = small(kv, [{"PDF": "Big"}, {"Type": "Clump", "Parameters": CLUMP, "PDF": "Fine"}])
    psd = {"Big": [(0.8, 0.5), (1.0, 0.5)], "Fine": [(0.5, 0.5), (0.7, 0.5)]}
    out = []
    for k in range(2):
        r = run(exe, p, str(tmp_path / f"run{k}"), psd=psd, timeout=900, seed=5)
        info = info_of(r)
        named = [ln for ln in r.log_text().splitlines() if ln.startswith("Rolling Resistance = 0.2 acts on Sphere grains of uniform scale only")]
        assert len(named) == 1 and "Bed 1 Grain 2" in named[0] and "Type Clump" in named[0], named
        files = [open(os.path.join(r.save_folder, n), "rb").read() for n in ("Results.dat", "Results_poured.dat")]
        out.append((files, info["poured_fraction"], info["final_fraction"], info["cohesion_step_ratio"]))
    assert out[0] == out[1]
    assert out[0][3] == pytest.approx(ratio(c, M1 / 8, 0.25), rel=1e-4)
