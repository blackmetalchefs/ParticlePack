'''Powder cards: one short text file that says what to simulate (docs/FANG_LAB_SPEC.md, 9.4).

    python -m particula card check mix.toml          # read it, show every automatic choice
    python -m particula card run mix.toml --exe Particula.exe [--out runs/mix1] [--parallel 3]

A card (TOML; `#` starts a comment):

    title = "Coarse cut with fines, 50:50 by weight"
    library = "../library"              # folder of powders (else $PARTICULA_LIBRARY)

    [[powder]]
    name = "coarse-cut"                 # a powder in the library
    weight_percent = 50

    [[powder]]
    file = "fines_laser.csv"            # or a size-data file (path relative to the card)
    density_g_cm3 = 4.43                # needed for a file; for a library powder it overrides
    weight_percent = 50
    # label = "fines"   format = "table"   basis = "volume"   (import options, see importers)

    [run]
    mode = "pour+tap"                   # "pour" or "pour+tap"
    # Optional overrides of the automatic choices (each is explained in choices.txt):
    # seeds = 3, taps = 50, tap_height_coarse = 1.0, plateau = false, friction = 0.5,
    # unit_um = 45, width_coarse = 8, height_coarse = 6, grains = 3000, max_grains = 4000,
    # max_fines_cut_percent = 5, parallel = 3, timeout_minutes = 60

    [contact]                           # optional, spec 9.1 (needs a build that has these keys)
    # rolling_resistance = 0.1
    # surface_energy_J_m2 = 0.05  (adhesion_model = "jkr" or "dmt")  or  hamaker_J = 3e-19,
    # separation_nm = 0.4  or  cohesion = 1.0e6 (simulation value);  cohesion_range = 0.02

    [parameters]                        # optional: parameter-file keys written as given
    # "Settle Max Time" = 40
    # "Grain Type" = "Sphere"           # "Grain <setting>" applies to every powder's grain group

Why TOML: the standard library reads it (Python 3.11+; the `tomli` backport on 3.9 and 3.10), it
allows comments, and its values are typed, so `50` is a number and `"50"` is text, with no YAML
surprises (`no` read as false, `1e5` as text, tabs). Unknown keys are errors naming the nearest
valid key.

Automatic choices (all in choices.txt, each with the key that overrides it)
--------------------------------------------------------------------------
The blend PSD comes from psd.from_cuts: each powder is a cut with its weight fraction and its
density. "Coarse diameter" d_c is the blend's volume-weighted D90.
1. Unit size: unit_um = d_c rounded to 3 significant figures, so a coarse grain is about 1 unit
   (the program's default tolerances, settle threshold 0.02 units/s and contact offset 0.01, were
   set for grains of about 1 unit).
2. Container: a cylinder `width_coarse` = 8 coarse diameters wide (the validation: whole-pack values
   fall by 6 pp at 2.5 and 2 pp at 5 diameters; a core becomes width-independent from about 5),
   holding a pack `height_coarse` = 6 coarse diameters tall.
3. Grain count N = phi (pi/4) D^2 H / vbar, phi = 0.60 (estimated tapped packing), D and H the
   width and pack height in units, vbar the number-mean grain volume of the blend; at least 200
   (but never more than `max_grains`). If the grain count the card fixes makes the pack more than
   1.5 times taller or shorter than `height_coarse`, a warning says so.
4. When N exceeds `max_grains` (4000 by default; run time grows faster than the grain count, about
   as N^1.75, so fine-rich blends of 8000 grains take hours), in order: (a) narrow the container, but not below 5 coarse diameters; (b) cut the fine tail: drop
   the fewest finest rows that bring N under the limit, removing at most `max_fines_cut_percent` =
   5 % of the volume, then widen again as far as the cut allows (up to the target); (c) narrow
   further, to no less than 3 coarse diameters. Below 3 the card is refused (raise max_grains or the
   fines cut). Each step taken is a warning in choices.txt and in the report, and so is any width
   under 5 coarse diameters.
5. Container height: 1.5 x the expected poured pack height (packing 0.55) + 2 units, rounded up to
   0.5, so the pack stays below the rim.
6. Seeds: 3; 5 when the blend's expected number of grains coarser than its volume D50 is below 50
   (fewer coarse grains make the coarse volume share vary from seed to seed). Seeds are 1, 2, 3...
   so the same card repeats exactly.
7. Taps: 50 taps of 1 coarse diameter (in units), tap rate 0.8 per simulated second; the
   validation found tap count and height move the result by 1 pp or less.
8. Friction 0.5, static and dynamic, grains and container (validation: Ti-6Al-4V on itself is 0.3
   to 0.5; 0.05 makes the poured pack already randomly close packed).
9. One grain group per powder, with that powder's density, its rows of the blend PSD and its number
   share of the grains, so a blend of two materials keeps each grain's own density. Use Volume
   Proportion = False. A fines cut removes weight from the finer powders: the weight split in the
   run is stored beside the card's, and a warning is given when they differ by more than 0.5 wt %.
10. Runs: `parallel` = 3 at once; time limit per run 10 minutes + 1 s per grain (not calibrated),
    `Max Run Time` set 5 % (at least 2 minutes, at most a quarter of the limit) below it so the
    program stops cleanly (exit 5) before it is killed. A rough run-time estimate,
    120 s x (N / 900)^1.75 per run with 3 at once, is written into choices.txt; it is fitted to a few
    runs on one computer and can be several times off.
Cards run spheres only for now: `"Grain Type"` other than Sphere and `"Grain Scale"` are refused.
'''
from __future__ import annotations

import concurrent.futures as cf
import datetime as _dt
import json
import math
import os
import re
import shutil
from dataclasses import dataclass, field

import numpy as np

from . import importers, physical
from . import psd as P
from .library import Library, LibraryError, nearest, unknown_key_message
from .params import Params, fmt_number
from .tomlio import TomlError, load_toml

