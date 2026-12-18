"""Second pre-release review: names that Windows reads differently from their text, folders compared
on disk, the order of checks and save-folder preparation, links inside the save folder, the project
folder itself, and the program's own folders (docs/FANG_LAB_SPEC.md, sections 1 and 2).

Every run happens inside pytest's temporary folder, with the project at <tmp>/outer/proj and
sentinels beside and inside it (test_release_paths.layout).

Before the fix: `Save Folder Name = PDFs.` passed the check and emptied PDFs; `PDFSFO~1` (the 8.3
name of the PSD folder) emptied it; `Out.` deleted the parameter file in `Out` and exited 0; a
`-project` that did not exist was created; four exit-2 checks and every exit-3 check ran after the
save folder had been emptied; a junction inside the save folder was exit 4 after the files beside
it had been deleted; with the program's own folder as the project, `Save Folder Name =
Particula_Data` deleted the program's files.
"""
import os
import shutil
import string
import subprocess
import sys

import pytest

from test_release_paths import RUN_TIMEOUT, launch, layout, refused, small, tree

WINDOWS = sys.platform == "win32"


def assert_untouched(tmp_path, before, sentinels):
    for s in sentinels:
        assert os.path.exists(s), f"{s} was deleted"
    after = tree(tmp_path)
    removed = before - after
    created = {p for p in after - before if not p.startswith(("logs", "cfg"))}
    assert removed == set(), f"removed {removed}"
    assert created == set(), f"created {created}"


# -- Names Windows would read differently (rule: trailing dot or space, '~' and a digit) -----------

def test_trailing_dot_save_folder_does_not_empty_the_psd_folder(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{"Save Folder Name": "PDFs."})))
    assert "Save Folder Name" in msg and "dot" in msg
    assert_untouched(tmp_path, before, sentinels)


def test_short_name_save_folder_does_not_empty_the_psd_folder(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "PDFs").rename(project / "PDFsFolderLongName")
    psd = project / "PDFsFolderLongName" / "Mono.txt"
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{"PDF Folder Name": "PDFsFolderLongName",
                                                          "Save Folder Name": "PDFSFO~1"})))
    assert "Save Folder Name" in msg and "~" in msg
    assert psd.exists()
    assert_untouched(tmp_path, before, [s for s in sentinels if s.exists()] + [psd])


def test_trailing_dot_save_folder_does_not_delete_the_parameter_file(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "Out").mkdir()
    params_path = str(project / "Out" / "Parameters.txt")
    small(**{"Save Folder Name": "Out."}).save(params_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, None, params_path=params_path))
    assert "Save Folder Name" in msg
    assert os.path.exists(params_path)
    assert_untouched(tmp_path, before, sentinels)


@pytest.mark.parametrize("key, value", [
    ("PDF Folder Name", "PDFs."),
    ("Bed 1 Grain 1 PDF", "Mono."),
    ("Save Folder Name", "Runs/a./b"),
    ("Save Folder Name", "Out /b"),
    ("Save Folder Name", "Run~2"),
    ("Save Folder Name", "PDFs::$INDEX_ALLOCATION"),     # an NTFS stream naming the folder PDFs
])
def test_ambiguous_name_parts_are_exit_2(exe, tmp_path, key, value):
    if ":" in value and not WINDOWS:
        pytest.skip("':' is an ordinary character outside Windows")
    outer, project, sentinels = layout(tmp_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{key: value})))
    assert key in msg
    assert_untouched(tmp_path, before, sentinels)


def test_ambiguous_project_path_is_exit_2(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    params_path = str(tmp_path / "Parameters.txt")
    small().save(params_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, params_path=params_path,
                         args=["-params", params_path, "-project", str(project) + "." + os.sep]))
    assert "Project Folder Path" in msg
    assert_untouched(tmp_path, before, sentinels)


# -- Folders compared by what they are on disk (Windows: a short name that passes the name rule) ---

