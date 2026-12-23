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
`ls230`      Beckman Coulter LS 230 ASCII/table export: a table whose size column is the channel's
             LOWER edge ("Channel Diameter (Lower)" or a header with "lower") and a "Volume %" or
             "Number %" differential column (or "Cum. <" cumulative). Recognised by "LS 230",
             "LS230" or "Coulter" in the text. NOT TESTED AGAINST A REAL EXPORT: it is the generic
             table reader with the LS column names.
`table`      Any CSV, TSV or Excel table of size channels with a share per channel, differential or
             cumulative (undersize or oversize), see "Generic tables" below.
`sieve`      Sieve analysis: sieve openings (unit from the header: um, mm) or ASTM E11 mesh numbers
             (a header with 'mesh', 'No.', '#', or mesh=True), or cut labels such as `-325/+400`,
             `+100`, with an optional `pan` row. The amount column is chosen by its header: weight or
             percent retained on each sieve, cumulative percent retained, or percent passing (the
             cumulative kinds are turned into the amount on each sieve); several retained columns must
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
- Extra lines above the header and a summary block below the numbers are skipped (and reported):
  the data block is the longest run of rows whose cells are numbers.
- Delimiter: comma, semicolon or tab, whichever splits the data rows into the same number of
  fields. With a semicolon or tab every comma in a number is a decimal comma (`12,5`); in a
  comma-delimited file a quoted `1,180` is a thousands separator and a quoted `12,5` a decimal
  comma. A column mixing decimal commas with decimal points is refused. A data row with more values
  than the header has columns is refused. Columns headed like a row or channel number are skipped.
- Units from the header: um, µm, micron, micrometer, mm, millimeter, nm, nanometer (`(µm)`,
  `[um]`, `size_um`). A size column with no unit is taken as microns, and a note says so.
- A cumulative column given as fractions of 1 is refused (give percent); a differential column that
  does not sum to 100 % is scaled to 100 with a warning note (or read as fractions when it sums to 1).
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
from dataclasses import dataclass, field

import numpy as np


class ImportError_(ValueError):
    """The file could not be read as size data (the message says why and what was expected)."""


FORMATS = ("sald_dat", "sald_csv", "ls230", "table", "sieve", "diameters")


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
            pc = self.volume_percentiles()
            lines.append("volume-weighted d10 / d50 / d90: "
                         + " / ".join(f"{pc[k]:.4g}" for k in (10, 50, 90)) + " um")
        except ValueError:
            pass
        for k, v in self.meta.items():
            lines.append(f"{k}: {v}")
        lines += [f"note: {n}" for n in self.notes]
        return "\n".join(lines)

    def as_dict(self) -> dict:
        out = {"kind": self.kind, "basis": self.basis, "source": self.source, "format": self.format,
               "notes": list(self.notes), "meta": dict(self.meta)}
        if self.kind == "diameters":
            out["diameters_um"] = self.diameters_um.tolist()
        else:
            out.update(channel_sizes=self.channel_sizes, sizes_um=self.sizes_um.tolist(),
                       share=self.share.tolist(),
                       lower_um=[None if math.isnan(x) else x for x in self.lower_um.tolist()],
                       upper_um=[None if math.isnan(x) else x for x in self.upper_um.tolist()])
        return out


def from_edges(lower_um, upper_um, share, basis, *, source="", format="", notes=None,
               meta=None) -> SizeData:
    """A distribution from channel edges (lower < upper) and the share of each channel; the
    representative size is the geometric mean of the edges."""
    lo, hi, q = (np.asarray(a, float) for a in (lower_um, upper_um, share))
    if not (lo.shape == hi.shape == q.shape) or lo.ndim != 1:
        raise ImportError_(f"{source}: edges and shares must be lists of the same length")
    if np.any(~np.isfinite(lo)) or np.any(~np.isfinite(hi)) or np.any(lo <= 0) or np.any(hi <= lo):
        raise ImportError_(f"{source}: every channel needs 0 < lower edge < upper edge")
    return SizeData("distribution", basis, source, format, sizes_um=np.sqrt(lo * hi), share=q,
                    lower_um=lo, upper_um=hi, channel_sizes="edges",
                    notes=list(notes or []), meta=dict(meta or {}))


