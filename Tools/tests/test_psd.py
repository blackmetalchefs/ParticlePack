"""Tests for particula.psd. Expected values are worked out by hand in the comments; all data are
made up. Tolerance: rel 1e-12 wherever the answer is a ratio of a few floating-point operations
(round-off is ~1e-16 per operation, so 1e-12 leaves room without hiding a wrong formula, whose
errors here are at least 1e-2). Percentiles are discrete row values and are compared exactly."""
import json
import math

import numpy as np
import pytest

from particula import psd as P

TOL = 1e-12


def rows(psd):
    return [(round(d, 12), p) for d, p in psd.normalised().rows]


# --- building -------------------------------------------------------------------------------
def test_two_monosized_cuts_equal_weight_give_8_to_1():
    # d = 1 and 2, equal weight: volume per particle 1 : 8, so counts 8 : 1 -> 8/9 and 1/9.
    psd = P.from_cuts([P.Cut(0.5, [1.0]), P.Cut(0.5, [2.0])], unit_um=1)
    (d1, p1), (d2, p2) = psd.normalised().rows
    assert (d1, d2) == (1.0, 2.0)
    assert p1 == pytest.approx(8 / 9, rel=TOL) and p2 == pytest.approx(1 / 9, rel=TOL)


def test_measured_cuts_hold_the_weight_split():
    # cut A measured 1, 1, 2 um: mean d^3 = 10/3; cut B measured 3 um: 27. Equal weight:
    # N_A : N_B = (1/2)/(10/3) : (1/2)/27 = 81 : 10. Rows: A 27/91 each, B 10/91.
    psd = P.from_cuts([P.Cut(0.5, [1, 1, 2], name="A"), P.Cut(0.5, [3], name="B")], unit_um=1)
    p = psd.normalised().proportions
    assert p == pytest.approx([27 / 91, 27 / 91, 27 / 91, 10 / 91], rel=TOL)
    # invariant: volume share per cut equals the weight fraction
    v = psd.volume_fractions()
    assert v[:3].sum() == pytest.approx(0.5, rel=TOL)


def test_unequal_weights_three_cuts():
    # monosized 1, 2, 4 with weights 0.2, 0.3, 0.5: N ~ 0.2/1, 0.3/8, 0.5/64
    # = 12.8, 2.4, 0.5 (times 1/64) -> 12.8/15.7, 2.4/15.7, 0.5/15.7
    psd = P.from_cuts([P.Cut(0.2, [1]), P.Cut(0.3, [2]), P.Cut(0.5, [4])], unit_um=1)
    assert psd.number_fractions() == pytest.approx([12.8 / 15.7, 2.4 / 15.7, 0.5 / 15.7], rel=TOL)


def test_density_turns_weight_into_volume():
    # same size, equal weight, densities 2 and 1: volumes 0.25 : 0.5, counts 1 : 2.
    psd = P.from_cuts([P.Cut(0.5, [1.0], density=2.0), P.Cut(0.5, [1.0], density=1.0)], unit_um=1)
    assert psd.number_fractions() == pytest.approx([1 / 3, 2 / 3], rel=TOL)


def test_unit_conversion():
    psd = P.from_cuts([P.Cut(1.0, [45.0, 90.0])], unit_um=45)
    assert psd.diameters.tolist() == [1.0, 2.0]
    assert psd.number_fractions() == pytest.approx([0.5, 0.5], rel=TOL)


def test_count_fraction_extra_keeps_its_share():
    # extra 0.5 um at 40 % of all particles; the 1 and 2 um cuts share 60 % as 8 : 1.
    psd = P.from_cuts([P.Cut(0.5, [1.0]), P.Cut(0.5, [2.0]),
                       P.Cut(count_fraction=0.4, diameters_um=[0.5])], unit_um=1)
    assert psd.number_fractions() == pytest.approx([0.6 * 8 / 9, 0.6 / 9, 0.4], rel=TOL)


def test_weight_fraction_extra_is_a_cut():
    # extra 0.5 um at 10 % weight, cut 1 um at 90 %: counts 0.9/1 : 0.1/0.125 = 0.9 : 0.8
    psd = P.from_cuts([P.Cut(0.9, [1.0]), P.Cut(0.1, [0.5])], unit_um=1)
    assert psd.number_fractions() == pytest.approx([0.9 / 1.7, 0.8 / 1.7], rel=TOL)


