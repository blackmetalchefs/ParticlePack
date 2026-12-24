"""Tests for the rules added in the final review of the card tools: contained paths, hard limits,
names, the tap rate, empty powders, values read back from the parameter file, the console, error
exits and stopping runs. All powders and files are made up. Expected values are worked out by hand
in the comments."""
import io
import json
import math
import os
import subprocess
import sys
import threading
import time

import numpy as np
import pytest

from particula import card as C
from particula import runner
from particula import shapes as SH
from particula.library import Library, LibraryError
from particula.tomlio import dumps_key, dumps_value, loads_toml


def powder_file(folder, name, diameters, density):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".toml"), "w", encoding="utf-8") as fh:
        fh.write(f'name = "{name}"\nmaterial = "made up"\ndensity_g_cm3 = {density}\ndensity_source = "made up"\n'
                 f'size_source = "made up"\ndate = "2026-01-01"\n[size]\ndiameters_um = {list(diameters)}\n')


def card_file(folder, body, name="c.toml"):
    p = os.path.join(str(folder), name)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(body)
    return p


@pytest.fixture
def lib(tmp_path):
    d = str(tmp_path / "lib")
    powder_file(d, "coarse", [40.0], 8.0)
    powder_file(d, "fine", [20.0], 4.0)
    return d


MONO = 'library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 100\n[run]\nmode = "pour+tap"\n'
DIAMS = "Diameter (um)\n38\n40\n42\n"


def file_card(tmp_path, file_line, extra=""):
    return card_file(tmp_path, f'[[powder]]\n{file_line}\ndensity_g_cm3 = 4.4\nweight_percent = 100\n{extra}'
                               '[run]\nmode = "pour"\ngrains = 200\n')


# --- 2: files a card names stay inside its folder or the --library folder -----------------------
def test_a_file_outside_the_card_folder_is_refused_unless_allowed(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "d.csv").write_text(DIAMS, encoding="utf-8")
    cards = tmp_path / "cards"
    cards.mkdir()
    (cards / "d.csv").write_text(DIAMS, encoding="utf-8")
    assert C.read_card(file_card(cards, 'file = "d.csv"')).powders[0].size.diameters_um.tolist() == [38, 40, 42]
    out = file_card(cards, 'file = "../secret/d.csv"')
    with pytest.raises(C.CardError, match="outside the card's folder.*--allow-outside"):
        C.read_card(out)
    absolute = file_card(cards, f'file = {json.dumps(str(tmp_path / "secret" / "d.csv"))}')
    with pytest.raises(C.CardError, match="outside the card's folder"):
        C.read_card(absolute)
    assert len(C.read_card(out, allow_outside=True).powders) == 1
    # inside the --library folder is allowed too
    assert len(C.read_card(out, library=str(tmp_path / "secret")).powders) == 1


def test_a_shape_file_outside_is_refused_and_its_content_is_never_printed(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "pts.csv").write_text("password = hunter2\n", encoding="utf-8")
    cards = tmp_path / "cards"
    cards.mkdir()
    (cards / "d.csv").write_text(DIAMS, encoding="utf-8")
    (cards / "pts.csv").write_text("x,y,z\npassword = hunter2\n", encoding="utf-8")
    shape = 'shape = "polyhedron"\nshape_file = "{}"\n'
    with pytest.raises(C.CardError, match="outside the card's folder"):
        C.read_card(file_card(cards, 'file = "d.csv"', shape.format("../secret/pts.csv")))
    with pytest.raises(C.CardError) as e:
        C.read_card(file_card(cards, 'file = "d.csv"', shape.format("pts.csv")))
    assert "line 2" in str(e.value) and "hunter2" not in str(e.value)
    with pytest.raises(C.CardError) as e:
        C.read_card(file_card(cards, 'file = "d.csv"', shape.format("../secret/pts.csv")), allow_outside=True)
    assert "hunter2" not in str(e.value)


def test_network_paths_are_refused_before_the_file_system_is_touched(tmp_path, monkeypatch):
    card = file_card(tmp_path, 'file = "//127.0.0.1/share/x.csv"')
    touched = []
    for name in ("isfile", "exists", "realpath", "isdir"):
        real = getattr(os.path, name)
        monkeypatch.setattr(os.path, name, lambda p, *a, _r=real, **k: (touched.append(str(p)) if "127.0.0.1" in str(p)
                                                                         else None) or _r(p, *a, **k))
    with pytest.raises(C.CardError, match="network .UNC. or device path"):
        C.read_card(card)
    with pytest.raises(C.CardError, match="network"):
        C.read_card(file_card(tmp_path, 'file = "\\\\\\\\.\\\\NUL"', ), )
    assert touched == []
    assert C.is_network_or_device_path("\\\\?\\C:\\x") and not C.is_network_or_device_path("C:/x")


def test_allow_outside_is_a_command_line_switch_only(tmp_path, capsys):
    from particula.__main__ import main
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "d.csv").write_text(DIAMS, encoding="utf-8")
    (tmp_path / "cards").mkdir()
    out = file_card(tmp_path / "cards", 'file = "../secret/d.csv"')
    assert main(["card", "check", out]) == 2
    assert main(["card", "check", out, "--allow-outside"]) == 0
    with pytest.raises(C.CardError, match="unknown key 'allow_outside'"):
        C.read_card(card_file(tmp_path / "cards", open(out).read().replace("[run]", "[run]\nallow_outside = true"), "a.toml"))
    capsys.readouterr()


def test_library_size_and_shape_files_are_bare_names(tmp_path):
    lib = tmp_path / "L"
    lib.mkdir()
    (tmp_path / "x.csv").write_text(DIAMS, encoding="utf-8")
    (lib / "ok.csv").write_text(DIAMS, encoding="utf-8")
    head = 'material = "m"\ndensity_g_cm3 = 4\ndensity_source = "s"\nsize_source = "s"\ndate = "2026-01-01"\n'
    for name, line in (("up", 'size_file = "../x.csv"'), ("sub", 'size_file = "sub/ok.csv"'),
                       ("drive", 'size_file = "C:ok.csv"'), ("num", "size_file = 5"),
                       ("sha", 'size_file = "ok.csv"\nsha256 = 5'),
                       ("shp", 'size_file = "ok.csv"\nshape = "clump"\nshape_file = "../x.csv"'),
                       ("good", 'size_file = "ok.csv"')):
        (lib / f"{name}.toml").write_text(f'name = "{name}"\n{head}{line}\n', encoding="utf-8")
    probs = Library(str(lib)).check()
    # one problem per bad entry, the check goes on past each; the good entry has none
    assert len(probs) == 6 and not any("good" in p for p in probs)
    joined = "\n".join(probs)
    assert joined.count("bare file name") == 4 and "size_file must be a file name" in joined
    assert "sha256 must be the 64 hexadecimal digits" in joined


# --- 12: hard limits ------------------------------------------------------------------------------
@pytest.mark.parametrize("line,limit", [("grains = 50001", "50000 grains"), ("max_grains = 50001", "50000 grains"),
                                        ("seeds = 21", "limit of 20"), ("timeout_minutes = 2881", "2880 minutes"),
                                        ("parallel = 9", "limit of 8 runs at once")])
def test_hard_limits_are_refused_by_card_check(tmp_path, lib, line, limit):
    with pytest.raises(C.CardError, match=limit):
        C.read_card(card_file(tmp_path, MONO + line + "\n"))
    ok = line.replace("50001", "50000").replace("21", "20").replace("2881", "2880").replace("9", "8")
    if "parallel" not in line:
        C.read_card(card_file(tmp_path, MONO + ok + "\n", "ok.toml"))


def test_parallel_never_exceeds_the_cores(tmp_path, lib, monkeypatch):
    monkeypatch.setattr(C.os, "cpu_count", lambda: 2)
    with pytest.raises(C.CardError, match="more than the 2 logical cores"):
        C.read_card(card_file(tmp_path, MONO + "parallel = 3\n"))
    assert C.read_card(card_file(tmp_path, MONO + "parallel = 2\n", "b.toml")).run["parallel"] == 2
    with pytest.raises(C.CardError, match="--parallel = 3 is more than the 2"):
        C.check_parallel(3, "--parallel")


# --- 13: a console that cannot show every character ------------------------------------------
def test_greek_letters_on_a_cp1252_console(tmp_path, lib, monkeypatch):
    from particula.__main__ import main
    card = card_file(tmp_path, 'title = "\u03b1-alloy \u2264 45 \u03bcm"\n' + MONO)
    raw = io.BytesIO()
    out = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", out)
    assert main(["card", "check", card]) == 0
    out.flush()
    assert b"\\u03b1-alloy \\u2264 45 \\u03bcm" in raw.getvalue()


def test_greek_letters_without_sitecustomize_in_a_fresh_python(tmp_path, lib):
    # python -S skips sitecustomize (which hides the fault on this computer); numpy is found through
    # PYTHONPATH instead
    import site
    card = card_file(tmp_path, 'title = "\u03b1 \u03bcm"\n' + MONO)
    tools = os.path.dirname(os.path.dirname(os.path.abspath(C.__file__)))
    env = dict(os.environ, PYTHONIOENCODING="cp1252",
               PYTHONPATH=os.pathsep.join([tools] + site.getsitepackages()))
    p = subprocess.run([sys.executable, "-S", "-m", "particula", "card", "check", card], env=env,
                       capture_output=True, timeout=120)
    assert p.returncode == 0, p.stderr.decode("cp1252", "replace")
    assert b"\\u03b1 \\u03bcm" in p.stdout