# ---------------------------------------------------------------------------------------------
# Cumulative to channels
def channels_from_cumulative(edges_um, cum_percent, *, source="", oversize=False, notes=None):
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


# ---------------------------------------------------------------------------------------------
# Low-level text helpers
_NUM = re.compile(r"^[+-]?(\d+([.]\d*)?|[.]\d+)([eE][+-]?\d+)?$")
_NUM_COMMA = re.compile(r"^[+-]?\d+,\d+([eE][+-]?\d+)?$")
_NUM_THOUSANDS = re.compile(r"^[+-]?\d{1,3}(,\d{3})+([.]\d+)?$")


def _read_text(path):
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


def _rows_from_text(text):
    """Split text into rows of cells: (rows, delimiter, notes)."""
    lines = [ln for ln in text.splitlines()]
    best = None
    for delim in (",", ";", "\t"):
        rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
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
            return [r if (len(r) == n or not r) else [" ".join(r)] for r in ws], "whitespace", []
        return [[ln] for ln in lines], "none", []
    return best[2], best[1], []


def _rows_from_excel(path, sheet=None):
    try:
        import openpyxl
    except ImportError:
        raise ImportError_("reading Excel files needs openpyxl (python -m pip install openpyxl)") from None
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:  # openpyxl raises many types for a bad file
        raise ImportError_(f"{path}: not a readable Excel workbook ({exc})") from None
    names = [ws.title for ws in wb.worksheets]
    if sheet is None:
        ws = wb.worksheets[0]
        note = [f"read sheet {ws.title!r} (the first of {len(names)}: {names})"] if len(names) > 1 else []
    else:
        if sheet not in names:
            raise ImportError_(f"{path}: no sheet {sheet!r}; sheets are {names}")
        ws, note = wb[sheet], [f"read sheet {sheet!r}"]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows, note


