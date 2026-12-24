"""Build, read, write and check Particula size-distribution files (PSD files, "PDFs").

docs/FANG_LAB_SPEC.md sections 6 to 8. A PSD file is text, one `diameter,proportion` row per
line. Diameters are in simulation units (`unit_um` microns per unit). With
`Use Volume Proportion = False` (what the lab uses) the proportion is a NUMBER fraction. The
program samples the discrete rows (inverse CDF, first row whose cumulative share reaches a uniform
random number); it does not interpolate.

Method (weight fractions to number proportions)
-----------------------------------------------
A powder is a set of cuts (sieve cuts, or extra size classes such as ultrafines).

1. Within a cut, each row j has a number share q_j (sum 1 in the cut):
   - measured diameters ("exact" rows): one row per particle, q_j = 1/n;
   - measured diameters ("binned" rows): one row per non-empty bin at the bin midpoint,
     q_j = particles in bin / n;
   - laser diffraction: one row per size channel; a NUMBER distribution is used as is, a VOLUME
     distribution is converted with q_j proportional to v_j / d_j**3. Each cut's laser
     percentages are normalised to sum 1.
2. The cut's mean particle volume is Vbar_i = sum_j q_j * d_ij**3 (the pi/6 cancels), taken from
   the rows as written, so the file the program samples holds the weight split exactly, binned or
   not.
3. Volume share of cut i: w_i / rho_i (weight fraction over density; densities are all given or
   all left out, then all cuts are taken as equally dense and weight % = volume %).
4. Number share of cut i: N_i proportional to (w_i / rho_i) / Vbar_i.
5. Extra cuts given by a COUNT share f_k (fraction of all particles in the file) keep that share;
   the weight-based cuts share the rest, 1 - sum f_k, by step 4.
6. Row proportion = N_i * q_ij. Proportions are written normalised to sum 1.

Example: two monosized cuts, diameters 1 and 2, equal weight: Vbar = 1 and 8, so the number
proportions are 8:1.

Writing
-------
`write_psd` writes `diameter,proportion` rows with full float precision, LF line ends, no byte
order mark and a final newline, with proportions normalised to sum 1 and zero rows dropped.
Reason: the 1.3 program's normalizePDF skips the LAST array row, and its reader turns the text
after the final newline into a (0, 0) row, so a file that ends with a newline and sums to 1 is
read as written. `read_psd` accepts a UTF-8 byte order mark, blank lines, CRLF and comment lines:
after trimming, a line starting with `-` not followed by a digit or `.` (as the program does).

JSON input for `python -m particula.psd make`
---------------------------------------------
    {
      "unit_um": 45,                     # optional if --unit-um is given (they must agree)
      "rows": "exact",                   # "exact" (default) or "binned"
      "bin_width_um": 2.25,              # binned: edges at multiples of this width, or
      "bin_edges_um": [0, 5, 10, 20],    #   explicit edges (one of the two)
      "cuts": [
        {"name": "-325/+400", "weight_fraction": 0.5,
         "density_g_cm3": 4.5,                     # optional, all cuts or none
         "diameters_um": [41.2, 38.0, 44.7]},      # measured diameters, or
        {"name": "-635", "weight_fraction": 0.5,
         "diameters_file": "fines_um.txt"},        # one diameter per line (relative to the JSON)
        {"name": "laser cut", "weight_fraction": 0.0,
         "laser": {"sizes_um": [10, 7.5, 5], "percent": [20, 50, 30],
                   "basis": "volume"}}             # "volume" (default) or "number"
      ],
      "extras": [                                  # optional size classes without measurements
        {"name": "ultrafines", "diameter_um": 3.0, "count_fraction": 0.24},
        {"name": "dust", "diameter_um": 1.0, "weight_fraction": 0.01}
      ]
    }

Laser `sizes_um` are used as each channel's representative size, one per percentage. If an
export gives channel EDGES (n + 1 values for n channels), pick a size per channel first (for
example the geometric mean of its two edges); a list one longer than `percent` is refused.

Binned rows: bins are [k*w, (k+1)*w) for `bin_width_um` w (k computed once with a 1e-9
tolerance, so 0.3 um at w = 0.1 goes in [0.3, 0.4)), or [e_i, e_i+1) for `bin_edges_um`.
`bin_diameter` "mid" (default) puts the row at the bin midpoint, "mean" at the mean measured
diameter in the bin. Unknown keys anywhere in the JSON are refused, naming them.

Weight fractions of the cuts and weight-based extras must sum to 1 within 0.005 (weights typed
as rounded percentages of several cuts can miss by that much) and are then rescaled to 1; count
fractions of extras must sum to less than 1. A larger miss is an error, never rescaled silently.

Command line (run from Tools/)
------------------------------
    python -m particula.psd make input.json --unit-um 45 --out PDFs/Mix.txt
    python -m particula.psd describe PDFs/Mix.txt --unit-um 45
    python -m particula.psd compare Output1/Results.dat PDFs/Mix.txt --requested 6000
        [--multiplier M] [--offset A] [--volume-proportion]   # the grain's PDF Multiplier,
                                    # PDF Offset and the run's Use Volume Proportion = True
"""
from __future__ import annotations

