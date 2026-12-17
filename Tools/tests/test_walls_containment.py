"""Grains stay inside the container (Containment.cs; validation/lost-grains.md).

In 1.3 a grain that crosses the floor or the side wall within one physics step is not stopped, and a
shaken floor passes through buried fine grains. These runs lose grains that way in 1.3; with the
analytic containment none may leave through the floor or the wall, and nothing leaves over the top
(the wall is extended upward without end; a pack higher than the rim is kept and reported as
"overfilled").

Every run here adds a second bed of one grain, so that the first bed's Wait After Deposition lets the
pack come to rest before it is saved (the run saves when the last grain is spawned).
"""
import json
import math

import pytest

from particula.params import Params
from particula.runner import run

TOL = 0.002          # resting grains touch the inner surfaces to within this


def settle(p, wait=10):
    """Two beds: all grains but one, then one grain; the first bed's wait settles the pack."""
    n = int(p.get("Grain Count Goal"))
    bed2 = [ln.replace("Bed 1", "Bed 2") for ln in p.lines if ln.startswith(("Bed 1", "-- Bed 1"))]
    at = max(i for i, ln in enumerate(p.lines) if ln.startswith("Bed 1")) + 1
    p.lines[at:at] = ["- Bed 2"] + bed2
    return p.update({"Number of Beds": 2, "Bed 1 Proportion": (n - 1) / n, "Bed 2 Proportion": 1 / n,
                     "Bed 1 Wait After Deposition": wait, "Bed 2 Wait After Deposition": 0})


def params(**kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False})
    return settle(p.update({k: v for k, v in kv.items()}))


def go(exe, tmp_path, p, psd, seed, extra=None):
    r = run(exe, p, str(tmp_path), psd={"Mono": psd}, timeout=300, seed=seed, extra_args=extra)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    with open(r.run_info_path, encoding="utf-8") as fh:
        info = json.load(fh)
    with open(r.results_path) as fh:
        rows = [ln.split() for ln in fh.read().splitlines()[1:]]
    grains = [(float(c[1]), float(c[2]), float(c[3]), float(c[7])) for c in rows]   # x, y, z (up), d
    return r, info, grains


def lost_routes(r, info):
    lost = r.events("LOST")
    assert info["lost_grains"] == len(lost)
    return {route: sum(ev["exit"] == route for ev in lost) for route in ("wall", "floor", "top", "unknown")}


def inside_container(info, grains):
    """Every saved grain lies inside the inner surfaces (wall extended above the rim), within TOL."""
    c = info["container"]
    floor = c["floor_z"]
    for x, y, z, d in grains:
        assert z - d / 2 >= floor - TOL, (x, y, z, d)
        if c["type"] == "Cylinder":
            assert math.hypot(x, y) + d / 2 <= c["inner_diameter"] / 2 + TOL, (x, y, z, d)
        else:
            assert abs(x) + d / 2 <= c["size"][0] / 2 + TOL and abs(y) + d / 2 <= c["size"][1] / 2 + TOL, (x, y, z, d)


FINE = [(0.03, 0.4), (0.06, 0.3), (0.12, 0.2), (0.5, 0.1)]


@pytest.mark.parametrize("container", ["Cylinder", "Box"])
def test_walls_fine_pack_nothing_lost(exe, tmp_path, container):
    """A pack with grains down to d = 0.03 falling about 10 units: 1.3 loses many through the floor."""
    p = params(**{"Grain Count Goal": 500, "Container Scale": [3, 8, 3], "Container Type": container})
    r, info, grains = go(exe, tmp_path, p, FINE, seed=31)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert info["saved_grains"] == info["requested_grains"] == len(grains)
    inside_container(info, grains)


def test_walls_shake_from_start(exe, tmp_path):
    """Shaking from the start, container jumps up to 0.1 per step vertically (fraction 0.0125 x 8)."""
    p = params(**{"Grain Count Goal": 400, "Container Scale": [3, 8, 3],
                  "Shake Transversely": True, "Shaking Fraction": 0.0125})
    r, info, grains = go(exe, tmp_path, p, FINE, seed=32)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert info["saved_grains"] == info["requested_grains"]


