"""Command line, log lines and random seed of the lab build (docs/FANG_LAB_SPEC.md, sections 1, 3, 4).

Every test here fails on the 1.3 build: it has no -params/-project/-seed and writes no PARTICULA lines.
Grains that fall out of the container are a known 1.3 problem, so saved < requested is allowed.
"""
import os
import shutil

import pytest

from particula.params import Params
from particula.runner import run

SIZES = [(0.6, 0.25), (0.8, 0.25), (1.0, 0.25), (1.2, 0.25)]


def small(n=150, **values):
    return Params.template().update({"Grain Count Goal": n, **values})


def grains(result):
    """{name: diameter} and the names in spawn order (one bed, one group: I<n> is the spawn number)."""
    with open(result.results_path) as fh:
        rows = [line.split() for line in fh.read().splitlines()[1:]]
    sizes = {r[0]: round(float(r[7]), 4) for r in rows}   # 0.8 can be saved as 0.7999999
    order = sorted(sizes, key=lambda name: int(name.split("-I")[1]))
    return sizes, order


def test_params_and_project_options_and_log_lines(exe, tmp_path):
    # Project Folder Path points nowhere: only -project makes the PSD and save folders resolve
    p = small(150, **{"Project Folder Path": str(tmp_path / "no" / "such" / "folder") + "/"})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=5)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert r.saved
    kinds = [k for k, _ in r.log_events]
    assert kinds[0] == "START" and kinds[-2:] == ["SAVED", "DONE"]
    start = r.events("START")[0]
    assert start["version"] == "1.4-fl"
    assert start["seed"] == "5"
    assert os.path.normcase(os.path.abspath(start["params"])) == os.path.normcase(str(tmp_path / "Parameters.txt"))
    saved = r.events("SAVED")[0]
    assert saved["state"] == "final"
    assert int(saved["requested"]) == 150
    assert int(saved["grains"]) + int(saved["lost"]) == 150
    assert os.path.normcase(os.path.abspath(saved["folder"])) == os.path.normcase(r.save_folder)
    assert r.events("DONE") == [{"code": "0"}]


def copy_of_build(exe, dest):
    """Copy the folder holding the program to dest and return the copy's program path. Skips the
    test when the folder is too large to copy or the copy fails, so the build under test is never
    written into."""
    folder = os.path.dirname(os.path.abspath(exe))
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, files in os.walk(folder) for f in files)
    if size > 2 * 1024 ** 3:
        pytest.skip(f"the build folder {folder} holds {size / 1024 ** 3:.1f} GB; not copied")
    try:
        shutil.copytree(folder, dest)
    except OSError as exc:
        pytest.skip(f"could not copy the build folder {folder}: {exc}")
    return os.path.join(dest, os.path.basename(exe))


def test_without_params_reads_data_folder_parameters(exe, tmp_path):
    # legacy=True: the file goes to <exe name without extension>_Data/Parameters.txt (the same
    # rule for Particula.exe and Particula.x86_64) and no -params is passed. The runner writes that
    # file into the build, so the test runs a copy of the build, never the build under test.
    copy = copy_of_build(exe, str(tmp_path / "build"))
    r = run(copy, small(120), str(tmp_path / "work"), psd={"Mono": [(1.0, 1.0)]}, timeout=240, legacy=True)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    start = r.events("START")[0]
    assert start["params"].replace("\\", "/").endswith("_Data/Parameters.txt")
    assert r.saved


def test_same_seed_repeats_sizes_and_order(exe, tmp_path):
    runs = []
    for i in range(2):
        r = run(exe, small(200, **{"Bed 1 Grain 1 PDF": "Mix"}), str(tmp_path / f"run{i}"),
                psd={"Mix": SIZES}, timeout=240, seed=1234)
        assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
        assert r.events("START")[0]["seed"] == "1234"
        runs.append(grains(r))
    (a, order_a), (b, _) = runs
    common = [n for n in order_a if n in b]
    assert len(common) >= 150
    # I<n> is the spawn number, so equal diameters per name = the same sizes in the same spawn order
    assert [a[n] for n in common] == [b[n] for n in common]
    assert len(set(a.values())) > 1                             # the PSD really has several sizes


def test_different_seeds_give_different_sizes(exe, tmp_path):
    runs = []
    for i, seed in enumerate((1, 2)):
        r = run(exe, small(200, **{"Bed 1 Grain 1 PDF": "Mix"}), str(tmp_path / f"run{i}"),
                psd={"Mix": SIZES}, timeout=240, seed=seed)
        assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
        assert r.events("START")[0]["seed"] == str(seed)
        runs.append(grains(r))
    (a, _), (b, _) = runs
    common = sorted(set(a) & set(b), key=lambda name: int(name.split("-I")[1]))
    assert [a[n] for n in common] != [b[n] for n in common]


def test_random_seed_key_and_zero_picks_a_seed(exe, tmp_path):
    r = run(exe, small(100, **{"Random Seed": 77}), str(tmp_path / "fixed"), psd={"Mono": [(1.0, 1.0)]}, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert r.events("START")[0]["seed"] == "77"

    r = run(exe, small(100, **{"Random Seed": 0}), str(tmp_path / "zero"), psd={"Mono": [(1.0, 1.0)]}, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert int(r.events("START")[0]["seed"]) != 0


def test_seed_option_overrides_file(exe, tmp_path):
    r = run(exe, small(100, **{"Random Seed": 77}), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=240, seed=99)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert r.events("START")[0]["seed"] == "99"
