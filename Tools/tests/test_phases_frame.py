"""Saved positions are in the container's rest frame, and two grain keys 1.3 read swapped.

1. The 1.3 keys Shake Transversely / Shake Rotationally move and tilt the container from the first
   grain on. 1.3 wrote Results.dat in world coordinates while the container was still tilted (up to
   180 x Shaking Rotation Fraction degrees about each axis) and, with Shake Transversely, after it
   had wandered off (1.3 added each random jump to the last position), so grains touching the wall
   appeared outside it. Now the shaking stops at the end of deposition, the container goes back to
   rest, and every save is written in the container's rest frame. A grain touching the wall is then
   at most the contact offset (Contact Offset = 0.01 in the template) past the inner wall radius;
   the 1.3 build had grains 0.09 past it with Shaking Rotation Fraction 0.005 (seed 51) and 0.9 with
   Shake Transversely.
2. 1.3 read "Exact Vertical Creation" into Disappear At Bottom and the other way round.
"""
import json

import numpy as np
import pytest

from particula.params import Params
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}
TIMEOUT = 300
CONTACT_OFFSET = 0.01


def small(n=250, **values):
    return Params.template().update({"Grain Count Goal": n, "Estimated Porosity": 0.55, **values})


def finished(result):
    assert not result.timed_out and result.exit_code == 0, result.log_text()[-3000:]
    return json.load(open(result.run_info_path, encoding="utf-8"))


def grains(result):
    """x, y, z, d, identifier of every saved grain."""
    with open(result.results_path) as fh:
        rows = [line.split() for line in fh.read().splitlines()[1:]]
    xyzd = np.array([[float(r[1]), float(r[2]), float(r[3]), float(r[7])] for r in rows])
    ident = np.array([int(r[0].split("-I")[1]) for r in rows])
    return xyzd[:, 0], xyzd[:, 1], xyzd[:, 2], xyzd[:, 3], ident


@pytest.mark.parametrize("values", [
    {"Shake Rotationally": True, "Shaking Rotation Fraction": 0.005},
    {"Shake Transversely": True, "Shaking Fraction": 0.01},
])
def test_shaken_pack_is_saved_inside_the_container(exe, tmp_path, values):
    r = run(exe, small(**values), str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=51)
    info = finished(r)
    c = info["container"]
    radius, floor, top = c["inner_diameter"] / 2, c["floor_z"], c["floor_z"] + c["height"]
    assert floor == pytest.approx(0.0, abs=1e-4)          # the container's rest floor
    x, y, z, d, _ = grains(r)
    # grains between floor and rim (grains that fell out of the container are elsewhere)
    held = (z - d / 2 >= floor - 0.05) & (z + d / 2 <= top) & (np.hypot(x, y) < radius + 1)
    assert held.sum() > 150
    past_wall = np.hypot(x, y)[held] + d[held] / 2 - radius
    assert past_wall.max() <= CONTACT_OFFSET, np.sort(past_wall)[-5:]
    assert (z - d / 2)[held].min() >= floor - CONTACT_OFFSET
    assert info["settled"] is True                         # the shaking stopped, so the pack settled


def test_exact_vertical_creation_and_disappear_at_bottom_are_read_as_named(exe, tmp_path):
    # Exact Vertical Creation = True: a grain is made exactly 2 units above the rim (when that spot
    # is free: 2 grains per second leaves the previous one 1.2 units lower). Saved at once
    # (Settle Max Time = 0), the last grain made has not moved yet.
    exact = run(exe, small(80, **{"Bed 1 Grain 1 Exact Vertical Creation": True, "Deposition Rate Per Sec": 2,
                                  "Bed 1 Grain 1 Disappear At Bottom": False, "Settle Max Time": 0}),
                str(tmp_path / "exact"), psd=MONO, timeout=TIMEOUT, seed=52)
    info = finished(exact)
    assert info["parameters"]["Bed 1 Grain 1 Exact Vertical Creation"] == "True"
    assert info["parameters"]["Bed 1 Grain 1 Disappear At Bottom"] == "False"
    c = info["container"]
    x, y, z, d, ident = grains(exact)
    assert z[np.argmax(ident)] == pytest.approx(c["floor_z"] + c["height"] + 2.0, abs=1e-3)
    # nothing disappeared: inside the container most grains rest on other grains, off the floor
    off_floor = (z - d / 2 > c["floor_z"] + 1) & (z + d / 2 <= c["floor_z"] + c["height"])
    assert off_floor.sum() > 40

    # Disappear At Bottom = True: a grain that touches the container floor is switched off where it
    # is, so the grains after it fall through it to the floor too: nearly every grain disappears.
    # A hidden grain has left the pack and is not saved (spec 5): RunInfo.json counts it in
    # disappeared_grains, and Results.dat holds the saved_grains others.
    gone = run(exe, small(**{"Bed 1 Grain 1 Exact Vertical Creation": False,
                             "Bed 1 Grain 1 Disappear At Bottom": True}),
               str(tmp_path / "gone"), psd=MONO, timeout=TIMEOUT, seed=52)
    info = finished(gone)
    assert info["parameters"]["Bed 1 Grain 1 Disappear At Bottom"] == "True"
    assert info["disappeared_grains"] > 150
    with open(gone.results_path) as fh:
        assert len(fh.read().splitlines()) - 1 == info["saved_grains"]