def read_rows(path, sheet=None):
    """Rows of cells from a CSV/TSV/text or Excel file, and notes on how it was split."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        rows, notes = _rows_from_excel(path, sheet)
        return rows, "excel", notes
    if ext == ".xls":
        raise ImportError_(f"{path}: old .xls workbooks are not read; save it as .xlsx or .csv")
    text = _read_text(path)
    rows, delim, notes = _rows_from_text(text)
    return rows, delim, notes


def _numeric_block(rows, delim, path=""):
    """The longest run of consecutive rows with at least one numeric cell and no text cell
    (blank cells allowed). Returns (start, stop, values, notes); refuses a column that mixes
    decimal commas with decimal points."""
    parsed = []
    for r in rows:
        vals, kinds, ok, any_num = [], [], True, False
        for c in r:
            if c is None or (isinstance(c, str) and not c.strip()):
                vals.append(None)
                kinds.append(None)
                continue
            v, kd = _cell_number(c, delim)
            if v is None:
                ok = False
                break
            any_num = True
            vals.append(v)
            kinds.append(kd)
        parsed.append((ok and any_num, vals, kinds))
    best = (0, 0)
    i = 0
    while i < len(parsed):
        if parsed[i][0]:
            j = i
            while j < len(parsed) and (parsed[j][0] or _blank(rows[j])):
                j += 1
            while j > i and _blank(rows[j - 1]):
                j -= 1
            if j - i > best[1] - best[0]:
                best = (i, j)
            i = j
        else:
            i += 1
    s, e = best
    if e - s == 0:
        return None
    vals = [parsed[k][1] for k in range(s, e) if parsed[k][0]]
    per_col = {}
    for k in range(s, e):
        if parsed[k][0]:
            for c, kd in enumerate(parsed[k][2]):
                if kd:
                    per_col.setdefault(c, set()).add(kd)
    notes = []
    for c, kinds in sorted(per_col.items()):
        if "dcomma" in kinds and "point" in kinds:
            raise ImportError_(f"{path}: column {c + 1} mixes decimal commas and decimal points; "
                               "make the file use one of them")
    if any("dcomma" in k for k in per_col.values()):
        notes.append("read decimal commas")
    if any("thousands" in k for k in per_col.values()):
        notes.append("read commas between groups of three digits as thousands separators (1,180 = 1180)")
    return s, e, vals, notes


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


def _has(h, *words):
    return any(w in h for w in words)


# ---------------------------------------------------------------------------------------------
# Generic tables
def _classify(header):
    h = header.lower().replace("μ", "µ").strip()
    if not h:
        return None
    if re.match(r"^(channel|class|bin|row|sample|line)?\s*(no\.?|nr\.?|number|#|index|id)$", h):
        return "index"
    if _has(h, "log"):
        if _has(h, "q", "dlog", "/log", "per log"):
            return "dlog"
    if _has(h, "mesh", "sieve", "aperture", "opening", "retained on"):
        return "sieve"
    if _has(h, "cum", "passing", "undersize", "finer", "oversize", "<", ">", "q3(", "q0("):
        return "cum_over" if _has(h, "oversize", ">", "coarser") else "cum"
    if _has(h, "lower", "from", "min"):
        if _has(h, "size", "diam", "channel", "bin", "µm", "um", "micron", "x"):
            return "lower"
    if _has(h, "upper", " to", "to ", "max"):
        if _has(h, "size", "diam", "channel", "bin", "µm", "um", "micron", "x"):
            return "upper"
    if _has(h, "diff", "%", "frequency", "fraction", "share", "q3", "q0", "volume", "number",
            "count", "amount", "in class", "weight", "mass", "wt"):
        if not _has(h, "diam", "size"):
            return "diff"
    if _has(h, "size", "diam", "particle", "channel", "bin", "µm", "um", "micron", "ecd", "feret") or h in ("x", "d"):
        return "size"
    return None


def _basis_from(header):
    h = header.lower()
    if _has(h, "number", "count", "num", "q0"):
        return "number"
    if _has(h, "vol", "mass", "weight", "wt", "q3"):
        return "volume"
    return None


def _header_row(rows, start):
    """The nearest non-blank row above the numeric block, if it holds text cells."""
    k = start - 1
    while k >= 0 and _blank(rows[k]):
        k -= 1
    if k < 0:
        return None, None
    cells = ["" if c is None else str(c).strip() for c in rows[k]]
    if not any(c and _cell_number(c, ";")[0] is None for c in cells):
        return None, None
    return k, cells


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
    start, stop, vals, num_notes = blk
    if stop - start < 2:
        raise ImportError_(f"{path}: only one numeric row; expected a table of size channels")
    if start > 0:
        notes.append(f"skipped {start} line(s) above the numbers (header and notes)")
    tail = sum(1 for r in rows[stop:] if not _blank(r))
    if tail:
        notes.append(f"ignored {tail} non-blank line(s) below the numbers (summary block)")
    notes += num_notes
    ncol = max(len(v) for v in vals)
    data = np.full((len(vals), ncol), np.nan)
    for i, v in enumerate(vals):
        data[i, :len(v)] = [np.nan if x is None else x for x in v]
    hrow, header = _header_row(rows, start)
    if hrow is not None:
        nhead = max((i + 1 for i, h in enumerate(header) if h), default=0)
        for i, v in enumerate(vals):
            extra = [j for j, x in enumerate(v) if x is not None and j >= nhead]
            if extra:
                raise ImportError_(f"{path}: data row {i + 1} below the header has a value in column "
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
                    raise ImportError_(f"{path}: no column headed {which!r}; headers are {header[:ncol]}")
                idx = matches[0]
            if not 0 <= idx < ncol:
                raise ImportError_(f"{path}: column {which!r} is outside the table ({ncol} columns)")
            roles[role] = idx
        notes.append("columns as given: " + ", ".join(f"{k} = {header[v] or v}" for k, v in roles.items()))
    else:
        for i, h in enumerate(header[:ncol]):
            r = _classify(h)
            if r == "dlog":
                raise ImportError_(f"{path}: column {h!r} is a differential per log size (q/log x); "
                                   "export the differential percent per channel instead")
            if r == "sieve":
                raise ImportError_(f"{path}: column {h!r} looks like a sieve analysis; read it with format='sieve'")
            if r == "index":
                notes.append(f"column {h!r} is a row or channel number; not used")
                continue
            if r and r not in roles:
                roles[r] = i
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
            notes.append("columns found from the header: "
                         + ", ".join(f"{k} = {header[v]!r}" for k, v in sorted(roles.items(), key=lambda kv: kv[1])))
    size_col = roles.get("size", roles.get("lower", roles.get("upper")))
    if size_col is None:
        raise ImportError_(f"{path}: no size column found in headers {header[:ncol]}; "
                           "name it with columns={'size': ...}")
    has_amount = any(k in roles for k in ("cum", "cum_over", "diff"))
    if not has_amount:
        raise ImportError_(f"{path}: no percentage column (differential or cumulative) found in "
                           f"headers {header[:ncol]}; name it with columns={{'diff': ...}} or {{'cum': ...}}")
    # units
    unit = None
    for k in ("size", "lower", "upper"):
        if k in roles:
            unit = _unit_factor(header[roles[k]])
            if unit is not None:
                break
    if unit is None:
        unit = 1.0
        notes.append("the size column names no unit; taken as microns")
    elif unit != 1.0:
        notes.append(f"sizes converted to microns (x {unit:g})")
    # basis
    if basis is None:
        for k in ("diff", "cum", "cum_over"):
            if k in roles:
                basis = _basis_from(header[roles[k]])
                if basis:
                    notes.append(f"basis {basis}, from the header {header[roles[k]]!r}")
                    break
    elif basis not in ("volume", "number"):
        raise ImportError_(f"basis must be 'volume' or 'number', not {basis!r}")
    else:
        notes.append(f"basis {basis}, as given")
    if basis is None:
        raise ImportError_(f"{path}: the headers do not say whether the percentages are by volume or by "
                           "number; give basis='volume' (laser diffraction default) or basis='number'")

    def col(k):
        return data[:, roles[k]] * (unit if k in ("size", "lower", "upper") else 1.0)

    meta = dict(meta or {})
    # explicit edges
    if "lower" in roles and "upper" in roles:
        lo, hi = col("lower"), col("upper")
        if "diff" in roles:
            q = col("diff")
        else:
            raise ImportError_(f"{path}: lower and upper edges need a differential column")
        ok = np.isfinite(lo) & np.isfinite(hi) & np.isfinite(q)
        _sum_note(q[ok], notes)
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
        return from_edges(lo, hi, q, basis, source=path, format=format_name, notes=notes, meta=meta)
    # differential only
    q = col("diff")
    ok = np.isfinite(sz) & np.isfinite(q)
    sz, q = sz[ok], q[ok]
    if np.any(q < 0):
        raise ImportError_(f"{path}: a negative percentage ({q.min():g}) in the differential column")
    _sum_note(q, notes)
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


def _sum_note(q, notes):
    """Say how a differential column was scaled: fractions of 1, or percent not summing to 100."""
    t = float(np.sum(q))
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
        raise ImportError_(f"{path}: PSD1 line {lines[k]!r} does not give the row count") from None
    if len(parts) > 4 and parts[4] != "U":
        raise ImportError_(f"{path}: PSD1 line says {parts[4]!r}; only cumulative undersize ('U') is read")
    rows = []
    for j, line in enumerate(lines[k + 1:k + 1 + n_rows], k + 2):
        f = line.split(":")
        try:
            rows.append([float(x) for x in f[:3]])
        except (ValueError, IndexError):
            raise ImportError_(f"{path}, line {j}: not 'diameter : cumulative : differential': {line!r}") from None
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
    lo, hi, q = channels_from_cumulative(d, Q, source=path, notes=notes)
    _check_diff_alignment(d, Q, diff, notes)
    meta = {"measured": head.get("DATE", ""), "sample id": head.get("S ID", ""),
            "refractive index": head.get("OP1", ""), "software": head.get("PROG", ""), **bmeta}
    return from_edges(lo, hi, q, b, source=path, format="sald_dat", notes=notes, meta=meta)


def read_sald_csv(path, *, basis=None) -> SizeData:
    text = _read_text(path)
    rows = list(csv.reader(io.StringIO(text)))
    k = next((i for i, r in enumerate(rows) if [c.strip() for c in r[:3]] == ["Diam", "Cum%", "Diff%"]), None)
    if k is None:
        raise ImportError_(f"{path}: not a WingSALD export (no \"Diam\",\"Cum%\",\"Diff%\" table)")
    meta = {}
    for r in rows[:k]:
        if len(r) >= 2 and r[0].strip() in ("File Name", "Sample ID", "Meas Date", "Ref Index", "Median D", "Meas Unit"):
            meta[r[0].strip()] = r[1].strip()
    data = []
    for j, r in enumerate(rows[k + 1:], k + 2):
        if not r or not any(c.strip() for c in r):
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
    lo, hi, q = channels_from_cumulative(a[pos, 0], a[pos, 1], source=path, notes=notes)
    _check_diff_alignment(a[pos, 0], a[pos, 1], a[pos, 2], notes)
    meta.update(bmeta)
    return from_edges(lo, hi, q, b, source=path, format="sald_csv", notes=notes, meta=meta)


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
        raise ImportError_(f"mesh {mesh!r} is not an ASTM E11 sieve number "
                           f"({', '.join(str(k) for k in ASTM_E11_UM)}); give the opening in um")
    return float(ASTM_E11_UM[m])


_CUT = re.compile(r"^\s*(?:(-)\s*(\d+(?:\.\d+)?)\s*)?(?:/?\s*(\+)\s*(\d+(?:\.\d+)?)\s*)?$")
_PAN = ("pan", "fines", "bottom", "receiver")


def _parse_cut_label(label, to_um):
    """'-a/+b' -> (lower, upper) = (to_um(b), to_um(a)); '+b' -> (to_um(b), None);
    '-a' -> (None, to_um(a)) (the pan below a)."""
    s = str(label).strip().lower().replace(" ", "")
    m = _CUT.match(s)
    if not m or not (m.group(2) or m.group(4)):
        raise ImportError_(f"sieve label {label!r}: expected '-a/+b', '+b', '-a' or 'pan'")
    upper = to_um(float(m.group(2))) if m.group(2) else None
    lower = to_um(float(m.group(4))) if m.group(4) else None
    if upper is not None and lower is not None and not lower < upper:
        raise ImportError_(f"sieve label {label!r}: the '+' sieve must be finer than the '-' sieve")
    return lower, upper


def _sieve_units(header, mesh, src, notes):
    """(function number -> um, description) for the sieve column, from `mesh` or its header."""
    h = (header or "").lower()
    if mesh is True:
        notes.append("sieve column read as ASTM E11 mesh numbers (mesh=True)")
        return mesh_to_um, "mesh"
    unit = _unit_factor(h)
    if mesh is None and re.search(r"mesh|\bno\b\.?|number|#|astm|designation", h):
        notes.append(f"sieve column {header!r}: ASTM E11 mesh numbers")
        return mesh_to_um, "mesh"
    if unit is not None:
        if unit != 1.0:
            notes.append(f"sieve openings converted to um (x {unit:g}, from {header!r})")
        return (lambda x, f=unit: x * f), "um"
    if mesh is False:
        notes.append("sieve column read as openings in um (mesh=False; the header names no unit)")
        return (lambda x: x), "um"
    if re.search(r"opening|aperture", h):
        notes.append(f"sieve column {header!r} names no unit; openings taken as um")
        return (lambda x: x), "um"
    raise ImportError_(f"{src}: the sieve column {header!r} says neither 'mesh' nor a unit (um, mm); "
                       "name it (for example 'Mesh' or 'Opening (um)') or pass mesh=True or mesh=False")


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
    turned into the amount on each sieve. Several retained columns must agree (in proportion), or
    the reader refuses; weight_column (header text or 0-based index) chooses one."""
    notes = []
    src = path or "<rows>"
    header = []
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
        body_rows = []
        for r in raw[(hdr_i + 1) if hdr_i is not None else 0:]:
            if _blank(r):
                if body_rows:
                    break
                continue
            first = r[0]
            fs = "" if first is None else str(first).strip()
            num_cells = [_cell_number(c, delim)[0] for c in r[1:]]
            is_row = any(v is not None for v in num_cells) and (
                _cell_number(fs, delim)[0] is not None or fs.lower() in _PAN or re.match(r"^[+-]\s*\d", fs))
            if not is_row:
                if body_rows:
                    break
                continue
            body_rows.append([fs] + num_cells)
        if not body_rows:
            raise ImportError_(f"{path}: no rows of 'sieve, amount retained' found")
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
            else:
                m = [j for j, h in enumerate(header) if h.lower() == str(weight_column).strip().lower()]
                if not m:
                    raise ImportError_(f"{path}: no column headed {weight_column!r}; headers are {header}")
                pick = m[0]
            kind = _weight_role(header[pick]) or "retained"
            cols = [pick]
        else:
            kind = next((k for k in ("retained", "cum_retained", "passing") if k in roles), None)
            if kind is None:
                raise ImportError_(f"{path}: no column of weight retained, cumulative retained or passing "
                                   f"among {header[1:]}; name it (for example 'Retained (g)')")
            cols = roles[kind]
        vals = np.array([[r[j] if j < len(r) and r[j] is not None else np.nan for j in cols]
                         for r in body_rows], float)
        if len(cols) > 1:
            a = vals[:, 0]
            for k in range(1, len(cols)):
                b = vals[:, k]
                ok = np.isfinite(a) & np.isfinite(b)
                if not (ok.any() and np.allclose(a[ok] / a[ok].sum(), b[ok] / b[ok].sum(), rtol=1e-3, atol=1e-6)):
                    raise ImportError_(f"{path}: columns {header[cols[0]]!r} and {header[cols[k]]!r} disagree; "
                                       "choose one with weight_column=")
            notes.append(f"columns {[header[c] for c in cols]} agree; used {header[cols[0]]!r}")
        labels = [r[0] for r in body_rows]
        amount = vals[:, 0]
        notes.append(f"amount column {header[cols[0]]!r} read as "
                     + {"retained": "the amount retained on each sieve",
                        "cum_retained": "cumulative percent retained",
                        "passing": "percent passing"}[kind])
        sieve_header = header[0]
    else:
        labels = [str(r[0]).strip() if not isinstance(r[0], (int, float)) else r[0] for r in rows]
        amount = np.array([float(r[1]) for r in rows], float)
        kind = "retained"
        sieve_header = ""
        if mesh is None:
            mesh = False
    to_um, _ = _sieve_units(sieve_header, mesh, src, notes)
    # classify the rows
    plain, cuts, pans = [], [], []
    for lab, w in zip(labels, amount):
        if not math.isfinite(w) or w < 0:
            raise ImportError_(f"{src}: amount {w!r} on {lab!r} must be a non-negative number")
        s_ = str(lab).strip().lower()
        if s_ in _PAN:
            pans.append(w)
            continue
        v = float(lab) if isinstance(lab, (int, float)) else _cell_number(s_, ";")[0]
        if v is not None and not s_.startswith(("+", "-")):
            if v == 0:
                pans.append(w)
            else:
                plain.append((to_um(v), w, str(lab)))
        else:
            cuts.append((*_parse_cut_label(lab, to_um), w, str(lab)))
    if plain and cuts:
        raise ImportError_(f"{src}: mix of sieve sizes and cut labels ('-a/+b'); use one or the other "
                           "('pan' goes with either)")
    if len(pans) > 1:
        raise ImportError_(f"{src}: more than one pan row")
    if kind != "retained" and not plain:
        raise ImportError_(f"{src}: cumulative or passing amounts need one sieve size per row, not cut labels")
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
            classes.append((op, ops[i - 1][0] if i > 0 else None, w, f"on {lab}"))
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
    sd.meta["classes"] = ", ".join(f"{c[3]} {c[2]:g}" for c in classes)
    return sd