# --- 16: bad input is exit 2 with one line; a bug is exit 3 ---------------------------------------
def test_deep_toml_and_bad_encoding_are_one_line_errors(tmp_path, capsys):
    from particula.__main__ import main
    deep = card_file(tmp_path, "a = " + "[" * 5000 + "]" * 5000 + "\n")
    assert main(["card", "check", deep]) == 2
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "nested too deeply" in err
    bad = tmp_path / "b.toml"
    bad.write_bytes(b'title = "\xb5m"\n')
    assert main(["card", "check", str(bad)]) == 2
    assert "not UTF-8 text" in capsys.readouterr().err


def test_an_unexpected_error_is_exit_3_and_ctrl_c_is_130(tmp_path, lib, monkeypatch, capsys):
    from particula.__main__ import main
    card = card_file(tmp_path, MONO)
    monkeypatch.setattr(C, "plan_card", lambda c: 1 / 0)
    assert main(["card", "check", card]) == 3
    err = capsys.readouterr().err
    assert "unexpected ZeroDivisionError" in err and "--traceback" in err and err.count("\n") == 1
    with pytest.raises(ZeroDivisionError):
        main(["card", "check", card, "--traceback"])

    def stop(c):
        raise KeyboardInterrupt
    monkeypatch.setattr(C, "plan_card", stop)
    assert main(["card", "check", card]) == 130


# --- 14: library add keeps every text on one line, and leaves nothing behind on failure ----------
def test_library_add_with_a_line_break_in_a_header(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in (["Size\n(um)", "Volume\n%"], [10, 50], [20, 50]):
        ws.append(row)
    src = tmp_path / "wrap.xlsx"
    wb.save(src)
    L = Library(str(tmp_path / "L"))
    opts = dict(columns={"size": 0, "diff": 1}, basis="volume")
    # a line break the user typed is refused; one in the file (a header in the notes) is made one line
    with pytest.raises(LibraryError, match="one line"):
        L.add("p0", str(src), material="made\nup", density_g_cm3=4.5, density_source="s", date="2026-01-02", **opts)
    L.add("p1", str(src), material="made up", density_g_cm3=4.5, density_source="made up", date="2026-01-02", **opts)
    text = open(os.path.join(L.folder, "p1.toml"), encoding="utf-8").read()
    loads_toml(text)
    assert all(ln.startswith("#") or " = " in ln for ln in text.splitlines() if ln)
    assert "Size (um)" in text and L.check() == []
    # a failure after the files are in place removes them all: the name is free again
    monkeypatch.setattr(Library, "get", lambda self, n: (_ for _ in ()).throw(LibraryError("read back failed")))
    with pytest.raises(LibraryError, match="read back failed"):
        L.add("p2", str(src), material="m", density_g_cm3=4.5, density_source="s", date="2026-01-02", **opts)
    assert sorted(os.listdir(L.folder)) == ["p1.toml", "p1.xlsx"]


def test_toml_strings_and_keys_stay_on_one_line():
    for v in ("a\nb", "c\rd", "e\x01f", 'q"\\'):
        t = "k = " + dumps_value(v)
        assert "\n" not in t and "\r" not in t and loads_toml(t)["k"] == v
    assert dumps_key("abc\n") == '"abc\\n"' and dumps_key("abc") == "abc"


# --- 18, 19: names ------------------------------------------------------------------------------
def test_names_with_a_trailing_line_break_or_a_device_name_are_refused(tmp_path):
    (tmp_path / "d.csv").write_text(DIAMS, encoding="utf-8")
    with pytest.raises(C.CardError, match="powder label 'abc\\\\n'"):
        C.read_card(file_card(tmp_path, 'file = "d.csv"\nlabel = "abc\\n"'))
    with pytest.raises(C.CardError, match="Windows device name"):
        C.read_card(file_card(tmp_path, 'file = "d.csv"\nlabel = "nul"'))
    lib = tmp_path / "L"
    lib.mkdir()
    with pytest.raises(LibraryError, match="must be lower-case"):
        Library(str(lib)).add("p\n", str(tmp_path / "d.csv"), material="m", density_g_cm3=4, density_source="s",
                              date="2026-01-01")
    from particula.library import valid_date
    assert valid_date("2026-01-01") and not valid_date("2026-01-01\n")


def test_a_card_named_mix_tilde_1_gets_a_folder_the_program_takes(tmp_path, lib):
    card = card_file(tmp_path, MONO, "mix~1.toml")
    C.check_run_folder(card)                         # card check passes
    out = C.default_out(card)
    assert runner.ambiguous_part(out) is None and os.path.basename(out).startswith("mix_1-")
    with pytest.raises(C.CardError, match="refuses it"):
        C.check_out(str(tmp_path / "run~2"))


def test_two_runs_started_in_the_same_second_get_two_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "default_out", lambda p: str(tmp_path / "runs" / "c-20260101-000000"))
    a, b = C.make_default_out("c.toml"), C.make_default_out("c.toml")
    assert a != b and os.path.basename(b) == "c-20260101-000000-2" and os.path.isdir(a) and os.path.isdir(b)


# --- 20: weight_column and unit_um in a card ------------------------------------------------------
def test_unit_um_and_weight_column_per_powder(tmp_path):
    (tmp_path / "d.csv").write_text("Diameter\n0.038\n0.040\n0.042\n", encoding="utf-8")
    c = C.read_card(file_card(tmp_path, 'file = "d.csv"\nunit_um = 1000'))
    assert c.powders[0].size.diameters_um == pytest.approx([38, 40, 42], rel=1e-12)
    (tmp_path / "s.csv").write_text("Sieve (um),Retained (g),Retained %\n75,10,50\n45,10,25\npan,0,25\n",
                                    encoding="utf-8")
    with pytest.raises(C.CardError, match="weight_column"):
        C.read_card(file_card(tmp_path, 'file = "s.csv"'))
    c = C.read_card(file_card(tmp_path, 'file = "s.csv"\nweight_column = "Retained %"'))
    assert c.powders[0].size.share.sum() == pytest.approx(1.0)
    with pytest.raises(C.CardError, match="weight_column must be"):
        C.read_card(file_card(tmp_path, 'file = "s.csv"\nweight_column = true'))


# --- 23: the tap rate the program accepts ---------------------------------------------------------
def test_a_tall_tap_gets_a_slower_tap_rate(tmp_path, lib):
    # 1 unit = 40 um, tap height 1.5 units: one tap takes at least (1 + pi/2) sqrt(2 x 1.5 / 9.81)
    # = 1.42164 s, so the program allows 0.703406 taps a second; 0.98 x that = 0.689338 -> 0.689
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "taps = 20\ntap_height_coarse = 1.5\n")))
    assert plan.tap_rate == 0.689 and float(plan.params.get("Tap Rate")) == 0.689
    assert "0.689 per simulated second (lowered from 0.8" in dict(plan.choices)["Taps"]
    assert "20 taps at 0.689/s" in plan.estimate["text"]
    # the default tap of 1 unit allows 0.861493 a second: 0.8 stays
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "taps = 20\n", "d.toml")))
    assert plan.tap_rate == 0.8
    with pytest.raises(C.CardError, match='"Tap Rate" = 0.8 is too fast.*at most 0.703'):
        C.plan_card(C.read_card(card_file(tmp_path, MONO + 'taps = 20\ntap_height_coarse = 1.5\n'
                                          '[parameters]\n"Tap Rate" = 0.8\n', "e.toml")))
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + 'taps = 20\n[parameters]\n"Tap Rate" = 0.4\n', "f.toml")))
    assert plan.tap_rate == 0.4 and "0.4 per simulated second" in dict(plan.choices)["Taps"]
    assert "20 taps at 0.4/s" in plan.estimate["text"]


# --- 25: a powder with no grains ------------------------------------------------------------------
def test_a_powder_the_program_gives_no_grains_is_refused(tmp_path):
    # 92 wt % of 10 um and 8 wt % of 50 um, same density: number shares 92/1000 : 8/125000, so the
    # coarse powder is 0.000695169 of the grains; 319 x that = 0.22, which rounds to 0. It needs
    # more than 0.5 / 0.000695169 = 719.3 grains: at least 720.
    lib = str(tmp_path / "lib")
    powder_file(lib, "f10", [10.0], 4.43)
    powder_file(lib, "c50", [50.0], 4.43)
    body = ('library = "lib"\n[[powder]]\nname = "f10"\nweight_percent = 92\n[[powder]]\nname = "c50"\n'
            'weight_percent = 8\n[run]\nmode = "pour"\ngrains = {}\n')
    with pytest.raises(C.CardError, match="powder c50 gets no grains.*rounds to 0.*at least 720"):
        C.plan_card(C.read_card(card_file(tmp_path, body.format(319))))
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.format(720), "b.toml")))
    g = [g for g in plan.groups if g["label"] == "c50"][0]
    assert g["grains_expected"] == 1
    w = [x for x in plan.warnings if x.startswith("powder c50 gets only 1 grains")][0]
    assert "the same count in every seed" in w and "sizes drawn vary" in w


# --- 26: values stated are those written -------------------------------------------------------
def test_friction_and_tap_rate_from_parameters_are_stated_as_run(tmp_path, lib):
    body = MONO + 'taps = 20\n[parameters]\n"Grain Dynamic Friction" = 0.1\n"Tap Rate" = 0.4\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    fr = dict(plan.choices)["Friction"]
    assert "Grain Dynamic Friction 0.1 ([parameters])" in fr and "Grain Static Friction 0.5 ([run] friction)" in fr
    d = plan.as_dict()
    assert d["parameters_written"]["Bed 1 Grain 1 Dynamic Friction"] == "0.1"
    assert d["parameters_written"]["Tap Rate"] == "0.4" and d["frictions"]["Grain Dynamic Friction"] == 0.1
    assert d["parameters_from_card"] == {"Grain Dynamic Friction": 0.1, "Tap Rate": 0.4}


