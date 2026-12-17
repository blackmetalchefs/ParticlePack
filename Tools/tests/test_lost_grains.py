"""Lost grains: PARTICULA LOST lines and the RunInfo.json counts (docs/FANG_LAB_SPEC.md, sections 3, 5).

A grain is lost when it leaves the container for good. Every grain the program was asked for is
either in Results.dat or has exactly one LOST line, never both, and RunInfo.json counts the lines.

Two runs are built to lose grains through a known route:
- floor: grains of diameter 0.05 dropped onto an empty floor. Over one physics step a falling grain
  moves about 0.1, more than its radius plus the contact distance, so most of them pass the floor.
- top: grains of diameter 1 poured into a container 1 high and 3 wide. The heap rises over the rim
  and grains roll off it.
"""
import json
import math
from collections import Counter

import pytest

from particula.params import Params
from particula.runner import run

ROUTES = ("wall", "floor", "top", "unknown")


def saved_names(result):
    with open(result.results_path) as fh:
        return [ln.split()[0] for ln in fh.read().splitlines()[1:]]


def run_info(result):
    with open(result.run_info_path, encoding="utf-8") as fh:
        return json.load(fh)


def check_bookkeeping(result):
    """The checks every run must pass; returns (LOST lines, RunInfo)."""
    assert not result.timed_out and result.exit_code == 0, result.log_text()[-2000:]
    info = run_info(result)
    lost = result.events("LOST")
    saved = saved_names(result)
    requested = info["requested_grains"]
    # One grain group: names are B1-G1-I1 ... B1-G1-I<requested>
    asked = {f"B1-G1-I{i}" for i in range(1, requested + 1)}
    lost_names = [ev["name"] for ev in lost]

    assert len(saved) == len(set(saved)) == info["saved_grains"]
    assert set(saved) <= asked
    dup = [n for n, k in Counter(lost_names).items() if k > 1]
    assert not dup, f"grains with more than one LOST line: {dup}"
    assert not set(lost_names) & set(saved), "a saved grain has a LOST line"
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


def test_lost_floor_route(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 40, "Modify Scale Automatically": False,
                                  "Container Scale": [6, 3, 6]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.05, 1.0)]}, timeout=240, seed=21)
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


def test_lost_top_route(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 100, "Modify Scale Automatically": False,
                                  "Container Scale": [3, 1, 3]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=22)
    lost, info = check_bookkeeping(r)
    top = [ev for ev in lost if ev["exit"] == "top"]
    assert top, f"expected grains to leave over the rim, LOST lines: {lost}"
    c = info["container"]
    R, rim = c["inner_diameter"] / 2, c["floor_z"] + c["height"]
    for ev in top:
        # Where the centre crossed the line of the wall, above the rim
        assert math.hypot(float(ev["x"]), float(ev["y"])) == pytest.approx(R, abs=1e-3)
        assert float(ev["z"]) >= rim - 1e-3


def test_lost_mixed_sizes_bookkeeping(exe, tmp_path):
    """A wide size distribution in an automatically sized container: whatever is lost is accounted for."""
    p = Params.template().update({"Grain Count Goal": 300})
    psd = {"Mono": [(0.06, 0.4), (0.2, 0.3), (0.5, 0.2), (1.0, 0.1)]}
    r = run(exe, p, str(tmp_path), psd=psd, timeout=300, seed=23)
    lost, info = check_bookkeeping(r)
    assert lost, "this run loses fine grains through the floor; no LOST line was logged"
