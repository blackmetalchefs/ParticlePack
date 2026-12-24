"""Tests for particula.importers. All files are made up. Expected values are worked out by hand in
the comments (edges, shares, geometric means); tolerance rel 1e-12 where the answer is a few
floating-point operations."""
import math

import numpy as np
import pytest

from particula import importers as I

TOL = 1e-12


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


# --- WingSALD .dat ------------------------------------------------------------------------------
DAT = ("\ufeffVERS#:V2.0\r\nPROG :WingSALD II:Version 3.4.8\r\nMODEL:SALD-2300\r\n"
       "DATE :25/03/10:09:30:00(-0700)\r\nS ID :1\r\nS #  :1\r\nOP1  :2.00-0.10i\r\nDBN  :1\r\n"
       "PSD1 ::5:3:U:0::\r\n"
       "   100:   100:    20\r\n    50:    80:    50\r\n    25:    30:    30\r\n"
       "  12.5:     0:     0\r\n     0:     0:     0\r\n")


def sald_set(tmp_path, std="3", dat=DAT, name="s.dat"):
    p = write(tmp_path, name, dat)
    if std is not None:
        write(tmp_path, name[:-4] + ".ocf", f"\ufeffarb_x:0\r\nstd:{std}\r\ndif_q:0\r\n")
    return p


def test_sald_dat_edges_and_shares(tmp_path):
    # edges 12.5 < 25 < 50 < 100 with cumulative 0, 30, 80, 100: channels [12.5,25] 30 %,
    # [25,50] 50 %, [50,100] 20 %; the diff column (row at the upper edge) agrees.
    sd = I.read(sald_set(tmp_path))
    assert sd.format == "sald_dat" and sd.basis == "volume" and sd.channel_sizes == "edges"
    nz = sd.share > 0
    assert sd.lower_um[nz].tolist() == [12.5, 25, 50]
    assert sd.upper_um[nz].tolist() == [25, 50, 100]
    assert sd.share[nz] == pytest.approx([0.3, 0.5, 0.2], rel=TOL)
    assert sd.sizes_um[nz] == pytest.approx([math.sqrt(12.5 * 25), math.sqrt(25 * 50), math.sqrt(5000)], rel=TOL)
    assert any("upper edge" in n for n in sd.notes)
    assert sd.meta["measured"].startswith("25/03/10")


def test_sald_dat_basis_needs_std3_or_an_explicit_basis(tmp_path):
    with pytest.raises(ValueError, match="std:0"):
        I.read(sald_set(tmp_path, std="0"))
    p = sald_set(tmp_path, std=None, name="n.dat")
    with pytest.raises(ValueError, match="basis"):
        I.read(p)
    assert I.read(p, basis="number").basis == "number"


def test_sald_dat_all_zero_mean_set_is_refused(tmp_path):
    zero = DAT.replace("   100:   100:    20", "   100:     0:     0").replace("    50:    80:    50", "    50:     0:     0") \
              .replace("    25:    30:    30", "    25:     0:     0")
    with pytest.raises(ValueError, match="all zero"):
        I.read(sald_set(tmp_path, dat=zero))


def test_sald_dat_row_count_must_match(tmp_path):
    with pytest.raises(ValueError, match="promises 6 rows"):
        I.read(sald_set(tmp_path, dat=DAT.replace("PSD1 ::5:", "PSD1 ::6:")))


def test_sald_csv_export(tmp_path):
    text = ('\ufeff"Meas Unit","Flow Cell with Sampler"\r\n"File Name ","x-0001"\r\n"Meas Date","2025/03/10 10:00:00(-0700)"\r\n'
            '\r\n"Median D","30"\r\n\r\n"Diam","Cum%","Diff%"\r\n"80","100","40"\r\n"40","60","60"\r\n'
            '"20","0","0"\r\n\r\n"Comment","----"\r\n')
    p = write(tmp_path, "x-0001.csv", text)
    write(tmp_path, "x-0001.ocf", "std:3\r\n")
    sd = I.read(p)
    # channels [20,40] 60 %, [40,80] 40 %
    assert sd.format == "sald_csv"
    assert sd.share.tolist() == pytest.approx([0.6, 0.4], rel=TOL)
    assert sd.sizes_um == pytest.approx([math.sqrt(800), math.sqrt(3200)], rel=TOL)


