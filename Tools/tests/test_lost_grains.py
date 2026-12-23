"""Lost grains: PARTICULA LOST lines and the RunInfo.json counts (docs/FANG_LAB_SPEC.md, sections 3, 5).

A grain is lost when it leaves the container for good. Every grain the program was asked for is
either in Results.dat or has exactly one LOST line, never both, and RunInfo.json counts the lines.

The container keeps every grain in (Containment.cs): no grain leaves through the floor or the wall,
and none over the top. So the routes are tested twice:
- as the program runs: the runs that lost grains in 1.3 lose none, and the bookkeeping still holds;
- with the test option -containmentOff (enabled by -testOptions), which turns that correction off and
  gives the 1.3 behaviour, so the watcher is still tested on grains that really leave:
  - floor: grains of diameter 0.05 dropped onto an empty floor. Over one physics step a falling grain
    moves about 0.1, more than its radius plus the contact distance, so most of them pass the floor.
  - top: grains of diameter 1 poured into a container 1 high and 3 wide. The heap rises over the rim
    and grains roll off it.
  - wall: a wide, low container shaken sideways, its wall jumping through fine grains.
"""
import json
import math
from collections import Counter

import pytest

from particula.params import Params
from particula.runner import run

ROUTES = ("wall", "floor", "top", "unknown")
OFF = ["-testOptions", "-containmentOff"]     # the 1.3 behaviour: grains can leave


def saved_names(result):
    with open(result.results_path) as fh:
        return [ln.split()[0] for ln in fh.read().splitlines()[1:]]


def run_info(result):
    with open(result.run_info_path, encoding="utf-8") as fh:
        return json.load(fh)


def check_bookkeeping(result, single_group=True):
    """The checks every run must pass; returns (LOST lines, RunInfo).

    single_group: the run has one bed with one grain group, so the grains asked for are named
    B1-G1-I1 ... B1-G1-I<requested>. Otherwise only the counts are checked against each other.
    """
    assert not result.timed_out and result.exit_code == 0, result.log_text()[-2000:]
    info = run_info(result)
    lost = result.events("LOST")
    saved = saved_names(result)
    requested = info["requested_grains"]
    lost_names = [ev["name"] for ev in lost]

    assert len(saved) == len(set(saved)) == info["saved_grains"]
    dup = [n for n, k in Counter(lost_names).items() if k > 1]
    assert not dup, f"grains with more than one LOST line: {dup}"
    assert not set(lost_names) & set(saved), "a saved grain has a LOST line"
    assert len(saved) + len(lost_names) == requested, "every grain missing from Results.dat has a LOST line"
    if single_group:
        # One grain group: names are B1-G1-I1 ... B1-G1-I<requested>
        asked = {f"B1-G1-I{i}" for i in range(1, requested + 1)}
        assert set(saved) <= asked
        assert asked - set(saved) == set(lost_names), "every grain missing from Results.dat has a LOST line"

    for ev in lost:
        assert ev["exit"] in ROUTES, ev
        assert ev["phase"], ev
        for k in ("d", "x", "y", "z"):
            assert math.isfinite(float(ev[k])), ev

    assert info["lost_grains"] == len(lost)
    assert info["lost"] == {r: sum(ev["exit"] == r for ev in lost) for r in ROUTES}
    assert info["requested_grains"] - info["saved_grains"] == info["lost_grains"]
    return lost, info


def floor_run(exe, tmp_path, extra=None):
    p = Params.template().update({"Grain Count Goal": 40, "Modify Scale Automatically": False,
                                  "Container Scale": [6, 3, 6]})
    return run(exe, p, str(tmp_path), psd={"Mono": [(0.05, 1.0)]}, timeout=240, seed=21, extra_args=extra)


def test_lost_floor_route_contained(exe, tmp_path):
    """The run that sends grains through the floor in 1.3 keeps them all."""
    lost, info = check_bookkeeping(floor_run(exe, tmp_path))
    assert lost == [] and info["saved_grains"] == 40


def test_lost_floor_route(exe, tmp_path):
    """Containment off: grains pass the floor and the watcher logs where."""
    r = floor_run(exe, tmp_path, OFF)
    lost, info = check_bookkeeping(r)
    floor = [ev for ev in lost if ev["exit"] == "floor"]
    assert len(floor) >= 5, f"expected grains to pass the floor, LOST lines: {lost}"
    c = info["container"]
    R = c["inner_diameter"] / 2
    for ev in floor:
        # Where the centre crossed the floor: on the floor, inside the wall
        assert float(ev["z"]) == pytest.approx(c["floor_z"], abs=1e-3)
        assert math.hypot(float(ev["x"]), float(ev["y"])) <= R + 1e-3
        assert float(ev["d"]) == pytest.approx(0.05)
    assert info["saved_grains"] >= 1