TOP_KEYS = {"title", "library", "powder", "run", "contact", "parameters"}
POWDER_KEYS = {"name", "file", "weight_percent", "density_g_cm3", "label", "format", "basis",
               "columns", "sizes", "edge_side", "sheet", "column", "mesh", "pan_lower_um"}
RUN_KEYS = {"mode", "seeds", "taps", "tap_height_coarse", "plateau", "friction", "unit_um",
            "width_coarse", "height_coarse", "grains", "max_grains", "max_fines_cut_percent",
            "parallel", "timeout_minutes"}
CONTACT_KEYS = {"rolling_resistance", "cohesion", "surface_energy_J_m2", "adhesion_model",
                "hamaker_J", "separation_nm", "cohesion_range"}
MODES = ("pour", "pour+tap")

DEFAULTS = {"seeds": 3, "taps": 50, "tap_height_coarse": 1.0, "friction": 0.5, "width_coarse": 8.0,
            "height_coarse": 6.0, "max_grains": 4000, "max_fines_cut_percent": 5.0, "parallel": 3,
            "tap_rate": 0.8}
PHI_COUNT = 0.60
PHI_POUR = 0.55
MIN_WIDTH = 5.0
FLOOR_WIDTH = 3.0
MIN_GRAINS = 200
WEIGHT_SHIFT_WARN = 0.5   # wt %: warn when the run's weight split moves this far from the card's
RUNTIME_REF = (900, 120.0, 1.75)   # rough run time: 120 s x (N / 900)^1.75, 3 runs at once (see choices)
WIDTH_TOL = 0.01      # widths are rounded to 3 figures; 1 % below a limit still counts as at it

# parameter-file keys the card may set through [parameters]
SPEC_NEW_KEYS = {"Random Seed", "Settle Max Time", "Settle Speed Threshold", "Settle Hold Time",
                 "Max Run Time", "Save Poured State", "Tap Count", "Tap Height", "Tap Rate",
                 "Shake After Deposition", "Shake Frequency", "Shake Duration", "Lid During Agitation",
                 "Rolling Resistance", "Cohesion", "Cohesion Range",           # spec 9.1
                 "Tap Until Plateau", "Tap Plateau Change", "Tap Plateau Window"}  # spec 9.2
SPEC_91_92 = {"Rolling Resistance", "Cohesion", "Cohesion Range", "Tap Until Plateau",
              "Tap Plateau Change", "Tap Plateau Window"}
# keys the tool sets itself, with the card key that controls them
OWNED = {"Grain Count Goal": "[run] grains", "Container Scale": "[run] width_coarse / height_coarse",
         "Container Type": None, "Modify Scale Automatically": None, "Number of Beds": None,
         "Use Volume Proportion": None, "PDF Folder Name": None, "Save Folder Name": None,
         "Project Folder Path": None, "Random Seed": "[run] seeds", "Tap Count": "[run] taps",
         "Tap Height": "[run] tap_height_coarse", "Save Poured State": "[run] mode",
         "Tap Until Plateau": "[run] plateau", "Cohesion": "[contact]",
         "Rolling Resistance": "[contact] rolling_resistance",
         "Cohesion Range": "[contact] cohesion_range", "Max Run Time": "[run] timeout_minutes",
         "Grain PDF": None, "Grain Proportion": None, "Grain Density": None, "Grain Name": None,
         "Grain PDF Multiplier": None, "Grain PDF Offset": None, "Grain Count": None}


class CardError(ValueError):
    pass


def _template_keys():
    t = Params.template()
    glob, grain = set(), set()
    for _, k, _ in t.items():
        m = re.match(r"^Bed 1 Grain 1 (.+)$", k)
        if m:
            grain.add("Grain " + m.group(1))
        elif not k.startswith("Bed "):
            glob.add(k)
    return glob | SPEC_NEW_KEYS, grain


# ---------------------------------------------------------------------------------------------
# Reading a card
@dataclass
class PowderUse:
    label: str
    weight_percent: float
    density_g_cm3: float
    size: importers.SizeData
    source: str                       # "library <name>" or "file <path>"
    material: str = ""
    density_source: str = ""


@dataclass
class Card:
    path: str
    title: str
    mode: str
    powders: list
    run: dict
    contact: dict
    parameters: dict
    library: str | None


def _num(v, what, where, *, positive=True, integer=False, minimum=None):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or (isinstance(v, float) and not math.isfinite(v)):
        raise CardError(f"{where}: {what} must be a number, not {v!r}")
    if integer and (not isinstance(v, int) and not float(v).is_integer()):
        raise CardError(f"{where}: {what} must be a whole number, not {v!r}")
    if positive and v <= 0:
        raise CardError(f"{where}: {what} must be positive, not {v!r}")
    if minimum is not None and v < minimum:
        raise CardError(f"{where}: {what} must be at least {minimum}, not {v!r}")
    return int(v) if integer else float(v)


def _check_keys(tab, valid, where):
    if not isinstance(tab, dict):
        raise CardError(f"{where} must be a table")
    for k in tab:
        if k not in valid:
            raise CardError(unknown_key_message(k, valid, where))


def _text(v, what, where):
    if not isinstance(v, str) or not v.strip():
        raise CardError(f"{where}: {what} must be text in quotes, not {v!r}")
    return v


