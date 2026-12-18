"""Second pre-release review, Python side: the runner refuses paths outside its work folder before
it deletes or writes anything, and a poured pack's note says which save RunInfo.json describes.

Before the fix `run(exe, Save Folder Name = "../other_run", workdir)` deleted the other run's
Results.dat, RunInfo.json and Results_poured.dat before the program refused the path, and
`psd=` wrote files wherever `PDF Folder Name` pointed. These tests need no built program: the
runner must raise before it starts one.
"""
import json
import os
import subprocess
import sys

import pytest

from particula.params import Params
from particula.results import load_pack, run_info_notes
from particula.runner import OUTPUT_FILES, ambiguous_part, run

NO_EXE = os.path.join(os.path.dirname(__file__), "no-such-program.exe")


def tree(folder):
    found = set()
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            found.add(os.path.relpath(os.path.join(root, name), folder))
    return found


def other_run(tmp_path):
    other = tmp_path / "other_run"
    other.mkdir()
    for f in OUTPUT_FILES:
        (other / f).write_text("another run's results")
    return other


@pytest.mark.parametrize("values, psd", [
    ({"Save Folder Name": "../other_run"}, None),
    ({"Save Folder Name": str("ABS")}, None),
    ({"Save Folder Name": ""}, None),
    ({"Save Folder Name": "."}, None),
    ({"Save Folder Name": "Out."}, None),
    ({"Save Folder Name": "Out~1"}, None),
    ({"PDF Folder Name": "../other_run"}, {"Mono": [(1.0, 1.0)]}),
    ({"PDF Folder Name": "PDFs."}, {"Mono": [(1.0, 1.0)]}),
    ({}, {"../../other_run/Results": [(1.0, 1.0)]}),
    ({}, {"Mono.": [(1.0, 1.0)]}),
])
def test_runner_refuses_paths_outside_its_work_folder_before_touching_anything(tmp_path, values, psd):
    other = other_run(tmp_path)
    if values.get("Save Folder Name") == "ABS":
        values = {"Save Folder Name": str(other)}
    work = tmp_path / "work" / "run1"
    before = tree(tmp_path)
    with pytest.raises(ValueError):
        run(NO_EXE, Params.template().update(values), str(work), psd=psd)
    assert tree(tmp_path) == before
    for f in OUTPUT_FILES:
        assert (other / f).read_text() == "another run's results"
    assert not work.exists()


def test_runner_refuses_a_save_folder_through_a_link_that_leads_out(tmp_path):
    other = other_run(tmp_path)
    work = tmp_path / "work"
    work.mkdir()
    if sys.platform == "win32":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(work / "Link"), str(other)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("cannot make a junction here")
    else:
        os.symlink(str(other), str(work / "Link"), target_is_directory=True)
    before = tree(tmp_path)
    with pytest.raises(ValueError):
        run(NO_EXE, Params.template().update({"Save Folder Name": "Link"}), str(work))
    assert tree(tmp_path) == before
    for f in OUTPUT_FILES:
        assert (other / f).exists()


def test_runner_accepts_names_inside_its_work_folder(tmp_path):
    """Valid names get past the checks: the runner then fails only on the missing program."""
    work = tmp_path / "work"
    p = Params.template().update({"Save Folder Name": str(work / "Runs" / "A"), "PDF Folder Name": "PSD/set1"})
    with pytest.raises(OSError):
        run(NO_EXE, p, str(work), psd={"Mono": [(1.0, 1.0)]})
    assert (work / "PSD" / "set1" / "Mono.txt").exists()


def test_ambiguous_part_matches_the_programs_rule():
    assert ambiguous_part("Out.") == "Out."
    assert ambiguous_part("a/b /c") == "b "
    assert ambiguous_part("PDFSFO~1") == "PDFSFO~1"
    assert ambiguous_part("../x/./y") is None
    assert ambiguous_part("run~a") is None
    if sys.platform == "win32":
        assert ambiguous_part("C:\\runs\\a") is None
        assert ambiguous_part("PDFs::$INDEX_ALLOCATION") is not None


# -- Poured pack: which save RunInfo.json describes ------------------------------------------------

CYL = {"type": "Cylinder", "inner_diameter": 10.0, "height": 10.0, "floor_z": 0.0}


def poured_folder(tmp_path, phases):
    (tmp_path / "Results_poured.dat").write_text(
        "Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea\n"
        "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 1 0.5236 3.1416\n")
    info = {"version": "1.4-fl", "container": CYL, "requested_grains": 1, "saved_grains": 1, "lost_grains": 0,
            "lost": {"wall": 0, "floor": 0, "top": 0, "unknown": 0}, "overfilled": False, "settled": True,
            "phases": [{"name": n, "t_start": 0.0, "t_end": 1.0} for n in phases]}
    (tmp_path / "RunInfo.json").write_text(json.dumps(info))
    return str(tmp_path / "Results_poured.dat")


def test_poured_pack_after_exit_5_is_not_said_to_have_a_final_save(tmp_path):
    notes = load_pack(poured_folder(tmp_path, ["deposit", "settle"])).notes
    assert len(notes) == 1 and "poured pack" in notes[0]
    assert "describes the final save" not in notes[0] and "describes this pack" in notes[0]


@pytest.mark.parametrize("phases", [["deposit", "settle", "save"], ["deposit", "settle", "tap", "settle2", "save"]])
def test_poured_pack_beside_a_final_save_says_so(tmp_path, phases):
    notes = load_pack(poured_folder(tmp_path, phases)).notes
    assert len(notes) == 1 and "describes the final save" in notes[0]


def test_poured_pack_without_a_save_phase_makes_no_claim(tmp_path):
    notes = run_info_notes({"phases": [{"name": "deposit"}, {"name": "settle"}, {"name": "tap"}]}, poured=True)
    assert len(notes) == 1 and "describes" not in notes[0] and "may not describe" in notes[0]
