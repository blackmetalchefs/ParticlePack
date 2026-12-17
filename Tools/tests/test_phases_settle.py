"""Settling before the save (docs/FANG_LAB_SPEC.md, sections 3 to 5).

1.3 saved the pack the moment the last grain was made, so the test pack had grains up to three
pack heights above the surface. Now the run waits until every grain is slower than
Settle Speed Threshold for Settle Hold Time (at most Settle Max Time); Settle Max Time = 0 keeps
the 1.3 save-at-once behaviour.

Grains that leave the container are a known problem (another change), so saved <= requested and
the checks below look at the grains inside the container.
"""
import json

from particula import density as dn
from particula.params import Params
from particula.results import load_pack
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}      # spheres of diameter 1 unit
TIMEOUT = 300


def small(n=250, **values):
    # Estimated Porosity 0.55 sizes the container so the settled pack stays below the rim
    return Params.template().update({"Grain Count Goal": n, "Estimated Porosity": 0.55, **values})


def finished(result):
    assert not result.timed_out and result.exit_code == 0, result.log_text()[-3000:]
    return json.load(open(result.run_info_path, encoding="utf-8"))


def phase_lines(result):
    return [(f["name"], float(f["t"])) for f in result.events("PHASE")]


def test_settled_save_has_no_grains_in_flight(exe, tmp_path):
    r = run(exe, small(), str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=21)
    info = finished(r)

    phases = phase_lines(r)
    assert [name for name, _ in phases] == ["deposit", "settle", "save"]
    times = [t for _, t in phases]
    assert times == sorted(times)
    assert [p["name"] for p in info["phases"]] == ["deposit", "settle", "save"]
    assert info["settled"] is True
    # Deposition Rate Per Sec = 100 is above the cap of one grain per Fixed Delta Time x Time Scale
    assert "20 grains per simulated second will be used" in r.log_text()

    pack = load_pack(r.results_path, quiet=True)
    assert 0 < len(pack) <= 250
    inside = pack.inside()
    surface = dn.surface_height(inside)
    floor = pack.container.floor_z
    top = inside.z + inside.d / 2
    # A grain resting on the surface reaches at most about one diameter above the median
    # surface height (the surface is the median of local tops); a falling grain is far higher.
    assert top.max() <= surface + 1.0 * inside.d.max(), (top.max(), surface)
    # Nothing below the floor: a grain that left the container is still falling, and the
    # speed rule waits until it is gone (destroyed below y = -20).
    assert (pack.z - pack.d / 2 >= floor - 0.05).all()


def test_settle_max_time_zero_saves_at_once(exe, tmp_path):
    r = run(exe, small(**{"Settle Max Time": 0}), str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=21)
    info = finished(r)

    phases = phase_lines(r)
    assert [name for name, _ in phases] == ["deposit", "settle", "save"]
    # settle ends in the step it began: saved at once, with the speed rule not met
    assert phases[1][1] == phases[2][1]
    assert info["settled"] is False

    pack = load_pack(r.results_path, quiet=True)
    rim = pack.container.floor_z + pack.container.height
    # The last grains were made 2 to 5 units above the rim a moment before the save: some are
    # still in flight, more than two diameters above the rim (a settled pack stays below it).
    in_flight = (pack.z - pack.d / 2) > rim + 2.0
    assert in_flight.sum() >= 3, (rim, sorted(pack.z)[-5:])


def test_a_grain_jittering_in_place_does_not_stop_settling(exe, tmp_path):
    # This pack (found in review) had one grain jittering by 0.0028 units per second at speeds
    # above the threshold, so a speed rule never saw the pack settled. Over each hold window the
    # grains move less than Settle Speed Threshold x Settle Hold Time, so it settles in seconds.
    p = small(**{"Save Poured State": True, "Shake After Deposition": True, "Shake Duration": 5,
                 "Shaking Fraction": 0.01, "Settle Max Time": 60})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=4)
    info = finished(r)
    assert info["settled"] is True
    settle2 = [ph for ph in info["phases"] if ph["name"] == "settle2"][0]
    assert settle2["t_end"] - settle2["t_start"] < 10


def test_a_falling_grain_is_not_settled(exe, tmp_path):
    # One grain every 5 s: when the last one is made the others lie still, and the new grain starts
    # at rest above the rim. A short hold window (0.05 s) must still see it fall. The container is
    # fixed and tall, so the five grains end well below the rim (an auto-sized one is exactly full).
    p = small(5, **{"Deposition Rate Per Sec": 0.2, "Settle Hold Time": 0.05,
                    "Modify Scale Automatically": False, "Container Scale": [1.5, 10, 1.5]})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=26)
    info = finished(r)
    assert info["settled"] is True
    pack = load_pack(r.results_path, quiet=True)
    assert (pack.z - pack.d / 2).max() < pack.container.floor_z + pack.container.height   # nothing above the rim
    settle = info["phases"][1]
    assert settle["t_end"] - settle["t_start"] > 1.0      # a fall of over 2 units takes at least 0.6 s


def test_phase_times_stay_in_order_after_900_seconds(exe, tmp_path):
    # Simulated time is a double: as a float, the save phase of this run (at 928.76 s, Fixed Delta
    # Time 0.02) was written ending before it started (928.7599). One grain, so it is quick.
    p = Params.template().update({"Grain Count Goal": 1, "Fixed Delta Time": 0.02, "Time Scale": 50,
                                  "Settle Hold Time": 1000, "Settle Max Time": 928.7599})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=TIMEOUT, seed=63)
    info = finished(r)
    assert info["phases"][-1]["name"] == "save"
    assert info["phases"][-1]["t_start"] > 928
    for ph in info["phases"]:
        assert ph["t_end"] >= ph["t_start"], info["phases"]
