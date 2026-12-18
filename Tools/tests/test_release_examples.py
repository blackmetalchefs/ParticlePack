"""The shipped example files and what the build puts next to the program (docs/FANG_LAB_SPEC.md, section 1).

Before the fix (1.4-fl release candidate): Source/Assets/Parameters.txt lacked `Automatic
Deposition` and `Deposition Rate Per Sec` (exit 2), Parameters_05_Shake.txt said `Number of Beds = 2`
with one bed section (exit 2), and the build had no `<exe>_Data/Parameters.txt` and no PDFs folder,
so starting the program without `-params` was exit 2 at once.
"""
import glob
import json
import os
import shutil
import subprocess

import pytest

from particula.params import Params
from particula.runner import parse_events, run

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXAMPLES = sorted(glob.glob(os.path.join(REPO, "Source", "Assets", "Parameters*.txt")))
GRAIN_CAP = 300


def test_examples_are_found():
    names = [os.path.basename(p) for p in EXAMPLES]
    assert "Parameters.txt" in names and "Parameters_05_Shake.txt" in names


@pytest.mark.parametrize("path", EXAMPLES, ids=[os.path.basename(p) for p in EXAMPLES])
def test_shipped_example_runs(exe, tmp_path, path):
    """Each example, unchanged except for two settings in the temporary copy: `Save Rock
    Automatically = True` (batch mode needs it; several examples wait for F5 in a window) and
    `Grain Count Goal` capped at 300 (to keep the test short). The PSD files are the shipped ones."""
    p = Params.load(path)
    p.set("Save Rock Automatically", True)
    if int(p.get("Grain Count Goal")) > GRAIN_CAP:
        p.set("Grain Count Goal", GRAIN_CAP)
    shutil.copytree(os.path.join(REPO, "Source", "PDFs"), str(tmp_path / p.get("PDF Folder Name")))
    r = run(exe, p, str(tmp_path), timeout=900)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-3000:]
    assert r.saved and r.events("DONE") == [{"code": "0"}]


def _build_folder(exe):
    return os.path.dirname(os.path.abspath(exe))


def _data_folder(exe):
    return os.path.splitext(os.path.abspath(exe))[0] + "_Data"


def test_build_ships_default_file_psds_and_licences(exe):
    build = _build_folder(exe)
    for name in ("LICENSE", "README.md", os.path.join("PDFs", "Mono.txt"),
                 os.path.join("External Libraries Licenses", "LibNoise.txt")):
        assert os.path.isfile(os.path.join(build, name)), name
    default = Params.load(os.path.join(_data_folder(exe), "Parameters.txt"))
    assert default.get("Save Rock Automatically") == "True"
    with open(os.path.join(_data_folder(exe), "app.info"), encoding="utf-8") as fh:
        assert fh.read().split("\n")[:2] == ["ParticlePack fork", "Particula"]
    managed = os.listdir(os.path.join(_data_folder(exe), "Managed"))
    # The assemblies of the removed packages (ads, in-app purchasing, analytics and the Unity Services
    # they pull in). The engine's own UnityAnalytics/UnityConnect modules ship with every player.
    unwanted = [m for m in managed if m.startswith(("UnityEngine.Advertisements", "UnityEngine.Purchasing", "Purchasing.",
                                                    "Unity.Analytics.", "Unity.Services.", "Newtonsoft"))]
    assert unwanted == []


def test_start_without_params_runs_the_default_file(exe, tmp_path):
    """A copy of the whole build folder, started from its own folder with no -params, as a user would."""
    build = tmp_path / "build"
    shutil.copytree(_build_folder(exe), str(build))
    for leftover in ("Output",):
        shutil.rmtree(str(build / leftover), ignore_errors=True)
    copy = str(build / os.path.basename(exe))
    log = str(tmp_path / "run.log")
    proc = subprocess.Popen([copy, "-batchmode", "-nographics", "-logFile", log], cwd=str(build))
    try:
        code = proc.wait(timeout=600)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        pytest.fail("the default run did not finish")
    text = open(log, encoding="utf-8", errors="replace").read()
    events = parse_events(text)
    assert code == 0, text[-3000:]
    assert [f for k, f in events if k == "DONE"] == [{"code": "0"}]
    start = [f for k, f in events if k == "START"][0]
    assert start["params"].replace("\\", "/").endswith("_Data/Parameters.txt")
    assert (build / "Output" / "Results.dat").is_file()
    info = json.load(open(str(build / "Output" / "RunInfo.json")))
    assert info["saved_grains"] > 0
