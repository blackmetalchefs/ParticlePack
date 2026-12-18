"""Folders inside the project, the save folder made ready at the start, and command-line options
(docs/FANG_LAB_SPEC.md, sections 1 and 2).

Every run here happens inside pytest's temporary folder. Each project sits in <tmp>/outer/proj
with sentinel files beside it and inside it; a run that may only be refused must leave every
sentinel in place and create nothing. The parameter file and the log are kept in folders of
their own, outside the project, so a run that empties the wrong folder cannot remove them.

Before the fix (1.4-fl release candidate): `Save Folder Name = ..` emptied the project's parent,
an absolute path saved outside the project, an empty value emptied the project itself, and the
PSD folder and PSD names could point anywhere; a failed rerun left the previous Results.dat; a
save folder that could not be used was found only after the whole run; `-project -seed 5` took
`-seed` as the project folder.
"""
import os
import subprocess
import sys

import pytest

from particula.params import Params
from particula.runner import parse_events

ERROR_TIMEOUT = 90       # a refused run must end long before this
RUN_TIMEOUT = 300


def small(n=60, **values):
    return Params.template().update({"Grain Count Goal": n, **values})


def layout(tmp_path):
    """<tmp>/outer/proj with PDFs/Mono.txt, and sentinels beside and inside the project."""
    outer = tmp_path / "outer"
    project = outer / "proj"
    (project / "PDFs").mkdir(parents=True)
    (project / "PDFs" / "Mono.txt").write_text("1.0,1.0\n")
    sentinels = [outer / "sentinel.txt", project / "keep.txt", project / "PDFs" / "Mono.txt"]
    sentinels[0].write_text("beside the project")
    sentinels[1].write_text("inside the project")
    return outer, project, sentinels


_count = [0]


def launch(exe, tmp_path, project, params=None, *, params_path=None, args=None, timeout=ERROR_TIMEOUT):
    """Run once; returns (exit code or None, timed out, events, log text)."""
    _count[0] += 1
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    log = str(logs / f"run{_count[0]}.log")
    if params_path is None:
        cfg = tmp_path / f"cfg{_count[0]}"
        cfg.mkdir()
        params_path = str(cfg / "Parameters.txt")
    if params is not None:
        params.save(params_path)
    if args is None:
        args = ["-params", params_path, "-project", str(project) + os.sep]
    cmd = [exe, "-batchmode", "-nographics", "-logFile", log] + args
    proc = subprocess.Popen(cmd, cwd=str(tmp_path))
    try:
        code, timed_out = proc.wait(timeout=timeout), False
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code, timed_out = None, True
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    return code, timed_out, parse_events(text), text


def refused(result, code=2):
    exit_code, timed_out, events, text = result
    assert not timed_out, "the program stayed open: " + text[-2000:]
    errors = [f for k, f in events if k == "ERROR"]
    assert exit_code == code and len(errors) == 1 and errors[0]["code"] == str(code), text[-2000:]
    return errors[0]["msg"]


def tree(folder):
    """Every file and folder below `folder` (relative paths), to show nothing was created or removed."""
    found = set()
    for root, dirs, files in os.walk(folder):
        for name in dirs + files:
            found.add(os.path.relpath(os.path.join(root, name), folder))
    return found


def no_results_anywhere(tmp_path):
    return [p for p in tree(tmp_path) if os.path.basename(p) in ("Results.dat", "RunInfo.json")]


# -- 1. Save Folder Name must be a folder strictly inside the project -----------------------------

SAVE_NAMES = ["..", "../sibling", "", ".", "./", "Output1/..", "Output1/../..", "ABSOLUTE_EXISTING", "ABSOLUTE_NEW"]


@pytest.mark.parametrize("name", SAVE_NAMES)
def test_save_folder_outside_project_is_refused_and_nothing_is_touched(exe, tmp_path, name):
    outer, project, sentinels = layout(tmp_path)
    if name == "ABSOLUTE_EXISTING":
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (elsewhere / "sentinel.txt").write_text("outside the project")
        sentinels.append(elsewhere / "sentinel.txt")
        name = str(elsewhere)
    elif name == "ABSOLUTE_NEW":
        name = str(tmp_path / "new_elsewhere")
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{"Save Folder Name": name})))
    assert "Save Folder Name" in msg
    for s in sentinels:
        assert s.exists(), f"{s} was deleted"
    created = {p for p in tree(tmp_path) - before if not p.startswith(("logs", "cfg"))}
    assert created == set(), f"created {created}"
    assert no_results_anywhere(tmp_path) == []


def test_save_folder_that_holds_the_psd_folder_is_refused(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{"Save Folder Name": "PDFs"})))
    assert "Save Folder Name" in msg
    for s in sentinels:
        assert s.exists(), f"{s} was deleted"


def test_save_folder_that_holds_the_parameter_file_is_refused(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "Out").mkdir()
    params_path = str(project / "Out" / "Parameters.txt")
    msg = refused(launch(exe, tmp_path, project, small(**{"Save Folder Name": "Out"}), params_path=params_path))
    assert "Save Folder Name" in msg
    assert os.path.exists(params_path)
    for s in sentinels:
        assert s.exists(), f"{s} was deleted"


def _link(link, target):
    """A folder link: a junction on Windows (no admin rights needed), a symbolic link elsewhere."""
    if sys.platform == "win32":
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("cannot make a junction here")
    else:
        os.symlink(str(target), str(link), target_is_directory=True)