def read_card(path: str, library: str | None = None) -> Card:
    """Read and check a card. Every problem is a CardError naming the key or the powder.

    library: a library folder from the command line; a relative path is taken from the current
    folder, as is $PARTICULA_LIBRARY. The card's own `library` key is taken from the card's
    folder. Order: this argument, the card's key, the environment variable."""
    try:
        doc = load_toml(path)
    except TomlError as exc:
        raise CardError(str(exc)) from None
    _check_keys(doc, TOP_KEYS, path)
    base = os.path.dirname(os.path.abspath(path))
    if library is not None:
        lib_dir = os.path.abspath(_text(library, "library", "--library"))
    elif "library" in doc:
        lib_dir = _text(doc["library"], "library (a folder path)", path)
        lib_dir = lib_dir if os.path.isabs(lib_dir) else os.path.join(base, lib_dir)
    elif os.environ.get("PARTICULA_LIBRARY"):
        lib_dir = os.path.abspath(os.environ["PARTICULA_LIBRARY"])
    else:
        lib_dir = None
    title = doc.get("title", os.path.splitext(os.path.basename(path))[0])
    if not isinstance(title, str):
        raise CardError(f"{path}: title must be text")
    powders = doc.get("powder")
    if not isinstance(powders, list) or not powders:
        raise CardError(f"{path}: no [[powder]] entries; a card needs at least one powder")
    run = doc.get("run", {})
    _check_keys(run, RUN_KEYS, f"{path} [run]")
    mode = run.get("mode")
    if mode is None:
        raise CardError(f"{path} [run]: mode is missing; give mode = \"pour\" or \"pour+tap\"")
    if mode not in MODES:
        near = nearest(str(mode), MODES)
        raise CardError(f"{path} [run]: mode {mode!r} is not one of {MODES}"
                        + (f"; did you mean {near[0]!r}?" if near else ""))
    w = f"{path} [run]"
    checked = {}
    for k, v in run.items():
        if k == "mode":
            continue
        if k == "plateau":
            if not isinstance(v, bool):
                raise CardError(f"{w}: plateau must be true or false")
            checked[k] = v
        elif k in ("seeds", "taps", "grains", "max_grains", "parallel"):
            checked[k] = _num(v, k, w, integer=True, positive=(k != "taps"), minimum=0 if k == "taps" else 1)
        elif k == "max_fines_cut_percent":
            checked[k] = _num(v, k, w, positive=False, minimum=0)
            if checked[k] >= 50:
                raise CardError(f"{w}: max_fines_cut_percent {v} is not a small cut; use under 50")
        elif k == "friction":
            checked[k] = _num(v, k, w, positive=False, minimum=0)
        else:
            checked[k] = _num(v, k, w)
    if checked.get("seeds") is not None and checked["seeds"] > 50:
        raise CardError(f"{w}: seeds = {checked['seeds']} is more than 50")
    if "timeout_minutes" in checked and checked["timeout_minutes"] < 2:
        raise CardError(f"{w}: timeout_minutes = {checked['timeout_minutes']:g}; give at least 2 (the program "
                        "needs a margin below the limit to stop cleanly)")
    if "max_grains" in checked and checked["max_grains"] < 50:
        raise CardError(f"{w}: max_grains = {checked['max_grains']} is too few for a pack; give at least 50")
    contact = doc.get("contact", {})
    _check_keys(contact, CONTACT_KEYS, f"{path} [contact]")
    cohesion_ways = [k for k in ("cohesion", "surface_energy_J_m2", "hamaker_J") if k in contact]
    if len(cohesion_ways) > 1:
        raise CardError(f"{path} [contact]: give one of cohesion, surface_energy_J_m2 or hamaker_J, not {cohesion_ways}")
    if "adhesion_model" in contact and contact["adhesion_model"] not in ("jkr", "dmt"):
        raise CardError(f"{path} [contact]: adhesion_model must be \"jkr\" or \"dmt\"")
    if "adhesion_model" in contact and "surface_energy_J_m2" not in contact:
        raise CardError(f"{path} [contact]: adhesion_model goes with surface_energy_J_m2")
    if "separation_nm" in contact and "hamaker_J" not in contact:
        raise CardError(f"{path} [contact]: separation_nm goes with hamaker_J")
    for k in ("rolling_resistance", "cohesion", "surface_energy_J_m2", "hamaker_J", "separation_nm",
              "cohesion_range"):
        if k in contact:
            _num(contact[k], k, f"{path} [contact]", positive=k in ("hamaker_J", "separation_nm",
                                                                    "surface_energy_J_m2", "cohesion_range"),
                 minimum=0)
    params = doc.get("parameters", {})
    if not isinstance(params, dict):
        raise CardError(f"{path} [parameters] must be a table")
    glob, grain = _template_keys()
    valid = glob | grain
    for k, v in params.items():
        if k in OWNED:
            via = OWNED[k]
            raise CardError(f"{path} [parameters]: {k!r} is set by the tool" +
                            (f"; use {via}" if via else "; it cannot be changed from a card"))
        if k not in valid:
            raise CardError(unknown_key_message(k, valid - set(OWNED), f"{path} [parameters]"))
        if k == "Grain Type" and str(v).strip().lower() != "sphere":
            raise CardError(f"{path} [parameters]: \"Grain Type\" = {v!r}: cards run spheres only for now; "
                            "irregular grains in cards are coming (the grain types and their volumes are being "
                            "added to the program and the report)")
        if k == "Grain Scale":
            raise CardError(f"{path} [parameters]: \"Grain Scale\" changes the grain size after the container "
                            "and the grain count were chosen, so cards refuse it; irregular grains in cards are "
                            "coming")
        if isinstance(v, str) and (any(ch in v for ch in "\r\n") or not v.strip()):
            raise CardError(f"{path} [parameters]: {k!r} must be one line of text")
        if isinstance(v, (dict, list)) and not (isinstance(v, list) and all(isinstance(x, (int, float)) for x in v)):
            raise CardError(f"{path} [parameters]: {k!r} must be a number, true/false, text or a list of numbers")
    uses = []
    lib = Library(lib_dir) if lib_dir else None
    for i, p in enumerate(powders, 1):
        where = f"{path} [[powder]] {i}"
        _check_keys(p, POWDER_KEYS, where)
        for k in ("name", "file", "label", "format", "basis", "sizes", "edge_side", "sheet"):
            if k in p:
                _text(p[k], k, where)
        if "column" in p and not isinstance(p["column"], (str, int)) or isinstance(p.get("column"), bool):
            raise CardError(f"{where}: column must be a header (text) or a column number")
        if "columns" in p and (not isinstance(p["columns"], dict) or
                               not all(isinstance(v, (str, int)) and not isinstance(v, bool) for v in p["columns"].values())):
            raise CardError(f"{where}: columns must be a table such as {{size = \"Size (um)\", diff = \"Volume %\"}}")
        if "mesh" in p and not isinstance(p["mesh"], bool):
            raise CardError(f"{where}: mesh must be true or false")
        if "pan_lower_um" in p:
            _num(p["pan_lower_um"], "pan_lower_um", where)
        if ("name" in p) == ("file" in p):
            raise CardError(f"{where}: give name (a library powder) or file (a size-data file), not both or neither")
        if "weight_percent" not in p:
            raise CardError(f"{where}: weight_percent is missing")
        wp = _num(p["weight_percent"], "weight_percent", where, positive=True)
        dens = p.get("density_g_cm3")
        if dens is not None:
            dens = _num(dens, "density_g_cm3", where)
            if not 0.5 <= dens <= 25:
                raise CardError(f"{where}: density_g_cm3 = {dens:g} is not a solid density in g/cm3 (0.5 to 25)")
        opts = {k: p[k] for k in ("basis", "columns", "sizes", "edge_side", "sheet", "column", "mesh",
                                  "pan_lower_um") if k in p}
        if "name" in p:
            if opts or "format" in p:
                raise CardError(f"{where}: import options ({sorted(opts) + (['format'] if 'format' in p else [])}) "
                                "apply to a file; a library powder already has them")
            if lib is None:
                raise CardError(f"{where}: powder {p['name']!r} needs a library: set library = \"<folder>\" "
                                "in the card, --library, or PARTICULA_LIBRARY")
            try:
                pw = lib.get(p["name"])
            except LibraryError as exc:
                raise CardError(f"{where}: {exc}") from None
            label = p.get("label", pw.name)
            d_use = dens if dens is not None else pw.density_g_cm3
            src = f"library {pw.name}" + (f" (density {dens:g} from the card)" if dens is not None else "")
            uses.append(PowderUse(label, wp, d_use, pw.size, src, pw.material,
                                  "card" if dens is not None else pw.density_source))
        else:
            f = p["file"]
            fp = f if os.path.isabs(f) else os.path.join(base, f)
            if dens is None:
                raise CardError(f"{where}: file {f!r} needs density_g_cm3 (the material's true density)")
            try:
                sd = importers.read(fp, p.get("format", "auto"), **opts)
            except ValueError as exc:
                raise CardError(f"{where}: {exc}") from None
            label = p.get("label", os.path.splitext(os.path.basename(f))[0])
            uses.append(PowderUse(label, wp, dens, sd, f"file {f}", "", "card"))
    total = sum(u.weight_percent for u in uses)
    if abs(total - 100) > 0.5:
        raise CardError(f"{path}: weight_percent of the powders sums to {total:g}, not 100 "
                        f"({', '.join(f'{u.label} {u.weight_percent:g}' for u in uses)})")
    labels = [u.label for u in uses]
    for u in uses:
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", u.label):
            raise CardError(f"{path}: powder label {u.label!r} must be letters, digits, '-', '_' or '.' "
                            "(it names a file); set label = \"...\"")
        if not re.search(r"[A-Za-z0-9_-]$", u.label):
            raise CardError(f"{path}: powder label {u.label!r} must not end in a dot")
    if len({l.lower() for l in labels}) != len(labels):
        raise CardError(f"{path}: two powders have the same label ({labels}); set label = \"...\" on one")
    return Card(os.path.abspath(path), title, mode, uses, checked, dict(contact), dict(params),
                lib_dir)


