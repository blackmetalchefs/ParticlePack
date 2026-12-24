"""Read particle size data as instruments and people produce it (docs/FANG_LAB_SPEC.md, 9.4).

    from particula import importers
    sd = importers.read("sample.dat")          # format detected; or format="sald_dat", ...
    print(sd.summary())                        # what was read and every assumption made
    cut = sd.to_cut(weight_fraction=0.5, density=4.43)   # a particula.psd.Cut

Every reader returns a `SizeData`: either a binned distribution (channels with lower and upper
edges, or channel centres, and the share of each channel, on a volume or number basis) or a list of
measured diameters (number basis, one particle each). Sizes are in microns. `notes` lists what was
read and everything that was assumed; nothing is assumed silently. A file the reader does not
understand raises `ImportError_` (a ValueError) saying what it expected.

Formats
-------
`plain`      A plain size file (README, 'Plain size files'; `read_plain`, `write_plain`): UTF-8,
             blank and '#' comment lines, then exactly one of five headers
             (lower_um,upper_um,volume_percent; size_um,cum_volume_percent_under; diameter_um;
             lower_um,upper_um,weight_percent; center_um,volume_percent) and only numbers (decimal
             point, scientific notation allowed; sizes 1e-4 to 1e6 um; channels may have gaps and
             come in any order). Nothing is guessed; any deviation is an error naming the line.
             Format auto takes a file as plain when its first line that is not blank or a comment
             is one of the five headers (letter case, spaces and trailing commas aside): such a
             file is only ever read by the strict reader.
Every other reader but the WingSALD ones (GUESSED: ls230, table, sieve, diameters) works the
layout out from headers and numbers, and every such reading carries one standing warning
(`standing_warning`) saying to compare the d10/d50/d90 with the instrument's report or to rewrite
the file as a plain size file. `SizeData.as_read_percentiles` gives those d10/d50/d90:
interpolated on the cumulative volume curve in log size, and marked not known when they lie in
material placed below the smallest listed size or finest sieve (`below_um`).
`sald_dat`   Shimadzu SALD-2300 / WingSALD II `.dat` (the distribution WingSALD stored). After the
             `PSD1 ::<n>:3:U:...` line come n rows `diameter : cumulative % undersize : differential %`,
             diameters falling from 2500 um to 0.017 um, then a `0 : 0 : 0` row. The diameters are
             channel EDGES: the cumulative is defined at each one, and the differential % of a row is
             the share between that diameter and the next smaller one (diff[i] = cum[i] - cum[i+1],
             which the reader checks). The basis is read from the `.ocf` beside the file (same
             name): `std:3` is volume, the WingSALD default ("Dimension of Particle Amount" is chosen
             from number, length, area, volume, so 3 is volume). Any other
             value, or no `.ocf`, is refused unless `basis=` is given, because it has not been checked
             whether the stored `.dat` then holds that basis or still the volume distribution.
             A set whose distribution is all zero (WingSALD `Mean` sets keep none) is refused.
`sald_csv`   WingSALD II `.csv` export: quoted key-value lines, then a `"Diam","Cum%","Diff%"` table
             (same edge convention as the `.dat`). Basis from the `.ocf` beside it, as above.
`sald_xlsx`  WingSALD II Excel report (recognised by its "WingSALD II" version line): sheets with
             label/value rows (Median D, ...), a percentile row and a "Diam"/"Cum%"/"Diff%" table,
             often in several groups of columns side by side, diameters falling from 2500 um (same
             edge convention as the `.dat`); a statistics sheet holds the mean of several
             measurements under "Mean Value" (its "Std Dev" columns are not read). The first sheet
             with such a table is read (`sheet=` chooses another; a note names the others). Basis
             from the report's "Dim of Particle Amount" row (Volume) or a Q3 header, else `basis=`.
             Blank rows inside the table are skipped. When the sheet read gives its own Median D,
             the table's d50 must lie within one channel of it (anywhere on a cumulative flat at
             50 %), else the file is refused. A sheet with no Median D (a statistics sheet) is compared
             with the other sheets' values: a d50 more than one channel outside their range is a
             warning, since a mean of several measurements lies among them. Recognised
             in format auto when a sheet names WingSALD II and the sheet to be read (see "Workbooks")
             holds the table or is itself a WingSALD sheet.
`ls230`      Beckman Coulter LS 230 ASCII/table export: a table whose size column is the channel's
             LOWER edge ("Channel Diameter (Lower)" or a header with "lower") and a "Volume %" or
             "Number %" differential column (or "Cum. <" cumulative). Recognised by "LS 230",
             "LS230" or "Coulter" in the text. NOT TESTED AGAINST A REAL EXPORT: it is the generic
             table reader with the LS column names.
`table`      Any CSV, TSV or Excel table of size channels with a share per channel, differential or
             cumulative (undersize or oversize), see "Generic tables" below.
`sieve`      Sieve analysis: sieve openings (unit from the header: um, mm) or ASTM E11 mesh numbers
             (a header with 'mesh', 'No.', '#', 'Mesh per inch', or mesh=True; a length unit such as
             'Mesh size (um)' wins), or cut labels such as `-325/+400`,
             `+100`, with an optional `pan` row. The amount column is chosen by its header: weight or
             percent retained on each sieve, cumulative percent retained, or percent passing (the
             cumulative kinds are turned into the amount on each sieve; with no % and no mass unit
             in the header, a cumulative retained column is percent when it ends at 100 (pan row,
             else total row, else last row), a mass divided by its pan or total row otherwise (both
             with a warning), and refused with neither; a passing column within 0 to 100 is percent
             with a warning). A blank or
             '-' amount counts as 0 in a retained column and is refused on a sieve of a cumulative or
             passing one (a blank pan row there is skipped: the pan is worked out). Several retained columns must
             agree, else `weight_column=` chooses. Weight is
             taken as volume (one material). The top sieve's upper edge and the pan's lower edge are
             not measured: weight on the top sieve gets an upper edge of sqrt(2) x its opening and the
             pan a lower edge of half the smallest opening (both stated in notes; `pan_lower_um=`
             overrides). Each class is a channel at the geometric mean of its edges.
`diameters`  A list of measured particle diameters (image analysis): one column, or a column named
             like "diameter", "ECD", "Feret". Number basis, one row per particle. Equivalent-circle
             diameters from 2D images are taken as sphere diameters (a note says so).

Generic tables (CSV/TSV/Excel)
------------------------------
- Extra lines above the header and a summary block below the numbers are skipped (and reported).
  A file with several blocks of numbers (a percentile table above or below the size table, a
  'Mean' and its value, a date alone on a line, another sample) uses a block headed with a size
  and a share column: blocks of fewer than 3 rows count only when no headed block is longer, a
  percentile table (its share column left of its size column) ranks last, then the longest by
  volume, else the longest. Without such headers the longest block, or the first when the blocks
  are equally long or repeat the same header. A note names
  the lines used and skipped, and another table not used is a warning; if that is the wrong
  block, keep only the size table. A text cell inside a column of numbers (a row with the table's
  columns between two parts of it, with no blank line, header or summary label such as 'Mean'
  between) is refused, as is text in the first row of numbers; a shorter line (a footnote) is
  skipped. A blank line is bridged when the rows after it have the table's columns and go on with
  its sizes in the same direction; in a list of diameters, when the row after it has its last
  number in the same column (a block of a diameter file left out is a warning). Cells right of
  the table after an empty column are not read (a note says so). A row of units only ('um', '%')
  under a row of as many names (at least two) is a two-row header and is joined with it, the
  unit taken from the units row; a title above a units row is not joined.
- Workbooks: the sheet given (sheet=), else the first sheet that holds numbers; other sheets
  holding numbers get a warning naming them. The caps (MAX_XLSX_SHEET_BYTES, MAX_CELLS, counted
  in every XML part of the file, MAX_ROWS, MAX_COLUMNS) refuse the sheet being read; another
  sheet over a cap is skipped.
- Delimiter: comma, semicolon or tab, whichever splits the data rows into the same number of
  fields. With a semicolon or tab every comma in a number is a decimal comma (`12,5`); in a
  comma-delimited file a quoted `1,180` is a thousands separator and a quoted `12,5` a decimal
  comma. A column mixing decimal commas with decimal points is refused. A data row with more values
  than the header has columns is refused. Columns headed like a row or channel number are skipped;
  a column headed 'Channel', 'Ch.', 'No.', '#', 'Index', 'Bin' or 'Class' that holds consecutive
  whole numbers is an index, not the size, when another column is headed as a size.
- Units from the header: um, µm, micron, micrometer, mm, millimeter, nm, nanometer (`(µm)`,
  `[um]`, `size_um`, also with a trailing dot: `(mm.)`). A size column with no unit is taken as
  microns, and a note says so. A
  header with a length unit and no share word ('Size below (um)', 'Over (um)') is a size
  column: below/under/to name each channel's upper edge, over/above/from its lower edge.
- A cumulative column given as fractions of 1 is refused (give percent), and so is one with more
  than 5 % above the largest size (the table looks incomplete) or more than 50 % below the
  smallest (it does not reach its d50). Material below the smallest size is placed in a channel
  one log step below (a note; above 5 % a warning that its size is not known), and up to 5 %
  above the largest one log step above. A differential column that
  does not sum to 100 % is scaled to 100 with a warning note (or read as fractions when it sums to 1).
  A percent column over 105 % that rises or falls steadily with size is refused as probably
  cumulative, unless columns= names it a differential.
- Columns found by header words: size ("size", "diam", "particle", "channel", "bin", "x"), with
  "lower"/"from"/"min" or "upper"/"to"/"max" for edges; cumulative ("cum", "passing", "undersize",
  "finer", "<"; "oversize", "retained", ">" for oversize); differential ("diff", "%", "frequency",
  "volume", "number", "q3"). Basis from the same headers ("vol", "mass", "weight", "wt" -> volume;
  "number", "count", "num" -> number). A table without such headers, or whose basis it cannot see,
  needs `columns=` / `basis=`; the guesses made are listed in notes.
- Channel sizes: with a lower and an upper column, or with a cumulative column, the sizes are edges
  (a cumulative is defined at a size). With only one size column and a differential column, the
  sizes are taken as channel CENTRES (pass `sizes="edges"` with `edge_side="upper"` or "lower" when
  each row is labelled by one edge of its channel). With both cumulative and differential, the
  reader checks which edge labels the differential and reports it.
- Differential per log size (`q/log x`, `dQ/dlogx`) is refused: export the differential percent.

Limits
------
A file over MAX_FILE_BYTES (20 MB), with more than MAX_ROWS (200,000) rows or a row of more than
MAX_COLUMNS (500) columns is refused; so is an Excel workbook that unpacks to more than
MAX_XLSX_UNPACKED_BYTES (100 MB), has a sheet part over MAX_XLSX_SHEET_BYTES (30 MB) or a sheet
with more than MAX_CELLS (2,000,000) cells (counted in the sheet's XML before the workbook is
opened). Instrument exports are far smaller. Excel rows are read as stored, not padded to the
sheet's stated width.
Error messages, notes, `summary()` and `as_dict()` show text taken from a file only cut to
SHOW_CHARS (40) printable characters, and numbers as they are; of an .ocf file they show only a
std: value of up to three digits.

Representative size of a channel with edges a < b: the geometric mean sqrt(a b), which is how
WingSALD defines a channel's representative diameter on its log size scale (WingSALD manual,
appendix E). This is the diameter psd.py places the channel's grains at.
"""
from __future__ import annotations

import csv
import io
import math
import os
import re
import threading
import zipfile
from dataclasses import dataclass, field

import numpy as np
from zlib import error as zlib_error


class ImportError_(ValueError):
    """The file could not be read as size data (the message says why and what was expected)."""


FORMATS = ("plain", "sald_dat", "sald_csv", "sald_xlsx", "ls230", "table", "sieve", "diameters")
GUESSED = ("ls230", "table", "sieve", "diameters")   # layouts worked out from headers and numbers
MAX_FILE_BYTES = 20_000_000      # largest size file read
MAX_ROWS = 200_000               # most rows (lines) in a table
MAX_COLUMNS = 500                # most columns in a row
MAX_XLSX_UNPACKED_BYTES = 100_000_000   # most bytes an Excel workbook may unpack to
MAX_XLSX_SHEET_BYTES = 30_000_000       # most bytes one sheet part (xl/worksheets/*.xml) may unpack to
MAX_CELLS = 2_000_000            # most cells read from one Excel sheet
SHOW_CHARS = 40                  # a header or label from a size file is shown at most this long


def _show(text) -> str:
    """Text from a size file as notes and errors show it: printable characters only, runs of
    whitespace made one space, at most SHOW_CHARS characters (cut with '...')."""
    t = " ".join("".join(ch if ch.isprintable() else " " for ch in str(text)).split())
    return t if len(t) <= SHOW_CHARS else t[:SHOW_CHARS - 3] + "..."