def test_binned_rows_use_bin_midpoints_and_counts():
    # 1.0 and 1.2 fall in [0, 2), 3.1 and 3.9 in [2, 4): rows (1, 1/2) and (3, 1/2)
    psd = P.from_cuts([P.Cut(1.0, [1.0, 1.2, 3.1, 3.9])], unit_um=1, rows="binned", bin_width_um=2)
    assert rows(psd) == [(1.0, 0.5), (3.0, 0.5)]


def test_binned_mix_keeps_weight_split_of_the_rows_written():
    psd = P.from_cuts([P.Cut(0.3, [9.0, 11.0, 12.5], name="c"), P.Cut(0.7, [1.1, 2.6, 2.9], name="f")],
                      unit_um=1, rows="binned", bin_edges_um=[0, 2, 4, 10, 14])
    v = psd.volume_fractions()
    coarse = sum(x for x, lab in zip(v, psd.labels) if lab == "c")
    assert coarse == pytest.approx(0.3, rel=TOL)


def test_laser_volume_distribution_converts_to_number():
    # 50 % volume at 1 um and 50 % at 2 um: counts 0.5/1 : 0.5/8 = 8 : 1
    psd = P.from_laser([1.0, 2.0], [50, 50], unit_um=1)
    assert psd.number_fractions() == pytest.approx([8 / 9, 1 / 9], rel=TOL)
    nb = P.from_laser([1.0, 2.0], [30, 70], unit_um=1, basis="number")
    assert nb.number_fractions() == pytest.approx([0.3, 0.7], rel=TOL)


def test_laser_cut_mixed_with_measured_cut():
    # laser number 50/50 at 1 and 2 um (mean d^3 4.5) and a measured 3 um cut (27),
    # equal weight: N_laser : N_3 = 1/4.5 : 1/27 = 6 : 1 -> rows 3/7, 3/7, 1/7
    psd = P.from_cuts([P.Cut(0.5, laser={"sizes_um": [1, 2], "percent": [50, 50], "basis": "number"}),
                       P.Cut(0.5, [3.0])], unit_um=1)
    assert psd.number_fractions() == pytest.approx([3 / 7, 3 / 7, 1 / 7], rel=TOL)


@pytest.mark.parametrize("cuts,msg", [
    ([P.Cut(0.5, [1.0]), P.Cut(0.4, [2.0])], "sum to"),
    ([P.Cut(1.0, [1.0]), P.Cut(count_fraction=1.0, diameters_um=[0.5])], "count fractions"),
    ([P.Cut(0.5, [1.0], density=2.0), P.Cut(0.5, [1.0])], "density"),
    ([P.Cut(1.0, [-1.0])], "positive"),
])
def test_bad_input_is_refused(cuts, msg):
    with pytest.raises(ValueError, match=msg):
        P.from_cuts(cuts, unit_um=1)


# --- files ----------------------------------------------------------------------------------
def test_read_accepts_bom_crlf_blank_lines_and_comments(tmp_path):
    f = tmp_path / "a.txt"
    f.write_bytes("﻿1.5,0.25\r\n\r\n- note\r\n0.5,0.75\r\n".encode("utf-8"))
    psd = P.read_psd(str(f))
    assert psd.rows == [(1.5, 0.25), (0.5, 0.75)]


def test_read_reports_line_number(tmp_path):
    f = tmp_path / "bad.txt"
    f.write_text("1,0.5\n\n2;0.5\n")
    with pytest.raises(ValueError, match="line 3"):
        P.read_psd(str(f))


def test_write_normalises_drops_zero_rows_and_round_trips(tmp_path):
    f = tmp_path / "sub" / "w.txt"
    P.write_psd(str(f), [(1.0, 3.0), (0.3, 0.0), (2.0 / 3.0, 1.0)])
    raw = f.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf") and b"\r" not in raw and raw.endswith(b"\n")
    back = P.read_psd(str(f))
    assert back.rows == [(1.0, 0.75), (2.0 / 3.0, 0.25)]   # repr keeps every digit
    assert back.proportions.sum() == pytest.approx(1.0, rel=TOL)