import argparse
import json
import math
import numbers
import os
import sys
from dataclasses import dataclass, field

import numpy as np

WEIGHT_SUM_TOL = 5e-3


# ---------------------------------------------------------------------------------------------
# The PSD object
@dataclass
class PSD:
    """Rows of (diameter in units, number proportion). Proportions are kept as given."""
    diameters: np.ndarray
    proportions: np.ndarray
    unit_um: float | None = None
    labels: list[str] = field(default_factory=list)   # cut name per row, when built here

    def __post_init__(self):
        self.diameters = np.asarray(self.diameters, dtype=float)
        self.proportions = np.asarray(self.proportions, dtype=float)
        if self.diameters.shape != self.proportions.shape or self.diameters.ndim != 1:
            raise ValueError("diameters and proportions must be 1-D and the same length")
        if np.any(self.diameters <= 0) or np.any(~np.isfinite(self.diameters)):
            raise ValueError("diameters must be positive and finite")
        if np.any(self.proportions < 0) or np.any(~np.isfinite(self.proportions)):
            raise ValueError("proportions must be non-negative and finite")
        if not np.any(self.proportions > 0):
            raise ValueError("no row with a positive proportion")

    @property
    def rows(self) -> list[tuple[float, float]]:
        return list(zip(self.diameters.tolist(), self.proportions.tolist()))

    def normalised(self) -> "PSD":
        keep = self.proportions > 0
        labels = [l for l, k in zip(self.labels, keep) if k] if self.labels else []
        p = self.proportions[keep]
        return PSD(self.diameters[keep], p / p.sum(), self.unit_um, labels)

    def number_fractions(self) -> np.ndarray:
        return self.proportions / self.proportions.sum()

    def volume_fractions(self) -> np.ndarray:
        v = self.proportions * self.diameters ** 3
        return v / v.sum()


# ---------------------------------------------------------------------------------------------
# Building
@dataclass
class Cut:
    """A sieve cut: weight fraction plus measured diameters (um) or a laser distribution.

    laser: dict with sizes_um, percent and basis ("volume" or "number").
    count_fraction: instead of a weight fraction, a fixed share of all particles (extras).
    """
    weight_fraction: float | None = None
    diameters_um: list[float] | None = None
    laser: dict | None = None
    density: float | None = None
    count_fraction: float | None = None
    name: str = ""


def _real(x, what, *, positive=False, nonneg=False) -> float:
    """A finite real number (not bool, not a string), else ValueError naming `what`."""
    if isinstance(x, (bool, np.bool_)) or not isinstance(x, (numbers.Real, np.number)):
        raise ValueError(f"{what} must be a number, not {x!r}")
    v = float(x)
    if not math.isfinite(v):
        raise ValueError(f"{what} must be finite, not {x!r}")
    if positive and v <= 0:
        raise ValueError(f"{what} must be positive, not {x!r}")
    if nonneg and v < 0:
        raise ValueError(f"{what} must not be negative, not {x!r}")
    return v


def _reals(xs, what) -> np.ndarray:
    """A 1-D list or array of numbers (strings refused, even numeric ones)."""
    if isinstance(xs, np.ndarray):
        if xs.dtype.kind not in "iuf":
            raise ValueError(f"{what} must hold numbers")
        return xs.astype(float).ravel() if xs.ndim == 1 else _bad_dim(what)
    if isinstance(xs, (str, bytes)) or not hasattr(xs, "__iter__"):
        raise ValueError(f"{what} must be a list of numbers, not {xs!r}")
    return np.array([_real(x, what) for x in xs], dtype=float)


def _bad_dim(what):
    raise ValueError(f"{what} must be a 1-D list")