def _shown_value(v):
    """A meta value as shown: numbers as they are, text cut like _show."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else _show(v)


# ---------------------------------------------------------------------------------------------
# The common form
@dataclass
class SizeData:
    """Size data in microns. kind "distribution": channels with `share` (sums to 1); edges in
    `lower_um`/`upper_um` (NaN where not known) and the representative size per channel in
    `sizes_um`. kind "diameters": `diameters_um`, one per measured particle (number basis)."""
    kind: str
    basis: str                                   # "volume" or "number"
    source: str = ""
    format: str = ""
    sizes_um: np.ndarray | None = None
    share: np.ndarray | None = None
    lower_um: np.ndarray | None = None
    upper_um: np.ndarray | None = None
    channel_sizes: str = ""                      # "edges" or "centres" (what the file gave)
    diameters_um: np.ndarray | None = None
    notes: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    below_um: float | None = None                # material placed below this size (smallest listed
                                                 # size or finest sieve): its size is not known

    def __post_init__(self):
        if self.kind not in ("distribution", "diameters"):
            raise ValueError(f"kind must be 'distribution' or 'diameters', not {self.kind!r}")
        if self.basis not in ("volume", "number"):
            raise ValueError(f"basis must be 'volume' or 'number', not {self.basis!r}")
        if self.kind == "diameters":
            d = np.asarray(self.diameters_um, float)
            if d.ndim != 1 or len(d) == 0 or not np.all(np.isfinite(d)) or np.any(d <= 0):
                raise ImportError_(f"{self.source}: diameters must be a non-empty list of positive numbers")
            self.diameters_um = d
            if self.basis != "number":
                raise ValueError("measured diameters are a number basis")
        else:
            s = np.asarray(self.sizes_um, float)
            q = np.asarray(self.share, float)
            if s.shape != q.shape or s.ndim != 1 or len(s) == 0:
                raise ImportError_(f"{self.source}: sizes and shares must be lists of the same length")
            if not (np.all(np.isfinite(s)) and np.all(s > 0)):
                raise ImportError_(f"{self.source}: channel sizes must be positive numbers")
            if not np.all(np.isfinite(q)) or np.any(q < 0) or q.sum() <= 0:
                raise ImportError_(f"{self.source}: channel shares must be non-negative with a positive total")
            self.sizes_um, self.share = s, q / q.sum()
            for name in ("lower_um", "upper_um"):
                v = getattr(self, name)
                setattr(self, name, np.full(len(s), np.nan) if v is None else np.asarray(v, float))

    # -- for psd.py ----------------------------------------------------------------------------
    def to_cut(self, weight_fraction=None, density=None, name="", count_fraction=None):
        """A particula.psd.Cut holding this size data (psd.from_cuts does the arithmetic)."""
        from .psd import Cut
        if self.kind == "diameters":
            return Cut(weight_fraction=weight_fraction, diameters_um=self.diameters_um.tolist(),
                       density=density, count_fraction=count_fraction, name=name)
        keep = self.share > 0
        return Cut(weight_fraction=weight_fraction, density=density, count_fraction=count_fraction,
                   name=name, laser={"sizes_um": self.sizes_um[keep].tolist(),
                                     "percent": (self.share[keep] * 100).tolist(),
                                     "basis": self.basis})

    def to_psd(self, unit_um: float):
        """This powder alone as a PSD (number proportions, diameters in units)."""
        from .psd import from_cuts
        return from_cuts([self.to_cut(1.0, name=os.path.basename(self.source) or "powder")], unit_um)

    # -- describing ----------------------------------------------------------------------------
    def volume_percentiles(self) -> dict:
        """Volume-weighted d10/d50/d90 (um), the discrete rule of psd.describe."""
        from .psd import describe
        p = self.to_psd(1.0)
        info = describe(p, 1.0)
        return {k: info[f"d{k}_volume"] for k in (10, 50, 90)}

    def as_read_percentiles(self) -> dict:
        """Volume d10/d50/d90 as read: {10: (um, known), 50: ..., 90: ...}, interpolated on the
        cumulative volume curve in log size (linear in log size inside each channel; channels
        given as centres get edges halfway between neighbouring centres in log, the outer ones
        half a step out; measured diameters: the curve rises at each particle, by its volume).
        known is False when the percentile lies in material placed below the smallest listed
        size or finest sieve (`below_um`): the value is then that size, and the percentile is
        only known to lie below it ("d10 < 30 (not known)")."""
        if self.kind == "diameters":
            d = np.sort(self.diameters_um)
            v = d ** 3
            x, c = np.log(d), np.cumsum(v) / v.sum()
            out = {}
            for p in (10, 50, 90):
                f = p / 100.0
                k = int(np.searchsorted(c, f - 1e-12))
                if k == 0:
                    out[p] = (float(d[0]), True)
                else:
                    t = (f - c[k - 1]) / (c[k] - c[k - 1])
                    out[p] = (float(np.exp(x[k - 1] + t * (x[k] - x[k - 1]))), True)
            return _finite_percentiles(self, out)
        s = self.sizes_um
        lo, hi = self.lower_um.copy(), self.upper_um.copy()
        if np.any(~np.isfinite(lo)) or np.any(~np.isfinite(hi)):
            lo, hi = centre_edges(s)
        v = self.share if self.basis == "volume" else self.share * s ** 3
        v = v / v.sum()
        o = np.lexsort((hi, lo))
        lo, hi, v = lo[o], hi[o], v[o]
        c_hi = np.cumsum(v)
        c_lo = c_hi - v
        out = {}
        for p in (10, 50, 90):
            f = p / 100.0
            k = int(np.searchsorted(c_hi, f - 1e-12))
            k = min(k, len(v) - 1)
            while k < len(v) - 1 and v[k] <= 0:
                k += 1
            if v[k] <= 0 or hi[k] <= lo[k]:
                val = float(hi[k])
            else:
                t = (f - c_lo[k]) / v[k]
                val = float(lo[k] if t <= 0 else hi[k] if t >= 1 else
                            np.exp(np.log(lo[k]) + t * (np.log(hi[k]) - np.log(lo[k]))))
            below = (self.below_um is not None and k == 0 and hi[0] <= self.below_um * (1 + 1e-12)
                     and f < c_hi[0] - 1e-12)
            out[p] = (float(self.below_um), False) if below else (val, True)
        return _finite_percentiles(self, out)

    def percentiles_text(self) -> str:
        """The as-read d10/d50/d90 (as_read_percentiles) as every output shows them."""
        return percentiles_text(self.as_read_percentiles())

    def summary(self) -> str:
        lines = [f"source: {self.source}", f"format: {self.format}"]
        if self.kind == "diameters":
            d = self.diameters_um
            lines.append(f"{len(d)} measured diameters, {d.min():.4g} to {d.max():.4g} um, "
                         f"number mean {d.mean():.4g} um (number basis)")
        else:
            nz = self.share > 0
            lines.append(f"{len(self.share)} channels ({int(nz.sum())} with a positive share), "
                         f"{self.basis} basis, channel sizes given as {self.channel_sizes}")
            lo = self.lower_um[nz]
            hi = self.upper_um[nz]
            lines.append(f"non-empty channels span {np.nanmin(np.where(np.isnan(lo), self.sizes_um[nz], lo)):.4g}"
                         f" to {np.nanmax(np.where(np.isnan(hi), self.sizes_um[nz], hi)):.4g} um")
        try:
            lines.append("volume d10 / d50 / d90 as read: " + self.percentiles_text())
        except ValueError as exc:
            lines.append(f"volume d10 / d50 / d90 as read: not worked out ({exc})")
        for k, v in self.meta.items():
            lines.append(f"{_show(k)}: {_shown_value(v)}")
        lines += [f"note: {n}" for n in self.notes]
        return "\n".join(lines)

    def as_dict(self) -> dict:
        out = {"kind": self.kind, "basis": self.basis, "source": self.source, "format": self.format,
               "notes": list(self.notes), "meta": {_show(k): _shown_value(v) for k, v in self.meta.items()}}
        if self.kind == "diameters":
            out["diameters_um"] = self.diameters_um.tolist()
        else:
            out.update(channel_sizes=self.channel_sizes, sizes_um=self.sizes_um.tolist(),
                       share=self.share.tolist(),
                       lower_um=[None if math.isnan(x) else x for x in self.lower_um.tolist()],
                       upper_um=[None if math.isnan(x) else x for x in self.upper_um.tolist()])
        return out


def _finite_percentiles(sd, out):
    if not all(math.isfinite(v) and v > 0 for v, _ in out.values()):
        raise ImportError_(f"{sd.source}: the d10/d50/d90 cannot be worked out (the sizes are too large or too "
                           "small to place channel edges)")
    return out


def centre_edges(sizes_um):
    """Channel edges (lower, upper) for channels given by their centres: halfway between
    neighbouring centres in log size, the outer edges half a step out (one centre alone: no
    width). Used wherever edges are needed for centres (the as-read percentiles)."""
    s = np.asarray(sizes_um, float)
    lo, hi = np.empty(len(s)), np.empty(len(s))
    o = np.argsort(s)
    if len(s) == 1:
        lo[:], hi[:] = s, s
        return lo, hi
    ls = np.log(s[o])
    mid = (ls[1:] + ls[:-1]) / 2
    e = np.concatenate([[ls[0] - (mid[0] - ls[0])], mid, [ls[-1] + (ls[-1] - mid[-1])]])
    with np.errstate(over="ignore", under="ignore"):
        lo[o], hi[o] = np.exp(e[:-1]), np.exp(e[1:])
    return lo, hi


def percentiles_text(pc) -> str:
    """{10: (um, known), ...} as shown: 'd10 = 12.6, d50 = 26.39, d90 = 56.57 um', a percentile
    in material below the smallest size as 'd10 < 30 (not known)'."""
    return ", ".join(f"d{k} = {pc[k][0]:.4g}" if pc[k][1] else f"d{k} < {pc[k][0]:.4g} (not known)"
                     for k in (10, 50, 90)) + " um"


def from_edges(lower_um, upper_um, share, basis, *, source="", format="", notes=None,
               meta=None) -> SizeData:
    """A distribution from channel edges (lower < upper) and the share of each channel; the
    representative size is the geometric mean of the edges."""
    lo, hi, q = (np.asarray(a, float) for a in (lower_um, upper_um, share))
    if not (lo.shape == hi.shape == q.shape) or lo.ndim != 1:
        raise ImportError_(f"{source}: edges and shares must be lists of the same length")
    if np.any(~np.isfinite(lo)) or np.any(~np.isfinite(hi)) or np.any(lo <= 0) or np.any(hi <= lo):
        raise ImportError_(f"{source}: every channel needs 0 < lower edge < upper edge")
    notes = list(notes or [])
    o = np.lexsort((hi, lo))
    bad = np.nonzero(lo[o][1:] < hi[o][:-1] * (1 - 1e-9))[0]
    if len(bad):
        k = bad[0]
        notes.append(f"warning: channels overlap ({lo[o][k]:.4g}-{hi[o][k]:.4g} um and {lo[o][k + 1]:.4g}-"
                     f"{hi[o][k + 1]:.4g} um{f', and {len(bad) - 1} more' if len(bad) > 1 else ''}); the shares are "
                     "used as given: check the file")
    return SizeData("distribution", basis, source, format, sizes_um=np.sqrt(lo * hi), share=q,
                    lower_um=lo, upper_um=hi, channel_sizes="edges", notes=notes, meta=dict(meta or {}))


# ---------------------------------------------------------------------------------------------
# Cumulative to channels
def channels_from_cumulative(edges_um, cum_percent, *, source="", oversize=False, notes=None,
                             instrument_range=False):
    """Channel edges and shares from a cumulative curve given at sizes (any order).

    Undersize Q at ascending edges e_0 < ... < e_m gives channels [e_i, e_i+1] with share
    Q_i+1 - Q_i. Oversize is turned into undersize (100 - Q) first. Q at the smallest size above
    0 (material below the smallest size) becomes a channel [e_0^2 / e_1, e_0] (one log step
    below, an assumption that is noted); Q at the largest size below 100 likewise a channel
    above. A fall of more than 1e-6 % between two sizes is an error naming the sizes."""
    notes = notes if notes is not None else []
    e = np.asarray(edges_um, float)
    Q = np.asarray(cum_percent, float)
    order = np.argsort(e, kind="stable")
    e, Q = e[order], Q[order]
    if np.nanmax(Q) <= 1.0 + 1e-9 and np.nanmax(Q) > 0:
        raise ImportError_(f"{source}: the cumulative values run from {np.nanmin(Q):g} to {np.nanmax(Q):g}: "
                           "fractions of 1, not percent; give the cumulative in percent (x 100)")
    if oversize:
        Q = 100.0 - Q
        notes.append("cumulative column is oversize (falls with size); used 100 - value as undersize")
    if len(e) < 2:
        raise ImportError_(f"{source}: a cumulative curve needs at least two sizes")
    if np.any(np.diff(e) <= 0):
        raise ImportError_(f"{source}: the same size appears twice in the cumulative table")
    dq = np.diff(Q)
    if np.any(dq < -1e-6):
        i = int(np.argmax(dq < -1e-6))
        raise ImportError_(f"{source}: cumulative undersize falls from {Q[i]:g} % at {e[i]:g} um to "
                           f"{Q[i + 1]:g} % at {e[i + 1]:g} um; it must not decrease with size")
    if Q[-1] > 100 + 0.5 or Q[0] < -0.5:
        raise ImportError_(f"{source}: cumulative values run from {Q[0]:g} to {Q[-1]:g}; expected percent from 0 to 100")
    lo, hi, share = list(e[:-1]), list(e[1:]), list(np.maximum(dq, 0.0))
    if Q[0] > 50:
        raise ImportError_(f"{source}: the cumulative curve starts at {Q[0]:g} % at the smallest size {e[0]:g} um, "
                           f"so more than half of the material lies below the smallest size: the file does not reach "
                           "its d50 (the median); export the full range")
    if Q[0] > 5 and instrument_range:
        # a WingSALD export lists the instrument's whole range: its smallest size is the instrument's
        # smallest, so material below it is real (seen on full-range exports), not a cut table
        notes.append(f"warning: {Q[0]:.4g} % of the volume lies below the instrument's smallest size {e[0]:.4g} um "
                     "(more than 5 %); it is placed one log step below, so the fine end is uncertain")
    elif Q[0] > 5:
        notes.append(f"warning: {Q[0]:.4g} % of the material lies below the smallest size {e[0]:.4g} um (more than "
                     "5 %); the size of that material is not known: it is placed one log step below, so the fine "
                     "end is uncertain")
    if Q[0] > 1e-9:
        lo.insert(0, e[0] * e[0] / e[1])
        hi.insert(0, e[0])
        share.insert(0, Q[0])
        notes.append(f"{Q[0]:.4g} % lies below the smallest size {e[0]:.4g} um; placed in a channel "
                     f"{lo[0]:.4g} to {e[0]:.4g} um (one log step below)")
    if Q[-1] < 100 - 1e-6:
        if Q[-1] < 95:
            raise ImportError_(f"{source}: the cumulative curve ends at {Q[-1]:g} %, so {100 - Q[-1]:g} % "
                               "lies above the largest size; the table looks incomplete (a WingSALD export limited to a "
                               "size range does this: use the .dat or export the full range)")
        lo.append(e[-1])
        hi.append(e[-1] * e[-1] / e[-2])
        share.append(100 - Q[-1])
        notes.append(f"{100 - Q[-1]:.4g} % lies above the largest size {e[-1]:.4g} um; placed in a channel "
                     f"{e[-1]:.4g} to {hi[-1]:.4g} um (one log step above)")
    return np.array(lo), np.array(hi), np.array(share)


def _mark_below(sd, edges):
    """Mark material that channels_from_cumulative placed below the smallest listed size."""
    e0 = float(np.min(edges))
    if len(sd.lower_um) and float(np.min(sd.lower_um)) < e0 * (1 - 1e-12):
        sd.below_um = e0
    return sd


# ---------------------------------------------------------------------------------------------
# Low-level text helpers
_NUM = re.compile(r"^[+-]?(\d+([.]\d*)?|[.]\d+)([eE][+-]?\d+)?$")
_NUM_COMMA = re.compile(r"^[+-]?\d+,\d+([eE][+-]?\d+)?$")
_NUM_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+([.]\d+)?$")


def _check_size(path):
    try:
        n = os.path.getsize(path)
    except OSError as exc:
        raise ImportError_(f"{path}: cannot open ({exc.strerror or type(exc).__name__})") from None
    if n > MAX_FILE_BYTES:
        raise ImportError_(f"{path}: {n / 1e6:.1f} MB is larger than the {MAX_FILE_BYTES / 1e6:g} MB the "
                           "size-data readers take (MAX_FILE_BYTES); export only the size table")


def _check_shape(path, n_rows=None, width=None, line=None):
    if n_rows is not None and n_rows > MAX_ROWS:
        raise ImportError_(f"{path}: more than {MAX_ROWS} rows (MAX_ROWS); export only the size table")
    if width is not None and width > MAX_COLUMNS:
        raise ImportError_(f"{path}, line {line}: more than {MAX_COLUMNS} columns (MAX_COLUMNS); "
                           "export only the size table (in Excel, delete stray cells far to the right)")


def _read_text(path):
    _check_size(path)
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as exc:
        raise ImportError_(f"{path}: cannot open ({exc.strerror or exc})") from None
    for enc in ("utf-8-sig", "utf-16", "cp1252"):
        try:
            text = raw.decode(enc)
            if enc == "utf-16" and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                continue
            return text
        except UnicodeDecodeError:
            continue
    raise ImportError_(f"{path}: not a text file")


def _cell_number(cell, delim=","):
    """(value or None, kind). kind: None (no separator), "point" (a decimal point), "dcomma" (a
    decimal comma) or "thousands" (a comma between groups of three digits).

    In a comma-delimited file a field can hold a comma only when quoted; there `1,180` is a
    thousands separator (spreadsheets quote formatted numbers) and `12,5` a decimal comma. In a
    semicolon- or tab-delimited file (or Excel text) every comma is a decimal comma."""
    if cell is None or isinstance(cell, bool):
        return None, None
    if isinstance(cell, (int, float)):
        v = float(cell)
        return (v if math.isfinite(v) else None), None
    s_ = str(cell).strip().replace("\u00a0", "")
    if _NUM.match(s_):
        v = float(s_)
        return (v if math.isfinite(v) else None), ("point" if "." in s_ else None)
    if delim == "," and _NUM_THOUSANDS.match(s_):
        return float(s_.replace(",", "")), "thousands"
    if _NUM_COMMA.match(s_):
        return float(s_.replace(",", ".")), "dcomma"
    return None, None


def _rows_from_text(text, path=""):
    """Split text into rows of cells: (rows, delimiter, notes)."""
    lines = [ln for ln in text.splitlines()]
    _check_shape(path, n_rows=len(lines))
    best = None
    for delim in (",", ";", "\t"):
        try:
            rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
        except csv.Error:
            raise ImportError_(f"{path}: a quoted field is not closed, or holds more than "
                               f"{csv.field_size_limit()} characters; expected one table row per line") from None
        for i, r in enumerate(rows, 1):
            if len(r) > MAX_COLUMNS:
                _check_shape(path, width=len(r), line=i)
        # score: number of rows whose field count is the most common count (> 1)
        counts = {}
        for r in rows:
            n = len([c for c in r if c.strip()])
            if n > 1:
                counts[n] = counts.get(n, 0) + 1
        score = max(counts.values()) if counts else 0
        if best is None or score > best[0]:
            best = (score, delim, rows)
    if best[0] == 0:   # one value per line (a list of diameters), or whitespace separated
        ws = [ln.split() for ln in lines]
        numeric_multi = sum(1 for r in ws if len(r) > 1 and all(_cell_number(c, "ws")[0] is not None for c in r))
        if numeric_multi > 0:
            # numbers separated by spaces; a header line keeps its words in one cell per column
            # only when it splits into as many fields as the data rows, else it stays one cell
            n = max(len(r) for r in ws if r and all(_cell_number(c, "ws")[0] is not None for c in r))
            for i, r in enumerate(ws, 1):
                _check_shape(path, width=len(r), line=i)
            return [r if (len(r) == n or not r) else [" ".join(r)] for r in ws], "whitespace", []
        return [[ln] for ln in lines], "none", []
    return best[2], best[1], []


def _workbook_sheet_parts(z):
    """[(sheet title, part name)] in workbook order, from xl/workbook.xml and its relationships;
    None when they cannot be read (then every part is held to the sheet caps)."""
    import html
    import posixpath
    try:
        names = set(z.namelist())
        if "xl/workbook.xml" not in names or "xl/_rels/workbook.xml.rels" not in names:
            return None
        wb = z.open("xl/workbook.xml").read(1 << 20)
        rels = z.open("xl/_rels/workbook.xml.rels").read(1 << 20)
    except (KeyError, zipfile.BadZipFile, OSError, EOFError, ValueError, zlib_error):
        return None
    target = {}
    for m in re.finditer(rb"<(?:\w+:)?Relationship\b([^>]*)>", rels):
        at = dict(re.findall(rb'(\w+)\s*=\s*"([^"]*)"', m.group(1)))
        if b"Id" in at and b"Target" in at:
            t = html.unescape(at[b"Target"].decode("utf-8", "replace"))
            t = t.lstrip("/") if t.startswith("/") else posixpath.normpath(posixpath.join("xl", t))
            target[at[b"Id"].decode("utf-8", "replace")] = t
    out = []
    for m in re.finditer(rb"<(?:\w+:)?sheet\b([^>]*)>", wb):
        at = dict(re.findall(rb'([\w:]+)\s*=\s*"([^"]*)"', m.group(1)))
        rid = next((v for k, v in at.items() if k.endswith(b":id")), None)
        if b"name" not in at or rid is None:
            return None
        out.append((html.unescape(at[b"name"].decode("utf-8", "replace")), target.get(rid.decode("utf-8", "replace"))))
    return out


def _check_unpacked(path):
    """Check a workbook from its zip, before openpyxl reads any of it: refuse one whose parts unpack
    to more than MAX_XLSX_UNPACKED_BYTES (a small file can hold a huge sheet), and hold every .xml
    part, wherever it is stored, to MAX_XLSX_SHEET_BYTES and MAX_CELLS (a small file can hold a row
    of millions of empty cells that openpyxl would build in memory first). Returns {sheet title:
    why} for the sheets over a cap; a part over a cap that is no sheet is refused here."""
    try:
        with zipfile.ZipFile(path) as z:
            n = sum(i.file_size for i in z.infolist())
    except (zipfile.BadZipFile, OSError, EOFError, ValueError) as exc:
        raise ImportError_(f"{path}: not a readable Excel workbook ({type(exc).__name__})") from None
    if n > MAX_XLSX_UNPACKED_BYTES:
        raise ImportError_(f"{path}: the workbook unpacks to {n / 1e6:.3g} MB, more than the "
                           f"{MAX_XLSX_UNPACKED_BYTES / 1e6:g} MB the readers take (MAX_XLSX_UNPACKED_BYTES); "
                           "export only the size table")
    cell_tag = re.compile(rb"<(?:[A-Za-z_][\w.-]*:)?c[\s/>]")
    big = {}
    try:
        with zipfile.ZipFile(path) as z:
            parts = _workbook_sheet_parts(z)
            title_of = {part: t for t, part in (parts or []) if part}
            for i in z.infolist():
                if not i.filename.lower().endswith((".xml", ".rels")):
                    continue
                why = None
                if i.file_size > MAX_XLSX_SHEET_BYTES:
                    why = (f"{path}: a sheet part unpacks to {i.file_size / 1e6:.3g} MB, more than the "
                           f"{MAX_XLSX_SHEET_BYTES / 1e6:g} MB the readers take (MAX_XLSX_SHEET_BYTES); "
                           "export only the size table")
                else:
                    cells, tail = 0, b""
                    with z.open(i) as fh:
                        while True:
                            chunk = fh.read(1 << 20)
                            if not chunk:
                                break
                            buf = tail + chunk
                            cut = max(0, len(buf) - 64)          # a tag split by the chunk is counted next time
                            cells += len(cell_tag.findall(buf, 0, cut)) if cut else 0
                            tail = buf[cut:]
                            if cells > MAX_CELLS:
                                break
                    cells += len(cell_tag.findall(tail))
                    if cells > MAX_CELLS:
                        why = (f"{path}: a sheet holds more than {MAX_CELLS:,} cells (MAX_CELLS); "
                               "export only the size table")
                if why is None:
                    continue
                if i.filename in title_of:
                    big[title_of[i.filename]] = why
                else:
                    raise ImportError_(why)
    except ImportError_:
        raise
    except (zipfile.BadZipFile, OSError, EOFError, ValueError, zlib_error) as exc:
        raise ImportError_(f"{path}: not a readable Excel workbook ({type(exc).__name__})") from None
    return big, [t for t, _ in (parts or [])]


def _has_numbers(rows):
    return any(_cell_number(c, ";")[0] is not None for r in rows for c in r
               if c is not None and not isinstance(c, bool))


def _excel_sheets(path, sheet=None):
    """[(title, rows, why)] for every sheet of a workbook; rows None for a sheet over a cap
    (MAX_XLSX_SHEET_BYTES, MAX_CELLS, MAX_ROWS, MAX_COLUMNS: why says which), which is skipped. The
    caps apply to the sheet being read: the sheet given is refused when over a cap, and so (with
    no sheet given) is the first sheet, before openpyxl opens the file."""
    try:
        import openpyxl
    except ImportError:
        raise ImportError_("reading Excel files needs openpyxl (python -m pip install openpyxl)") from None
    _check_size(path)
    big, order = _check_unpacked(path)
    first = sheet if sheet is not None else (order[0] if order else None)
    if first in big:
        raise ImportError_(big[first])
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:  # openpyxl raises many types for a bad file
        raise ImportError_(f"{path}: not a readable Excel workbook ({type(exc).__name__})") from None
    out = []
    try:
        for ws in wb.worksheets:
            if ws.title in big:
                out.append((ws.title, None, big[ws.title]))
                continue
            if hasattr(ws, "reset_dimensions"):
                ws.reset_dimensions()          # rows as stored, not padded to the stated sheet width
            rows, cells, why = [], 0, None
            for r in ws.iter_rows(values_only=True):
                rows.append(list(r))
                cells += len(r)
                try:
                    if cells > MAX_CELLS:
                        raise ImportError_(f"{path}: the sheet holds more than {MAX_CELLS:,} cells (MAX_CELLS); "
                                           "export only the size table")
                    if len(rows) > MAX_ROWS:
                        _check_shape(path, n_rows=len(rows))
                    if len(r) > MAX_COLUMNS:
                        _check_shape(path, width=len(r), line=len(rows))
                except ImportError_ as exc:
                    why = str(exc)
                    break
            out.append((ws.title, None if why else rows, why))
    except ImportError_:
        raise
    except Exception as exc:  # damaged sheet XML, a cell that is not what its type says, ...
        raise ImportError_(f"{path}: a sheet could not be read; the workbook is damaged "
                           f"({type(exc).__name__}); save it again from Excel or export it as .csv") from None
    finally:
        wb.close()
    return out


def _choose_sheet(path, sheets, sheet=None):
    """(title, rows, notes) of the sheet to read: the sheet given, else the first sheet that holds
    numbers (a sheet over a cap counts as holding them, and is refused); other sheets that hold
    numbers get a warning naming them."""
    names = [t for t, _, _ in sheets]
    if sheet is not None:
        if sheet not in names:
            raise ImportError_(f"{path}: no sheet {_show(sheet)!r} among the workbook's {len(names)} sheets")
        t, rows, why = next(x for x in sheets if x[0] == sheet)
        if rows is None:
            raise ImportError_(why)
        return t, rows, [f"read sheet {_show(sheet)!r}"]
    if not sheets:
        raise ImportError_(f"{path}: the workbook holds no sheets")
    numeric = [k for k, (_, rows, _) in enumerate(sheets) if rows is None or _has_numbers(rows)]
    k = numeric[0] if numeric else 0
    t, rows, why = sheets[k]
    if rows is None:
        raise ImportError_(why)
    if len(names) == 1:
        notes = []
    elif k == 0:
        notes = [f"read sheet {_show(t)!r} (the first of {len(names)}: {[_show(n) for n in names[:10]]}"
                 + (f" and {len(names) - 10} more" if len(names) > 10 else "") + ")"]
    else:
        notes = [f"read sheet {_show(t)!r}, the first of the workbook's {len(names)} sheets that holds numbers"]
    others = [names[j] for j in numeric if j != k]
    if others:
        shown = [_show(x) for x in others[:10]]
        notes.append(f"warning: other sheets hold numbers too ({shown}" + (f" and {len(others) - 10} more"
                     if len(others) > 10 else "") + f"); read sheet {_show(t)!r}: to read another, give sheet=")
    return t, rows, notes


def _rows_from_excel(path, sheet=None):
    sheets = _excel_sheets(path, sheet)
    _, rows, notes = _choose_sheet(path, sheets, sheet)
    return rows, notes


def read_rows(path, sheet=None):
    """Rows of cells from a CSV/TSV/text or Excel file, and notes on how it was split."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        rows, notes = _rows_from_excel(path, sheet)
        return rows, "excel", notes
    if ext == ".xls":
        raise ImportError_(f"{path}: old .xls workbooks are not read; save it as .xlsx or .csv")
    text = _read_text(path)
    rows, delim, notes = _rows_from_text(text, path)
    return rows, delim, notes