# --- describing -----------------------------------------------------------------------------
def test_describe_percentiles_by_hand():
    # d = 1, 2, 3 with equal counts. Number CDF 1/3, 2/3, 1 -> d10 1, d50 2, d90 3.
    # Volume weights 1, 8, 27 (/36): CDF 0.028, 0.25, 1 -> d10 2, d50 3, d90 3.
    psd = P.PSD([3.0, 1.0, 2.0], [1, 1, 1])
    info = P.describe(psd, unit_um=10)
    assert (info["d10_number"], info["d50_number"], info["d90_number"]) == (1.0, 2.0, 3.0)
    assert (info["d10_volume"], info["d50_volume"], info["d90_volume"]) == (2.0, 3.0, 3.0)
    assert (info["min"], info["max"], info["d50_number_um"]) == (1.0, 3.0, 20.0)


def test_container_diameter_three_coarsest_across():
    psd = P.PSD([0.5, 1.2, 2.0], [1, 1, 0])     # zero row is not sampled, so 1.2 is the max
    assert P.container_diameter(psd) == pytest.approx(3.6, rel=TOL)
    assert P.container_diameter(psd, 5) == pytest.approx(6.0, rel=TOL)


# --- comparing a pack -----------------------------------------------------------------------
def test_compare_pack_counts_and_sampling_sd(tmp_path):
    # 100 requested from 50/50 rows at 1 and 2: expected 50 each, sd sqrt(100*0.5*0.5) = 5.
    # Saved 50 small, 30 large: shortfall 0 and 20, z 0 and 4.
    res_file = tmp_path / "Results.dat"
    lines = ["Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY "
             "ScaleZ Mass Density Volume SurfaceArea"]
    for i, d in enumerate([1.0] * 50 + [2.0] * 30):
        lines.append(f"B1-G1-I{i} 0 0 0 0 0 0 {d} {d} {d} 1 1 1 1")
    res_file.write_text("\n".join(lines) + "\n")
    psd = P.PSD([1.0, 2.0], [0.5, 0.5])
    res = P.compare_pack(str(res_file), psd, 100)
    assert (res["saved"], res["lost"], res["unmatched"]) == (80, 20, 0)
    small, large = res["classes"]
    assert (small["expected"], small["saved"], small["sd"]) == (50.0, 50, 5.0)
    assert (large["shortfall"], large["z"]) == (20.0, 4.0)
    assert "requested 100" in P.format_compare(res, 45)


def test_compare_pack_with_multiplier_and_unmatched():
    psd = P.PSD([1.0, 2.0], [0.5, 0.5])
    res = P.compare_pack(np.array([2.0, 4.0, 3.0]), psd, 4, multiplier=2.0)
    assert [c["saved"] for c in res["classes"]] == [1, 2]   # 3.0 goes to the 4.0 class (geom mid 2.83)
    assert res["unmatched"] == 1


def test_compare_pack_many_rows_uses_log_classes():
    d = np.linspace(1, 10, 100)
    psd = P.PSD(d, np.ones(100))
    res = P.compare_pack(d, psd, 100, max_classes=5)
    assert len(res["classes"]) == 5
    assert sum(c["expected"] for c in res["classes"]) == pytest.approx(100, rel=TOL)
    assert all(c["saved"] == pytest.approx(c["expected"], rel=TOL) for c in res["classes"])


# --- command line ---------------------------------------------------------------------------
def test_cli_make_and_describe(tmp_path, capsys):
    (tmp_path / "fine.txt").write_text("# diameters in um\n45\n\n45\n")
    spec = {"cuts": [{"name": "coarse", "weight_fraction": 0.5, "diameters_um": [90]},
                     {"name": "fine", "weight_fraction": 0.5, "diameters_file": "fine.txt"}]}
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(spec))
    out = tmp_path / "PDFs" / "mix.txt"
    assert P.main(["make", str(inp), "--unit-um", "45", "--out", str(out)]) == 0
    got = P.read_psd(str(out))
    # coarse 2 units vs fine 1 unit at equal weight: 1 : 8, fine split over its two rows
    assert got.diameters.tolist() == [2.0, 1.0, 1.0]
    assert got.proportions == pytest.approx([1 / 9, 4 / 9, 4 / 9], rel=TOL)
    assert P.main(["describe", str(out), "--unit-um", "45"]) == 0
    assert "container for 3 coarsest across: 6 units" in capsys.readouterr().out