def _laser_number_shares(sizes_um, percent, basis="volume"):
    d = _reals(sizes_um, "laser sizes_um")
    v = _reals(percent, "laser percent")
    if d.shape != v.shape or d.ndim != 1 or len(d) == 0:
        raise ValueError("laser sizes_um and percent must be lists of the same length")
    if np.any(d <= 0) or np.any(v < 0):
        raise ValueError("laser sizes must be positive and percentages non-negative")
    if basis == "volume":
        q = v / d ** 3
    elif basis == "number":
        q = v.copy()
    else:
        raise ValueError(f"laser basis must be 'volume' or 'number', not {basis!r}")
    keep = q > 0
    if not keep.any():
        raise ValueError("laser distribution has no positive percentage")
    return d[keep], q[keep] / q[keep].sum()


BIN_TOL = 1e-9   # relative; a diameter within this of an edge counts as on the edge (lower-closed bins)


def _rows_from_bins(d, idx, lo, hi, how):
    """One row per non-empty bin: bins are [lo[k], hi[k]); idx is each particle's bin number."""
    sizes, shares = [], []
    for b in np.unique(idx):
        m = idx == b
        sizes.append((lo[b] + hi[b]) / 2 if how == "mid" else float(d[m].mean()))
        shares.append(m.sum() / len(d))
    return np.array(sizes, dtype=float), np.array(shares, dtype=float)


def _bin_by_width(d, width, how="mid"):
    """Bins [k*w, (k+1)*w). The integer k is computed once, with a small tolerance, so a
    diameter that is a multiple of w in decimal (0.3 at w = 0.1) lands in the bin it starts."""
    k = np.floor(d / width + BIN_TOL).astype(np.int64)
    ks, idx = np.unique(k, return_inverse=True)
    return _rows_from_bins(d, idx, ks * width, (ks + 1) * width, how)


def _bin_by_edges(d, edges, how="mid"):
    e = _reals(edges, "bin_edges_um")
    if len(e) < 2 or np.any(np.diff(e) <= 0):
        raise ValueError("bin_edges_um must hold at least two increasing values")
    tol = BIN_TOL * max(abs(e[0]), abs(e[-1]))
    if d.min() < e[0] - tol or d.max() > e[-1] + tol:
        raise ValueError(f"diameters {d.min():g}..{d.max():g} um fall outside bin edges "
                         f"{e[0]:g}..{e[-1]:g} um")
    idx = np.clip(np.searchsorted(e, d + tol, side="right") - 1, 0, len(e) - 2)
    return _rows_from_bins(d, idx, e[:-1], e[1:], how)