_THOUSANDS_ONLY = re.compile(r"^[+-]?\d{1,3}(,\d{3})+$")


def _monotonic(v):
    d = np.diff(np.asarray(v, float))
    return bool(np.all(d >= 0) or np.all(d <= 0))


def _header_text(rows, start):
    """The nearest non-blank row above `start`, normalised, or None."""
    k = start - 1
    while k >= 0 and _blank(rows[k]):
        k -= 1
    if k < 0:
        return None, None
    return k, tuple(("" if c is None else str(c).strip().lower()) for c in rows[k])


_SUMMARY = re.compile(r"^\s*(mean|median|mode|average|avg|sd|s\.d\.|std|stdev|std\.? ?dev|standard deviation|"
                      r"total|sum|min|max|minimum|maximum|span|count|statistics|percentiles?|%\s*tile|"
                      r"d\s?\d{1,2}|d\[\d,\d\]|cv|variance|result|results)\b", re.I)


def _header_like(row):
    """True when a row names columns: one of its text cells reads as a size, share or sieve header."""
    for c in row:
        if isinstance(c, str) and c.strip() and _cell_number(c, ";")[0] is None:
            if _classify(c) not in (None, "index") or _weight_role(c):
                return True
    return False


def _continues(parsed, i, j, n):
    """True when row n, after blank lines, continues the run of rows i..j-1: the same columns (its
    last number in the run's last column) and the first column's sizes going on in the same
    direction."""
    width = max(parsed[k][4] for k in range(i, j) if parsed[k][0])
    if parsed[n][4] != width:
        return False
    firsts = [parsed[k][1][0] for k in range(i, j) if parsed[k][0] and parsed[k][1] and parsed[k][1][0] is not None]
    nxt = parsed[n][1][0] if parsed[n][1] else None
    if nxt is None or not firsts:
        return False
    if len(firsts) < 2:
        return nxt != firsts[-1]
    step = firsts[-1] - firsts[-2]
    return step != 0 and (nxt - firsts[-1]) * step > 0


def _share_table(rows, a):
    """(has a size and a share header, the share header says volume, the first share column stands
    left of the first size column: a percentile table) for the block starting at a."""
    _, cells = _header_row(rows, a)
    if not cells:
        return False, False, False
    roles = [(j, _classify(c), c) for j, c in enumerate(cells) if c]
    size = [j for j, r, _ in roles if r in ("size", "lower", "upper")]
    shares = [(j, c) for j, r, c in roles if r in ("diff", "cum", "cum_over", "q_ambiguous")]
    found = bool(size) and bool(shares)
    return (found, any(_basis_from(c) == "volume" for _, c in shares),
            found and shares[0][0] < size[0])


def _numeric_block(rows, delim, path="", diameters=False):
    """The table's numbers. Returns (start, stop, values, notes, tail_from).

    A block is a run of consecutive rows with at least one numeric cell and no text cell (blank
    cells allowed; blank lines, and lines of text with fewer cells than the block has columns,
    inside a block are bridged when the rows after them have the block's columns and go on with
    its sizes in the same direction). Cells right of the table, after an empty column, are not read (a note says
    so). Several blocks: under the same header repeated, the file holds samples one below the
    other and the first is used; otherwise the longest block is used (the first of equal ones) and
    the others are skipped with a note (a percentile table, a summary, another sample). Refused: a
    text cell inside a column of numbers, that is a row between two blocks, with no blank line,
    header or summary label between them; and a first data row with text where a number belongs.
    Refuses a column that mixes decimal commas with decimal points.

    diameters: a list of diameters. Blank lines are bridged when the row after them has its last
    number in the same column as the row before (the sizes need not go on in one direction: the
    list is not sorted, and a count column may restart); a block left out is a warning.
    Several blocks with size and share headers (tables): blocks of fewer than 3 rows are not
    candidates; a percentile table (its share column left of its size column) ranks last; then
    the longest of the candidates by volume, else the longest of the rest."""
    parsed, side = [], []
    for li, r in enumerate(rows):
        r = list(r)
        # cells right of the table: text after an empty column, with numbers before it
        for c in range(2, len(r)):
            cell = r[c]
            if isinstance(cell, str) and cell.strip() and _cell_number(cell, delim)[0] is None \
                    and (r[c - 1] is None or (isinstance(r[c - 1], str) and not r[c - 1].strip())) \
                    and any(_cell_number(x, delim)[0] is not None for x in r[:c - 1]) \
                    and all(x is None or (isinstance(x, str) and not x.strip()) or _cell_number(x, delim)[0] is not None
                            for x in r[:c - 1]):
                side.append((li, c))
                r = r[:c - 1]
                break
        vals, kinds, raws, ok, any_num, last = [], [], [], True, False, -1
        for j, c in enumerate(r):
            if c is None or (isinstance(c, str) and not c.strip()):
                vals.append(None)
                kinds.append(None)
                raws.append(None)
                continue
            v, kd = _cell_number(c, delim)
            if v is None:
                ok = False
                break
            any_num, last = True, j
            vals.append(v)
            kinds.append(kd)
            raws.append(c if isinstance(c, str) else None)
        parsed.append((ok and any_num, vals, kinds, raws, last))
    def short(k, i, j):
        """Row k is a line of text with fewer cells than the run i..j-1 has columns (a page line,
        a footnote): not part of the column."""
        width = max(parsed[m][4] for m in range(i, j) if parsed[m][0])
        cells = [c for c in rows[k] if c is not None and str(c).strip()]
        return not parsed[k][0] and 0 < len(cells) < width + 1 and _cell_number(cells[0], delim)[0] is None

    def norm(r):
        return tuple(("" if c is None else str(c).strip().lower()) for c in r)

    runs, bridged, repeated = [], [], []
    i = 0
    while i < len(parsed):
        if parsed[i][0]:
            j = i + 1
            while j < len(parsed):
                if parsed[j][0]:
                    j += 1
                    continue
                # the table's header repeated inside it, with the sizes going on below (a page
                # break): skipped
                if j + 1 < len(parsed) and parsed[j + 1][0]:
                    _, head = _header_text(rows, i)
                    if head is not None and any(head) and norm(rows[j]) == head and _continues(parsed, i, j, j + 1):
                        repeated.append(j)
                        j += 1
                        continue
                n = j
                while n < len(parsed) and (_blank(rows[n]) or short(n, i, j)):
                    n += 1
                gap_blank = all(_blank(rows[k]) for k in range(j, n))
                if n > j and n < len(parsed) and parsed[n][0] and (
                        (diameters and gap_blank and parsed[n][4] == parsed[j - 1][4]) or _continues(parsed, i, j, n)):
                    bridged += [k for k in range(j, n) if not _blank(rows[k])]
                    j = n
                    continue
                break
            runs.append((i, j))
            i = j
        else:
            i += 1
    if not runs:
        return None
    # a row of text inside a column of numbers: refused, it would split the column
    for (a0, b0), (a1, b1) in zip(runs, runs[1:]):
        between = rows[b0:a1]
        # a row whose first cell is a number is a data row with text in it, not a header
        if between and not any(_blank(r) for r in between) \
                and not any(_header_like(r) and not (r and _cell_number(r[0], delim)[0] is not None) for r in between) \
                and not any(isinstance(c, str) and _SUMMARY.match(c) for r in between for c in r if c is not None) \
                and all(len([c for c in r if c is not None and str(c).strip()]) == parsed[b0 - 1][4] + 1 for r in between):
            raise ImportError_(f"{path}, line {b0 + 1}: text inside a column of numbers (numbers on lines {a0 + 1} "
                               f"to {b0} and again from line {a1 + 1}); make it a number or blank, and keep only "
                               "the size table")
    # which block
    notes = [f"line {li + 1}: cells from column {c + 1} on (right of the table, after an empty column) not read"
             for li, c in side if any(a <= li < b for a, b in runs)]
    notes += [f"line {k + 1}: a line of text with fewer cells than the table has columns, inside the table; "
              "skipped (the rows after it go on with the same columns and sizes)" for k in bridged]
    notes += [f"line {k + 1}: the table's header repeated inside it; skipped (the rows after it go on with the "
              "same columns and sizes)" for k in repeated]
    s, e = runs[0]
    tail_from = e
    if len(runs) > 1:
        _, head0 = _header_text(rows, s)
        same = [_header_text(rows, a)[1] == head0 and _header_text(rows, a)[0] >= e for a, _ in runs[1:]]
        if head0 is not None and any(x for x in head0) and all(same):
            starts = [_header_text(rows, a)[0] + 1 for a, _ in runs]
            notes.append(f"warning: the file holds {len(runs)} samples one below the other (their headers on lines "
                         + ", ".join(str(k) for k in starts) + f"); used the first, lines {s + 1} to {e}")
            tail_from = runs[-1][1]
        else:
            def n_rows(ab):
                return sum(1 for k in range(ab[0], ab[1]) if parsed[k][0])

            def longest(blocks):
                return max(blocks, key=lambda ab: (n_rows(ab), -ab[0]))
            tables = [(ab, *_share_table(rows, ab[0])) for ab in runs]
            headed = [ab for ab, t, _, _ in tables if t]
            # tables of fewer than 3 rows (a summary) are candidates only when no table is longer
            # (and when no block of numbers, headed or not, is longer)
            cand = [(ab, v, pct) for ab, t, v, pct in tables if t and n_rows(ab) >= 3] or \
                ([(ab, v, pct) for ab, t, v, pct in tables if t] if not any(n_rows(ab) >= 3 for ab in runs) else [])
            pool = [c for c in cand if not c[2]] or cand
            vol = [ab for ab, v, _ in pool if v]
            if pool:
                s, e = longest(vol or [ab for ab, _, _ in pool])
                why = ("the longest table by volume" if vol else "the longest with size and share headers") + \
                    (", a percentile table: no other" if pool[0][2] else "")
            else:
                s, e = longest(runs)
                why = "the longest" if len({b - a for a, b in runs}) > 1 else "the first"
                if headed and (s, e) not in headed:
                    a, b = headed[0]
                    raise ImportError_(f"{path}: a table headed with size and share columns has only "
                                       f"{n_rows((a, b))} row(s) (lines {a + 1} to {b}), and a longer block of numbers "
                                       f"(lines {s + 1} to {e}) has no header that names them; keep only the size "
                                       "table, with a header naming the size and share columns")
            big = longest(runs)
            if n_rows(big) > n_rows((s, e)) and big not in headed:
                raise ImportError_(f"{path}: the longest block of numbers, lines {big[0] + 1} to {big[1]}, is not the "
                                   f"table chosen (lines {s + 1} to {e}, {why}): its header is not recognised; keep "
                                   "only the size table, with a header naming the size and share columns")
            others = [(a, b) for a, b in runs if (a, b) != (s, e)]
            for a, b in others:
                if (a, b) in headed:
                    notes.append(f"warning: another table in this file was not used (lines {a + 1} to {b}); if it "
                                 "is the one wanted, keep only that table")
                elif diameters:
                    notes.append(f"warning: the numbers on lines {a + 1} to {b} were not read (another block of "
                                 "numbers); if they are diameters too, remove the line between the blocks")
            notes.append(f"the file holds {len(runs)} blocks of numbers: used lines {s + 1} to {e} ({why}); skipped "
                         + ", ".join((f"line {a + 1}" if b - a == 1 else f"lines {a + 1} to {b}") for a, b in others)
                         + " (a percentile table, a summary or another sample); if the wrong block was used, "
                         "keep only the size table")
            tail_from = max(e, max(b for a, b in others))
    k_above, _ = _header_text(rows, s)
    if k_above is not None and k_above > 0 and not _header_like(rows[k_above]) and \
            any(_cell_number(c, delim)[0] is not None for c in rows[k_above] if not isinstance(c, bool)):
        raise ImportError_(f"{path}, line {k_above + 1}: a row of numbers with text where a number belongs "
                           f"(the numbers below start on line {s + 1}); make every cell a number or blank")
    vals = [parsed[k][1] for k in range(s, e) if parsed[k][0]]
    per_col = {}
    for k in range(s, e):
        if parsed[k][0]:
            for c, kd in enumerate(parsed[k][2]):
                if kd:
                    per_col.setdefault(c, set()).add(kd)
    for c, kinds in sorted(per_col.items()):
        if "dcomma" in kinds and "point" in kinds:
            raise ImportError_(f"{path}: column {c + 1} mixes decimal commas and decimal points; "
                               "make the file use one of them")
    # decimal commas that may be thousands separators (tab- or semicolon-delimited files)
    thousands_cols = set()
    for c, kinds in sorted(per_col.items()):
        if "dcomma" not in kinds:
            continue
        okrows = [k for k in range(s, e) if parsed[k][0]]
        cells = [(m, parsed[k][3][c], vals[m][c]) for m, k in enumerate(okrows)
                 if c < len(vals[m]) and vals[m][c] is not None]
        comma = [x for _, x, _ in cells if isinstance(x, str) and "," in x]
        if not comma or not all(_THOUSANDS_ONLY.match(x.strip()) for x in comma):
            continue
        idx = [m for m, _, _ in cells]
        dec = [v for _, _, v in cells]
        thou = [float(x.strip().replace(",", "")) if isinstance(x, str) and "," in x else v for _, x, v in cells]
        if len(dec) > 1 and not _monotonic(dec) and _monotonic(thou):
            for k, t in zip(idx, thou):
                vals[k][c] = t
            thousands_cols.add(c)
            notes.append(f"column {c + 1}: values such as {_show(comma[0])} read as thousands "
                         f"({_show(comma[0].strip().replace(',', ''))}): read as decimal commas the column would not "
                         "rise or fall steadily")
        else:
            notes.append(f"column {c + 1}: values such as {_show(comma[0])} read as decimal commas "
                         f"({_show(comma[0].strip().replace(',', '.'))}); if they are thousands, remove the commas")
    if any("dcomma" in k for c, k in per_col.items() if c not in thousands_cols) and \
            not any(n.startswith("column ") and "decimal commas" in n for n in notes):
        notes.append("read decimal commas")
    if any("thousands" in k for k in per_col.values()):
        notes.append("read commas between groups of three digits as thousands separators (1,180 = 1180)")
    return s, e, vals, notes, tail_from


def _blank(row):
    return all(c is None or (isinstance(c, str) and not c.strip()) for c in row)


def _unit_factor(header):
    """Microns per unit named in a header, or None when it names none."""
    h = header.lower().replace("μ", "µ")
    if re.search(r"(\bmm\b|_mm\b|millimet(er|re))", h):
        return 1000.0
    if re.search(r"(\bnm\b|_nm\b|nanomet(er|re))", h):
        return 1e-3
    if re.search(r"(µm|\bum\b|_um\b|micron|micromet(er|re))", h):
        return 1.0
    return None


_BAD_UNIT = re.compile(r"[(\[]\s*(cm|m|dm|in|inch|inches|ft|feet|mil|mils|pm|\u00e5|angstroms?)\s*\.?\s*[)\]]"
                       r"|\b(cm|inch|inches|centimet(er|re)s?|angstroms?)\b|_(cm|in|m)\b")


def _size_unit(header, path, what="size column"):
    """Microns per unit of a size column's header, or None when it names no unit. A length unit
    the reader does not convert (cm, m, inch, ...) is refused rather than read as microns."""
    h = (header or "").lower().replace("\u03bc", "\u00b5")
    m = _BAD_UNIT.search(h)
    if m and _unit_factor(h) is None:
        raise ImportError_(f"{path}: the {what} gives its sizes in a unit the reader does not convert "
                           "(only um, micron, mm and nm are read); convert the sizes to um or mm")
    return _unit_factor(h)


def _has(h, *words):
    return any(w in h for w in words)


# ---------------------------------------------------------------------------------------------
# Generic tables
_CUM_UNDER = re.compile(r"cum|<|\b(passing|pass|undersize|under|below|less than|smaller|finer)\b")
_CUM_OVER = re.compile(r">|\b(oversize|coarser|greater|above)\b"
                       r"|\bover\b(?!\s+(the\s+)?(whole\s+|full\s+|size\s+|measured\s+)?range)")
_EDGE_WORD = re.compile(r"\b(over|above|greater|coarser|from|below|under|less than|smaller|finer|to)\b")
_SHARE_WORD = re.compile(r"%|percent|\b(vol|volume|number|count|cum|cumulative|passing|retained|frequency|"
                         r"fraction|share|weight|mass|wt|q[03])\b")