def test_cli_refuses_unit_mismatch_and_unknown_keys(tmp_path):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps({"unit_um": 40, "cuts": [{"weight_fraction": 1, "diameters_um": [1]}]}))
    assert P.main(["make", str(inp), "--unit-um", "45", "--out", str(tmp_path / "x.txt")]) == 2
    inp.write_text(json.dumps({"cuts": [{"weight": 1, "diameters_um": [1]}]}))
    assert P.main(["make", str(inp), "--unit-um", "45", "--out", str(tmp_path / "x.txt")]) == 2


# --- review round 1 --------------------------------------------------------------------------
@pytest.mark.parametrize("diams,width,expect", [
    # 1.7/0.1 and 2.5/0.1 in floats are 16.999.. and 25.000..; bins k = 17 and 25
    ([1.7, 2.5], 0.1, [(1.75, 0.5), (2.55, 0.5)]),
    # 0.3 sits on an edge: bin [0.3, 0.4), not [0.2, 0.3)
    ([0.15, 0.3], 0.1, [(0.15, 0.5), (0.35, 0.5)]),
    # width 0.2: 0.6/0.2 = 2.9999999999999996 in floats, still bin k = 3 -> [0.6, 0.8)
    ([0.2, 0.39, 0.4, 0.6], 0.2, [(0.3, 0.5), (0.5, 0.25), (0.7, 0.25)]),
])
def test_binning_by_width_survives_round_off(diams, width, expect):
    psd = P.from_cuts([P.Cut(1.0, diams)], unit_um=1, rows="binned", bin_width_um=width)
    got = psd.normalised().rows
    assert [d for d, _ in got] == pytest.approx([d for d, _ in expect], rel=TOL)
    assert [p for _, p in got] == pytest.approx([p for _, p in expect], rel=TOL)


def test_binning_by_edges_puts_edge_value_in_upper_bin():
    psd = P.from_cuts([P.Cut(1.0, [0.15, 0.3])], unit_um=1, rows="binned",
                      bin_edges_um=[0, 0.1, 0.2, 0.3, 0.4])
    assert psd.diameters.tolist() == pytest.approx([0.15, 0.35], rel=TOL)


def test_binned_unequal_counts_by_hand():
    # 1.0, 1.2, 1.4 in [0, 2) and 3.1 in [2, 4): rows (1, 3/4) and (3, 1/4)
    psd = P.from_cuts([P.Cut(1.0, [1.0, 1.2, 1.4, 3.1])], unit_um=1, rows="binned", bin_width_um=2)
    assert rows(psd) == [(1.0, pytest.approx(0.75, rel=TOL)), (3.0, pytest.approx(0.25, rel=TOL))]


@pytest.mark.parametrize("kwargs,msg", [
    ({"rows": "binned", "bin_width_um": 1, "bin_diameter": "midpoint"}, "bin_diameter"),
    ({"rows": "Binned", "bin_width_um": 1}, "rows"),
    ({"rows": "binned", "bin_width_um": 0}, "bin_width_um"),
    ({"rows": "binned", "bin_width_um": -1}, "bin_width_um"),
])
def test_from_cuts_refuses_bad_options(kwargs, msg):
    with pytest.raises(ValueError, match=msg):
        P.from_cuts([P.Cut(1.0, [1.0, 2.0])], unit_um=1, **kwargs)


@pytest.mark.parametrize("bad", [{"extra": []}, {"row": "binned"}, {"bin_diamter": "mean"}])
def test_from_json_refuses_unknown_top_level_keys(bad):
    spec = {"cuts": [{"weight_fraction": 1, "diameters_um": [1.0]}], **bad}
    with pytest.raises(ValueError, match=next(iter(bad))):
        P.from_json(spec, unit_um=1)


def test_volume_percentile_uses_d_cubed():
    # d = 1, 2 with counts 0.85, 0.15. By d^3: 0.85 vs 1.2 -> CDF at d=1 is 0.415 < 0.5, d50 = 2.
    # (By d^2 it would be 0.85 vs 0.6 -> 0.586, d50 = 1.)
    info = P.describe(P.PSD([1.0, 2.0], [0.85, 0.15]))
    assert info["d50_volume"] == 2.0


def test_percentile_when_cdf_is_exactly_the_fraction():
    # number CDF is exactly 0.5 at d = 1; the program's rule (first row with CDF >= u) gives 1
    info = P.describe(P.PSD([1.0, 2.0], [1, 1]))
    assert info["d50_number"] == 1.0


def test_mean_number_is_weighted():
    # 0.75 * 1 + 0.25 * 3 = 1.5 (an unweighted mean would be 2)
    assert P.describe(P.PSD([1.0, 3.0], [3, 1]))["mean_number"] == pytest.approx(1.5, rel=TOL)


