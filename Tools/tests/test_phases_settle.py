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