# ---------------------------------------------------------------------------------------------
# The plan: blend and automatic choices
@dataclass
class Plan:
    card: Card
    unit_um: float
    coarse_um: float
    width_units: float
    container_height: float
    grains: int
    seeds: list
    taps: int
    tap_height: float
    friction: float
    groups: list                      # dicts: label, rows [(d units, p)], share, density, ...
    blend: P.PSD                      # in units, after any fines cut
    solid_density_g_cm3: float
    choices: list = field(default_factory=list)   # (topic, sentence)
    warnings: list = field(default_factory=list)
    fines_cut: dict | None = None
    expected_pack_height: float = 0.0
    parallel: int = 3
    timeout_s: float = 600.0
    params: Params | None = None
    cohesion: float | None = None

    def choices_text(self) -> str:
        lines = [f"Powder card: {self.card.path}", f"Title: {self.card.title}", ""]
        lines.append("Automatic choices (change any of them in the card with the key named):")
        for topic, text in self.choices:
            lines.append(f"- {topic}: {text}")
        lines.append("")
        lines.append("Powders and grain groups:")
        for g in self.groups:
            lines.append(f"- {g['label']}: {g['weight_percent']:g} wt % in the card, "
                         f"{g.get('weight_percent_actual', g['weight_percent']):.4g} wt % in the run ({g['source']}), density "
                         f"{g['density_g_cm3']:g} g/cm3, {len(g['rows'])} PSD rows, "
                         f"{g['number_share'] * 100:.4g} % of the grains (about {g['grains_expected']} grains), "
                         f"{g['volume_share'] * 100:.4g} % of the solid volume")
        if self.warnings:
            lines.append("")
            lines.append("Warnings:")
            lines += [f"- {w}" for w in self.warnings]
        return "\n".join(lines) + "\n"

    def as_dict(self) -> dict:
        return {"card": self.card.path, "title": self.card.title, "mode": self.card.mode,
                "unit_um": self.unit_um, "coarse_um": self.coarse_um,
                "container": {"type": "Cylinder", "inner_diameter": self.width_units,
                              "height": self.container_height,
                              "width_coarse_diameters": self.width_units * self.unit_um / self.coarse_um},
                "expected_pack_height": self.expected_pack_height,
                "grains": self.grains, "seeds": self.seeds, "taps": self.taps if self.card.mode == "pour+tap" else 0,
                "tap_height": self.tap_height, "friction": self.friction,
                "solid_density_g_cm3": self.solid_density_g_cm3, "fines_cut": self.fines_cut,
                "groups": [{k: v for k, v in g.items() if k != "rows"} for g in self.groups],
                "choices": [{"topic": t, "text": s} for t, s in self.choices],
                "warnings": list(self.warnings), "parallel": self.parallel, "timeout_s": self.timeout_s,
                "cohesion": self.cohesion}