@pytest.mark.parametrize("name", ["Link", "Link/sub"])
def test_save_folder_through_a_link_is_refused(exe, tmp_path, name):
    outer, project, sentinels = layout(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    (target / "sentinel.txt").write_text("behind the link")
    (target / "sub").mkdir()
    (target / "sub" / "sentinel.txt").write_text("behind the link")
    _link(project / "Link", target)
    msg = refused(launch(exe, tmp_path, project, small(**{"Save Folder Name": name})))
    assert "Save Folder Name" in msg
    assert (target / "sentinel.txt").exists() and (target / "sub" / "sentinel.txt").exists()
    for s in sentinels:
        assert s.exists(), f"{s} was deleted"


def test_nested_and_absolute_save_folders_inside_the_project_work(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    for name in ("Runs/A", str(project / "Runs" / "B")):
        code, timed_out, events, text = launch(exe, tmp_path, project, small(**{"Save Folder Name": name}), timeout=RUN_TIMEOUT)
        assert not timed_out and code == 0, text[-2000:]
    assert (project / "Runs" / "A" / "Results.dat").exists()
    assert (project / "Runs" / "B" / "Results.dat").exists()
    for s in sentinels:
        assert s.exists()


# -- 1. PDF Folder Name and PSD names must stay inside the project / PSD folder --------------------

@pytest.mark.parametrize("name", ["..", "", ".", "ABSOLUTE"])
def test_psd_folder_outside_project_is_refused(exe, tmp_path, name):
    outer, project, sentinels = layout(tmp_path)
    (outer / "Mono.txt").write_text("1.0,1.0\n")              # what `..` would read
    (project / "Mono.txt").write_text("1.0,1.0\n")            # what `` and `.` would read
    if name == "ABSOLUTE":
        ext = tmp_path / "extpdfs"
        ext.mkdir()
        (ext / "Mono.txt").write_text("1.0,1.0\n")
        name = str(ext)
    msg = refused(launch(exe, tmp_path, project, small(**{"PDF Folder Name": name})))
    assert "PDF Folder Name" in msg
    assert no_results_anywhere(tmp_path) == []
    for s in sentinels:
        assert s.exists()


@pytest.mark.parametrize("name", ["../Mono", "ABSOLUTE"])
def test_psd_name_outside_psd_folder_is_refused(exe, tmp_path, name):
    outer, project, sentinels = layout(tmp_path)
    (project / "Mono.txt").write_text("1.0,1.0\n")
    if name == "ABSOLUTE":
        ext = tmp_path / "extpsd"
        ext.mkdir()
        (ext / "Mono.txt").write_text("1.0,1.0\n")
        name = str(ext / "Mono")
    msg = refused(launch(exe, tmp_path, project, small(**{"Bed 1 Grain 1 PDF": name})))
    assert "Bed 1 Grain 1 PDF" in msg
    assert no_results_anywhere(tmp_path) == []


# -- 4. The save folder is made ready at the start -------------------------------------------------

def test_failed_rerun_exit_3_keeps_and_exit_5_empties_earlier_results(exe, tmp_path):
    """Every check (parameters, start-up checks, PSD files) comes before the save folder is touched:
    a rerun refused with exit 3 leaves the earlier results; a rerun that passes the checks empties the
    save folder before its first grain, so one stopped by Max Run Time (exit 5) leaves none."""
    outer, project, sentinels = layout(tmp_path)
    code, timed_out, events, text = launch(exe, tmp_path, project, small(), timeout=RUN_TIMEOUT)
    assert not timed_out and code == 0, text[-2000:]
    out = project / "Output1"
    assert (out / "Results.dat").exists()
    earlier = (out / "Results.dat").read_bytes()
    refused(launch(exe, tmp_path, project, small(**{"Bed 1 Grain 1 PDF": "Missing"})), code=3)
    assert (out / "Results.dat").read_bytes() == earlier
    assert (out / "RunInfo.json").exists()
    refused(launch(exe, tmp_path, project, small(**{"Max Run Time": 0.5})), code=5)
    assert not (out / "Results.dat").exists()
    assert not (out / "RunInfo.json").exists()


def test_missing_save_folder_without_create_is_exit_4_before_any_grain(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    result = launch(exe, tmp_path, project, small(**{"Create New Folder Automatically": False}))
    refused(result, code=4)
    assert [k for k, _ in result[2] if k == "PHASE"] == []     # no grain was made
    assert not (project / "Output1").exists()


def test_full_save_folder_without_override_is_exit_4_before_any_grain(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "Output1").mkdir()
    (project / "Output1" / "old.txt").write_text("earlier work")
    result = launch(exe, tmp_path, project, small(**{"Override Output Folder": False}))
    refused(result, code=4)
    assert [k for k, _ in result[2] if k == "PHASE"] == []
    assert (project / "Output1" / "old.txt").exists()


# -- 7. An option followed by another option has no value ------------------------------------------

def test_option_followed_by_another_option_is_exit_2(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    params_path = str(tmp_path / "Parameters.txt")
    small().save(params_path)
    msg = refused(launch(exe, tmp_path, project, params_path=params_path,
                         args=["-params", params_path, "-project", "-seed", "5"]))
    assert "-project" in msg
    msg = refused(launch(exe, tmp_path, project, params_path=params_path,
                         args=["-params", "-project", str(project) + os.sep]))
    assert "-params" in msg
    assert no_results_anywhere(tmp_path) == []
    assert not (tmp_path / "-seed").exists()
