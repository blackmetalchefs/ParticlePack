"""Tests for the final-review rules of particula.importers. All files are made up. Expected values
are worked out by hand in the comments."""
import math
import re
import zipfile

import numpy as np
import pytest

from particula import importers as I

TOL = 1e-12
R2 = math.sqrt(2)


def write(tmp_path, name, text, encoding="utf-8"):
    p = tmp_path / name
    p.write_bytes(text.encode(encoding))
    return str(p)


def classes(sd):
    o = np.argsort(sd.lower_um)
    return sd.lower_um[o].tolist(), sd.upper_um[o].tolist(), sd.share[o].tolist()


# --- 1. sieve rows with a blank, a dash or a text amount ---------------------------------------
@pytest.mark.parametrize("amount", ["", "-", " - "])
def test_sieve_blank_or_dash_amount_counts_as_zero_and_says_so(tmp_path, amount):
    # on 150: [150, 150 sqrt 2] 5; on 106: 0; on 75: [75, 106] 20; on 45: [45, 75] 60;
    # pan [22.5, 45] 15; total 100
    p = write(tmp_path, "s.csv", f"Opening (um),Retained (g)\n150,5\n106,{amount}\n75,20\n45,60\npan,15\n")
    sd = I.read(p)
    lo, hi, q = classes(sd)
    assert lo == [22.5, 45, 75, 150]
    assert hi == pytest.approx([45, 75, 106, 150 * R2], rel=TOL)
    assert q == pytest.approx([0.15, 0.6, 0.2, 0.05], rel=TOL)
    assert any("line 3" in n and "counted as 0" in n for n in sd.notes)


def test_sieve_text_amount_is_an_error_naming_the_line(tmp_path):
    p = write(tmp_path, "s.csv", "Opening (um),Retained (g)\n150,5\n106,trace\n75,20\npan,15\n")
    with pytest.raises(ValueError, match="line 3") as e:
        I.read(p)
    assert "trace" not in str(e.value)


# --- 2. errors do not print the file's content -------------------------------------------------
def test_errors_do_not_print_file_content(tmp_path):
    p = write(tmp_path, "c.csv", "user,SECRETWORD\npassword,hunter2x\n")
    with pytest.raises(ValueError) as e:
        I.read(p, format="table")
    assert "SECRETWORD" not in str(e.value) and "hunter2x" not in str(e.value)
    p = write(tmp_path, "d.csv", "Size (um),SECRETWORD\n10,5\n20,7\n")
    with pytest.raises(ValueError) as e:
        I.read(p, format="table")
    assert "SECRETWORD" not in str(e.value)
    dat = ("PROG :WingSALD II\nPSD1 ::2:3:U:0::\n   100:   100:    20\nSECRETWORD here\n")
    with pytest.raises(ValueError, match="line 4") as e:
        I.read(write(tmp_path, "x.dat", dat), format="sald_dat", basis="volume")
    assert "SECRETWORD" not in str(e.value)
    with pytest.raises(ValueError, match="line 2") as e:
        I.read(write(tmp_path, "y.dat", "PROG :WingSALD II\nPSD1 ::SECRETWORD:3:U\n"), format="sald_dat",
               basis="volume")
    assert "SECRETWORD" not in str(e.value)
    p = write(tmp_path, "s.csv", "Opening (um),Retained (g)\n150,5\n+3/SECRETWORD,7\n")
    with pytest.raises(ValueError) as e:
        I.read(p, format="sieve")
    assert "SECRETWORD" not in str(e.value)
    p = write(tmp_path, "m.csv", "Size (um),Diam (um),SECRETWORD\n1,2,3\n4,5,6\n")
    with pytest.raises(ValueError) as e:
        I.read(p, format="diameters")
    assert "SECRETWORD" not in str(e.value)


# --- 3. a text cell inside a column of numbers -------------------------------------------------
def test_text_inside_a_diameter_list_is_refused_with_the_lines(tmp_path):
    # the longest numeric run (lines 5 to 8) would take 'n/a' as its header and lose the mm unit
    p = write(tmp_path, "d.csv", "Diameter (mm)\n0.040\n0.050\nn/a\n0.060\n0.070\n0.080\n0.09\n")
    with pytest.raises(ValueError, match=r"line 4") as e:
        I.read(p)
    assert "lines 2 to 3" in str(e.value) or "line 2" in str(e.value)


def test_text_inside_a_table_column_is_refused(tmp_path):
    p = write(tmp_path, "t.csv", "Size (mm),Volume %\n0.010,10\n0.020,20\n0.030,<0.1\n0.040,30\n0.050,20\n0.060,20\n")
    with pytest.raises(ValueError, match="line 4"):
        I.read(p)