def _classify(header):
    raw = header.replace("\u03bc", "\u00b5").strip()
    h = raw.lower()
    if not h:
        return None
    if re.match(r"^(channel|class|bin|row|sample|line)?\s*(no\.?|nr\.?|number|#|index|id)$", h):
        return "index"
    if _has(h, "log"):
        if _has(h, "q", "dlog", "/log", "per log"):
            return "dlog"
    if _has(h, "mesh", "sieve", "aperture", "opening", "retained on"):
        return "sieve"
    if _EDGE_WORD.search(h) and _unit_factor(h) is not None and not _SHARE_WORD.search(h):
        # a size column with an edge word: 'Size below (um)' is each channel's upper edge
        return "lower" if re.search(r"\b(over|above|greater|coarser|from)\b", h) else "upper"
    if _CUM_UNDER.search(h) or _CUM_OVER.search(h):
        return "cum_over" if _CUM_OVER.search(h) else "cum"
    if re.search(r"(^|[^A-Za-z])Q[03]($|[^A-Za-z0-9])", raw):
        return "cum"                    # Q3, Q0: the cumulative distribution (ISO 9276-1)
    if re.search(r"(^|[^A-Za-z])q[03]($|[^A-Za-z0-9])", raw):
        return "q_ambiguous"            # q3 is the density; some exports write the cumulative so
    sized = _has(h, "size", "diam", "channel", "bin", "µm", "um", "micron", "x") or _unit_factor(h) is not None
    if _has(h, "lower", "from", "min"):
        if sized:
            return "lower"
    if _has(h, "upper", " to", "to ", "max"):
        if sized:
            return "upper"
    if _has(h, "diff", "%", "frequency", "fraction", "share", "q3", "q0", "volume", "number",
            "count", "amount", "in class", "weight", "mass", "wt"):
        if not _has(h, "diam", "size"):
            return "diff"
    if _has(h, "size", "diam", "particle", "channel", "bin", "µm", "um", "micron", "ecd", "feret") or h in ("x", "d") \
            or _LENGTH_UNIT.sub("", h).strip() in ("x", "d"):
        return "size"
    return None


def _basis_from(header):
    h = header.lower()
    if _has(h, "number", "count", "num", "q0"):
        return "number"
    if _has(h, "vol", "mass", "weight", "wt", "q3"):
        return "volume"
    return None


_PER_LENGTH = re.compile(r"(\b1|%)\s*/\s*(µm|um|μm|mm|nm|microns?)\b|\bper\s+(µm|um|μm|micron|mm)\b")
_TITLE_SIZE = re.compile(r"\d\s*(µm|um|μm|mm|nm|microns?)\b", re.I)
_LENGTH_UNIT = re.compile(r"[(\[]\s*(µm|um|μm|mm|nm|microns?)\s*\.?\s*[)\]]|\b(µm|μm|um|mm|nm|microns?)\b", re.I)
_UNIT_ONLY = re.compile(r"^[(\[]?\s*(µm|um|μm|mm|nm|microns?|%|vol\.?\s*%|num\.?\s*%)\s*\.?\s*[)\]]?$", re.I)


def _header_row(rows, start, notes=None):
    """The nearest non-blank row above the numeric block, if it holds text cells. A row of units
    only ('um', '%') under a row of names is a two-row header: the two are joined cell by cell."""
    k = start - 1
    while k >= 0 and _blank(rows[k]):
        k -= 1
    if k < 0:
        return None, None
    cells = ["" if c is None else str(c).strip() for c in rows[k]]
    if not any(c and _cell_number(c, ";")[0] is None for c in cells):
        return None, None
    if k > 0 and all(_UNIT_ONLY.match(c) for c in cells if c) and not _blank(rows[k - 1]):
        above = ["" if c is None else str(c).strip() for c in rows[k - 1]]
        n_above = sum(1 for c in above if c)
        # a title above the units row is not a row of column names: join only a row of at least
        # two cells with a name above every unit (a column without a unit may have none below
        # it), and none holding a measured size ('under 63 um', '5 mm lens': a title)
        named = all(j < len(above) and above[j] for j, c in enumerate(cells) if c)
        if n_above >= 2 and named and \
                not any(_cell_number(c, ";")[0] is not None for c in above if c) and \
                not any(_TITLE_SIZE.search(c) for c in above if c):
            n = max(len(above), len(cells))
            above, low = above + [""] * (n - len(above)), cells + [""] * (n - len(cells))
            # the unit comes from the units row: a unit in the name above is dropped
            cells = [(f"{_LENGTH_UNIT.sub('', a).strip()} {b}" if b and _unit_factor(b) is not None else
                      f"{a} {b}").strip() for a, b in zip(above, low)]
            if notes is not None:
                notes.append(f"two header rows (lines {k} and {k + 1}) joined: the column names above, their "
                             "units below")
    return k, cells


_INDEX_HEAD = re.compile(r"^(channel|ch\.?|no\.?|nr\.?|#|index|bin|class)(\s*(no\.?|nr\.?|number|#))?$")


def _consecutive_whole(v):
    v = v[np.isfinite(v)]
    return len(v) >= 2 and bool(np.all(v == np.round(v))) and bool(np.all(np.abs(np.diff(v)) == 1))


def read_table(path, *, sheet=None, basis=None, columns=None, sizes=None, edge_side=None,
               format_name="table", meta=None, extra_notes=None) -> SizeData:
    """Size channels with a share per channel from a CSV/TSV/Excel table (see module docstring).

    columns: optional dict naming the columns by header text or 0-based index, keys "size",
    "lower", "upper", "cum", "cum_over", "diff". basis: "volume" or "number" when the headers do
    not say. sizes: "edges" or "centres" for a single size column with a differential column;
    edge_side: "upper" or "lower" (which edge labels a row) when sizes="edges"."""
    rows, delim, notes = read_rows(path, sheet)
    notes = list(extra_notes or []) + notes
    blk = _numeric_block(rows, delim, path)
    if blk is None:
        raise ImportError_(f"{path}: no block of numeric rows found; expected a table of sizes "
                           "and percentages")
    start, stop, vals, num_notes, tail_from = blk
    if stop - start < 2:
        raise ImportError_(f"{path}: only one numeric row; expected a table of size channels")
    if start > 0:
        notes.append(f"skipped {start} line(s) above the numbers (header and notes)")
    tail = sum(1 for r in rows[tail_from:] if not _blank(r))
    if tail:
        notes.append(f"ignored {tail} non-blank line(s) below the numbers (summary block)")
    notes += num_notes
    ncol = max(len(v) for v in vals)
    data = np.full((len(vals), ncol), np.nan)
    for i, v in enumerate(vals):
        data[i, :len(v)] = [np.nan if x is None else x for x in v]
    hrow, header = _header_row(rows, start, notes)
    if hrow is not None:
        nhead = max((i + 1 for i, h in enumerate(header) if h), default=0)
        for i, v in enumerate(vals):
            extra = [j for j, x in enumerate(v) if x is not None and j >= nhead]
            if extra:
                raise ImportError_(f"{path}: a data row below the header (line {hrow + 1}) has a value in column "
                                   f"{extra[0] + 1}, but the header names only {nhead} columns")
    header = (header or []) + [""] * (ncol - len(header or []))
    roles = {}
    if columns:
        for role, which in columns.items():
            if role not in ("size", "lower", "upper", "cum", "cum_over", "diff"):
                raise ImportError_(f"unknown column role {role!r}; use size, lower, upper, cum, cum_over or diff")
            if isinstance(which, int):
                idx = which
            else:
                matches = [i for i, h in enumerate(header) if h.strip().lower() == str(which).strip().lower()]
                if not matches:
                    raise ImportError_(f"{path}: no column headed {_show(which)!r} in the header"
                                       + (f" on line {hrow + 1}" if hrow is not None else ""))
                idx = matches[0]
            if not 0 <= idx < ncol:
                raise ImportError_(f"{path}: column {_show(which)!r} is outside the table ({ncol} columns)")
            roles[role] = idx
        notes.append("columns as given: " + ", ".join(f"{k} = {_show(header[v]) or v}" for k, v in roles.items()))
    else:
        extra_amount, density = [], []
        # a channel or row number column (consecutive whole numbers) is never the size when another
        # column is headed as one
        idx_cols = {i for i, h in enumerate(header[:ncol])
                    if _INDEX_HEAD.match(h.strip().lower()) and _consecutive_whole(data[:, i])}
        if not any(_classify(h) in ("size", "lower", "upper") for i, h in enumerate(header[:ncol]) if i not in idx_cols):
            idx_cols = set()
        for i, h in enumerate(header[:ncol]):
            r = "index" if i in idx_cols else _classify(h)
            if r in ("diff", "cum", "cum_over", "q_ambiguous") and _PER_LENGTH.search(h.lower()):
                density.append(i)
                notes.append(f"column {_show(h)!r} is a density per unit of size, not a share per channel; not used")
                continue
            if r in ("size", "lower", "upper") and r in roles and h.strip().lower() == header[roles[r]].strip().lower():
                raise ImportError_(f"{path}: column {i + 1} repeats the size column {_show(h)!r}: groups of columns "
                                   "side by side (several samples, or one table in parts) are not read; export one "
                                   "size column with its share column")
            if r == "dlog":
                raise ImportError_(f"{path}: column {i + 1} is a differential per log size (q/log x); "
                                   "export the differential percent per channel instead")
            if r == "sieve":
                raise ImportError_(f"{path}: column {i + 1} looks like a sieve analysis; read it with format='sieve'")
            if r == "index":
                notes.append(f"column {_show(h)!r} is a row or channel number; not used")
                continue
            if r == "q_ambiguous":
                v = data[:, i]
                ok = np.isfinite(v) & np.isfinite(data[:, 0])
                sc = roles.get("size", 0)
                ok = np.isfinite(v) & np.isfinite(data[:, sc])
                vv = v[ok][np.argsort(data[ok, sc])]
                rising = len(vv) > 1 and np.all(np.diff(vv) >= -1e-9) and abs(vv[-1] - 100) <= 1
                falling = len(vv) > 1 and np.all(np.diff(vv) <= 1e-9) and abs(vv[0] - 100) <= 1
                r = "cum" if (rising or falling) else "diff"
                notes.append(f"column {_show(h)!r} read as " + ("cumulative (it runs steadily to 100 %)" if r == "cum"
                                                         else "differential (it does not run steadily to 100 %)"))
            if r and r not in roles:
                roles[r] = i
            elif r in ("diff", "cum", "cum_over"):
                extra_amount.append((i, r))
        if density and not any(k in roles for k in ("diff", "cum", "cum_over")):
            raise ImportError_(f"{path}: column {density[0] + 1} is a density per unit of size "
                               f"({_show(header[density[0]])!r}), not a share per channel; export the percent in each "
                               "channel")
        for i, r in extra_amount:
            used = roles[r]
            if basis is None and _basis_from(header[i]) == "volume" and _basis_from(header[used]) != "volume":
                # a volume column is used over a number or count column (laser and sieve data are by volume)
                roles[r], i, used = i, used, i
            notes.append(f"column {_show(header[i])!r} is another share column (another sample?); not used: "
                         f"used {_show(header[used])!r} (choose with columns=)")
        if hrow is None:
            # no header: guess from the numbers
            if ncol < 2:
                raise ImportError_(f"{path}: one column of numbers; for measured diameters use "
                                   "format='diameters'")
            roles = {"size": 0}
            second = data[:, 1]
            order = np.argsort(data[:, 0])
            s2 = second[order]
            if np.all(np.diff(s2[np.isfinite(s2)]) >= -1e-9) and abs(np.nanmax(s2) - 100) < 1:
                roles["cum"] = 1
                notes.append("no header: guessed column 1 = size (um), column 2 = cumulative % undersize "
                             "(it rises with size to 100)")
            else:
                roles["diff"] = 1
                notes.append("no header: guessed column 1 = size (um), column 2 = differential % per channel")
        else:
            # a volume and a number column: use the volume one (laser and sieve data are by volume)
            cum_k = "cum" if "cum" in roles else "cum_over" if "cum_over" in roles else None
            if cum_k and "diff" in roles and basis is None:
                b_c, b_d = _basis_from(header[roles[cum_k]]), _basis_from(header[roles["diff"]])
                if b_c and b_d and b_c != b_d:
                    drop = cum_k if b_d == "volume" else "diff"
                    keep = "diff" if drop == cum_k else cum_k
                    notes.append(f"column {_show(header[roles[drop]])!r} is by {b_c if drop == cum_k else b_d}, "
                                 f"{_show(header[roles[keep]])!r} by volume: used the volume column; "
                                 f"{_show(header[roles[drop]])!r} not used")
                    del roles[drop]
            notes.append("columns found from the header: "
                         + ", ".join(f"{k} = {_show(header[v])!r}" for k, v in sorted(roles.items(), key=lambda kv: kv[1])))
    size_col = roles.get("size", roles.get("lower", roles.get("upper")))
    if size_col is None:
        raise ImportError_(f"{path}: no size column found in the header"
                           + (f" on line {hrow + 1}" if hrow is not None else "")
                           + "; name it with columns={'size': ...}")
    has_amount = any(k in roles for k in ("cum", "cum_over", "diff"))
    if not has_amount:
        raise ImportError_(f"{path}: no percentage column (differential or cumulative) found in the header"
                           + (f" on line {hrow + 1}" if hrow is not None else "")
                           + "; name it with columns={'diff': ...} or {'cum': ...}")
    # a first row of size 0 with share 0 (some exports start so): dropped
    share_cols = [roles[k] for k in ("cum", "cum_over", "diff") if k in roles]
    zero = (data[:, size_col] == 0) & np.all(data[:, share_cols] == 0, axis=1)
    if zero.any():
        notes.append(f"{int(zero.sum())} row(s) of size 0 with share 0 dropped")
        data = data[~zero]
    # units, column by column
    units = {k: _size_unit(header[roles[k]], path, f"{k} column") for k in ("size", "lower", "upper") if k in roles}
    known = {u for u in units.values() if u is not None}
    if not known:
        units = {k: 1.0 for k in units}
        notes.append("the size column names no unit; taken as microns")
    else:
        for k, u in list(units.items()):
            if u is None:
                if len(known) > 1:
                    raise ImportError_(f"{path}: the {k} column names no unit and the other size columns name "
                                       "different ones; name the unit in every size column")
                units[k] = next(iter(known))
                notes.append(f"the {k} column names no unit; taken as the other size column's")
        for k, u in units.items():
            if u != 1.0:
                notes.append(f"{k} column {_show(header[roles[k]])!r} converted to microns (x {u:g})")
    # basis: from the share column used (the cumulative when there is one)
    if basis is None:
        used = [k for k in ("cum", "cum_over", "diff") if k in roles]
        for k in used:
            basis = _basis_from(header[roles[k]])
            if basis:
                notes.append(f"basis {basis}, from the header {_show(header[roles[k]])!r}"
                             + ("" if k == used[0] else f" (the column used, {_show(header[roles[used[0]]])!r}, names none)"))
                break
    elif basis not in ("volume", "number"):
        raise ImportError_(f"basis must be 'volume' or 'number', not {basis!r}")
    else:
        notes.append(f"basis {basis}, as given")
    if basis is None:
        raise ImportError_(f"{path}: the headers do not say whether the percentages are by volume or by "
                           "number; give basis='volume' (laser diffraction default) or basis='number'")

    def col(k):
        return data[:, roles[k]] * (units[k] if k in ("size", "lower", "upper") else 1.0)

    meta = dict(meta or {})
    # explicit edges
    if "lower" in roles and "upper" in roles:
        lo, hi = col("lower"), col("upper")
        if "diff" in roles:
            q = col("diff")
        else:
            raise ImportError_(f"{path}: lower and upper edges need a differential column")
        ok = np.isfinite(lo) & np.isfinite(hi) & np.isfinite(q)
        _sum_note(q[ok], notes, header[roles["diff"]], path, lo[ok], bool(columns and "diff" in columns))
        return from_edges(lo[ok], hi[ok], q[ok], basis, source=path, format=format_name,
                          notes=notes + ["channel edges from the lower and upper size columns"], meta=meta)
    sz = col("size") if "size" in roles else col("lower" if "lower" in roles else "upper")
    lower_only = "size" not in roles and "lower" in roles
    upper_only = "size" not in roles and "upper" in roles and "lower" not in roles
    if "cum" in roles or "cum_over" in roles:
        k = "cum" if "cum" in roles else "cum_over"
        Q = col(k)
        ok = np.isfinite(sz) & np.isfinite(Q)
        sz_, Q_ = sz[ok], Q[ok]
        order = np.argsort(sz_)
        rising = Q_[order][-1] >= Q_[order][0]
        over = (k == "cum_over") or not rising
        if k == "cum" and not rising:
            notes.append("the cumulative column falls with size; read as oversize")
        lo, hi, q = channels_from_cumulative(sz_, Q_, source=path, oversize=over, notes=notes)
        if "diff" in roles:
            d = col("diff")[ok]
            _check_diff_alignment(sz_, Q_ if not over else 100 - Q_, d, notes)
        notes.append("sizes are channel edges (a cumulative is given at each size); shares from its differences")
        keep = q > 0
        if not keep.any():
            raise ImportError_(f"{path}: the cumulative curve never rises; no material in any channel")
        return _mark_below(from_edges(lo, hi, q, basis, source=path, format=format_name, notes=notes, meta=meta), sz_)
    # differential only
    q = col("diff")
    ok = np.isfinite(sz) & np.isfinite(q)
    sz, q = sz[ok], q[ok]
    if np.any(q < 0):
        raise ImportError_(f"{path}: a negative percentage ({q.min():g}) in the differential column")
    _sum_note(q, notes, header[roles["diff"]], path, sz, bool(columns and "diff" in columns))
    if lower_only or upper_only or sizes == "edges":
        side = "lower" if lower_only else "upper" if upper_only else edge_side
        if side not in ("lower", "upper"):
            raise ImportError_("sizes='edges' needs edge_side='lower' or 'upper' (which edge labels each row)")
        order = np.argsort(sz)
        e, qq = sz[order], q[order]
        if len(e) < 2:
            raise ImportError_(f"{path}: need at least two channels to place edges")
        r_lo, r_hi = e[1] / e[0], e[-1] / e[-2]
        if side == "lower":
            lo, hi = e, np.append(e[1:], e[-1] * r_hi)
            notes.append(f"sizes are channel LOWER edges; the last channel's upper edge {hi[-1]:.4g} um "
                         "is one log step above its lower edge (assumed)")
        else:
            lo, hi = np.insert(e[:-1], 0, e[0] / r_lo), e
            notes.append(f"sizes are channel UPPER edges; the first channel's lower edge {lo[0]:.4g} um "
                         "is one log step below its upper edge (assumed)")
        return from_edges(lo, hi, qq, basis, source=path, format=format_name, notes=notes, meta=meta)
    if sizes not in (None, "centres", "centers"):
        raise ImportError_(f"sizes must be 'edges' or 'centres', not {sizes!r}")
    notes.append("one size column and a differential column: sizes taken as channel CENTRES "
                 "(if they are edges, pass sizes='edges' and edge_side)" if sizes is None
                 else "sizes are channel centres, as given")
    return SizeData("distribution", basis, path, format_name, sizes_um=sz, share=q,
                    channel_sizes="centres", notes=notes, meta=meta)


DIFF_SUM_TOL = 5.0   # percent: a rising or falling % differential column summing above 105 % is refused


