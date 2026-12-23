"""Tapping to a plateau (docs/FANG_LAB_SPEC.md 9.2): TAP log lines, TapCurve.csv, RunInfo.json fields.

The rule, applied after every tap n >= 2W (W = Tap Plateau Window, f = the program's fraction,
f[0] the poured pack, in neither window):
    later = mean(f[n-W+1 .. n]), earlier = mean(f[n-2W+1 .. n-W])
    plateau when later - earlier < Tap Plateau Change x earlier
is checked here against the program's own curve (TapCurve.csv), so it is tested exactly, whatever
the physics does. TapCurve.csv is written after every tap, so a run stopped by Max Run Time while
tapping keeps the taps done. The program's fraction is the same measurement as density.whole_pack (free
surface: median of the highest grain tops over cells of 2 x D43; solid volume below it over the
container's cross-section): on the same pack the two agree to 0.002 (rounding of Results.dat to 7
digits and the tools' exact cut at the wall are far below that).
"""
import csv
import json
import os

import pytest

from particula.params import Params
from particula.runner import run
from particula import results, density


def base(**kv):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Grain Count Goal": 400, "Container Scale": [6, 20, 6],
                                  "Tap Height": 1.0, "Tap Rate": 0.8, "Save Poured State": True})
    return p.update(kv)


def go(exe, tmp_path, p, seed=5):
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=1200, seed=seed)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    info = json.load(open(r.run_info_path))
    with open(os.path.join(r.save_folder, "TapCurve.csv"), newline="") as fh:
        curve = list(csv.DictReader(fh))
    return r, info, curve


def check_curve(r, info, curve):
    taps = [e for e in r.events("TAP")]
    assert [int(e["n"]) for e in taps] == list(range(info["taps_done"] + 1))
    assert [int(row["tap"]) for row in curve] == list(range(info["taps_done"] + 1))
    for e, row in zip(taps, curve):
        assert float(e["fraction"]) == pytest.approx(float(row["fraction"]), abs=2e-6)
        assert float(e["height"]) == pytest.approx(float(row["height"]), abs=2e-5)
    assert float(curve[0]["fraction"]) == pytest.approx(info["poured_fraction"], abs=1e-6)
    return [float(row["fraction"]) for row in curve]


def plateau_at(f, n, w, change):
    later = sum(f[n - w + 1:n + 1]) / w
    earlier = sum(f[n - 2 * w + 1:n - w + 1]) / w
    return later - earlier < change * earlier


def test_plateau_stops_early(exe, tmp_path):
    change, window = 0.002, 5
    p = base(**{"Tap Count": 200, "Tap Until Plateau": True, "Tap Plateau Change": change, "Tap Plateau Window": window})
    r, info, curve = go(exe, tmp_path, p)
    f = check_curve(r, info, curve)
    n = info["taps_done"]
    assert info["tap_plateau_reached"] is True
    assert 2 * window <= n < 200
    # the rule holds at n and at no tap before it
    assert plateau_at(f, n, window, change)
    for k in range(2 * window, n):
        assert not plateau_at(f, k, window, change), (k, f)
    tap = [ph for ph in info["phases"] if ph["name"] == "tap"][0]
    assert tap["t_end"] - tap["t_start"] == pytest.approx(n / 0.8, abs=0.011)
    assert [ph["name"] for ph in info["phases"]] == ["deposit", "settle", "tap", "settle2", "save"]
    line = [ln for ln in r.log_text().splitlines() if ln.startswith("Tap Until Plateau: plateau after")]
    assert line and "changed from" in line[0] and "rose" not in line[0], line


def test_plateau_judged_only_at_two_windows(exe, tmp_path):
    """Window 5, Tap Count = 10 = 2W, Change = 0: judged only at tap 10, reached exactly when the mean of
    taps 6-10 is below that of taps 1-5 (checked on the curve either way)."""
    p = base(**{"Tap Count": 10, "Tap Until Plateau": True, "Tap Plateau Change": 0, "Tap Plateau Window": 5})
    r, info, curve = go(exe, tmp_path, p)
    f = check_curve(r, info, curve)
    assert info["taps_done"] == 10
    reached = plateau_at(f, 10, 5, 0.0)
    assert info["tap_plateau_reached"] is reached
    assert any("without reaching the plateau" in ln for ln in r.log_text().splitlines()) is (not reached)


