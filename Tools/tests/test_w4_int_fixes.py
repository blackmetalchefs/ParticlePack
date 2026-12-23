"""Second review fixes: the measured fraction of scaled grains (PackMeasure, docs/FANG_LAB_SPEC.md 9.2),
Disappear At Bottom from the first grain (DisappearAtBottom, BuildWorld.StartRun), and shaking before
the container is built (Shaker.Place).
"""
import dataclasses
import json
import os

import numpy as np
import pytest

from particula import density
from particula import results
from particula.params import Params
from particula.runner import run


# --------------------------------------------------------------------------- measured fraction

@pytest.mark.parametrize("typ,scale", [("Realistic", [1.3, 1.3, 1.3]), ("Cube", [1.3, 1.3, 1.3]),
                                       ("DeformedCube", [1.3, 1.3, 1.3]), ("Cube", [1, 1, 1])])
def test_scaled_grains_measure_their_true_volume(exe, tmp_path, typ, scale):
    """PackMeasure takes a Realistic, Cube or DeformedCube grain as the sphere of its true volume about
    its centre (Results.dat Volume, which holds the grain's size and the group's Scale vector). So the
    program's final_fraction is the Python whole-pack fraction of the pack with each grain replaced by
    the sphere of diameter (6 V / pi)^(1/3) (density.whole_pack over density.surface_height of those
    spheres, both from the floor). The one difference: Python also cuts a sphere where it pokes
    through the wall, the program does not (header of PackMeasure.cs), a few 1e-4 here, so the
    tolerance is 3e-3. 80 grains of d = 1 at Scale 1.3, in a cylinder 6 wide. The build before the fix
    multiplied the volume by the Scale product a second time: 1.3^3 = 2.2 times too much at 1.3,
    a fraction far above 0.5 (the reviewer's 100 Realistic grains: 0.999 against 0.463); at Scale 1
    both give the same."""
    kv = {"Grain Count Goal": 80, "Modify Scale Automatically": False, "Container Scale": [6, 14, 6],
          "Save Rock File": False, "Bed 1 Grain 1 Type": typ, "Bed 1 Grain 1 Scale": scale}
    r = run(exe, Params.template().update(kv), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=900, seed=3)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    pack = results.load_pack(r.results_path)
    assert pack.volume is not None
    vol = np.asarray(pack.volume, float)
    s3 = float(np.prod(scale))
    assert np.median(vol) > 0.3 * s3 and np.median(vol) < 1.5 * s3     # the Volume column holds the scale
    eq = dataclasses.replace(pack, d=(6 * vol / np.pi) ** (1 / 3), shapes=None, shape_id=None)
    expect = density.whole_pack(eq).fraction
    assert info["final_fraction"] == pytest.approx(expect, abs=3e-3)
    assert 0.2 < info["final_fraction"] < 0.7


# --------------------------------------------------------------------------- Disappear At Bottom

def active_at_end(r):
    """Active grains in the last CONTACT diagnostic line (-contactDiag): a hidden grain is not counted."""
    lines = [ln for ln in r.log_text().splitlines() if ln.startswith("CONTACT t=")]
    assert lines
    return int(dict(f.split("=", 1) for f in lines[-1].split()[1:])["grains"])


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
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Container Scale": [4, 10, 4], **kv})
    return groups(p, specs) if specs else p


DIAG = ["-testOptions", "-contactDiag", "0.05"]


def test_disappear_at_bottom_hides_the_first_grain(exe, tmp_path):
    """One grain with Disappear At Bottom = True falls on the bottom and is hidden: 0 active grains at the
    end (it has left the pack, so it is not saved: 0 rows, disappeared_grains 1). Then one plain group and one Disappear group of one grain each, seeds 1 to
    4: the Disappear grain is hidden whichever is made first, 1 active grain. The build that added the
    callback when the first such grain was made, before the container had its tag, ended with 1 (one
    grain) and with 2 in seeds 1 and 3 (that grain made first); out/snap had the callback on every
    container."""
    r = run(exe, small({"Grain Count Goal": 1, "Bed 1 Grain 1 Disappear At Bottom": True}), str(tmp_path / "one"),
            psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1, extra_args=DIAG)
    assert r.exit_code == 0, r.log_text()[-1500:]
    assert active_at_end(r) == 0
    with open(r.results_path) as fh:
        assert len(fh.read().splitlines()) == 1                  # the header only
    assert json.load(open(r.run_info_path))["disappeared_grains"] == 1
    for seed in (1, 2, 3, 4):
        r = run(exe, small({"Grain Count Goal": 2}, [{}, {"Disappear At Bottom": True}]), str(tmp_path / f"two{seed}"),
                psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=seed, extra_args=DIAG)
        assert r.exit_code == 0, r.log_text()[-1500:]
        assert active_at_end(r) == 1, seed


# --------------------------------------------------------------------------- shaking before the container is built

@pytest.mark.parametrize("name,kv", [
    ("one_grain_settle0", {"Grain Count Goal": 1, "Shake Transversely": True, "Settle Max Time": 0}),
    ("one_grain_settle6", {"Grain Count Goal": 1, "Shake Transversely": True, "Settle Max Time": 6}),
    ("transverse_ts1", {"Grain Count Goal": 10, "Shake Transversely": True, "Time Scale": 1}),
    ("transverse_ts05", {"Grain Count Goal": 10, "Shake Transversely": True, "Time Scale": 0.5}),
    ("rotational_ts1", {"Grain Count Goal": 10, "Shake Rotationally": True, "Time Scale": 1}),
])
def test_shaking_before_the_container_is_built_runs(exe, tmp_path, name, kv):
    """The container makes its walls and Rigidbody in its own Start, after the first physics step(s).
    Shake Transversely or Rotationally moves it from the first grain on: with one grain, deposition ends
    (and moves the container back to rest) in that step; at Time Scale 1 or below a jump falls in that
    step. Each ran into a NullReferenceException there (exit 4, in out/snap too); now the container is
    not moved until it has its body, and the run saves every grain."""
    r = run(exe, small(kv), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=600, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    assert len(results.read_results(r.results_path)) == kv["Grain Count Goal"]