def test_summary_block_below_is_still_skipped(tmp_path):
    sd = I.read(write(tmp_path, "t.csv", "Size (um),Volume %\n10,40\n20,60\n\nMean (um),16\nD50,15\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)
    assert any("summary" in n for n in sd.notes)


# --- 4. cumulative headers ---------------------------------------------------------------------
# undersize 5, 20, 50, 90, 100 % at 10, 20, 40, 80, 160 um: [5, 10] 5 % (one log step below),
# [10, 20] 15, [20, 40] 30, [40, 80] 40, [80, 160] 10
CUM = [0.05, 0.15, 0.30, 0.40, 0.10]


@pytest.mark.parametrize("head, vals", [
    ("Vol Under %", "5,20,50,90,100"), ("Volume % less than", "5,20,50,90,100"),
    ("Volume % below", "5,20,50,90,100"), ("Volume % smaller", "5,20,50,90,100"),
    ("Volume % finer", "5,20,50,90,100"), ("Q3 (%)", "5,20,50,90,100"), ("Q3 [%]", "5,20,50,90,100"),
    ("Q3 %", "5,20,50,90,100"), ("q3 (%)", "5,20,50,90,100"),
    ("Volume % coarser", "95,80,50,10,0"), ("Volume % greater", "95,80,50,10,0"),
    ("Volume % above", "95,80,50,10,0"), ("Volume % over", "95,80,50,10,0"),
])
def test_cumulative_words_are_cumulative(tmp_path, head, vals):
    v = vals.split(",")
    text = f"Size (um),{head}\n" + "".join(f"{s},{x}\n" for s, x in zip([10, 20, 40, 80, 160], v))
    sd = I.read(write(tmp_path, "c.csv", text))
    lo, hi, q = classes(sd)
    assert lo == [5, 10, 20, 40, 80] and q == pytest.approx(CUM, rel=1e-9)


def test_lowercase_q3_that_is_not_cumulative_is_a_differential(tmp_path):
    sd = I.read(write(tmp_path, "q.csv", "Size (um),q3 (%)\n10,10\n20,60\n40,30\n"))
    assert sd.channel_sizes == "centres" and sd.share == pytest.approx([0.1, 0.6, 0.3], rel=TOL)


def test_percent_differential_summing_far_above_100_is_refused(tmp_path):
    with pytest.raises(ValueError, match="cumulative"):
        I.read(write(tmp_path, "d.csv", "Size (um),Volume %\n10,40\n20,80\n"))
    # 104 % is within the 5 % tolerance: scaled with a warning
    sd = I.read(write(tmp_path, "e.csv", "Size (um),Volume %\n10,40\n20,64\n"))
    assert sd.share == pytest.approx([40 / 104, 64 / 104], rel=TOL)
    # counts are not percent: scaled
    sd = I.read(write(tmp_path, "n.csv", "Size (um),Count\n10,300\n20,700\n"))
    assert sd.share == pytest.approx([0.3, 0.7], rel=TOL) and sd.basis == "number"


# --- 5. a length unit in a sieve header wins over 'mesh' ----------------------------------------
def test_mesh_size_in_microns_is_openings(tmp_path):
    # 45: [45, 45 sqrt 2] 10; 25: [25, 45] 60; 20: [20, 25] 20; pan [10, 20] 10
    sd = I.read(write(tmp_path, "m.csv", "Mesh size (um),Retained (g)\n45,10\n25,60\n20,20\npan,10\n"))
    lo, hi, q = classes(sd)
    assert lo == [10, 20, 25, 45] and q == pytest.approx([0.1, 0.2, 0.6, 0.1], rel=TOL)


# --- 6. cumulative retained in grams -----------------------------------------------------------
@pytest.mark.parametrize("last", ["pan,50", "Total,50"])
def test_cumulative_retained_in_grams_uses_the_pan_or_total(tmp_path, last):
    # cumulative 5, 20, 45 g of 50: on 150 5, on 75 15, on 45 25, pan 5 -> 0.1, 0.3, 0.5, 0.1
    sd = I.read(write(tmp_path, "c.csv", f"Opening (um),Cumulative retained (g)\n150,5\n75,20\n45,45\n{last}\n"))
    lo, hi, q = classes(sd)
    assert lo == [22.5, 45, 75, 150] and hi == pytest.approx([45, 75, 150, 150 * R2], rel=TOL)
    assert q == pytest.approx([0.1, 0.5, 0.3, 0.1], rel=TOL)


def test_cumulative_retained_mass_errors(tmp_path):
    with pytest.raises(ValueError, match="pan"):
        I.read(write(tmp_path, "a.csv", "Opening (um),Cumulative retained (g)\n150,5\n75,20\n45,45\npan,40\n"))
    with pytest.raises(ValueError, match="pan row or a total row"):
        I.read(write(tmp_path, "b.csv", "Opening (um),Cumulative retained (g)\n150,5\n75,20\n45,45\n"))
    with pytest.raises(ValueError, match="%"):
        I.read(write(tmp_path, "c.csv", "Opening (um),Cumulative retained\n150,50\n75,200\n45,450\n"))  # S9: > 100
    with pytest.raises(ValueError, match="percent passing"):
        I.read(write(tmp_path, "d.csv", "Opening (um),Passing (g)\n150,45\n75,30\n45,5\n"))


# --- 7. the basis is the used column's ---------------------------------------------------------
def test_volume_column_preferred_over_number_cumulative(tmp_path):
    sd = I.read(write(tmp_path, "m.csv", "Size (um),Volume %,Cum. number %\n10,10,60\n20,30,90\n40,60,100\n"))
    assert sd.basis == "volume" and sd.channel_sizes == "centres"
    assert sd.share == pytest.approx([0.1, 0.3, 0.6], rel=TOL)
    assert any("Cum. number %" in n and "not used" in n for n in sd.notes)


def test_number_cumulative_alone_is_number(tmp_path):
    sd = I.read(write(tmp_path, "m.csv", "Size (um),Diff %,Cum. number %\n10,0,0\n20,60,60\n40,40,100\n"))  # S1c: none below 10 um
    assert sd.basis == "number"
    # the cumulative is used and names no basis: the basis comes from the other column, and the note says so
    sd = I.read(write(tmp_path, "v.csv", "Size (um),Volume %,Cum %\n10,0,0\n20,40,40\n40,60,100\n"))
    assert sd.basis == "volume" and sd.channel_sizes == "edges"
    assert any("from the header 'Volume %'" in n and "'Cum %', names none" in n for n in sd.notes)


# --- 8. units ----------------------------------------------------------------------------------
@pytest.mark.parametrize("head", ["Diameter (cm)", "Diameter (inch)", "Diameter (in)", "Diameter (m)"])
def test_unconverted_units_are_refused(tmp_path, head):
    with pytest.raises(ValueError, match="unit"):
        I.read(write(tmp_path, "d.csv", f"{head}\n0.004\n0.005\n0.006\n"))
    with pytest.raises(ValueError, match="unit"):
        I.read(write(tmp_path, "t.csv", f"{head.replace('Diameter', 'Size')},Volume %\n0.004,50\n0.005,50\n"))


@pytest.mark.parametrize("head, f", [("Diameter (mm)", 1000), ("Diameter (um)", 1), ("Diameter (\u00b5m)", 1),
                                     ("Diameter (\u03bcm)", 1), ("Diameter (microns)", 1),
                                     ("Diameter (micron)", 1), ("Diameter (nm)", 1e-3)])
def test_known_units_convert(tmp_path, head, f):
    sd = I.read(write(tmp_path, "d.csv", f"{head}\n40\n50\n60\n"))
    assert sd.diameters_um == pytest.approx([40 * f, 50 * f, 60 * f], rel=TOL)
    assert not any("names no unit" in n for n in sd.notes)


def test_each_edge_column_has_its_own_unit(tmp_path):
    # lower 10, 20 um; upper 0.02, 0.05 mm = 20, 50 um (the lower column alone would give 20, 40)
    sd = I.read(write(tmp_path, "e.csv", "Lower (um),Upper (mm),Volume %\n10,0.02,40\n20,0.05,60\n"))
    lo, hi, q = classes(sd)
    assert lo == [10, 20] and hi == pytest.approx([20, 50], rel=TOL) and q == pytest.approx([0.4, 0.6], rel=TOL)
    assert not any("names no unit" in n for n in sd.notes)


# --- 10. size caps -----------------------------------------------------------------------------
def test_caps_on_file_size_rows_and_columns(tmp_path, monkeypatch):
    p = write(tmp_path, "t.csv", "Size (um),Volume %\n10,40\n20,60\n")
    monkeypatch.setattr(I, "MAX_FILE_BYTES", 10)
    with pytest.raises(ValueError, match="MB"):
        I.read(p)
    monkeypatch.setattr(I, "MAX_FILE_BYTES", 20_000_000)
    monkeypatch.setattr(I, "MAX_ROWS", 2)
    with pytest.raises(ValueError, match="rows"):
        I.read(p)
    monkeypatch.setattr(I, "MAX_ROWS", 200_000)
    monkeypatch.setattr(I, "MAX_COLUMNS", 1)
    with pytest.raises(ValueError, match="columns"):
        I.read(p)


def test_caps_have_the_stated_values():
    assert (I.MAX_FILE_BYTES, I.MAX_ROWS, I.MAX_COLUMNS) == (20_000_000, 200_000, 500)


def _xlsx(tmp_path, name, fn):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Size (um)", "Volume %"])
    ws.append([10, 50])
    ws.append([20, 50])
    ok = tmp_path / "ok.xlsx"
    wb.save(ok)
    out = tmp_path / name
    with zipfile.ZipFile(ok) as zi, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            b = zi.read(i)
            if i.filename == "xl/worksheets/sheet1.xml":
                b = fn(b.decode()).encode()
            zo.writestr(i.filename, b)
    return str(out)


def test_xlsx_with_a_stray_far_cell_is_refused_quickly(tmp_path):
    p = _xlsx(tmp_path, "corner.xlsx", lambda s: re.sub(r'<dimension ref="[^"]*"', '<dimension ref="A1:XFD200000"', s)
              .replace("</sheetData>", '<row r="200000"><c r="XFD200000"><v>1</v></c></row></sheetData>'))
    with pytest.raises(ValueError, match="500 columns"):
        I.read(p)


def test_xlsx_stray_cell_beyond_the_column_cap(tmp_path):
    p = _xlsx(tmp_path, "c2.xlsx", lambda s: s.replace(
        "</sheetData>", '<row r="10"><c r="AAA10"><v>1</v></c></row></sheetData>'))
    with pytest.raises(ValueError, match="500 columns"):
        I.read(p)


def test_xlsx_rows_are_not_padded_to_the_sheet_width(tmp_path):
    # the dimension claims 16384 columns; the cells hold two: read as a two-column table
    p = _xlsx(tmp_path, "d.xlsx", lambda s: re.sub(r'<dimension ref="[^"]*"', '<dimension ref="A1:XFD3"', s))
    sd = I.read(p)
    assert sd.share == pytest.approx([0.5, 0.5], rel=TOL)


# --- 16. damaged files are one-line errors -----------------------------------------------------
def test_damaged_files_are_import_errors(tmp_path):
    with pytest.raises(I.ImportError_):
        I.read(_xlsx(tmp_path, "b.xlsx", lambda s: s.replace("</sheetData>", "<oops")))
    with pytest.raises(I.ImportError_):
        I.read(_xlsx(tmp_path, "c.xlsx", lambda s: s.replace("<v>10</v>", "<v>ten</v>")))
    with pytest.raises(I.ImportError_, match="quoted field"):
        I.read(write(tmp_path, "q.csv", 'Size (um),Volume %\n10,"' + "x" * 200_000 + "\n"))
    with pytest.raises(I.ImportError_, match="rows"):
        I.read(write(tmp_path, "p.dat", "PROG :WingSALD II\nPSD1 ::0:\n"), basis="volume")
    with pytest.raises(I.ImportError_):
        I.read(write(tmp_path, "w.csv", '"Diam","Cum%","Diff%"\n"80","100"\n"40","60"\n'), basis="volume")


# --- 21. several samples in one file -----------------------------------------------------------
def test_side_by_side_samples_note_the_others(tmp_path):
    sd = I.read(write(tmp_path, "t.csv", "Size (um),Volume % sample A,Volume % sample B\n10,10,60\n20,30,30\n40,60,10\n"))
    assert sd.share == pytest.approx([0.1, 0.3, 0.6], rel=TOL)
    assert any("Volume % sample B" in n and "not used" in n for n in sd.notes)


def test_stacked_samples_use_the_first_and_say_so(tmp_path):
    text = "Size (um),Volume %\n10,10\n20,30\n40,60\n\nSize (um),Volume %\n10,60\n20,30\n40,10\n"
    sd = I.read(write(tmp_path, "r.csv", text))
    assert sd.share == pytest.approx([0.1, 0.3, 0.6], rel=TOL)
    assert not any("summary" in n for n in sd.notes)
    assert any("2 samples" in n and "lines 1, 6" in n for n in sd.notes)


def test_stacked_longer_second_sample_still_uses_the_first(tmp_path):
    text = "Size (um),Volume %\n10,40\n20,60\n\nSize (um),Volume %\n10,10\n20,30\n40,60\n"
    sd = I.read(write(tmp_path, "r.csv", text))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)


# --- 22. thousands separators in tab or semicolon files -----------------------------------------
def test_thousands_in_a_tab_file_when_decimal_reading_breaks_the_order(tmp_path):
    # decimal reading 850, 1.0, 1.18 is not monotonic; thousands 850, 1000, 1180 is
    sd = I.read(write(tmp_path, "t.tsv", "Size (um)\tVolume %\n850\t10\n1,000\t30\n1,180\t60\n"))
    assert sd.sizes_um.tolist() == [850, 1000, 1180]
    assert any("thousands" in n for n in sd.notes)


def test_decimal_comma_kept_with_a_note_when_order_holds(tmp_path):
    # 1,180 2,360 4,750 rise either way: decimal reading kept, the note says it could be thousands
    sd = I.read(write(tmp_path, "t.tsv", "Size (um)\tVolume %\n1,180\t10\n2,360\t30\n4,750\t60\n"))
    assert sd.sizes_um.tolist() == [1.18, 2.36, 4.75]
    assert any("thousands" in n and "decimal" in n for n in sd.notes)


def test_text_in_the_first_row_of_numbers_is_refused(tmp_path):
    # 'nan' in line 2 would make that row the header
    with pytest.raises(ValueError, match="line 2: a row of numbers with text where a number belongs"):
        I.read(write(tmp_path, "n.csv", "Size (um),Volume %\n10,nan\n20,50\n30,50\n"))


# =============================================================================================
# Second review (R1, R2, R7 to R12)

# --- R1. a second block of numbers: skipped with a note, not refused ---------------------------
# lower edges 10, 20, 40, 80 um, 10/20/30/40 %: [10, 20] 0.1, [20, 40] 0.2, [40, 80] 0.3, and
# [80, 160] 0.4 (the last upper edge one log step above)
LS = "Channel Diameter (Lower) um\tDiff. Volume %\n10\t10\n20\t20\n40\t30\n80\t40\n"
PCT = "% <\tSize um\n10\t15\n50\t45\n90\t110\n"


@pytest.mark.parametrize("text, used, skipped", [
    ("LS 230\n" + LS + "\n" + PCT, "lines 3 to 6", "lines 9 to 11"),
    ("LS 230\n" + PCT + "\n" + LS, "lines 8 to 11", "lines 3 to 5"),
])
def test_a_percentile_table_beside_the_size_table_is_skipped(tmp_path, text, used, skipped):
    sd = I.read(write(tmp_path, "ls.txt", text))
    lo, hi, q = classes(sd)
    assert lo == [10, 20, 40, 80] and hi == pytest.approx([20, 40, 80, 160], rel=TOL)
    assert q == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)
    note = next(n for n in sd.notes if "blocks of numbers" in n)
    assert used in note and skipped in note and "keep only the size table" in note