# ---------------------------------------------------------------------------------------------
# Measured diameters
def read_diameters(path, *, column=None, sheet=None, unit_um=None) -> SizeData:
    """One diameter per particle. column: header text or 0-based index when the table has more
    than one column. unit_um: microns per value when the header names no unit (e.g. 1.0)."""
    rows, delim, notes = read_rows(path, sheet)
    blk = _numeric_block(rows, delim, path)
    if blk is None:
        raise ImportError_(f"{path}: no numbers found; expected one diameter per line")
    start, stop, vals, num_notes = blk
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
                raise ImportError_(f"{path}: {ncol} columns {header[:ncol]}; say which holds the "
                                   "diameters (column=...)")
            idx = named[0]
            notes.append(f"diameters from column {header[idx]!r}")
    elif isinstance(column, int) and not isinstance(column, bool):
        idx = column
        if not 0 <= idx < ncol:
            raise ImportError_(f"{path}: column {column} is outside the table ({ncol} columns)")
    else:
        m = [i for i, h in enumerate(header) if h.strip().lower() == str(column).strip().lower()]
        if not m:
            raise ImportError_(f"{path}: no column headed {column!r}; headers are {header[:ncol]}")
        idx = m[0]
    d = np.array([v[idx] if idx < len(v) and v[idx] is not None else np.nan for v in vals], float)
    d = d[np.isfinite(d)]
    unit = _unit_factor(header[idx]) if header[idx] else None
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
    tail = sum(1 for r in rows[stop:] if not _blank(r))
    if tail:
        notes.append(f"ignored {tail} non-blank line(s) below the numbers")
    notes += num_notes
    if len(d) == 0 or np.any(d <= 0):
        raise ImportError_(f"{path}: diameters must be positive numbers")
    notes.append("number basis, one row per particle; diameters from 2D images are used as "
                 "sphere diameters")
    return SizeData("diameters", "number", path, "diameters", diameters_um=d, notes=notes)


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