def top_run(exe, tmp_path, extra=None):
    p = Params.template().update({"Grain Count Goal": 100, "Modify Scale Automatically": False,
                                  "Container Scale": [3, 1, 3]})
    return run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=22, extra_args=extra)


def test_lost_top_route_contained(exe, tmp_path):
    """The wall goes on up above the rim: the heap stands above it, nothing is lost, and RunInfo.json
    says the pack is overfilled."""
    r = top_run(exe, tmp_path)
    lost, info = check_bookkeeping(r)
    assert lost == [] and info["saved_grains"] == 100
    assert info["overfilled"] is True


def test_lost_top_route(exe, tmp_path):
    """Containment off: grains roll off the heap over the rim."""
    r = top_run(exe, tmp_path, OFF)
    lost, info = check_bookkeeping(r)
    # Containment off gives the container of the build without the wall fix: for this seed that build
    # (fl/int, 2026-12-17) loses 88 grains, all over the top. About the same count shows that nothing
    # of the fix (correction, wall above the rim, side-wall material) is left switched on: with the
    # fix on, none is lost over the top. The count is chaotic, not exact: the grains' mass alone moves
    # it (88, 89 or 90 as Density is varied, and 89 once Volume became the true sphere volume, 1.4), so
    # a few grains either way are accepted.
    lost_by = info["lost"]
    assert (lost_by["wall"], lost_by["floor"], lost_by["unknown"]) == (0, 0, 0), lost_by
    assert abs(lost_by["top"] - 88) <= 3, lost_by
    top = [ev for ev in lost if ev["exit"] == "top"]
    assert top, f"expected grains to leave over the rim, LOST lines: {lost}"
    c = info["container"]
    R, rim = c["inner_diameter"] / 2, c["floor_z"] + c["height"]
    for ev in top:
        # Where the centre crossed the line of the wall, above the rim
        assert math.hypot(float(ev["x"]), float(ev["y"])) == pytest.approx(R, abs=1e-3)
        assert float(ev["z"]) >= rim - 1e-3
    # Grains resting on top of the wall at the save are lost (route top), not saved
    assert_saved_inside(r, info)


def test_lost_mixed_sizes_bookkeeping(exe, tmp_path):
    """A wide size distribution in an automatically sized container: whatever is lost is accounted for."""
    p = Params.template().update({"Grain Count Goal": 300})
    psd = {"Mono": [(0.06, 0.4), (0.2, 0.3), (0.5, 0.2), (1.0, 0.1)]}
    r = run(exe, p, str(tmp_path), psd=psd, timeout=300, seed=23)
    lost, info = check_bookkeeping(r)
    assert lost == [], "this run lost fine grains through the floor in 1.3; the container now keeps them"
    r = run(exe, p, str(tmp_path / "off"), psd=psd, timeout=300, seed=23, extra_args=OFF)
    lost, info = check_bookkeeping(r)
    assert lost, "containment off: this run loses fine grains through the floor; no LOST line was logged"


# ---------------------------------------------------------------------------------------------
# Helpers for the runs below

def two_beds(extra):
    """The template with a second bed that copies the first; 50:50."""
    p = Params.template().update({"Number of Beds": 2, "Bed 1 Proportion": 0.5})
    p.lines += [ln.replace("Bed 1 ", "Bed 2 ", 1) for ln in p.lines if ln.startswith("Bed 1 ")]
    return p.update(extra)


def saved_rows(result):
    with open(result.results_path) as fh:
        return [ln.split() for ln in fh.read().splitlines()[1:]]


def assert_saved_inside(result, info):
    """No saved grain has its centre below the floor or outside the inner wall (container not moved)."""
    c = info["container"]
    R, floor = c["inner_diameter"] / 2, c["floor_z"]
    bad = [row[0] for row in saved_rows(result)
           if float(row[3]) < floor - 1e-4 or math.hypot(float(row[1]), float(row[2])) > R + 1e-4]
    assert not bad, f"saved grains outside the space grains can occupy: {bad}"


def test_lost_saved_grains_are_inside(exe, tmp_path):
    """Grains that are below the floor at the moment of the save are lost, not saved."""
    p = Params.template().update({"Modify Scale Automatically": False, "Container Scale": [6, 3, 6],
                                  "Grain Count Goal": 800, "Deposition Rate Per Sec": 400})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.05, 1.0)]}, timeout=300, seed=41)
    lost, info = check_bookkeeping(r)
    assert_saved_inside(r, info)


