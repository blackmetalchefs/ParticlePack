"""Containment and lost-grain fixes from the release review (Containment.cs, LostGrains.cs, Shaker.cs).

Each test fails on the build before the fix:
- Shake Rotationally at fractions the program accepts: grains above the rim were given the velocity
  of the tilting column there, which grows with height, so they were thrown up without end (seed 12,
  fraction 0.05: 231 of 400 saved above z = 4, the highest at z = 938,412, with lost = 0).
- The final pass before a save used a world-vertical line above the rim, so in a tilted container it
  removed grains the containment pass holds inside the container's column (103 of 200) and kept one
  outside it (saved at radius 1.5025, wall 1.5).
- LOST x, y, z were world coordinates; they are now in the container's rest frame, as Results.dat.
- A bed hidden after deposition did not follow the container: hidden while the jitter had moved it,
  it was saved displaced (6.9 past the wall in one run).
- With Settle Max Time = 0 the last grain was saved with Mass 0 and Volume 0.
- RunInfo.json had no "test_options".
"""
import json
import math
import re

import pytest

from particula.params import Params
from particula.runner import run

TOL = 0.002


def params(**kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False})
    return p.update(kv)


def go(exe, tmp_path, p, psd, seed, extra=None, timeout=600):
    r = run(exe, p, str(tmp_path), psd={"Mono": psd}, timeout=timeout, seed=seed, extra_args=extra)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    with open(r.run_info_path, encoding="utf-8") as fh:
        info = json.load(fh)
    with open(r.results_path) as fh:
        rows = [ln.split() for ln in fh.read().splitlines()[1:]]
    return r, info, rows


def grains(rows):
    """name, x, y, z (up), d"""
    return [(c[0], float(c[1]), float(c[2]), float(c[3]), float(c[7])) for c in rows]


def outside(info, g):
    """How far the grain reaches past the inner wall or below the floor (<= 0 when inside)."""
    name, x, y, z, d = g
    c = info["container"]
    below = c["floor_z"] - (z - d / 2)
    if c["type"] == "Cylinder":
        side = math.hypot(x, y) + d / 2 - c["inner_diameter"] / 2
    else:
        side = max(abs(x) + d / 2 - c["size"][0] / 2, abs(y) + d / 2 - c["size"][1] / 2)
    return max(below, side)


def vmax(r):
    """Highest grain speed in the WALLDIAG lines (-wallDiag)."""
    v = [float(m.group(1)) for m in re.finditer(r"vmax=([0-9.eE+-]+)", r.log_text())]
    assert v, "no WALLDIAG line"
    return max(v)


# ---------------------------------------------------------------------------------------------
# MAJOR 1: rotational shake must not throw grains up

@pytest.mark.parametrize("fraction,off_peak", [(0.05, 90), (0.1, 201)])
def test_release_contain_rotational_shake_not_thrown(exe, tmp_path, fraction, off_peak):
    """Cylinder [3 3 3], 400 grains of d = 0.3, seed 12, Shake Rotationally. Before the fix: fraction
    0.05 saved 231 grains above z = 4 (highest 938,412) and grains reached 3.4e4 units/s; 0.1 reached
    7.7e11 and 2.5e10. With containment off the same runs peak at 90 and 201 units/s (off_peak; they
    lose most of their grains). Now: nothing lost, the pack settles inside the container, no grain is
    saved above the rim, and the fastest grain is within 2.5 x the containment-off peak (this build:
    94 and 199)."""
    p = params(**{"Container Scale": [3, 3, 3], "Grain Count Goal": 400, "Shake Rotationally": True,
                  "Shaking Rotation Fraction": fraction})
    r, info, rows = go(exe, tmp_path, p, [(0.3, 1.0)], seed=12, extra=["-testOptions", "-wallDiag", "0.05"])
    g = grains(rows)
    assert info["lost_grains"] == 0, r.events("LOST")[:5]
    assert len(g) == 400
    assert info["settled"] is True
    rim = info["container"]["floor_z"] + info["container"]["height"]
    assert max(z for _, _, _, z, _ in g) < rim, "a grain saved above the rim of a container the pack half fills"
    worst = max(outside(info, x) for x in g)
    assert worst <= TOL, worst
    assert vmax(r) < 2.5 * off_peak, vmax(r)


# ---------------------------------------------------------------------------------------------
# MINOR 2: the final pass uses the container's column; LOST points in the rest frame

@pytest.mark.parametrize("container", ["Cylinder", "Box"])
def test_release_contain_final_pass_tilted(exe, tmp_path, container):
    """Settle Max Time = 0 saves while Shake Rotationally still has the container tilted. Before the fix
    the Cylinder run lost 103 of 200 grains at the save (they were inside the tilted column) and kept
    one at radius 1.5025 (wall 1.5); the Box run lost 126. Now nothing is lost and every saved grain is
    inside the container RunInfo.json describes."""
    p = params(**{"Container Scale": [3, 8, 3], "Container Type": container, "Grain Count Goal": 200,
                  "Settle Max Time": 0, "Shake Rotationally": True, "Shaking Rotation Fraction": 0.02})
    r, info, rows = go(exe, tmp_path, p, [(0.3, 1.0)], seed=10)
    g = grains(rows)
    assert info["lost_grains"] == 0, r.events("LOST")[:5]
    assert len(g) == 200
    bad = [x for x in g if outside(info, x) > TOL]
    assert not bad, bad[:5]