def detect_format(path) -> tuple[str, str]:
    """(format, why). Instrument files by their own markers; tables by their header row."""
    ext = os.path.splitext(path)[1].lower()
    rows, delim, _ = read_rows(path)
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
            return "sieve", f"the header row names a sieve or retained column ({header})"
        if not any(_classify(h) in ("diff", "cum", "cum_over") for h in header if h) \
                and any(_has(h.lower(), "diam", "ecd", "feret") for h in header):
            return "diameters", "a diameter column and no percentage column"
    blk = _numeric_block(rows, delim, path)
    if blk is not None and max(len(v) for v in blk[2]) == 1:
        return "diameters", "one column of numbers"
    return "table", "a table of sizes and percentages"


SUBMICRON_WARN = 0.05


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
    if format == "auto":
        format, why = detect_format(path)
    if format not in FORMATS:
        raise ImportError_(f"unknown format {format!r}; use one of {', '.join(FORMATS)}")
    allowed = {"sald_dat": {"basis"}, "sald_csv": {"basis"}, "ls230": {"basis", "sheet"},
               "table": {"basis", "columns", "sizes", "edge_side", "sheet"},
               "sieve": {"mesh", "pan_lower_um", "sheet", "weight_column"}, "diameters": {"column", "sheet", "unit_um"}}[format]
    opts = {k: v for k, v in options.items() if v is not None}
    bad = set(opts) - allowed
    if bad:
        raise ImportError_(f"options {sorted(bad)} do not apply to format {format!r} (it takes {sorted(allowed)})")
    reader = {"sald_dat": read_sald_dat, "sald_csv": read_sald_csv, "ls230": read_ls230,
              "table": read_table, "sieve": read_sieve, "diameters": read_diameters}[format]
    sd = reader(path, **opts)
    sd.notes.insert(0, f"format {format} ({why})")
    if format in ("sald_dat", "sald_csv", "ls230", "table"):
        _submicron_check(sd)
    return sd