# --- 27: shake keys -------------------------------------------------------------------------------
@pytest.mark.parametrize("line,ok", [('"Shake After Deposition" = true', False), ('"Shake After Deposition" = false', True),
                                     ('"Shake Duration" = 5', False), ('"Shake Duration" = 0', True),
                                     ('"Shake Frequency" = 5', False), ('"Shake Rotationally" = true', False)])
def test_shake_keys_are_refused_unless_they_turn_the_shake_off(tmp_path, lib, line, ok):
    card = card_file(tmp_path, MONO.replace('"pour+tap"', '"pour"') + "[parameters]\n" + line + "\n")
    if ok:
        C.read_card(card)
    else:
        with pytest.raises(C.CardError, match="pour and taps only.*-params"):
            C.read_card(card)


# --- 28, 30, 24: messages and warnings ----------------------------------------------------------
def test_a_fixed_grain_count_too_small_names_grains(tmp_path):
    # 4 um dust beside 40 um coarse, 50:50 by weight: far more grains than 300 at 3 coarse diameters
    lib = str(tmp_path / "lib")
    powder_file(lib, "coarse", [40.0], 8.0)
    powder_file(lib, "dust", [4.0], 8.0)
    body = ('library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 50\n[[powder]]\nname = "dust"\n'
            'weight_percent = 50\n[run]\nmode = "pour"\nmax_fines_cut_percent = 0\n')
    with pytest.raises(C.CardError) as e:
        C.plan_card(C.read_card(card_file(tmp_path, body + "grains = 300\n")))
    assert "raise [run] grains" in str(e.value) and "max_grains" not in str(e.value)
    with pytest.raises(C.CardError, match="raise \\[run\\] max_grains"):
        C.plan_card(C.read_card(card_file(tmp_path, body + "max_grains = 300\n", "m.toml")))


def test_a_unit_far_from_the_coarse_diameter_is_warned(tmp_path, lib):
    # coarse 40 um at unit_um = 400: 0.1 units, outside 0.7 to 1.5
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "unit_um = 400\n")))
    assert any("coarse diameter 0.1 units, outside 0.7 to 1.5" in w for w in plan.warnings)
    for u, warned in ((28, False), (27, True), (60, False), (61, True)):    # 40/28 = 1.43, 40/27 = 1.48 ...
        plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + f"unit_um = {u}\n", f"u{u}.toml")))
        dc = 40 / u
        assert any("outside 0.7 to 1.5" in w for w in plan.warnings) == (not 0.7 <= dc <= 1.5), u


def test_a_thin_core_is_warned_before_the_run(tmp_path, lib):
    # one size, 1 unit = the grain: D43 = 1 unit. A pack 2.4 coarse diameters tall leaves a core of
    # 2.4 - 2 x 1.5 < 0; a core needs 2 x 1.5 + 2 x 1 = 5 coarse diameters
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "width_coarse = 11\nheight_coarse = 2.4\n")))
    w = [x for x in plan.warnings if x.startswith("thin core likely")]
    assert len(w) == 1 and "raise [run] height_coarse" in w[0] and "at least 5 coarse diameters" in w[0]
    # 4 tall: a core of 4 - 3 = 1 coarse diameter, more than nothing but under 2 x D43 = 2: still warned
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "width_coarse = 11\nheight_coarse = 4\n", "c.toml")))
    assert any(x.startswith("thin core likely") for x in plan.warnings)
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "height_coarse = 6\n", "b.toml")))
    assert not any(x.startswith("thin core likely") for x in plan.warnings)


# --- 8: every reader note is shown --------------------------------------------------------------
def test_card_check_shows_every_reader_note(tmp_path):
    (tmp_path / "d.csv").write_text("Diameter\n38\n40\n42\n", encoding="utf-8")
    plan = C.plan_card(C.read_card(file_card(tmp_path, 'file = "d.csv"')))
    txt = plan.choices_text()
    assert "Size data, as read" in txt and "taken as microns" in txt


# --- 9: optional packages -------------------------------------------------------------------------
def test_shapes_without_scipy_say_what_to_install(monkeypatch):
    import builtins
    real = builtins.__import__

    def no_scipy(name, *a, **k):
        if name.split(".")[0] in ("scipy", "matplotlib"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_scipy)
    with pytest.raises(SH.MissingDependency, match="need scipy.*pip install scipy"):
        SH.hull_outer_radius(np.eye(4))
    assert isinstance(SH.MissingDependency("x"), ValueError)       # exit 2 through main()


def test_projected_outlines_need_no_matplotlib(monkeypatch):
    import builtins
    real = builtins.__import__

    def no_mpl(name, *a, **k):
        if name.split(".")[0] == "matplotlib":
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", no_mpl)
    # a cube seen from random directions: solidity of a convex outline is about 1
    cube = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    a, c, s = SH.projected_stats("poly", cube, views=4)
    assert 0.95 < s <= 1.0 and a >= 1.0


def test_inside_convex_polygon():
    sq = np.array([[0, 0], [1, 0], [1, 1], [0, 1]], float)
    pts = np.array([[0.5, 0.5], [1.5, 0.5], [0.0, 0.5], [-0.1, -0.1]])
    assert SH._inside_convex_polygon(sq, pts).tolist() == [True, False, True, False]
    assert SH._inside_convex_polygon(sq[::-1], pts).tolist() == [True, False, True, False]


# --- 11: stopping runs ----------------------------------------------------------------------------
GRANDCHILD = ("import subprocess, sys, time\n"
              "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
              "print(g.pid, flush=True)\n"
              "time.sleep(120)\n")


def _alive(pid):
    try:
        import psutil
    except ImportError:
        pytest.skip("psutil is not installed")
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:      # gone between the calls (ZombieProcess is one too)
        return False


def test_kill_takes_the_run_and_everything_it_started(tmp_path):
    script = tmp_path / "g.py"
    script.write_text(GRANDCHILD, encoding="utf-8")
    out = tmp_path / "o.txt"
    with open(out, "w") as fh:
        real_popen = subprocess.Popen
        try:
            subprocess.Popen = lambda args, **k: real_popen(args, stdout=fh, **k)
            ch = runner._Child([sys.executable, str(script)], str(tmp_path))
        finally:
            subprocess.Popen = real_popen
        for _ in range(100):
            if out.read_text().strip():
                break
            time.sleep(0.1)
        gpid = int(out.read_text().split()[0])
        assert _alive(ch.proc.pid) and _alive(gpid)
        ch.kill()
        ch.close()
        for _ in range(50):
            if not _alive(gpid):
                break
            time.sleep(0.1)
        assert not _alive(ch.proc.pid) and not _alive(gpid)


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows only")
def test_closing_the_job_alone_ends_the_run_and_what_it_started(tmp_path):
    # what happens when the Python process dies: Windows closes its handles, and the job's
    # KILL_ON_JOB_CLOSE ends the run and its children without any kill call
    script = tmp_path / "g.py"
    script.write_text(GRANDCHILD, encoding="utf-8")
    out = tmp_path / "o.txt"
    with open(out, "w") as fh:
        real_popen = subprocess.Popen
        try:
            subprocess.Popen = lambda args, **k: real_popen(args, stdout=fh, **k)
            ch = runner._Child([sys.executable, str(script)], str(tmp_path))
        finally:
            subprocess.Popen = real_popen
        for _ in range(100):
            if out.read_text().strip():
                break
            time.sleep(0.1)
        gpid = int(out.read_text().split()[0])
        assert _alive(ch.proc.pid) and _alive(gpid)
        ch.close()
        for _ in range(50):
            if not _alive(gpid) and not _alive(ch.proc.pid):
                break
            time.sleep(0.1)
        assert not _alive(ch.proc.pid) and not _alive(gpid)


def test_setting_stop_ends_a_running_run(tmp_path, monkeypatch):
    # the run is a 60 s sleep in place of the program; stop is set after 1 s, so run() must return
    # within the 0.5 s poll plus the kill, marked interrupted, with the process gone
    from particula.params import Params
    real = runner._Child
    started = []

    class Sleeper(real):
        def __init__(self, args, cwd):
            super().__init__([sys.executable, "-c", "import time; time.sleep(60)"], cwd)
            started.append(self.proc.pid)

    monkeypatch.setattr(runner, "_Child", Sleeper)
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    t0 = time.monotonic()
    r = runner.run(sys.executable, Params.template(), str(tmp_path / "w"), stop=stop, timeout=120)
    assert r.interrupted and not r.timed_out and r.exit_code is None
    assert time.monotonic() - t0 < 15
    assert started and not _alive(started[0])