def _sum_note(q, notes, header="", path="", sizes=None, named=False):
    """Say how a differential column was scaled: fractions of 1, or percent not summing to 100.
    A column headed as percent that sums to more than 100 + DIFF_SUM_TOL and rises or falls
    steadily with size is refused: it is probably a cumulative column. A bell-shaped one is scaled
    with a warning, and so is any column named as a differential with columns=."""
    t = float(np.sum(q))
    steady = sizes is None or _monotonic(np.asarray(q, float)[np.argsort(np.asarray(sizes, float))])
    if named and t > 100 + DIFF_SUM_TOL:
        notes.append("the column was named a differential (columns=), so it is read as one although it sums "
                     f"to {t:.4g} %")
    elif re.search(r"%|percent", header.lower()) and t > 100 + DIFF_SUM_TOL and steady:
        raise ImportError_(f"{path}: the share column, read as a differential (the share in each "
                           f"channel), sums to {t:.4g} %, more than 100 + {DIFF_SUM_TOL:g}: it may be a "
                           "cumulative column; name it with columns={'cum': ...} (undersize) or "
                           "{'cum_over': ...} (oversize)")
    if abs(t - 1.0) <= 0.01:
        notes.append(f"the differential column sums to {t:.4g}: read as fractions of 1")
    elif abs(t - 100.0) > 1.0:
        notes.append(f"warning: the differential column sums to {t:.4g} %, not 100; the shares were scaled to "
                     "100 %, so any material outside the listed channels is left out")


def _check_diff_alignment(sizes, Q_under, diff, notes):
    """Report which edge labels the differential column, by comparing it with the cumulative."""
    order = np.argsort(sizes)
    Q, d = Q_under[order], diff[order]
    if len(Q) < 3 or not np.all(np.isfinite(d)):
        return
    dQ = np.diff(Q)
    scale = max(float(np.max(np.abs(dQ))), 1e-12)
    upper = float(np.max(np.abs(d[1:] - dQ))) / scale      # row labelled by the channel's upper edge
    lower = float(np.max(np.abs(d[:-1] - dQ))) / scale     # row labelled by its lower edge
    if upper < 1e-3:
        notes.append("the differential column matches the cumulative, each row labelled by its channel's upper edge")
    elif lower < 1e-3:
        notes.append("the differential column matches the cumulative, each row labelled by its channel's lower edge")
    else:
        notes.append(f"warning: the differential column does not match the cumulative's differences "
                     f"(worst {min(upper, lower) * 100:.2g} % of the largest step); the cumulative was used")


# ---------------------------------------------------------------------------------------------
# Shimadzu WingSALD II
def _ocf_basis(path, basis):
    """Basis for a WingSALD set from the .ocf beside it (std:3 = volume), or the one given."""
    if basis is not None:
        if basis not in ("volume", "number"):
            raise ImportError_(f"basis must be 'volume' or 'number', not {basis!r}")
        return basis, [f"basis {basis}, as given"], {}
    ocf = os.path.splitext(path)[0] + ".ocf"
    if not os.path.isfile(ocf):
        raise ImportError_(f"{path}: no {os.path.basename(ocf)} beside it, so the basis (volume or number) "
                           "is unknown; give basis='volume' or basis='number'")
    std = None
    for line in _read_text(ocf).splitlines():
        if line.strip().startswith("std:"):
            std = line.split(":", 1)[1].strip()
            break
    if std == "3":
        return "volume", [f"basis volume (std:3 in {os.path.basename(ocf)}, WingSALD's volume dimension)"], {"WingSALD std": std}
    if std is None or not re.fullmatch(r"\d{1,3}", std):
        raise ImportError_(f"{path}: {os.path.basename(ocf)} has " + ("no std: line" if std is None else
                           "a std: value that is not a number") + " (3 = volume); give basis='volume' or "
                           "basis='number'")
    raise ImportError_(f"{path}: {os.path.basename(ocf)} has std:{std} (not 3 = volume). It has not been "
                       "checked whether WingSALD then stores this file on a number basis or still on "
                       "volume; check in WingSALD and give basis='volume' or basis='number'")


def read_sald_dat(path, *, basis=None) -> SizeData:
    text = _read_text(path)
    lines = text.splitlines()
    head, k = {}, None
    for i, line in enumerate(lines):
        if line.startswith("PSD1"):
            k = i
            break
        if ":" in line:
            key, val = line.split(":", 1)
            head[key.strip()] = val.strip()
    if k is None or "WingSALD" not in head.get("PROG", ""):
        raise ImportError_(f"{path}: not a WingSALD .dat (expected a PROG :WingSALD line and a PSD1 line)")
    parts = lines[k].split(":")
    try:
        n_rows = int(parts[2])
    except (IndexError, ValueError):
        raise ImportError_(f"{path}, line {k + 1}: the PSD1 line does not give the row count "
                           "(expected PSD1 ::<rows>:3:U:...)") from None
    if n_rows < 2:
        raise ImportError_(f"{path}, line {k + 1}: the PSD1 line promises {n_rows} rows; a distribution needs "
                           "at least 2")
    _check_shape(path, n_rows=n_rows)
    if len(parts) > 4 and parts[4].strip() != "U":
        raise ImportError_(f"{path}, line {k + 1}: the PSD1 line is not a cumulative undersize ('U'); "
                           "only that is read")
    rows = []
    for j, line in enumerate(lines[k + 1:k + 1 + n_rows], k + 2):
        f = line.split(":")
        try:
            if len(f) < 3:
                raise ValueError
            rows.append([float(x) for x in f[:3]])
        except ValueError:
            raise ImportError_(f"{path}, line {j}: expected 'diameter : cumulative : differential' "
                               "(three numbers)") from None
    if len(rows) != n_rows:
        raise ImportError_(f"{path}: PSD1 promises {n_rows} rows, the file has {len(rows)}")
    a = np.array(rows)
    if np.all(a[:, 1] == 0) and np.all(a[:, 2] == 0):
        raise ImportError_(f"{path}: the stored distribution is all zero (WingSALD 'Mean' sets keep none); "
                           "use the single measurements or a WingSALD .csv export")
    b, bnotes, bmeta = _ocf_basis(path, basis)
    pos = a[:, 0] > 0
    d, Q, diff = a[pos, 0], a[pos, 1], a[pos, 2]
    notes = [f"{n_rows} rows after PSD1; diameters are channel edges, cumulative % undersize at each"] + bnotes
    lo, hi, q = channels_from_cumulative(d, Q, source=path, notes=notes, instrument_range=True)
    _check_diff_alignment(d, Q, diff, notes)
    meta = {"measured": _show(head.get("DATE", "")), "sample id": _show(head.get("S ID", "")),
            "refractive index": _show(head.get("OP1", "")), "software": _show(head.get("PROG", "")), **bmeta}
    return _mark_below(from_edges(lo, hi, q, b, source=path, format="sald_dat", notes=notes, meta=meta), d)


def read_sald_csv(path, *, basis=None) -> SizeData:
    text = _read_text(path)
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error:
        raise ImportError_(f"{path}: a quoted field is not closed; expected a WingSALD .csv export") from None
    _check_shape(path, n_rows=len(rows))
    k = next((i for i, r in enumerate(rows) if [c.strip() for c in r[:3]] == ["Diam", "Cum%", "Diff%"]), None)
    if k is None:
        raise ImportError_(f"{path}: not a WingSALD export (no \"Diam\",\"Cum%\",\"Diff%\" table)")
    meta = {}
    for r in rows[:k]:
        if len(r) >= 2 and r[0].strip() in ("File Name", "Sample ID", "Meas Date", "Ref Index", "Median D", "Meas Unit"):
            meta[r[0].strip()] = _show(r[1])
    data = []
    for j, r in enumerate(rows[k + 1:], k + 2):
        if not r or not any(c.strip() for c in r):
            break
        if len(r) < 3:
            break
        try:
            data.append([float(c) for c in r[:3]])
        except ValueError:
            break
    if len(data) < 2:
        raise ImportError_(f"{path}: the Diam/Cum%/Diff% table has fewer than two rows")
    a = np.array(data)
    b, bnotes, bmeta = _ocf_basis(path, basis)
    pos = a[:, 0] > 0
    notes = [f"{len(a)} rows in the Diam/Cum%/Diff% table; diameters are channel edges"] + bnotes
    lo, hi, q = channels_from_cumulative(a[pos, 0], a[pos, 1], source=path, notes=notes, instrument_range=True)
    _check_diff_alignment(a[pos, 0], a[pos, 1], a[pos, 2], notes)
    meta.update(bmeta)
    return _mark_below(from_edges(lo, hi, q, b, source=path, format="sald_csv", notes=notes, meta=meta), a[pos, 0])


def _cell_text(c):
    return c.strip() if isinstance(c, str) else ""


def _sald_xlsx_table(rows):
    """(header line, groups, data) of a WingSALD II report sheet's Diam/Cum%/Diff% table, or None.
    The table may stand in several side-by-side groups of columns, each 'Diam', 'Cum%', 'Diff%'
    with empty columns between; the numbers stand under the 'Cum%' and 'Diff%' cells (under a
    'Mean Value' cell on the statistics sheet, whose 'Std Dev' columns are not read). data: rows of
    (diameter, cumulative %, differential %)."""
    for h, r in enumerate(rows):
        t = [_cell_text(c) for c in r]
        if "Diam" not in t or "Cum%" not in t:
            continue
        ds = [j for j, x in enumerate(t) if x == "Diam"]
        groups = []
        for n, d in enumerate(ds):
            end = ds[n + 1] if n + 1 < len(ds) else len(t)
            cu = next((j for j in range(d + 1, end) if t[j] == "Cum%"), None)
            df = next((j for j in range(cu + 1, end) if t[j] == "Diff%"), None) if cu is not None else None
            if cu is not None and df is not None:
                groups.append((d, cu, df))
        if not groups:
            continue
        data, started = [], False
        for r2 in rows[h + 1:]:
            got = []
            for g in groups:
                v = [_cell_number(r2[j], ";")[0] if j < len(r2) else None for j in g]
                if all(x is not None for x in v):
                    got.append(tuple(v))
            if got:
                started = True
                data += got
            elif started and not _blank(r2):
                break                       # a blank row is skipped: numbers under the columns may follow
        return h, groups, data
    return None


def _sald_xlsx_value(rows, label):
    """The first number right of a cell reading `label` (WingSALD writes labels with spaces)."""
    for r in rows:
        t = [_cell_text(c) for c in r]
        if label in t:
            j = t.index(label)
            for c in r[j + 1:]:
                v = _cell_number(c, ";")[0]
                if v is not None:
                    return v
            return None
    return None


def _sald_xlsx_dim(sheets, title=None):
    """('Volume', 'Number', ..., sheet) from a 'Dim of Particle Amount' row: of the sheet read
    (title), else of the first other sheet that has one; (None, None) when none has."""
    order = [x for x in sheets if x[0] == title] + [x for x in sheets if x[0] != title]
    for t_, rows, _ in order:
        for r in rows or []:
            t = [_cell_text(c) for c in r]
            if "Dim of Particle Amount" in t:
                j = t.index("Dim of Particle Amount")
                return next((x for x in t[j + 1:] if x), None), t_
    return None, None


def read_sald_xlsx(path, *, basis=None, sheet=None) -> SizeData:
    """WingSALD II Excel report (see the module docstring). sheet: the sheet to read; by default
    the first that holds a Diam/Cum%/Diff% table."""
    sheets = _excel_sheets(path, sheet)
    names = [t for t, _, _ in sheets]
    tables = [(t, rows, _sald_xlsx_table(rows) if rows is not None else None) for t, rows, _ in sheets]
    with_table = [t for t, _, tb in tables if tb is not None]
    if sheet is not None:
        if sheet not in names:
            raise ImportError_(f"{path}: no sheet {_show(sheet)!r} among the workbook's {len(names)} sheets")
        title, rows, tb = next(x for x in tables if x[0] == sheet)
        if rows is None:
            raise ImportError_(next(w for t, _, w in sheets if t == sheet))
        if tb is None:
            raise ImportError_(f"{path}: sheet {_show(sheet)!r} holds no Diam/Cum%/Diff% table; the sheets with one: "
                               f"{[_show(x) for x in with_table]}")
        notes = [f"read sheet {_show(title)!r}, as given"]
    else:
        if not with_table:
            raise ImportError_(f"{path}: a WingSALD II report with no Diam/Cum%/Diff% table on any sheet; export "
                               "the distribution as .csv from WingSALD")
        title, rows, tb = next(x for x in tables if x[2] is not None)
        others = [x for x in with_table if x != title]
        notes = [f"read sheet {_show(title)!r}, the first of the workbook's {len(names)} sheets that holds a "
                 "Diam/Cum%/Diff% table" + (f"; {[_show(x) for x in others]} hold more (other measurements or "
                                            "their mean): choose one with sheet=" if others else "")]
    h, groups, data = tb
    if len(data) < 2:
        raise ImportError_(f"{path}: the Diam/Cum%/Diff% table on sheet {_show(title)!r} has fewer than two rows")
    sub = [_cell_text(c) for c in rows[h + 1]] if h + 1 < len(rows) else []
    if "Mean Value" in sub:
        notes.append("used the 'Mean Value' columns of the statistics sheet (not the 'Std Dev' ones)")
    notes.append(f"{len(data)} rows in the Diam/Cum%/Diff% table (line {h + 1}"
                 + (f", {len(groups)} groups of columns side by side" if len(groups) > 1 else "")
                 + "); diameters are channel edges, cumulative % undersize at each")
    a = np.array(sorted(data, key=lambda x: -x[0]))
    if len(np.unique(a[:, 0])) != len(a):
        raise ImportError_(f"{path}: the same diameter appears twice in the table on sheet {_show(title)!r}")
    if basis is not None:
        if basis not in ("volume", "number"):
            raise ImportError_(f"basis must be 'volume' or 'number', not {basis!r}")
        notes.append(f"basis {basis}, as given")
        b = basis
    else:
        dim, dim_sheet = _sald_xlsx_dim(sheets, title)
        if dim == "Volume" or (dim is None and "Q3(%)" in sub):
            b = "volume"
            notes.append("basis volume (" + ("'Dim of Particle Amount' Volume in the report" if dim else
                                              "the Q3 column header") + ")")
            if dim and dim_sheet != title:
                notes.append(f"the 'Dim of Particle Amount' row is on sheet {_show(dim_sheet)!r}; the sheet read, "
                             f"{_show(title)!r}, has none")
        else:
            raise ImportError_(f"{path}: the report does not say the amounts are by volume (no 'Dim of Particle "
                               "Amount' Volume row); give basis='volume' or basis='number'")
    pos = a[:, 0] > 0
    d, Q, diff = a[pos, 0], a[pos, 1], a[pos, 2]
    lo, hi, q = channels_from_cumulative(d, Q, source=path, notes=notes, instrument_range=True)
    _check_diff_alignment(d, Q, diff, notes)
    meta = {}
    med, where = _sald_xlsx_value(rows, "Median D"), "the sheet's"
    if med is None:
        # no Median D on the sheet read (a statistics sheet holds the mean of several measurements).
        # The other sheets' Median D values are those of single measurements: a mean lies among
        # them, so a table d50 outside their range (one channel allowed) is warned about, not refused
        e, c = d[::-1], Q[::-1]
        k = int(np.searchsorted(c, 50.0))
        t50 = float(np.exp(np.interp(50.0, c[k - 1:k + 1], np.log(e[k - 1:k + 1])))) if 0 < k < len(e) else None
        d50 = f"d50 of the table {t50:.4g} um; " if t50 is not None else ""
        elsewhere = []
        for t, other_rows, _ in sheets:
            for r in (other_rows or []) if t != title else []:
                cells = [_cell_text(x) for x in r]
                if "Median D" in cells:
                    elsewhere += [v for v in (_cell_number(x, ";")[0] for x in r[cells.index("Median D") + 1:])
                                  if v is not None and v > 0]
        if not elsewhere or t50 is None:
            notes.append(f"{d50}sheet {_show(title)!r} gives no Median D of its own and no other sheet gives one, "
                         "so none is compared")
        else:
            step = float(e[k] / e[k - 1])
            span = (f"{min(elsewhere):.4g} um" if len(elsewhere) == 1
                    else f"{min(elsewhere):.4g} to {max(elsewhere):.4g} um ({len(elsewhere)} values)")
            if min(elsewhere) / step <= t50 <= max(elsewhere) * step:
                notes.append(f"{d50}sheet {_show(title)!r} gives no Median D of its own; the other sheets give "
                             f"{span}, which agrees (within one channel)")
            else:
                notes.append(f"warning: {d50}sheet {_show(title)!r} gives no Median D of its own, and the other "
                             f"sheets give {span}, more than one channel away: check that this sheet is the "
                             "measurement wanted, or choose one with sheet=")
    if med is not None:
        meta["Median D (um)"] = med
        e, c = d[::-1], Q[::-1]                     # ascending
        k = int(np.searchsorted(c, 50.0))
        if not 0 < k < len(e):
            raise ImportError_(f"{path}: the table on sheet {_show(title)!r} does not reach 50 % (its cumulative runs "
                               f"from {c[0]:g} to {c[-1]:g} %), so it cannot give {where} Median D {med:.4g} um; "
                               "the table is incomplete: check the sheet, or export the distribution as .csv")
        d50 = float(np.exp(np.interp(50.0, c[k - 1:k + 1], np.log(e[k - 1:k + 1]))))
        lo_ok, hi_ok = e[max(k - 2, 0)], e[min(k + 1, len(e) - 1)]
        flat = np.flatnonzero(np.abs(c - 50.0) <= 0.05)
        if len(flat) > 1:
            # flat at 50 % (two modes with almost nothing between): any median on the plateau is right
            lo_ok = min(lo_ok, e[max(flat[0] - 1, 0)])
            hi_ok = max(hi_ok, e[min(flat[-1] + 1, len(e) - 1)])
        if not lo_ok <= med <= hi_ok:
            raise ImportError_(f"{path}: the d50 of the table on sheet {_show(title)!r} is {d50:.4g} um, but {where} "
                               f"Median D is {med:.4g} um, more than one channel apart: the table was not read as "
                               "the report holds it; check the sheet, or export the distribution as .csv")
        notes.append(f"d50 of the table {d50:.4g} um; {where} Median D {med:.4g} um agrees (within one channel"
                     + (f"; the cumulative is flat at 50 % from {e[flat[0]]:.4g} to {e[flat[-1]]:.4g} um" if len(flat) > 1 else "")
                     + ")")
    return _mark_below(from_edges(lo, hi, q, b, source=path, format="sald_xlsx", notes=notes, meta=meta), d)


# ---------------------------------------------------------------------------------------------
# Beckman Coulter LS 230
def read_ls230(path, *, basis=None, sheet=None) -> SizeData:
    """LS 230 table export; see the module docstring (untested against a real export)."""
    rows, delim, _ = read_rows(path, sheet)
    flat = " ".join(" ".join("" if c is None else str(c) for c in r) for r in rows[:80])
    if not re.search(r"LS\s?230|Coulter", flat, re.I):
        raise ImportError_(f"{path}: no 'LS 230' or 'Coulter' in the file header; read it with format='table'")
    sd = read_table(path, sheet=sheet, basis=basis, format_name="ls230",
                    extra_notes=["Beckman Coulter LS 230 layout (reader not tested on a real export)"])
    return sd


# ---------------------------------------------------------------------------------------------
# Sieve analysis
ASTM_E11_UM = {   # ASTM E11 sieve designation (mesh number) -> nominal opening in um
    5: 4000, 6: 3350, 7: 2800, 8: 2360, 10: 2000, 12: 1700, 14: 1400, 16: 1180, 18: 1000,
    20: 850, 25: 710, 30: 600, 35: 500, 40: 425, 45: 355, 50: 300, 60: 250, 70: 212, 80: 180,
    100: 150, 120: 125, 140: 106, 170: 90, 200: 75, 230: 63, 270: 53, 325: 45, 400: 38,
    450: 32, 500: 25, 635: 20}