def test_walls_lid_shaken(exe, tmp_path):
    """A container filled above the rim, shaken from the start, lid closed after deposition: nothing
    leaves, through the floor, the wall or the lid."""
    p = params(**{"Grain Count Goal": 300, "Container Scale": [3, 2, 3],
                  "Shake Transversely": True, "Shaking Fraction": 0.02})
    r, info, grains = go(exe, tmp_path, p, FINE, seed=33, extra=["-closeLidAt", "16"])
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert any(ln.startswith("WALL lid closed") for ln in r.log_text().splitlines())


@pytest.mark.parametrize("target,velocity", [("floor", "0,-20,0,1"), ("wall", "20,0,0,1")])
def test_walls_fired_grain_stays_in(exe, tmp_path, target, velocity):
    """Grains of d = 0.03 fired at the floor or the wall at 20 units/s, 1 unit above the floor (test
    option -launchGrain; 1.3 does not have it, so this fails there)."""
    p = params(**{"Grain Count Goal": 30, "Container Scale": [3, 8, 3], "Deposition Rate Per Sec": 5})
    r, info, grains = go(exe, tmp_path, p, [(0.03, 1.0)], seed=34, extra=["-launchGrain", velocity])
    launched = [ln for ln in r.log_text().splitlines() if ln.startswith("WALL launched")]
    # the last grain (the one-grain settling bed) is saved as it spawns, before it reaches the launch height
    assert len(launched) >= 29, f"{len(launched)} grains fired"
    assert info["lost_grains"] == 0, lost_routes(r, info)
    inside_container(info, grains)


def test_walls_narrow_column_nothing_over_top(exe, tmp_path):
    """D/d = 2.5: 1.3 loses a third or more of the grains over the rim, knocked out of the falling column."""
    p = params(**{"Grain Count Goal": 100, "Container Scale": [2.5, 30, 2.5]})
    r, info, grains = go(exe, tmp_path, p, [(1.0, 1.0)], seed=35)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert info["overfilled"] is False
    inside_container(info, grains)


@pytest.mark.parametrize("container", ["Cylinder", "Box"])
def test_walls_resting_grains_touch_surfaces(exe, tmp_path, container):
    """Resting grains touch the wall and the floor where RunInfo.json puts them, within 0.002, and none
    is lost."""
    p = params(**{"Grain Count Goal": 400, "Container Scale": [4, 6, 4], "Container Type": container})
    r, info, grains = go(exe, tmp_path, p, [(0.06, 0.5), (0.3, 0.5)], seed=36)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    inside_container(info, grains)
    c = info["container"]
    floor = c["floor_z"]
    assert min(z - d / 2 for x, y, z, d in grains) == pytest.approx(floor, abs=TOL)
    if c["type"] == "Cylinder":
        assert max(math.hypot(x, y) + d / 2 for x, y, z, d in grains) == pytest.approx(c["inner_diameter"] / 2, abs=TOL)
    else:
        assert max(abs(x) + d / 2 for x, y, z, d in grains) == pytest.approx(c["size"][0] / 2, abs=TOL)
        assert max(abs(y) + d / 2 for x, y, z, d in grains) == pytest.approx(c["size"][1] / 2, abs=TOL)


def test_walls_overfilled_kept(exe, tmp_path):
    """A container 1 high and 3 wide, 100 grains of d = 1: the heap stands above the rim. In 1.3 grains
    roll off it; here they are kept and RunInfo.json says "overfilled": true."""
    p = params(**{"Grain Count Goal": 100, "Container Scale": [3, 1, 3]})
    r, info, grains = go(exe, tmp_path, p, [(1.0, 1.0)], seed=22)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert info["saved_grains"] == 100
    assert info["overfilled"] is True
    inside_container(info, grains)