def test_ctrl_c_stops_the_seeds_and_writes_the_report(tmp_path, lib, monkeypatch):
    import _thread
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "seeds = 3\nparallel = 1\n")))
    calls = []

    def fake_run(exe, params, wd, *, stop=None, seed=None, **k):
        calls.append(seed)
        os.makedirs(wd, exist_ok=True)
        if seed == 1:
            _thread.interrupt_main()            # Ctrl+C while seed 1 ends
            return runner.RunResult(5, False, 0.1, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"))
        stop.wait(10)
        return runner.RunResult(None, False, 0.2, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"),
                                interrupted=stop.is_set())
    monkeypatch.setattr(runner, "run", fake_run)
    rep = C.run_plan(plan, str(tmp_path / "run"), "x.exe", log=lambda *a: None)
    assert rep["interrupted"] and 3 not in calls
    assert rep["warnings"][0].startswith("stopped with Ctrl+C")
    assert os.path.isfile(tmp_path / "run" / "report.txt")


@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
def test_ctrl_c_leaves_no_program_running(tmp_path, lib):
    """A real run: Ctrl+C in card run kills the program runs it started (checked by their PIDs,
    never by name): the job object on Windows, the process group on Linux."""
    import _thread
    pytest.importorskip("psutil")
    exe = os.environ["PARTICULA_EXE"]
    body = MONO + "seeds = 2\ngrains = 3000\ntaps = 100\nmax_grains = 3000\n"
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    pids = []
    real = runner._Child.__init__

    def spy(self, args, cwd):
        real(self, args, cwd)
        pids.append(self.proc.pid)
    runner._Child.__init__ = spy
    try:
        threading.Timer(8.0, _thread.interrupt_main).start()
        rep = C.run_plan(plan, str(tmp_path / "run"), exe, log=lambda *a: None)
    finally:
        runner._Child.__init__ = real
    assert rep["interrupted"] and len(pids) == 2
    time.sleep(1.0)
    assert not any(_alive(p) for p in pids)


@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
@pytest.mark.skipif(os.name != "nt", reason="Windows only: on Linux a card run killed outright (SIGKILL) "
                    "leaves its runs going until their Max Run Time (no PR_SET_PDEATHSIG, see runner.py)")
def test_a_card_run_killed_outright_leaves_no_program_running(tmp_path, lib):
    """`python -m particula card run` killed outright takes its runs with it (the job objects)."""
    psutil = pytest.importorskip("psutil")
    exe = os.environ["PARTICULA_EXE"]
    body = MONO + "seeds = 2\ngrains = 3000\ntaps = 100\nmax_grains = 3000\n"
    card = card_file(tmp_path, body, "k.toml")
    tools = os.path.dirname(os.path.dirname(os.path.abspath(C.__file__)))
    parent = subprocess.Popen([sys.executable, "-m", "particula", "card", "run", card, "--exe", exe, "--out",
                               str(tmp_path / "run2")], cwd=tools, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    kids = []
    try:
        for _ in range(300):
            try:
                kids = [c.pid for c in psutil.Process(parent.pid).children(recursive=True)
                        if c.name().lower().startswith("particula")]
            except psutil.NoSuchProcess:
                break
            if len(kids) == 2:
                break
            time.sleep(0.1)
        assert len(kids) == 2
        parent.kill()
        parent.wait()
        for _ in range(100):
            if not any(_alive(k) for k in kids):
                break
            time.sleep(0.1)
        assert not any(_alive(k) for k in kids)
    finally:                              # never leave one behind, even when the test fails
        if parent.poll() is None:
            parent.kill()
            parent.wait()
        for k in kids:
            try:
                psutil.Process(k).kill()
            except psutil.Error:
                pass


@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
def test_a_tall_tap_card_runs(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "seeds = 1\ngrains = 200\ntaps = 3\n"
                                             "tap_height_coarse = 1.5\n")))
    rep = C.run_plan(plan, str(tmp_path / "run"), os.environ["PARTICULA_EXE"], log=lambda *a: None)
    assert [r["saved"] for r in rep["seeds"]] == [True], rep["warnings"]
    assert rep["seeds"][0]["taps_done"] == 3


# --- review R3: the computed time limit is capped too ---------------------------------------------
@pytest.mark.parametrize("extra,key", [('"Tap Rate" = 1e-6', '"Tap Rate"'), ('"Settle Max Time" = 1e7', '"Settle Max Time"'),
                                       ('"Deposition Rate Per Sec" = 1e-4', '"Deposition Rate Per Sec"'),
                                       ('"Fixed Delta Time" = 1e-6', '"Fixed Delta Time"')])
def test_a_time_limit_over_the_cap_is_refused_and_names_the_key(tmp_path, lib, extra, key):
    body = MONO + "grains = 300\ntaps = 20\n"
    C.plan_card(C.read_card(card_file(tmp_path, body, "ok.toml")))           # the same card without it runs
    card = card_file(tmp_path, body + "[parameters]\n" + extra + "\n")
    with pytest.raises(C.CardError, match="time limit per run would be .*2880 minutes") as e:
        C.plan_card(C.read_card(card))
    assert key in str(e.value) and "timeout_minutes of at most 2880" in str(e.value)
    # an explicit time limit within the cap runs (with the estimate-above-limit warning)
    plan = C.plan_card(C.read_card(card_file(tmp_path, body + "timeout_minutes = 2880\n[parameters]\n" + extra + "\n",
                                             "t.toml")))
    assert plan.timeout_s == 2880 * 60


def test_taps_over_the_limit_are_refused(tmp_path, lib):
    assert C.read_card(card_file(tmp_path, MONO + f"taps = {C.TAPS_MAX}\n", "a.toml")).run["taps"] == 5000
    with pytest.raises(C.CardError, match="taps = 5001 is more than the limit of 5000"):
        C.read_card(card_file(tmp_path, MONO + "taps = 5001\n"))
    with pytest.raises(C.CardError, match="'Tap Count' is set by the tool; use \\[run\\] taps"):
        C.read_card(card_file(tmp_path, MONO + '[parameters]\n"Tap Count" = 1000000\n', "b.toml"))


# --- review R4: links out of the allowed folders are not followed ---------------------------------
def _junction(link, target):
    if os.name != "nt":
        os.symlink(target, link, target_is_directory=True)
        return
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
    if r.returncode != 0 or not os.path.isdir(link):
        pytest.skip("a junction could not be made here")


def test_a_junction_out_of_the_card_folder_is_refused(tmp_path):
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "d.csv").write_text(DIAMS, encoding="utf-8")
    cards = tmp_path / "cards"
    cards.mkdir()
    _junction(cards / "link", tmp_path / "secret")
    assert (cards / "link" / "d.csv").is_file()
    with pytest.raises(C.CardError, match="outside the card's folder"):
        C.read_card(file_card(cards, 'file = "link/d.csv"'))
    # a junction that stays inside the folder is fine
    (cards / "real").mkdir()
    (cards / "real" / "d.csv").write_text(DIAMS, encoding="utf-8")
    _junction(cards / "inner", cards / "real")
    assert len(C.read_card(file_card(cards, 'file = "inner/d.csv"')).powders) == 1


def test_library_folder_check_follows_junctions(tmp_path):
    # file links need a privilege on Windows (the test below skips there); a junction does not, so
    # the check itself (inside_folder) is tested through one
    from particula.library import inside_folder
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "d.csv").write_text(DIAMS, encoding="utf-8")
    L = tmp_path / "L"
    L.mkdir()
    _junction(L / "j", tmp_path / "outside")
    with pytest.raises(LibraryError, match="link to a file outside the library folder"):
        inside_folder(str(L / "j" / "d.csv"), str(L), "size_file", "p.toml")
    (L / "d.csv").write_text(DIAMS, encoding="utf-8")
    assert inside_folder(str(L / "d.csv"), str(L), "size_file", "p.toml") == str(L / "d.csv")


def _file_link(link, target):
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError):
        pytest.skip("file links cannot be made here (Windows needs a privilege for them); these tests run on Linux, e.g. in WSL")


@pytest.mark.parametrize("which", ["size_file", "ocf", "entry", "shape_file"])
def test_library_files_that_link_out_of_the_library_are_refused(tmp_path, which):
    out = tmp_path / "outside"
    out.mkdir()
    L = tmp_path / "L"
    L.mkdir()
    (out / "d.csv").write_text(DIAMS, encoding="utf-8")
    (out / "s.txt").write_text("0 0 0 0.5\n", encoding="utf-8")
    base = ('name = "p"\nmaterial = "m"\ndensity_g_cm3 = 4.5\ndensity_source = "s"\nsize_source = "s"\n'
            'date = "2026-01-02"\nsize_file = "p.csv"\nformat = "diameters"\n')
    (L / "p.csv").write_text(DIAMS, encoding="utf-8")
    if which == "size_file":
        (L / "p.csv").unlink()
        _file_link(L / "p.csv", out / "d.csv")
    elif which == "ocf":
        (out / "x.ocf").write_text("std:1\n", encoding="utf-8")
        _file_link(L / "p.ocf", out / "x.ocf")
    elif which == "shape_file":
        base += 'shape = "clump"\nshape_file = "s.txt"\n'
        _file_link(L / "s.txt", out / "s.txt")
    if which == "entry":
        (out / "p.toml").write_text(base, encoding="utf-8")
        _file_link(L / "p.toml", out / "p.toml")
    else:
        (L / "p.toml").write_text(base, encoding="utf-8")
    with pytest.raises(LibraryError, match="link to a file outside the library folder"):
        Library(str(L)).get("p")