@pytest.mark.parametrize("text,msg", [
    ("  -2,0.5\n1,1\n", "line 1: diameter"),     # indented, and '-' then a digit: a row
    ("1_0,0.5\n", "line 1"),
    ("1,1\n0,0.5\n", "line 2: diameter"),
    ("1,1\n-2,0.5\n", "line 2: diameter"),
    ("1,1\n2,-0.5\n", "line 2: proportion"),
    ("0,0\n-0.01,0\n", "no row with a positive proportion"),
    ("nan,1\n", "line 1"),
])
def test_read_psd_is_as_strict_as_the_program(tmp_path, text, msg):
    f = tmp_path / "p.txt"
    f.write_text(text)
    with pytest.raises(ValueError, match=msg) as err:
        P.read_psd(str(f))
    assert "p.txt" in str(err.value)


def _cli_make(tmp_path, spec):
    inp = tmp_path / "in.json"
    inp.write_text(json.dumps(spec))
    return P.main(["make", str(inp), "--unit-um", "1", "--out", str(tmp_path / "o.txt")])


@pytest.mark.parametrize("spec", [
    {"cuts": [{"weight_fraction": 1, "density_g_cm3": 0, "diameters_um": [1]}]},
    {"cuts": [{"weight_fraction": 1, "density_g_cm3": -2, "diameters_um": [1]}]},
    {"rows": "binned", "bin_width_um": 0, "cuts": [{"weight_fraction": 1, "diameters_um": [1, 2]}]},
    {"rows": "binned", "bin_width_um": -1, "cuts": [{"weight_fraction": 1, "diameters_um": [1, 2]}]},
    [{"weight_fraction": 1, "diameters_um": [1]}],
    {"cuts": [{"weight_fraction": "1", "diameters_um": [1]}]},
    {"cuts": [{"weight_fraction": 1, "diameters_um": ["12", "13"]}]},
    {"cuts": [{"weight_fraction": 1, "diameters_um": [1], "laser": None}], "extras": [{"count_fraction": 0.1}]},
])
def test_cli_bad_input_gives_error_line_and_exit_2(tmp_path, capsys, spec):
    assert _cli_make(tmp_path, spec) == 2
    assert capsys.readouterr().err.startswith("error:")


def test_cli_compare_refuses_empty_results_and_bad_classes(tmp_path, capsys):
    psd_file = P.write_psd(str(tmp_path / "p.txt"), [(1.0, 1.0)])
    empty = tmp_path / "Results.dat"
    empty.write_text("")
    assert P.main(["compare", str(empty), psd_file, "--requested", "10"]) == 2
    assert capsys.readouterr().err.startswith("error:")
    empty.write_text("Name ScaleX\nB1-G1-I1 1.0\n")
    for k in ("0", "-3"):
        assert P.main(["compare", str(empty), psd_file, "--requested", "10", "--classes", k]) == 2
        assert capsys.readouterr().err.startswith("error:")
    assert P.main(["compare", str(empty), psd_file, "--requested", "10"]) == 0


def test_read_psd_drops_zero_proportion_padding_rows(tmp_path):
    # the files shipped with 1.3 pad their tables with rows like these; none can be sampled
    f = tmp_path / "padded.txt"
    f.write_text("-0.01,0\n0,0\n1,0.5\n- a comment\n2,0.5\n3,0\n")
    psd = P.read_psd(str(f))
    assert list(psd.diameters) == [1.0, 2.0]
    assert list(psd.proportions) == [0.5, 0.5]


def test_weights_typed_as_rounded_percentages_are_rescaled():
    # three cuts whose rounded weights sum to 0.998 give the same PSD as the exact thirds;
    # a sum of 0.99 is still refused
    exact = P.from_cuts([P.Cut(1 / 3, [1.0]), P.Cut(1 / 3, [2.0]), P.Cut(1 / 3, [4.0])], 1)
    rounded = P.from_cuts([P.Cut(0.3327, [1.0]), P.Cut(0.3327, [2.0]), P.Cut(0.3326, [4.0])], 1)
    assert rounded.proportions == pytest.approx(exact.proportions, rel=1e-3)
    assert sum(rounded.proportions) == pytest.approx(1.0, rel=TOL)
    with pytest.raises(ValueError, match="sum to"):
        P.from_cuts([P.Cut(0.33, [1.0]), P.Cut(0.33, [2.0]), P.Cut(0.33, [4.0])], 1)


