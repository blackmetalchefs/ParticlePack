"""A small pack runs without a window, saves and exits. The first two tests pass on the 1.3 build
and the lab build; the others need the lab build and skip on 1.3 (PARTICULA_LEGACY=1)."""
import os

import pytest

from particula.params import Params
from particula.runner import parse_events, run


def test_parse_events():
    log = 'noise\nPARTICULA LOST name=B1-G1-I7 d=0.5 exit=wall phase=deposit\nPARTICULA ERROR code=2 msg="duplicate key A"\n'
    assert parse_events(log) == [("LOST", {"name": "B1-G1-I7", "d": "0.5", "exit": "wall", "phase": "deposit"}),
                                 ("ERROR", {"code": "2", "msg": "duplicate key A"})]


def test_small_pack_saves_and_exits(exe, legacy, tmp_path):
    p = Params.template().update({"Grain Count Goal": 150})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, legacy=legacy)
    assert not r.timed_out, r.log_text()[-2000:]
    assert r.exit_code == 0
    assert r.saved
    with open(r.results_path) as fh:
        rows = fh.read().splitlines()
    assert rows[0].split()[:4] == ["Name", "PositionX", "PositionY", "PositionZ"]
    assert 100 <= len(rows) - 1 <= 150


def test_template_as_shipped_is_not_overfilled(exe, legacy, tmp_path):
    # Release review A3: the template's Estimated Porosity of 0.4 made the program size the
    # container so small that the pack stood above the rim. With 0.55 it does not.
    import json
    from particula.results import load_pack
    if legacy:
        pytest.skip("the 1.3 build writes no RunInfo.json")
    r = run(exe, Params.template(), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=7)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    info = json.load(open(r.run_info_path, encoding="utf-8"))
    assert info["overfilled"] is False and info["settled"] is True and info["lost_grains"] == 0
    assert load_pack(r.save_folder, quiet=True).notes == []


def test_failed_run_in_a_used_folder_is_not_saved(exe, legacy, tmp_path):
    # Release review A1: a run that fails in a folder holding an earlier pack must not report
    # that pack as its own
    if legacy:
        pytest.skip("the 1.3 build has no exit code 3")
    ok = run(exe, Params.template().update({"Grain Count Goal": 100}), str(tmp_path),
             psd={"Mono": [(1.0, 1.0)]}, timeout=240)
    assert ok.exit_code == 0 and ok.saved, ok.log_text()[-2000:]
    bad = run(exe, Params.template().update({"Grain Count Goal": 100, "Bed 1 Grain 1 PDF": "Missing"}),
              str(tmp_path), timeout=90)
    assert bad.exit_code == 3, bad.log_text()[-2000:]
    assert not bad.saved and not bad.poured_saved
    assert not any(os.path.exists(os.path.join(bad.save_folder, f))
                   for f in ("Results.dat", "Results_poured.dat", "RunInfo.json"))
