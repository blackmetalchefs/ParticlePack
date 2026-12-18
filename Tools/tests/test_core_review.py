"""Fixes from the review of the first lab build (round 2). Each test failed on the round-1 build.

Grains that fall out of the container are a known problem, so saved < requested is allowed.
"""
import glob
import json
import math
import os

import subprocess

import pytest

from particula.params import Params
from particula.runner import parse_events, run

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
MONO = {"Mono": [(1.0, 1.0)]}
ERROR_TIMEOUT = 90


def small(n=100, **values):
    return Params.template().update({"Grain Count Goal": n, **values})


def error(result):
    assert not result.timed_out, "the program stayed open: " + result.log_text()[-2000:]
    errors = result.events("ERROR")
    assert len(errors) == 1, result.log_text()[-2000:]
    assert errors[0]["code"] == str(result.exit_code)
    return result.exit_code, errors[0]["msg"]


def call(exe, workdir, args, timeout=240):
    """Run the program directly (the runner always adds its own -params/-project)."""
    log = os.path.join(workdir, "run.log")
    proc = subprocess.Popen([exe, "-logFile", log] + args, cwd=workdir)
    try:
        code = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code = None
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    return code, parse_events(text), text


def write_psd_bytes(project, data, name="Mono"):
    os.makedirs(os.path.join(project, "PDFs"), exist_ok=True)
    with open(os.path.join(project, "PDFs", name + ".txt"), "wb") as fh:
        fh.write(data)


def results(folder):
    with open(os.path.join(folder, "Results.dat")) as fh:
        return [float(line.split()[7]) for line in fh.read().splitlines()[1:]]


# -- MAJOR 1: seed 0 must differ between runs started together ------------------------------------

def test_seed_zero_differs_between_runs_started_together(exe, tmp_path):
    procs = []
    for i in range(6):
        w = tmp_path / f"r{i}"
        w.mkdir()
        # no PSD file: the run logs START and then stops with exit 3, so it is quick
        p = small().save(str(w / "Parameters.txt"))
        args = [exe, "-batchmode", "-nographics", "-logFile", str(w / "run.log"), "-params", p, "-project", str(w) + os.sep]
        procs.append((w, subprocess.Popen(args, cwd=str(w))))
    seeds = []
    try:
        for w, proc in procs:
            assert proc.wait(timeout=ERROR_TIMEOUT) == 3
            events = parse_events((w / "run.log").read_text(encoding="utf-8", errors="replace"))
            seeds.append(dict(events)["START"]["seed"])
    finally:
        for _, proc in procs:            # a run still open after a failure or a timeout
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    assert len(set(seeds)) == len(seeds), seeds


# -- MAJOR 2: -project without a trailing separator ---------------------------------------------

def test_project_without_trailing_separator_saves_inside_project(exe, tmp_path):
    project = tmp_path / "proj"
    project.mkdir()
    sibling = tmp_path / "projOutput1"
    sibling.mkdir()
    (sibling / "keep.txt").write_text("not ours")
    write_psd_bytes(str(project), b"1.0,1.0\n")
    p = small().save(str(project / "Parameters.txt"))
    code, events, text = call(exe, str(project), ["-batchmode", "-nographics", "-params", p, "-project", str(project)])
    assert code == 0, text[-2000:]
    assert (sibling / "keep.txt").exists()
    assert (project / "Output1" / "Results.dat").exists()


# -- MAJOR 3: counts and proportions that cannot make a pack -------------------------------------

@pytest.mark.parametrize("values, words", [
    ({"Grain Count Goal": -50}, "Grain Count Goal"),
    ({"Grain Count Goal": 0}, "Grain Count Goal"),
    ({"Bed 1 Proportion": -1}, "Bed 1 Proportion"),
    ({"Bed 1 Proportion": 0}, "bed proportions"),
    ({"Bed 1 Grain 1 Proportion": -0.5}, "Bed 1 Grain 1 Proportion"),
    ({"Bed 1 Grain 1 Proportion": 0}, "grain proportions"),
    ({"Estimated Porosity": 1}, "Estimated Porosity"),
    ({"Estimated Porosity": -0.1}, "Estimated Porosity"),
])
def test_bad_counts_and_proportions_are_exit_2(exe, tmp_path, values, words):
    r = run(exe, small(**values), str(tmp_path), psd=MONO, timeout=60)
    code, msg = error(r)
    assert code == 2 and words in msg