# -- a save made while the container is moved ----------------------------------------------------
# With Settle Max Time = 0 the pack is saved in the step deposition ends, while the 1.3 shaking
# still has the container off its rest position (the log line "Container at the save" says by how
# much). The grains are converted to the container's rest frame using the container's pose at that
# moment. What is checked is the floor: gravity keeps the bottom grains on the floor as it jumps,
# so in the rest frame they lie at floor_z, and without the conversion they lie where the floor is
# (0.30 to 0.36 higher for this seed, against -0.07 to -0.03 with it).
# Sideways the grains do not follow each jump (one every 0.05 s, up to Shaking Fraction x size),
# so a grain can overlap a wall that has just jumped by up to one jump in either frame; the wall
# check below allows that much and no more.

def save_pose(result):
    line = [ln for ln in result.log_text().splitlines() if ln.startswith("Container at the save")]
    assert len(line) == 1, result.log_text()[-2000:]
    words = line[0].replace("(", " ").replace(")", " ").replace(",", " ").split()
    moved = np.array([float(w) for w in words[5:8]])     # Unity axes: y is up
    turned = float(words[words.index("turned") + 1])
    return moved, turned


def test_save_while_moved_is_in_the_rest_frame(exe, tmp_path):
    fraction = 0.05
    r = run(exe, small(**{"Shake Transversely": True, "Shaking Fraction": fraction, "Settle Max Time": 0}),
            str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=71)
    info = finished(r)
    moved, _ = save_pose(r)
    assert moved[1] > 0.3                         # the floor was well above its rest height
    c = info["container"]
    radius, floor, top = c["inner_diameter"] / 2, c["floor_z"], c["floor_z"] + c["height"]
    assert floor == pytest.approx(0.0, abs=1e-4)
    x, y, z, d, _ = grains(r)
    held = (np.hypot(x, y) < radius + 1) & (z - d / 2 > floor - 1) & (z + d / 2 <= top)
    bottoms = np.sort((z - d / 2)[held])
    assert abs(np.median(bottoms[:5]) - floor) < 0.15, (bottoms[:8], moved)
    # one jump: up to fraction x size on each axis, so fraction x diameter x sqrt 2 sideways
    jump = fraction * 2 * radius * np.sqrt(2)
    assert (np.hypot(x, y) + d / 2 - radius)[held].max() <= jump
    assert bottoms[0] >= floor - fraction * c["height"]


def test_cemented_bed_comes_back_with_the_container(exe, tmp_path):
    """Bed 1 is cemented (frozen) while Shake Rotationally tilts the container; when the shaking
    stops the container goes back upright and the cemented bed must come back with it. Before, it
    stayed turned by the last tilt (4.3 degrees for this input)."""
    p = small(**{"Shake Rotationally": True, "Shaking Rotation Fraction": 0.02, "Number of Beds": 2,
                 "Bed 1 Proportion": 0.5, "Bed 1 Cement After Deposition": True, "Bed 1 Wait After Deposition": 0})
    text = p.text()
    bed1 = text[text.index("- Bed 1"):text.index("- Deposition Parameters")]
    bed2 = bed1.replace("Bed 1", "Bed 2").replace("Bed 2 Cement After Deposition = True", "Bed 2 Cement After Deposition = False")
    p = Params(text.replace("- Deposition Parameters", bed2 + "- Deposition Parameters").splitlines())
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=21)
    info = finished(r)
    report = [ln for ln in r.log_text().splitlines() if ln.startswith("Cemented bed 1:")]
    assert len(report) == 1, r.log_text()[-2000:]
    words = report[0].split()
    assert float(words[3]) < 0.01 and float(words[6]) < 1e-3, report[0]   # degrees, units off its place
    # The grains that were not cemented lie inside the upright container (the cemented ones were
    # frozen wherever they were, some of them still falling outside the container)
    c = info["container"]
    names = np.array([ln.split()[0] for ln in open(r.results_path).read().splitlines()[1:]])
    x, y, z, d, _ = grains(r)
    loose = np.char.startswith(names, "B2") & (z + d / 2 <= c["floor_z"] + c["height"]) & (np.hypot(x, y) < c["inner_diameter"] / 2 + 1)
    assert loose.sum() > 10
    assert (np.hypot(x, y) + d / 2 - c["inner_diameter"] / 2)[loose].max() <= CONTACT_OFFSET