def _sig3(x):
    return float(f"{x:.3g}")


def _ceil_half(x):
    return math.ceil(x * 2 - 1e-9) / 2.0


def grains_needed(D, H, vbar, phi=PHI_COUNT):
    """Grains that fill a cylinder of diameter D to height H at packing phi: phi (pi/4) D^2 H / vbar."""
    return phi * math.pi / 4.0 * D * D * H / vbar


def mean_grain_volume(d, p):
    """Number-mean grain volume (pi/6) sum p d^3 / sum p."""
    p = np.asarray(p, float)
    return float(math.pi / 6.0 * np.sum(p * np.asarray(d, float) ** 3) / p.sum())


def plan_card(card: Card) -> Plan:
    """Blend the powders (psd.from_cuts) and make every automatic choice."""
    choices, warns = [], []
    r = card.run
    cuts = [u.size.to_cut(u.weight_percent / 100.0 / (sum(x.weight_percent for x in card.powders) / 100.0),
                          density=u.density_g_cm3, name=u.label) for u in card.powders]
    try:
        blend_um = P.from_cuts(cuts, 1.0)
    except ValueError as exc:
        raise CardError(f"{card.path}: building the blend: {exc}") from None
    info = P.describe(blend_um, 1.0)
    coarse_um = info["d90_volume"]
    choices.append(("Coarse-grain diameter", f"{coarse_um:.4g} um, the blend's volume-weighted D90 "
                    f"(volume d10 / d50 / d90 = {info['d10_volume']:.4g} / {info['d50_volume']:.4g} / "
                    f"{coarse_um:.4g} um). Every size below is in these diameters."))
    unit_um = r.get("unit_um", _sig3(coarse_um))
    choices.append(("Unit size", f"1 simulation unit = {unit_um:g} um "
                    + ("(given in the card)." if "unit_um" in r else
                       "(the coarse diameter to 3 figures, so a coarse grain is 1 unit; [run] unit_um).")))
    dc = coarse_um / unit_um                                   # coarse diameter in units
    d = blend_um.diameters / unit_um
    p = blend_um.number_fractions()
    labels = np.array(blend_um.labels)
    order = np.argsort(d, kind="stable")
    d, p, labels = d[order], p[order], labels[order]
    vbar = mean_grain_volume(d, p)
    n_w = r.get("width_coarse", DEFAULTS["width_coarse"])
    n_h = r.get("height_coarse", DEFAULTS["height_coarse"])
    max_grains = r.get("max_grains", DEFAULTS["max_grains"])
    max_cut = r.get("max_fines_cut_percent", DEFAULTS["max_fines_cut_percent"]) / 100.0
    fixed_n = r.get("grains")
    cap = fixed_n if fixed_n is not None else max_grains
    H = n_h * dc
    D = n_w * dc
    need = grains_needed(D, H, vbar)
    choices.append(("Rule for the grain count", f"N = {PHI_COUNT} x (pi/4) x width^2 x pack height / "
                    "mean grain volume, the grains that fill the container to the pack height at a packing "
                    f"of {PHI_COUNT}. Mean grain volume of the blend {vbar:.4g} units^3."))
    fines_cut = None
    keep = np.ones(len(d), bool)
    if need <= cap:
        N = fixed_n if fixed_n is not None else min(cap, max(MIN_GRAINS, int(math.ceil(need))))
        width = D
        choices.append(("Container width", f"{n_w:g} coarse diameters = {D:.4g} units "
                        + ("([run] width_coarse)." if "width_coarse" in r else
                           "(rule: 5 to 10 coarse diameters, 8 chosen; [run] width_coarse).")))
    else:
        explicit_width = "width_coarse" in r
        need_target = need

        def fit_width(vb):
            """Widest container (to 0.1 coarse diameter) holding the pack height with `cap` grains."""
            w = math.sqrt(cap * vb / (PHI_COUNT * math.pi / 4.0 * H))
            return math.floor(w / dc * 10 + 1e-9) / 10 * dc

        width = D
        # (a) narrow, not below MIN_WIDTH
        if not explicit_width:
            width = min(D, max(MIN_WIDTH * dc, fit_width(vbar)))
        need = grains_needed(width, H, vbar)
        # (b) cut the fine tail: the fewest finest rows that bring N under the cap at this width,
        # removing at most max_cut of the volume
        if need > cap and max_cut > 0:
            vol = p * d ** 3
            vtot = vol.sum()
            best = None
            for k in range(1, len(d)):
                if d[k] == d[k - 1]:
                    continue
                removed = vol[:k].sum() / vtot
                if removed > max_cut + 1e-12:
                    break
                vb = mean_grain_volume(d[k:], p[k:])
                best = (k, removed, vb)
                if grains_needed(width, H, vb) <= cap:
                    break
            if best is not None:
                k, removed, vb = best
                keep[:k] = False
                fines_cut = {"below_um": float(d[k] * unit_um), "volume_percent": removed * 100,
                             "grain_percent": float(p[:k].sum() / p.sum() * 100)}
                vbar = vb
                if not explicit_width:              # widen again as far as the cut allows
                    width = min(D, max(width, fit_width(vbar)))
                need = grains_needed(width, H, vbar)
                warns.append(f"fines truncated: rows below {d[k] * unit_um:.3g} um dropped, "
                             f"{removed * 100:.3g} % of the solid volume and {fines_cut['grain_percent']:.3g} % "
                             f"of the grains ([run] max_fines_cut_percent = {max_cut * 100:g}); the fines' "
                             "void filling is lost with them")
        # (c) narrow further, not below FLOOR_WIDTH
        if need > cap:
            if explicit_width:
                warns.append(f"{need:.0f} grains would be needed for the pack height asked; {cap} are used, so the pack "
                             f"is about {H * cap / need / dc:.2g} instead of {n_h:g} coarse diameters tall")
            else:
                width = fit_width(vbar)
                if width < FLOOR_WIDTH * dc - 1e-9:
                    raise CardError(f"{card.path}: even at {FLOOR_WIDTH:g} coarse diameters wide and with "
                                    f"{max_cut * 100:g} % of the volume cut from the fines, the blend needs "
                                    f"{grains_needed(FLOOR_WIDTH * dc, H, vbar):.0f} grains; raise [run] "
                                    "max_grains or max_fines_cut_percent")
                need = grains_needed(width, H, vbar)
        if width < D - 1e-9:
            limit = "[run] grains" if fixed_n is not None else "[run] max_grains"
            warns.append(f"{need_target:.0f} grains would be needed for a container {n_w:g} coarse diameters wide "
                         f"and a pack {n_h:g} tall; the container was narrowed to {width / dc:.3g} coarse "
                         f"diameters to stay within {cap} grains ({limit} = {cap})")
        if width < MIN_WIDTH * dc * (1 - WIDTH_TOL):
            warns.append(f"narrow container: {width / dc:.3g} coarse diameters (under {MIN_WIDTH:g}); "
                         "whole-pack values read low in narrow containers (validation: about -2 pp at 5 and "
                         "-6 pp at 2.5 coarse diameters)")
        N = fixed_n if fixed_n is not None else min(cap, max(MIN_GRAINS, int(math.ceil(min(need, cap) - 1e-9))))
        choices.append(("Container width", f"{width / dc:.3g} coarse diameters = {width:.4g} units "
                        f"(the target {n_w:g} needed {need_target:.0f} grains, more than {cap}; see warnings)"))
    N = int(N)
    if fixed_n is None and cap < MIN_GRAINS:
        warns.append(f"[run] max_grains = {cap} is under the usual minimum of {MIN_GRAINS} grains; {N} are used")
    if width < MIN_WIDTH * dc * (1 - WIDTH_TOL) and not any(w.startswith("narrow container") for w in warns):
        warns.append(f"narrow container: {width / dc:.3g} coarse diameters (under {MIN_WIDTH:g}); "
                     "whole-pack values read low in narrow containers (validation: about -2 pp at 5 and "
                     "-6 pp at 2.5 coarse diameters)")
    choices.append(("Grains", f"{N} requested" + (" ([run] grains)." if fixed_n is not None else
                                                  f" (rule above; at least {MIN_GRAINS}, at most "
                                                  f"[run] max_grains = {max_grains}).")))
    width = _sig3(width)
    exp_h = N * vbar / (PHI_POUR * math.pi / 4.0 * width * width)
    height = max(4.0, _ceil_half(1.5 * exp_h + 2.0))
    tall = N * vbar / (PHI_COUNT * math.pi / 4 * width ** 2) / dc
    if tall > 1.5 * n_h or tall < n_h / 1.5:
        warns.append(f"the pack is expected to be about {tall:.3g} coarse diameters tall, not the "
                     f"{n_h:g} of [run] height_coarse, because "
                     + ("[run] grains fixes the grain count" if fixed_n is not None else
                        f"of the minimum of {MIN_GRAINS} grains" if N == MIN_GRAINS else "of the grain limit")
                     + "; change width_coarse or grains to follow it")
    choices.append(("Container height", f"{height:g} units: 1.5 x the expected poured pack height "
                    f"({exp_h:.3g} units at a packing of {PHI_POUR}) + 2, so the pack stays below the rim. "
                    f"Expected tapped pack height {N * vbar / (PHI_COUNT * math.pi / 4 * width ** 2) / dc:.3g} "
                    f"coarse diameters ([run] height_coarse = {n_h:g})."))
    # groups
    dk, pk, lk = d[keep], p[keep], labels[keep]
    pk = pk / pk.sum()
    vol = pk * dk ** 3
    groups = []
    for u in card.powders:
        m = lk == u.label
        if not m.any():
            warns.append(f"powder {u.label}: every row was cut with the fines; it is not in the run")
            continue
        share = float(pk[m].sum())
        g = {"label": u.label, "source": u.source, "material": u.material,
             "weight_percent": u.weight_percent, "density_g_cm3": u.density_g_cm3,
             "density_source": u.density_source, "rows": list(zip(dk[m].tolist(), (pk[m] / share).tolist())),
             "number_share": share, "volume_share": float(vol[m].sum() / vol.sum()),
             "grains_expected": int(round(N * share)), "size_format": u.size.format,
             "size_source": u.size.source, "size_notes": list(u.size.notes)}
        groups.append(g)
        warns += [f"powder {u.label}: {n[len('warning: '):]}" for n in u.size.notes if n.startswith("warning")]
        if g["grains_expected"] < 20:
            warns.append(f"powder {u.label} gets only about {g['grains_expected']} grains (number share "
                         f"{share * 100:.3g} %): its share of the pack varies from seed to seed")
    rho_s = float(sum(g["volume_share"] * g["density_g_cm3"] for g in groups))
    # weight split actually in the run (the fines cut removes weight from the finer powders)
    wsum_card = sum(u.weight_percent for u in card.powders)
    for g in groups:
        g["weight_percent_actual"] = g["volume_share"] * g["density_g_cm3"] / rho_s * 100.0
        g["weight_percent_card"] = g["weight_percent"] / wsum_card * 100.0
    moved = [g for g in groups if abs(g["weight_percent_actual"] - g["weight_percent_card"]) > WEIGHT_SHIFT_WARN]
    if moved or len(groups) < len(card.powders):
        warns.append("the weight split in the run differs from the card's: " + ", ".join(
            f"{g['label']} {g['weight_percent_actual']:.4g} wt % (card {g['weight_percent_card']:.4g})" for g in groups)
            + f" (more than {WEIGHT_SHIFT_WARN:g} wt % apart, because of the fines cut)")
    choices.append(("Solid density", f"{rho_s:.4g} g/cm3, the volume-weighted density of the powders "
                    "(densities in choices.json); tapped density in g/cm3 = packing fraction x this"))
    # seeds
    d50v = P.describe(P.PSD(dk, pk), 1.0)["d50_volume"]
    n_coarse = N * float(pk[dk >= d50v].sum())
    if "seeds" in r:
        n_seeds = r["seeds"]
        choices.append(("Seeds", f"{n_seeds} ([run] seeds), random seeds 1 to {n_seeds}"))
    else:
        n_seeds = DEFAULTS["seeds"] if n_coarse >= 50 else 5
        choices.append(("Seeds", f"{n_seeds}, random seeds 1 to {n_seeds} (rule: 3, or 5 when fewer than 50 "
                        f"grains are coarser than the volume D50; here about {n_coarse:.0f}; [run] seeds)"))
    if n_coarse < 50:
        warns.append(f"only about {n_coarse:.0f} grains are coarser than the blend's volume D50: the "
                     "coarse share of each pack varies between seeds")
    if n_seeds < 3:
        warns.append(f"too few seeds ({n_seeds}): the spread over seeds needs at least 3")
    taps = r.get("taps", DEFAULTS["taps"]) if card.mode == "pour+tap" else 0
    tap_h = r.get("tap_height_coarse", DEFAULTS["tap_height_coarse"]) * dc
    if card.mode == "pour+tap":
        choices.append(("Taps", f"{taps} taps of {tap_h:.3g} unit(s) = "
                        f"{r.get('tap_height_coarse', DEFAULTS['tap_height_coarse']):g} coarse diameter, "
                        f"{DEFAULTS['tap_rate']} per simulated second ([run] taps, tap_height_coarse)"
                        + ("; tapping stops at a plateau (spec 9.2, [run] plateau)" if r.get("plateau") else "")))
    else:
        choices.append(("Taps", "none (mode = \"pour\")"))
    friction = r.get("friction", DEFAULTS["friction"])
    choices.append(("Friction", f"{friction:g}, static and dynamic, grains and container ([run] friction)"))
    parallel = r.get("parallel", DEFAULTS["parallel"])
    timeout = r["timeout_minutes"] * 60 if "timeout_minutes" in r else 600 + 1.0 * N
    n0, t0, ex = RUNTIME_REF
    est = t0 * (N / n0) ** ex
    batches = math.ceil(n_seeds / max(1, min(parallel, n_seeds)))
    choices.append(("Runs", f"{min(parallel, n_seeds)} at a time ([run] parallel); time limit {timeout / 60:.3g} "
                    "minutes per run ([run] timeout_minutes)"))
    choices.append(("Run time (rough)", f"about {est / 60:.2g} minutes per run, {batches * est / 60:.2g} minutes for "
                    f"all {n_seeds} seeds: {t0:g} s x (grains / {n0})^{ex}, fitted to a few runs on one computer with 3 "
                    "at a time; fine-rich blends and other computers can differ several-fold"))
    if est > timeout:
        warns.append(f"the rough run-time estimate ({est / 60:.2g} min) is above the time limit "
                     f"({timeout / 60:.3g} min); raise [run] timeout_minutes or lower the grain count")
    blend = P.PSD(dk, pk, unit_um, lk.tolist())
    plan = Plan(card, float(unit_um), float(coarse_um), float(width), float(height), N,
                list(range(1, n_seeds + 1)), int(taps), float(tap_h), float(friction), groups, blend,
                rho_s, choices, warns, fines_cut, float(exp_h), int(parallel), float(timeout))
    plan.params = build_params(plan)
    return plan