def from_cuts(cuts: list[Cut], unit_um: float, *, rows: str = "exact",
              bin_width_um: float | None = None, bin_edges_um=None,
              bin_diameter: str = "mid") -> PSD:
    """Build a PSD from cuts (see the module docstring for the method).

    rows: "exact" (one row per measured particle) or "binned" (applies to measured cuts only;
    laser cuts and extras are already one row per size). bin_diameter: "mid" (bin midpoint) or
    "mean" (mean measured diameter in the bin).
    """
    if unit_um is None:
        raise ValueError("unit_um must be a positive number of microns per simulation unit")
    unit_um = _real(unit_um, "unit_um", positive=True)
    if rows not in ("exact", "binned"):
        raise ValueError(f"rows must be 'exact' or 'binned', not {rows!r}")
    if bin_diameter not in ("mid", "mean"):
        raise ValueError(f"bin_diameter must be 'mid' or 'mean', not {bin_diameter!r}")
    if rows == "binned" and (bin_width_um is None) == (bin_edges_um is None):
        raise ValueError("binned rows need exactly one of bin_width_um or bin_edges_um")
    if rows == "exact" and (bin_width_um is not None or bin_edges_um is not None):
        raise ValueError("bin_width_um / bin_edges_um given but rows is 'exact'")
    if bin_width_um is not None:
        bin_width_um = _real(bin_width_um, "bin_width_um", positive=True)
    if not cuts:
        raise ValueError("no cuts")
    for c in cuts:
        if c.weight_fraction is not None:
            c.weight_fraction = _real(c.weight_fraction, f"cut {c.name!r} weight_fraction", nonneg=True)
        if c.count_fraction is not None:
            c.count_fraction = _real(c.count_fraction, f"cut {c.name!r} count_fraction", nonneg=True)
        if c.density is not None:
            c.density = _real(c.density, f"cut {c.name!r} density", positive=True)

    dens = [c.density for c in cuts if c.count_fraction is None]
    if any(x is not None for x in dens) and any(x is None for x in dens):
        raise ValueError("give a density for every weight-based cut or for none")

    per_cut = []   # (cut, sizes_um, q)
    for c in cuts:
        sources = [c.diameters_um is not None, c.laser is not None]
        if sum(sources) != 1:
            raise ValueError(f"cut {c.name!r}: give diameters_um or laser, not both or neither")
        if (c.weight_fraction is None) == (c.count_fraction is None):
            raise ValueError(f"cut {c.name!r}: give weight_fraction or count_fraction")
        if c.laser is not None:
            if not isinstance(c.laser, dict):
                raise ValueError(f"cut {c.name!r}: laser must be an object")
            bad = set(c.laser) - {"sizes_um", "percent", "basis"}
            if bad or "sizes_um" not in c.laser or "percent" not in c.laser:
                raise ValueError(f"cut {c.name!r}: laser needs sizes_um and percent "
                                 f"(optional basis); unknown keys {sorted(bad)}")
            s, q = _laser_number_shares(c.laser["sizes_um"], c.laser["percent"],
                                        c.laser.get("basis", "volume"))
        else:
            d = _reals(c.diameters_um, f"cut {c.name!r} diameters")
            if len(d) == 0 or np.any(d <= 0):
                raise ValueError(f"cut {c.name!r}: diameters must be a non-empty list of positive numbers")
            if rows == "binned" and len(d) > 1:
                s, q = (_bin_by_width(d, bin_width_um, bin_diameter) if bin_width_um is not None
                        else _bin_by_edges(d, bin_edges_um, bin_diameter))
            else:
                s, q = d, np.full(len(d), 1.0 / len(d))
        per_cut.append((c, s, q))

    wsum = sum(c.weight_fraction for c in cuts if c.weight_fraction is not None)
    fsum = sum(c.count_fraction for c in cuts if c.count_fraction is not None)
    has_w = any(c.weight_fraction is not None for c in cuts)
    if has_w and abs(wsum - 1) > WEIGHT_SUM_TOL:
        raise ValueError(f"weight fractions sum to {wsum:.6g}, not 1")
    bad_counts = (fsum >= 1) if has_w else (abs(fsum - 1) > WEIGHT_SUM_TOL)
    if bad_counts:
        raise ValueError(f"count fractions sum to {fsum:.6g}; they must be below 1 "
                         "(or sum to 1 when no cut has a weight fraction)")

    # number share of each weight-based cut: (w / rho) / Vbar, scaled to 1 - fsum
    raw = []
    for c, s, q in per_cut:
        if c.weight_fraction is None:
            raw.append(None)
            continue
        vbar = float(np.sum(q * s ** 3))
        rho = c.density if c.density is not None else 1.0
        raw.append((c.weight_fraction / rho) / vbar)
    tot = sum(r for r in raw if r is not None)
    d_all, p_all, labels = [], [], []
    for (c, s, q), r in zip(per_cut, raw):
        share = c.count_fraction if r is None else (r / tot * (1 - fsum) if tot > 0 else 0.0)
        d_all.append(s / unit_um)
        p_all.append(q * share)
        labels += [c.name] * len(s)
    psd = PSD(np.concatenate(d_all), np.concatenate(p_all), unit_um, labels)
    return psd


def from_laser(sizes_um, percent, unit_um: float, *, basis: str = "volume") -> PSD:
    """A single powder from a laser-diffraction distribution (sizes in um, % per channel)."""
    return from_cuts([Cut(weight_fraction=1.0, laser={"sizes_um": sizes_um, "percent": percent,
                                                      "basis": basis}, name="laser")], unit_um)


