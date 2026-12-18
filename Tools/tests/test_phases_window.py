"""The same parameter file and seed give the same run with and without a window
(docs/FANG_LAB_SPEC.md, section 1: "The program must behave the same with and without
-batchmode -nographics").

Everything that moves grains or the container runs once per physics step, so the frame rate
(30 per second in batch mode, the screen's rate in a window) does not change the run. The
windowed run opens a small window for about half a minute; it needs a desktop session and is
skipped without a display or with PARTICULA_NO_WINDOW=1 (conftest.no_window_reason).
"""
import json
import os
import subprocess

import pytest

from particula import density as dn
from particula.params import Params
from particula.results import load_pack
from particula.runner import parse_events, run, write_psd

MONO = {"Mono": [(1.0, 1.0)]}
TIMEOUT = 300


def tapped(n=250):
    return Params.template().update({"Grain Count Goal": n, "Estimated Porosity": 0.55,
                                     "Tap Count": 10, "Tap Height": 0.5, "Tap Rate": 1})


def windowed(exe, params, workdir, seed):
    """Run with a window (the runner always adds -batchmode -nographics)."""
    os.makedirs(workdir, exist_ok=True)
    write_psd(os.path.join(workdir, "PDFs"), "Mono", MONO["Mono"])
    log = os.path.join(workdir, "run.log")
    args = [exe, "-logFile", log, "-params", params.save(os.path.join(workdir, "Parameters.txt")),
            "-project", workdir + os.sep, "-seed", str(seed),
            "-screen-fullscreen", "0", "-screen-width", "480", "-screen-height", "360"]
    proc = subprocess.Popen(args, cwd=workdir)
    try:
        code = proc.wait(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code = None
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    assert code == 0, text[-3000:]
    return parse_events(text), os.path.join(workdir, "Output1")


def phase_times(events):
    return [(f["name"], float(f["t"])) for kind, f in events if kind == "PHASE"]


def fraction(folder):
    return dn.whole_pack(load_pack(os.path.join(folder, "Results.dat"), quiet=True).inside()).fraction


def test_window_and_batch_runs_agree(exe, window, tmp_path):
    p = tapped()
    batch = run(exe, p, str(tmp_path / "batch"), psd=MONO, timeout=TIMEOUT, seed=31)
    assert not batch.timed_out and batch.exit_code == 0, batch.log_text()[-3000:]
    other_seed = run(exe, p, str(tmp_path / "batch2"), psd=MONO, timeout=TIMEOUT, seed=32)
    assert not other_seed.timed_out and other_seed.exit_code == 0, other_seed.log_text()[-3000:]
    events, window_folder = windowed(exe, p, str(tmp_path / "window"), 31)

    names = ["deposit", "settle", "tap", "settle2", "save"]
    in_batch, in_window = phase_times(batch.log_events), phase_times(events)
    assert [n for n, _ in in_batch] == names
    assert [n for n, _ in in_window] == names
    # Phase start times in simulated seconds. Deposit and tap lengths are fixed by the parameters;
    # the settle lengths come from the physics. 0.05 s (five steps) allows for grains that fell out
    # being destroyed a frame earlier or later (GrainOperations does that once per frame).
    for (name, t_batch), (_, t_window) in zip(in_batch, in_window):
        assert t_window == pytest.approx(t_batch, abs=0.05), (name, in_batch, in_window)

    info_batch = json.load(open(batch.run_info_path, encoding="utf-8"))
    info_window = json.load(open(os.path.join(window_folder, "RunInfo.json"), encoding="utf-8"))
    assert info_window["settled"] == info_batch["settled"]
    assert [p["name"] for p in info_window["phases"]] == names

    # Tapped density: window and batch with the same seed agree within the spread between seeds
    phi_batch, phi_window, phi_other = fraction(batch.save_folder), fraction(window_folder), fraction(other_seed.save_folder)
    spread = abs(phi_batch - phi_other)
    assert abs(phi_window - phi_batch) <= max(spread, 1e-3), (phi_batch, phi_window, phi_other)
