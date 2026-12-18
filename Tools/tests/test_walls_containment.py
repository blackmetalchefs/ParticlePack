"""Grains stay inside the container (Containment.cs).

The physics engine finds a contact only when a grain is already within the contact distance of a
surface at the start of a step. So in 1.3 a grain that crosses the floor or the side wall within one
physics step is not stopped (a grain of d = 0.05 falls about 0.1 per step at Fixed Delta Time 0.01),
and a shaken floor passes through buried fine grains: an ordinary 1.3 run lost 6 to 9 % of its
grains, nearly all fine grains through the cylinder's floor. These runs lose grains that way in 1.3; with the
analytic containment none may leave through the floor or the wall, and nothing leaves over the top
(the wall is extended upward without end; a pack higher than the rim is kept and reported as
"overfilled").

The runs settle before they are saved (Settle Max Time, default 30 s).
"""
import json
import math

import pytest

from particula.params import Params
from particula.runner import run

TOL = 0.002          # resting grains touch the inner surfaces to within this


def params(**kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False})
    return p.update({k: v for k, v in kv.items()})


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


def test_walls_tapped_with_lid(exe, tmp_path):
    """Fine grains tapped 10 times (Tap Height 1: the pack hits the floor at about 4.4 units/s each tap)
    with the lid closed for the taps: nothing leaves through the floor, the wall or the lid."""
    p = params(**{"Grain Count Goal": 400, "Container Scale": [3, 3, 3],
                  "Tap Count": 10, "Tap Height": 1.0, "Tap Rate": 0.8, "Lid During Agitation": True})
    r, info, grains = go(exe, tmp_path, p, FINE, seed=33)
    assert any("lid closed" in ln for ln in r.log_text().splitlines()), "the lid was not closed for the taps"
    assert [ph["name"] for ph in info["phases"]][:3] == ["deposit", "settle", "tap"]
    assert info["lost_grains"] == 0, lost_routes(r, info)
    inside_container(info, grains)


def test_walls_test_options_refused_without_switch(exe, tmp_path):
    """The test options of Containment.cs are refused (exit 2) unless -testOptions is given."""
    p = params(**{"Grain Count Goal": 10, "Container Scale": [3, 8, 3]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 1.0)]}, timeout=120, seed=1, extra_args=["-wallDiag", "1"])
    assert r.exit_code == 2, r.log_text()[-1500:]
    err = r.events("ERROR")
    assert err and "-testOptions" in err[0]["msg"], err