def mesh_to_um(mesh) -> float:
    """Nominal opening (um) of an ASTM E11 sieve number."""
    m = int(mesh)
    if m != mesh or m not in ASTM_E11_UM:
        raise ImportError_(f"mesh {_shown_value(mesh)!r} is not an ASTM E11 sieve number "
                           f"({', '.join(str(k) for k in ASTM_E11_UM)}); give the opening in um")
    return float(ASTM_E11_UM[m])


_CUT = re.compile(r"^\s*(?:(-)\s*(\d+(?:\.\d+)?)\s*)?(?:/?\s*(\+)\s*(\d+(?:\.\d+)?)\s*)?$")
_PAN = ("pan", "fines", "bottom", "receiver")
_PAN_LABEL = re.compile(r"^((bottom\s*)?pan|tray|receiver|fines|bottom)\s*(\(.*\))?$|^<\s*\d+(\.\d+)?\s*(µm|um|μm|mm)?$")
_MESH_LABEL = re.compile(r"^#\s*(\d+)$")
_UNIT_CELL = re.compile(r"^(\d+(?:\.\d+)?)\s*(µm|um|μm|mm|microns?)$", re.I)


def _is_pan(label) -> bool:
    """A pan row's label: pan, bottom pan, tray, receiver, fines, 'pan (...)' or '<x'."""
    return bool(_PAN_LABEL.match(str(label).strip().lower()))


def _parse_cut_label(label, to_um):
    """'-a/+b' -> (lower, upper) = (to_um(b), to_um(a)); '+b' -> (to_um(b), None);
    '-a' -> (None, to_um(a)) (the pan below a)."""
    s = str(label).strip().lower().replace(" ", "")
    m = _CUT.match(s)
    if not m or not (m.group(2) or m.group(4)):
        raise ImportError_("the sieve label is not '-a/+b', '+b', '-a' or 'pan'")
    upper = to_um(float(m.group(2))) if m.group(2) else None
    lower = to_um(float(m.group(4))) if m.group(4) else None
    if upper is not None and lower is not None and not lower < upper:
        raise ImportError_("in a sieve label '-a/+b' the '+' sieve must be finer than the '-' sieve")
    return lower, upper


def _sieve_units(header, mesh, src, notes):
    """(function number -> um, description) for the sieve column, from `mesh` or its header. A
    length unit in the header wins over the word 'mesh' ("Mesh size (um)" is openings in um)."""
    h = (header or "").lower()
    if re.search(r"mesh", h) and re.search(r"(per|/)\s*(cm|centimet)", h):
        raise ImportError_(f"{src}: the sieve column gives mesh per cm; only ASTM E11 mesh numbers (per inch) "
                           "or openings (um, mm) are read: give the openings in um")
    if mesh is True:
        notes.append("sieve column read as ASTM E11 mesh numbers (mesh=True)")
        return mesh_to_um, "mesh"
    if mesh is None and _unit_factor(h) is None and re.search(r"mesh", h):
        # 'Mesh per inch', 'Mesh (openings/inch)': the inch is the mesh count's, not a size unit
        notes.append(f"sieve column {_show(header)!r}: ASTM E11 mesh numbers"
                     + ("; Tyler numbers read on the ASTM E11 scale (the openings they share agree within "
                        "about 3 %)" if "tyler" in h else ""))
        return mesh_to_um, "mesh"
    unit = _size_unit(h, src, "sieve column")
    if unit is not None:
        if unit != 1.0:
            notes.append(f"sieve openings converted to um (x {unit:g}, from {_show(header)!r})")
        return (lambda x, f=unit: x * f), "um"
    if mesh is None and re.search(r"mesh|\bno\b\.?|number|#|astm|designation", h):
        notes.append(f"sieve column {_show(header)!r}: ASTM E11 mesh numbers")
        return mesh_to_um, "mesh"
    if mesh is False:
        notes.append("sieve column read as openings in um (mesh=False; the header names no unit)")
        return (lambda x: x), "um"
    if re.search(r"opening|aperture", h):
        notes.append(f"sieve column {_show(header)!r} names no unit; openings taken as um")
        return (lambda x: x), "um"
    raise ImportError_(f"{src}: the sieve column's header says neither 'mesh' nor a unit (um, mm); "
                       "name it (for example 'Mesh' or 'Opening (um)') or pass mesh=True or mesh=False")


_MASS = re.compile(r"\((g|mg|kg|grams?)\)|\[(g|mg|kg|grams?)\]|\b(g|mg|kg|gram|grams)\b")
_PERCENT = re.compile(r"%|percent|\bpct\b")
_DASHES = ("-", "\u2013", "\u2014", "--")
_TOTAL = ("total", "sum", "total weight", "total mass")


def _weight_role(h):
    h = h.lower()
    if not h:
        return None
    if re.search(r"pass|finer|undersize|through", h):
        return "passing"
    if "cum" in h:
        return "cum_retained" if re.search(r"retain|oversize|coarser|on ", h) or "%" in h else None
    if re.search(r"retain|weight|mass|wt|\(g\)|\bg\b|gram|amount|%|fraction|share", h):
        return "retained"
    return None


def read_sieve(path=None, *, rows=None, mesh=None, pan_lower_um=None, sheet=None,
               weight_column=None) -> SizeData:
    """Sieve analysis from a table or from `rows`, a list of (sieve, weight retained).

    The sieve column holds openings (unit from its header: um, mm), ASTM E11 mesh numbers (a header
    with 'mesh', 'No.', '#'; or mesh=True), cut labels ('-325/+400', '+100', '-635', read in the
    same unit) or 'pan'. The amount column is chosen by its header: weight or percent retained on
    each sieve (preferred), cumulative percent retained, or percent passing; the cumulative kinds are
    turned into the amount on each sieve. A cumulative column in grams is read against the pan row
    (the cumulative at the pan is the total) or a 'Total' row. Once the table has started, a sieve
    row with a blank amount or a dash counts as 0 in a retained column (a note says so) and is an
    error in a cumulative or passing column; a text amount is an error.
    Several retained columns must agree (in proportion), or the reader refuses; weight_column
    (header text or 0-based index) chooses one."""
    notes = []
    src = path or "<rows>"
    header = []
    total = None
    if rows is None:
        raw, delim, notes = read_rows(path, sheet)
        hdr_i = None
        for i, r in enumerate(raw):
            cells = ["" if c is None else str(c).strip() for c in r]
            if cells and cells[0] and (re.search(r"mesh|sieve|aperture|opening|cut|screen|size", cells[0].lower())
                                       or _unit_factor(cells[0]) is not None) and \
                    any(_weight_role(c) for c in cells[1:] if c):
                hdr_i = i
                header = cells
                break
        body_rows, body_lines, total_cells = [], [], None
        cell_units = {}
        start = (hdr_i + 1) if hdr_i is not None else 0
        for li, r in enumerate(raw[start:], start + 1):
            if _blank(r):
                if body_rows:
                    # a blank line before the pan or total row: those rows still belong to the table
                    nxt = next((x for x in raw[li:] if not _blank(x)), None)
                    lab = "" if nxt is None or nxt[0] is None else str(nxt[0]).strip()
                    if nxt is not None and (_is_pan(lab) or lab.lower() in _TOTAL):
                        notes.append(f"line {li}: a blank line before the {'pan' if _is_pan(lab) else 'total'} row; "
                                     "skipped")
                        continue
                    break
                continue
            first = r[0]
            fs = "" if first is None else str(first).strip()
            rest = list(r[1:])
            mu = _UNIT_CELL.match(fs)
            if mu:
                cell_units.setdefault(mu.group(2).lower().replace("μ", "µ").replace("µm", "um")
                                      .replace("microns", "um").replace("micron", "um"), []).append(li)
                fs = mu.group(1)
            first_ok = (_cell_number(fs, delim)[0] is not None or _is_pan(fs)
                        or bool(re.match(r"^[+-]\s*\d", fs)) or bool(_MESH_LABEL.match(fs)))
            if not first_ok:
                if body_rows and fs.lower() in _TOTAL:
                    total_cells = rest
                elif body_rows and any(_cell_number(c, delim)[0] is not None for c in rest):
                    raise ImportError_(f"{path}, line {li}: an amount on a row whose label is not a sieve, a cut "
                                       "('-a/+b'), a pan ('pan', 'bottom pan', 'tray', 'receiver', '<x') or a total; "
                                       "it would be left out: give the sieve or name the row")
                if body_rows:
                    break
                continue
            if not body_rows and hdr_i is None and not any(_cell_number(c, delim)[0] is not None for c in rest):
                continue
            body_rows.append([fs] + rest)
            body_lines.append(li)
        if not body_rows:
            raise ImportError_(f"{path}: no rows of 'sieve, amount retained' found")
        if cell_units:
            n_sieve = sum(1 for r in body_rows if not _is_pan(r[0]))
            u = next(iter(cell_units))
            if len(cell_units) > 1 or len(cell_units[u]) != n_sieve:
                raise ImportError_(f"{path}: a unit is written in some sieve cells but not the same in every row; "
                                   "write the unit once, in the header")
            if hdr_i is not None and header and header[0]:
                hu = _unit_factor(header[0])
                if hu is not None and hu != _unit_factor(u):
                    raise ImportError_(f"{path}: the sieve cells say {u} but the header another unit")
                header[0] = f"{header[0]} ({u})" if hu is None else header[0]
            notes.append(f"the unit {u} is written in every sieve cell: read as the column's unit")
        if hdr_i is None:
            if max(len(r) for r in body_rows) != 2:
                raise ImportError_(f"{path}: no header naming the sieve and amount columns, and more than two "
                                   "columns; add a header row")
            header = ["", "weight retained"]
            notes.append("no header: column 1 = sieve, column 2 = weight retained")
        if hdr_i:
            notes.append(f"skipped {hdr_i} line(s) above the header")
        roles = {}
        for j, h in enumerate(header[1:], 1):
            r = _weight_role(h)
            if r:
                roles.setdefault(r, []).append(j)
        if weight_column is not None:
            if isinstance(weight_column, int):
                pick = weight_column
                if not 0 < pick < max(len(header), max(len(r) for r in body_rows)):
                    raise ImportError_(f"{path}: weight_column {pick} is outside the table")
            else:
                m = [j for j, h in enumerate(header) if h.lower() == str(weight_column).strip().lower()]
                if not m:
                    raise ImportError_(f"{path}: no column headed {_show(weight_column)!r} in the header on line "
                                       f"{(hdr_i or 0) + 1}")
                pick = m[0]
            kind = _weight_role(header[pick] if pick < len(header) else "") or "retained"
            cols = [pick]
        else:
            kind = next((k for k in ("retained", "cum_retained", "passing") if k in roles), None)
            if kind is None:
                raise ImportError_(f"{path}: no column of weight retained, cumulative retained or passing "
                                   f"in the header on line {(hdr_i or 0) + 1}; name it (for example 'Retained (g)')")
            cols = roles[kind]

        def amount_of(r, j, li):
            c = r[j] if j < len(r) else None
            if c is None or (isinstance(c, str) and c.strip() in ("",) + _DASHES):
                return None
            v = _cell_number(c, delim)[0]
            if v is None:
                raise ImportError_(f"{path}, line {li}: the amount in column {j + 1} is text, not a number; "
                                   "give a number, leave it blank or put '-' for none")
            return v

        if kind != "retained":
            # a blank pan row in a cumulative or passing column: the pan is 100 % retained or 0 %
            # passing, recomputed below, so the row is skipped
            keep_rows = []
            for r, li in zip(body_rows, body_lines):
                if _is_pan(r[0]) and all(amount_of(r, j, li) is None for j in cols):
                    notes.append(f"line {li}: the pan row is blank; skipped (in a "
                                 + ("passing" if kind == "passing" else "cumulative")
                                 + " column the pan is worked out from the finest sieve)")
                    continue
                keep_rows.append((r, li))
            body_rows, body_lines = [r for r, _ in keep_rows], [li for _, li in keep_rows]
        vals = np.full((len(body_rows), len(cols)), np.nan)
        for n, (r, li) in enumerate(zip(body_rows, body_lines)):
            got = [amount_of(r, j, li) for j in cols]
            if any(g is None for g in got) and kind != "retained":
                raise ImportError_(f"{path}, line {li}: no value in the "
                                   + ("passing" if kind == "passing" else "cumulative") + " column; a blank "
                                   "counts as 0 only in a column of the amount retained on each sieve, so give "
                                   "the value")
            if all(g is None for g in got):
                notes.append(f"line {li}: no amount on sieve {_show(r[0])}; counted as 0")
            vals[n] = [0.0 if g is None else g for g in got]
        if total_cells is not None:
            tv = [_cell_number(total_cells[j - 1], delim)[0] if j - 1 < len(total_cells) else None for j in cols]
            total = tv[0]
        if len(cols) > 1:
            a = vals[:, 0]
            for k in range(1, len(cols)):
                b = vals[:, k]
                ok = np.isfinite(a) & np.isfinite(b)
                if not (ok.any() and np.allclose(a[ok] / a[ok].sum(), b[ok] / b[ok].sum(), rtol=1e-3, atol=1e-6)):
                    raise ImportError_(f"{path}: amount columns {cols[0] + 1} and {cols[k] + 1} disagree; "
                                       "choose one with weight_column=")
            notes.append(f"columns {[_show(header[c]) for c in cols]} agree; used {_show(header[cols[0]])!r}")
        labels = [r[0] for r in body_rows]
        lines = body_lines
        amount = vals[:, 0]
        amount_header = header[cols[0]] if cols[0] < len(header) else ""
        if kind in ("cum_retained", "passing"):
            ah = amount_header.lower()
            if _PERCENT.search(ah):
                pass
            elif _MASS.search(ah) and kind == "cum_retained":
                kind = "cum_retained_mass"
            elif kind == "passing" and _MASS.search(ah):
                raise ImportError_(f"{path}: the passing column is a mass; give percent passing "
                                   "(header with '%'), or the weight retained on each sieve")
            elif kind == "cum_retained":
                # a bare cumulative column: percent only when it ends at 100 (the pan, else the total,
                # else the last row); a pan or total row of another value is the sample's mass
                pan = [w for lab, w in zip(labels, amount) if _is_pan(lab)]
                # the finest sieve's value (the largest): the table may list the finest sieve first
                end = pan[-1] if pan else (total if total is not None else float(np.nanmax(amount)))
                if float(np.nanmin(amount)) >= 0 and abs(end - 100.0) <= 0.5:
                    notes.append(f"warning: amount column {_show(amount_header)!r} taken as percent: the header names "
                                 "no unit (it ends at 100; if the values are grams, name the unit)")
                elif pan or total is not None:
                    kind = "cum_retained_mass"
                    notes.append(f"warning: amount column {_show(amount_header)!r} names no unit and its "
                                 + ("pan" if pan else "total") + f" row is {end:g}, not 100: read as a cumulative "
                                 "mass and divided by it; if the values are percent, name the unit")
                else:
                    raise ImportError_(f"{path}: the cumulative column's header says neither % nor a mass unit, it does "
                                       "not end at 100, and there is no pan or total row; name it, for example "
                                       "'Cumulative retained (%)' or 'Cumulative retained (g)' (with a pan or total row)")
            elif float(np.nanmin(amount)) >= 0 and float(np.nanmax(amount)) <= 100.5:
                notes.append(f"warning: amount column {_show(amount_header)!r} taken as percent: the header names no "
                             "unit (its values lie within 0 to 100; if they are grams, name the unit)")
            elif kind == "passing":
                raise ImportError_(f"{path}: the passing column's header says no %, and its values run above 100; "
                                   "name it, for example 'Passing (%)'")
            else:
                raise ImportError_(f"{path}: the cumulative column's header says neither % nor a mass unit, and its "
                                   "values run above 100; name it, for example 'Cumulative retained (%)' or "
                                   "'Cumulative retained (g)' (with a pan or total row)")
        notes.append(f"amount column {_show(amount_header)!r} read as "
                     + {"retained": "the amount retained on each sieve",
                        "cum_retained": "cumulative percent retained",
                        "cum_retained_mass": "cumulative mass retained",
                        "passing": "percent passing"}[kind])
        sieve_header = header[0]
        # a percent passing column beside the amounts retained: what passed the finest sieve
        pass_last = None
        if kind == "retained" and "passing" in roles and _PERCENT.search(header[roles["passing"][0]].lower()):
            pv = [_cell_number(r[roles["passing"][0]], delim)[0] if roles["passing"][0] < len(r) else None
                  for r in body_rows if not _is_pan(r[0])]
            pv = [v for v in pv if v is not None]
            pass_last = (min(pv), header[roles["passing"][0]]) if pv else None
    else:
        labels = [str(r[0]).strip() if not isinstance(r[0], (int, float)) else r[0] for r in rows]
        lines = list(range(1, len(rows) + 1))
        amount = np.array([float(r[1]) for r in rows], float)
        kind = "retained"
        sieve_header = ""
        amount_header, pass_last = "", None
        if mesh is None:
            mesh = False
    to_um, _ = _sieve_units(sieve_header, mesh, src, notes)
    # classify the rows
    plain, cuts, pans = [], [], []
    for lab, w, li in zip(labels, amount, lines):
        if not math.isfinite(w) or w < 0:
            raise ImportError_(f"{src}, line {li}: the amount must be a non-negative number")
        s_ = str(lab).strip().lower()
        if _is_pan(s_):
            pans.append(w)
            continue
        v = float(lab) if isinstance(lab, (int, float)) else _cell_number(s_, ";")[0]
        try:
            if _MESH_LABEL.match(s_):
                plain.append((mesh_to_um(float(_MESH_LABEL.match(s_).group(1))), w, str(lab)))
            elif v is not None and not s_.startswith(("+", "-")):
                if v == 0:
                    pans.append(w)
                else:
                    plain.append((to_um(v), w, str(lab)))
            else:
                cuts.append((*_parse_cut_label(lab, to_um), w, _show(lab)))
        except ImportError_ as exc:
            raise ImportError_(f"{src}, line {li}: {exc}") from None
    if plain and cuts:
        raise ImportError_(f"{src}: mix of sieve sizes and cut labels ('-a/+b'); use one or the other "
                           "('pan' goes with either)")
    if len(pans) > 1:
        raise ImportError_(f"{src}: more than one pan row")
    if kind != "retained" and not plain:
        raise ImportError_(f"{src}: cumulative or passing amounts need one sieve size per row, not cut labels")
    pct = bool(_PERCENT.search(amount_header.lower()))
    if kind == "retained" and pct and plain and not cuts:
        t = sum(w for _, w, _ in plain) + sum(pans)
        if t > 100 + DIFF_SUM_TOL:
            # a percent retained column summing far above 100: cumulative, when it rises steadily
            # from the top sieve down (oversize), else neither
            c = np.array([w for _, w, _ in sorted(plain, key=lambda x: -x[0])], float)
            if np.all(np.diff(c) >= -1e-9) and c[-1] <= 100.5:
                kind = "cum_retained"
                notes.append(f"warning: amount column {_show(amount_header)!r} sums to {t:.4g} % and rises steadily "
                             "from the top sieve down: read as cumulative percent retained (oversize); if it is the "
                             "amount on each sieve, the file is wrong")
                pans = []
            else:
                raise ImportError_(f"{src}: the percent retained column {_show(amount_header)!r} sums to {t:.4g} %, "
                                   f"more than 100 + {DIFF_SUM_TOL:g}, and does not rise steadily from the top sieve "
                                   "down: it is neither the amount on each sieve nor a cumulative; check the column")
    if kind == "retained":
        # the amounts must account for the whole sample: nothing left out (a pan not given)
        t = sum(w for _, w, _ in plain) + sum(c[2] for c in cuts) + sum(pans)
        if total is not None and t < total * (1 - 0.005) - 1e-9:
            raise ImportError_(f"{src}: the amounts retained sum to {t:g}, {total - t:g} short of the total row's "
                               f"{total:g}: {total - t:g} is missing (a pan or a sieve not given); add the row it is on")
        if total is None and pct and t < 100 - 0.5:
            raise ImportError_(f"{src}: the percents retained sum to {t:g} %: {100 - t:g} % is missing (a pan or a "
                               "sieve not given); add the row it is on")
        if pass_last is not None and not pans and pass_last[0] > 0.5:
            raise ImportError_(f"{src}: {pass_last[0]:g} % passed the finest sieve (column {_show(pass_last[1])!r}) "
                               f"but no pan row holds it: {pass_last[0]:g} % of the sample is missing; add a pan row")
    if kind == "cum_retained_mass":
        ops = sorted(plain, key=lambda t: -t[0])
        c = np.array([t[1] for t in ops], float)
        if pans:
            tot, what = pans[0], "the pan row (in a cumulative column it holds the total)"
            if tot < c.max() - 1e-9:
                raise ImportError_(f"{src}: the pan row's cumulative {tot:g} is below the finest sieve's "
                                   f"{c.max():g}; in a cumulative column the pan row holds the total, so it "
                                   "cannot be smaller")
        elif total is not None:
            tot, what = total, "the total row"
            if tot < c.max() - 1e-9:
                raise ImportError_(f"{src}: the total {tot:g} is below the finest sieve's cumulative {c.max():g}")
        else:
            raise ImportError_(f"{src}: a cumulative mass needs the pan row or a total row to give the whole "
                               "sample's mass; add one, or give cumulative percent")
        if tot <= 0:
            raise ImportError_(f"{src}: the total mass must be positive")
        notes.append(f"cumulative mass read as percent of {tot:g}, from {what}")
        plain = [(op, w / tot * 100.0, lab) for op, w, lab in plain]
        kind = "cum_retained"
    if kind != "retained":
        ops = sorted(plain, key=lambda t: -t[0])
        c = np.array([t[1] for t in ops], float)
        if c.max() <= 1.0 + 1e-9 and c.max() > 0:
            raise ImportError_(f"{src}: the cumulative amounts run to {c.max():g}: fractions of 1, not percent")
        if kind == "cum_retained":
            if np.any(np.diff(c) < -1e-6) or c.max() > 100.5:
                raise ImportError_(f"{src}: cumulative retained must rise from the top sieve down and stay within 100 %")
            per = np.diff(np.concatenate([[0.0], c]))
            pan_amt = 100.0 - c[-1]
        else:
            if np.any(np.diff(c) > 1e-6) or c.max() > 100.5:
                raise ImportError_(f"{src}: percent passing must fall from the top sieve down and stay within 100 %")
            per = np.diff(np.concatenate([[100.0], c])) * -1
            pan_amt = c[-1]
        plain = [(op, float(max(p_, 0.0)), lab) for (op, _, lab), p_ in zip(ops, per)]
        pans = [pan_amt] if pan_amt > 1e-9 else []
        notes.append("amount on each sieve = the step of the cumulative curve; the pan holds what passed "
                     "the finest sieve" if pans else "amount on each sieve = the step of the cumulative curve")
    classes = []   # (lower, upper, weight, label)
    if plain:
        ops = sorted(plain, key=lambda t: -t[0])
        if len({o[0] for o in ops}) != len(ops):
            raise ImportError_(f"{src}: the same sieve appears twice")
        for i, (op, w, lab) in enumerate(ops):
            classes.append((op, ops[i - 1][0] if i > 0 else None, w, f"on {_show(lab)}"))
        if kind == "retained":
            notes.append("each amount is what stayed ON that sieve (between its opening and the next larger one)")
    classes += [c for c in cuts]
    if pans:
        known = [c[0] for c in classes if c[0] is not None] + [c[1] for c in classes if c[1] is not None]
        if not known:
            raise ImportError_(f"{src}: a pan but no sieve opening")
        classes.append((None, float(min(known)), pans[0], "pan"))
    lo = np.array([np.nan if c[0] is None else c[0] for c in classes], float)
    hi = np.array([np.nan if c[1] is None else c[1] for c in classes], float)
    w = np.array([c[2] for c in classes], float)
    if w.sum() <= 0:
        raise ImportError_(f"{src}: no amount retained on any sieve")
    if np.sum(np.isnan(lo)) > 1:
        raise ImportError_(f"{src}: more than one class without a lower sieve (pan)")
    no_lower = np.isnan(lo) & (w > 0)       # a pan, or a cut such as '-325' with no lower sieve
    for i, c in enumerate(classes):
        if np.isnan(hi[i]):
            hi[i] = lo[i] * math.sqrt(2)
            if w[i] > 0:
                notes.append(f"{c[3]}: no sieve above it; upper edge taken as sqrt(2) x {lo[i]:g} = {hi[i]:.4g} um (assumed)")
        if np.isnan(lo[i]):
            pl = float(pan_lower_um) if pan_lower_um is not None else hi[i] / 2
            if pan_lower_um is not None and not 0 < pl < hi[i]:
                raise ImportError_(f"pan_lower_um = {pan_lower_um!r} must be above 0 and below the finest opening {hi[i]:g} um")
            if w[i] > 0:
                notes.append(f"{c[3]}: material below {hi[i]:g} um (the pan); lower edge "
                             f"{pl:.4g} um ({'as given' if pan_lower_um is not None else 'assumed: half the opening'}). "
                             "The pan's own size spread is not measured: measure it (laser or images) if it matters")
            lo[i] = pl
    notes.append("amount retained taken as volume (one material); each class is a channel at the "
                 "geometric mean of its edges")
    keep = w > 0
    sd = from_edges(lo[keep], hi[keep], w[keep], "volume", source=src, format="sieve", notes=notes)
    if np.any(no_lower):                    # its material lies below that sieve, size not known
        sd.below_um = float(hi[no_lower][0])
    sd.meta["classes"] = ", ".join(f"{_show(c[3])} {c[2]:g}" for c in classes)
    return sd