# --- review R5: import options are kept exactly, free text is made one line -------------------------
def test_library_add_keeps_a_wrapped_header_and_a_double_space_in_options(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Run  1"
    for row in (["Size\n(um)", "Volume  %"], [10, 50], [20, 50]):
        ws.append(row)
    src = tmp_path / "wrap.xlsx"
    wb.save(src)
    L = Library(str(tmp_path / "L"))
    p = L.add("p1", str(src), material="made up", density_g_cm3=4.5, density_source="made up", date="2026-01-02",
              columns={"size": "Size\n(um)", "diff": "Volume  %"}, sheet="Run  1", basis="volume")
    text = open(os.path.join(L.folder, "p1.toml"), encoding="utf-8").read()
    assert all(ln.startswith("#") or " = " in ln for ln in text.splitlines() if ln)
    e = loads_toml(text)
    assert e["sheet"] == "Run  1" and e["columns"] == {"size": "Size\n(um)", "diff": "Volume  %"}
    assert L.get("p1").size.volume_percentiles()[50] == p.size.volume_percentiles()[50] and L.check() == []


# --- review R15: grains hidden by Disappear At Bottom ---------------------------------------------
@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
def test_grains_hidden_at_the_bottom_are_reported_by_a_build_that_counts_them(tmp_path, lib):
    body = (MONO.replace('"pour+tap"', '"pour"') + "seeds = 1\ngrains = 200\n"
            '[parameters]\n"Grain Disappear At Bottom" = true\n')
    rep = C.run_card(card_file(tmp_path, body), os.environ["PARTICULA_EXE"], str(tmp_path / "run"),
                     log=lambda *a: None)
    info = json.load(open(tmp_path / "run" / "seed_1" / "Output1" / "RunInfo.json", encoding="utf-8-sig"))
    if "disappeared_grains" not in info:
        pytest.skip("this build does not write disappeared_grains")
    row = rep["seeds"][0]
    gone = info["disappeared_grains"]
    assert gone > 0 and row["disappeared_grains"] == gone
    assert row["saved_grains"] + gone == row["requested_grains"] and not row["lost_grains"]
    assert f"seed 1: {gone} grains were hidden by Disappear At Bottom and are not in the saved pack" in rep["warnings"]
    # every grain touches the bottom in turn (the next falls when one is hidden), so all may go
    if row["saved_grains"]:
        from particula import psd as P
        res = str(tmp_path / "run" / "seed_1" / "Output1" / "Results.dat")
        assert P.compare_pack(res, P.PSD([1.0], [1.0]), row["requested_grains"], disappeared=gone)["lost"] == 0


# --- review R14: a failed start leaves no job handle and no suspended process ---------------------
@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows only")
def test_failed_starts_leave_no_job_handle(tmp_path):
    psutil = pytest.importorskip("psutil")
    me = psutil.Process()
    missing = str(tmp_path / "no-such-program.exe")
    with pytest.raises(OSError):
        runner._Child([missing], str(tmp_path))
    before = me.num_handles()
    for _ in range(60):
        with pytest.raises(OSError):
            runner._Child([missing], str(tmp_path))
    assert me.num_handles() - before < 20          # 60 leaked job handles before the fix


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows only")
def test_a_failed_resume_kills_the_suspended_process(tmp_path, monkeypatch):
    import ctypes
    real_dll, real_popen = ctypes.WinDLL, subprocess.Popen
    started = []

    class FakeNt:
        class _F:
            argtypes = restype = None

            def __call__(self, h):
                return -1073741823          # STATUS_UNSUCCESSFUL
        NtResumeProcess = _F()

    def dll(name, *a, **k):
        return FakeNt() if name == "ntdll" else real_dll(name, *a, **k)

    def popen(args, **k):
        p = real_popen(args, **k)
        started.append(p.pid)
        return p
    monkeypatch.setattr(ctypes, "WinDLL", dll)
    monkeypatch.setattr(subprocess, "Popen", popen)
    with pytest.raises(OSError, match="resuming it failed"):
        runner._Child([sys.executable, "-c", "pass"], str(tmp_path))
    monkeypatch.undo()
    assert len(started) == 1 and not _alive(started[0])


# --- review R8: library, shape and TOML messages do not repeat file content ------------------------
def test_text_from_a_file_in_messages_is_cut_to_40_characters(tmp_path):
    # one rule (review S13): numbers as they are, text cut to 40 printable characters
    from particula.tomlio import shown
    assert shown(3.5) == "3.5" and shown(True) == "true" and shown("2026-13-01") == "'2026-13-01'"
    assert shown("SECRETWORD " * 5) == "'" + ("SECRETWORD " * 4)[:37] + "...'"
    assert shown("a\x00b\n c") == "'a b c'"
    L = tmp_path / "L"
    L.mkdir()
    secret = "x" * 37 + "TAIL-NOT-SHOWN"
    (L / "p.toml").write_text(f'name = "p"\nmaterial = "m"\ndensity_g_cm3 = 4.5\ndensity_source = "s"\n'
                              f'size_source = "s"\ndate = "{secret}"\n[size]\ndiameters_um = [10.0]\n', encoding="utf-8")
    with pytest.raises(LibraryError, match="date 'x{37}\\.\\.\\.' must be a real date") as e:
        Library(str(L)).get("p")
    assert "TAIL" not in str(e.value)
    (L / "p.toml").write_text(f'name = "p"\nmaterial = "m"\ndensity_g_cm3 = 4.5\ndensity_source = "s"\n'
                              f'size_source = "s"\ndate = "2026-01-02"\n"{secret}" = 1\n[size]\ndiameters_um = [10.0]\n',
                              encoding="utf-8")
    with pytest.raises(LibraryError) as e:
        Library(str(L)).get("p")
    assert "TAIL" not in str(e.value) and "unknown key 'xxx" in str(e.value)
    with pytest.raises(ValueError) as e:
        SH.parse_shape({"shape": "clump", "shape_settings": {"Spheres": secret}}, "w", str(tmp_path))
    assert "TAIL" not in str(e.value) and "Spheres must be a number" in str(e.value)
    # a table declared twice: the parser's quoted table name is cut too
    with pytest.raises(Exception) as e:
        loads_toml(f'["{secret}"]\n["{secret}"]\n', "t.toml")
    assert "TAIL" not in str(e.value) and "declare ('xxx" in str(e.value)


def _parent_script(tmp_path, body):
    tools = os.path.dirname(os.path.dirname(os.path.abspath(runner.__file__)))
    script = tmp_path / "parent.py"
    script.write_text("import subprocess, sys, time\n" f"sys.path.insert(0, {tools!r})\n"
                      "from particula import runner\n" + body, encoding="utf-8")
    return subprocess.Popen([sys.executable, str(script)], cwd=str(tmp_path), stdout=subprocess.PIPE, text=True)


def _kill_left(pids):
    for p in pids:
        if _alive(p):
            import psutil
            psutil.Process(p).kill()


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows only")
def test_the_command_line_killed_outright_takes_every_process_it_started(tmp_path):
    # the command line asks for the session job: a run caught between its suspended start and its
    # own job is in it from creation; a plain Popen started after the first run stands in for it
    parent = _parent_script(tmp_path, "runner.use_session_job()\n"
                            "ch = runner._Child([sys.executable, '-c', 'import time; time.sleep(120)'], '.')\n"
                            "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                            "print(ch.proc.pid, p.pid, flush=True)\ntime.sleep(120)\n")
    pids = []
    try:
        pids = [int(x) for x in parent.stdout.readline().split()]
        assert len(pids) == 2 and all(_alive(p) for p in pids)
        parent.kill()
        parent.wait()
        for _ in range(50):
            if not any(_alive(p) for p in pids):
                break
            time.sleep(0.1)
        assert not any(_alive(p) for p in pids)
    finally:
        if parent.poll() is None:
            parent.kill()
        _kill_left(pids)


@pytest.mark.skipif(os.name != "nt", reason="the job object is Windows only")
def test_a_library_callers_own_process_outlives_its_normal_exit(tmp_path):
    # a script does one run, starts its own viewer (detached, new process group) and exits: the
    # viewer must keep running; only the run was tied to a job
    parent = _parent_script(tmp_path,
                            "ch = runner._Child([sys.executable, '-c', 'pass'], '.')\nch.proc.wait()\nch.close()\n"
                            "v = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],"
                            " creationflags=0x00000008 | 0x00000200)\n"
                            "print(v.pid, flush=True)\n")
    pids = []
    try:
        pids = [int(x) for x in parent.stdout.readline().split()]
        assert parent.wait(timeout=30) == 0
        time.sleep(1.0)
        assert _alive(pids[0])
    finally:
        _kill_left(pids)


def test_only_card_run_on_the_command_line_asks_for_the_session_job(tmp_path, lib, monkeypatch):
    from particula.__main__ import main
    monkeypatch.setattr(runner._Child, "_session_wanted", False)
    seen = []
    monkeypatch.setattr(C, "run_plan", lambda plan, out, exe, **k: seen.append(runner._Child._session_wanted)
                        or {"seeds": [], "warnings": []})
    monkeypatch.setattr("particula.report.text", lambda rep: "")
    exe = tmp_path / "fake.exe"
    exe.write_text("")
    card = card_file(tmp_path, MONO + "grains = 300\n")
    assert main(["card", "run", card, "--exe", str(exe), "--out", str(tmp_path / "o")]) == 0
    assert seen == [True]
    monkeypatch.setattr(runner._Child, "_session_wanted", False)
    C.run_card(card, str(exe), str(tmp_path / "o2"), log=lambda *a: None)
    assert seen == [True, False]                        # a library call leaves it off


# --- review S7: the whole card's time is capped too ------------------------------------------------
def test_a_card_whose_seeds_take_too_long_in_all_is_refused(tmp_path, lib):
    # 20 seeds one at a time x 300 minutes = 6000 > 5760; at 288 minutes = 5760, the limit itself, it runs
    body = MONO + "grains = 300\nseeds = 20\nparallel = 1\n"
    with pytest.raises(C.CardError, match="20 seeds, 1 at a time, make 20 batches.*5760 minutes for a card") as e:
        C.plan_card(C.read_card(card_file(tmp_path, body + "timeout_minutes = 300\n")))
    assert "Raise [run] parallel" in str(e.value) and "--parallel" not in str(e.value)   # the card's key at planning
    assert C.plan_card(C.read_card(card_file(tmp_path, body + "timeout_minutes = 288\n", "b.toml"))).timeout_s == 288 * 60
    p = C.plan_card(C.read_card(card_file(tmp_path, MONO + "grains = 300\nseeds = 20\nparallel = 2\ntimeout_minutes = 300\n",
                                          "c.toml")))      # 10 batches x 300 = 3000
    assert p.timeout_s == 300 * 60


# --- review S18: numpy scalars never reach a file as np.float64(...) --------------------------------
def test_numpy_scalars_are_written_as_plain_numbers():
    from particula.tomlio import shown
    from particula.params import fmt_number
    assert dumps_value(np.float64(0.25)) == "0.25" and dumps_value(np.int64(3)) == "3"
    assert dumps_value([np.float64(1.5), np.int32(2)]) == "[1.5, 2]"
    assert loads_toml("k = " + dumps_value(np.float32(0.5)))["k"] == 0.5
    assert shown(np.float64(1.5)) == "1.5" and shown(np.int64(7)) == "7"
    assert fmt_number(np.float64(0.1)) == "0.1" and fmt_number(np.int64(4)) == "4"
    with pytest.raises(ValueError, match="cannot write nan"):
        dumps_value(np.float64("nan"))


def test_a_parallel_given_at_run_time_is_checked_against_the_card_time_cap(tmp_path, lib, monkeypatch):
    # 8 seeds x 1000 min: 4 at a time is 2 batches (2000 min), --parallel 1 is 8 batches (8000 > 5760)
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "grains = 300\nseeds = 8\nparallel = 4\n"
                                             "timeout_minutes = 1000\n")))
    started = []
    monkeypatch.setattr(runner, "run", lambda *a, **k: started.append(1))
    with pytest.raises(C.CardError, match="8 seeds, 1 at a time, make 8 batches.*Raise --parallel"):
        C.run_plan(plan, str(tmp_path / "o"), "x.exe", parallel=1, log=lambda *a: None)
    assert not started and not os.path.exists(tmp_path / "o")
    from particula.__main__ import main
    exe = tmp_path / "fake.exe"
    exe.write_text("")
    card = card_file(tmp_path, MONO + "grains = 300\nseeds = 8\nparallel = 4\ntimeout_minutes = 1000\n", "m.toml")
    assert main(["card", "run", card, "--exe", str(exe), "--parallel", "1", "--out", str(tmp_path / "o2")]) == 2
    assert not started