def test_lost_hidden_bed_is_kept(exe, tmp_path):
    """A bed hidden by Disappear After Deposition is saved, not lost (a hidden body reports (0, 0, 0))."""
    p = two_beds({"Grain Count Goal": 400, "Bed 1 Disappear After Deposition": True,
                  "Shake Transversely": True, "Shaking Fraction": 0.01})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 1.0)]}, timeout=300, seed=55)
    lost, info = check_bookkeeping(r, single_group=False)
    bed1_saved = [row for row in saved_rows(r) if row[0].startswith("B1-")]
    bed1_lost = [ev for ev in lost if ev["name"].startswith("B1-")]
    assert len(bed1_saved) + len(bed1_lost) == 200
    # Shaking may throw out a grain or two before the bed is hidden; never the whole bed
    assert len(bed1_lost) <= 5, bed1_lost
    points = Counter((ev["x"], ev["y"], ev["z"]) for ev in lost)
    # (the container now keeps every grain, so usually nothing is lost at all)
    assert max(points.values(), default=0) <= 1, "several grains lost at the same point"


@pytest.mark.parametrize("seed", [24, 30])
def test_lost_rotational_shake_keeps_grains(exe, tmp_path, seed):
    """A strongly tilting container: grains falling above it and grains beside its moving wall stay.

    For these seeds the 1.3 build saves every grain inside the container; a grain counts as lost only
    when it has really left (past the outer surface in the current and in the upright pose, for
    several steps), or is outside the container at the save.
    """
    p = Params.template().update({"Modify Scale Automatically": False, "Container Scale": [4, 8, 4],
                                  "Grain Count Goal": 100, "Shake Rotationally": True,
                                  "Shaking Rotation Fraction": 0.02})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 1.0)]}, timeout=300, seed=seed)
    lost, info = check_bookkeeping(r)
    assert not lost, lost


def test_lost_transverse_shake_keeps_grains(exe, tmp_path):
    """A sideways-shaken container with grains too large to pass a face: nothing is lost."""
    p = Params.template().update({"Modify Scale Automatically": False, "Container Scale": [6, 10, 6],
                                  "Grain Count Goal": 100, "Shake Transversely": True, "Shaking Fraction": 0.01})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=32)
    lost, info = check_bookkeeping(r)
    assert not lost, lost


def wall_run(exe, tmp_path, extra=None):
    p = Params.template().update({"Modify Scale Automatically": False, "Container Scale": [20, 2, 20],
                                  "Grain Count Goal": 300, "Shake Transversely": True, "Shaking Fraction": 0.01})
    return run(exe, p, str(tmp_path), psd={"Mono": [(0.06, 1.0)]}, timeout=300, seed=31, extra_args=extra)


def test_lost_wall_route_contained(exe, tmp_path):
    """The run that pushes grains through the wall in 1.3 keeps them all."""
    lost, info = check_bookkeeping(wall_run(exe, tmp_path))
    assert lost == []


def test_lost_wall_route(exe, tmp_path):
    """Containment off: a wide, low container shaken sideways: the wall moves about 0.2 per step into
    grains of diameter 0.06 resting on the floor, more than their radius plus the contact distance."""
    r = wall_run(exe, tmp_path, OFF)
    lost, info = check_bookkeeping(r)
    wall = [ev for ev in lost if ev["exit"] == "wall"]
    assert wall, f"expected grains to leave through the wall, LOST lines: {lost}"
    c = info["container"]
    for ev in wall:
        # Below the rim (the container moves up and down a little: 0.01 x 2 per frame)
        assert float(ev["z"]) <= c["floor_z"] + c["height"] + 0.5


def test_lost_box_container(exe, tmp_path):
    """Box walls and floor are solid: fine grains that dip into the floor are pushed back and kept.
    Grains leave only over the rim of the full box."""
    psd = {"Mono": [(0.06, 0.30), (0.1, 0.25), (0.15, 0.15), (0.25, 0.10), (0.4, 0.08), (0.6, 0.07), (1.0, 0.05)]}
    p = Params.template().update({"Grain Count Goal": 600, "Container Type": "Box", "Deposition Rate Per Sec": 10})
    r = run(exe, p, str(tmp_path), psd=psd, timeout=400, seed=1)
    lost, info = check_bookkeeping(r)
    assert [ev for ev in lost if ev["exit"] != "top"] == []
    sx, sy, sz = info["container"]["size"]
    floor = info["container"]["floor_z"]
    for ev in lost:
        assert float(ev["z"]) >= floor + sz - 1e-3
    bad = [row[0] for row in saved_rows(r)
           if float(row[3]) < floor - 1e-4 or abs(float(row[1])) > sx / 2 + 1e-4 or abs(float(row[2])) > sy / 2 + 1e-4]
    assert not bad, bad


def test_lost_cemented_bed_is_kept(exe, tmp_path):
    """A bed cemented after deposition moves with the shaken container and stays in the pack."""
    p = two_beds({"Grain Count Goal": 300, "Bed 1 Cement After Deposition": True, "Bed 1 Wait After Deposition": 2,
                  "Shake Transversely": True, "Shaking Fraction": 0.01})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 1.0)]}, timeout=300, seed=33)
    lost, info = check_bookkeeping(r, single_group=False)
    assert [ev for ev in lost if ev["name"].startswith("B1-")] == []
    assert sum(row[0].startswith("B1-") for row in saved_rows(r)) == 150