# ---------------------------------------------------------------------------------------------
# Measured diameters
def read_diameters(path, *, column=None, sheet=None, unit_um=None) -> SizeData:
    """One diameter per particle. column: header text or 0-based index when the table has more
    than one column. unit_um: microns per value when the header names no unit (e.g. 1.0)."""
    rows, delim, notes = read_rows(path, sheet)
    blk = _numeric_block(rows, delim, path, diameters=True)
    if blk is None:
        raise ImportError_(f"{path}: no numbers found; expected one diameter per line")
    start, stop, vals, num_notes, tail_from = blk
    ncol = max(len(v) for v in vals)
    hrow, header = _header_row(rows, start)
    header = (header or []) + [""] * (ncol - len(header or []))
    if column is None:
        if ncol == 1:
            idx = 0
        else:
            named = [i for i, h in enumerate(header[:ncol])
                     if _has(h.lower(), "diam", "ecd", "feret", "size")]
            if len(named) != 1:
                raise ImportError_(f"{path}: {ncol} columns, and {len(named)} of them named like a diameter; "
                                   "say which holds the diameters (column=...)")
            idx = named[0]
            notes.append(f"diameters from column {_show(header[idx])!r}")
    elif isinstance(column, int) and not isinstance(column, bool):
        idx = column
        if not 0 <= idx < ncol:
            raise ImportError_(f"{path}: column {column} is outside the table ({ncol} columns)")
    else:
        m = [i for i, h in enumerate(header) if h.strip().lower() == str(column).strip().lower()]
        if not m:
            raise ImportError_(f"{path}: no column headed {_show(column)!r} in the header"
                               + (f" on line {hrow + 1}" if hrow is not None else ""))
        idx = m[0]
    d = np.array([v[idx] if idx < len(v) and v[idx] is not None else np.nan for v in vals], float)
    d = d[np.isfinite(d)]
    if header[idx] and re.search(r"px|pixel", header[idx], re.I):
        raise ImportError_(f"{path}: diameters are in pixels; convert them to um first")
    unit = _size_unit(header[idx], path, "diameter column") if header[idx] else None
    if unit is None:
        if header[idx] and re.search(r"px|pixel", header[idx], re.I):
            raise ImportError_(f"{path}: diameters are in pixels; convert them to um first")
        if unit_um is None:
            unit = 1.0
            notes.append("the diameter column names no unit; taken as microns")
        else:
            unit = float(unit_um)
            notes.append(f"values x {unit:g} um, as given")
    elif unit != 1.0:
        notes.append(f"diameters converted to um (x {unit:g})")
    d = d * unit
    if start:
        notes.append(f"skipped {start} line(s) above the numbers")
    tail = sum(1 for r in rows[tail_from:] if not _blank(r))
    if tail:
        notes.append(f"ignored {tail} non-blank line(s) below the numbers")
    notes += num_notes
    if len(d) == 0 or np.any(d <= 0):
        raise ImportError_(f"{path}: diameters must be positive numbers")
    notes.append("number basis, one row per particle; diameters from 2D images are used as "
                 "sphere diameters")
    return SizeData("diameters", "number", path, "diameters", diameters_um=d, notes=notes)


# ---------------------------------------------------------------------------------------------
# Plain size files: one exact header, numbers only, no guessing
PLAIN_HEADERS = {
    ("lower_um", "upper_um", "volume_percent"): "channels",
    ("size_um", "cum_volume_percent_under"): "cumulative",
    ("diameter_um",): "diameters",
    ("lower_um", "upper_um", "weight_percent"): "sieve",
    ("center_um", "volume_percent"): "centres",
}
PLAIN_SUM_TOL = 0.5      # percent: shares sum to 100, and a cumulative ends at 100, within this


PLAIN_SIZE_MIN_UM, PLAIN_SIZE_MAX_UM = 1e-4, 1e6   # sizes a plain file may give (0.1 nm to 1 m)
_UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")


def _plain_raw(path) -> bytes:
    _check_size(path)
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError as exc:
        raise ImportError_(f"{path}: cannot open ({exc.strerror or exc})") from None


def _plain_lines(path):
    """The file's lines as UTF-8 text (a byte-order mark is allowed), or an error naming the line."""
    raw = _plain_raw(path)
    if raw.startswith(_UTF16_BOMS):
        raise ImportError_(f"{path}: plain size files are UTF-8; this one is UTF-16 (save it as UTF-8)")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        line = raw[:exc.start].count(b"\n") + 1
        raise ImportError_(f"{path}, line {line}: not UTF-8 text; plain size files are UTF-8 (save it as UTF-8)") from None
    return text.splitlines()


def _plain_key(ln, drop_trailing_commas=False):
    t = ln.strip().lower()
    if drop_trailing_commas:
        t = t.rstrip(", \t")
    return tuple(c.strip() for c in t.split(","))


def _first_header_line(lines):
    for i, ln in enumerate(lines):
        if ln.strip() and not ln.lstrip().startswith("#"):
            return i
    return None


def _plain_header(lines, path=""):
    """(line index, layout) of the header: the first line that is not blank or a '#' comment,
    when it is exactly one of PLAIN_HEADERS (letter case and spaces around the names aside); a
    header that is one only once trailing commas are dropped is an error; else (i, None)."""
    i = _first_header_line(lines)
    if i is None:
        return None, None
    layout = PLAIN_HEADERS.get(_plain_key(lines[i]))
    if layout is None:
        names = _plain_key(lines[i], True)
        if names in PLAIN_HEADERS:
            raise ImportError_(f"{path}, line {i + 1}: the header has {len(lines[i].split(','))} columns (a trailing "
                               f"comma); the plain header {','.join(names)} has exactly {len(names)}")
    return i, layout


def _is_plain(path):
    """Whether the file is meant as a plain size file: decoded leniently just to look (UTF-8
    with replacement, or UTF-16 by its byte-order mark), its first line that is not blank or a
    comment is one of the five headers once trimmed, lower-cased and stripped of trailing
    commas. Such a file is read only by read_plain."""
    try:
        raw = _plain_raw(path)
    except ImportError_:
        return False
    text = raw.decode("utf-16", errors="replace") if raw.startswith(_UTF16_BOMS) else \
        raw.decode("utf-8-sig", errors="replace")
    lines = text.splitlines()
    i = _first_header_line(lines)
    return i is not None and _plain_key(lines[i], True) in PLAIN_HEADERS


def _plain_size(path, li, x, what="a size"):
    if not PLAIN_SIZE_MIN_UM <= x <= PLAIN_SIZE_MAX_UM:
        raise ImportError_(f"{path}, line {li}: {what} of {x:g} um is outside {PLAIN_SIZE_MIN_UM:g} to "
                           f"{PLAIN_SIZE_MAX_UM:g} um")


def read_plain(path) -> SizeData:
    """A plain size file (README, 'Plain size files'): UTF-8, '#' comment lines allowed above
    one of the PLAIN_HEADERS, then only lines of as many numbers (decimal point, comma
    separated); blank lines only at the end. Nothing is guessed: any deviation is an error
    naming the line.
      lower_um,upper_um,volume_percent    channels (0 < lower < upper), no overlap, sum 100
      size_um,cum_volume_percent_under    sizes rising, the cumulative not falling, ending at 100;
                                          the first value lies below the smallest size
      diameter_um                         one measured particle per line (number basis)
      lower_um,upper_um,weight_percent    sieve cuts, lower 0 for the pan (its lower edge taken as
                                          half its upper, as for a sieve analysis), sum 100
      center_um,volume_percent            channel centres, rising, at least two, sum 100; read as
                                          a table's centres are (where edges are needed they come
                                          from centre_edges: halfway between centres in log size,
                                          the outer ones half a step out)
    The layout read is kept in meta["plain layout"], so write_plain writes the same one.
    """
    lines = _plain_lines(path)
    h, layout = _plain_header(lines, path)
    if h is None:
        raise ImportError_(f"{path}: no header line; a plain size file needs one of "
                           + ", ".join(",".join(k) for k in PLAIN_HEADERS))
    if layout is None:
        raise ImportError_(f"{path}, line {h + 1}: not a plain size file header; expected exactly one of "
                           + ", ".join(",".join(k) for k in PLAIN_HEADERS))
    names = next(k for k, v in PLAIN_HEADERS.items() if v == layout)
    n = len(names)
    end = len(lines)
    while end > h + 1 and not lines[end - 1].strip():
        end -= 1
    _check_shape(path, n_rows=end - h - 1)        # the cap counts lines of numbers, not comments
    rows = []
    for li in range(h + 1, end):
        cells = lines[li].split(",")
        if not lines[li].strip():
            raise ImportError_(f"{path}, line {li + 1}: a blank line inside the numbers (only the end of the "
                               "file may be blank)")
        if len(cells) != n:
            raise ImportError_(f"{path}, line {li + 1}: {len(cells)} fields; the header {','.join(names)} "
                               f"needs {n} numbers separated by commas")
        vals = []
        for j, c in enumerate(cells):
            c = c.strip()
            if not _NUM.match(c):
                raise ImportError_(f"{path}, line {li + 1}: field {j + 1} is not a number with a decimal point")
            vals.append(float(c))
        if not all(math.isfinite(v) for v in vals):
            raise ImportError_(f"{path}, line {li + 1}: a number is not finite")
        rows.append((li + 1, vals))
    if not rows or (layout in ("cumulative", "centres") and len(rows) < 2):
        raise ImportError_(f"{path}: no numbers below the header" if not rows else
                           f"{path}: a {'cumulative' if layout == 'cumulative' else 'list of channel centres'} "
                           "needs at least two sizes")
    notes = [f"plain size file: {','.join(names)}, {len(rows)} lines of numbers; nothing guessed"]
    meta = {"plain layout": ",".join(names)}
    if layout == "centres":
        prev = None
        for li, (sz, q) in rows:
            if sz <= 0:
                raise ImportError_(f"{path}, line {li}: a size must be above 0")
            _plain_size(path, li, sz)
            if q < 0:
                raise ImportError_(f"{path}, line {li}: a percent must not be negative")
            if prev is not None and sz <= prev:
                raise ImportError_(f"{path}, line {li}: the size does not rise from the line above")
            prev = sz
        total = sum(r[1][1] for r in rows)
        if abs(total - 100) > PLAIN_SUM_TOL:
            raise ImportError_(f"{path}: the percents sum to {total:g}, not 100 (within {PLAIN_SUM_TOL:g})")
        if total <= 0:
            raise ImportError_(f"{path}: the percents are all 0")
        notes.append("sizes are channel centres, as given")
        return SizeData("distribution", "volume", path, "plain", sizes_um=[r[1][0] for r in rows],
                        share=[r[1][1] for r in rows], channel_sizes="centres", notes=notes, meta=meta)
    if layout == "diameters":
        for li, (d,) in rows:
            if d <= 0:
                raise ImportError_(f"{path}, line {li}: a diameter must be above 0")
            _plain_size(path, li, d, "a diameter")
        notes.append("number basis, one line per particle")
        return SizeData("diameters", "number", path, "plain", diameters_um=[d for _, (d,) in rows], notes=notes,
                        meta=meta)
    if layout == "cumulative":
        prev = None
        for li, (sz, q) in rows:
            if sz <= 0:
                raise ImportError_(f"{path}, line {li}: a size must be above 0")
            _plain_size(path, li, sz)
            if not 0 <= q <= 100 + PLAIN_SUM_TOL:
                raise ImportError_(f"{path}, line {li}: a cumulative percent must lie within 0 to 100")
            if prev is not None and sz <= prev[0]:
                raise ImportError_(f"{path}, line {li}: the size does not rise from the line above")
            if prev is not None and q < prev[1]:
                raise ImportError_(f"{path}, line {li}: the cumulative falls from the line above")
            prev = (sz, q)
        if abs(rows[-1][1][1] - 100) > PLAIN_SUM_TOL:
            raise ImportError_(f"{path}, line {rows[-1][0]}: the cumulative ends at {rows[-1][1][1]:g} %, not 100 "
                               f"(within {PLAIN_SUM_TOL:g})")
        e = np.array([r[1][0] for r in rows])
        lo, hi, q = channels_from_cumulative(e, np.array([r[1][1] for r in rows]), source=path, notes=notes)
        return _mark_below(from_edges(lo, hi, q, "volume", source=path, format="plain", notes=notes, meta=meta), e)
    pan = None
    for li, (a, b, q) in rows:
        if a == 0 and layout == "sieve":
            if pan is not None:
                raise ImportError_(f"{path}, line {li}: a second pan (lower 0); a sieve analysis has one")
            pan = li
        elif a <= 0:
            raise ImportError_(f"{path}, line {li}: the lower edge must be above 0"
                               + (" (lower 0 marks the pan of a weight_percent file)" if layout == "channels" else ""))
        if a != 0 or layout != "sieve":
            _plain_size(path, li, a, "a lower edge")
        _plain_size(path, li, b, "an upper edge")
        if not b > a:
            raise ImportError_(f"{path}, line {li}: the upper edge must be above the lower edge")
        if q < 0:
            raise ImportError_(f"{path}, line {li}: a percent must not be negative")
    order = sorted(rows, key=lambda r: r[1][0])
    for (l1, (a1, b1, _)), (l2, (a2, b2, _)) in zip(order, order[1:]):
        if a2 < b1 * (1 - 1e-12):
            raise ImportError_(f"{path}: the channels on lines {l1} and {l2} overlap")
    total = sum(r[1][2] for r in rows)
    if abs(total - 100) > PLAIN_SUM_TOL:
        raise ImportError_(f"{path}: the percents sum to {total:g}, not 100 (within {PLAIN_SUM_TOL:g})")
    lo = np.array([r[1][0] for r in rows])
    hi = np.array([r[1][1] for r in rows])
    q = np.array([r[1][2] for r in rows])
    if pan is not None:
        k = [r[0] for r in rows].index(pan)
        lo[k] = hi[k] / 2
        notes.append(f"line {pan}: the pan (below {hi[k]:g} um); lower edge {lo[k]:.4g} um, half its upper edge "
                     "(assumed); the size of the pan's material is not known")
    if layout == "sieve":
        notes.append("weight percent taken as volume (one material)")
    sd = from_edges(lo, hi, q, "volume", source=path, format="plain", notes=notes, meta=meta)
    if pan is not None and q[[r[0] for r in rows].index(pan)] > 0:
        sd.below_um = float(hi[[r[0] for r in rows].index(pan)])
    return sd