def test_a_diameter_list_ending_in_a_mean_reads_the_list(tmp_path):
    sd = I.read(write(tmp_path, "d.csv", "Diameter (um)\n20\n21\n22.5\nMean\n21.2\n"))
    assert sd.diameters_um.tolist() == [20, 21, 22.5]
    assert any("blocks of numbers" in n and "line 6" in n for n in sd.notes)


def test_a_mean_and_sd_block_below_is_skipped(tmp_path):
    sd = I.read(write(tmp_path, "t.csv", "Size (um),Volume %\n10,40\n20,60\n\nMean,29\nSD,8\n16,28,45\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)


def test_a_date_alone_above_the_header_is_skipped(tmp_path):
    sd = I.read(write(tmp_path, "t.txt", "sample\n20231205\nLS 230\n" + LS))
    assert sd.share.tolist() == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)


def test_stacked_samples_with_different_headers_use_the_first(tmp_path):
    text = "Size (um),Volume %\n10,40\n20,60\n\nSize (um),Number %\n10,70\n20,30\n"
    sd = I.read(write(tmp_path, "s.csv", text))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL) and sd.basis == "volume"
    assert any("blocks of numbers" in n and "lines 6 to 7" in n for n in sd.notes)


def test_text_between_two_parts_of_one_column_is_still_refused(tmp_path):
    p = write(tmp_path, "t.csv", "Size (um),Volume %\n10,10\n20,20\n30,n.d.\n40,30\n50,40\n")
    with pytest.raises(ValueError, match="line 4") as e:
        I.read(p)
    assert "n.d." not in str(e.value) and "keep only the size table" in str(e.value)


