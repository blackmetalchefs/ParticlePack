"""Headless speed pass (BuildWorld.StartRun, OnValidate; RunState.FrameCost; docs/FANG_LAB_SPEC.md 2).

- Batch mode applies no frame-rate cap: one log line names the file's Target Frame Rate and says it is
  not applied. (No build applied the file's value in batch mode: before this pass the cap was set
  before the file was read, so every batch run ran at the scene's 30 whatever the file said, and a
  comparison of two Target Frame Rates could not differ. A window now applies the file's value.)
- Each batch frame advances the clock by exactly Time.maximumDeltaTime x Time Scale (Fixed Delta
  Time x Time Scale of simulated time, Time Scale physics steps on average), whatever the wall time
  per frame. That is what keeps results independent of the machine's load: lost-grain confirmation
  (ConfirmFrames) and the removal below y = -20 count frames. Checked from the FRAMECOST counts at
  Time Scale 5 (the template) and 2.5: steps = Time Scale x frames. The uncapped build without the
  fixed frame clock gave 1995 steps in 14911 frames at Time Scale 5 (fails here).
- The test option -frameCost only reads the clock: the same Results.dat with and without it, and one
  FRAMECOST line whose parts do not exceed the frame total.
"""
import os

import pytest

from particula.params import Params
from particula.runner import run


def go(exe, path, tfr=30, extra=None, n=150, kv=None, workers=1):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": n,
                                  "Container Scale": [4, 6, 4], "Tap Count": 2, "Target Frame Rate": tfr, **(kv or {})})
    r = run(exe, p, str(path), psd={"Mono": [(1.0, 1.0)]}, timeout=900, seed=4, extra_args=extra, workers=workers)
    assert r.exit_code == 0, r.log_text()[-1500:]
    return r, open(r.results_path, "rb").read()


def test_batch_mode_names_the_file_frame_rate_and_does_not_apply_it(exe, tmp_path):
    """Target Frame Rate 7 in the file: the batch log line names 7 (the file's value, read before the
    line) and says it is not applied."""
    r, _ = go(exe, tmp_path, 7, n=20)
    assert "Batch mode: Target Frame Rate = 7 is not applied" in r.log_text()


@pytest.mark.parametrize("time_scale", [5, 2.5])
def test_each_frame_advances_time_scale_steps_and_frame_cost_changes_nothing(exe, tmp_path, time_scale):
    """150 grains of d = 1 overfilling a 4 x 6 x 4 box with containment off (grains are lost, so the
    frame-counting lost-grain rule is in use), with and without -frameCost: the same Results.dat and
    LOST lines. FRAMECOST: steps = Time Scale x frames (within 5 steps: the frame the run ends in),
    every part of a frame within the frame total."""
    kv = {"Time Scale": time_scale}
    off = ["-testOptions", "-containmentOff"]
    plain_r, plain = go(exe, tmp_path / "plain", extra=off, kv=kv)
    r, timed = go(exe, tmp_path / "timed", extra=off + ["-frameCost"], kv=kv)
    assert plain == timed
    lost = [(e["name"], e["exit"]) for e in r.events("LOST")]
    assert lost and lost == [(e["name"], e["exit"]) for e in plain_r.events("LOST")]
    line = [ln for ln in r.log_text().splitlines() if ln.startswith("FRAMECOST")]
    assert len(line) == 1, line
    f = dict(kv.split("=", 1) for kv in line[0].split()[1:])
    total = float(f["frame_ms"])
    parts = sum(float(f[k]) for k in ("physics_ms", "containment_ms", "lostgrains_ms", "contactphysics_ms",
                                      "buildworld_step_ms", "buildworld_update_ms", "grain_update_ms"))
    assert int(f["frames"]) > 0 and abs(int(f["steps"]) - time_scale * int(f["frames"])) <= 5, f
    assert 0 < parts <= total * 1.01 + 50


def test_batch_run_uses_one_job_worker_unless_the_command_line_says(exe, tmp_path):
    """Without -job-worker-count a batch run limits the engine's job worker threads to 1 (JobWorkers.cs,
    before the scene loads) and logs it, with the option to change it; with -job-worker-count 4 it logs
    that count and leaves it. The worker count does not change results: Results.dat, Results_poured.dat
    and TapCurve.csv are byte-identical (150 grains, two sizes, 2 taps). The build before this had no
    such line. The runner itself asks for one worker (workers=1), so these runs pass workers=None to
    leave the choice to the program."""
    r, _ = go(exe, tmp_path / "default", n=20, workers=None)
    assert "Batch mode: job worker threads limited to 1 " in r.log_text()
    assert "-job-worker-count <n>" in r.log_text()
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 150,
                                  "Container Scale": [5, 14, 5], "Tap Count": 2, "Save Poured State": True})
    out = {}
    for name, extra in (("one", None), ("four", ["-job-worker-count", "4"])):
        rr = run(exe, p, str(tmp_path / name), psd={"Mono": [(0.6, 0.5), (1.0, 0.5)]}, timeout=900, seed=4, extra_args=extra,
                 workers=None)
        assert rr.exit_code == 0, rr.log_text()[-1500:]
        out[name] = [open(os.path.join(rr.save_folder, f), "rb").read() for f in ("Results.dat", "Results_poured.dat", "TapCurve.csv")]
        if extra:
            assert "Batch mode: job worker threads 4 (set by -job-worker-count)" in rr.log_text()
    assert out["one"] == out["four"]