# --- release review A4: an indented comment, as the program reads it ---------------------------
def test_indented_comment_is_a_comment_as_in_the_program(tmp_path):
    # the program trims each line, then a leading '-' not followed by a digit or '.' is a comment
    f = tmp_path / "p.txt"
    f.write_text(" - indented note\n\t-tab note\n  1,1\n")
    assert P.read_psd(str(f)).rows == [(1.0, 1.0)]


# --- release review A7: PDF Offset and Use Volume Proportion ---------------------------------
def test_sampled_rows_apply_volume_conversion_then_multiplier_then_offset():
    # File rows d = 1 and 2 with proportions 0.5, 0.5. As volume shares the number shares are
    # 0.5/1 : 0.5/8 = 8/9 : 1/9, from the FILE diameters. Then d * 2 + 0.5 = 2.5 and 4.5.
    # (Converting with the final diameters would give 4.5^3 : 2.5^3 = 0.854 : 0.146 instead.)
    rows = P.sampled_rows(P.PSD([1.0, 2.0], [0.5, 0.5]), multiplier=2.0, offset=0.5,
                          volume_proportion=True)
    assert list(rows.diameters) == [2.5, 4.5]
    assert rows.proportions == pytest.approx([8 / 9, 1 / 9], rel=TOL)


def test_compare_pack_with_offset_and_volume_proportion():
    # 90 requested; shares 8/9 and 1/9 -> expected 80 and 10, sd sqrt(90 * 8/9 * 1/9) = sqrt(80/9).
    # Saved 80 grains of 2.5 and 7 of 4.5 -> shortfalls 0 and 3; no saved diameter is off a row.
    psd = P.PSD([1.0, 2.0], [0.5, 0.5])
    saved = np.array([2.5] * 80 + [4.5] * 7)
    res = P.compare_pack(saved, psd, 90, multiplier=2.0, offset=0.5, volume_proportion=True)
    small, large = res["classes"]
    assert (small["expected"], small["saved"]) == (pytest.approx(80, rel=TOL), 80)
    assert (large["expected"], large["saved"]) == (pytest.approx(10, rel=TOL), 7)
    assert large["sd"] == pytest.approx(math.sqrt(80 / 9), rel=TOL)
    assert res["unmatched"] == 0
    # number proportions, no offset: expected 45 and 45, and every saved grain is off a row
    plain = P.compare_pack(saved, psd, 90)
    assert [c["expected"] for c in plain["classes"]] == [45.0, 45.0]
    assert plain["unmatched"] == 87


def test_offset_that_makes_a_diameter_zero_is_refused():
    with pytest.raises(ValueError, match="PDF Offset"):
        P.compare_pack(np.array([1.0]), P.PSD([1.0, 2.0], [1, 1]), 2, offset=-1.0)


def test_cli_compare_takes_offset_and_volume_proportion(tmp_path, capsys):
    psd_file = P.write_psd(str(tmp_path / "p.txt"), [(1.0, 0.5), (2.0, 0.5)])
    res = tmp_path / "Results.dat"
    res.write_text("Name ScaleX\n" + "".join(f"B1-G1-I{i} {d}\n" for i, d in
                                              enumerate([2.5] * 80 + [4.5] * 10)))
    assert P.main(["compare", str(res), psd_file, "--requested", "90", "--multiplier", "2",
                   "--offset", "0.5", "--volume-proportion"]) == 0
    out = capsys.readouterr().out
    assert "saved diameters not within 0.1% of a PSD row: 0" in out
    assert " 80.0 " in out and " 10.0 " in out