def from_json(spec: dict, unit_um: float | None = None, base_dir: str = ".") -> PSD:
    """Build a PSD from the JSON input described in the module docstring."""
    if not isinstance(spec, dict):
        raise ValueError("the JSON input must be an object with a 'cuts' list")
    known_top = {"unit_um", "rows", "bin_width_um", "bin_edges_um", "bin_diameter", "cuts", "extras"}
    bad = set(spec) - known_top
    if bad:
        raise ValueError(f"unknown top-level keys {sorted(bad)}; allowed: {sorted(known_top)}")
    for key in ("cuts", "extras"):
        if not isinstance(spec.get(key, []), list) or not all(isinstance(x, dict) for x in spec.get(key, [])):
            raise ValueError(f"{key} must be a list of objects")
    u = spec.get("unit_um")
    if u is not None:
        u = _real(u, "unit_um", positive=True)
    if unit_um is not None and u is not None and abs(float(u) - unit_um) > 1e-12 * unit_um:
        raise ValueError(f"unit_um is {u} in the JSON but {unit_um} on the command line")
    unit = unit_um if unit_um is not None else u
    if unit is None:
        raise ValueError("unit_um is missing (JSON key unit_um or --unit-um)")
    known_cut = {"name", "weight_fraction", "density_g_cm3", "diameters_um", "diameters_file", "laser"}
    known_extra = {"name", "diameter_um", "weight_fraction", "count_fraction", "density_g_cm3"}
    cuts = []
    for i, c in enumerate(spec.get("cuts", [])):
        bad = set(c) - known_cut
        if bad:
            raise ValueError(f"cut {i + 1}: unknown keys {sorted(bad)}")
        d = c.get("diameters_um")
        if "diameters_file" in c:
            if d is not None:
                raise ValueError(f"cut {i + 1}: give diameters_um or diameters_file, not both")
            d = read_diameters(os.path.join(base_dir, c["diameters_file"]))
        cuts.append(Cut(weight_fraction=c.get("weight_fraction"), diameters_um=d,
                        laser=c.get("laser"), density=c.get("density_g_cm3"),
                        name=c.get("name", f"cut {i + 1}")))
    for i, e in enumerate(spec.get("extras", [])):
        bad = set(e) - known_extra
        if bad:
            raise ValueError(f"extra {i + 1}: unknown keys {sorted(bad)}")
        if "diameter_um" not in e:
            raise ValueError(f"extra {i + 1}: diameter_um is missing")
        cuts.append(Cut(weight_fraction=e.get("weight_fraction"), count_fraction=e.get("count_fraction"),
                        diameters_um=[_real(e["diameter_um"], f"extra {i + 1} diameter_um")], density=e.get("density_g_cm3"),
                        name=e.get("name", f"extra {i + 1}")))
    return from_cuts(cuts, float(unit), rows=spec.get("rows", "exact"),
                     bin_width_um=spec.get("bin_width_um"), bin_edges_um=spec.get("bin_edges_um"),
                     bin_diameter=spec.get("bin_diameter", "mid"))


# ---------------------------------------------------------------------------------------------
# Reading and writing
def _lines(path):
    """The file's lines, split on newline only, as the program splits them."""
    from .params import split_lines
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return split_lines(fh.read())


def read_psd(path: str, unit_um: float | None = None) -> PSD:
    """Read a PSD file the way the program does, with the lab build's additions.

    A byte order mark, CRLF and blank (or whitespace-only) lines are accepted. Each line is
    trimmed first, as in the program, so an indented " - note" is a comment too. Numbers must be plain decimals: no `_`, nan or inf. A row with proportion exactly 0
    is legal whatever its diameter and is dropped (the files shipped with 1.3 pad their tables
    with `0,0` and `-0.01,0` rows). A negative proportion, or a diameter <= 0 with a positive
    proportion, is an error. A line starting with `-` is a comment unless a digit or `.` follows;
    then it is a row under the same rules. Every error names the file and line number."""
    d, p = [], []
    for n, line in enumerate(_lines(path), 1):
        line = line.strip()
        if not line:
            continue
        if line.startswith("-") and not (len(line) > 1 and (line[1].isdigit() or line[1] == ".")):
            continue
        where = f"{path}, line {n}"
        parts = line.split(",")
        try:
            if len(parts) != 2:
                raise ValueError
            dv, pv = (_parse_number(x) for x in parts)
        except ValueError:
            raise ValueError(f"{where}: not a 'diameter,proportion' row: {line!r}") from None
        if pv < 0:
            raise ValueError(f"{where}: proportion must not be negative: {line!r}")
        if pv == 0:
            continue
        if dv <= 0:
            raise ValueError(f"{where}: diameter must be positive: {line!r}")
        d.append(dv)
        p.append(pv)
    if not d:
        raise ValueError(f"{path}: no row with a positive proportion")
    return PSD(np.array(d), np.array(p), unit_um)


def _parse_number(text: str) -> float:
    """float() restricted to what .NET float.Parse(InvariantCulture) also reads."""
    t = text.strip()
    if "_" in t:
        raise ValueError(text)
    v = float(t)
    if not math.isfinite(v):
        raise ValueError(text)
    return v


def write_psd(path: str, psd: PSD | list) -> str:
    """Write a PSD file (normalised, zero rows dropped, LF, final newline, no BOM)."""
    if not isinstance(psd, PSD):
        rows = list(psd)
        psd = PSD(np.array([r[0] for r in rows]), np.array([r[1] for r in rows]))
    q = psd.normalised()
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for d, p in zip(q.diameters.tolist(), q.proportions.tolist()):
            fh.write(f"{d!r},{p!r}\n")
    return path