def _set_short_name(path, short):
    if not WINDOWS:
        pytest.skip("8.3 short names exist only on Windows")
    r = subprocess.run(["fsutil", "file", "setshortname", str(path), short], capture_output=True)
    if r.returncode != 0:
        pytest.skip("cannot set a short name here: " + r.stdout.decode(errors="replace") + r.stderr.decode(errors="replace"))


def test_custom_short_name_of_the_psd_folder_is_found_on_disk(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "PDFs").rename(project / "PDFsFolderLongName")
    psd = project / "PDFsFolderLongName" / "Mono.txt"
    _set_short_name(project / "PDFsFolderLongName", "PSDSHRT")
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small(**{"PDF Folder Name": "PDFsFolderLongName",
                                                          "Save Folder Name": "PSDSHRT"})))
    assert "PSD folder" in msg
    assert psd.exists()
    assert_untouched(tmp_path, before, [s for s in sentinels if s.exists()] + [psd])


def test_custom_short_name_of_the_parameter_folder_is_found_on_disk(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    (project / "OutFolderLongName").mkdir()
    _set_short_name(project / "OutFolderLongName", "OUTSHRT")
    params_path = str(project / "OutFolderLongName" / "Parameters.txt")
    small(**{"Save Folder Name": "OUTSHRT"}).save(params_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, None, params_path=params_path))
    assert "parameter file" in msg
    assert os.path.exists(params_path)
    assert_untouched(tmp_path, before, sentinels)


def test_project_reached_through_a_link_still_protects_the_parameter_file(exe, tmp_path):
    """-project names the project through a link above it; the parameter file is named by its real
    path. The strings differ, the folders are the same: the parameter file must survive."""
    outer, project, sentinels = layout(tmp_path)
    (project / "Out").mkdir()
    params_path = str(project / "Out" / "Parameters.txt")
    small(**{"Save Folder Name": "Out"}).save(params_path)
    alias = tmp_path / "alias"
    _link(alias, outer)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, params_path=params_path,
                         args=["-params", params_path, "-project", str(alias / "proj") + os.sep]))
    assert "parameter file" in msg
    assert os.path.exists(params_path)
    assert_untouched(tmp_path, before, sentinels)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="names differ only by case on Linux")
def test_linux_save_folder_differing_from_the_psd_folder_by_case_runs(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    code, timed_out, events, text = launch(exe, tmp_path, project, small(**{"Save Folder Name": "pdfs"}), timeout=RUN_TIMEOUT)
    assert not timed_out and code == 0, text[-2000:]
    assert (project / "pdfs" / "Results.dat").exists() and (project / "PDFs" / "Mono.txt").exists()


# -- Every check before the save folder is touched --------------------------------------------------

def _two_grain_groups(p):
    """Bed 1 with two grain groups of proportion 0.5 each: Grain Count Goal = 1 rounds to 0 grains."""
    for _, key, value in list(p.items()):
        if key.startswith("Bed 1 Grain 1 "):
            p.set("Bed 1 Grain 2 " + key[len("Bed 1 Grain 1 "):], value)
    return p.update({"Bed 1 Number of Grains": 2, "Bed 1 Grain 1 Proportion": 0.5,
                     "Bed 1 Grain 2 Proportion": 0.5, "Grain Count Goal": 1})


@pytest.mark.parametrize("case", ["grain size", "zero grains", "test option", "psd missing"])
def test_refused_run_leaves_the_save_folder_as_it_was(exe, tmp_path, case):
    outer, project, sentinels = layout(tmp_path)
    out = project / "Output1"
    out.mkdir()
    (out / "Results.dat").write_text("earlier run")
    (out / "RunInfo.json").write_text("{}")
    sentinels += [out / "Results.dat", out / "RunInfo.json"]
    args = None
    code = 2
    if case == "grain size":
        p = small(**{"Bed 1 Grain 1 PDF Offset": -5})
    elif case == "zero grains":
        p = _two_grain_groups(small())
    elif case == "test option":
        p = small()
        params_path = str(tmp_path / "Parameters.txt")
        p.save(params_path)
        args = ["-params", params_path, "-project", str(project) + os.sep, "-wallDiag", "0.5"]
    else:
        p, code = small(**{"Bed 1 Grain 1 PDF": "Missing"}), 3
    before = tree(tmp_path)
    if args is not None:
        refused(launch(exe, tmp_path, project, params_path=params_path, args=args), code=code)
    else:
        refused(launch(exe, tmp_path, project, p), code=code)
    assert (out / "Results.dat").read_text() == "earlier run"
    assert_untouched(tmp_path, before, sentinels)


# -- A link inside the save folder ------------------------------------------------------------------

def _link(link, target):
    if WINDOWS:
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("cannot make a junction here")
    else:
        os.symlink(str(target), str(link), target_is_directory=True)


def test_link_inside_the_save_folder_is_exit_4_before_anything_is_deleted(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    (target / "sentinel.txt").write_text("behind the link")
    out = project / "Output1"
    (out / "sub").mkdir(parents=True)
    (out / "old.txt").write_text("earlier work")
    _link(out / "sub" / "Link", target)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, project, small()), code=4)
    assert "Link" in msg and "by hand" in msg
    assert (out / "old.txt").exists() and (out / "sub" / "Link").exists()
    assert (target / "sentinel.txt").exists()
    assert_untouched(tmp_path, before, sentinels)