def test_compare_pack_counts_grains_hidden_by_disappear_at_bottom_as_accounted_for(tmp_path, capsys):
    # 100 requested, 20 hidden by Disappear At Bottom, 80 saved (40 + 40) from 50/50 rows: lost 0;
    # expected 40 each from the 80 that stay, sd sqrt(80 x 0.5 x 0.5) = sqrt(20)
    res_file = tmp_path / "Results.dat"
    lines = ["Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY "
             "ScaleZ Mass Density Volume SurfaceArea"]
    for i, d in enumerate([1.0] * 40 + [2.0] * 40):
        lines.append(f"B1-G1-I{i} 0 0 0 0 0 0 {d} {d} {d} 1 1 1 1")
    res_file.write_text("\n".join(lines) + "\n")
    psd = P.PSD([1.0, 2.0], [0.5, 0.5])
    assert P.compare_pack(str(res_file), psd, 100)["lost"] == 20          # without the key: lost
    res = P.compare_pack(str(res_file), psd, 100, disappeared=20)
    assert (res["saved"], res["lost"], res["disappeared"]) == (80, 0, 20)
    assert [(c["expected"], c["shortfall"]) for c in res["classes"]] == [(40.0, 0.0), (40.0, 0.0)]
    assert res["classes"][0]["sd"] == pytest.approx(math.sqrt(20))
    assert "hidden by Disappear At Bottom 20" in P.format_compare(res)
    with pytest.raises(ValueError, match="disappeared"):
        P.compare_pack(str(res_file), psd, 100, disappeared=101)
    # the command line reads the key from the RunInfo.json beside the results; absent = 0
    pf = tmp_path / "Mix.txt"
    P.write_psd(str(pf), psd)
    (tmp_path / "RunInfo.json").write_text('{"requested_grains": 100, "disappeared_grains": 20}')
    assert P.main(["compare", str(res_file), str(pf), "--requested", "100"]) == 0
    assert "lost 0" in capsys.readouterr().out
    (tmp_path / "RunInfo.json").write_text('{"requested_grains": 100}')
    assert P.main(["compare", str(res_file), str(pf), "--requested", "100"]) == 0
    assert "lost 20" in capsys.readouterr().out


def test_compare_on_the_poured_file_does_not_use_the_final_hidden_count(tmp_path, capsys):
    # 100 requested; RunInfo says 30 hidden (final pack, 70 saved); the poured pack holds 90:
    # 100 - 90 - 30 would be -20. For the poured file the hidden count is not known: missing 10
    hdr = ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY "
           "ScaleZ Mass Density Volume SurfaceArea")
    for name, n in (("Results_poured.dat", 90), ("Results.dat", 70)):
        (tmp_path / name).write_text(hdr + "\n" + "\n".join(f"B1-G1-I{i} 0 0 0 0 0 0 1 1 1 1 1 1 1" for i in range(n)) + "\n")
    (tmp_path / "RunInfo.json").write_text('{"requested_grains": 100, "disappeared_grains": 30}')
    pf = tmp_path / "Mix.txt"
    P.write_psd(str(pf), P.PSD([1.0], [1.0]))
    assert P.main(["compare", str(tmp_path / "Results_poured.dat"), str(pf), "--requested", "100"]) == 0
    out = capsys.readouterr().out
    assert "missing 10 (lost or hidden: the Disappear At Bottom count is not known for this pack)" in out
    assert "lost -" not in out and "hidden by" not in out
    assert P.main(["compare", str(tmp_path / "Results.dat"), str(pf), "--requested", "100"]) == 0
    assert "hidden by Disappear At Bottom 30  saved 70  lost 0" in capsys.readouterr().out
    # a hidden count that does not fit the pack never gives a negative lost
    res = P.compare_pack(str(tmp_path / "Results_poured.dat"), P.PSD([1.0], [1.0]), 100, disappeared=30)
    assert res["lost"] is None and res["missing"] == 10 and "lost -" not in P.format_compare(res)


def test_compare_with_too_small_a_requested_count_prints_no_negative_count(tmp_path, capsys):
    hdr = ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY "
           "ScaleZ Mass Density Volume SurfaceArea")
    res_file = tmp_path / "Results_poured.dat"
    res_file.write_text(hdr + "\n" + "\n".join(f"B1-G1-I{i} 0 0 0 0 0 0 1 1 1 1 1 1 1" for i in range(60)) + "\n")
    pf = tmp_path / "Mix.txt"
    P.write_psd(str(pf), P.PSD([1.0], [1.0]))
    for f in (res_file,):
        assert P.main(["compare", str(f), str(pf), "--requested", "50"]) == 0
        out = capsys.readouterr().out
        first = out.splitlines()[0]             # the per-class shortfall below may be negative; the counts not
        assert not __import__("re").search(r"-\d", first) and "the saved pack holds 10 more grains than requested" in first
    res = P.compare_pack(str(res_file), P.PSD([1.0], [1.0]), 50)
    assert res["lost"] is None and "holds 10 more grains" in P.format_compare(res)