# --- review T13: each powder's size data as read, to compare with the instrument's report ------------
def test_choices_and_report_give_d10_d50_d90_and_the_count_as_read(tmp_path, lib):
    # channels 10-20 / 20-40 / 40-80 um at 20 / 50 / 30 % by volume: 3 channels; one measured
    # diameter of 40 um: d10 = d50 = d90 = 40, 1 particle
    from particula import report as R
    (tmp_path / "ch.csv").write_text("Lower (um),Upper (um),Volume %\n10,20,20\n20,40,50\n40,80,30\n", encoding="utf-8")
    body = ('library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 50\n'
            '[[powder]]\nlabel = "chan"\nfile = "ch.csv"\ndensity_g_cm3 = 8.0\nweight_percent = 50\n'
            '[run]\nmode = "pour"\ngrains = 2000\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    # B2, by hand, linear in log size inside each channel: cumulative 20 % at 20, 70 % at 40,
    # 100 % at 80 um. d10 halfway through 10-20: sqrt(10 x 20) = 14.14; d50 0.6 of the way
    # through 20-40: 20 x 2^0.6 = 30.31; d90 2/3 of the way through 40-80: 40 x 2^(2/3) = 63.5
    text = plan.choices_text()
    assert "as read: volume d10 = 40, d50 = 40, d90 = 40 um, 1 particles" in text
    assert "as read: volume d10 = 14.14, d50 = 30.31, d90 = 63.5 um, 3 channels" in text
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    choices = open(out / "choices.txt", encoding="utf-8").read()
    assert "as read: volume d10 = 14.14, d50 = 30.31, d90 = 63.5 um" in choices
    groups = json.load(open(out / "choices.json", encoding="utf-8"))["groups"]
    assert [g["as_read"].get("channels", g["as_read"].get("particles")) for g in groups] == [1, 3]
    rep = R.build(str(out))
    assert R.text(rep).count("size data as read: volume d10 = ") == 2


def test_a_percentile_in_material_below_the_smallest_size_is_shown_as_not_known(tmp_path, lib):
    # plain cumulative file: 20 % under 30 um, 100 % under 60 um. d10 lies in the 20 % whose size
    # is not known: "d10 < 30 (not known)"; d50 is 3/8 of the way through 30-60 in log:
    # 30 x 2^(3/8) = 38.91; d90 7/8 of the way: 30 x 2^(7/8) = 55.02
    (tmp_path / "cum.csv").write_text("size_um,cum_volume_percent_under\n30,20\n60,100\n", encoding="utf-8")
    body = ('library = "lib"\n[[powder]]\nlabel = "cum"\nfile = "cum.csv"\ndensity_g_cm3 = 8.0\n'
            'weight_percent = 100\n[run]\nmode = "pour"\ngrains = 2000\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert "as read: volume d10 < 30 (not known), d50 = 38.91, d90 = 55.02 um" in plan.choices_text()


def test_a_guessed_layout_carries_the_standing_warning_to_check_choices_and_report(tmp_path, lib, capsys):
    # B1: a layout worked out from headers and numbers is warned in card check, choices.txt and
    # the report; the same data as a plain file is not
    from particula import report as R
    from particula.__main__ import main
    std = "the layout of this file was worked out from its headers and numbers"
    (tmp_path / "g.csv").write_text("Lower (um),Upper (um),Volume %\n10,20,20\n20,40,50\n40,80,30\n", encoding="utf-8")
    (tmp_path / "p.csv").write_text("lower_um,upper_um,volume_percent\n10,20,20\n20,40,50\n40,80,30\n", encoding="utf-8")
    for f, warned in (("g.csv", True), ("p.csv", False)):
        body = (f'library = "lib"\n[[powder]]\nlabel = "x"\nfile = "{f}"\ndensity_g_cm3 = 8.0\n'
                'weight_percent = 100\n[run]\nmode = "pour"\ngrains = 2000\n')
        card = card_file(tmp_path, body, f + ".toml")
        capsys.readouterr()
        assert main(["card", "check", card]) == 0
        assert (std in capsys.readouterr().out) is warned
        plan = C.plan_card(C.read_card(card))
        out = tmp_path / ("run-" + f)
        C.write_plan(plan, str(out))
        assert (std in open(out / "choices.txt", encoding="utf-8").read()) is warned
        assert (std in R.text(R.build(str(out)))) is warned


def test_import_to_plain_writes_a_plain_file_that_reads_back_to_the_same_channels(tmp_path, capsys):
    # A3: a guessed layout (a bare two-column distribution) written with --to-plain reads back,
    # with format "plain", to the same channel edges and shares; an existing file is never overwritten.
    import numpy as np
    from particula import importers
    from particula.__main__ import main
    src = tmp_path / "dist.csv"
    src.write_text("Lower (um),Upper (um),Volume (%)\n10,20,25\n20,40,50\n40,80,25\n", encoding="utf-8")
    out = tmp_path / "plain.csv"
    assert main(["import", str(src), "--to-plain", str(out)]) == 0
    assert "wrote" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8").splitlines()[2].lower() == "lower_um,upper_um,volume_percent"
    a, b = importers.read(str(src)), importers.read(str(out))
    assert b.format == "plain"
    assert np.allclose(a.lower_um, b.lower_um) and np.allclose(a.upper_um, b.upper_um)
    assert np.allclose(b.share, [0.25, 0.5, 0.25])
    assert main(["import", str(src), "--to-plain", str(out)]) != 0


def test_import_of_a_plain_centres_table_writes_center_um_and_shows_the_as_read_percentiles(tmp_path, capsys):
    # P1/P2 through the command: the commonest simple table (sizes as centres) is written as
    # center_um,volume_percent, and `import` prints the same as-read percentiles as the card:
    # edges 10.61 | 21.21 | 42.43 | 84.85 um; d50 0.4 of the way through 21.21-42.43: 27.99
    from particula.__main__ import main
    src = tmp_path / "guess.csv"
    src.write_text("size (um),volume %\n15,30\n30,50\n60,20\n", encoding="utf-8")
    out = tmp_path / "o.csv"
    assert main(["import", str(src), "--to-plain", str(out)]) == 0
    shown = capsys.readouterr().out
    assert "volume d10 / d50 / d90 as read: d10 = 13.36, d50 = 27.99, d90 = 60 um" in shown
    assert out.read_text(encoding="utf-8").splitlines()[2] == "center_um,volume_percent"
    assert main(["import", str(out)]) == 0
    assert "d10 = 13.36, d50 = 27.99, d90 = 60 um" in capsys.readouterr().out


def test_library_list_and_the_powder_file_give_the_as_read_percentiles(tmp_path, capsys):
    # P2: the library shows the same percentiles as `import` and the card (channels 10-20 / 20-40 /
    # 40-80 um at 30 / 50 / 20 %: d10 = 10 x 2^(1/3) = 12.6, d50 = 20 x 2^0.4 = 26.39,
    # d90 = 40 x 2^0.5 = 56.57), not the channel midpoints (14.14 / 28.28 / 56.57)
    from particula.library import Library
    from particula.__main__ import main
    src = tmp_path / "c.csv"
    src.write_text("lower_um,upper_um,volume_percent\n10,20,30\n20,40,50\n40,80,20\n", encoding="utf-8")
    d = str(tmp_path / "lib")
    Library(d).add("p1", str(src), material="made up", density_g_cm3=4.5, density_source="made up",
                   date="2026-01-02")
    want = "d10 = 12.6, d50 = 26.39, d90 = 56.57 um"
    assert want in open(os.path.join(d, "p1.toml"), encoding="utf-8").read()
    capsys.readouterr()
    assert main(["library", "list", "--library", d]) == 0
    assert want in capsys.readouterr().out
    row = Library(d).list()[0]
    assert [round(row[k], 2) for k in ("d10_um", "d50_um", "d90_um")] == [12.6, 26.39, 56.57]


def test_to_plain_with_pan_lower_um_or_an_empty_name_is_refused(tmp_path, capsys):
    # Q4: a plain sieve file holds the pan as lower_um 0; --pan-lower-um cannot go into it.
    # Q6: an empty output name is refused, not ignored.
    from particula.__main__ import main
    src = tmp_path / "s.csv"
    src.write_text("Sieve (um),Retained (g)\n106,10\n75,30\n53,40\nPan,20\n", encoding="utf-8")
    out = tmp_path / "o.csv"
    capsys.readouterr()
    assert main(["import", str(src), "--pan-lower-um", "20", "--to-plain", str(out)]) == 2
    err = capsys.readouterr().err
    assert "--pan-lower-um" in err and "lower_um" in err and "edit" in err
    assert not out.exists()
    assert main(["import", str(src), "--to-plain", ""]) == 2
    assert "--to-plain" in capsys.readouterr().err


# --- Q9: SIGTERM (and SIGHUP) stop `card run` as Ctrl+C does ------------------------------------------
def test_sigterm_in_card_run_stops_the_seeds_writes_the_report_and_exits_143(tmp_path, lib, monkeypatch):
    # in-process (both systems): the signal is raised from the thread running seed 1, as a job
    # runner's SIGTERM arrives while a seed runs; seed 3 is never started, seed 2 is stopped
    import signal
    from particula.__main__ import main
    monkeypatch.setattr(runner, "use_session_job", lambda: None)     # not this test process
    card = card_file(tmp_path, MONO + "seeds = 3\nparallel = 1\n", "t.toml")
    calls = []

    def fake_run(exe, params, wd, *, stop=None, seed=None, **k):
        calls.append(seed)
        os.makedirs(wd, exist_ok=True)
        if seed == 1:
            signal.raise_signal(signal.SIGTERM)
            return runner.RunResult(5, False, 0.1, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"))
        stop.wait(10)
        return runner.RunResult(None, False, 0.2, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"),
                                interrupted=stop.is_set())
    monkeypatch.setattr(runner, "run", fake_run)
    before = signal.getsignal(signal.SIGTERM)
    out = tmp_path / "run"
    assert main(["card", "run", card, "--exe", sys.executable, "--out", str(out)]) == 143
    assert 3 not in calls
    assert signal.getsignal(signal.SIGTERM) is before                 # the old handler is back
    text = (out / "report.txt").read_text(encoding="utf-8")
    assert "stopped with SIGTERM" in text
    # outside card run nothing is installed: run_card from a script keeps the default handler
    assert signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, before)


@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
@pytest.mark.skipif(os.name == "nt", reason="POSIX only: on Windows a SIGTERM sent to another process is "
                    "TerminateProcess (an outright kill, covered by the killed-outright test), not a signal "
                    "the tool can handle")
def test_a_card_run_stopped_with_sigterm_reports_and_leaves_no_program_running(tmp_path, lib):
    import signal
    psutil = pytest.importorskip("psutil")
    exe = os.environ["PARTICULA_EXE"]
    body = MONO + "seeds = 3\nparallel = 3\ngrains = 3000\ntaps = 100\nmax_grains = 3000\n"
    card = card_file(tmp_path, body, "s.toml")
    tools = os.path.dirname(os.path.dirname(os.path.abspath(C.__file__)))
    out = tmp_path / "run3"
    parent = subprocess.Popen([sys.executable, "-m", "particula", "card", "run", card, "--exe", exe, "--out",
                               str(out)], cwd=tools, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    kids = []
    try:
        for _ in range(300):
            try:
                kids = [c.pid for c in psutil.Process(parent.pid).children(recursive=True)
                        if c.name().lower().startswith("particula")]
            except psutil.NoSuchProcess:
                break
            if len(kids) == 3:
                break
            time.sleep(0.1)
        assert len(kids) == 3
        time.sleep(2.0)
        parent.send_signal(signal.SIGTERM)
        assert parent.wait(timeout=60) == 143
        for _ in range(100):
            if not any(_alive(k) for k in kids):
                break
            time.sleep(0.1)
        assert not any(_alive(k) for k in kids)
        text = (out / "report.txt").read_text(encoding="utf-8")
        assert "stopped with SIGTERM" in text
    finally:                              # never leave one behind, even when the test fails
        if parent.poll() is None:
            parent.kill()
            parent.wait()
        for k in kids:
            try:
                psutil.Process(k).kill()
            except psutil.Error:
                pass


# --- pre-release review R1, R2, R6: stop signals in `card run` ----------------------------------------
def _fake_runs(monkeypatch, on_seed1, kill_seconds=0.5, on_kill=None, wait_for_others=True, started=None):
    """runner.run stand-in: seed 1 calls on_seed1() then ends (once another seed has started, so that
    a stop it sends finds a run to stop); the others wait to be stopped and take kill_seconds to end
    (as killing a run with everything it started does). `ended` lists them. `started`: an Event
    set when one of the others has started."""
    ended = []
    another = started or threading.Event()

    def fake_run(exe, params, wd, *, stop=None, seed=None, **k):
        os.makedirs(wd, exist_ok=True)
        if seed == 1:
            if wait_for_others:
                another.wait(10)
            on_seed1()
            return runner.RunResult(5, False, 0.1, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"))
        another.set()
        stop.wait(20)
        time.sleep(kill_seconds / 2)
        if on_kill:
            on_kill()                             # a stop while the tool waits for this run to end
        time.sleep(kill_seconds / 2)
        ended.append(seed)
        return runner.RunResult(None, False, 0.2, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"),
                                interrupted=stop.is_set())
    monkeypatch.setattr(runner, "run", fake_run)
    monkeypatch.setattr(runner, "use_session_job", lambda: None)
    return ended


def test_an_ignored_stop_signal_stays_ignored_in_card_run(tmp_path, lib, monkeypatch):
    # R1: `nohup` (SIGHUP ignored) and any other inherited "ignore" are kept; the others still stop
    import signal
    from particula.__main__ import main
    names = ["SIGHUP"] if hasattr(signal, "SIGHUP") else []
    ign = getattr(signal, names[0]) if names else signal.SIGTERM        # Windows: SIGTERM stands in
    seen = {}
    old = signal.signal(ign, signal.SIG_IGN)
    try:
        def seed1():
            seen["ign"] = signal.getsignal(ign)
            seen["int"] = signal.getsignal(signal.SIGINT)
            if names:
                signal.raise_signal(signal.SIGTERM)
            else:
                signal.raise_signal(signal.SIGINT)
        _fake_runs(monkeypatch, seed1)
        card = card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "i.toml")
        code = main(["card", "run", card, "--exe", sys.executable, "--out", str(tmp_path / "run")])
        assert seen["ign"] is signal.SIG_IGN and signal.getsignal(ign) is signal.SIG_IGN
        assert seen["int"] is not signal.default_int_handler or not names     # SIGINT is ours during the run
        assert code == (143 if names else 130)
    finally:
        signal.signal(ign, old)


def test_a_second_stop_signal_waits_for_the_runs_to_end(tmp_path, lib, monkeypatch):
    # R2, in-process (both systems): a first SIGTERM from seed 1's thread, a second one while the
    # tool is printing that it stops the runs (the window a second signal from a job runner hits);
    # seed 2 takes 0.5 s to be killed. The command returns only after it ended, with code 143.
    import signal
    import particula.__main__ as M
    real_print = print

    def printing(*a, **k):
        if a and "stopping the runs" in str(a[0]):
            signal.raise_signal(signal.SIGTERM)
        real_print(*a, **k)
    monkeypatch.setattr(M, "print", printing, raising=False)
    ended = _fake_runs(monkeypatch, lambda: signal.raise_signal(signal.SIGTERM))
    card = card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "d.toml")
    out = tmp_path / "run"
    assert M.main(["card", "run", card, "--exe", sys.executable, "--out", str(out)]) == 143
    assert ended == [2]
    assert "stopped with SIGTERM" in (out / "report.txt").read_text(encoding="utf-8")


def test_a_second_ctrl_c_in_run_plan_waits_for_the_runs_to_end(tmp_path, lib, monkeypatch):
    # R2, the library path: a second Ctrl+C while it logs that it stops the runs, and a third
    # while it waits for them
    import _thread
    seen = []

    def log(m):
        if "stopping the runs" in m:
            seen.append(m)
            _thread.interrupt_main()
            time.sleep(0.05)
    ended = _fake_runs(monkeypatch, _thread.interrupt_main, on_kill=_thread.interrupt_main)
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "c.toml")))
    rep = C.run_plan(plan, str(tmp_path / "run"), "x.exe", log=log)
    assert seen and rep["interrupted"] and ended == [2]
    assert os.path.isfile(tmp_path / "run" / "report.txt")


