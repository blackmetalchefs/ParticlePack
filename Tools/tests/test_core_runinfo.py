"""RunInfo.json (docs/FANG_LAB_SPEC.md, section 5). The 1.3 build writes no RunInfo.json.

The container geometry is checked against the pack itself: grains resting in the container touch
the floor and the walls, and none of them reaches past them.
"""
import json
import math

from particula.params import Params
from particula.runner import run


def pack(result):
    with open(result.results_path) as fh:
        lines = fh.read().splitlines()
    assert lines[0] == ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 "
                        "ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea")
    return [(float(r[1]), float(r[2]), float(r[3]), float(r[7])) for r in (ln.split() for ln in lines[1:])]


def run_info(result):
    with open(result.run_info_path, encoding="utf-8") as fh:
        return json.load(fh)


def test_run_info_fields_cylinder(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 250})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=11)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    info = run_info(r)
    grains = pack(r)

    assert info["version"] == "1.4-fl"
    assert info["seed"] == 11
    assert info["requested_grains"] == 250
    assert info["saved_grains"] == len(grains)
    assert info["lost_grains"] == 250 - len(grains)
    assert info["phases"][0]["name"] == "deposit"
    assert 0 <= info["phases"][0]["t_start"] <= info["phases"][0]["t_end"]
    assert info["settled"] is False
    assert info["parameters"]["Grain Count Goal"] == "250"
    assert info["parameters"]["Container Type"] == "Cylinder"
    saved = r.events("SAVED")[0]
    assert int(saved["grains"]) == len(grains) and int(saved["lost"]) == info["lost_grains"]

    c = info["container"]
    assert c["type"] == "Cylinder"
    R, floor, top = c["inner_diameter"] / 2, c["floor_z"], c["floor_z"] + c["height"]
    inside = [(x, y, z, d) for x, y, z, d in grains if floor - 0.01 <= z - d / 2 and z + d / 2 <= top]
    assert len(inside) > 100
    reach = [math.hypot(x, y) + d / 2 for x, y, z, d in inside]
    assert max(reach) <= R + 0.01            # no grain inside reaches past the wall ...
    assert max(reach) >= R - 0.01            # ... and some touch it
    assert abs(min(z - d / 2 for x, y, z, d in inside) - floor) <= 0.01   # grains rest on the floor


def test_run_info_box_size(exe, tmp_path):
    p = Params.template().update({"Grain Count Goal": 250, "Container Type": "Box"})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=12)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    c = run_info(r)["container"]
    assert c["type"] == "Box" and len(c["size"]) == 3
    sx, sy, sz = c["size"]
    floor = c.get("floor_z", 0.0)
    inside = [(x, y, z, d) for x, y, z, d in pack(r) if floor - 0.01 <= z - d / 2 and z + d / 2 <= floor + sz]
    assert len(inside) > 100
    for half, reach in ((sx / 2, [abs(x) + d / 2 for x, y, z, d in inside]),
                        (sy / 2, [abs(y) + d / 2 for x, y, z, d in inside])):
        assert half - 0.01 <= max(reach) <= half + 0.01
    assert abs(min(z - d / 2 for x, y, z, d in inside) - floor) <= 0.01