def _plain_number(x) -> str:
    return repr(float(x))


def _plain_body(sd: SizeData):
    """(header, lines of numbers) for `sd` in the plain layout write_plain chooses."""
    read_as = sd.meta.get("plain layout") if sd.format == "plain" else None
    if sd.kind == "diameters":
        return "diameter_um", [_plain_number(d) for d in sd.diameters_um]
    if sd.basis != "volume":
        raise ImportError_(f"{sd.source}: this is a number-basis distribution (a share of the particle count in "
                           "each channel); plain size files hold volume percent or measured diameters, so it "
                           "cannot be written as one. Export the instrument's volume distribution instead")
    if np.all(~np.isfinite(sd.lower_um)) and np.all(~np.isfinite(sd.upper_um)):
        o = np.argsort(sd.sizes_um, kind="stable")
        return "center_um,volume_percent", [f"{_plain_number(c)},{_plain_number(q * 100.0)}"
                                            for c, q in zip(sd.sizes_um[o], sd.share[o])]
    if np.any(~np.isfinite(sd.lower_um)) or np.any(~np.isfinite(sd.upper_um)):
        raise ImportError_(f"{sd.source}: some channels have edges and some only a centre; a plain size file "
                           "holds one or the other. Write the file by hand (README, 'Plain size files')")
    o = np.lexsort((sd.upper_um, sd.lower_um))
    lo, hi, q = sd.lower_um[o], sd.upper_um[o], sd.share[o] * 100.0
    contiguous = bool(np.all(np.abs(hi[:-1] - lo[1:]) <= 1e-9 * hi[:-1]))
    below = sd.below_um is not None and abs(hi[0] - sd.below_um) <= 1e-9 * hi[0]
    if sd.format == "sieve" or read_as == "lower_um,upper_um,weight_percent":
        return "lower_um,upper_um,weight_percent", [
            ",".join(_plain_number(x) for x in (0.0 if (below and k == 0) else a, b, c))
            for k, (a, b, c) in enumerate(zip(lo, hi, q))]
    if contiguous and (below or read_as == "size_um,cum_volume_percent_under"):
        cum = np.minimum(np.cumsum(q), 100.0)       # never above 100, so a plateau stays flat
        cum[int(np.nonzero(q > 0)[0][-1]):] = 100.0  # exactly 100 from the last non-empty channel on
        rows = [] if below else [f"{_plain_number(lo[0])},0.0"]
        return "size_um,cum_volume_percent_under", rows + [f"{_plain_number(e)},{_plain_number(c)}"
                                                           for e, c in zip(hi, cum)]
    return "lower_um,upper_um,volume_percent", [",".join(_plain_number(x) for x in (a, b, c))
                                                for a, b, c in zip(lo, hi, q)]


def _plain_difference(a: SizeData, b: SizeData) -> str:
    """'' when reading back the plain file gave the same reading, else what differs."""
    def close(x, y, atol=0.0):
        x, y = np.asarray(x, float), np.asarray(y, float)
        return x.shape == y.shape and bool(np.all((np.isnan(x) & np.isnan(y)) |
                                                  (np.abs(x - y) <= 1e-9 * np.abs(x) + atol)))
    if a.kind != b.kind:
        return "reading it back gives another kind of size data"
    if a.kind == "diameters":
        return "" if close(a.diameters_um, b.diameters_um) else "reading it back gives other diameters"
    def order(sd):
        return np.lexsort((sd.upper_um, sd.lower_um, sd.sizes_um))
    oa, ob = order(a), order(b)
    if len(oa) != len(ob):
        return f"reading it back gives {len(ob)} channels, not {len(oa)}"
    for name in ("sizes_um", "lower_um", "upper_um"):
        if not close(getattr(a, name)[oa], getattr(b, name)[ob]):
            return "reading it back gives other channel sizes"
    if not close(a.share[oa], b.share[ob], atol=1e-9):
        return "reading it back gives other channel shares"
    na, nb = a.share > 0, b.share > 0
    if int(na.sum()) != int(nb.sum()) or not close(
            [np.nanmin(np.where(np.isnan(a.lower_um), a.sizes_um, a.lower_um)[na]),
             np.nanmax(np.where(np.isnan(a.upper_um), a.sizes_um, a.upper_um)[na])],
            [np.nanmin(np.where(np.isnan(b.lower_um), b.sizes_um, b.lower_um)[nb]),
             np.nanmax(np.where(np.isnan(b.upper_um), b.sizes_um, b.upper_um)[nb])]):
        return "reading it back gives other non-empty channels"
    if (a.below_um is None) != (b.below_um is None) or (a.below_um is not None and not close(a.below_um, b.below_um)):
        return "reading it back changes the material placed below the smallest size"
    pa, pb = a.as_read_percentiles(), b.as_read_percentiles()
    if any(pa[k][1] != pb[k][1] or not close(pa[k][0], pb[k][0]) for k in pa):
        return "reading it back gives another d10/d50/d90"
    return ""


_UMASK_LOCK = threading.Lock()


def _place_new(tmp, path, data):
    """Put the verified file at `path` without ever replacing a file there: a hard link (which
    fails if the name exists, on every system), else an exclusive create with the same bytes."""
    try:
        os.link(tmp, path)
        return
    except FileExistsError:
        raise ImportError_(f"{path} already exists; not overwritten") from None
    except OSError:
        pass                                    # no hard links here (a FAT drive, some shares)
    try:
        fh = open(path, "xb")
    except FileExistsError:
        raise ImportError_(f"{path} already exists; not overwritten") from None
    try:
        with fh:
            fh.write(data)
    except BaseException:
        try:
            os.remove(path)
        except OSError:
            pass
        raise


def write_plain(sd: SizeData, path) -> str:
    """Write `sd` as a plain size file (see read_plain) and return the header written, after
    proving it: the file is written to a temporary file in the target's folder, read back with
    read_plain and compared with `sd` (channels, shares, material below the smallest size and
    the d10/d50/d90); only then is it moved into place. Any refusal or difference is an
    ImportError_ saying the file cannot be written as a plain size file and why, and nothing is
    left behind. An existing file is never overwritten; a name ending in .xlsx/.xlsm/.xls is
    refused (a plain file is text).
    Layouts: a plain reading in the layout it was read in (meta["plain layout"]); a sieve table
    as lower_um,upper_um,weight_percent (the pan, or a finest cut with no lower sieve, with lower
    0); channels given only as centres as center_um,volume_percent; a distribution with material
    below its smallest size (below_um) as size_um,cum_volume_percent_under; other distributions
    as lower_um,upper_um,volume_percent; measured diameters as diameter_um. Notes of the reading
    that say '(assumed)' (an upper edge above the coarsest sieve, ...) become comment lines.
    Refused: number-basis distributions (no plain layout holds them)."""
    import tempfile
    path = os.fspath(path)
    if not path.strip():
        raise ImportError_("no file name given for the plain size file")
    if os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm", ".xls"):
        raise ImportError_(f"{path}: a plain size file is text, not an Excel workbook; give a name ending in .csv")
    if os.path.exists(path):
        raise ImportError_(f"{path} already exists; not overwritten")
    header, body = _plain_body(sd)
    lines = ["# plain size file written by particula from a " + (sd.format or "size") + " reading;",
             "# check it against the instrument's own report before use"]
    lines += ["# assumed when read: " + " ".join(str(n).split()) for n in sd.notes if "assumed" in str(n)]
    lines += [header] + body
    fd, tmp = tempfile.mkstemp(prefix=".plain-", suffix=".csv", dir=os.path.dirname(os.path.abspath(path)))
    data = ("\n".join(lines) + "\n").encode("utf-8")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        # the mode a new file gets (0o666 less the umask), not the temporary file's 0o600; the
        # umask can only be read by setting it, so it is put back at once
        with _UMASK_LOCK:                       # two calls at once must not take each other's 0o022 for the old value
            mask = os.umask(0o022)
            os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)
        try:
            back = read_plain(tmp)
        except ImportError_ as exc:
            why = str(exc)
            why = why[len(tmp):].lstrip(",: ") if why.startswith(tmp) else why
            raise ImportError_(f"{path}: cannot be written as a plain size file: the plain reader refuses what "
                               f"would be written ({why})") from None
        diff = _plain_difference(sd, back)
        if diff:
            raise ImportError_(f"{path}: cannot be written as a plain size file: {diff}")
        if os.path.exists(path):
            raise ImportError_(f"{path} already exists; not overwritten")
        _place_new(tmp, path, data)
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.remove(tmp)
    return header


# ---------------------------------------------------------------------------------------------
# Detection and the one entry point
def _header_cells(rows):
    """The header row: the row with the most cells that name a column (size, sieve, percent...),
    among rows whose next non-blank row holds a number."""
    best, best_n = None, 0
    for i, r in enumerate(rows[:200]):
        cells = ["" if c is None else str(c).strip() for c in r]
        if len([c for c in cells if c]) < 1:
            continue
        nxt = next((rows[j] for j in range(i + 1, min(i + 5, len(rows))) if not _blank(rows[j])), None)
        if nxt is None or not any(_cell_number(c, ";")[0] is not None for c in nxt):
            continue
        n = sum(1 for c in cells if c and (_classify(c) or _weight_role(c) or
                                           re.search(r"mesh|sieve|aperture|opening", c.lower())))
        if n > best_n:
            best, best_n = cells, n
    return best or []


def _sald_marked(rows):
    return "wingsald ii" in " ".join(" ".join("" if c is None else str(c) for c in r) for r in rows[:60]).lower()


def _is_sald_report(sheets, rows):
    """True for a WingSALD II Excel report: a sheet names WingSALD II in its first 60 rows, and the
    sheet to be read (rows) holds a Diam/Cum%/Diff% table, or is itself a WingSALD sheet (a report
    page whose table is on another sheet; the reader then takes the first sheet with a table). A
    sheet of the user's own (no WingSALD line, no table) is read as what it holds. Sheets over a
    cap are skipped."""
    marked = any(_sald_marked(rs) for _, rs, _ in sheets if rs is not None)
    if not marked:
        return False
    return _sald_xlsx_table(rows) is not None or (
        _sald_marked(rows) and any(_sald_xlsx_table(rs) is not None for _, rs, _ in sheets if rs is not None))


def detect_format(path, sheet=None) -> tuple[str, str]:
    """(format, why). Instrument files by their own markers; tables by their header row. For a
    workbook: the sheet given, else the first sheet that holds numbers (as the readers do)."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".xlsx", ".xlsm", ".xls") and _is_plain(path):
        return "plain", "a plain size file: its header line is one of the plain layouts"
    if ext in (".xlsx", ".xlsm"):
        sheets = _excel_sheets(path, sheet)
        _, rows, _ = _choose_sheet(path, sheets, sheet)
        if _is_sald_report(sheets, rows):
            return "sald_xlsx", "WingSALD II Excel report (its version line and a Diam/Cum%/Diff% table)"
        delim = "excel"
    else:
        rows, delim, _ = read_rows(path, sheet)
    if ext in (".xlsx", ".xlsm"):
        head = " ".join(" ".join("" if c is None else str(c) for c in r) for r in rows[:60]).lower()
    else:
        head = _read_text(path)[:6000].lower()
    if ext == ".dat" and "psd1" in head and "wingsald" in head:
        return "sald_dat", "WingSALD .dat (PROG WingSALD and a PSD1 line)"
    if '"diam","cum%","diff%"' in head.replace(" ", ""):
        return "sald_csv", "WingSALD .csv export (Diam/Cum%/Diff% table)"
    if re.search(r"\bls\s?230\b|coulter", head):
        return "ls230", "'LS 230' or 'Coulter' in the file"
    header = _header_cells(rows)
    if header:
        first = header[0].lower()
        if re.search(r"mesh|sieve|aperture|opening|screen", first) or \
                any(re.search(r"retained", h.lower()) for h in header):
            return "sieve", "the header row names a sieve or retained column"
        # a file with any share-like column (q3, a differential per log size too) is never a
        # list of diameters
        if not any(_classify(h) in ("diff", "cum", "cum_over", "q_ambiguous", "dlog") for h in header if h) \
                and any(_has(h.lower(), "diam", "ecd", "feret") for h in header):
            return "diameters", "a diameter column and no percentage column"
    blk = _numeric_block(rows, delim, path, diameters=True)
    if blk is not None and max(len(v) for v in blk[2]) == 1:
        return "diameters", "one column of numbers"
    return "table", "a table of sizes and percentages"


SUBMICRON_WARN = 0.05


def standing_warning(fmt) -> str:
    """The note every reading of a layout worked out from headers and numbers carries (GUESSED)."""
    shown = "ls230, not yet checked against a real export" if fmt == "ls230" else fmt
    return (f"warning: the layout of this file was worked out from its headers and numbers (format {shown}); "
            "compare the d10/d50/d90 above with the instrument's own report, or rewrite the file as a plain "
            "size file (README, 'Plain size files')")


def _submicron_check(sd: SizeData):
    """A laser distribution with more than 5 % of its volume below 1 um gets a warning note: in
    sieved metal powders such a mode cannot be real; it usually comes from the refractive index
    chosen or from bubbles."""
    if sd.kind != "distribution":
        return
    v = sd.share if sd.basis == "volume" else sd.share * sd.sizes_um ** 3 / np.sum(sd.share * sd.sizes_um ** 3)
    sub = float(v[sd.sizes_um < 1.0].sum())
    if sub > SUBMICRON_WARN:
        sd.notes.append(f"warning: {sub * 100:.3g} % of the volume is in channels below 1 um; in metal "
                        "powders this is often an artefact of the refractive index or of bubbles, not "
                        "real particles: check the measurement before using it")
        sd.meta["volume below 1 um (%)"] = round(sub * 100, 3)


def read(path, format="auto", **options) -> SizeData:
    """Read size data from `path`. format: "auto" or one of FORMATS. Options go to the reader:
    basis, columns, sizes, edge_side, sheet (tables); column, unit_um (diameters);
    mesh, pan_lower_um (sieve)."""
    if not os.path.isfile(path):
        raise ImportError_(f"{path}: no such file")
    why = "as given"
    auto = format == "auto"
    if format == "auto":
        try:
            format, why = detect_format(path, options.get("sheet"))
        except (csv.Error, UnicodeError, zipfile.BadZipFile, EOFError, OSError) as exc:
            raise ImportError_(f"{path}: could not be read ({type(exc).__name__})") from None
    if format not in FORMATS:
        raise ImportError_(f"unknown format {format!r}; use one of {', '.join(FORMATS)}")
    if not auto and format != "plain" and not str(path).lower().endswith((".xlsx", ".xlsm", ".xls")) \
            and _is_plain(path):
        raise ImportError_(f"{path}: this is a plain size file (its header is one of the five plain headers), "
                           f"read only as plain; drop the format option (format {format!r})")
    allowed = {"plain": set(), "sald_dat": {"basis"}, "sald_csv": {"basis"}, "sald_xlsx": {"basis", "sheet"},
               "ls230": {"basis", "sheet"},
               "table": {"basis", "columns", "sizes", "edge_side", "sheet"},
               "sieve": {"mesh", "pan_lower_um", "sheet", "weight_column"}, "diameters": {"column", "sheet", "unit_um"}}[format]
    opts = {k: v for k, v in options.items() if v is not None}
    bad = set(opts) - allowed
    if bad:
        raise ImportError_(f"options {sorted(bad)} do not apply to format {format!r} (it takes {sorted(allowed)})")
    reader = {"plain": read_plain, "sald_dat": read_sald_dat, "sald_csv": read_sald_csv, "sald_xlsx": read_sald_xlsx,
              "ls230": read_ls230,
              "table": read_table, "sieve": read_sieve, "diameters": read_diameters}[format]
    try:
        sd = reader(path, **opts)
    except (csv.Error, UnicodeError, zipfile.BadZipFile, EOFError, OSError) as exc:
        raise ImportError_(f"{path}: could not be read as {format} ({type(exc).__name__})") from None
    except ImportError_ as exc:
        # a workbook read with no sheet given: the first sheet that holds a table (C7)
        if not (auto and options.get("sheet") is None and _no_table(exc)
                and os.path.splitext(path)[1].lower() in (".xlsx", ".xlsm")):
            raise
        return _read_other_sheets(path, options, exc)
    sd.notes.insert(0, f"format {format} ({why})")
    if sd.format in ("sald_dat", "sald_csv", "sald_xlsx", "ls230", "table", "plain"):
        _submicron_check(sd)
    if sd.format in GUESSED:
        sd.notes.append(standing_warning(sd.format))
    return sd


_NO_TABLE = ("no block of numeric rows", "only one numeric row", "no numbers found", "no rows of 'sieve",
             "no size column found", "no percentage column")


def _no_table(exc) -> bool:
    return any(m in str(exc) for m in _NO_TABLE)


def _read_other_sheets(path, options, first_exc):
    """A workbook read with no sheet given whose first sheet with numbers holds no table: the
    next sheet that does, read in format auto, with a note naming the sheet read and those passed
    over. A sheet whose table is refused for another reason gives that error; with no table on
    any sheet, an error naming every sheet."""
    sheets = _excel_sheets(path)
    names = [t for t, _, _ in sheets]
    _, rows0, _ = _choose_sheet(path, sheets)
    tried = next((t for t, r, _ in sheets if r is rows0), names[0])
    why = {tried: str(first_exc).replace(path, "").lstrip(":, ")}
    for t in names[names.index(tried) + 1:]:
        if next(r for n, r, _ in sheets if n == t) is None:
            continue                      # over a cap: skipped, as for the sheet choice
        try:
            sd = read(path, sheet=t, **{k: v for k, v in options.items() if k != "sheet"})
        except ImportError_ as exc:
            if not _no_table(exc):
                raise ImportError_(f"{path}: sheet {_show(t)!r} (sheets passed over: "
                                   + ", ".join(repr(_show(k)) for k in why) + "): "
                                   + str(exc).replace(path, "").lstrip(":, ")) from None
            why[t] = str(exc).replace(path, "").lstrip(":, ")
            continue
        sd.notes = [n for n in sd.notes if n not in (f"read sheet {_show(t)!r}", f"read sheet {_show(t)!r}, as given")]
        sd.notes.insert(1, f"read sheet {_show(t)!r}, the first of the workbook's {len(names)} sheets that holds a "
                           "table; passed over: " + "; ".join(f"{_show(k)!r} ({_show(v)})" for k, v in why.items()))
        return sd
    raise ImportError_(f"{path}: no sheet holds a table that can be read: " + "; ".join(
        f"{_show(k)!r}: {v}" for k, v in why.items())
        + (f"; not read: {[_show(n) for n in names if n not in why]}" if any(n not in why for n in names) else ""))