def _stand_in(tmp_path):
    """A stand-in program: a shell script that runs `sleep` (POSIX only)."""
    p = tmp_path / "standin.sh"
    p.write_text("#!/bin/sh\nexec sleep 60\n", encoding="utf-8")
    p.chmod(0o755)
    return str(p)


def _start_card_run(tmp_path, exe, stdout=subprocess.DEVNULL, seeds=2, name="sleep"):
    psutil = pytest.importorskip("psutil")
    card = card_file(tmp_path, MONO + f"seeds = {seeds}\nparallel = {seeds}\n", "p.toml")
    tools = os.path.dirname(os.path.dirname(os.path.abspath(C.__file__)))
    out = tmp_path / "runp"
    parent = subprocess.Popen([sys.executable, "-m", "particula", "card", "run", card, "--exe", exe, "--out",
                               str(out)], cwd=tools, stdout=stdout, stderr=subprocess.DEVNULL)
    kids = []
    for _ in range(300):
        try:
            kids = [c.pid for c in psutil.Process(parent.pid).children(recursive=True)
                    if c.name().lower().startswith(name)]
        except psutil.NoSuchProcess:
            break
        if len(kids) == seeds:
            break
        time.sleep(0.1)
    return parent, kids, out


def _end(parent, kids):
    import psutil
    if parent.poll() is None:
        parent.kill()
        parent.wait()
    for k in kids:
        try:
            psutil.Process(k).kill()
        except psutil.Error:
            pass


POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="POSIX only: on Windows a signal sent to another "
                                "process is TerminateProcess (an outright kill), not one the tool can handle")


@POSIX_ONLY
@pytest.mark.parametrize("signame, gap, code", [("SIGTERM", 0.02, 143), ("SIGTERM", 0.001, 143), ("SIGINT", 0.2, 130)])
def test_two_stop_signals_leave_no_program_running(tmp_path, lib, signame, gap, code):
    import signal
    parent, kids, out = _start_card_run(tmp_path, _stand_in(tmp_path))
    try:
        assert len(kids) == 2
        sig = getattr(signal, signame)
        parent.send_signal(sig)
        time.sleep(gap)
        parent.send_signal(sig)
        assert parent.wait(timeout=60) == code
        assert not any(_alive(k) for k in kids)          # dead before the command ended
        assert (out / "report.txt").is_file()
    finally:
        _end(parent, kids)


@POSIX_ONLY
@pytest.mark.skipif(not os.environ.get("PARTICULA_EXE"), reason="needs PARTICULA_EXE")
def test_two_sigterms_leave_no_real_program_running(tmp_path, lib):
    import signal
    parent, kids, out = _start_card_run(tmp_path, os.environ["PARTICULA_EXE"], name="particula")
    try:
        assert len(kids) == 2
        time.sleep(2.0)
        parent.send_signal(signal.SIGTERM)
        time.sleep(0.02)
        parent.send_signal(signal.SIGTERM)
        assert parent.wait(timeout=60) == 143
        assert not any(_alive(k) for k in kids)
        assert (out / "report.txt").is_file()
    finally:
        _end(parent, kids)


@POSIX_ONLY
def test_a_closed_terminal_still_gives_the_report_and_exit_129(tmp_path, lib):
    # R6: stdout a pipe whose reader is gone (as a closed terminal), then SIGHUP
    import signal
    parent, kids, out = _start_card_run(tmp_path, _stand_in(tmp_path), stdout=subprocess.PIPE)
    try:
        assert len(kids) == 2
        parent.stdout.close()
        parent.send_signal(signal.SIGHUP)
        assert parent.wait(timeout=60) == 129
        assert not any(_alive(k) for k in kids)
        assert (out / "report.txt").is_file()
    finally:
        _end(parent, kids)


def test_a_stop_signal_while_the_report_is_printed_keeps_the_first_exit_code(tmp_path, lib, monkeypatch):
    # R2: a SIGTERM stops the run; a Ctrl+C while the report is printed is absorbed: still 143
    import signal
    import particula.__main__ as M
    real_print = print

    def printing(*a, **k):
        if a and "Pour and tap" in str(a[0]) or (a and "stopped with SIGTERM" in str(a[0]) and k.get("end") == ""):
            signal.raise_signal(signal.SIGINT)
        real_print(*a, **k)
    monkeypatch.setattr(M, "print", printing, raising=False)
    _fake_runs(monkeypatch, lambda: signal.raise_signal(signal.SIGTERM))
    card = card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "r.toml")
    assert M.main(["card", "run", card, "--exe", sys.executable, "--out", str(tmp_path / "run")]) == 143


def test_a_dead_terminal_does_not_stop_card_run_from_reporting(tmp_path, lib, monkeypatch):
    # R6, in-process (both systems): every print fails as on a closed terminal; the report is
    # still written and the exit code is the signal's
    import signal
    import particula.__main__ as M

    def dead(*a, **k):
        raise OSError(5, "Input/output error")
    monkeypatch.setattr(M, "print", dead, raising=False)
    monkeypatch.setattr(M, "_silence", lambda stream: None)          # leave the test's own streams alone
    _fake_runs(monkeypatch, lambda: signal.raise_signal(signal.SIGTERM))
    card = card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "h.toml")
    out = tmp_path / "run"
    assert M.main(["card", "run", card, "--exe", sys.executable, "--out", str(out)]) == 143
    assert (out / "report.txt").is_file()


# --- pre-release review S1 to S3: a stop at the edges of `card run` -----------------------------------
def _stop_as_a_seed_is_started(monkeypatch, at, raise_it):
    """run_plan's pool: raise_it() in the main thread just after seed number `at` was handed to it
    (the worst moment: run_plan does not hold its future yet). raise_it waits for that seed's run
    to have started, so that there is a run to stop however late its worker is scheduled."""
    import concurrent.futures as cf
    pools = []

    class Pool(cf.ThreadPoolExecutor):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.handed = 0
            pools.append(self)

        def submit(self, *a, **k):
            f = super().submit(*a, **k)
            self.handed += 1
            if self.handed == at:
                raise_it()
            return f
    monkeypatch.setattr(C.cf, "ThreadPoolExecutor", Pool)
    return pools


def test_a_stop_signal_while_the_seeds_are_started_stops_them_and_reports(tmp_path, lib, monkeypatch):
    # S1: the signal lands while the seeds are handed to the pool. The seed already started is
    # stopped and has ended before the command returns, the third is never started, and the report
    # is written.
    import signal
    import particula.__main__ as M
    started = threading.Event()
    pools = _stop_as_a_seed_is_started(monkeypatch, 2, lambda: (started.wait(10), signal.raise_signal(signal.SIGTERM)))
    ended = _fake_runs(monkeypatch, lambda: None, wait_for_others=False, started=started)
    card = card_file(tmp_path, MONO + "seeds = 3\nparallel = 3\n", "s.toml")
    out = tmp_path / "run"
    assert M.main(["card", "run", card, "--exe", sys.executable, "--out", str(out)]) == 143
    assert ended == [2]
    assert pools[0].handed == 2
    assert not any(t.is_alive() for t in pools[0]._threads)
    assert "stopped with SIGTERM" in (out / "report.txt").read_text(encoding="utf-8")


def test_ctrl_c_while_the_seeds_are_started_in_run_plan(tmp_path, lib, monkeypatch):
    # S1, the library path
    import signal
    old = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        started = threading.Event()
        pools = _stop_as_a_seed_is_started(monkeypatch, 2, lambda: (started.wait(10), signal.raise_signal(signal.SIGINT)))
        ended = _fake_runs(monkeypatch, lambda: None, wait_for_others=False, started=started)
        plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + "seeds = 3\nparallel = 3\n", "l.toml")))
        rep = C.run_plan(plan, str(tmp_path / "run"), "x.exe", log=lambda m: None)
    finally:
        signal.signal(signal.SIGINT, old)
    assert rep["interrupted"] and rep["stopped_by"] == "Ctrl+C" and ended == [2]
    assert not any(t.is_alive() for t in pools[0]._threads)
    assert os.path.isfile(tmp_path / "run" / "report.txt")


@pytest.mark.parametrize("where", ["shutdown", "build", "write"])
def test_a_stop_signal_after_the_last_seed_ended_still_gives_the_whole_report(tmp_path, lib, monkeypatch, where):
    # S2: every seed has ended; the signal lands while the pool is closed, while the report is
    # built, or half-way through writing it (report.txt there, report.json empty, no seeds.csv).
    # All three files are whole afterwards and the exit code is the signal's.
    import signal
    import particula.__main__ as M
    from particula import report as R
    fired = []

    def once():
        if not fired:
            fired.append(where)
            signal.raise_signal(signal.SIGTERM)

    def fake_run(exe, params, wd, *, stop=None, seed=None, **k):
        os.makedirs(wd, exist_ok=True)
        return runner.RunResult(5, False, 0.1, wd, os.path.join(wd, "Output1"), os.path.join(wd, "run.log"))
    monkeypatch.setattr(runner, "run", fake_run)
    monkeypatch.setattr(runner, "use_session_job", lambda: None)
    if where == "shutdown":
        import concurrent.futures as cf

        class Pool(cf.ThreadPoolExecutor):
            def shutdown(self, *a, **k):
                once()
                return super().shutdown(*a, **k)
        monkeypatch.setattr(C.cf, "ThreadPoolExecutor", Pool)
    elif where == "build":
        real_build = R.build
        monkeypatch.setattr(R, "build", lambda folder: (once(), real_build(folder))[1])
    else:
        real_write = R.write

        def write(rep, folder):
            real_write(rep, folder)
            if not fired:
                open(os.path.join(folder, "report.json"), "w").close()
                os.remove(os.path.join(folder, "seeds.csv"))
            once()
        monkeypatch.setattr(R, "write", write)
    card = card_file(tmp_path, MONO + "seeds = 2\nparallel = 2\n", "e.toml")
    out = tmp_path / "run"
    assert M.main(["card", "run", card, "--exe", sys.executable, "--out", str(out)]) == 143
    assert fired == [where]
    assert "stopped with SIGTERM after every seed had ended" in (out / "report.txt").read_text(encoding="utf-8")
    rep = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert rep["interrupted"] is True and rep["stopped_by"] == "SIGTERM"
    assert (out / "seeds.csv").stat().st_size > 0


def test_a_dead_pipe_is_found_when_the_report_is_printed_not_at_exit(monkeypatch):
    # S3: text that stays in Python's buffer fails only when Python flushes at exit (exit code
    # 120). `card run` flushes each print, so the dead stream is found, and silenced, at once.
    import particula.__main__ as M

    class Pipe(io.StringIO):
        dead = True

        def flush(self):
            if self.dead:
                raise OSError(22, "Invalid argument")
    silenced = []
    monkeypatch.setattr(M, "_silence", silenced.append)
    pipe = Pipe()
    monkeypatch.setattr(sys, "stdout", pipe)
    try:
        M._say("the report\n", end="")
    finally:
        pipe.dead = False
    assert silenced == [pipe]
