"""Values the program refuses at the start, and the grain count after rounding
(docs/FANG_LAB_SPEC.md, sections 2 and 5).

Before the fix (1.4-fl release candidate): `Automatic Deposition = False` in batch mode,
`Deposition Rate Per Sec` of 0 or less, `Time Scale = 0` and `Fixed Delta Time = 0` ran until
killed with no error; `PDF Multiplier = 0` and a `PDF Offset` that made sizes negative saved NaN
positions or negative sizes with exit 0; an elliptical cylinder ran; `Grain Count Goal = 101` with
two beds of 0.5 made 100 grains without a word, and RunInfo.json had no `grain_count_goal`.
"""
import json

import pytest

from particula.params import Params
from particula.runner import run

ERROR_TIMEOUT = 90
MONO = {"Mono": [(1.0, 1.0)]}


def small(n=60, **values):
    return Params.template().update({"Grain Count Goal": n, **values})


def error(result):
    assert not result.timed_out, "the program stayed open: " + result.log_text()[-2000:]
    errors = result.events("ERROR")
    assert len(errors) == 1, result.log_text()[-2000:]
    assert errors[0]["code"] == str(result.exit_code)
    return result.exit_code, errors[0]["msg"]


@pytest.mark.parametrize("key,value", [
    ("Automatic Deposition", False),        # batch mode: nobody can press Q or E
    ("Deposition Rate Per Sec", 0),
    ("Deposition Rate Per Sec", -5),
    ("Time Scale", 0),
    ("Fixed Delta Time", 0),
])
def test_values_that_never_end_are_exit_2_at_start(exe, tmp_path, key, value):
    r = run(exe, small(**{key: value}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and key in msg
    assert r.events("PHASE") == []


@pytest.mark.parametrize("key,value", [("Bed 1 Grain 1 PDF Multiplier", 0), ("Bed 1 Grain 1 PDF Offset", -1.5)])
def test_grain_size_of_zero_or_less_is_exit_2_naming_the_group(exe, tmp_path, key, value):
    r = run(exe, small(**{key: value}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Bed 1 Grain 1" in msg
    assert not r.saved


@pytest.mark.parametrize("scale", [[10, 20, 12], [10, 20, 10.001]])
def test_elliptical_cylinder_is_exit_2(exe, tmp_path, scale):
    r = run(exe, small(**{"Container Type": "Cylinder", "Container Scale": scale}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Container Scale" in msg and "Box" in msg
    assert r.events("PHASE") == []


def two_beds(n):
    """The template with a second bed copied from the first, each with proportion 0.5."""
    p = small(n, **{"Number of Beds": 2, "Bed 1 Proportion": 0.5})
    for _, key, value in list(p.items()):
        if key.startswith("Bed 1 "):
            p.set("Bed 2 " + key[len("Bed 1 "):], value)
    return p


def test_rounded_grain_count_is_logged_and_in_runinfo(exe, tmp_path):
    r = run(exe, two_beds(101), str(tmp_path), psd=MONO, timeout=300)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    info = json.load(open(r.run_info_path))
    assert info["grain_count_goal"] == 101
    assert info["requested_grains"] == 100
    assert int(r.events("SAVED")[0]["requested"]) == 100
    lines = [ln for ln in r.log_text().splitlines() if "Grain Count Goal = 101" in ln and "100 grains will be made" in ln]
    assert len(lines) == 1, r.log_text()[-3000:]
    assert "rounded" in lines[0]


def test_windowed_save_poured_state_skip_is_logged(exe, tmp_path, window):
    """Windowed (opens a small window for about 20 s; needs a desktop session). Without automatic
    saving the run waits for F5 until Max Run Time ends it (exit 5); the skipped poured save is logged."""
    import os
    import subprocess
    from particula.runner import parse_events, write_psd
    write_psd(str(tmp_path / "PDFs"), "Mono", MONO["Mono"])
    p = small(40, **{"Save Rock Automatically": False, "Save Poured State": True, "Settle Max Time": 3, "Max Run Time": 20})
    log = str(tmp_path / "run.log")
    args = [exe, "-logFile", log, "-params", p.save(str(tmp_path / "Parameters.txt")), "-project", str(tmp_path) + os.sep,
            "-screen-fullscreen", "0", "-screen-width", "320", "-screen-height", "240"]
    code = subprocess.run(args, cwd=str(tmp_path), timeout=180).returncode
    text = open(log, encoding="utf-8", errors="replace").read()
    assert code == 5, text[-2000:]
    assert [k for k, _ in parse_events(text)].count("PHASE") >= 2           # it got past the first settle
    assert len([ln for ln in text.splitlines() if ln.startswith("Save Poured State = True is skipped")]) == 1, text[-2000:]