def read_diameters(path: str) -> list[float]:
    """One diameter per line (first comma/whitespace field); blank and `#` lines skipped."""
    out = []
    for n, line in enumerate(_lines(path), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        try:
            out.append(float(s.replace(",", " ").split()[0]))
        except ValueError:
            raise ValueError(f"{path}, line {n}: not a number: {line!r}") from None
    return out


# ---------------------------------------------------------------------------------------------
# Describing
def _quantile(d, w, f):
    """Smallest diameter whose cumulative share (ascending size) reaches f.

    The same discrete rule the program uses to sample rows."""
    order = np.argsort(d, kind="stable")
    c = np.cumsum(w[order]) / w.sum()
    i = int(np.searchsorted(c, f - 1e-12, side="left"))
    return float(d[order][min(i, len(d) - 1)])


def describe(psd: PSD, unit_um: float | None = None) -> dict:
    """Number- and volume-weighted d10/d50/d90, min and max, in units (and um if unit known)."""
    u = unit_um if unit_um is not None else psd.unit_um
    q = psd.normalised()
    d, n = q.diameters, q.proportions
    v = n * d ** 3
    out = {"rows": int(len(psd.diameters)), "rows_positive": int(len(d)),
           "min": float(d.min()), "max": float(d.max())}
    for tag, w in (("number", n), ("volume", v)):
        for f in (10, 50, 90):
            out[f"d{f}_{tag}"] = _quantile(d, w, f / 100)
    out["mean_number"] = float(np.sum(n * d))
    out["unit_um"] = u
    if u:
        for k in list(out):
            if k.startswith(("d1", "d5", "d9", "min", "max", "mean")):
                out[k + "_um"] = out[k] * u
    return out


def container_diameter(psd: PSD, n_across: float = 3) -> float:
    """Container inner diameter (units) that fits n_across of the coarsest particles."""
    return float(n_across * psd.normalised().diameters.max())


# ---------------------------------------------------------------------------------------------
# Comparing a pack with its PSD
def read_results_diameters(path: str) -> np.ndarray:
    """ScaleX (sphere diameter) of every grain in a Results.dat."""
    lines = [l for l in _lines(path) if l.strip()]
    if not lines:
        raise ValueError(f"{path}: empty file, no header line")
    head = lines[0].split()
    if "ScaleX" not in head:
        raise ValueError(f"{path}: no ScaleX column in header")
    k = head.index("ScaleX")
    out = []
    for n, l in enumerate(lines[1:], 2):
        f = l.split()
        try:
            out.append(float(f[k]))
        except (IndexError, ValueError):
            raise ValueError(f"{path}: grain row {n} (non-blank lines) has no readable ScaleX: {l!r}") from None
    return np.array(out, dtype=float)


def size_class_edges(psd: PSD, max_classes: int = 12) -> np.ndarray:
    """Class edges: one class per distinct diameter when there are at most max_classes of them
    (edges at geometric midpoints), otherwise max_classes log-spaced classes."""
    if isinstance(max_classes, bool) or not isinstance(max_classes, (int, np.integer)) or max_classes < 1:
        raise ValueError(f"max_classes must be a whole number of at least 1, not {max_classes!r}")
    d = np.unique(psd.normalised().diameters)
    if len(d) <= max_classes:
        mids = np.sqrt(d[:-1] * d[1:])
        return np.concatenate([[0.0], mids, [np.inf]])
    e = np.geomspace(d[0], d[-1], max_classes + 1)
    e[0], e[-1] = 0.0, np.inf
    return e


def sampled_rows(psd: PSD, *, multiplier: float = 1.0, offset: float = 0.0,
                 volume_proportion: bool = False) -> PSD:
    """The rows the program samples for one grain group, as number shares.

    The program (Distribution.cs) normalises the file's proportions; with
    `Use Volume Proportion = True` it reads them as volume shares and converts them to number
    shares, p_j / d_j**3 renormalised, using the diameters as written in the file; then it
    multiplies every diameter by `PDF Multiplier` and adds `PDF Offset`, in that order. So the
    conversion does not see the multiplier or the offset.
    """
    multiplier = _real(multiplier, "multiplier", positive=True)
    offset = _real(offset, "offset")
    q = psd.normalised()
    share = q.proportions
    if volume_proportion:
        share = share / q.diameters ** 3
        share = share / share.sum()
    d = q.diameters * multiplier + offset
    if np.any(d <= 0):
        raise ValueError(f"PDF Offset {offset:g} makes a diameter {d.min():g} (0 or less)")
    return PSD(d, share, q.unit_um)


def compare_pack(saved_diameters, psd: PSD, requested: int, *, edges=None,
                 max_classes: int = 12, multiplier: float = 1.0, offset: float = 0.0,
                 volume_proportion: bool = False, disappeared: int | None = 0) -> dict:
    """Expected and saved grain counts by size class.

    disappeared: grains the program hid with `Disappear At Bottom` (RunInfo.json
    `disappeared_grains`); they are accounted for, not lost: lost = requested - saved -
    disappeared, and the expected counts are for the requested - disappeared grains that stay.
    disappeared=None: the hidden count is not known for this pack (a poured file; RunInfo.json
    counts the final one): lost is None and "missing" (requested - saved) is lost or hidden.
    lost is never negative: more saved than requested - disappeared gives lost None too.

    expected = requested * number share of the class; sd = sqrt(requested * P * (1 - P)), the
    sampling spread of the class count under random deposition (multinomial draw of `requested`
    grains); shortfall = expected - saved; z = shortfall / sd. A class whose z is well above 2 to
    3 lost more grains than sampling explains. multiplier, offset: the grain's `PDF Multiplier`
    and `PDF Offset`; volume_proportion: `Use Volume Proportion` (see sampled_rows). Only one
    grain group is compared: with several groups or beds, pass each group's saved grains.
    saved_diameters: array, or the path of a Results.dat.
    """
    if isinstance(saved_diameters, (str, os.PathLike)):
        saved_diameters = read_results_diameters(saved_diameters)
    s = _reals(saved_diameters, "saved diameters")
    requested = int(_real(requested, "requested", positive=True))
    known = disappeared is not None
    disappeared = 0 if disappeared is None else disappeared
    if isinstance(disappeared, bool) or not isinstance(disappeared, (int, np.integer)) or not 0 <= disappeared <= requested:
        raise ValueError(f"disappeared must be a whole number from 0 to requested ({requested}), "
                         f"not {disappeared}")
    kept = requested - int(disappeared)
    if isinstance(max_classes, bool) or not isinstance(max_classes, (int, np.integer)) or max_classes < 1:
        raise ValueError(f"max_classes must be a whole number of at least 1, not {max_classes!r}")
    scaled = sampled_rows(psd, multiplier=multiplier, offset=offset,
                          volume_proportion=volume_proportion)
    d = scaled.diameters
    e = np.asarray(edges, dtype=float) if edges is not None else size_class_edges(scaled, max_classes)
    cls_psd = np.clip(np.searchsorted(e, d, side="right") - 1, 0, len(e) - 2)
    cls_saved = np.clip(np.searchsorted(e, s, side="right") - 1, 0, len(e) - 2)
    ud = np.unique(d)
    near = np.abs(s[:, None] / ud[None, :] - 1).min(axis=1) if len(s) else np.array([])
    table = []
    for k in range(len(e) - 1):
        P = float(scaled.proportions[cls_psd == k].sum())
        n_saved = int(np.sum(cls_saved == k))
        if P == 0 and n_saved == 0:
            continue
        exp = kept * P
        sd = math.sqrt(kept * P * (1 - P))
        table.append({"lo": float(e[k]), "hi": float(e[k + 1]),
                      "share": P, "expected": exp, "saved": n_saved,
                      "shortfall": exp - n_saved, "sd": sd,
                      "z": (exp - n_saved) / sd if sd > 0 else float("nan")})
    lost = kept - len(s) if known and kept >= len(s) else None
    return {"requested": int(requested), "disappeared": int(disappeared) if known else None, "saved": int(len(s)),
            "lost": lost, "missing": int(requested - len(s)),
            "unmatched": int(np.sum(near > 1e-3)), "classes": table}


def disappeared_from_run_info(path) -> int:
    """RunInfo.json `disappeared_grains` (written by builds that know it, only when a group has
    Disappear At Bottom on); 0 when the file or the key is absent."""
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8-sig") as fh:
        info = json.load(fh)
    v = info.get("disappeared_grains", 0) if isinstance(info, dict) else 0
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        raise ValueError(f"{path}: disappeared_grains {v!r} is not a whole number of 0 or more")
    return v


def format_compare(res: dict, unit_um: float | None = None) -> str:
    u = unit_um
    hdr = f"{'class (units)':>22} {'share':>9} {'expected':>9} {'saved':>7} {'short':>8} {'sd':>7} {'z':>6}"
    hidden = f"hidden by Disappear At Bottom {res['disappeared']}  " if res.get("disappeared") else ""
    if res.get("missing", 0) < 0:
        lost = (f"the saved pack holds {-res['missing']} more grains than requested (check --requested)")
    elif res["lost"] is not None:
        lost = f"lost {res['lost']}"
    elif res.get("disappeared") is None:
        lost = (f"missing {res['missing']} (lost or hidden: the Disappear At Bottom count is not known for "
                "this pack)")
    else:
        lost = (f"missing {res['missing']} (more grains saved than requested minus hidden: the hidden count "
                "is not for this pack)")
    out = [f"requested {res['requested']}  {hidden}saved {res['saved']}  {lost}  "
           f"saved diameters not within 0.1% of a PSD row: {res['unmatched']}", hdr]
    for r in res["classes"]:
        rng = f"{r['lo']:.4g}-{r['hi']:.4g}"
        if u:
            rng += f" ({r['lo'] * u:.3g}-{r['hi'] * u:.3g}um)"
        out.append(f"{rng:>22} {r['share']:9.4g} {r['expected']:9.1f} {r['saved']:7d} "
                   f"{r['shortfall']:8.1f} {r['sd']:7.1f} {r['z']:6.2f}")
    return "\n".join(out)


# ---------------------------------------------------------------------------------------------
# Command line
def _print_description(info: dict, psd: PSD, n_across: float):
    u = info.get("unit_um")
    print(f"rows {info['rows']} ({info['rows_positive']} with a positive proportion)")
    for k in ("min", "max", "d10_number", "d50_number", "d90_number",
              "d10_volume", "d50_volume", "d90_volume"):
        extra = f"  {info[k + '_um']:.4g} um" if u else ""
        print(f"{k:11s} {info[k]:.6g} units{extra}")
    print(f"container for {n_across:g} coarsest across: {container_diameter(psd, n_across):.6g} units")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m particula.psd", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="build a PSD file from a JSON input")
    m.add_argument("input")
    m.add_argument("--unit-um", type=float)
    m.add_argument("--out", required=True)
    m.add_argument("--across", type=float, default=3)
    d = sub.add_parser("describe", help="d10/d50/d90 of a PSD file")
    d.add_argument("file")
    d.add_argument("--unit-um", type=float)
    d.add_argument("--across", type=float, default=3)
    c = sub.add_parser("compare", help="saved grains by size class against the PSD")
    c.add_argument("results")
    c.add_argument("file")
    c.add_argument("--requested", type=int, required=True)
    c.add_argument("--unit-um", type=float)
    c.add_argument("--multiplier", type=float, default=1.0, help="the grain's PDF Multiplier")
    c.add_argument("--offset", type=float, default=0.0, help="the grain's PDF Offset")
    c.add_argument("--volume-proportion", action="store_true",
                   help="the run had Use Volume Proportion = True (file rows are volume shares)")
    c.add_argument("--classes", type=int, default=12)
    c.add_argument("--disappeared", type=int, default=None,
                   help="grains hidden by Disappear At Bottom (default: disappeared_grains from the "
                        "RunInfo.json beside the results file, else 0; for Results_poured.dat not known)")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "make":
            with open(a.input, encoding="utf-8-sig") as fh:
                spec = json.load(fh)
            psd = from_json(spec, a.unit_um, os.path.dirname(os.path.abspath(a.input)))
            write_psd(a.out, psd)
            print(f"wrote {a.out}")
            _print_description(describe(psd), psd, a.across)
        elif a.cmd == "describe":
            psd = read_psd(a.file, a.unit_um)
            _print_description(describe(psd), psd, a.across)
        else:
            psd = read_psd(a.file, a.unit_um)
            gone = a.disappeared
            if gone is None and os.path.basename(a.results).lower() == "results_poured.dat":
                gone = None      # RunInfo.json counts the hidden grains of the final pack only
            elif gone is None:
                gone = disappeared_from_run_info(os.path.join(os.path.dirname(os.path.abspath(a.results)),
                                                              "RunInfo.json"))
            res = compare_pack(a.results, psd, a.requested, max_classes=a.classes,
                               multiplier=a.multiplier, offset=a.offset,
                               volume_proportion=a.volume_proportion, disappeared=gone)
            print(format_compare(res, a.unit_um))
    except (ValueError, TypeError, OSError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