def test_max_run_time_while_tapping_keeps_the_curve(exe, tmp_path):
    """Max Run Time reached during the taps (exit 5): Results_poured.dat's RunInfo.json has the poured
    fraction, and TapCurve.csv holds every tap logged before the stop."""
    p = base(**{"Grain Count Goal": 100, "Tap Count": 100000, "Max Run Time": 40})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=5)
    assert r.exit_code == 5, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    with open(os.path.join(r.save_folder, "TapCurve.csv"), newline="") as fh:
        curve = list(csv.DictReader(fh))
    taps = r.events("TAP")
    assert len(curve) >= 3 and int(curve[-1]["tap"]) == len(curve) - 1
    assert len(taps) - len(curve) in (0, 1)        # at most the last tap logged as the run stopped
    assert info["poured_fraction"] is not None
    assert float(curve[0]["fraction"]) == pytest.approx(info["poured_fraction"], abs=1e-6)


def test_stale_tap_curve_is_removed_by_the_runner(exe, tmp_path):
    """particula.runner removes an earlier run's TapCurve.csv before a run, so a failed rerun does not leave it."""
    from particula.runner import OUTPUT_FILES
    assert "TapCurve.csv" in OUTPUT_FILES
    out = tmp_path / "Output1"
    out.mkdir()
    (out / "TapCurve.csv").write_text("from an earlier run")
    r = run(exe, base(**{"Tap Plateau Window": 0}), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=1)
    assert r.exit_code == 2
    assert not (out / "TapCurve.csv").exists()


def test_tap_count_without_plateau_logs_curve(exe, tmp_path):
    """Tap Until Plateau = False (default): Tap Count taps, the curve is still logged and written."""
    p = base(**{"Tap Count": 6})
    r, info, curve = go(exe, tmp_path, p)
    check_curve(r, info, curve)
    assert info["taps_done"] == 6 and info["tap_plateau_reached"] is False


def test_program_fraction_matches_tools(exe, tmp_path):
    """RunInfo final_fraction and poured_fraction against density.whole_pack on the saved packs."""
    p = base(**{"Tap Count": 3})
    r, info, curve = go(exe, tmp_path, p)
    final = density.whole_pack(results.load_pack(r.results_path, run_info=r.run_info_path, quiet=True))
    poured = density.whole_pack(results.load_pack(r.poured_path, run_info=r.run_info_path, quiet=True))
    assert info["final_fraction"] == pytest.approx(final.fraction, abs=0.002)
    assert info["poured_fraction"] == pytest.approx(poured.fraction, abs=0.002)
    # the poured height (tap 0) is the tools' free surface of Results_poured.dat
    assert float(curve[0]["height"]) + info["container"]["floor_z"] == pytest.approx(poured.z1, abs=0.005)


def test_program_fraction_with_a_scale_vector(exe, tmp_path):
    """Spheres stretched by Bed 1 Grain 1 Scale = [1 1 2]: each grain is the ellipsoid, volume pi/6 x 2 for
    d = 1 (the base program saves 0.512, without the Scale vector). The free surface is the tools' to
    1e-4. The fraction is whole_pack's to 0.006, not 0.002: both take the sphere of equal volume
    (d = 1.26), which pokes through the wall where an ellipsoid lies against it on its short axis; the
    tools cut it at the wall, the program does not (measured: 0.5212 against 0.5171, the same height;
    the base build gave 0.259)."""
    p = base(**{"Grain Count Goal": 200, "Container Scale": [8, 14, 8], "Bed 1 Grain 1 Scale": [1, 1, 2], "Tap Count": 1})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=900, seed=2)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    with open(os.path.join(r.save_folder, "TapCurve.csv"), newline="") as fh:
        curve = list(csv.DictReader(fh))
    tools = density.whole_pack(results.load_pack(r.poured_path, run_info=r.run_info_path, allow_nonspheres=True, quiet=True))
    assert float(curve[0]["height"]) + info["container"]["floor_z"] == pytest.approx(tools.z1, abs=1e-4)
    assert info["poured_fraction"] == pytest.approx(tools.fraction, abs=0.006)
    assert info["poured_fraction"] > 0.45


@pytest.mark.parametrize("kv,key", [
    ({"Tap Plateau Window": 0}, "Tap Plateau Window"),
    ({"Tap Plateau Change": -0.01}, "Tap Plateau Change"),
    ({"Tap Until Plateau": True, "Tap Count": 0}, "Tap Until Plateau"),
    ({"Tap Until Plateau": True, "Tap Count": 5, "Tap Plateau Window": 10}, "Tap Plateau Window"),
    ({"Tap Until Plateau": True, "Tap Count": 19, "Tap Plateau Window": 10}, "Tap Plateau Window"),    # 2W > Tap Count
])
def test_plateau_values_refused(exe, tmp_path, kv, key):
    p = base(**{"Grain Count Goal": 5}).update(kv)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=120, seed=1)
    assert r.exit_code == 2, r.log_text()[-800:]
    msg = r.events("ERROR")[0]["msg"]
    assert key in msg and "unknown key" not in msg, msg       # refused for its value, not as a key
    assert not os.path.exists(r.save_folder)                 # refused before the save folder is made
