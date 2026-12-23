"""The new physics changes nothing when it is not asked for, and repeats exactly when it is.

- A file without the new keys, and one with them at their defaults (Rolling Resistance = 0,
  Cohesion = 0, Tap Until Plateau = False), give a Results.dat byte-identical to the build before this
  work, same seed (PARTICULA_REF_EXE: that build; the comparison is skipped without it), and to a
  repeat of the same run. RunInfo.json carries the new fields.
- With rolling resistance and cohesion on, a repeat with the same seed is byte-identical.
"""
import json
import os

import pytest

from particula.params import Params
from particula.runner import run

NEW_FIELDS = ("poured_fraction", "final_fraction", "taps_done", "tap_plateau_reached", "cohesion_step_ratio")


def params(**kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Grain Count Goal": 300, "Container Scale": [4, 10, 4],
                                  "Tap Count": 5, "Tap Height": 1.0, "Tap Rate": 0.8})
    return p.update(kv)


PSD = [(0.3, 0.5), (0.6, 0.5)]


def results_bytes(exe, tmp_path, p, seed=7):
    r = run(exe, p, str(tmp_path), psd={"Mono": PSD}, timeout=900, seed=seed)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    with open(r.results_path, "rb") as fh:
        return fh.read(), json.load(open(r.run_info_path))


def test_defaults_identical(exe, tmp_path):
    a, info = results_bytes(exe, tmp_path / "plain", params())
    for k in NEW_FIELDS:
        assert k in info, k
    assert info["taps_done"] == 5 and info["tap_plateau_reached"] is False
    assert info["cohesion_step_ratio"] is None
    assert 0.3 < info["poured_fraction"] < 0.75 and 0.3 < info["final_fraction"] < 0.75
    b, _ = results_bytes(exe, tmp_path / "keys", params(**{"Rolling Resistance": 0, "Cohesion": 0, "Cohesion Range": 0.02,
                                                            "Tap Until Plateau": False, "Tap Plateau Change": 0.002,
                                                            "Tap Plateau Window": 10, "Max Angular Velocity": 7}))
    assert a == b
    c, _ = results_bytes(exe, tmp_path / "again", params())
    assert a == c
    ref = os.environ.get("PARTICULA_REF_EXE", "")
    if not ref or not os.path.isfile(ref):
        pytest.skip("PARTICULA_REF_EXE is not set: the comparison with the build before this work is skipped")
    d, _ = results_bytes(ref, tmp_path / "ref", params())
    assert a == d


def test_physics_on_repeats_exactly(exe, tmp_path):
    """Cohesion 5e4: step ratio 0.30 for the d = 0.3 grains, under the limit of 0.5."""
    p = params(**{"Rolling Resistance": 0.2, "Cohesion": 5e4, "Max Angular Velocity": 30, "Tap Count": 3})
    a, info = results_bytes(exe, tmp_path / "one", p)
    b, _ = results_bytes(exe, tmp_path / "two", p)
    assert info["saved_grains"] == 300 and info["lost_grains"] == 0
    assert 0.25 < info["cohesion_step_ratio"] < 0.5
    assert a == b


@pytest.mark.parametrize("cap,expected", [(None, 7.0), (50, 20.0)])
def test_max_angular_velocity(exe, tmp_path, cap, expected):
    """A grain spun at 20 rad/s in zero gravity: the prefab's cap of 7 rad/s holds it at 7 (the default,
    and what the key's default keeps), Max Angular Velocity = 50 lets it keep its 20."""
    kv = {"Grain Count Goal": 1, "Container Type": "Box", "Container Scale": [4, 4, 4], "Settle Max Time": 1.0,
          "Settle Hold Time": 5, "Sleep Threshold": 0, "Tap Count": 0}
    if cap is not None:
        kv["Max Angular Velocity"] = cap
    r = run(exe, params(**kv), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", "0,2,0,0,0,0,0,0,20", "-contactDiag", "0.1"])
    assert r.exit_code == 0, r.log_text()[-1500:]
    placed = [ln for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed")]
    logged = float(dict(kv.split("=", 1) for kv in placed[0].split()[3:])["max_angular_velocity"])
    assert logged == (cap if cap is not None else 7.0)
    w = [float(dict(kv.split("=", 1) for kv in ln.split()[1:])["wz"]) for ln in r.log_text().splitlines() if ln.startswith("CONTACTGRAIN")]
    assert w and w[-1] == pytest.approx(expected, rel=1e-4), w