# ---------------------------------------------------------------------------------------------
# Parameter file
def _cohesion(card: Card, unit_um: float):
    c = card.contact
    if "cohesion" in c:
        return float(c["cohesion"]), f"Cohesion = {c['cohesion']:g} (simulation value from the card)"
    if "surface_energy_J_m2" in c:
        model = c.get("adhesion_model", "jkr")
        C = physical.pulloff_per_radius_surface_energy(c["surface_energy_J_m2"], model)
        return physical.cohesion_to_sim(C, unit_um), (
            f"Cohesion from surface energy {c['surface_energy_J_m2']:g} J/m2 ({model.upper()}: pull-off "
            f"{C:.4g} N/m per reduced radius), scaled by 1/L^2 at {unit_um:g} um per unit")
    if "hamaker_J" in c:
        z = c.get("separation_nm", 0.4)
        C = physical.pulloff_per_radius_hamaker(c["hamaker_J"], z)
        return physical.cohesion_to_sim(C, unit_um), (
            f"Cohesion from Hamaker constant {c['hamaker_J']:g} J at {z:g} nm (pull-off {C:.4g} N/m per "
            f"reduced radius), scaled by 1/L^2 at {unit_um:g} um per unit")
    return None, None


def build_params(plan: Plan) -> Params:
    card = plan.card
    p = Params.template()
    n = len(plan.groups)
    # one grain group per powder: copy the template's group 1 lines for groups 2..n
    g1 = [ln for ln in p.lines if ln.startswith("Bed 1 Grain 1 ")]
    for k in range(2, n + 1):
        p.lines += [ln.replace("Bed 1 Grain 1 ", f"Bed 1 Grain {k} ", 1) for ln in g1]
    shares = [g["number_share"] for g in plan.groups]
    tot = sum(shares)
    props = [s / tot for s in shares]
    title = " ".join(card.title.split())          # one line in the parameter file
    vals = {"Notes": f"Powder card {os.path.basename(card.path)}: {title}",
            "Container Type": "Cylinder", "Modify Scale Automatically": False,
            "Container Scale": [plan.width_units, plan.container_height, plan.width_units],
            "Container Dynamic Friction": plan.friction, "Container Static Friction": plan.friction,
            "Use Volume Proportion": False, "Grain Count Goal": plan.grains, "Number of Beds": 1,
            "Bed 1 Number of Grains": n, "Random Seed": 0,
            "Max Run Time": plan.timeout_s - min(max(120.0, 0.05 * plan.timeout_s), 0.25 * plan.timeout_s)}
    for k, (g, pr) in enumerate(zip(plan.groups, props), 1):
        pre = f"Bed 1 Grain {k} "
        vals.update({pre + "Name": g["label"], pre + "PDF": g["label"], pre + "Proportion": pr,
                     pre + "Density": physical.g_cm3_to_kg_m3(g["density_g_cm3"]),
                     pre + "Dynamic Friction": plan.friction, pre + "Static Friction": plan.friction})
    if card.mode == "pour+tap":
        vals.update({"Save Poured State": True, "Tap Count": plan.taps, "Tap Height": plan.tap_height,
                     "Tap Rate": DEFAULTS["tap_rate"]})
        if card.run.get("plateau"):
            vals["Tap Until Plateau"] = True
    else:
        vals.update({"Save Poured State": False, "Tap Count": 0})
    coh, why = _cohesion(card, plan.unit_um)
    if coh is not None:
        vals["Cohesion"] = coh
        plan.cohesion = coh
        plan.choices.append(("Cohesion", f"{coh:.4g} simulation units ({why}); spec 9.1"))
    if "rolling_resistance" in card.contact:
        vals["Rolling Resistance"] = card.contact["rolling_resistance"]
    if "cohesion_range" in card.contact:
        vals["Cohesion Range"] = card.contact["cohesion_range"]
    p.update(vals)
    for key, v in card.parameters.items():
        if key.startswith("Grain "):
            for k in range(1, n + 1):
                p.set(f"Bed 1 Grain {k} " + key[len("Grain "):], v)
        else:
            p.set(key, v)
        plan.choices.append(("Parameter from the card", f"{key} = {v}"))
    new = sorted(k for k in SPEC_91_92 if p.get(k) is not None)
    if new:
        plan.warnings.append(f"the parameter file uses {', '.join(new)} (spec 9.1/9.2); a build without "
                             "the tap-density physics refuses them (exit 2, unknown key)")
    return p