# -- The project folder -----------------------------------------------------------------------------

def test_missing_project_folder_is_exit_2_and_nothing_is_created(exe, tmp_path):
    outer, project, sentinels = layout(tmp_path)
    before = tree(tmp_path)
    msg = refused(launch(exe, tmp_path, outer / "missing", small()))
    assert "Project Folder Path" in msg and "does not exist" in msg
    assert not (outer / "missing").exists()
    assert_untouched(tmp_path, before, sentinels)


def test_drive_root_project_folder_is_exit_2(exe, tmp_path):
    """A drive root as the project folder, made safely with subst (a drive letter for a folder in
    the temporary folder)."""
    if not WINDOWS:
        pytest.skip("drive roots are a Windows thing; the file-system root is not tested")
    outer, project, sentinels = layout(tmp_path)
    used = {d[0].upper() for d in os.listdrives()} if hasattr(os, "listdrives") else set()
    free = [c for c in "PQRSTUVWXYZ" if c not in used and not os.path.exists(c + ":\\")]
    if not free:
        pytest.skip("no free drive letter")
    drive = free[-1] + ":"
    if subprocess.run(["subst", drive, str(project)], capture_output=True).returncode != 0:
        pytest.skip("subst failed")
    try:
        before = tree(tmp_path)
        msg = refused(launch(exe, tmp_path, drive + "\\", small()))
        assert "Project Folder Path" in msg and "root" in msg
        assert_untouched(tmp_path, before, sentinels)
    finally:
        subprocess.run(["subst", drive, "/D"], capture_output=True)


# -- The program's own folders ----------------------------------------------------------------------

def test_save_folder_may_not_be_the_programs_data_folder(exe, tmp_path):
    """On a copy of the program: with its folder as the project, Save Folder Name = <name>_Data
    would delete the program's files."""
    copy = tmp_path / "outer" / "program"
    shutil.copytree(os.path.dirname(os.path.abspath(exe)), copy)
    exe_copy = str(copy / os.path.basename(exe))
    data = os.path.splitext(os.path.basename(exe))[0] + "_Data"
    params_path = str(tmp_path / "Parameters.txt")
    small(**{"Save Folder Name": data}).save(params_path)
    before = tree(tmp_path)
    msg = refused(launch(exe_copy, tmp_path, copy, params_path=params_path,
                         args=["-params", params_path, "-project", str(copy) + os.sep]))
    assert "program" in msg
    assert_untouched(tmp_path, before, [])
