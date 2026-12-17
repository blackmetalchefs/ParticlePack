"""Tapping and sideways shaking after the first settle (docs/FANG_LAB_SPEC.md, sections 3 to 5).

Each densification test saves the poured pack (Save Poured State = True) and the agitated pack
from the same run, so the two differ only by the agitation. A run is deterministic for a given
seed, so the margins are there for the spread between seeds (and machines), measured with
250 unit spheres in a container about 6 diameters wide:
- 20 taps of half a diameter: surface 10.00 -> 9.81, whole-pack fraction 0.513 -> 0.522 (seed 22);
- 5 s of sideways shake at Shaking Fraction 0.01: surface lowered by 0.12 to 0.21, fraction up by
  0.006 to 0.011 (seeds 5 and 23).
The tests ask for a drop of 0.05 and a rise of 0.003, a quarter to a half of the smallest seen.
Without agitation the poured and final packs are the same pack
(test_no_agitation_when_none_is_asked), so any change comes from the agitation.

Lost grains are a known problem handled elsewhere: counts are compared with <=, and the
densities use the grains inside the container.
"""
import json
import os

import pytest

from particula import density as dn
from particula.params import Params
from particula.results import load_pack
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}
TIMEOUT = 300


def small(n=250, **values):
    # Estimated Porosity 0.55 sizes the container so the pack stays below the rim and the lid
    return Params.template().update({"Grain Count Goal": n, "Estimated Porosity": 0.55, **values})


def finished(result):
    assert not result.timed_out and result.exit_code == 0, result.log_text()[-3000:]
    return json.load(open(result.run_info_path, encoding="utf-8"))


def names(result):
    return [f["name"] for f in result.events("PHASE")]


def poured_and_final(result):
    poured_path = os.path.join(result.save_folder, "Results_poured.dat")
    assert os.path.isfile(poured_path)
    poured = load_pack(poured_path, run_info=result.run_info_path, quiet=True).inside()
    final = load_pack(result.results_path, quiet=True).inside()
    return poured, final


def test_taps_make_the_pack_shorter_and_denser(exe, tmp_path):
    p = small(**{"Save Poured State": True, "Tap Count": 20, "Tap Height": 0.5, "Tap Rate": 1})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=22)
    info = finished(r)

    assert names(r) == ["deposit", "settle", "tap", "settle2", "save"]
    assert [p["name"] for p in info["phases"]] == ["deposit", "settle", "tap", "settle2", "save"]
    tap = info["phases"][2]
    assert tap["t_end"] - tap["t_start"] == pytest.approx(20 / 1, abs=0.02)   # Tap Count / Tap Rate
    saved = r.events("SAVED")
    assert [s["state"] for s in saved] == ["poured", "final"]
    assert int(saved[1]["grains"]) <= int(saved[0]["grains"]) <= 250
    assert "lid closed" in r.log_text()

    poured, final = poured_and_final(r)
    h_poured, h_final = dn.surface_height(poured), dn.surface_height(final)
    phi_poured, phi_final = dn.whole_pack(poured).fraction, dn.whole_pack(final).fraction
    assert h_final < h_poured - 0.05, (h_poured, h_final)
    assert phi_final > phi_poured + 0.003, (phi_poured, phi_final)

    # The container is back at its rest height: floor where it was, grains resting on it
    floor = info["container"]["floor_z"]
    assert floor == pytest.approx(0.0, abs=1e-4)
    assert (final.z - final.d / 2).min() == pytest.approx(floor, abs=0.02)
    assert info["settled"] is True


def test_shake_after_deposition_makes_the_pack_denser(exe, tmp_path):
    p = small(**{"Save Poured State": True, "Shake After Deposition": True, "Shake Duration": 5,
                 "Shaking Fraction": 0.01})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=23)
    info = finished(r)

    assert names(r) == ["deposit", "settle", "shake", "settle2", "save"]
    shake = info["phases"][2]
    assert shake["t_end"] - shake["t_start"] == pytest.approx(5, abs=0.02)

    poured, final = poured_and_final(r)
    h_poured, h_final = dn.surface_height(poured), dn.surface_height(final)
    phi_poured, phi_final = dn.whole_pack(poured).fraction, dn.whole_pack(final).fraction
    assert h_final < h_poured - 0.05, (h_poured, h_final)
    assert phi_final > phi_poured + 0.003, (phi_poured, phi_final)
    # the shake ends with the container where it started
    assert info["container"]["floor_z"] == pytest.approx(0.0, abs=1e-4)
    assert (final.z - final.d / 2).min() == pytest.approx(0.0, abs=0.02)


def test_no_agitation_when_none_is_asked(exe, tmp_path):
    p = small(**{"Save Poured State": True, "Shake After Deposition": True, "Shake Duration": 0,
                 "Tap Count": 0})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=24)
    info = finished(r)
    assert names(r) == ["deposit", "settle", "save"]
    assert [p["name"] for p in info["phases"]] == ["deposit", "settle", "save"]
    # the poured pack is saved too, before the (empty) agitation
    assert [s["state"] for s in r.events("SAVED")] == ["poured", "final"]
    poured, final = poured_and_final(r)
    assert len(poured) == len(final)
    assert dn.whole_pack(final).fraction == pytest.approx(dn.whole_pack(poured).fraction, abs=1e-9)


@pytest.mark.parametrize("values, words", [
    ({"Tap Count": 5, "Tap Height": 1.0, "Tap Rate": 2}, "Tap Rate"),     # 1 unit needs >= 1.16 s per tap
    ({"Tap Count": -1}, "Tap Count"),
    ({"Tap Count": 5, "Tap Height": 0}, "Tap Height"),
    ({"Tap Count": 5, "Tap Rate": 0}, "Tap Rate"),
    ({"Shake Duration": -1}, "Shake Duration"),
    ({"Settle Max Time": -1}, "Settle Max Time"),
    ({"Settle Hold Time": -0.5}, "Settle Hold Time"),
    ({"Settle Hold Time": 0}, "Settle Hold Time"),          # a grain just made would count as settled
    ({"Shake Frequency": 0}, "Shake Frequency"),
    # a 5 Hz shake sampled every 0.1 s sees only the sine's zero crossings: at most 1 / (8 x 5) = 0.025
    ({"Shake After Deposition": True, "Shake Duration": 2, "Fixed Delta Time": 0.1}, "0.025"),
])
def test_agitation_values_that_cannot_run_are_exit_2(exe, tmp_path, values, words):
    r = run(exe, small(100, **values), str(tmp_path), psd=MONO, timeout=90)
    assert not r.timed_out, r.log_text()[-2000:]
    errors = r.events("ERROR")
    assert r.exit_code == 2 and len(errors) == 1, r.log_text()[-2000:]
    assert words in errors[0]["msg"]


def test_default_tap_is_one_unit_at_0_8_per_second(exe, tmp_path):
    # Tap Height 1 and Tap Rate 0.8 by default (2 per second is too fast for a 1-unit fall)
    r = run(exe, small(150, **{"Tap Count": 2}), str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=25)
    info = finished(r)
    tap = info["phases"][2]
    assert tap["name"] == "tap" and tap["t_end"] - tap["t_start"] == pytest.approx(2 / 0.8, abs=0.02)