# --- generic tables -----------------------------------------------------------------------------
def test_messy_table_header_lines_units_summary_and_decimal_commas(tmp_path):
    text = ("Report of sample X\nOperator; nobody\n\n"
            "Size (mm);Volume % (differential)\n0,010;25,0\n0,020;50,0\n0,040;25,0\n\n"
            "Summary\nD50;0,02\nSpan;1,2\n")
    sd = I.read(write(tmp_path, "messy.csv", text))
    # sizes 10, 20, 40 um (mm x 1000), centres; shares 0.25, 0.5, 0.25 by volume
    assert sd.format == "table" and sd.basis == "volume" and sd.channel_sizes == "centres"
    assert sd.sizes_um == pytest.approx([10, 20, 40], rel=TOL)
    assert sd.share == pytest.approx([0.25, 0.5, 0.25], rel=TOL)
    joined = " ".join(sd.notes)
    assert "decimal commas" in joined and "skipped 4 line(s)" in joined and "summary block" in joined
    assert "CENTRES" in joined and "x 1000" in joined
    # number shares: v / d^3 = 0.25/1000 : 0.5/8000 : 0.25/64000 = 64 : 16 : 1
    psd = sd.to_psd(10.0)
    assert psd.number_fractions() == pytest.approx([64 / 81, 16 / 81, 1 / 81], rel=TOL)
    assert psd.diameters == pytest.approx([1, 2, 4], rel=TOL)


def test_cumulative_undersize_and_oversize_give_the_same_channels(tmp_path):
    under = I.read(write(tmp_path, "u.csv", "Size (um),Cum. passing (vol %)\n10,0\n20,25\n40,75\n80,100\n"))
    over = I.read(write(tmp_path, "o.csv", "Size (um),Cum. oversize (vol %)\n10,100\n20,75\n40,25\n80,0\n"))
    for sd in (under, over):
        # [10,20] 25 %, [20,40] 50 %, [40,80] 25 %
        assert sd.lower_um.tolist() == [10, 20, 40] and sd.upper_um.tolist() == [20, 40, 80]
        assert sd.share == pytest.approx([0.25, 0.5, 0.25], rel=TOL)
    assert any("oversize" in n for n in over.notes)


def test_cumulative_material_below_the_smallest_size_gets_a_channel(tmp_path):
    # Q(10) = 4 % (at most 5 % is placed below): a channel one log step below, [10^2/30, 10] =
    # [3.333, 10], with 4 %; [10, 30] 96 %
    sd = I.read(write(tmp_path, "c.csv", "Size um,Cumulative volume %\n10,4\n30,100\n"))
    assert sd.lower_um == pytest.approx([100 / 30, 10], rel=TOL) and sd.share == pytest.approx([0.04, 0.96], rel=TOL)
    assert any("below the smallest size" in n for n in sd.notes)


def test_cumulative_and_differential_alignment_is_reported(tmp_path):
    # differential at each row = cumulative step up to that size (row labelled by upper edge)
    sd = I.read(write(tmp_path, "a.csv", "Size (um),Cum vol %,Diff vol %\n10,0,0\n20,40,40\n40,100,60\n"))
    assert any("upper edge" in n for n in sd.notes)
    sd = I.read(write(tmp_path, "b.csv", "Size (um),Cum vol %,Diff vol %\n10,0,40\n20,40,60\n40,100,0\n"))
    assert any("lower edge" in n for n in sd.notes)


def test_falling_cumulative_with_a_bump_is_an_error(tmp_path):
    with pytest.raises(ValueError, match="must not decrease"):
        I.read(write(tmp_path, "bad.csv", "Size (um),Cum passing vol %\n10,0\n20,50\n40,40\n80,100\n"))


def test_unstated_basis_is_an_error_not_a_guess(tmp_path):
    p = write(tmp_path, "nb.csv", "Size (um),Diff %\n10,50\n20,50\n")
    with pytest.raises(ValueError, match="volume or by number"):
        I.read(p)
    assert I.read(p, basis="number").basis == "number"


def test_q_per_log_x_is_refused(tmp_path):
    with pytest.raises(ValueError, match="log"):
        I.read(write(tmp_path, "q.csv", "Size (um),q3/log x\n10,0.5\n20,0.5\n"))


def test_lower_and_upper_edge_columns(tmp_path):
    sd = I.read(write(tmp_path, "e.tsv", "Lower size (um)\tUpper size (um)\tNumber %\n1\t2\t30\n2\t4\t70\n"))
    assert sd.basis == "number" and sd.sizes_um == pytest.approx([math.sqrt(2), math.sqrt(8)], rel=TOL)