def test_a_header_with_a_number_in_it_is_a_header(tmp_path):
    sd = I.read(write(tmp_path, "h.csv", "Title of the file\nSize (um),Volume % 1,Volume % 2,3\n10,40,40,40\n20,60,60,60\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)


def test_cells_right_of_the_table_after_an_empty_column_are_not_read(tmp_path):
    sd = I.read(write(tmp_path, "r.csv", "Size (um),Volume %,,,\n10,40,,D10,12\n20,60,,,\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)
    assert any("line 2" in n and "column 4" in n and "not read" in n for n in sd.notes)


def test_over_the_range_is_not_an_oversize_column(tmp_path):
    sd = I.read(write(tmp_path, "o.csv", "Size (um),Volume fraction (%) over range\n10,40\n20,60\n"))
    assert sd.channel_sizes == "centres" and sd.share == pytest.approx([0.4, 0.6], rel=TOL)


# --- R1. the WingSALD II Excel report -----------------------------------------------------------
# edges 160, 80, 40, 20, 10, 5 um (falling, as WingSALD writes them), cumulative undersize 100, 90,
# 50, 20, 5, 0 %: [80, 160] 10, [40, 80] 40, [20, 40] 30, [10, 20] 15, [5, 10] 5; the
# differential of a row is cum[i] - cum[i+1]: 10, 40, 30, 15, 5, 0. Median D (cum 50 %) = 40 um.
EDGES = [160, 80, 40, 20, 10, 5]
CUMS = [100, 90, 50, 20, 5, 0]
DIFFS = [10, 40, 30, 15, 5, 0]
WANT = ([5, 10, 20, 40, 80], [10, 20, 40, 80, 160], [0.05, 0.15, 0.30, 0.40, 0.10])


def _wingsald_xlsx(tmp_path, *, diffs=DIFFS, dim=True, stat_junk=7.0, median=40.0, empty_first=False,
                   gap=False, edges=EDGES, cums=CUMS):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Report"
    put = lambda r, c, v: ws.cell(row=r, column=c, value=v)  # noqa: E731
    put(6, 2, "Shimadzu SALD-2300(WingSALD II:Version 9.9.9)")
    put(8, 2, " File Name "), put(8, 6, "made up")
    put(12, 2, " Median D"), put(12, 6, median)
    put(13, 2, " Modal D"), put(13, 6, 60.0)
    for c, v in ((2, 10), (3, " %D"), (5, 50), (8, " %D"), (10, 90), (12, " %D")):
        put(16, c, v)
    for c, v in ((2, 14.0), (5, 40.0), (10, 120.0)):
        put(17, c, v)
    # two side-by-side groups (index, Diam, Cum%, Diff%) with empty columns between
    groups = [(2, 3, 5, 9), (15, 16, 21, 25)]
    for _, d, cu, df in groups:
        put(21, d, " Diam"), put(21, cu, " Cum%"), put(21, df, " Diff%")
        put(22, d, " x(\u03bcm)"), put(22, cu, "Q3(%)"), put(22, df, "q3(%)")
    for k, (e, cm, df_) in enumerate(zip(edges, cums, diffs)):
        ix, d, cu, df = groups[k // 3]
        r = 23 + k % 3 + (1 if gap and k % 3 >= 1 else 0)       # gap: a blank row 24 inside the table
        put(r, ix, k + 1), put(r, d, e), put(r, cu, cm), put(r, df, df_)
    if dim:
        put(30, 2, " Dim of Particle Amount"), put(30, 9, " Volume")
    wb.create_sheet("Empty", 0 if empty_first else None)
    st = wb.create_sheet("Statistical")
    st.cell(row=7, column=2, value="Shimadzu SALD-2300(WingSALD II:Version 9.9.9)")
    for c, v in ((3, "Diam"), (4, "Cum%"), (9, "Diff%")):
        st.cell(row=14, column=c, value=v)
    for c, v in ((3, "(\u03bcm)"), (4, "Mean Value"), (5, "Std Dev"), (9, "Mean Value"), (11, "Std Dev")):
        st.cell(row=15, column=c, value=v)
    for k, (e, cm, df_) in enumerate(zip(edges, cums, diffs)):
        for c, v in ((2, k + 1), (3, e), (4, cm), (5, stat_junk), (9, df_), (11, stat_junk)):
            st.cell(row=16 + k, column=c, value=v)
    p = tmp_path / "report.xlsx"
    wb.save(p)
    return str(p)


def test_wingsald_report_is_detected_and_read(tmp_path):
    p = _wingsald_xlsx(tmp_path)
    assert I.detect_format(p)[0] == "sald_xlsx"
    sd = I.read(p)
    assert sd.format == "sald_xlsx" and sd.basis == "volume"
    lo, hi, q = classes(sd)
    assert lo == WANT[0] and hi == WANT[1] and q == pytest.approx(WANT[2], rel=TOL)
    sheet_note = next(n for n in sd.notes if "sheet 'Report'" in n)
    assert "'Statistical'" in sheet_note and "sheet=" in sheet_note
    assert sd.meta["Median D (um)"] == 40.0
    assert any("d50" in n and "Median D" in n and "agrees" in n for n in sd.notes)
    assert any("matches the cumulative" in n for n in sd.notes)


def test_wingsald_statistical_sheet_uses_the_mean_columns(tmp_path):
    # the Std Dev columns hold 7: reading them would give a flat cumulative and fail
    sd = I.read(_wingsald_xlsx(tmp_path), sheet="Statistical")
    lo, hi, q = classes(sd)
    assert lo == WANT[0] and q == pytest.approx(WANT[2], rel=TOL) and sd.basis == "volume"
    assert any("'Mean Value' columns" in n for n in sd.notes)


def test_wingsald_disagreeing_diff_column_says_the_cumulative_was_used(tmp_path):
    sd = I.read(_wingsald_xlsx(tmp_path, diffs=[10, 30, 40, 15, 5, 0]))
    assert classes(sd)[2] == pytest.approx(WANT[2], rel=TOL)
    assert any(n.startswith("warning") and "cumulative was used" in n for n in sd.notes)


def test_wingsald_report_without_a_basis_needs_one(tmp_path):
    # no 'Dim of Particle Amount' row: the report sheet's Q3 header still says volume (ISO 9276),
    # the statistics sheet says nothing, so it needs basis=
    p = _wingsald_xlsx(tmp_path, dim=False)
    sd = I.read(p)
    assert sd.basis == "volume" and any("Q3" in n for n in sd.notes)
    with pytest.raises(ValueError, match="basis"):
        I.read(p, sheet="Statistical")
    assert I.read(p, sheet="Statistical", basis="volume").basis == "volume"


def test_wingsald_sheet_without_a_table_is_refused(tmp_path):
    # the sheet given decides the format (T4): an empty sheet is a table with no numbers; read
    # as a WingSALD report, it is refused naming the sheets with a table
    with pytest.raises(ValueError, match="no block of numeric rows"):
        I.read(_wingsald_xlsx(tmp_path), sheet="Empty")
    with pytest.raises(ValueError, match="Diam"):
        I.read(_wingsald_xlsx(tmp_path), sheet="Empty", format="sald_xlsx")


# --- R2. a bell-shaped percent column over 105 % is scaled, a rising one refused -----------------
def test_bell_shaped_density_over_105_is_scaled_with_a_warning(tmp_path):
    sd = I.read(write(tmp_path, "b.csv", "Size (um),Volume Density (%)\n10,20\n20,80\n40,60\n"))
    assert sd.share == pytest.approx([20 / 160, 80 / 160, 60 / 160], rel=TOL)
    assert any(n.startswith("warning") and "160" in n for n in sd.notes)


def test_rising_column_over_105_is_refused_unless_diff_is_named(tmp_path):
    p = write(tmp_path, "r.csv", "Size (um),Volume %\n10,40\n20,80\n")
    with pytest.raises(ValueError, match="cumulative"):
        I.read(p)
    sd = I.read(p, columns={"size": 0, "diff": 1})
    assert sd.share == pytest.approx([40 / 120, 80 / 120], rel=TOL)
    assert any("120" in n and "scaled" in n for n in sd.notes)


# --- R7. a blank in a passing or cumulative column is refused -----------------------------------
@pytest.mark.parametrize("head, vals", [("% Passing", ["100", "95", "55", "", "0"]),
                                        ("Cumulative retained (%)", ["0", "5", "45", "", "100"])])
def test_blank_in_a_cumulative_sieve_column_is_refused(tmp_path, head, vals):
    body = "".join(f"{s},{v}\n" for s, v in zip(["150", "106", "75", "45", "pan"], vals))
    with pytest.raises(ValueError, match="line 5"):
        I.read(write(tmp_path, "s.csv", f"Sieve opening (um),{head}\n" + body))


# --- R8. an .ocf value that is not a short number is not shown ----------------------------------
DAT = "PROG :WingSALD II\nPSD1 ::3:3:U:0::\n   100:   100:    60\n    50:    40:    40\n    25:     0:     0\n"


def test_ocf_value_is_shown_only_when_a_short_integer(tmp_path):
    p = write(tmp_path, "a.dat", DAT)
    write(tmp_path, "a.ocf", "std:SECRETWORD\n")
    with pytest.raises(ValueError) as e:
        I.read(p)
    assert "SECRETWORD" not in str(e.value) and "not a number" in str(e.value)
    write(tmp_path, "a.ocf", "std:5\n")
    with pytest.raises(ValueError, match="std:5"):
        I.read(p)


def test_long_headers_are_shown_trimmed(tmp_path):
    long = "Volume % " + "x" * 200
    sd = I.read(write(tmp_path, "l.csv", f"Size (um),Volume %,{long}\n10,40,1\n20,60,2\n"))
    n = next(n for n in sd.notes if "another share column" in n)
    assert "x" * 41 not in n and "x" * 20 in n


# --- R9. cumulative sieve columns without % ------------------------------------------------------
# passing 100, 95, 55, 10 on 150, 106, 75, 45: on 106 5, on 75 40, on 45 45, pan [22.5, 45] 10
SV = ([22.5, 45, 75, 106], [0.10, 0.45, 0.40, 0.05])


@pytest.mark.parametrize("head, body", [
    ("Passing", "150,100\n106,95\n75,55\n45,10\n"),
    ("Cumulative passing", "150,100\n106,95\n75,55\n45,10\n"),
    ("Cumulative retained", "150,0\n106,5\n75,45\n45,90\npan,100\n"),
])
def test_unambiguous_cumulative_sieve_columns_without_percent(tmp_path, head, body):
    sd = I.read(write(tmp_path, "s.csv", f"Sieve size (um),{head}\n" + body))
    lo, hi, q = classes(sd)
    assert lo == SV[0] and q == pytest.approx(SV[1], rel=1e-9)
    assert any("taken as percent" in n for n in sd.notes)


def test_cumulative_sieve_columns_above_100_get_advice_for_their_role(tmp_path):
    # S9: without a unit, values above 100.5 cannot be percent
    with pytest.raises(ValueError) as e:
        I.read(write(tmp_path, "p.csv", "Sieve size (um),Passing\n150,190\n106,80\n75,40\n"))
    assert "Passing (%)" in str(e.value) and "retained" not in str(e.value).lower()
    with pytest.raises(ValueError) as e:
        I.read(write(tmp_path, "r.csv", "Sieve size (um),Cumulative retained\n150,0\n106,50\n75,450\n45,900\n"))
    assert "Cumulative retained (%)" in str(e.value)


# --- R10. mesh per inch ------------------------------------------------------------------------
@pytest.mark.parametrize("head", ["Mesh per inch", "Mesh (per inch)", "Mesh/inch", "Mesh (openings/inch)",
                                  "Tyler mesh (in)"])
def test_mesh_per_inch_is_mesh_numbers(tmp_path, head):
    # 140 -> 106, 200 -> 75, 325 -> 45 um: on 140 [106, 150] 5, on 200 [75, 106] 40,
    # on 325 [45, 75] 30, pan [22.5, 45] 10, of 85
    text = f"{head},Weight (g)\n100,0\n140,5\n200,40\n325,30\npan,10\n"
    sd = I.read(write(tmp_path, "m.csv", text))
    lo, hi, q = classes(sd)
    assert lo == [22.5, 45, 75, 106] and q == pytest.approx([10 / 85, 30 / 85, 40 / 85, 5 / 85], rel=TOL)


# --- R11. size columns named with below/over ---------------------------------------------------
@pytest.mark.parametrize("text, lo, hi", [
    ("Size below (um),Volume %\n20,10\n40,60\n80,30\n", [10, 20, 40], [20, 40, 80]),
    ("Particle diameter over (um),Volume %\n20,10\n40,60\n80,30\n", [20, 40, 80], [40, 80, 160]),
    ("Over (um),Under (um),Volume %\n10,20,10\n20,40,60\n40,80,30\n", [10, 20, 40], [20, 40, 80]),
])
def test_size_columns_named_with_below_or_over(tmp_path, text, lo, hi):
    sd = I.read(write(tmp_path, "z.csv", text))
    l_, h_, q = classes(sd)
    assert l_ == lo and h_ == pytest.approx(hi, rel=TOL) and q == pytest.approx([0.1, 0.6, 0.3], rel=TOL)


# --- R12. uncompressed size and cell caps for Excel -----------------------------------------------
def test_xlsx_uncompressed_size_and_cell_caps(tmp_path, monkeypatch):
    p = _xlsx(tmp_path, "u.xlsx", lambda s: s)
    assert I.read(p).share == pytest.approx([0.5, 0.5], rel=TOL)
    monkeypatch.setattr(I, "MAX_XLSX_UNPACKED_BYTES", 100)
    with pytest.raises(ValueError, match="unpacks to"):
        I.read(p)
    monkeypatch.setattr(I, "MAX_XLSX_UNPACKED_BYTES", 100_000_000)
    monkeypatch.setattr(I, "MAX_CELLS", 5)
    with pytest.raises(ValueError, match="cells"):
        I.read(p)


def test_xlsx_caps_have_the_stated_values():
    assert (I.MAX_XLSX_UNPACKED_BYTES, I.MAX_XLSX_SHEET_BYTES, I.MAX_CELLS) == (100_000_000, 30_000_000, 2_000_000)


def test_wingsald_median_far_from_the_table_is_an_error(tmp_path):
    # Median D 100 um lies two channels above the 50 % point (between 40 and 80 um): S1(b), an error
    with pytest.raises(ValueError, match="Median D"):
        I.read(_wingsald_xlsx(tmp_path, median=100.0))


def test_wingsald_first_sheet_without_a_table_is_passed_over(tmp_path):
    sd = I.read(_wingsald_xlsx(tmp_path, empty_first=True))        # format auto (S2)
    assert classes(sd)[2] == pytest.approx(WANT[2], rel=TOL)
    assert any(n.startswith("read sheet 'Report'") for n in sd.notes)


def test_a_blank_line_does_not_join_rows_of_another_width(tmp_path):
    # the row 16,28,45 after the blank line is another block (three columns), not channel data
    sd = I.read(write(tmp_path, "w.csv", "Size (um),Volume %\n10,40\n20,60\n\n16,28,45\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)


# =============================================================================================
# Third review (S1 to S4, S6, S9 to S13, S15 to S17)

# --- S1. WingSALD Excel: blank rows, Median D, the invented bottom channel ------------------------
def test_wingsald_blank_row_inside_the_table_is_skipped(tmp_path):
    # rows 23, 25, 26 in each group (row 24 blank): all 6 rows are read, as without the gap
    sd = I.read(_wingsald_xlsx(tmp_path, gap=True))
    lo, hi, q = classes(sd)
    assert lo == WANT[0] and q == pytest.approx(WANT[2], rel=TOL)


def test_wingsald_table_that_never_reaches_50_percent_is_an_error(tmp_path):
    # cumulative 40 % at the top size: the 50 % point is not in the table (and 60 % lies above it)
    p = _wingsald_xlsx(tmp_path, cums=[40, 30, 20, 10, 5, 0], diffs=[10, 10, 10, 5, 5, 0], median=40.0)
    with pytest.raises(ValueError):
        I.read(p)


def test_wingsald_median_is_compared_on_every_table(tmp_path):
    with pytest.raises(ValueError, match="Median D"):
        I.read(_wingsald_xlsx(tmp_path, median=6.0))
    sd = I.read(_wingsald_xlsx(tmp_path, median=40.0))
    assert any("agrees" in n for n in sd.notes)


# (more than 5 % below the smallest size in a plain table: now a warning, see T3 below; the
# fourth review named the refusal wrong for percent-finer tables)


def test_up_to_5_percent_below_the_smallest_size_is_placed_one_step_below(tmp_path):
    sd = I.read(write(tmp_path, "c.csv", "Size (um),Cum. Volume %\n10,5\n20,50\n40,100\n"))
    lo, hi, q = classes(sd)
    assert lo == [5, 10, 20] and q == pytest.approx([0.05, 0.45, 0.5], rel=TOL)


# --- S2, S3. detecting the WingSALD report ------------------------------------------------------
def test_wingsald_report_on_a_named_sheet_is_detected(tmp_path):
    p = _wingsald_xlsx(tmp_path, empty_first=True)
    assert I.detect_format(p, sheet="Report")[0] == "sald_xlsx"
    sd = I.read(p, sheet="Report")
    assert sd.format == "sald_xlsx" and classes(sd)[2] == pytest.approx(WANT[2], rel=TOL)


def test_a_mention_of_wingsald_over_a_plain_table_is_a_table(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in (["Data exported from WingSALD II, retyped"], ["Size (um)", "Volume %"], [10, 40], [20, 60]):
        ws.append(row)
    p = tmp_path / "t.xlsx"
    wb.save(p)
    assert I.detect_format(str(p))[0] == "table"
    assert I.read(str(p)).share == pytest.approx([0.4, 0.6], rel=TOL)


# --- S4. a blank pan row in a cumulative or passing column ----------------------------------------
@pytest.mark.parametrize("text", [
    "Sieve (um),% Passing\n150,98\n75,60\n45,20\nPan,\n",
    "Sieve (um),Cumulative retained (%)\n150,2\n75,40\n45,80\nPan,-\n",
    "Sieve (um),Cumulative retained (g)\n150,1\n75,20\n45,40\nPan,\nTotal,50\n",
])
def test_a_blank_pan_row_is_skipped_in_cumulative_columns(tmp_path, text):
    # on 150 [150, 212.1] 2 %, on 75 [75, 150] 38, on 45 [45, 75] 40, pan [22.5, 45] 20
    sd = I.read(write(tmp_path, "s.csv", text))
    lo, hi, q = classes(sd)
    assert lo == [22.5, 45, 75, 150] and q == pytest.approx([0.2, 0.4, 0.38, 0.02], rel=1e-9)
    assert any("pan" in n.lower() and "blank" in n for n in sd.notes)


def test_a_blank_on_a_real_sieve_is_still_refused_in_a_passing_column(tmp_path):
    with pytest.raises(ValueError, match="line 3"):
        I.read(write(tmp_path, "s.csv", "Sieve (um),% Passing\n150,98\n75,\n45,20\nPan,\n"))


# --- S6. Excel caps checked from the zip, before openpyxl opens it --------------------------------
def test_xlsx_sheet_part_cap(tmp_path, monkeypatch):
    p = _xlsx(tmp_path, "u.xlsx", lambda s: s)
    monkeypatch.setattr(I, "MAX_XLSX_SHEET_BYTES", 200)
    with pytest.raises(ValueError, match="sheet part"):
        I.read(p)


def test_xlsx_cells_are_counted_before_openpyxl_opens_the_file(tmp_path, monkeypatch):
    openpyxl = pytest.importorskip("openpyxl")
    p = _xlsx(tmp_path, "u.xlsx", lambda s: s)
    monkeypatch.setattr(I, "MAX_CELLS", 5)

    def no(*a, **k):
        raise AssertionError("openpyxl opened the workbook before the cell count")
    monkeypatch.setattr(openpyxl, "load_workbook", no)
    with pytest.raises(I.ImportError_, match=r"cells \(MAX_CELLS\)"):
        I.read(p)


def test_a_row_of_millions_of_empty_cells_is_refused_quickly(tmp_path):
    import time
    many = "<c/>" * 2_100_000
    p = _xlsx(tmp_path, "bomb.xlsx", lambda s: s.replace("</sheetData>", f'<row r="9">{many}</row></sheetData>'))
    t0 = time.monotonic()
    with pytest.raises(ValueError, match=r"cells \(MAX_CELLS\)"):
        I.read(p)
    assert time.monotonic() - t0 < 5


# --- S9. bare passing or cumulative columns read as percent with a warning -------------------------
@pytest.mark.parametrize("head, body", [
    ("Passing", "150,98\n75,60\n45,20\n"),
    ("Finer", "150,98\n75,60\n45,20\n"),
    ("Cum. retained", "150,2\n75,40\n45,80\nPan,100\n"),    # T8: a bare cumulative is percent only when it ends at 100
])
def test_bare_cumulative_sieve_columns_are_percent_with_a_warning(tmp_path, head, body):
    # on 150 2 %, on 75 38, on 45 40, pan 20 (as in S4)
    sd = I.read(write(tmp_path, "s.csv", f"Sieve (um),{head}\n" + body))
    assert classes(sd)[2] == pytest.approx([0.2, 0.4, 0.38, 0.02], rel=1e-9)
    assert any(n.startswith("warning") and "taken as percent: the header names no unit" in n for n in sd.notes)


# --- S10. a footnote and a number alone below the table -------------------------------------------
def test_a_footnote_then_a_number_alone_below_the_table_is_skipped(tmp_path):
    sd = I.read(write(tmp_path, "f.csv", "Size (um),Volume %\n10,40\n20,60\nMeasured by someone\n20260105\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)


# --- S11. a blank line inside a table whose last cell is blank ------------------------------------
def test_a_blank_line_after_a_row_with_a_blank_last_cell_is_bridged(tmp_path):
    sd = I.read(write(tmp_path, "b.csv", "Size (um),Volume %\n10,10\n20,20\n60,\n\n80,30\n160,40\n"))
    assert sd.sizes_um.tolist() == [10, 20, 80, 160]          # the blank 60 row has no share
    assert sd.share == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)


def test_a_blank_line_before_a_restarting_size_sequence_is_not_bridged(tmp_path):
    sd = I.read(write(tmp_path, "b.csv", "Size (um),Volume %\n10,40\n20,60\n\n10,70\n20,30\n"))
    assert sd.share == pytest.approx([0.4, 0.6], rel=TOL)



@pytest.mark.parametrize("gap", ["Page 2\n", "\nPage 2\n", "continued\n\n"])
def test_a_page_line_inside_the_table_is_skipped_and_the_rows_after_it_read(tmp_path, gap):
    p = write(tmp_path, "a.csv", "Size (um),Volume %\n30,10\n45,25\n" + gap + "60,45\n80,20\n")
    sd = I.read(p)
    assert sd.sizes_um.tolist() == [30, 45, 60, 80]
    assert any("fewer cells than the table has columns" in n for n in sd.notes)
    assert not any("sums to" in n for n in sd.notes)


def test_a_footnote_before_rows_that_restart_the_sizes_is_not_bridged(tmp_path):
    p = write(tmp_path, "a.csv", "Size (um),Volume %\n30,10\n45,25\n60,65\nnote\n5,50\n10,50\n")
    sd = I.read(p)
    assert sd.sizes_um.tolist() == [30, 45, 60]

# --- S12. several tables: the first with size and share headers, volume before number -------------
def test_a_volume_table_is_preferred_over_a_longer_number_table(tmp_path):
    vol = "Size (um),Volume %\n" + "".join(f"{s},{v}\n" for s, v in [(10, 10), (20, 20), (40, 30), (80, 30), (160, 10)])
    num = "Size (um),Number %\n" + "".join(f"{s},{v}\n" for s, v in
                                         [(1, 30), (2, 20), (4, 20), (8, 10), (16, 10), (32, 5), (64, 3), (128, 2)])
    for text in (vol + "\n" + num, num + "\n" + vol):
        sd = I.read(write(tmp_path, "v.csv", text))
        assert sd.basis == "volume" and sd.sizes_um.tolist() == [10, 20, 40, 80, 160]
        assert any(n.startswith("warning") and "another table in this file was not used" in n for n in sd.notes)


# --- S13. text from the file is shown cut to 40 characters ----------------------------------------
def test_dat_sample_id_and_date_are_cut(tmp_path):
    long = "S" * 100
    p = write(tmp_path, "a.dat", f"PROG :WingSALD II\nS ID :{long}\nDATE :{long}\n" + DAT.split("\n", 1)[1])
    sd = I.read(p, basis="volume")
    assert all(len(str(v)) <= 40 for v in sd.meta.values())
    assert "S" * 41 not in sd.summary() and "S" * 41 not in str(sd.as_dict())



def test_summary_and_as_dict_cut_meta_text_but_keep_numbers():
    long = "K" * 60 + "\x1b[2J"
    sd = I.from_edges([10, 20], [20, 40], [0.5, 0.5], "volume", meta={long: long, "n": 123456789.25})
    text, d = sd.summary(), sd.as_dict()["meta"]
    assert "K" * 41 not in text and "\x1b" not in text and "123456789.25" in text
    assert all(len(k) <= 40 and "\x1b" not in k for k in d) and 123456789.25 in d.values()
    assert all(len(v) <= 40 for v in d.values() if isinstance(v, str))

# --- S15. a channel-number column is never the size --------------------------------------------
@pytest.mark.parametrize("head", ["Channel", "Ch.", "No.", "#", "Index", "Bin", "Class", "Channel number"])
def test_a_channel_number_column_is_an_index(tmp_path, head):
    sd = I.read(write(tmp_path, "c.csv", f"{head},Size (um),Volume %\n1,10,20\n2,20,50\n3,40,30\n"))
    assert sd.sizes_um.tolist() == [10, 20, 40]


# --- S16. a unit with a trailing dot ------------------------------------------------------------
def test_inches_with_a_dot_are_refused_not_read_as_microns(tmp_path):
    with pytest.raises(ValueError, match="unit"):
        I.read(write(tmp_path, "i.csv", "Size (in.),Volume %\n0.0012,40\n0.0024,60\n"))


def test_mm_with_a_dot_converts(tmp_path):
    sd = I.read(write(tmp_path, "m.csv", "Size (mm.),Volume %\n0.01,40\n0.02,60\n"))
    assert sd.sizes_um.tolist() == pytest.approx([10, 20], rel=TOL)


# --- S17. a two-row header ----------------------------------------------------------------------
def test_a_two_row_header_is_joined(tmp_path):
    text = "LS 230\nChannel Diameter (Lower)\tDiff. Volume\num\t%\n10\t10\n20\t20\n40\t30\n80\t40\n"
    sd = I.read(write(tmp_path, "ls.txt", text))
    lo, hi, q = classes(sd)
    assert lo == [10, 20, 40, 80] and q == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)
    assert any("two header rows" in n for n in sd.notes)


def test_a_wingsald_export_with_more_than_5_percent_below_its_range_reads_with_a_warning(tmp_path):
    # a WingSALD export lists the instrument's whole range: 8 % below its smallest size (12.5) is
    # real material, placed one log step below (6.25 to 12.5) with a warning; a plain table with the
    # same curve reads too (T3), its warning saying the size of that material is not known
    from test_importers import sald_set, DAT
    dat = DAT.replace("  12.5:     0:     0\r\n", "  12.5:     8:     8\r\n").replace("    25:    30:    30\r\n",
                                                                                     "    25:    30:    22\r\n")
    sd = I.read(sald_set(tmp_path, dat=dat))
    assert sd.format == "sald_dat"
    nz = sd.share > 0
    assert sd.lower_um[nz].tolist() == [6.25, 12.5, 25, 50]
    assert sd.share[nz] == pytest.approx([0.08, 0.22, 0.5, 0.2], rel=1e-12)
    assert any(n.startswith("warning: 8 % of the volume lies below the instrument's smallest size") for n in sd.notes)
    p = write(tmp_path, "c.csv", "Size (um),Cum. Volume %\n12.5,8\n25,30\n50,80\n100,100\n")
    assert any(n.startswith("warning: 8 % of the material") and "not known" in n for n in I.read(p).notes)


# =============================================================================================
# Fourth review (T1 to T9)

# --- T1. a blank line inside a list of diameters --------------------------------------------------
@pytest.mark.parametrize("text, want", [
    # 15 values in three groups of five: all 15 read
    ("Diameter (um)\n" + "\n".join("\n".join(str(v) for v in g) for g in
                                   ([31, 33, 35, 37, 51], [40, 42, 44, 46, 48], [53, 55, 57, 59, 61])) .replace("51\n40", "51\n\n40")
     .replace("48\n53", "48\n\n53") + "\n", 15),
    ("30\n40\n50\n\n35\n45\n55\n65\n", 7),                           # no header, values falling at the gap
    ("n,Diameter (um)\n1,30\n2,40\n3,50\n\n1,35\n2,45\n3,55\n", 6),   # the count restarts
    ("Image,Diameter (um)\n1,30\n1,40\n\n2,35\n2,45\n\n3,50\n", 5),   # blank lines between images
    ("Area,Feret (um)\n700,30\n900,40\n1200,50\n\n600,28\n950,41\n", 5),
])
def test_a_blank_line_inside_a_diameter_list_is_bridged(tmp_path, text, want):
    sd = I.read(write(tmp_path, "d.csv", text))
    assert sd.kind == "diameters" and len(sd.diameters_um) == want
    assert not any(n.startswith("warning") for n in sd.notes)


def test_a_blank_row_inside_an_excel_diameter_list_is_bridged(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    for r, v in ((1, "Diameter (um)"), (2, 30), (3, 50), (5, 35), (6, 45), (7, 60)):   # row 4 blank
        ws.cell(row=r, column=1, value=v)
    p = tmp_path / "d.xlsx"
    wb.save(p)
    sd = I.read(str(p))
    assert sorted(sd.diameters_um.tolist()) == [30, 35, 45, 50, 60]


def test_a_diameter_block_left_out_is_a_warning(tmp_path):
    # a title line between two images: the second image is another block, left out with a warning
    sd = I.read(write(tmp_path, "d.csv", "n,Diameter (um)\n1,30\n2,40\n3,50\nImage 2\n1,35\n2,45\n"))
    assert sd.diameters_um.tolist() == [30, 40, 50]
    assert any(n.startswith("warning") and "lines 6 to 7" in n and "not read" in n for n in sd.notes)


# --- T2. which table: at least 3 rows, a percentile table last, then the longest by volume ---------
MAIN = "Size (um),Volume %\n10,10\n20,20\n40,30\n80,40\n"


@pytest.mark.parametrize("above", [
    "%Tile,Size (um)\n10,12\n50,35\n90,70\n",                       # percentile tables: share left of size
    "Cumulative (%),Diameter (um)\n10,12\n50,35\n90,70\n",
    "Volume % below,Size (um)\n10,12\n50,35\n90,70\n",
    "Dx (10) (um),Dx (50) (um),Dx (90) (um),Volume concentration (%)\n12,35,70,0.01\n",   # one row
    "Size (um),Volume % passing\n20,30\n80,60\n",                   # two rows
    "Size (um),Volume (%)\n10,50\n20,50\n30,0\n",                   # a shorter volume table
])
def test_the_size_table_is_chosen_over_a_percentile_table_or_summary_above_it(tmp_path, above):
    sd = I.read(write(tmp_path, "t.csv", above + "\n" + MAIN))
    assert sd.sizes_um.tolist() == [10, 20, 40, 80] and sd.share == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)
    assert any(n.startswith("warning") and "not used" in n for n in sd.notes)


def test_a_longer_percentile_table_by_volume_still_ranks_last(tmp_path):
    # 5 rows of percentiles (share left of size, by volume) above the 4-row size table by volume
    pct = "Volume % below,Size (um)\n5,8\n10,12\n50,35\n90,70\n99,120\n"
    sd = I.read(write(tmp_path, "t.csv", pct + "\n" + MAIN))
    assert sd.sizes_um.tolist() == [10, 20, 40, 80] and sd.share == pytest.approx([0.1, 0.2, 0.3, 0.4], rel=TOL)


def test_a_percentile_table_alone_with_a_short_summary_is_still_read(tmp_path):
    # only percentile-type candidates (share left of size) and a one-row summary: the percentile
    # table (3 rows) is used; cumulative 10/50/90 % at 12/35/70 um, 10 % below 12 um
    sd = I.read(write(tmp_path, "t.csv", "D50 (um),Volume %\n35,1\n\nVolume % below,Size (um)\n10,12\n50,35\n90,70\n100,140\n"))
    assert sd.sizes_um.max() <= 140 and sd.share.sum() == pytest.approx(1.0)


# --- T3. more than 5 % below the smallest size: a warning; refused only above 50 % ----------------
@pytest.mark.parametrize("q0", [6.0, 20.0, 50.0])
def test_material_below_the_smallest_size_is_placed_one_step_below_with_a_warning(tmp_path, q0):
    sd = I.read(write(tmp_path, "c.csv", f"Size (um),Cum. Volume %\n10,{q0:g}\n20,{max(q0, 50):g}\n40,100\n"))
    lo, hi, q = classes(sd)
    assert lo == [5, 10, 20] and q == pytest.approx([q0 / 100, (max(q0, 50) - q0) / 100, 0.5], rel=TOL)
    w = [n for n in sd.notes if n.startswith("warning") and "below the smallest size" in n]
    assert len(w) == 1 and f"{q0:g} %" in w[0] and "not known" in w[0]


def test_a_cumulative_starting_above_50_percent_is_refused_as_not_reaching_its_d50(tmp_path):
    with pytest.raises(ValueError, match="does not reach its d50"):
        I.read(write(tmp_path, "c.csv", "Size (um),Cum. Volume %\n10,60\n20,80\n40,100\n"))


def test_a_hydrometer_table_starting_at_8_percent_reads(tmp_path):
    sd = I.read(write(tmp_path, "h.csv", "Particle size (um),Volume % finer\n3,8\n10,30\n50,70\n200,100\n"))
    assert classes(sd)[2] == pytest.approx([0.08, 0.22, 0.40, 0.30], rel=TOL)


# --- T4. which sheet ------------------------------------------------------------------------------
def _book(tmp_path, sheets, name="b.xlsx"):
    """sheets: [(title, rows)] in order; rows of cell values."""
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets:
        ws = wb.create_sheet(title)
        for r in rows:
            ws.append(r)
    p = tmp_path / name
    wb.save(p)
    return str(p)


DATA = [["Size (um)", "Volume %"], [10, 40], [20, 60]]


def _report_with_data(tmp_path, first):
    openpyxl = pytest.importorskip("openpyxl")
    p = _wingsald_xlsx(tmp_path)
    wb = openpyxl.load_workbook(p)
    ws = wb.create_sheet("Data", 0 if first else None)
    for r in DATA:
        ws.append(r)
    wb.save(p)
    return p


def test_a_data_sheet_first_is_read_before_a_report_on_another_sheet(tmp_path):
    p = _report_with_data(tmp_path, first=True)
    for kw in ({}, {"sheet": "Data"}):
        sd = I.read(p, **kw)
        assert sd.format == "table" and sd.share == pytest.approx([0.4, 0.6], rel=TOL)
    w = [n for n in I.read(p).notes if n.startswith("warning") and "other sheets" in n]
    assert len(w) == 1 and "'Report'" in w[0] and "'Statistical'" in w[0] and "'Empty'" not in w[0]
    assert I.read(p, sheet="Report").format == "sald_xlsx"


def test_a_wingsald_report_page_first_with_the_table_on_a_later_sheet_is_a_report(tmp_path):
    # WingSALD writes a report page (its version line, a few numbers, no table) before the sheet
    # with the Diam/Cum%/Diff% table: the workbook is still read as a WingSALD report
    openpyxl = pytest.importorskip("openpyxl")
    p = _wingsald_xlsx(tmp_path)
    wb = openpyxl.load_workbook(p)
    ws = wb.create_sheet("Page", 0)
    ws.append(["Shimadzu SALD-2300(WingSALD II:Version 9.9.9)"])
    ws.append(["Refractive index", 1.6])
    wb.save(p)
    sd = I.read(p)
    assert sd.format == "sald_xlsx" and classes(sd)[2] == pytest.approx(WANT[2], rel=TOL)


def test_sheet_given_is_honoured_by_detection(tmp_path):
    p = _report_with_data(tmp_path, first=False)
    assert I.detect_format(p, sheet="Data")[0] == "table"
    assert I.read(p, sheet="Data").share == pytest.approx([0.4, 0.6], rel=TOL)
    assert I.read(p).format == "sald_xlsx"


@pytest.mark.parametrize("cap, value, big", [
    ("MAX_ROWS", 20, [[k] for k in range(30)]),
    ("MAX_COLUMNS", 10, [[None] * 20 + [1]]),
    ("MAX_CELLS", 50, [[1] * 10 for _ in range(10)]),
])
def test_an_oversize_other_sheet_does_not_stop_the_good_one(tmp_path, monkeypatch, cap, value, big):
    p = _book(tmp_path, [("Data", DATA), ("Big", big)])
    monkeypatch.setattr(I, cap, value)
    for kw in ({}, {"sheet": "Data"}):
        assert I.read(p, **kw).share == pytest.approx([0.4, 0.6], rel=TOL)
    with pytest.raises(ValueError, match=cap):
        I.read(p, sheet="Big")


def test_an_oversize_other_sheet_part_does_not_stop_the_good_one(tmp_path, monkeypatch):
    p = _book(tmp_path, [("Data", DATA), ("Big", [[k] * 5 for k in range(200)])])
    with zipfile.ZipFile(p) as z:
        sizes = {i.filename: i.file_size for i in z.infolist()}
    monkeypatch.setattr(I, "MAX_XLSX_SHEET_BYTES", sizes["xl/worksheets/sheet2.xml"] - 1)
    assert sizes["xl/worksheets/sheet1.xml"] < I.MAX_XLSX_SHEET_BYTES
    monkeypatch.setattr(I, "MAX_XLSX_UNPACKED_BYTES", 10 ** 9)
    assert I.read(p).share == pytest.approx([0.4, 0.6], rel=TOL)
    with pytest.raises(ValueError, match="MAX_XLSX_SHEET_BYTES"):
        I.read(p, sheet="Big")


# --- T5. a units row joins a row above only when that row names the same columns ------------------
@pytest.mark.parametrize("title", ["Powder passed through 1 mm screen", "Ti64 <63 um", "Powder after the sieve",
                                   "Max size 0.1 mm"])
def test_a_title_above_a_units_row_is_not_joined(tmp_path, title):
    sd = I.read(write(tmp_path, "t.csv", f"{title}\num,vol %\n30,40\n60,60\n"))
    assert sd.sizes_um.tolist() == [30, 60] and sd.share == pytest.approx([0.4, 0.6], rel=TOL)


def test_the_unit_of_a_joined_header_comes_from_the_units_row(tmp_path):
    sd = I.read(write(tmp_path, "t.csv", "Size (mm),Volume\num,%\n30,40\n60,60\n"))
    assert sd.sizes_um.tolist() == [30, 60]


# --- T6. a statistics sheet's table and the other sheets' Median D: warned about, never refused ----
def test_a_statistics_sheet_far_from_the_other_sheets_median_is_warned_not_refused(tmp_path):
    sd = I.read(_wingsald_xlsx(tmp_path, median=6.0), sheet="Statistical")
    assert classes(sd)[2] == pytest.approx(WANT[2], rel=TOL)
    assert "Median D (um)" not in sd.meta
    far = [n for n in sd.notes if "no Median D of its own" in n]
    assert len(far) == 1 and far[0].startswith("warning:") and "more than one channel away" in far[0]


def test_a_statistics_sheet_near_the_other_sheets_median_agrees(tmp_path):
    first = I.read(_wingsald_xlsx(tmp_path, median=6.0), sheet="Statistical")
    d50 = float(re.search(r"d50 of the table ([0-9.]+) um", " ".join(first.notes)).group(1))
    sd = I.read(_wingsald_xlsx(tmp_path, median=d50), sheet="Statistical")
    near = [n for n in sd.notes if "no Median D of its own" in n]
    assert len(near) == 1 and not near[0].startswith("warning:") and "agrees" in near[0]


# --- T7. a cumulative flat at exactly 50 %: any median on the plateau agrees ----------------------
# edges 160, 80, 40, 20, 10, 5, cumulative 100, 50, 50, 50, 20, 0: 50 % from 20 to 80 um
@pytest.mark.parametrize("median", [20.0, 30.0, 80.0])
def test_a_median_anywhere_on_a_50_percent_plateau_agrees(tmp_path, median):
    sd = I.read(_wingsald_xlsx(tmp_path, cums=[100, 50, 50, 50, 20, 0], diffs=[50, 0, 0, 30, 20, 0], median=median))
    assert any("agrees" in n for n in sd.notes)


def test_a_median_far_below_a_50_percent_plateau_is_still_an_error(tmp_path):
    with pytest.raises(ValueError, match="Median D"):
        I.read(_wingsald_xlsx(tmp_path, cums=[100, 50, 50, 50, 20, 0], diffs=[50, 0, 0, 30, 20, 0], median=3.0))


# --- T8. a bare 'Cum. retained' column: percent only when it ends at 100 --------------------------
# cumulative 1, 5, 20, 40 of 50 g = 2, 10, 40, 80 %: on 150 2 %, on 75 8, on 45 30, on 38 40, pan 20
@pytest.mark.parametrize("last", ["Pan,50\n", "Total,50\n"])
def test_bare_cumulative_retained_in_grams_is_divided_by_the_pan_or_total(tmp_path, last):
    sd = I.read(write(tmp_path, "s.csv", "Sieve (um),Cum. retained\n150,1\n75,5\n45,20\n38,40\n" + last))
    assert classes(sd)[2] == pytest.approx([0.2, 0.4, 0.3, 0.08, 0.02], rel=1e-9)
    assert any(n.startswith("warning") and "50" in n and "not 100" in n for n in sd.notes)


def test_bare_cumulative_retained_without_pan_or_total_not_ending_at_100_is_refused(tmp_path):
    with pytest.raises(ValueError, match="pan or total"):
        I.read(write(tmp_path, "s.csv", "Sieve (um),Cum. retained\n150,1\n75,5\n45,20\n38,40\n"))


# --- T9. cells counted in every XML part, wherever the sheet is stored ----------------------------
@pytest.mark.parametrize("where", ["xl/data/sheet1.xml", "xl/worksheets/a/sheet1.xml"])
def test_cells_are_counted_in_a_sheet_stored_elsewhere(tmp_path, monkeypatch, where):
    openpyxl = pytest.importorskip("openpyxl")
    ok = _book(tmp_path, [("Data", DATA + [[k, 1] for k in range(30, 60)])], name="ok.xlsx")
    out = tmp_path / "moved.xlsx"
    rel = where[len("xl/"):]
    with zipfile.ZipFile(ok) as zi, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        for i in zi.infolist():
            b = zi.read(i)
            name = i.filename
            if name == "xl/worksheets/sheet1.xml":
                name = where
            elif name in ("xl/_rels/workbook.xml.rels", "[Content_Types].xml"):
                b = b.replace(b"/xl/worksheets/sheet1.xml", ("/" + where).encode()) \
                     .replace(b"worksheets/sheet1.xml", rel.encode())
            zo.writestr(name, b)
    assert I.read(str(out)).share.sum() == pytest.approx(1.0)        # openpyxl reads the moved sheet
    monkeypatch.setattr(I, "MAX_CELLS", 20)

    def no(*a, **k):
        raise AssertionError("openpyxl opened the workbook before the cell count")
    monkeypatch.setattr(openpyxl, "load_workbook", no)
    with pytest.raises(I.ImportError_, match=r"cells \(MAX_CELLS\)"):
        I.read(str(out))
