"""Exit codes and the parameter and PSD file rules (docs/FANG_LAB_SPEC.md, sections 2, 4 and 7).

On the 1.3 build these runs either succeed when they should fail, or hang with the window open
until the time limit, so every test here fails there.
"""
import math
import os
import subprocess

from particula.params import Params
from particula.runner import parse_events, run

ERROR_TIMEOUT = 90   # an error must end the run long before this


def small(n=100, **values):
    return Params.template().update({"Grain Count Goal": n, **values})


def error(result):
    assert not result.timed_out, "the program stayed open: " + result.log_text()[-2000:]
    errors = result.events("ERROR")
    assert len(errors) == 1, result.log_text()[-2000:]
    assert errors[0]["code"] == str(result.exit_code)
    return result.exit_code, errors[0]["msg"]


def run_raw(exe, workdir, params_bytes=None, psd_bytes=None, params_path=None):
    """Run with the parameter file and PSD file written byte for byte (the runner rewrites them)."""
    os.makedirs(workdir, exist_ok=True)
    if psd_bytes is not None:
        os.makedirs(os.path.join(workdir, "PDFs"), exist_ok=True)
        with open(os.path.join(workdir, "PDFs", "Mono.txt"), "wb") as fh:
            fh.write(psd_bytes)
    if params_path is None:
        params_path = os.path.join(workdir, "Parameters.txt")
        with open(params_path, "wb") as fh:
            fh.write(params_bytes)
    log = os.path.join(workdir, "run.log")
    args = [exe, "-batchmode", "-nographics", "-logFile", log, "-params", params_path, "-project", workdir + os.sep]
    proc = subprocess.Popen(args, cwd=workdir)
    try:
        code, timed_out = proc.wait(timeout=240), False
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
        code, timed_out = None, True
    text = open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else ""
    return code, timed_out, parse_events(text), text


MONO = {"Mono": [(1.0, 1.0)]}


# -- parameter file: exit 2 ----------------------------------------------------------------------

def test_duplicate_key_names_both_lines(exe, tmp_path):
    p = small()
    p.lines.append("Grain Count Goal = 120")
    lines = p.duplicates()["Grain Count Goal"]
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2
    assert "Grain Count Goal" in msg and str(lines[0]) in msg and str(lines[1]) in msg