def test_single_size_column_as_edges_when_asked(tmp_path):
    p = write(tmp_path, "s.csv", "Size (um),Volume %\n10,20\n20,50\n40,30\n")
    sd = I.read(p, sizes="edges", edge_side="lower")
    # lower edges 10, 20, 40; last upper 40 x (40/20) = 80
    assert sd.lower_um.tolist() == [10, 20, 40] and sd.upper_um.tolist() == [20, 40, 80]
    sd = I.read(p, sizes="edges", edge_side="upper")
    # upper edges; first lower 10 / (20/10) = 5
    assert sd.lower_um.tolist() == [5, 10, 20]


def test_table_without_header_guesses_and_says_so(tmp_path):
    sd = I.read(write(tmp_path, "n.csv", "10,0\n20,50\n40,100\n"), format="table", basis="volume")
    assert sd.share == pytest.approx([0.5, 0.5], rel=TOL)
    assert any("guessed" in n for n in sd.notes)


def test_excel_table(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Laser result, sample B"])
    ws.append([])
    ws.append(["Particle size (µm)", "Volume %"])
    for row in ([5, 10], [10, 60], [20, 30]):
        ws.append(row)
    ws.append(["Total", 100])
    p = tmp_path / "t.xlsx"
    wb.save(p)
    sd = I.read(str(p))
    assert sd.sizes_um.tolist() == [5, 10, 20] and sd.share == pytest.approx([0.1, 0.6, 0.3], rel=TOL)


# --- LS 230 -------------------------------------------------------------------------------------
def test_ls230_lower_edges(tmp_path):
    text = ("LS 230\nFile name: test.$ls\nFluid: Water\n\n"
            "Channel Diameter (Lower) (um),Volume %\n10,20\n20,50\n40,30\n")
    sd = I.read(write(tmp_path, "ls.csv", text))
    # lower edges 10, 20, 40; last upper edge one log step above: 80
    assert sd.format == "ls230"
    assert sd.lower_um.tolist() == [10, 20, 40] and sd.upper_um.tolist() == [20, 40, 80]
    assert sd.share == pytest.approx([0.2, 0.5, 0.3], rel=TOL)
    assert any("not tested" in n for n in sd.notes)


# --- sieve --------------------------------------------------------------------------------------
def test_sieve_openings_with_pan(tmp_path):
    text = "Sieve opening (um),Weight retained (g)\n106,0\n75,10\n45,30\n0,10\n"
    sd = I.read(write(tmp_path, "sv.csv", text))
    # on 75: [75,106] 10/50; on 45: [45,75] 30/50; pan [22.5,45] 10/50 (half the smallest opening)
    assert sd.format == "sieve" and sd.basis == "volume"
    order = np.argsort(sd.lower_um)
    assert sd.lower_um[order].tolist() == [22.5, 45, 75]
    assert sd.upper_um[order].tolist() == [45, 75, 106]
    assert sd.share[order] == pytest.approx([0.2, 0.6, 0.2], rel=TOL)
    assert any("pan" in n and "assumed" in n for n in sd.notes)


def test_sieve_mesh_labels(tmp_path):
    sd = I.read(write(tmp_path, "m.csv", "Sieve cut (mesh),Weight %\n-325/+400,60\n-400/+635,40\n"))
    # -325/+400 = [38, 45] um; -400/+635 = [20, 38] um (ASTM E11)
    order = np.argsort(sd.lower_um)
    assert sd.lower_um[order].tolist() == [20, 38] and sd.upper_um[order].tolist() == [38, 45]
    assert sd.share[order] == pytest.approx([0.4, 0.6], rel=TOL)


def test_sieve_mesh_numbers_and_top_sieve_without_upper_edge(tmp_path):
    sd = I.read(write(tmp_path, "mn.csv", "Mesh,Retained (g)\n140,5\n200,15\n"))
    # on 140 (106 um): no sieve above, upper edge sqrt(2) x 106; on 200 (75 um): [75, 106]
    order = np.argsort(sd.lower_um)
    assert sd.lower_um[order].tolist() == [75, 106]
    assert sd.upper_um[order] == pytest.approx([106, 106 * math.sqrt(2)], rel=TOL)
    assert sd.share[order] == pytest.approx([0.75, 0.25], rel=TOL)


def test_unknown_mesh_number_is_refused(tmp_path):
    with pytest.raises(ValueError, match="ASTM E11"):
        I.read(write(tmp_path, "x.csv", "Mesh,Retained (g)\n141,5\n200,15\n"))


# --- measured diameters -------------------------------------------------------------------------
def test_diameter_list_with_comments_and_units(tmp_path):
    sd = I.read(write(tmp_path, "d.csv", "# from ImageJ\nECD (µm)\n10\n20\n30\n"))
    assert sd.kind == "diameters" and sd.basis == "number"
    assert sd.diameters_um.tolist() == [10, 20, 30]


def test_diameters_from_one_of_several_columns(tmp_path):
    p = write(tmp_path, "d2.csv", "Label,Area,Feret (um)\n1,5,10\n2,6,12\n")
    sd = I.read(p, format="diameters")
    assert sd.diameters_um.tolist() == [10, 12]
    with pytest.raises(ValueError, match="column"):
        I.read(write(tmp_path, "d3.csv", "A,B\n1,2\n3,4\n"), format="diameters")


def test_pixels_are_refused(tmp_path):
    with pytest.raises(ValueError, match="pixels"):
        I.read(write(tmp_path, "px.csv", "diameter (px)\n10\n12\n"), format="diameters")


def test_diameters_make_the_psd_rows(tmp_path):
    sd = I.read(write(tmp_path, "d.txt", "45\n90\n"))
    psd = sd.to_psd(45.0)
    assert psd.diameters.tolist() == [1.0, 2.0] and psd.number_fractions() == pytest.approx([0.5, 0.5])


# --- detection and refusals ---------------------------------------------------------------------
def test_unreadable_file_fails_clearly(tmp_path):
    with pytest.raises(ValueError, match="no block of numeric rows"):
        I.read(write(tmp_path, "z.csv", "hello\nworld\n"), format="table")
    with pytest.raises(ValueError, match="no such file"):
        I.read(str(tmp_path / "missing.csv"))
    with pytest.raises(ValueError, match="do not apply"):
        I.read(write(tmp_path, "d.txt", "1\n2\n"), format="diameters", basis="volume")


def test_submicron_mode_is_flagged(tmp_path):
    sd = I.read(write(tmp_path, "sm.csv", "Size (um),Volume %\n0.2,10\n20,90\n"))
    assert any(n.startswith("warning") and "below 1 um" in n for n in sd.notes)


def test_detect_formats(tmp_path):
    assert I.detect_format(sald_set(tmp_path))[0] == "sald_dat"
    assert I.detect_format(write(tmp_path, "a.csv", "Mesh,Retained\n200,1\n"))[0] == "sieve"
    assert I.detect_format(write(tmp_path, "b.csv", "Size um,Volume %\n1,2\n3,4\n"))[0] == "table"
    assert I.detect_format(write(tmp_path, "c.txt", "1\n2\n3\n"))[0] == "diameters"


# --- review fixes: sieve columns, units, labels; table edge cases -------------------------------
SIEVE5 = ("Sieve (um),Retained (g),Retained %,Cum retained %,Passing %\n"
          "106,0,0,0,100\n75,10,20,20,80\n45,30,60,80,20\n0,10,20,100,0\n")


def sieve_shares(sd):
    o = np.argsort(sd.lower_um)
    return sd.lower_um[o].tolist(), sd.upper_um[o].tolist(), sd.share[o].tolist()


@pytest.mark.parametrize("text", [
    SIEVE5,
    "Sieve (um),% passing\n106,100\n75,80\n45,20\n",
    "Sieve (um),Cumulative % retained\n106,0\n75,20\n45,80\n",
    "Size (um),Cumulative % retained (volume)\n106,0\n75,20\n45,80\n",
    "Sieve opening (mm),Retained (g)\n0.106,0\n0.075,10\n0.045,30\npan,10\n",
    "Mesh,Retained (g)\n140,0\n200,10\n325,30\npan,10\n",
    "Sieve No.,Retained (g)\n140,0\n200,10\n325,30\npan,10\n",
])
def test_sieve_amount_columns_units_and_pan(tmp_path, text):
    # on 106: 0; on 75: [75, 106] 20 %; on 45: [45, 75] 60 %; pan [22.5, 45] 20 %. Passing P:
    # on each sieve P(above) - P(this), pan = P(finest) = 20; cumulative retained C: steps of C,
    # pan = 100 - C(finest) = 20. mm x 1000; mesh 140/200/325 = 106/75/45 um.
    sd = I.read(write(tmp_path, "sv.csv", text))
    lo, hi, q = sieve_shares(sd)
    assert sd.format == "sieve"
    assert lo == pytest.approx([22.5, 45, 75], rel=TOL) and hi == pytest.approx([45, 75, 106], rel=TOL)
    assert q == pytest.approx([0.2, 0.6, 0.2], rel=1e-9)


def test_sieve_columns_that_disagree_are_refused(tmp_path):
    text = "Sieve (um),Retained (g),Retained %\n75,10,50\n45,30,50\n"
    with pytest.raises(ValueError, match="disagree"):
        I.read(write(tmp_path, "d.csv", text))
    sd = I.read(write(tmp_path, "d.csv", text), weight_column="Retained %")
    assert sieve_shares(sd)[2] == pytest.approx([0.5, 0.5], rel=TOL)


def test_sieve_cut_labels_in_microns(tmp_path):
    # "Sieve cut (um)": +45 is [45, 45 sqrt 2], -45/+20 is [20, 45]
    sd = I.read(write(tmp_path, "c.csv", "Sieve cut (um),Retained (g)\n+45,10\n-45/+20,30\n"))
    lo, hi, q = sieve_shares(sd)
    assert lo == [20, 45] and hi == pytest.approx([45, 45 * math.sqrt(2)], rel=TOL)
    assert q == pytest.approx([0.75, 0.25], rel=TOL)


def test_sieve_without_mesh_or_unit_is_refused_and_mesh_false_means_microns(tmp_path):
    p = write(tmp_path, "n.csv", "Sieve,Retained (g)\n200,10\n325,30\n")
    with pytest.raises(ValueError, match="neither 'mesh' nor a unit"):
        I.read(p, format="sieve")
    assert sieve_shares(I.read(p, format="sieve", mesh=False))[0] == [200, 325]   # openings in um
    assert sieve_shares(I.read(p, format="sieve", mesh=True))[0] == [45, 75]      # mesh 325 and 200


def test_pan_lower_edge_can_be_given(tmp_path):
    sd = I.read(write(tmp_path, "p.csv", "Sieve opening (um),Retained (g)\n45,30\npan,10\n"), pan_lower_um=10)
    assert sieve_shares(sd)[0] == [10, 45]


def test_laser_table_whose_title_mentions_mesh_is_a_table(tmp_path):
    sd = I.read(write(tmp_path, "t.csv", "Sample: Ti -325 mesh\nSize (um),Volume %,Cum. volume %\n"
                                         "10,5,5\n20,50,55\n40,45,100\n"))
    assert sd.format == "table"


def test_oversize_as_fractions_is_refused(tmp_path):
    with pytest.raises(ValueError, match="fractions of 1"):
        I.read(write(tmp_path, "f.csv", "Size (um),Cum. oversize (vol)\n10,1.0\n20,0.75\n40,0.25\n80,0\n"))


def test_cumulative_ending_below_95_percent_is_refused(tmp_path):
    with pytest.raises(ValueError, match="ends at 80"):
        I.read(write(tmp_path, "e.csv", "Size (um),Cum. passing (vol %)\n10,0\n20,50\n40,80\n"))


def test_quoted_thousands_and_channel_numbers(tmp_path):
    # "1,180" in a comma-delimited file is 1180 um; the channel-number column is skipped
    sd = I.read(write(tmp_path, "k.csv", 'Channel number,Size (um),Volume %\n1,"1,180",10\n2,850,40\n3,600,50\n'))
    assert sorted(sd.sizes_um.tolist()) == [600, 850, 1180]
    assert sd.share[np.argsort(sd.sizes_um)] == pytest.approx([0.5, 0.4, 0.1], rel=TOL)
    assert any("thousands" in n for n in sd.notes) and any("not used" in n for n in sd.notes)


def test_row_longer_than_the_header_is_refused(tmp_path):
    with pytest.raises(ValueError, match="names only 2 columns"):
        I.read(write(tmp_path, "x.csv", "Size (um),Volume %\n10,25,7\n20,75,8\n"))


@pytest.mark.parametrize("head, factor", [("Size (millimeter)", 1000.0), ("Size (nm)", 1e-3),
                                          ("Size (nanometre)", 1e-3), ("Size (micrometer)", 1.0)])
def test_unit_words(tmp_path, head, factor):
    sd = I.read(write(tmp_path, "u.csv", f"{head},Volume %\n10,50\n20,50\n"))
    assert sd.sizes_um == pytest.approx([10 * factor, 20 * factor], rel=TOL)


def test_differential_not_summing_to_100_is_noted(tmp_path):
    sd = I.read(write(tmp_path, "s.csv", "Size (um),Volume %\n10,20\n20,40\n"))
    assert sd.share == pytest.approx([1 / 3, 2 / 3], rel=TOL)
    assert any(n.startswith("warning") and "sums to 60" in n for n in sd.notes)


def test_column_mixing_decimal_commas_and_points_is_refused(tmp_path):
    with pytest.raises(ValueError, match="mixes decimal commas and decimal points"):
        I.read(write(tmp_path, "m.csv", "Size (um);Volume %\n10,5;25\n20.5;50\n40;25\n"))