@pytest.mark.parametrize("target,velocity", [("floor", "0,-20,0,1"), ("wall", "20,0,0,1")])
def test_walls_fired_grain_stays_in(exe, tmp_path, target, velocity):
    """Grains of d = 0.03 fired at the floor or the wall at 20 units/s, 1 unit above the floor (test
    option -launchGrain; 1.3 does not have it, so this fails there)."""
    p = params(**{"Grain Count Goal": 30, "Container Scale": [3, 8, 3], "Deposition Rate Per Sec": 5})
    r, info, grains = go(exe, tmp_path, p, [(0.03, 1.0)], seed=34, extra=["-testOptions", "-launchGrain", velocity])
    launched = [ln for ln in r.log_text().splitlines() if ln.startswith("WALL launched")]
    assert len(launched) == 30, f"{len(launched)} grains fired"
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
    is lost. This checks the geometry only: the Box case passes without the wall fix too (its walls are
    solid); test_walls_box_fired_grain checks that the Box is kept closed."""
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


def test_walls_box_fired_grain(exe, tmp_path):
    """Box container: grains of d = 0.03 fired at a wall at 20 units/s. Some cross more than half of
    its thickness (0.3) in one step and are pushed out of the far side by the engine: with containment
    off (the build without the wall fix) seed 37 loses 6 of 60 that way; with it, none. The first run
    shows the second can tell the difference."""
    p = params(**{"Grain Count Goal": 60, "Container Scale": [3, 8, 3], "Container Type": "Box",
                  "Deposition Rate Per Sec": 5})
    launch = ["-testOptions", "-launchGrain", "20,0,0,1"]
    r, info, grains = go(exe, tmp_path / "off", p, [(0.03, 1.0)], seed=37, extra=launch + ["-containmentOff"])
    assert lost_routes(r, info)["wall"] > 0, "containment off: expected grains through the box wall"
    r, info, grains = go(exe, tmp_path / "on", p, [(0.03, 1.0)], seed=37, extra=launch)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    inside_container(info, grains)


def test_walls_side_wall_friction_acts(exe, tmp_path):
    """The side wall carries the Container friction setting (1.3 gave it the default material).
    Grains of d = 1 in a column 2.8 wide; grain friction 1 with Friction Combine = Minimum, so grain on
    grain is 1 and grain on container is the container's setting. With wall friction 1 the column holds
    itself up on the wall and stands higher than with wall friction 0 (seed 2: 22.9 against 20.2; the
    build without the fix gives the same height for both, since its wall stays at 0.6)."""
    tops = {}
    for mu in (0, 1):
        p = params(**{"Grain Count Goal": 120, "Container Scale": [2.8, 60, 2.8],
                      "Container Dynamic Friction": mu, "Container Static Friction": mu,
                      "Bed 1 Grain 1 Dynamic Friction": 1, "Bed 1 Grain 1 Static Friction": 1,
                      "Bed 1 Grain 1 Friction Combine": "Minimum"})
        r, info, grains = go(exe, tmp_path / f"mu{mu}", p, [(1.0, 1.0)], seed=2)
        assert info["lost_grains"] == 0, lost_routes(r, info)
        tops[mu] = max(z + d / 2 for x, y, z, d in grains)
    assert tops[1] > tops[0] + 1.0, tops


@pytest.mark.parametrize("shape,scale,seed", [("Realistic", [8, 10, 8], 71), ("DeformedCube", [8, 20, 8], 74)])
def test_walls_nonsphere_pack_settles(exe, tmp_path, shape, scale, seed):
    """Non-sphere grains resting on a flat side are not pushed by the correction: the pack settles in
    about the time the build without the fix takes (4 to 5 s), nothing is lost, every centre is inside."""
    p = params(**{"Grain Count Goal": 300, "Container Scale": scale, "Bed 1 Grain 1 Type": shape})
    r, info, grains = go(exe, tmp_path, p, [(1.0, 1.0)], seed=seed)
    assert info["settled"] is True
    settle = [ph for ph in info["phases"] if ph["name"] == "settle"][0]
    assert settle["t_end"] - settle["t_start"] < 8, settle
    assert info["lost_grains"] == 0, lost_routes(r, info)
    c = info["container"]
    for x, y, z, d in grains:
        assert z >= c["floor_z"] and math.hypot(x, y) <= c["inner_diameter"] / 2, (x, y, z)


def two_beds(values):
    p = Params.template().update({"Number of Beds": 2, "Bed 1 Proportion": 0.5, "Save Rock File": False,
                                  "Modify Scale Automatically": False})
    p.lines += [ln.replace("Bed 1 ", "Bed 2 ", 1) for ln in p.lines if ln.startswith("Bed 1 ")]
    return p.update(values)


def test_walls_cemented_grains_not_overfilled(exe, tmp_path):
    """Grains of a bed cemented while still falling hang in the air above the rim; they are not a pack
    standing above the container, so "overfilled" stays false."""
    p = two_beds({"Grain Count Goal": 300, "Container Scale": [3, 6, 3], "Bed 1 Cement After Deposition": True,
                  "Shake Transversely": True, "Shaking Fraction": 0.0125,
                  "Tap Count": 5, "Tap Height": 5, "Tap Rate": 0.3})
    r, info, grains = go(exe, tmp_path, p, [(0.06, 0.5), (0.12, 0.3), (0.25, 0.2)], seed=56)
    assert info["lost_grains"] == 0, lost_routes(r, info)
    assert info["overfilled"] is False


@pytest.mark.parametrize("args,option", [(["-wallDiag", "abc"], "-wallDiag"), (["-launchGrain", "1,2"], "-launchGrain")])
def test_walls_malformed_test_option(exe, tmp_path, args, option):
    """A test option with a value that cannot be read stops the run as a parameter error (exit 2)."""
    p = params(**{"Grain Count Goal": 10, "Container Scale": [3, 8, 3]})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.5, 1.0)]}, timeout=120, seed=1, extra_args=["-testOptions"] + args)
    assert r.exit_code == 2, r.log_text()[-1500:]
    err = r.events("ERROR")
    assert err and option in err[0]["msg"], err
