"""particula.runner without the program: a stand-in executable (this Python, which refuses the
program's options and exits 2) shows what the runner reports for a failed run."""
import os
import sys

from particula.params import Params
from particula.runner import OUTPUT_FILES, RunResult, run


def test_failed_run_in_a_reused_folder_is_not_reported_as_saved(tmp_path):
    # Release review A1: an earlier run's pack in the same save folder was reported as this
    # run's (saved True, results_path pointing at the old pack).
    out = tmp_path / "Output1"
    out.mkdir()
    for name in OUTPUT_FILES:
        (out / name).write_text("from an earlier run")
    r = run(sys.executable, Params.template(), str(tmp_path), timeout=60)
    assert r.exit_code not in (None, 0)
    assert not r.saved and not r.poured_saved
    assert [n for n in OUTPUT_FILES if (out / n).exists()] == []


def test_saved_needs_exit_code_0(tmp_path):
    (tmp_path / "Results.dat").write_text("x")
    (tmp_path / "Results_poured.dat").write_text("x")
    for code, saved in ((0, True), (3, False), (5, False), (None, False)):
        r = RunResult(code, code is None, 1.0, str(tmp_path), str(tmp_path), "")
        assert r.saved is saved
        assert r.poured_saved                       # a poured pack is valid even after exit 5
    assert RunResult(0, False, 1.0, str(tmp_path), str(tmp_path / "none"), "").saved is False


def test_window_tests_skip_without_a_display(monkeypatch):
    from conftest import no_window_reason
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "PARTICULA_NO_WINDOW"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert "no display" in no_window_reason()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert no_window_reason() is None
    monkeypatch.setenv("PARTICULA_NO_WINDOW", "1")
    assert no_window_reason() == "PARTICULA_NO_WINDOW=1"
    monkeypatch.setattr(sys, "platform", "win32")
    assert no_window_reason() == "PARTICULA_NO_WINDOW=1"
    monkeypatch.delenv("PARTICULA_NO_WINDOW")
    assert no_window_reason() is None


def test_one_job_worker_by_default_and_an_explicit_count_wins(tmp_path, monkeypatch):
    # The player starts one worker thread per logical core, and runs sharing a machine fight over
    # the cores: the runner asks for one worker unless told otherwise (same files, less wall time).
    import particula.runner as runner
    seen = []
    real = runner.subprocess.Popen

    def spy(args, **kw):
        seen.append(list(args))
        return real(args, **kw)
    monkeypatch.setattr(runner.subprocess, "Popen", spy)
    run(sys.executable, Params.template(), str(tmp_path / "a"), timeout=60)
    run(sys.executable, Params.template(), str(tmp_path / "b"), timeout=60, workers=3)
    run(sys.executable, Params.template(), str(tmp_path / "c"), timeout=60, workers=None)
    run(sys.executable, Params.template(), str(tmp_path / "d"), timeout=60, extra_args=["-job-worker-count", "8"])

    def count(args):
        return [args[i + 1] for i, a in enumerate(args) if a == "-job-worker-count"]
    assert [count(a) for a in seen] == [["1"], ["3"], [], ["8"]]


def test_real_path_drops_the_long_path_prefix_realpath_can_leave(tmp_path, monkeypatch):
    # Eight runs started at the same moment in new folders: realpath kept the Windows prefix for some
    # (another thread made the folder between its two looks), and the ':' check refused the folder.
    import particula.runner as runner
    if os.name != "nt":
        assert runner.real_path(str(tmp_path)) == os.path.realpath(str(tmp_path))
        return
    bs = chr(92)
    long = bs * 2 + "?" + bs
    plain = os.path.realpath(str(tmp_path / "new" / "run"))
    monkeypatch.setattr(runner.os.path, "realpath", lambda p: long + plain)
    assert runner.real_path(str(tmp_path / "new" / "run")) == plain
    assert runner.ambiguous_part(runner.real_path(str(tmp_path / "new" / "run"))) is None
    assert runner.real_path(long + plain) == long + plain            # given with the prefix: kept
    monkeypatch.setattr(runner.os.path, "realpath", lambda p: long + "UNC" + bs + "server" + bs + "share" + bs + "x")
    assert runner.real_path("anything") == bs * 2 + "server" + bs + "share" + bs + "x"
    monkeypatch.undo()
    r = run(sys.executable, Params.template(), str(tmp_path / "new" / "run"), timeout=60)
    assert r.exit_code not in (None, 0)                               # the stand-in program ran