def test_run_info_has_no_nan(exe, tmp_path):
    r = run(exe, small(150), str(tmp_path), psd=MONO, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    text = open(r.run_info_path, encoding="utf-8").read()
    assert "NaN" not in text and "Infinity" not in text
    json.loads(text)


# -- MAJOR 4 and MINOR 6: PSD rows with a diameter <= 0 -------------------------------------------

# Rule: a row with proportion 0 is legal whatever its diameter and is dropped. Exit 3 for a row
# that does not parse, a negative proportion, or a diameter <= 0 with a positive proportion.

def psd_problems(data):
    """Rows of PSD file bytes the program rejects, as (line number, text): the same rule in Python."""
    problems, positive = [], False
    for n, raw in enumerate(data.decode("utf-8-sig").split("\n"), 1):
        line = raw.strip()
        negative_number = len(line) > 1 and line[0] == "-" and (line[1].isdigit() or line[1] == ".")
        if not line or (line[0] == "-" and not negative_number):
            continue
        try:
            d, p = (float(x) for x in line.split(","))
        except ValueError:
            problems.append((n, line))
            continue
        if not (math.isfinite(d) and math.isfinite(p)) or p < 0 or (p > 0 and d <= 0):
            problems.append((n, line))
        positive = positive or p > 0
    if not positive:
        problems.append((0, "no row with a positive proportion"))
    return problems


def test_psd_rule_in_python():
    assert psd_problems(b"-0.01,0\n0,0\n1,1\n") == []
    assert psd_problems(b"1,1\n-0.5,0.5\n") == [(2, "-0.5,0.5")]
    assert psd_problems(b"0,0\n") == [(0, "no row with a positive proportion")]


def test_every_shipped_psd_file_is_accepted():
    files = sorted(glob.glob(os.path.join(REPO, "Source", "PDFs", "*.txt")))
    assert len(files) >= 13
    for f in files:
        with open(f, "rb") as fh:
            assert psd_problems(fh.read()) == [], f


@pytest.mark.parametrize("name", ["Mono", "Beta_2", "Gaussian_0.3"])
def test_shipped_psd_files_run(exe, tmp_path, name):
    with open(os.path.join(REPO, "Source", "PDFs", name + ".txt"), "rb") as fh:
        write_psd_bytes(str(tmp_path), fh.read(), name)
    r = run(exe, small(100, **{"Bed 1 Grain 1 PDF": name}), str(tmp_path), timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert all(d > 0 for d in results(r.save_folder))


@pytest.mark.parametrize("psd, line, volume", [
    (b"0,0.5\n1.0,0.5\n", 1, False),
    (b"1.0,0.5\n0,0.5\n", 2, True),
    (b"1.0,0.5\n-0.5,0.5\n", 2, False),
    (b"1.0,0.5\n-.5,0.5\n", 2, False),
    (b"1.0,0.5\n0.8,-0.5\n", 2, False),
])
def test_psd_row_without_positive_diameter_is_exit_3(exe, tmp_path, psd, line, volume):
    write_psd_bytes(str(tmp_path), psd)
    r = run(exe, small(**{"Use Volume Proportion": volume}), str(tmp_path), timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 3 and "Mono.txt" in msg and f"line {line}" in msg


def test_psd_zero_proportion_row_is_legal_and_never_sampled(exe, tmp_path):
    # zero-proportion rows with diameters negative, 0 and positive, as in the shipped files;
    # with Use Volume Proportion they must not reach the 1/d^3 conversion
    write_psd_bytes(str(tmp_path), b"- a comment\n-0.01,0\n0,0\n1.4,0\n0.8,1\n1.2,0\n")
    r = run(exe, small(150, **{"Use Volume Proportion": True}), str(tmp_path), timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert {round(d, 4) for d in results(r.save_folder)} == {0.8}


# -- MINOR 5: enums take exact names only --------------------------------------------------------

@pytest.mark.parametrize("key, value", [
    ("Container Type", "Box, Cylinder"),
    ("Bed 1 Grain 1 Friction Combine", "3"),
    ("Bed 1 Grain 1 Deposition Type", "-1"),
])
def test_enum_needs_an_exact_name(exe, tmp_path, key, value):
    r = run(exe, small(**{key: value}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and key in msg


def test_enum_name_in_any_case_is_accepted(exe, tmp_path):
    r = run(exe, small(**{"Container Type": "cylinder", "Bed 1 Grain 1 Friction Combine": "AVERAGE"}),
            str(tmp_path), psd=MONO, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]


# -- MINOR 7: elliptical cylinder -----------------------------------------------------------------

def test_elliptical_cylinder_has_no_single_diameter(exe, tmp_path):
    p = small(100, **{"Container Scale": [8, 20, 4], "Modify Scale Automatically": False})
    r = run(exe, p, str(tmp_path / "ellipse"), psd=MONO, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    c = json.load(open(r.run_info_path))["container"]
    assert c["inner_diameter"] is None
    dx, dy = c["inner_diameters"]
    assert abs(dx / dy - 2) < 1e-4

    r = run(exe, small(100), str(tmp_path / "round"), psd=MONO, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    c = json.load(open(r.run_info_path))["container"]
    assert c["inner_diameters"][0] == c["inner_diameters"][1] == c["inner_diameter"]


# -- MINOR 9: endings in batch mode ---------------------------------------------------------------

def test_batch_mode_without_auto_save_is_exit_2(exe, tmp_path):
    r = run(exe, small(**{"Save Rock Automatically": False}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Save Rock Automatically" in msg


def test_batch_mode_exits_even_without_exit_automatically(exe, tmp_path):
    r = run(exe, small(**{"Exit Automatically": False}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert r.saved and r.events("DONE")
    assert "Exit Automatically = False is treated as True in batch mode" in r.log_text()


def test_negative_max_run_time_is_exit_2(exe, tmp_path):
    r = run(exe, small(**{"Max Run Time": -1}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Max Run Time" in msg


def test_max_run_time_after_a_complete_save_is_exit_0(exe, window, tmp_path):
    # Windowed: only there can a run save and then keep going. A 100-grain pack saves about 8 s
    # after the start on an idle PC; the 90 s cap leaves a wide margin for a PC running other
    # simulations (the window then stays open until the cap).
    write_psd_bytes(str(tmp_path), b"1.0,1.0\n")
    p = small(100, **{"Exit Automatically": False, "Max Run Time": 90}).save(str(tmp_path / "Parameters.txt"))
    code, events, text = call(exe, str(tmp_path), ["-params", p, "-project", str(tmp_path) + os.sep], timeout=300)
    assert code == 0, text[-2000:]
    kinds = [k for k, _ in events]
    assert "SAVED" in kinds and kinds[-1] == "DONE"


# -- MINOR 10: an option with no value ------------------------------------------------------------

@pytest.mark.parametrize("option", ["-seed", "-project", "-params"])
def test_option_without_value_is_exit_2(exe, tmp_path, option):
    write_psd_bytes(str(tmp_path), b"1.0,1.0\n")
    p = small().save(str(tmp_path / "Parameters.txt"))
    given = {"-params": ["-params", p], "-project": ["-project", str(tmp_path) + os.sep], "-seed": []}
    args = ["-batchmode", "-nographics"]
    for name, pair in given.items():
        if name != option:
            args += pair
    code, events, text = call(exe, str(tmp_path), args + [option], timeout=ERROR_TIMEOUT)
    assert code == 2, text[-2000:]
    assert option in dict(events)["ERROR"]["msg"]


# -- MINOR 11: rounding at the end of the CDF -----------------------------------------------------

def test_coarsening_upward_never_gives_diameter_0(exe, tmp_path):
    rows = [(round(0.5 + 0.1 * i, 1), 0.1) for i in range(10)]
    p = small(150, **{"Bed 1 Grain 1 Deposition Type": "CoarseningUpward", "Bed 1 Grain 1 PDF": "Ten"})
    r = run(exe, p, str(tmp_path), psd={"Ten": rows}, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    sizes = results(r.save_folder)
    assert len(sizes) >= 100 and min(sizes) > 0


# -- example parameter files ----------------------------------------------------------------------

def test_example_parameter_files_have_no_duplicate_keys():
    files = glob.glob(os.path.join(REPO, "Source", "Assets", "Parameters*.txt"))
    assert len(files) >= 7
    for f in files:
        assert Params.load(f).duplicates() == {}, f


def test_hello_world_example_is_read_without_error(exe, tmp_path):
    example = os.path.join(REPO, "Source", "Assets", "Parameters_01_HelloWorld.txt")
    with open(os.path.join(REPO, "Source", "PDFs", "Mono.txt"), "rb") as fh:   # the shipped PSD
        write_psd_bytes(str(tmp_path), fh.read())
    project = ["-project", str(tmp_path) + os.sep]

    # As shipped it is for windowed use (no auto-save): batch mode stops it only for that reason
    code, events, text = call(exe, str(tmp_path), ["-batchmode", "-nographics", "-params", example] + project, timeout=ERROR_TIMEOUT)
    assert code == 2 and "Save Rock Automatically" in dict(events)["ERROR"]["msg"], text[-2000:]

    # With auto-save on (and no STL), it runs
    p = Params.load(example).update({"Save Rock Automatically": True, "Save Rock File": False,
                                     "Save Grains File": False, "Max Run Time": 60})
    path = p.save(str(tmp_path / "HelloWorld.txt"))
    code, events, text = call(exe, str(tmp_path), ["-batchmode", "-nographics", "-params", path] + project)
    assert code in (0, 5), text[-2000:]