def test_unknown_key(exe, tmp_path):
    r = run(exe, small(**{"Grain Cuont Goal": 5}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Grain Cuont Goal" in msg


def test_missing_key_is_named(exe, tmp_path):
    r = run(exe, small().remove("Bounce Threshold"), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Bounce Threshold" in msg


def test_value_that_does_not_parse(exe, tmp_path):
    r = run(exe, small(**{"Sleep Threshold": "fast"}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Sleep Threshold" in msg and "fast" in msg


def test_more_beds_than_sections(exe, tmp_path):
    r = run(exe, small(**{"Number of Beds": 2}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Bed 2" in msg


def test_more_grain_groups_than_sections(exe, tmp_path):
    r = run(exe, small(**{"Bed 1 Number of Grains": 2}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 2 and "Bed 1 Grain 2" in msg


def test_missing_parameter_file(exe, tmp_path):
    missing = str(tmp_path / "nothing_here.txt")
    code, timed_out, events, text = run_raw(exe, str(tmp_path), params_path=missing)
    assert not timed_out and code == 2, text[-2000:]
    assert [k for k, _ in events] == ["ERROR"]
    assert "nothing_here.txt" in events[0][1]["msg"]


def test_byte_order_mark_and_crlf_are_accepted(exe, tmp_path):
    text = small().text().replace("\n", "\r\n")
    code, timed_out, events, log = run_raw(exe, str(tmp_path), params_bytes=b"\xef\xbb\xbf" + text.encode(),
                                           psd_bytes=b"1.0,1.0\n")
    assert not timed_out and code == 0, log[-2000:]
    assert [k for k, _ in events][-1] == "DONE"


def test_every_new_key_is_known(exe, tmp_path):
    new_keys = {
        "Random Seed": 3, "Settle Max Time": 30, "Settle Speed Threshold": 0.02, "Settle Hold Time": 1,
        "Max Run Time": 0, "Save Poured State": False,
        "Tap Count": 0, "Tap Height": 0.1, "Tap Rate": 2, "Shake After Deposition": False,
        "Shake Duration": 0, "Lid During Agitation": True,
    }
    r = run(exe, small(**new_keys), str(tmp_path), psd=MONO, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    assert r.events("START")[0]["seed"] == "3"
    assert r.saved and os.path.isfile(r.run_info_path)


# -- PSD file: exit 3 ----------------------------------------------------------------------------

def test_missing_psd_file(exe, tmp_path):
    r = run(exe, small(**{"Bed 1 Grain 1 PDF": "NoSuchPsd"}), str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 3 and "NoSuchPsd.txt" in msg


def test_psd_row_that_does_not_parse_names_file_and_line(exe, tmp_path):
    code, timed_out, events, log = run_raw(exe, str(tmp_path), params_bytes=small().text().encode(),
                                           psd_bytes=b"1.0,0.5\n\n1.2;0.5\n")
    assert not timed_out and code == 3, log[-2000:]
    msg = dict(events)["ERROR"]["msg"]
    assert "Mono.txt" in msg and "line 3" in msg


def test_psd_without_positive_proportion(exe, tmp_path):
    r = run(exe, small(), str(tmp_path), psd={"Mono": [(1.0, 0.0)]}, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 3 and "Mono.txt" in msg


def test_psd_with_bom_blank_lines_and_crlf(exe, tmp_path):
    psd = b"\xef\xbb\xbf0.8,0.5\r\n\r\n1.0,0.5\r\n\r\n"
    code, timed_out, events, log = run_raw(exe, str(tmp_path), params_bytes=small().text().encode(), psd_bytes=psd)
    assert not timed_out and code == 0, log[-2000:]
    with open(tmp_path / "Output1" / "Results.dat") as fh:
        sizes = {round(float(line.split()[7]), 4) for line in fh.read().splitlines()[1:]}
    assert sizes == {0.8, 1.0}


def saved_sizes(folder):
    with open(os.path.join(folder, "Output1", "Results.dat")) as fh:
        # rounded: the saved scale of a 0.8 grain can read 0.7999999 (float noise, as in 1.3)
        return {r[0]: round(float(r[7]), 4) for r in (line.split() for line in fh.read().splitlines()[1:])}


def test_messy_psd_gives_same_sizes_as_clean_psd(exe, tmp_path):
    # 1.3: the "\r" blank line crashes the reader, and the last row was never normalised
    clean = b"0.6,0.2\n0.8,0.3\n1.0,0.5"
    messy = b"0.6,0.2\r\n\r\n0.8,0.3\r\n   \r\n1.0,0.5\r\n\r\n"
    sizes = []
    for name, psd in (("clean", clean), ("messy", messy)):
        folder = str(tmp_path / name)
        p = small(150, **{"Random Seed": 2024}).text().encode()
        code, timed_out, events, log = run_raw(exe, folder, params_bytes=p, psd_bytes=psd)
        assert not timed_out and code == 0, log[-2000:]
        sizes.append(saved_sizes(folder))
    a, b = sizes
    common = set(a) & set(b)
    assert len(common) >= 100
    assert {n: a[n] for n in common} == {n: b[n] for n in common}
    assert set(a.values()) == {0.6, 0.8, 1.0}


def test_volume_proportion_gives_finite_positive_sizes(exe, tmp_path):
    # 1.3: the (0,0) row from the final newline gives 1/0^3 * 0 = NaN in every row
    p = small(150, **{"Use Volume Proportion": True, "Bed 1 Grain 1 PDF": "Mix"})
    r = run(exe, p, str(tmp_path), psd={"Mix": [(0.6, 0.3), (1.0, 0.7)]}, timeout=240)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    sizes = list(saved_sizes(str(tmp_path)).values())
    assert len(sizes) >= 100
    assert all(math.isfinite(d) and d > 0 for d in sizes)
    assert set(sizes) <= {0.6, 1.0}


# -- other errors: exit 4 and 5------------------------------------------------------------------

def test_save_folder_in_use_is_exit_4(exe, tmp_path):
    (tmp_path / "Output1").mkdir()
    (tmp_path / "Output1" / "keep.txt").write_text("not ours")
    r = run(exe, small(**{"Override Output Folder": False}), str(tmp_path), psd=MONO, timeout=240)
    code, msg = error(r)
    assert code == 4 and "Output1" in msg
    assert (tmp_path / "Output1" / "keep.txt").exists()


def test_max_run_time_is_exit_5(exe, tmp_path):
    # 300 grains at 2 per simulated second take about a minute; the cap is 5 s
    p = small(300, **{"Deposition Rate Per Sec": 2, "Max Run Time": 5})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=ERROR_TIMEOUT)
    code, msg = error(r)
    assert code == 5 and "Max Run Time" in msg
    assert r.seconds < 60