def test_release_contain_lost_point_in_rest_frame(exe, tmp_path):
    """Containment off, a wide low container shaken sideways (it jumps up to 0.2 from rest each frame):
    grains leave through the wall. The LOST point is where the centre crossed the inner wall, written
    in the container's rest frame, so it lies on the wall's circle. Before the fix it was the world
    point, off the circle by the container's displacement at that moment."""
    p = Params.template().update({"Modify Scale Automatically": False, "Container Scale": [20, 2, 20],
                                  "Grain Count Goal": 300, "Shake Transversely": True, "Shaking Fraction": 0.01})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.06, 1.0)]}, timeout=300, seed=31,
            extra_args=["-testOptions", "-containmentOff"])
    assert r.exit_code == 0, r.log_text()[-2000:]
    with open(r.run_info_path, encoding="utf-8") as fh:
        info = json.load(fh)
    R = info["container"]["inner_diameter"] / 2
    wall = [ev for ev in r.events("LOST") if ev["exit"] == "wall"]
    assert wall, "expected grains through the wall with containment off"
    off = [(ev["name"], math.hypot(float(ev["x"]), float(ev["y"])) - R) for ev in wall]
    assert all(abs(d) < 1e-3 for _, d in off), off[:5]
    assert info["test_options"] == ["-containmentOff"]


# ---------------------------------------------------------------------------------------------
# MINOR 3: hidden beds keep their place in the container

def two_beds(values):
    p = Params.template().update({"Number of Beds": 2, "Bed 1 Proportion": 0.5, "Save Rock File": False,
                                  "Modify Scale Automatically": False})
    p.lines += [ln.replace("Bed 1 ", "Bed 2 ", 1) for ln in p.lines if ln.startswith("Bed 1 ")]
    return p.update(values)


def test_release_contain_hidden_bed_follows_container(exe, tmp_path):
    """Bed 1 is hidden after deposition while the 1.3 jitter has the container moved and tilted; it is
    saved where it was in the container: inside the wall and resting on the floor. Before the fix it
    was saved where it was in the world: one grain 6.9 past the wall, the lowest 0.029 into the floor.
    (Hidden grains have no collisions, so bed 2 falls into the space bed 1 left: grains of the two
    beds overlap by design, and that is not checked.)"""
    p = two_beds({"Grain Count Goal": 400, "Container Scale": [3, 8, 3], "Bed 1 Disappear After Deposition": True,
                  "Shake Rotationally": True, "Shaking Rotation Fraction": 0.02,
                  "Shake Transversely": True, "Shaking Fraction": 0.01})
    r, info, rows = go(exe, tmp_path, p, [(0.3, 1.0)], seed=55)
    g = grains(rows)
    assert info["lost_grains"] == 0
    b1 = [x for x in g if x[0].startswith("B1-")]
    assert len(b1) == 200
    worst = max(outside(info, x) for x in g)
    assert worst <= TOL, worst
    floor = info["container"]["floor_z"]
    assert min(z - d / 2 for _, _, _, z, d in b1) == pytest.approx(floor, abs=TOL)


# ---------------------------------------------------------------------------------------------
# MINOR 4 and 5: mass of the last grain; test options in RunInfo.json

def test_release_contain_last_grain_has_mass(exe, tmp_path):
    """Settle Max Time = 0 saves in the step that makes the last grain; it has its mass and volume.
    A normal run lists no test options."""
    p = params(**{"Container Scale": [3, 8, 3], "Grain Count Goal": 50, "Settle Max Time": 0})
    r, info, rows = go(exe, tmp_path, p, [(0.3, 1.0)], seed=3)
    zero = [c[0] for c in rows if float(c[10]) <= 0 or float(c[12]) <= 0]
    assert not zero, zero
    # One size: every grain, the last one too, has the volume of the sphere mesh (2 % under the
    # sphere's: the mesh is a polyhedron inside it) and mass = density x volume
    assert len({(c[10], c[12]) for c in rows}) == 1, sorted({(c[10], c[12]) for c in rows})
    assert float(rows[0][12]) == pytest.approx(math.pi / 6 * 0.3 ** 3, rel=0.03)
    assert float(rows[0][10]) == pytest.approx(float(rows[0][11]) * float(rows[0][12]), rel=1e-5)
    assert info["test_options"] == []


def test_release_contain_test_options_listed(exe, tmp_path):
    """Each test option in force is listed with its value."""
    p = params(**{"Container Scale": [3, 8, 3], "Grain Count Goal": 10})
    r, info, rows = go(exe, tmp_path, p, [(0.3, 1.0)], seed=3,
                       extra=["-testOptions", "-wallDiag", "1", "-launchGrain", "0,-1,0,0.5"])
    assert info["test_options"] == ["-wallDiag 1", "-launchGrain 0,-1,0,0.5"]