# ---------------------------------------------------------------------------------------------
# Writing and running
def default_out(card_path: str) -> str:
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    stem = os.path.splitext(os.path.basename(card_path))[0]
    return os.path.join(os.path.dirname(os.path.abspath(card_path)), "runs", f"{stem}-{stamp}")


def write_plan(plan: Plan, out: str) -> str:
    """Write the run folder: card copy, choices.txt/json, blend table, PSD files, Parameters.txt.
    The folder must not exist or must be empty (nothing is overwritten or deleted)."""
    out = os.path.abspath(out)
    if os.path.exists(out) and (not os.path.isdir(out) or os.listdir(out)):
        raise CardError(f"{out} exists and is not an empty folder; choose another --out")
    os.makedirs(out, exist_ok=True)
    shutil.copyfile(plan.card.path, os.path.join(out, "card.toml"))
    with open(os.path.join(out, "choices.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(plan.choices_text())
    with open(os.path.join(out, "choices.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(plan.as_dict(), fh, indent=2, allow_nan=False)
    with open(os.path.join(out, "blend.csv"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("diameter_um,diameter_units,number_share,volume_share,powder\n")
        v = plan.blend.volume_fractions()
        for di, pi, vi, lab in zip(plan.blend.diameters, plan.blend.number_fractions(), v, plan.blend.labels):
            fh.write(",".join(fmt_number(x) for x in (di * plan.unit_um, di, pi, vi)) + f",{lab}\n")
    for g in plan.groups:
        P.write_psd(os.path.join(out, "PDFs", g["label"] + ".txt"), g["rows"])
    plan.params.save(os.path.join(out, "Parameters.txt"))
    return out


def run_plan(plan: Plan, out: str, exe: str, *, parallel: int | None = None, log=print) -> dict:
    """Write the run folder, run every seed (at most `parallel` at once) and write the report."""
    from . import report, runner
    out = write_plan(plan, out)
    psd_files = {g["label"]: g["rows"] for g in plan.groups}
    par = max(1, min(parallel or plan.parallel, len(plan.seeds)))

    def one(seed):
        wd = os.path.join(out, f"seed_{seed}")
        try:
            r = runner.run(exe, plan.params, wd, psd=psd_files, timeout=plan.timeout_s, seed=seed)
            res = {"exit_code": r.exit_code, "timed_out": r.timed_out, "seconds": r.seconds}
        except (OSError, ValueError) as exc:          # one seed failing must not lose the others
            res = {"exit_code": None, "timed_out": False, "seconds": None, "error": f"{type(exc).__name__}: {exc}"}
        os.makedirs(wd, exist_ok=True)
        with open(os.path.join(wd, "run_result.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(res, fh)
        return seed, res

    results = {}
    with cf.ThreadPoolExecutor(max_workers=par) as pool:
        futs = [pool.submit(one, s) for s in plan.seeds]
        for f in cf.as_completed(futs):
            seed, r = f.result()
            results[seed] = r
            if r.get("error"):
                log(f"seed {seed}: did not run ({r['error']})")
            else:
                log(f"seed {seed}: exit {r['exit_code']}{' (killed at the time limit)' if r['timed_out'] else ''}, "
                    f"{r['seconds']:.0f} s")
    rep = report.build(out)
    report.write(rep, out)
    return rep


def run_card(path: str, exe: str, out: str | None = None, *, library: str | None = None,
             parallel: int | None = None, log=print) -> dict:
    plan = plan_card(read_card(path, library))
    return run_plan(plan, out or default_out(path), exe, parallel=parallel, log=log)
