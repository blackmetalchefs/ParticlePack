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
    shape = "polyhedron"                # "sphere" (default), "polyhedron" or "clump" (spec 9.3)
    shape_settings = { Corners = 12, Elongation = 1.4, Variation = 0.3 }
    # or  shape_file = "grain.csv"      (rows x,y,z for a polyhedron, x,y,z,r for a clump)
    # or  shape_from = { aspect = 1.4, circularity = 0.8, solidity = 0.96, outlines = 300 }
    #     (SEM outline statistics, medians or one value per outline -> shapes.suggest_settings;
    #     shape_settings then overrides single suggested settings)

    [run]
    mode = "pour+tap"                   # "pour" or "pour+tap"
    # Optional overrides of the automatic choices (each is explained in choices.txt):
    # seeds = 3, taps = 50, tap_height_coarse = 1.0, plateau = false, plateau_change = 0.002,
    # plateau_window = 10, friction = 0.5, unit_um = 45, width_coarse = 8, height_coarse = 6,
    # grains = 3000, max_grains = 12000, max_fines_cut_percent = 5, parallel = 3, timeout_minutes = 60

    [contact]                           # optional, spec 9.1 (needs a build that has these keys)
    # rolling_resistance = 0.1
    # surface_energy_J_m2 = 0.05  (adhesion_model = "jkr" or "dmt")  or  hamaker_J = 3e-19,
    # separation_nm = 0.4  or  cohesion = 1.0e6 (simulation value);  cohesion_range = 0.02
    # max_angular_velocity = 200        (rad/s; chosen automatically with rolling resistance or cohesion)
    # time_step_floor = 0.0025          (the smallest Fixed Delta Time the tool may choose)
    # cohesion_over_limit = "cap"       ("cap" or "refuse": what to do when even the floor is not enough)

    [parameters]                        # optional: parameter-file keys written as given
    # "Settle Max Time" = 40
    # "Grain Bounciness" = 0.1          # "Grain <setting>" applies to every powder's grain group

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
4. When N exceeds `max_grains` (12000 by default: a 3-seed sphere card of that size with plateau
   tapping is estimated at about an hour, all seeds at once with one job worker each; the old 4000,
   set when runs were slowed by thread contention, ran fine-rich blends 3 to 5 coarse diameters
   wide with 5 to 10 % of their volume cut; in the one comparison done so far such narrow,
   fines-cut whole-pack runs read low by roughly 5 to 15 percentage points against measured tap
   density, and no contact setting closed the gap),
   in order: (a) narrow the container, but not below 5 coarse diameters; (b) cut the fine tail: drop
   the fewest finest rows that bring N under the limit, removing at most `max_fines_cut_percent` =
   5 % of the volume, then widen again as far as the cut allows (up to the target); (c) narrow
   further, to no less than 3 coarse diameters. Below 3 the card is refused (raise max_grains or the
   fines cut). Each step taken is a warning in choices.txt and in the report, and so is any width
   under 5 coarse diameters.
5. Container height: 1.5 x the expected poured pack height + 2 units, rounded up to 0.5, so a pack
   poured at the expected packing stays below the rim: 0.55, or 0.30 with cohesion on (a strongly
   cohesive pack poured at 0.28); `[run] poured_packing` sets it. A looser pack can still stand above
   the rim, and the report flags it overfilled.
6. Seeds: 3; 5 when the blend's expected number of grains coarser than its volume D50 is below 50
   (fewer coarse grains make the coarse volume share vary from seed to seed). Seeds are 1, 2, 3...
   so the same card repeats exactly.
7. Taps: 50 taps of 1 coarse diameter (in units), tap rate 0.8 per simulated second; the
   validation found tap count and height move the result by 1 pp or less. With `plateau = true`
   (ASTM B527 / ISO 3953: tap until the volume no longer changes) tapping stops at the plateau of
   spec 9.2 and `taps` is the most allowed: PLATEAU_TAPS by default, and never fewer than
   2 x `plateau_window` (the program's rule). `plateau_change` and `plateau_window` set the rule.
8. Friction 0.5, static and dynamic, grains and container (validation: Ti-6Al-4V on itself is 0.3
   to 0.5; 0.05 makes the poured pack already randomly close packed).
9. One grain group per powder, with that powder's density, its rows of the blend PSD and its number
   share of the grains, so a blend of two materials keeps each grain's own density. Use Volume
   Proportion = False. A fines cut removes weight from the finer powders: the weight split in the
   run is stored beside the card's, and a warning is given when they differ by more than 0.5 wt %.
10. Runs: every seed at once (`parallel`; at most PARALLEL_MAX = 8 and the logical cores: with one
    job worker per run, the program's batch default, runs at once barely slow each other); time
    limit per run the longest of 10 minutes + 1 s per grain, 4 x the run-time estimate and 2 x the
    estimate with every tap allowed (a healthy contact-physics seed was once killed at 25 minutes
    on a loaded computer, so the margins are wide); `Max Run
    Time` set 5 % (at least 2 minutes, at most a quarter of the limit) below it so the program
    stops cleanly (exit 5) before it is killed.
    The run-time estimate (`estimate_seconds`) counts physics steps: simulated time (pour at the
    rain rate, settling, taps at the tap rate) / Fixed Delta Time, times the wall cost of one step
    measured for the pack size (`step_seconds`, at least STEP_MIN_S) and factors for the grain
    shapes and the contact physics, plus start-up. The batch build has no frame-rate cap, so Target
    Frame Rate does not matter. Measured on one computer with other runs on it: a factor of 2 off
    on the same computer, more on another.
11. Grain shapes (spec 9.3): each powder's `shape` becomes its group's `Type` and `Parameters`
    (every setting written out, defaults filled in). Sphere, Polyhedron and Clump grains have the
    volume of the sphere of their PSD diameter, so the size data, the weight shares, the grain count
    and the fines cut need no change for shape. A shape file is copied into `shapes/` of the run
    folder and of every seed folder (inside the program's project folder, outside its save folder).
    The program refuses a group whose longest grain, 2 x outer radius x largest diameter, is wider
    than the container, and warns above half the width: the tool estimates the outer radius from
    the settings (`shapes.outer_radius_bound`: the largest of 1000 to 6000 shapes drawn by the
    program's rule, x 1.05, x 1.10 at 8 corners or fewer; a rare drawn grain can still be longer) and widens the container to at
    least twice the longest grain; with `width_coarse` given it warns instead (a seed can then be
    refused, exit 2), and refuses a grain wider than the container.
12. Contact (spec 9.1): cohesion with any Polyhedron powder is refused (the program refuses it,
    exit 2): give that powder shape = "clump", or run without cohesion. The cohesion step ratio s of
    the smallest grain run of each group (after the fines cut, with its density) must stay under the
    program's limit for the group's grain type (physical.step_ratio_limit: Clump 0.05, every other
    type 0.5, and 0.005 for every type with a Bounciness above 0). The tool aims at STEP_SAFETY =
    0.9 of each group's own limit, a margin: the program computes s itself for every group and
    refuses the run when any is above its limit. Above it: (a) `Fixed Delta Time` is lowered until
    every group is at or under its target, as far as
    `time_step_floor` (TIME_STEP_FLOOR = 0.0025, a quarter of 0.01: up to 16 times the cohesion, for
    about 4 times the run time), with `Deposition Rate Per Sec` held at the default run's rain rate,
    min(the template's 100, 1 / (0.01 x Time Scale)) = 20 grains per simulated second; (b) then the
    cohesion is capped at the value that passes every group, and the Bond numbers asked and run are
    written down; `cohesion_over_limit = "refuse"` refuses instead. choices.txt names the group that
    sets the step or the cap and its limit; sticky clumps cap about ten times earlier than spheres.
    `Cohesion Range` is never changed. Rolling resistance acts on Sphere grains only: the tool names
    the powders that get none, and with no Sphere powder it counts as off. With rolling resistance
    (on spheres) or cohesion on, Max Angular Velocity is
    2 x sqrt(2 g H) / d_min (rounded up, at least 7): the spin of the finest grain rolling at the
    speed of a free fall from the top of the container (H, its height); the prefabs' 7 rad/s would
    stop such a grain rolling at 7 d/2 units/s and make it slide instead.
'''
from __future__ import annotations

import concurrent.futures as cf
import datetime as _dt
import json
import math
import os
import re
import shutil
import time
from dataclasses import dataclass, field

import numpy as np

from . import importers, physical
from . import psd as P
from . import shapes as SH
from .library import Library, LibraryError, nearest, unknown_key_message
from .params import Params, fmt_number
from .tomlio import TomlError, load_toml

TOP_KEYS = {"title", "library", "powder", "run", "contact", "parameters"}
POWDER_KEYS = {"name", "file", "weight_percent", "density_g_cm3", "label", "format", "basis",
               "columns", "sizes", "edge_side", "sheet", "column", "mesh", "pan_lower_um",
               "weight_column", "unit_um", *SH.SHAPE_KEYS}
RUN_KEYS = {"mode", "seeds", "taps", "tap_height_coarse", "plateau", "plateau_change", "plateau_window",
            "friction", "unit_um", "width_coarse", "height_coarse", "grains", "max_grains",
            "max_fines_cut_percent", "parallel", "timeout_minutes", "poured_packing"}
CONTACT_KEYS = {"rolling_resistance", "cohesion", "surface_energy_J_m2", "adhesion_model",
                "hamaker_J", "separation_nm", "cohesion_range", "max_angular_velocity",
                "time_step_floor", "cohesion_over_limit"}
MODES = ("pour", "pour+tap")
OVER_LIMIT = ("cap", "refuse")

DT_DEFAULT = 0.01             # the template's Fixed Delta Time
RANGE_DEFAULT = 0.02          # the program's Cohesion Range
TIME_STEP_FLOOR = 0.0025      # the smallest Fixed Delta Time the tool chooses by itself
STEP_SAFETY = 0.9             # aim at this share of the program's step-ratio limit
SETTLE_MAX_COHESIVE = 60.0    # Settle Max Time with cohesion on (the template's 30 s missed the
                              # settle rule in about 1 seed of 3 at Bond numbers of 20 and up), and
SETTLE_LARGE_GRAINS = 3000    # above this many grains (the final settle took 21 to 22 simulated s at
                              # 4000 and 8000 grains, against 7 to 8 for the poured one, and missed
                              # 30 s at 8000 and 16000)
LONG_RUN_S = 7200.0           # warn when the estimate per seed is above this
UNIT_RANGE = (0.7, 1.5)       # coarse diameter in units outside this: a warning (tolerances are in units)
G_PROGRAM = 9.81              # the program's gravity (BuildWorld.Gravity: |Physics.gravity.y|, Unity's 9.81)
TAP_RATE_MARGIN = 0.98        # the tap rate chosen is at most this share of the fastest the program allows
CORE_MARGIN_COARSE = 1.5      # the report's core margin (report.CORE_MARGIN_COARSE), for the thin-core warning
PREFAB_SPIN = 7.0             # the grain prefabs' Max Angular Velocity (rad/s)
PLATEAU_TAPS = 200            # most taps with plateau = true when taps is not given
PLATEAU_TAPS_EXPECTED = 60    # taps the run-time estimate assumes with plateau = true
PLATEAU_WINDOW = 10           # the program's Tap Plateau Window
PLATEAU_CHANGE = 0.002        # the program's Tap Plateau Change
# [parameters] keys the tool divides by: they must be positive numbers (true/false is not one)
POSITIVE_PARAMS = ("Fixed Delta Time", "Time Scale", "Target Frame Rate", "Tap Rate", "Deposition Rate Per Sec")
TAP_STANDARDS = "ASTM B527 / ISO 3953 (tap until the volume no longer changes)"

DEFAULTS = {"seeds": 3, "taps": 50, "tap_height_coarse": 1.0, "friction": 0.5, "width_coarse": 8.0,
            "height_coarse": 6.0, "max_grains": 12000, "max_fines_cut_percent": 5.0,
            "tap_rate": 0.8}
PHI_COUNT = 0.60
PHI_POUR = 0.55
PHI_POUR_COHESIVE = 0.30   # expected poured packing with cohesion on (a strongly cohesive pack poured at 0.28)
MIN_WIDTH = 5.0
FLOOR_WIDTH = 3.0
MIN_GRAINS = 200
WEIGHT_SHIFT_WARN = 0.5   # wt %: warn when the run's weight split moves this far from the card's
WIDTH_TOL = 0.01      # widths are rounded to 3 figures; 1 % below a limit still counts as at it

# parameter-file keys the card may set through [parameters]
SPEC_NEW_KEYS = {"Random Seed", "Settle Max Time", "Settle Speed Threshold", "Settle Hold Time",
                 "Max Run Time", "Save Poured State", "Tap Count", "Tap Height", "Tap Rate",
                 "Shake After Deposition", "Shake Frequency", "Shake Duration", "Lid During Agitation",
                 "Rolling Resistance", "Cohesion", "Cohesion Range", "Max Angular Velocity",  # 9.1
                 "Tap Until Plateau", "Tap Plateau Change", "Tap Plateau Window"}  # spec 9.2
SPEC_91_92 = {"Rolling Resistance", "Cohesion", "Cohesion Range", "Max Angular Velocity",
              "Tap Until Plateau", "Tap Plateau Change", "Tap Plateau Window"}
# keys the tool sets itself, with the card key that controls them
OWNED = {"Grain Count Goal": "[run] grains", "Container Scale": "[run] width_coarse / height_coarse",
         "Container Type": None, "Modify Scale Automatically": None, "Number of Beds": None,
         "Use Volume Proportion": None, "PDF Folder Name": None, "Save Folder Name": None,
         "Project Folder Path": None, "Random Seed": "[run] seeds", "Tap Count": "[run] taps",
         "Tap Height": "[run] tap_height_coarse", "Save Poured State": "[run] mode",
         "Tap Until Plateau": "[run] plateau", "Cohesion": "[contact]",
         "Rolling Resistance": "[contact] rolling_resistance",
         "Cohesion Range": "[contact] cohesion_range", "Max Run Time": "[run] timeout_minutes",
         "Max Angular Velocity": "[contact] max_angular_velocity",
         "Tap Plateau Change": "[run] plateau_change", "Tap Plateau Window": "[run] plateau_window",
         "Grain Type": "shape = \"polyhedron\" or \"clump\" on each [[powder]]",
         "Grain Parameters": "shape_settings or shape_file on each [[powder]]",
         "Grain PDF": None, "Grain Proportion": None, "Grain Density": None, "Grain Name": None,
         "Grain PDF Multiplier": None, "Grain PDF Offset": None, "Grain Count": None}


class CardError(ValueError):
    pass


def check_parallel(n: int, where: str) -> int:
    """n runs at once, refused above PARALLEL_MAX or the logical cores of this computer."""
    cores = os.cpu_count() or 1
    if n > PARALLEL_MAX:
        raise CardError(f"{where} = {n} is more than the limit of {PARALLEL_MAX} runs at once (PARALLEL_MAX)")
    if n > cores:
        raise CardError(f"{where} = {n} is more than the {cores} logical cores of this computer")
    return n


# Hard limits on what a card may ask (a card over one is refused by `card check`, naming the limit)
GRAINS_MAX = 50000            # grains per pack ([run] grains and max_grains)
SEEDS_MAX = 20                # seeds per card
TIMEOUT_MAX_MINUTES = 2880    # [run] timeout_minutes and the computed time limit per run (two days)
CARD_TIME_MAX_MINUTES = 5760  # batches of seeds x the time limit per run, for the whole card (four days)
TAPS_MAX = 5000               # [run] taps ("Tap Count" is set by the tool from it)
TIME_KEYS = ("Fixed Delta Time", "Time Scale", "Deposition Rate Per Sec", "Tap Rate", "Settle Max Time")
# parameter-file keys of the shake (spec 8): a card models a pour and taps only
SHAKE_KEYS = ("Shake After Deposition", "Shake Frequency", "Shake Duration", "Lid During Agitation")
# names Windows keeps for devices: a file or folder of that name (any extension) is the device
_DEVICE_NAMES = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(10)), *(f"lpt{i}" for i in range(10))}
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def is_device_name(name: str) -> bool:
    """True for a Windows device name such as NUL, CON or COM1, with or without an extension."""
    return name.split(".", 1)[0].strip().lower() in _DEVICE_NAMES


def is_network_or_device_path(value: str) -> bool:
    """True for a UNC path (\\\\server\\share, //server/share) or a device path (\\\\.\\, \\\\?\\): the
    tool refuses these before any file-system call touches them, unless --allow-outside is given."""
    s = str(value).replace("/", "\\")
    return s.startswith("\\\\")


def contained_path(value: str, base: str, roots, what: str, allow_outside: bool = False) -> str:
    """The absolute path of a file a card names (`value`, relative to the card's folder `base`). By
    default it must resolve (links followed) inside one of the folders `roots` (the card's folder and
    the --library folder); UNC and device paths are refused before the file system is touched.
    allow_outside (the command-line switch --allow-outside) lifts both rules."""
    from .runner import real_path
    if allow_outside:
        return os.path.normpath(value if os.path.isabs(value) else os.path.join(base, value))
    if is_network_or_device_path(value):
        raise CardError(f"{what} {value!r} is a network (UNC) or device path; copy the file into the card's "
                        "folder, or pass --allow-outside on the command line")
    if is_device_name(os.path.basename(value.replace("\\", "/"))):
        raise CardError(f"{what} {value!r} is a Windows device name; rename the file")
    full = real_path(value if os.path.isabs(value) else os.path.join(base, value))
    for root in roots:
        r = real_path(root)
        prefix = os.path.normcase(r if r.endswith(os.sep) else r + os.sep)
        if os.path.normcase(full) == os.path.normcase(r) or os.path.normcase(full).startswith(prefix):
            return full
    fix = ("give the library folder with --library on the command line, " if what.endswith(": library")
           else "copy it beside the card, ")
    raise CardError(f"{what} {value!r} is outside the card's folder" + (" and the library folder" if len(roots) > 1 else "")
                    + "; " + fix + "or pass --allow-outside on the command line (cards from "
                    "others should stay contained)")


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
    shape: dict | None = None         # shapes.parse_shape, or None for spheres
    shape_source: str = ""            # "card", "library" or "" (sphere by default)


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


def read_card(path: str, library: str | None = None, allow_outside: bool = False) -> Card:
    """Read and check a card. Every problem is a CardError naming the key or the powder.

    library: a library folder from the command line; a relative path is taken from the current
    folder, as is $PARTICULA_LIBRARY. The card's own `library` key is taken from the card's
    folder. Order: this argument, the card's key, the environment variable.
    Files the card names (`file`, `shape_file`, `library`) must lie inside the card's folder or
    the library folder given on the command line (or $PARTICULA_LIBRARY); UNC and device paths are
    refused. allow_outside (--allow-outside, command line only) lifts this (`contained_path`)."""
    if not allow_outside and is_network_or_device_path(path):
        raise CardError(f"{path}: a network (UNC) or device path; copy the card to this computer, or pass "
                        "--allow-outside")
    try:
        doc = load_toml(path)
    except TomlError as exc:
        raise CardError(str(exc)) from None
    _check_keys(doc, TOP_KEYS, path)
    base = os.path.dirname(os.path.abspath(path))
    roots = [base]
    if library is not None:
        lib_dir = os.path.abspath(_text(library, "library", "--library"))
        roots.append(lib_dir)
    elif "library" in doc:
        lib_dir = contained_path(_text(doc["library"], "library (a folder path)", path), base, roots,
                                 f"{path}: library", allow_outside)
    elif os.environ.get("PARTICULA_LIBRARY"):
        lib_dir = os.path.abspath(os.environ["PARTICULA_LIBRARY"])
        roots.append(lib_dir)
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
        elif k in ("friction", "plateau_change"):
            checked[k] = _num(v, k, w, positive=False, minimum=0)
        elif k == "plateau_window":
            checked[k] = _num(v, k, w, integer=True, minimum=1)
        else:
            checked[k] = _num(v, k, w)
    if "poured_packing" in checked and not 0.1 <= checked["poured_packing"] <= 0.74:
        raise CardError(f"{w}: poured_packing = {checked['poured_packing']:g} must be a packing fraction "
                        "between 0.1 and 0.74 (the expected poured packing that sets the container height)")
    if not checked.get("plateau") and ("plateau_change" in checked or "plateau_window" in checked):
        raise CardError(f"{w}: plateau_change and plateau_window go with plateau = true")
    if checked.get("plateau") and mode != "pour+tap":
        raise CardError(f"{w}: plateau = true needs mode = \"pour+tap\"")
    if checked.get("plateau") and "taps" in checked:
        win = checked.get("plateau_window", PLATEAU_WINDOW)
        if checked["taps"] < 2 * win:
            raise CardError(f"{w}: taps = {checked['taps']} with plateau = true: the program needs at least "
                            f"2 x plateau_window = {2 * win} taps (it compares two windows of {win} taps); "
                            "raise taps or lower plateau_window")
    if checked.get("seeds") is not None and checked["seeds"] > SEEDS_MAX:
        raise CardError(f"{w}: seeds = {checked['seeds']} is more than the limit of {SEEDS_MAX} (SEEDS_MAX)")
    for k in ("grains", "max_grains"):
        if checked.get(k) is not None and checked[k] > GRAINS_MAX:
            raise CardError(f"{w}: {k} = {checked[k]} is more than the limit of {GRAINS_MAX} grains per pack "
                            "(GRAINS_MAX)")
    if checked.get("parallel") is not None:
        check_parallel(checked["parallel"], w + ": parallel")
    if checked.get("taps", 0) > TAPS_MAX:
        raise CardError(f"{w}: taps = {checked['taps']} is more than the limit of {TAPS_MAX} (TAPS_MAX)")
    if checked.get("timeout_minutes", 0) > TIMEOUT_MAX_MINUTES:
        raise CardError(f"{w}: timeout_minutes = {checked['timeout_minutes']:g} is more than the limit of "
                        f"{TIMEOUT_MAX_MINUTES} minutes (TIMEOUT_MAX_MINUTES)")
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
              "cohesion_range", "max_angular_velocity", "time_step_floor"):
        if k in contact:
            _num(contact[k], k, f"{path} [contact]", positive=k in ("hamaker_J", "separation_nm",
                                                                    "surface_energy_J_m2", "cohesion_range",
                                                                    "max_angular_velocity", "time_step_floor"),
                 minimum=0)
    if "time_step_floor" in contact and contact["time_step_floor"] > DT_DEFAULT:
        raise CardError(f"{path} [contact]: time_step_floor = {contact['time_step_floor']:g} is above the default "
                        f"Fixed Delta Time {DT_DEFAULT:g}; give {DT_DEFAULT:g} to keep the default step, or less")
    if "cohesion_over_limit" in contact and contact["cohesion_over_limit"] not in OVER_LIMIT:
        near = nearest(str(contact["cohesion_over_limit"]), OVER_LIMIT)
        raise CardError(f"{path} [contact]: cohesion_over_limit must be \"cap\" or \"refuse\""
                        + (f"; did you mean {near[0]!r}?" if near else ""))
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
        off = {"Shake After Deposition": False, "Shake Transversely": False, "Shake Rotationally": False,
               "Shake Duration": 0}
        if k in off or k == "Shake Frequency":
            turns_off = k in off and (v is False if isinstance(off[k], bool) else
                                      (not isinstance(v, bool) and isinstance(v, (int, float)) and v == 0))
            if not turns_off:
                raise CardError(f"{path} [parameters]: {k!r} = {v!r}: cards model a pour and taps only, and the "
                                "report has no state for a shaken pack; for a shake, write a parameter file and run "
                                "the program with it directly (-params)"
                                + (f"; only {k!r} = {str(off[k]).lower() if isinstance(off[k], bool) else off[k]} "
                                   "(no shake) is accepted" if k in off else ""))
        if k == "Grain Scale":
            raise CardError(f"{path} [parameters]: \"Grain Scale\" changes the grain size after the container "
                            "and the grain count were chosen, so cards refuse it; for elongated or flat grains "
                            "give a powder shape = \"polyhedron\" with Elongation and Flatness")
        if k in POSITIVE_PARAMS and (isinstance(v, bool) or not isinstance(v, (int, float))
                                     or not math.isfinite(v) or v <= 0):
            raise CardError(f"{path} [parameters]: {k!r} = {v!r} must be a positive number "
                            "(the tool divides by it for the time step, rain rate and run time)")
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
        if "unit_um" in p:
            _num(p["unit_um"], "unit_um (microns per value of a diameter list)", where)
        if "weight_column" in p and (isinstance(p["weight_column"], bool)
                                     or not isinstance(p["weight_column"], (str, int))
                                     or (isinstance(p["weight_column"], str) and not p["weight_column"].strip())):
            raise CardError(f"{where}: weight_column must be a header (text) or a column number (from 0)")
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
                                  "pan_lower_um", "weight_column", "unit_um") if k in p}

        def inside(f, what=f"{where}: shape_file"):
            return contained_path(f, base, roots, what, allow_outside)
        try:
            card_shape = SH.parse_shape(p, where, base, resolve=inside)
        except ValueError as exc:
            raise CardError(str(exc)) from None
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
            if card_shape is not None:
                shape, shape_src = card_shape, "card" + (" (replaces the library's)" if pw.shape else "")
            else:
                shape, shape_src = pw.shape, ("library" if pw.shape else "")
            uses.append(PowderUse(label, wp, d_use, pw.size, src, pw.material,
                                  "card" if dens is not None else pw.density_source, shape, shape_src))
        else:
            f = p["file"]
            fp = contained_path(f, base, roots, f"{where}: file", allow_outside)
            if dens is None:
                raise CardError(f"{where}: file {f!r} needs density_g_cm3 (the material's true density)")
            try:
                sd = importers.read(fp, p.get("format", "auto"), **opts)
            except ValueError as exc:
                raise CardError(f"{where}: {exc}") from None
            label = p.get("label", os.path.splitext(os.path.basename(f))[0])
            uses.append(PowderUse(label, wp, dens, sd, f"file {f}", "", "card", card_shape,
                                  "card" if card_shape else ""))
    total = sum(u.weight_percent for u in uses)
    if abs(total - 100) > 0.5:
        raise CardError(f"{path}: weight_percent of the powders sums to {total:g}, not 100 "
                        f"({', '.join(f'{u.label} {u.weight_percent:g}' for u in uses)})")
    labels = [u.label for u in uses]
    for u in uses:
        if not NAME_RE.fullmatch(u.label):
            raise CardError(f"{path}: powder label {u.label!r} must be letters, digits, '-', '_' or '.' "
                            "(it names a file); set label = \"...\"")
        if u.label.endswith("."):
            raise CardError(f"{path}: powder label {u.label!r} must not end in a dot")
        if is_device_name(u.label):
            raise CardError(f"{path}: powder label {u.label!r} is a Windows device name (it names a file); "
                            "set label = \"...\"")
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
    contact: dict = field(default_factory=dict)
    fit: dict | None = None
    estimate: dict | None = None
    plateau: dict | None = None
    time_step: float = DT_DEFAULT
    tap_rate: float = 0.8
    frictions: dict = field(default_factory=dict)      # grain and container friction as written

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
                         f"{g['volume_share'] * 100:.4g} % of the solid volume; grains: {shape_summary(g)}")
        lines.append("")
        lines.append("Size data, as read (every assumption the reader made):")
        for g in self.groups:
            lines.append(f"- {g['label']} ({g.get('size_format') or 'size data'}):")
            if g.get("as_read"):
                lines.append(f"    {as_read_text(g['as_read'])}")
            lines += [f"    {n}" for n in g.get("size_notes") or ["(no notes)"]]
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
                "cohesion": self.cohesion, "contact": self.contact, "fit": self.fit,
                "estimate": self.estimate, "plateau": self.plateau, "time_step": self.time_step,
                "tap_rate": self.tap_rate, "frictions": self.frictions,
                "parameters_from_card": {k: v for k, v in self.card.parameters.items()},
                "parameters_written": self.stated_parameters()}

    def stated_parameters(self) -> dict:
        """The parameter-file values the choices and the report state, read back from the finished
        parameter file (so a [parameters] override shows as run)."""
        if self.params is None:
            return {}
        keys = list(STATED_KEYS) + [f"Bed 1 Grain {k} {x}" for k in range(1, len(self.groups) + 1)
                                    for x in ("Dynamic Friction", "Static Friction", "Bounciness")]
        out = {}
        for k in keys:
            v = self.params.get(k)
            if v is not None:
                out[k] = v
        return out


def duration(seconds, figures=2) -> str:
    """Seconds as minutes, or as hours above 100 minutes."""
    if seconds > 6000:
        return f"{seconds / 3600:.{figures}g} hours"
    return f"{seconds / 60:.{figures}g} minutes"


def summary_line(plan) -> str:
    """One line for the end of `card check`: grains, seeds, warnings and the run-time estimate."""
    est = plan.estimate or {"seconds": 0.0}
    n_seeds = len(plan.seeds)
    par = max(1, min(plan.parallel, n_seeds))
    total = math.ceil(n_seeds / par) * est["seconds"]
    return (f"Summary: {plan.grains} grains, {n_seeds} seeds ({par} at a time), {len(plan.warnings)} warning(s); "
            f"estimated run time about {duration(est['seconds'])} per seed, {duration(total)} in all "
            "(rough: a factor of 2 either way, more on a busy or slower computer; see 'Run time' above)")


def shape_summary(g: dict) -> str:
    """One line: the grain type and its settings or files, as the parameter file gets them."""
    sh = g.get("shape") or {"type": "Sphere"}
    if sh["type"] == "Sphere":
        return "Sphere" + (" (shape from the card)" if g.get("shape_source") == "card" else "")
    how = (f"files {', '.join(os.path.basename(f) for f in sh['files'])}" if sh.get("files")
           else sh["parameters"])
    src = {"card": "", "library": ", from the library"}.get(g.get("shape_source", ""), f", {g.get('shape_source')}")
    if sh.get("suggested"):
        src += ", suggested from outline statistics"
    return f"{sh['type']} ({how}{src})"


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
    if not UNIT_RANGE[0] <= dc <= UNIT_RANGE[1]:
        warns.append(f"[run] unit_um = {unit_um:g} um makes the coarse diameter {dc:.3g} units, outside "
                     f"{UNIT_RANGE[0]:g} to {UNIT_RANGE[1]:g}: the program's settle threshold (0.02 units/s), "
                     "contact offset (0.01 units) and Cohesion Range are fixed in units, so results shift with "
                     "the unit (on a 40 um powder, unit_um = 400 moved the poured packing by 2.6 points); leave "
                     "unit_um out for 1 unit = the coarse diameter")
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
                                    + ("grains (it fixes the count), lower height_coarse, or raise max_fines_cut_percent"
                                       if fixed_n is not None else "max_grains or max_fines_cut_percent"))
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
    width = _sig3(width)
    # irregular grains: the program's fit rule (spec 9.3)
    fit = _fit_container(card, d, labels, keep, dc)
    if fit is not None:
        fit["width_before"] = width
        if width < fit["width_ok"] * (1 - 1e-9):
            if "width_coarse" in r:
                if width < fit["longest"]:
                    raise CardError(f"{card.path} [run]: width_coarse = {n_w:g} gives a container {width:.4g} units "
                                    f"wide, but the longest {fit['powder']} grain may be {fit['longest']:.3g} units "
                                    f"long ({fit['text']}); the program refuses a grain longer than the width. "
                                    f"Raise width_coarse to at least {math.ceil(fit['width_ok'] / dc * 10) / 10:g} "
                                    "or leave it out")
                warns.append(f"the longest {fit['powder']} grain may be {fit['longest']:.3g} units long, more than "
                             f"half the container's width {width:.4g} ({fit['text']}): such grains bridge the "
                             "container and pack looser, and a seed whose program draws a grain longer than the "
                             "width is refused (exit 2) ([run] width_coarse; leave it out and the tool widens the "
                             f"container to {math.ceil(fit['width_ok'] / dc * 10) / 10:g} coarse diameters)")
            else:
                new = _ceil_sig3(math.ceil(fit["width_ok"] / dc * 10 - 1e-9) / 10 * dc)
                need_new = grains_needed(new, H, vbar)
                if fixed_n is None:
                    N = min(cap, max(MIN_GRAINS, int(math.ceil(need_new - 1e-9))))
                warns.append(f"container widened from {width / dc:.3g} to {new / dc:.3g} coarse diameters for the "
                             f"{fit['powder']} grains: the longest may be {fit['longest']:.3g} units ({fit['text']}), "
                             "and the program warns above half the width and refuses above the width"
                             + (f"; {need_new:.0f} grains would fill the pack height, {N} are used" if need_new > N + 0.5
                                else "") + " ([run] width_coarse)")
                # the width entries written before the fit step are stale now
                for i, (k, v) in enumerate(choices):
                    if k == "Container width":
                        choices[i] = (k, f"{new / dc:.3g} coarse diameters = {new:.4g} units, widened for the "
                                         f"{fit['powder']} grains (see 'Container fit for irregular grains'; before "
                                         f"the fit step: {v})")
                for i, w in enumerate(warns):
                    if "the container was narrowed to" in w:
                        warns[i] = w + f"; it was then widened to {new / dc:.3g} for the {fit['powder']} grains"
                if new >= MIN_WIDTH * dc * (1 - WIDTH_TOL):
                    warns[:] = [w for w in warns if not w.startswith("narrow container")]
                width = new
        fit["width"] = width
        if "width_coarse" in r and width >= fit["width_ok"] * (1 - 1e-9) and fit.get("estimated"):
            warns.append(f"[run] width_coarse is given, so the tool does not widen the container for the "
                         f"{fit['powder']} grains: their longest is estimated at {fit['longest']:.3g} units against a "
                         f"width of {width:.4g}, but the program draws its own shapes, and a seed that draws a grain "
                         "longer than the width is refused (exit 2); leave width_coarse out to let the tool keep "
                         "a margin")
        choices.append(("Container fit for irregular grains", f"longest grain {fit['longest']:.3g} units "
                        f"({fit['text']}); the tool makes the container ({width:.4g} units) at least twice that, "
                        "because the program refuses a grain longer than the width and warns above half of it. "
                        + ("The outer radius is measured on the shape files." if not fit.get("estimated") else
                           "The outer radius is an estimate, not a bound: the largest of "
                           f"{fit['samples']} shapes drawn by the program's rule (shapes.outer_radius_bound: "
                           f"10 x Shapes x seeds, 1000 to 6000), x {SH.FIT_MARGIN} (x {SH.FIT_MARGIN_LOW_CORNERS} at 8 "
                           "corners or fewer), at most the largest the program's rules allow; the program draws its own "
                           "shapes, so a rare one can be longer and that seed is then refused (exit 2)")))
    choices.append(("Grains", f"{N} requested" + (" ([run] grains)." if fixed_n is not None else
                                                  f" (rule above; at least {MIN_GRAINS}, at most "
                                                  f"[run] max_grains = {max_grains}).")))
    cohesive = bool(_cohesion(card, unit_um)[0])
    phi_pour = r.get("poured_packing", PHI_POUR_COHESIVE if cohesive else PHI_POUR)
    exp_h = N * vbar / (phi_pour * math.pi / 4.0 * width * width)
    height = max(4.0, _ceil_half(1.5 * exp_h + 2.0))
    tall = N * vbar / (PHI_COUNT * math.pi / 4 * width ** 2) / dc
    if tall > 1.5 * n_h or tall < n_h / 1.5:
        warns.append(f"the pack is expected to be about {tall:.3g} coarse diameters tall, not the "
                     f"{n_h:g} of [run] height_coarse, because "
                     + ("[run] grains fixes the grain count" if fixed_n is not None else
                        f"of the minimum of {MIN_GRAINS} grains" if N == MIN_GRAINS else "of the grain limit")
                     + "; change width_coarse or grains to follow it")
    choices.append(("Container height", f"{height:g} units: 1.5 x the expected poured pack height "
                    f"({exp_h:.3g} units at a packing of {phi_pour:g}"
                    + (" ([run] poured_packing)" if "poured_packing" in r else
                       f" (rule: {PHI_POUR_COHESIVE:g} with cohesion on, else {PHI_POUR:g}; [run] poured_packing)")
                    + ") + 2, so a pack poured at that packing stays below the rim; a looser pack can stand "
                    "above it, and the report then flags it overfilled. "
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
             "grains_expected": int(round(N * share)),   # Python's round = Mathf.RoundToInt (half to even)
             "size_format": u.size.format,
             "size_source": u.size.source, "size_notes": list(u.size.notes),
             "as_read": size_as_read(u.size),
             "shape": u.shape if (u.shape and u.shape["type"] != "Sphere") else None,
             "shape_source": u.shape_source}
        if g["shape"] is not None:
            g["shape"] = dict(g["shape"], outer_radius_bound=_outer_bound(u, r.get("seeds", 5)))
        groups.append(g)
        warns += [f"powder {u.label}: {n[len('warning: '):]}" for n in u.size.notes if n.startswith("warning")]
        if g["grains_expected"] == 0:
            n_min = math.floor(0.5 / share) + 1
            raise CardError(f"{card.path}: powder {u.label} gets no grains: its number share {share * 100:.3g} % of "
                            f"{N} grains is {N * share:.2g}, which the program rounds to 0. Give [run] grains of at "
                            f"least {n_min} (or raise max_grains, width_coarse or height_coarse so the rule asks "
                            "that many), or leave the powder out")
        if g["grains_expected"] < 20:
            warns.append(f"powder {u.label} gets only {g['grains_expected']} grains (number share "
                         f"{share * 100:.3g} %), the same count in every seed (the program fixes each powder's "
                         "count); the sizes drawn vary from seed to seed, so its weight share of the pack varies "
                         "(the report gives it per seed)")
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
    # a core a fraction of a grain tall reads high: density.core_region warns under 2 x D43 and the
    # report then uses the whole pack; say so before the run (expected tapped height, the report's margins)
    d43 = float(np.sum(pk * dk ** 4) / np.sum(pk * dk ** 3))
    core_h = tall * dc - 2 * CORE_MARGIN_COARSE * dc
    if core_h < 2 * d43:
        need_h = 2 * CORE_MARGIN_COARSE + 2 * d43 / dc
        warns.append(f"thin core likely: the tapped pack is expected about {tall:.3g} coarse diameters tall, so the "
                     f"report's core ({CORE_MARGIN_COARSE:g} coarse diameters from floor and surface) would be "
                     f"{max(core_h, 0.0) / dc:.2g} coarse diameters tall, under 2 volume-weighted diameters "
                     f"({2 * d43 / dc:.2g}), and the report would use the whole pack. For a core, raise [run] "
                     f"height_coarse (or grains) to a pack at least {math.ceil(need_h * 10) / 10:g} coarse diameters tall")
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
    shaped = [g for g in groups if g["shape"]]
    if shaped:
        choices.append(("Grain shapes", "; ".join(f"{g['label']}: {shape_summary(g)}" for g in groups)
                        + ". Sphere, Polyhedron and Clump grains have the volume of the sphere of their PSD "
                        "diameter (spec 9.3), so the size data, the weight shares, the grain count and the fines "
                        "cut are the same as for spheres (shape, shape_settings, shape_file or shape_from on the "
                        "[[powder]])"))
        for g in shaped:
            sh = g["shape"]
            if sh.get("suggested"):
                sug = sh["suggested"]
                over = sh.get("overridden") or []
                notes = list(sug["notes"])
                if not any(isinstance(v, list) for v in sh["from"].values()):
                    # medians given: suggest_settings saw one value each, so its count notes do not apply
                    n_out = sh["from"].get("outlines")
                    notes = ([f"medians given" + (f" of {n_out} outlines" if n_out else " (number of outlines not given)")]
                             + (["fewer than 100 outlines: the medians are uncertain by several per cent"]
                                if n_out is not None and n_out < 100 else [])
                             + notes[-1:])
                choices.append((f"Shape of {g['label']} from outline statistics",
                                f"{sug['type']} {sh['parameters']}, from {_stats_text(sh['from'])} "
                                f"(shapes.suggest_settings: {'; '.join(notes)}; match {sug['match']:.3g}, 0 is exact)"
                                + (f"; {', '.join(over)} from shape_settings" if over else "")
                                + ". The map from 2D outlines to 3D settings is rough: many 3D shapes give the same "
                                "outlines, Flatness cannot be seen in one projection, and circularity depends on "
                                "the image resolution, so treat Corners as good to a factor of 2 and check the "
                                "packing against a measurement ([[powder]] shape_settings overrides any setting)"))
                warns.append(f"powder {g['label']}: grain shape suggested from outline statistics; the map is rough "
                             "(see choices)")
                warns += [f"powder {g['label']}: shape_from: {w}" for w in sug.get("warnings", [])]
    taps = r.get("taps", DEFAULTS["taps"]) if card.mode == "pour+tap" else 0
    tap_h = r.get("tap_height_coarse", DEFAULTS["tap_height_coarse"]) * dc
    tap_rate, tap_rate_text = _tap_rate(card, tap_h) if card.mode == "pour+tap" else (DEFAULTS["tap_rate"], "")
    plateau = None
    if card.mode == "pour+tap" and r.get("plateau"):
        win = r.get("plateau_window", PLATEAU_WINDOW)
        chg = r.get("plateau_change", PLATEAU_CHANGE)
        taps = r["taps"] if "taps" in r else max(PLATEAU_TAPS, 2 * win)
        plateau = {"window": win, "change": chg, "max_taps": taps}
        choices.append(("Taps", f"until the plateau, at most {taps} taps of {tap_h:.3g} unit(s) = "
                        f"{r.get('tap_height_coarse', DEFAULTS['tap_height_coarse']):g} coarse diameter, "
                        f"{tap_rate:g} per simulated second ({tap_rate_text}). As {TAP_STANDARDS}: tapping stops when "
                        f"the mean packing fraction of the last {win} taps is less than {chg:g} x higher than "
                        f"that of the {win} before (spec 9.2; [run] plateau_window, plateau_change). At most "
                        + (f"{taps} ([run] taps)" if "taps" in r else
                           f"{taps} taps (rule: {PLATEAU_TAPS}, and at least 2 x plateau_window as the program "
                           "needs; [run] taps)")
                        + "; a run that reaches the limit without the plateau gives a tapped density that is a "
                        "lower bound"))
    elif card.mode == "pour+tap":
        choices.append(("Taps", f"{taps} taps of {tap_h:.3g} unit(s) = "
                        f"{r.get('tap_height_coarse', DEFAULTS['tap_height_coarse']):g} coarse diameter, "
                        f"{tap_rate:g} per simulated second ({tap_rate_text}; [run] taps, tap_height_coarse; "
                        f"[run] plateau = true taps until the volume no longer changes, as {TAP_STANDARDS})"))
    else:
        choices.append(("Taps", "none (mode = \"pour\")"))
    friction = r.get("friction", DEFAULTS["friction"])
    frictions = {k: _number_param(card, k, friction) for k in FRICTION_KEYS}
    over = [k for k in FRICTION_KEYS if k in card.parameters]
    if len(set(frictions.values())) == 1:
        choices.append(("Friction", f"{frictions[FRICTION_KEYS[0]]:g}, static and dynamic, grains and container "
                        + ("([run] friction)" if not over else f"(from [parameters] {', '.join(over)})")))
    else:
        choices.append(("Friction", "; ".join(f"{k} {v:g}" + (" ([parameters])" if k in over else " ([run] friction)")
                                              for k, v in frictions.items())))
    # every seed at once (one job worker per run makes runs at once nearly free; PARALLEL_MAX)
    parallel = r.get("parallel", max(1, min(n_seeds, PARALLEL_MAX, os.cpu_count() or 1)))
    blend = P.PSD(dk, pk, unit_um, lk.tolist())
    plan = Plan(card, float(unit_um), float(coarse_um), float(width), float(height), N,
                list(range(1, n_seeds + 1)), int(taps), float(tap_h), float(friction), groups, blend,
                rho_s, choices, warns, fines_cut, float(exp_h), int(parallel), 0.0)
    plan.fit, plan.plateau = fit, plateau
    plan.tap_rate, plan.frictions = float(tap_rate), frictions
    plan_contact(plan)
    settle_max = _plan_settle(plan)
    # run time and the time limit
    types = [g["shape"]["type"] if g["shape"] else "Sphere" for g in groups]
    shares = [g["number_share"] for g in groups]
    phys = plan.contact.get("physics_on", False)
    taps_expected = min(taps, max(2 * plateau["window"], PLATEAU_TAPS_EXPECTED)) if plateau else taps
    rates = {"rain": plan.contact["rain_rate"], "tap": plan.tap_rate,
             "time_scale": _number_param(card, "Time Scale", 5.0),
             "frame_rate": _number_param(card, "Target Frame Rate", 30.0)}
    coh = bool(plan.contact.get("cohesion"))
    roll = bool(plan.contact.get("rolling_acts"))
    est = estimate_seconds(N, taps_expected, types, shares, phys, plan.time_step, rates, coh, roll)
    worst_e = estimate_seconds(N, taps, types, shares, phys, plan.time_step, rates, coh, roll) if plateau else est
    worst = worst_e["seconds"]
    # every settle phase at the Settle Max Time in force (one after the pour, one after the taps)
    full_settle = settle_max * (2 if taps > 0 else 1)
    slow = estimate_seconds(N, taps, types, shares, phys, plan.time_step, rates, coh, roll,
                            settle_s=max(SETTLE_SIM_S, full_settle))["seconds"]
    if plateau:
        est["text"] += (f"; with plateau = true the estimate takes {taps_expected} taps (the sphere runs measured "
                        f"reached the plateau after 42 to 46 taps); all {taps} taps would take about "
                        f"{duration(worst)} per run")
    est["worst_seconds"] = worst
    est["slow_seconds"] = slow
    plan.estimate = est
    timeout = r["timeout_minutes"] * 60 if "timeout_minutes" in r else max(600 + 1.0 * N, 4 * est["seconds"],
                                                                           2 * worst, 1.5 * slow)
    if "timeout_minutes" not in r and not timeout <= TIMEOUT_MAX_MINUTES * 60:
        drivers = [f"{N} grains"] + ([f"[run] taps = {taps}"] if taps else [])
        drivers += [f"[parameters] \"{k}\" = {card.parameters[k]!r}" for k in TIME_KEYS if k in card.parameters]
        if plan.time_step < DT_DEFAULT and "Fixed Delta Time" not in card.parameters:
            drivers.append(f"the time step {plan.time_step:g} the cohesion needs ([contact] time_step_floor)")
        raise CardError(f"{card.path}: the time limit per run would be {duration(timeout, 3)}, more than the limit "
                        f"of {TIMEOUT_MAX_MINUTES} minutes (TIMEOUT_MAX_MINUTES); it comes from "
                        + ", ".join(drivers) + ". Lower these (fewer grains through [run] max_grains, fewer taps, "
                        "a larger time step or faster rates), or give [run] timeout_minutes of at most "
                        f"{TIMEOUT_MAX_MINUTES} to run with that limit")
    plan.timeout_s = float(timeout)
    batches = math.ceil(n_seeds / max(1, min(parallel, n_seeds)))
    check_card_time(plan, min(parallel, n_seeds))
    choices.append(("Runs", f"{min(parallel, n_seeds)} at a time ([run] parallel"
                    + ("" if "parallel" in r else f"; rule: every seed at once, at most {PARALLEL_MAX} and the "
                       "logical cores, since a run with one job worker barely slows the others") + f"); time limit "
                    f"{duration(timeout, 3)} per run ([run] timeout_minutes)"
                    + ("" if "timeout_minutes" in r else
                       " (rule: 10 minutes + 1 s per grain, or 4 x the estimate below, or 2 x the estimate for every tap allowed, "
                       f"or 1.5 x the estimate with every tap and every settle phase at Settle Max Time {settle_max:g} s, "
                       "whichever is longest)")))
    choices.append(("Run time (rough)", f"about {duration(est['seconds'])} per run, "
                    f"{duration(batches * est['seconds'])} for all {n_seeds} seeds ({est['text']})"))
    if est["seconds"] > LONG_RUN_S:
        f = est["factors"]
        drivers = [f"{N} grains ({f['size'] * 1000:.2g} ms a physics step)"]
        if f["physics"] > 1 + 1e-9:
            drivers.append(f"the contact physics (x {f['physics']:.2g})")
        if f["shape"] > 1 + 1e-9:
            drivers.append(f"the grain shapes (x {f['shape']:.2g})")
        if f["time_step"] > 1 + 1e-9:
            drivers.append(f"the time step {plan.time_step:g} (x {f['time_step']:.2g} the steps of {DT_DEFAULT:g})")
        warns.append(f"long run: about {duration(est['seconds'])} per seed, from " + ", ".join(drivers)
                     + "; [run] max_grains (fewer grains), [contact] time_step_floor (a longer step, so a lower "
                     "cohesion) and [run] taps (fewer taps) shorten it")
    if est["seconds"] > timeout:
        warns.append(f"the rough run-time estimate ({duration(est['seconds'])}) is above the time limit "
                     f"({duration(timeout, 3)}); raise [run] timeout_minutes or lower the grain count")
    plan.params = build_params(plan)
    return plan


def _round_sig(x, n, up):
    """x rounded up (up=True) or down to n significant figures (x > 0)."""
    e = math.floor(math.log10(x)) - (n - 1)
    m = round(x / 10 ** e, 9)
    m = math.ceil(m) if up else math.floor(m)
    return float(f"{m * 10 ** e:.{n}g}")


def _ceil_sig3(x):
    return _round_sig(x, 3, True)


def _floor_sig3(x):
    return _round_sig(x, 3, False)


def _ceil_sig2(x):
    return _round_sig(x, 2, True)


def _stats_text(st):
    def one(v):
        if isinstance(v, list):
            return f"{len(v)} values, median {float(np.median(v)):.3g}"
        return f"{v:g}"
    parts = [f"{k} {one(st[k])}" for k in SH.STAT_KEYS if k in st]
    if "outlines" in st:
        parts.append(f"{st['outlines']} outlines")
    return ", ".join(parts)


def _outer_bound(u: PowderUse, seeds: int = 5) -> float:
    if "outer_radius_bound" not in u.shape:
        try:
            u.shape["outer_radius_bound"] = SH.outer_radius_bound(u.shape["type"], u.shape.get("settings"),
                                                                  u.shape.get("files"), seeds=seeds)
        except ValueError as exc:
            raise CardError(f"powder {u.label}: {exc}") from None
    return u.shape["outer_radius_bound"]


def _fit_container(card, d, labels, keep, dc):
    """The longest grain of the Polyhedron and Clump powders (units) and the width that holds it
    twice over, or None when every powder is spheres. The largest diameter of each powder is the
    largest of its rows (the fines cut removes only the finest rows)."""
    worst = None
    for u in card.powders:
        if not u.shape or u.shape["type"] == "Sphere":
            continue
        m = (labels == u.label) & keep
        if not m.any():
            continue
        outer = _outer_bound(u, card.run.get("seeds", 5))
        dmax = float(d[m].max())
        longest = 2 * outer * dmax
        if worst is None or longest > worst["longest"]:
            est = not u.shape.get("files")
            worst = {"powder": u.label, "outer_radius": outer, "d_max_units": dmax, "longest": longest,
                     "width_ok": 2 * longest, "estimated": est,
                     "samples": SH.bound_samples(u.shape["settings"], card.run.get("seeds", 5)) if est else None,
                     "text": f"2 x outer radius {outer:.3g} x largest diameter {dmax:.3g} units"}
    return worst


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


def sticky_size_um(C, rho, unit_um):
    """Diameter (um) below which a grain of density rho (kg/m3) has a Bond number (grain on a flat
    wall) above 1 at cohesion C (simulation units): sqrt(3 C / (rho g pi)) units."""
    return math.sqrt(3 * C / (rho * physical.G * math.pi)) * unit_um


def _sticky_one(asked_um, run_um, lo, hi):
    if run_um >= hi:
        return (f"every size still has a Bond number (grain on a flat wall) above 1, sticky, in the run, only less so: as asked "
                f"grains up to {asked_um:.3g} um would be sticky, in the run up to {run_um:.3g} um")
    if asked_um <= lo:
        return "no size is sticky (Bond number, grain on a flat wall, above 1) as asked or in the run"
    if run_um <= lo:
        return (f"as asked, grains below {min(asked_um, hi):.3g} um would be sticky (Bond number, grain on a flat wall, above 1); in the "
                "run none is: they are run less sticky than asked")
    return (f"as asked, grains below {min(asked_um, hi):.3g} um would be sticky (Bond number, grain on a flat wall, above 1); in the run "
            f"only grains below {run_um:.3g} um are: grains from {run_um:.3g} to {min(asked_um, hi):.3g} um flow "
            "freely although they should stick")


def _sticky_text(groups, C_asked, C_run, unit_um):
    """Which sizes the cap turns from sticky (Bond number, grain on a flat wall, above 1) to
    free-flowing, judged for each powder with its own density and size range."""
    parts = []
    for g in groups:
        sizes = [dd * unit_um for dd, _ in g["rows"]]
        rho = g["density_g_cm3"] * 1000.0
        t = _sticky_one(sticky_size_um(C_asked, rho, unit_um), sticky_size_um(C_run, rho, unit_um),
                        min(sizes), max(sizes))
        parts.append(t if len(groups) == 1 else f"{g['label']} ({g['density_g_cm3']:.3g} g/cm3): {t}")
    text = "; ".join(parts)
    return text[0].upper() + text[1:] + "."


def _template_number(key, default):
    """The template parameter file's value of `key` as a number, or `default`."""
    try:
        return float(Params.template().get(key, default))
    except (TypeError, ValueError):
        return float(default)


FRICTION_KEYS = ("Grain Dynamic Friction", "Grain Static Friction", "Container Dynamic Friction",
                 "Container Static Friction")
STATED_KEYS = ("Fixed Delta Time", "Time Scale", "Deposition Rate Per Sec", "Tap Count", "Tap Height", "Tap Rate",
               "Tap Until Plateau", "Tap Plateau Window", "Tap Plateau Change", "Container Dynamic Friction",
               "Container Static Friction", "Container Bounciness", "Settle Max Time", "Settle Speed Threshold",
               "Settle Hold Time", "Sleep Threshold", "Cohesion", "Cohesion Range", "Rolling Resistance",
               "Max Angular Velocity", "Max Run Time")


def tap_rate_limit(tap_height: float, g: float = G_PROGRAM) -> float:
    """The fastest Tap Rate the program accepts for a Tap Height (units): one tap, a gentle lift and
    the free fall, takes at least (1 + pi/2) sqrt(2 h / g) (Shaker.TapMinimumPeriod)."""
    return 1.0 / ((1.0 + math.pi / 2.0) * math.sqrt(2.0 * tap_height / g))


def _tap_rate(card, tap_h):
    """(Tap Rate, why): [parameters] "Tap Rate" when given (refused when the program would refuse
    it), else min(0.8, TAP_RATE_MARGIN x the fastest the program allows), rounded down to 3 figures."""
    fastest = tap_rate_limit(tap_h)
    if "Tap Rate" in card.parameters:
        v = float(card.parameters["Tap Rate"])
        if 1.0 / v < 1.0 / fastest - 1e-6:
            raise CardError(f"{card.path} [parameters]: \"Tap Rate\" = {v:g} is too fast for a tap height of "
                            f"{tap_h:.4g} units (the program refuses it): one tap takes at least "
                            f"{1 / fastest:.4g} simulated s, so give at most {_round_sig(fastest, 3, False):g}, "
                            "or lower [run] tap_height_coarse")
        return v, "[parameters] \"Tap Rate\""
    pick = min(DEFAULTS["tap_rate"], _round_sig(TAP_RATE_MARGIN * fastest, 3, False))
    if pick < DEFAULTS["tap_rate"]:
        return pick, (f"lowered from {DEFAULTS['tap_rate']:g}: a tap of {tap_h:.3g} units takes at least "
                      f"{1 / fastest:.3g} simulated s, (1 + pi/2) sqrt(2 h / g), so the program allows at most "
                      f"{fastest:.3g} taps a second; {TAP_RATE_MARGIN:g} x that, rounded down; [parameters] \"Tap Rate\"")
    return pick, "rule: 0.8, below the program's limit for this tap height; [parameters] \"Tap Rate\""


def _number_param(card, key, default):
    v = card.parameters.get(key)
    if v is None:
        return default
    try:
        return float(v)
    except (TypeError, ValueError):
        raise CardError(f"{card.path} [parameters]: {key!r} must be a number, not {v!r}") from None


def _plan_settle(plan: Plan) -> float:
    """The Settle Max Time in force: the card's [parameters] value, else SETTLE_MAX_COHESIVE when
    cohesion is on or the pack has more than SETTLE_LARGE_GRAINS grains, else the template's."""
    card = plan.card
    tmpl = _template_number("Settle Max Time", 30.0)
    if "Settle Max Time" in card.parameters:
        return _number_param(card, "Settle Max Time", tmpl)
    why = []
    if plan.contact.get("cohesion"):
        why.append("the cohesion: sticky packs creep, and in a calibration about 1 seed in 3 at Bond numbers "
                   "of 20 and up had not met the settle rule after 30 s")
    if plan.grains > SETTLE_LARGE_GRAINS:
        why.append(f"the pack's {plan.grains} grains (more than {SETTLE_LARGE_GRAINS}): large packs settle "
                   "slowly after tapping (21 to 22 simulated s at 4000 and 8000 grains, more than 30 s at "
                   "8000 and 16000 in other runs)")
    if not why or tmpl >= SETTLE_MAX_COHESIVE:
        return tmpl
    plan.contact["settle_max_time"] = SETTLE_MAX_COHESIVE
    plan.choices.append(("Settle Max Time", f"{SETTLE_MAX_COHESIVE:g} simulated s instead of the template's "
                         f"{tmpl:g} because of " + ", and ".join(why) + " ([parameters] \"Settle Max Time\")"))
    return SETTLE_MAX_COHESIVE


def plan_contact(plan: Plan) -> dict:
    """Cohesion, rolling resistance, the time step and Max Angular Velocity (spec 9.1): the step-ratio
    ladder of the module docstring, item 12. Fills plan.contact and plan.time_step and adds every
    step to plan.choices (and plan.warnings when the physics is changed)."""
    card, choices, warns = plan.card, plan.choices, plan.warnings
    c = card.contact
    C_asked, why = _cohesion(card, plan.unit_um)
    if C_asked == 0:
        C_asked = None
    rolling = c.get("rolling_resistance")
    rng = float(c.get("cohesion_range", RANGE_DEFAULT))
    dt_given = "Fixed Delta Time" in card.parameters
    dt0 = _number_param(card, "Fixed Delta Time", DT_DEFAULT)
    bouncy = any(_number_param(card, k, 0.0) > 0 for k in ("Grain Bounciness", "Container Bounciness"))
    floor = float(c.get("time_step_floor", TIME_STEP_FLOOR))
    # one entry per group: its smallest size run, density, grain type and the program's limit for it
    mins = []
    for g in plan.groups:
        typ = g["shape"]["type"] if g["shape"] else "Sphere"
        lim = physical.step_ratio_limit(bouncy, typ)
        sizes = [dd for dd, p in g["rows"] if p > 0] or [dd for dd, _ in g["rows"]]   # the program skips p = 0
        mins.append({"label": g["label"], "d": min(sizes), "rho": g["density_g_cm3"] * 1000.0, "type": typ,
                     "limit": lim, "target": STEP_SAFETY * lim})
    limit = min(m["limit"] for m in mins)        # the lowest limit present (the binding group's is set below)
    target = STEP_SAFETY * limit
    rows = [(dd, g["density_g_cm3"] * 1000.0) for g in plan.groups for dd, _ in g["rows"]]
    fine, coarse = min(rows), max(rows)
    not_spheres = [g["label"] for g in plan.groups if g["shape"]]
    polyhedra = [m["label"] for m in mins if m["type"] == "Polyhedron"]
    if C_asked and polyhedra:
        raise CardError(
            f"{card.path} [contact]: cohesion ({why}) with the Polyhedron powder"
            + ("s " if len(polyhedra) > 1 else " ") + ", ".join(polyhedra) + ": the program refuses cohesion "
            "between polyhedra (the pull at their corners and faces gains energy at any time step). Either give "
            + ("each of them" if len(polyhedra) > 1 else "that [[powder]]") + " shape = \"clump\" (member spheres "
            "on one body, which may be sticky), or run without cohesion (remove surface_energy_J_m2, hamaker_J "
            "and cohesion from [contact])")
    rolling_acts = bool(rolling) and len(not_spheres) < len(plan.groups)
    if rolling and not_spheres:
        msg = (f"rolling resistance {rolling:g} acts on Sphere grains only (spec 9.1): "
               + ", ".join(not_spheres) + (" gets" if len(not_spheres) == 1 else " get")
               + " none, nor their contacts with spheres"
               + ("; no powder is spheres, so it acts on nothing in this run" if not rolling_acts else ""))
        warns.append(msg)
        choices.append(("Rolling resistance", msg + " ([contact] rolling_resistance)"))
    info = {"cohesion_asked": C_asked, "cohesion_how": why, "cohesion": C_asked, "rolling_resistance": rolling,
            "cohesion_range": rng, "time_step": dt0, "time_step_default": DT_DEFAULT, "time_step_floor": floor,
            "time_step_given": dt_given, "step_ratio_limit": limit, "step_ratio_target": target,
            "group_limits": {m["label"]: m["limit"] for m in mins},
            "bouncy": bouncy, "capped": False, "deposition_rate": None, "max_angular_velocity": None,
            "step_ratio_asked": None, "step_ratio": None, "binding_group": None, "binding_limit": None,
            "physics_on": rolling_acts or bool(C_asked),
            "rolling_acts": rolling_acts, "rolling_none": not_spheres if rolling else []}

    def s_of(m, C, dt):
        return physical.cohesion_step_ratio(C, m["d"], m["rho"], dt, rng)

    def s_at(C, dt):                 # the program's cohesion_step_ratio: the largest over the groups
        return max(s_of(m, C, dt) for m in mins)

    def over(C, dt):                 # the group nearest its own target, and that share
        m = max(mins, key=lambda m: s_of(m, C, dt) / m["target"])
        return m, s_of(m, C, dt) / m["target"]

    def where(m):
        return f"{m['label']} ({m['type']} grains, limit {m['limit']:g}, target {m['target']:.3g})"

    dt = dt0
    if C_asked:
        s0 = s_at(C_asked, dt0)
        info["step_ratio_asked"] = s0
        lim_text = ("the program holds each group to the limit of its grain type, Clump "
                    f"{physical.STEP_RATIO_LIMIT_CLUMP:g} and every other type {physical.STEP_RATIO_LIMIT:g}"
                    + (f", here {physical.STEP_RATIO_LIMIT_BOUNCY:g} for every type because a Bounciness is above 0" if bouncy else "")
                    + f", and refuses the run when any group is above its own limit; the tool aims at {STEP_SAFETY:g} x "
                    "each group's limit, a margin, so rounding of the cohesion and the step cannot tip it over. So a "
                    "ratio between the tool's target and the limit is lowered, capped or refused by the tool, though "
                    "the program would run it")
        per = "; ".join(f"{m['label']} ({m['type']}, {m['d'] * plan.unit_um:.3g} um): {s_of(m, C_asked, dt0):.3g}, "
                        f"limit {m['limit']:g}" for m in mins)
        choices.append(("Cohesion step ratio", f"(C R*/m) dt^2 / Cohesion Range for an equal pair of the smallest "
                        f"grain of each group (after any fines cut) at Fixed Delta Time {dt0:g} and Cohesion Range "
                        f"{rng:g}: {per}; {lim_text} (spec 9.1)"))
        if any(m["type"] == "Clump" for m in mins) and not bouncy:
            choices.append(("Clump cohesion limit", f"Clump grains are held to a step ratio of "
                            f"{physical.STEP_RATIO_LIMIT_CLUMP:g}, a tenth of the sphere's {physical.STEP_RATIO_LIMIT:g}: "
                            "the pull on a member sphere turns the clump and gains energy over a step. So a sticky "
                            "clump powder needs about a 3.2 x smaller time step than spheres of its size, or is run "
                            "with about a tenth of the cohesion; the Bond numbers asked and run are written below"))
        m0, share0 = over(C_asked, dt0)
        if share0 > 1:
            dt_need = min(physical.max_time_step_for_cohesion(m["target"], C_asked, m["d"], m["rho"], rng) for m in mins)
            dt_ok = _floor_sig3(dt_need)       # rounded down: a step that passes the tool's targets
            if dt_given:
                choices.append(("Time step", f"Fixed Delta Time = {dt0:g} is given in [parameters], so the tool does "
                                f"not lower it (it would need at most {dt_ok:g}, set by {where(m0)})"))
            elif floor >= dt0:
                choices.append(("Time step", f"not lowered: [contact] time_step_floor = {floor:g} (it would need "
                                f"at most {dt_ok:g}, set by {where(m0)})"))
            else:
                dt = max(_floor_sig3(dt_need), floor)
                info["time_step"] = dt
                choices.append(("Time step", f"Fixed Delta Time lowered from {dt0:g} to {dt:g}"
                                + (f" (the floor; at most {dt_ok:g} would be needed)" if dt == floor and dt_need < floor else "")
                                + f" for {where(m0)}: its cohesion step ratio falls from {s_of(m0, C_asked, dt0):.3g} to "
                                f"{s_of(m0, C_asked, dt):.3g} (it falls as dt^2). Cost: about {dt0 / dt:.2g} x the run time "
                                f"(physics steps per simulated second); and packing fractions at different steps agree only to "
                                f"about 1 point. [contact] time_step_floor = {floor:g} is the lowest "
                                f"the tool goes (default {TIME_STEP_FLOOR:g}); [parameters] \"Fixed Delta Time\" fixes the step"))
                warns.append(f"Fixed Delta Time lowered to {dt:g} for the cohesion of {m0['label']} ({m0['type']} grains, "
                             f"limit {m0['limit']:g}; about {dt0 / dt:.2g} x the run time)")
                if "Deposition Rate Per Sec" not in card.parameters:
                    ts = _number_param(card, "Time Scale", 5.0)
                    tmpl = _template_number("Deposition Rate Per Sec", 100.0)
                    default_rate = min(tmpl, 1.0 / (DT_DEFAULT * ts))
                    info["deposition_rate"] = default_rate
                    choices.append(("Deposition rate", f"Deposition Rate Per Sec = {default_rate:g}: the program "
                                    f"rains min(Deposition Rate Per Sec, 1 / (Fixed Delta Time x Time Scale)) grains "
                                    f"per simulated second, so the step {dt:g} would rain "
                                    f"{min(tmpl, 1.0 / (dt * ts)):.3g} per second (and throw more grains out); this "
                                    f"keeps the default run's min({tmpl:g}, 1 / ({DT_DEFAULT:g} x {ts:g})) = "
                                    f"{default_rate:g} ([parameters] \"Deposition Rate Per Sec\")"))
            m1, share1 = over(C_asked, dt)
            if share1 > 1:
                caps = {m["label"]: physical.max_cohesion_for_step(m["target"], m["d"], m["rho"], dt, rng) for m in mins}
                C_max = _floor_sig3(min(caps.values()))
                lim_g = min(mins, key=lambda m: caps[m["label"]])
                dt_ok = _floor_sig3(min(physical.max_time_step_for_cohesion(m["target"], C_asked, m["d"], m["rho"], rng)
                                        for m in mins))
                step_advice = (f"set [parameters] \"Fixed Delta Time\" to at most {dt_ok:g}" if dt_given else
                               f"lower [contact] time_step_floor to at most {dt_ok:g}")
                # a larger fines cut helps only when the card already cuts fines (the grain count is over
                # max_grains), the binding size class is the finest left, the next to go, and cutting it
                # stays under the 50 % that max_fines_cut_percent allows
                cut_helps = False
                if plan.fines_cut:
                    bd = np.asarray(plan.blend.diameters, float)
                    bv = np.asarray(plan.blend.proportions, float) * bd ** 3
                    if len(bd) and lim_g["d"] <= bd.min() * (1 + 1e-9):
                        gone = bv[bd <= lim_g["d"] * (1 + 1e-9)].sum() / bv.sum() * 100
                        cut_helps = plan.fines_cut["volume_percent"] + gone * (1 - plan.fines_cut["volume_percent"] / 100) < 50
                cut_advice = ", cut more fines ([run] max_fines_cut_percent: the binding size class is the finest left)" if cut_helps else ""
                if c.get("cohesion_over_limit", "cap") == "refuse":
                    raise CardError(
                        f"{card.path} [contact]: the cohesion asked ({C_asked:.4g} simulation units, {why}) has a cohesion "
                        f"step ratio of {_round_sig(s_of(m1, C_asked, dt), 4, True):g} at Fixed Delta Time {dt:g} for "
                        f"{where(m1)}, above the tool's target of {m1['target']:.4g} ({STEP_SAFETY:g} x the program's "
                        f"limit {m1['limit']:g} for {m1['type']} grains; the program itself would run up to the limit); "
                        f"cohesion_over_limit = \"refuse\". Lower the cohesion to at most {C_max:.4g} (simulation "
                        f"units), {step_advice}" + cut_advice + ", or set cohesion_over_limit = \"cap\"")
                info["cohesion"] = C_max
                info["capped"] = True
                k = C_max / C_asked
                info["limiting_group"] = lim_g["label"]
                bo = {nm: {"d_um": dd * plan.unit_um, "asked": physical.bond_number(C_asked, dd, rho),
                           "run": physical.bond_number(C_max, dd, rho)} for nm, (dd, rho) in
                      (("finest", fine), ("coarsest", coarse), ("limiting", (lim_g["d"], lim_g["rho"])))}
                info["bond"] = bo
                sticky = _sticky_text(plan.groups, C_asked, C_max, plan.unit_um)
                info["sticky_text"] = sticky
                lim_key = (lim_g["d"], lim_g["rho"])
                if lim_key == fine:
                    lim_bo = f"; the finest class ({lim_g['label']}, {lim_g['type']} grains) sets the cap"
                elif lim_key == coarse:
                    lim_bo = f"; the coarsest class ({lim_g['label']}, {lim_g['type']} grains) sets the cap"
                else:
                    lim_bo = (f"; the cap is set by the smallest {lim_g['label']} grain ({bo['limiting']['d_um']:.3g} um, "
                              f"{lim_g['type']} grains), {bo['limiting']['asked']:.3g} -> {bo['limiting']['run']:.3g}")
                text = (f"Cohesion capped at {C_max:.4g} simulation units, {k * 100:.3g} % of the {C_asked:.4g} asked, "
                        f"the most the smallest {lim_g['label']} grain ({lim_g['d'] * plan.unit_um:.3g} um, "
                        f"{lim_g['type']} grains, limit {lim_g['limit']:g}, the tool's target {lim_g['target']:.3g}) "
                        f"allows at Fixed Delta Time {dt:g}. Every "
                        f"grain is run less sticky than asked by that factor. Bond number (grain on a flat wall: "
                        f"pull-off / weight), asked -> run: finest class {bo['finest']['d_um']:.3g} um "
                        f"{bo['finest']['asked']:.3g} -> {bo['finest']['run']:.3g}, coarsest class "
                        f"{bo['coarsest']['d_um']:.3g} um {bo['coarsest']['asked']:.3g} -> {bo['coarsest']['run']:.3g}"
                        + lim_bo + ". " + sticky +
                        " Cohesion Range is not changed. "
                        "[contact] cohesion_over_limit = \"refuse\" refuses instead; to allow more, "
                        + step_advice + cut_advice.replace(", cut", "; or cut"))
                choices.append(("Cohesion capped", text))
                warns.append(f"cohesion capped at {k * 100:.3g} % of the value asked (limited by {lim_g['label']}, "
                             f"{lim_g['type']} grains, limit {lim_g['limit']:g}), so every grain is less sticky than "
                             f"asked: finest class Bond number (grain on a flat wall) {bo['finest']['asked']:.3g} asked, "
                             f"{bo['finest']['run']:.3g} run; " + sticky)
        mb = max(mins, key=lambda m: s_of(m, info["cohesion"], dt) / m["limit"])   # the program's binding group
        # The program's RunInfo cohesion_step_ratio and cohesion_step_limit are those of this binding
        # group (largest ratio / limit), so ratio <= limit in every accepted run
        info["binding_group"], info["binding_limit"] = mb["label"], mb["limit"]
        info["step_ratio_limit_lowest"] = limit
        info["step_ratio_limit"] = mb["limit"]
        info["step_ratio_target"] = mb["target"]
        info["step_ratio_binding"] = info["step_ratio"] = s_of(mb, info["cohesion"], dt)
        info["step_ratio_largest"] = s_at(info["cohesion"], dt)
        choices.append(("Cohesion", f"{info['cohesion']:.4g} simulation units ({why}"
                        + (f"; capped from {C_asked:.4g}" if info["capped"] else "") + f"); cohesion step ratio "
                        f"{info['step_ratio']:.3g} of the limit {mb['limit']:g} at Fixed Delta Time {dt:g} for "
                        f"{mb['label']} ({mb['type']} grains), the group nearest its own limit (the run's "
                        f"cohesion_step_ratio and cohesion_step_limit); the largest ratio of any group is "
                        f"{info['step_ratio_largest']:.3g}; Bond number "
                        f"(grain on a flat wall) of the finest class ({fine[0] * plan.unit_um:.3g} um) "
                        f"{physical.bond_number(info['cohesion'], *fine):.3g}, of the coarsest "
                        f"({coarse[0] * plan.unit_um:.3g} um) {physical.bond_number(info['cohesion'], *coarse):.3g}; "
                        "spec 9.1"))
        plan.cohesion = info["cohesion"]
    plan.time_step = dt
    ts = _number_param(card, "Time Scale", 5.0)
    if dt_given and dt != DT_DEFAULT and "Deposition Rate Per Sec" not in card.parameters:
        tmpl = _template_number("Deposition Rate Per Sec", 100.0)
        choices.append(("Deposition rate", f"Fixed Delta Time = {dt:g} from [parameters] makes the program rain "
                        f"min({tmpl:g}, 1 / ({dt:g} x {ts:g})) = {min(tmpl, 1 / (dt * ts)):.3g} grains per simulated "
                        f"second, where the default step rains {min(tmpl, 1 / (DT_DEFAULT * ts)):g}; set "
                        "[parameters] \"Deposition Rate Per Sec\" to choose it"))
    info["rain_rate"] = min(float(info["deposition_rate"] or _number_param(card, "Deposition Rate Per Sec",
                                                                         _template_number("Deposition Rate Per Sec", 100.0))),
                            1.0 / (dt * ts))
    shakes = [k for k in ("Shake Transversely", "Shake Rotationally") if card.parameters.get(k) is True]
    if shakes and dt < DT_DEFAULT:
        warns.append(f"{' and '.join(shakes)} with Fixed Delta Time {dt:g}: the program's shake jumps once per "
                     f"Fixed Delta Time x Time Scale, so at this step it shakes {DT_DEFAULT / dt:.2g} x as often as "
                     "at the default step")
    # Max Angular Velocity
    if "max_angular_velocity" in c:
        info["max_angular_velocity"] = float(c["max_angular_velocity"])
        choices.append(("Max Angular Velocity", f"{c['max_angular_velocity']:g} rad/s ([contact] max_angular_velocity)"))
    elif info["physics_on"]:
        v = physical.free_fall_speed(plan.container_height)
        w = max(PREFAB_SPIN, _ceil_sig2(physical.rolling_spin(v, fine[0])))
        info["max_angular_velocity"] = w
        why_on = ("cohesion" if C_asked else "") + (" and " if C_asked and rolling_acts else "") + \
                 ("rolling resistance on the Sphere grains" if rolling_acts else "")
        choices.append(("Max Angular Velocity", f"{w:g} rad/s (because of the {why_on}): 2 v / d_min, the spin of the finest grain "
                        f"({fine[0] * plan.unit_um:.3g} um = {fine[0]:.3g} units) rolling at v = sqrt(2 g H) = {v:.3g} "
                        f"units/s, the speed of a free fall from the top of the container (H = {plan.container_height:g} "
                        f"units; a tap's fall from {plan.tap_height:.3g} units is slower), rounded up, at least "
                        f"{PREFAB_SPIN:g}. The prefabs' {PREFAB_SPIN:g} rad/s would let that grain roll at only "
                        f"{PREFAB_SPIN * fine[0] / 2:.3g} units/s, so faster it would slide, an extra rolling friction "
                        "that grows as grains get finer ([contact] max_angular_velocity)"))
    plan.contact = info
    return info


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
            "Max Run Time": int(round(plan.timeout_s - min(max(120.0, 0.05 * plan.timeout_s), 0.25 * plan.timeout_s)))}
    for k, (g, pr) in enumerate(zip(plan.groups, props), 1):
        pre = f"Bed 1 Grain {k} "
        vals.update({pre + "Name": g["label"], pre + "PDF": g["label"], pre + "Proportion": pr,
                     pre + "Density": physical.g_cm3_to_kg_m3(g["density_g_cm3"]),
                     pre + "Dynamic Friction": plan.friction, pre + "Static Friction": plan.friction})
        sh = g.get("shape")
        if sh:
            vals[pre + "Type"] = sh["type"]
            vals[pre + "Parameters"] = ("File = " + "; ".join(shape_file_names(g)) if sh.get("files")
                                        else sh["parameters"])
    if card.mode == "pour+tap":
        vals.update({"Save Poured State": True, "Tap Count": plan.taps, "Tap Height": plan.tap_height,
                     "Tap Rate": plan.tap_rate})
        if plan.plateau:
            vals.update({"Tap Until Plateau": True, "Tap Plateau Window": plan.plateau["window"],
                         "Tap Plateau Change": plan.plateau["change"]})
    else:
        vals.update({"Save Poured State": False, "Tap Count": 0})
    ct = plan.contact
    if ct.get("cohesion"):
        vals["Cohesion"] = ct["cohesion"]
    if "rolling_resistance" in card.contact:
        vals["Rolling Resistance"] = card.contact["rolling_resistance"]
    if "cohesion_range" in card.contact:
        vals["Cohesion Range"] = card.contact["cohesion_range"]
    if ct.get("max_angular_velocity") is not None:
        vals["Max Angular Velocity"] = ct["max_angular_velocity"]
    if ct.get("settle_max_time"):
        vals["Settle Max Time"] = ct["settle_max_time"]
    if ct.get("time_step") is not None and not ct.get("time_step_given") and ct["time_step"] != DT_DEFAULT:
        vals["Fixed Delta Time"] = ct["time_step"]
    if ct.get("deposition_rate"):
        vals["Deposition Rate Per Sec"] = ct["deposition_rate"]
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


def shape_file_names(g: dict) -> list:
    """The names a powder's shape files get in shapes/ of the run folder and of every seed folder
    (the program's project folder): <label>-<k><extension>, so a name holds no ',' '=' or ';'."""
    return [f"shapes/{g['label']}-{k}{os.path.splitext(f)[1].lower() or '.txt'}"
            for k, f in enumerate(g["shape"]["files"], 1)]


def copy_shape_files(plan: Plan, folder: str):
    """Copy every shape file into folder/shapes/ under the names the parameter file uses."""
    for g in plan.groups:
        if g.get("shape") and g["shape"].get("files"):
            for src, name in zip(g["shape"]["files"], shape_file_names(g)):
                dest = os.path.join(folder, *name.split("/"))
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(src, dest)


# ---------------------------------------------------------------------------------------------
# Run-time estimate (docs in the module docstring, item 10), measured on the batch build that has
# no frame-rate cap (every frame advances Time Scale physics steps), each run started with one job
# worker (-job-worker-count 1, the program's coming batch default): wall time = STARTUP_S + physics
# steps x the wall cost of one step, steps = simulated time / Fixed Delta Time.
# Lab computer, 32 logical cores, 6 to 16 other Particula processes of other work running all the
# time (most with the engine's default of one worker per core), my own runs at most 4 at a time
# except the 8-at-once check; blend 0.5 to 1 unit (1/3 each), cylinder 8 units wide, 20 taps:
#   one step costs (wall - 3 s) / steps: 150 grains 1.1 ms (dt 0.01), 1.3 (0.0025), 2.6 (0.005);
#   500 grains 4.6 ms; 1000 grains 7.9 ms; 2000 grains 14.0 ms; 500 grains at dt 0.0025 5.2 ms, so
#   the cost per step does not fall with the step and run time goes as 1 / dt. Wide blend (0.2 to
#   1 unit, number shares 40/25/15/12/8 %), container about 1.33 x as wide as the pack is tall, 3
#   taps, one run each, all at once: 4000 grains 489 s for 21 970 steps = 22.1 ms; 8000 grains
#   1566 s for 44 370 steps = 35.2 ms; 16000 grains 5610 s for 83 870 steps = 66.9 ms. Fit: 7.9 ms x
#   (N / 1000)^0.75 (16000: 63.2, 8000: 37.6, 4000: 22.3, 2000: 13.3, 500: 4.7, 150: 1.9), at least
#   STEP_MIN_S. None lost a grain; peak memory 323 MB at 16000; the poured state settled in 5 to 10 s
#   at every size, the final state (after 3 taps) did not meet the settle rule in 30 s at 8000 and
#   16000 grains. Start-up: a 150-grain pour of 1445
#   steps took 3 s in all.
#   500 grains, 20 taps, one seed alone 32 s, 3 at once 23 s, 8 at once 21 s: with one worker each,
#   runs at once cost nothing on this computer, so the card runs every seed at once (PARALLEL_MAX).
# Factors, 500 grains + 20 taps, each beside 2 sphere runs started with it (the sphere runs 23 to
# 35 s, mean 29 s), and the program author's runs (500 grains d = 1, 20 taps, loaded computer, the
# default worker count): Polyhedron (12 corners) 44 s = 1.5 (author 1.40); Clump (3 spheres) 41 s =
# 1.4 (author 1.32); spheres with cohesion at step ratio 0.45 46 s = 1.6 (author 1.19 at 0.245);
# spheres with cohesion and rolling resistance 0.1 140 s = 4.8 (the pack also takes 30 simulated
# seconds longer to settle); clumps with cohesion at step ratio 0.045 against clumps without
# 77 / 41 s = 1.9 (author 3.1 at 0.04 with every grain at the limit). The larger is used.
STARTUP_S = 3.0                        # wall seconds to start the program and make the shapes
STEP_S_1000 = 7.9e-3                   # wall seconds per physics step at 1000 grains
STEP_EXP = 0.75                        # x (N / 1000)^STEP_EXP
STEP_MIN_S = 1.0e-3                    # the least wall cost of a step (small packs)
SETTLE_SIM_S = 18.0                    # simulated seconds of settling, before and after the taps
                                       # (measured 7 to 12 s for spheres, 5 to 24 s earlier)
RUNTIME_SHAPE = {"Sphere": 1.0, "Polyhedron": 1.5, "Clump": 1.4}
RUNTIME_PHYSICS = 1.6                  # spheres with cohesion (and the default when unknown)
RUNTIME_ROLLING = 4.8                  # spheres with rolling resistance (measured with cohesion on)
RUNTIME_COHESION_CLUMP = 3.1           # clumps with cohesion (rolling resistance skips clumps)
PARALLEL_MAX = 8                       # seeds run at once at most (and at most the logical cores)


def step_floor_seconds(n, taps, dt, rain_rate, tap_rate, time_scale=5.0, frame_rate=30.0, settle_s=None) -> dict:
    """The least wall time a run can take: its simulated time (n / rain rate + SETTLE_SIM_S + taps /
    tap rate) in physics steps of dt at the least cost of a step, STEP_MIN_S, plus STARTUP_S.
    (time_scale and frame_rate are not used: the batch build has no frame-rate cap.)"""
    sim = n / rain_rate + (SETTLE_SIM_S if settle_s is None else settle_s) + taps / tap_rate
    return {"seconds": STARTUP_S + sim / dt * STEP_MIN_S, "simulated_s": sim, "steps": sim / dt,
            "step_s": STEP_MIN_S}


def step_seconds(n) -> float:
    """Wall seconds of one physics step of a sphere pack of n grains: STEP_S_1000 x (n / 1000)^STEP_EXP,
    at least STEP_MIN_S."""
    return max(STEP_MIN_S, STEP_S_1000 * (n / 1000.0) ** STEP_EXP)


def _physics_factor(t, physics_on, cohesion, rolling=None):
    """Run-time factor of the contact physics for grains of type t. cohesion None: physics_on alone
    decides, for every type alike (RUNTIME_PHYSICS). Rolling resistance acts on spheres only, and
    cohesion with polyhedra is refused."""
    if not physics_on:
        return 1.0
    if cohesion is None:
        return RUNTIME_PHYSICS
    if t == "Clump":
        return RUNTIME_COHESION_CLUMP if cohesion else 1.0
    if t == "Polyhedron":
        return 1.0
    if rolling:
        return RUNTIME_ROLLING
    return RUNTIME_PHYSICS if cohesion else 1.0


def estimate_seconds(n, taps, types, shares, physics_on, dt, rates=None, cohesion=None, rolling=None,
                     settle_s=None) -> dict:
    """Rough wall seconds per run: {"seconds", "text", "factors", "power_seconds", "floor_seconds"}.
    STARTUP_S + steps x step_seconds(n) x shape factor (number-weighted over the groups) x contact
    factor, with steps = (n / rain + SETTLE_SIM_S + taps / tap rate) / Fixed Delta Time and `rates`
    = {"rain", "tap"} (defaults: rain min(100, 1 / (dt x 5)), tap 0.8). floor_seconds is the same
    steps at STEP_MIN_S (`step_floor_seconds`); "power_seconds" keeps its old name. settle_s: simulated
    seconds of settling in all (default SETTLE_SIM_S, the typical case)."""
    rates = dict({"rain": min(100.0, 1.0 / (dt * 5.0)), "tap": DEFAULTS["tap_rate"], "time_scale": 5.0,
                  "frame_rate": 30.0}, **(rates or {}))
    settle = SETTLE_SIM_S if settle_s is None else settle_s
    fl = step_floor_seconds(n, taps, dt, rates["rain"], rates["tap"], settle_s=settle)
    per = step_seconds(n)
    shape_f = sum(s * RUNTIME_SHAPE.get(t, 1.0) for t, s in zip(types, shares)) / (sum(shares) or 1)
    phys_f = sum(s * _physics_factor(t, physics_on, cohesion, rolling) for t, s in zip(types, shares)) / (sum(shares) or 1)
    step_f = DT_DEFAULT / dt
    model = STARTUP_S + fl["steps"] * per * shape_f * phys_f
    sec = max(model, fl["seconds"])
    text = (f"{fl['simulated_s']:.4g} simulated s (pour {n} grains at {rates['rain']:g}/s, settling "
            f"{settle:g} s, {taps} taps at {rates['tap']:g}/s) / Fixed Delta Time {dt:g} = "
            f"{fl['steps']:.3g} physics steps x {per * 1000:.2g} ms a step for {n} grains"
            + (f" x {shape_f:.2g} for the grain shapes" if abs(shape_f - 1) > 1e-9 else "")
            + (f" x {phys_f:.2g} for the contact physics" if abs(phys_f - 1) > 1e-9 else "")
            + f" + {STARTUP_S:g} s start-up = {duration(sec)}; measured with one job worker per run "
            "on one computer while other runs shared it: expect a factor of 2 either way, more on a "
            "busy or slower computer")
    return {"seconds": float(sec), "text": text, "power_seconds": float(model), "floor_seconds": float(fl["seconds"]),
            "factors": {"size": per, "shape": shape_f, "physics": phys_f, "time_step": step_f}}


# ---------------------------------------------------------------------------------------------
# Writing and running
def _safe_stem(card_path: str) -> str:
    """The card's file name without extension, made safe for a folder name the program accepts:
    characters other than letters, digits, '.', '_' and '-' (and a '~' before a digit) become '_',
    and no trailing dot."""
    stem = os.path.splitext(os.path.basename(card_path))[0]
    stem = re.sub(r"[^A-Za-z0-9._-]", "_", stem).rstrip(". ") or "card"
    return "card_" + stem if is_device_name(stem) else stem


def default_out(card_path: str) -> str:
    """runs/<card>-<date>-<time> beside the card (not created; `make_default_out` creates one)."""
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    return os.path.join(os.path.dirname(os.path.abspath(card_path)), "runs", f"{_safe_stem(card_path)}-{stamp}")


def make_default_out(card_path: str) -> str:
    """Create the default run folder; when another run started in the same second took the name,
    the next free one (-2, -3, ...): the folder is made with exist_ok=False, so two runs never share it."""
    base = default_out(card_path)
    os.makedirs(os.path.dirname(base), exist_ok=True)
    for k in range(1, 1000):
        out = base if k == 1 else f"{base}-{k}"
        try:
            os.makedirs(out, exist_ok=False)
            return out
        except FileExistsError:
            continue
    raise CardError(f"{base}: no free run folder name; give --out")


def check_out(out: str) -> str:
    """An --out folder the program will accept (CardError otherwise), as an absolute path."""
    from .runner import ambiguous_part
    full = os.path.abspath(out)
    bad = ambiguous_part(full)
    if bad is not None:
        raise CardError(f"--out {out!r}: the name part {bad!r} ends in a dot or a space, holds '~' and a digit, "
                        "or a ':' that is not a drive letter's; the program refuses it, so choose another --out")
    if any(is_device_name(part) for part in re.split(r"[\\/]", full) if part):
        raise CardError(f"--out {out!r} holds a Windows device name; choose another --out")
    return full


def check_run_folder(card_path: str):
    """CardError when the default run folder beside the card is a path the program refuses (so a
    card that passes `card check` is not refused for its folder at `card run`)."""
    from .runner import ambiguous_part
    out = default_out(card_path)
    bad = ambiguous_part(out)
    if bad is not None:
        raise CardError(f"{card_path}: the run folder would be {out}, and its part {bad!r} is one the program "
                        "refuses (ends in a dot or a space, holds '~' and a digit, or a ':'); move the card or "
                        "give card run --out")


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
    copy_shape_files(plan, out)
    plan.params.save(os.path.join(out, "Parameters.txt"))
    return out


def size_as_read(sd) -> dict:
    """The check against the instrument's own report: volume d10/d50/d90 of the size data as read
    (before any fines cut), interpolated on the cumulative curve in log size
    (SizeData.as_read_percentiles), and the number of channels or measured particles. dNN_known is
    False when that percentile lies in material placed below the smallest size (then dNN_um is that
    size and the percentile is only known to lie below it)."""
    pc = sd.as_read_percentiles()
    out = {"format": sd.format}
    for k in (10, 50, 90):
        out[f"d{k}_um"] = float(pc[k][0])
        out[f"d{k}_known"] = bool(pc[k][1])
    if sd.kind == "diameters":
        out["particles"] = int(len(sd.diameters_um))
    else:
        out["channels"] = int(len(sd.share))
    return out


def as_read_text(a: dict) -> str:
    n = f"{a['particles']} particles" if "particles" in a else f"{a['channels']} channels"
    from .importers import percentiles_text
    pc = {k: (a[f"d{k}_um"], a.get(f"d{k}_known", True)) for k in (10, 50, 90)}
    return f"as read: volume {percentiles_text(pc)}, {n} ({a['format']}); compare with the instrument's own report"


def check_card_time(plan, parallel_used: int, at_run: bool = False):
    """CardError when the seeds, `parallel_used` at a time, can take more than CARD_TIME_MAX_MINUTES
    in all (batches x the time limit per run); planning checks the card's parallel, run_plan the one
    used (a --parallel on the command line)."""
    n_seeds, timeout = len(plan.seeds), plan.timeout_s
    par = max(1, min(int(parallel_used), n_seeds))
    batches = math.ceil(n_seeds / par)
    if batches * timeout > CARD_TIME_MAX_MINUTES * 60:
        raise CardError(f"{plan.card.path}: {n_seeds} seeds, {par} at a time, make {batches} batches of "
                        f"up to {duration(timeout, 3)} each ([run] timeout_minutes or the tool's limit), "
                        f"{duration(batches * timeout, 3)} in all, more than the limit of {CARD_TIME_MAX_MINUTES} "
                        "minutes for a card (CARD_TIME_MAX_MINUTES). "
                        + ("Raise --parallel (or leave it out for the card's parallel), give " if at_run else "Raise [run] parallel, give ")
                        + "fewer seeds, or lower the time limit per run (fewer grains or taps, or [run] timeout_minutes)")


def run_plan(plan: Plan, out: str | None, exe: str, *, parallel: int | None = None, log=print,
             card_path: str | None = None) -> dict:
    """Write the run folder (out, or a new default one beside the card), run every seed (at most
    `parallel` at once) and write the report. Ctrl+C: the seeds not started are not started, the
    running ones are stopped with everything they started, the report covers what finished and has
    "interrupted": True."""
    import threading
    from . import report, runner
    par = max(1, min(parallel or plan.parallel, len(plan.seeds)))
    check_card_time(plan, par, at_run=True)  # again with the parallel actually used (--parallel)
    out = make_default_out(card_path or plan.card.path) if out is None else check_out(out)
    out = write_plan(plan, out)
    log(f"running {len(plan.seeds)} seeds into {out}")
    psd_files = {g["label"]: g["rows"] for g in plan.groups}
    stop = threading.Event()

    def one(seed):
        wd = os.path.join(out, f"seed_{seed}")
        if stop.is_set():
            return seed, None
        try:
            copy_shape_files(plan, wd)          # the program reads them from its project folder
            r = runner.run(exe, plan.params, wd, psd=psd_files, timeout=plan.timeout_s, seed=seed, stop=stop)
            if r.interrupted:
                res = {"exit_code": None, "timed_out": False, "seconds": r.seconds, "interrupted": True,
                       "error": f"stopped with {how[0]}"}
            else:
                res = {"exit_code": r.exit_code, "timed_out": r.timed_out, "seconds": r.seconds}
        except (OSError, ValueError) as exc:          # one seed failing must not lose the others
            res = {"exit_code": None, "timed_out": False, "seconds": None, "error": f"{type(exc).__name__}: {exc}"}
        os.makedirs(wd, exist_ok=True)
        with open(os.path.join(wd, "run_result.json"), "w", encoding="utf-8", newline="\n") as fh:
            json.dump(res, fh)
        return seed, res

    results = {}
    interrupted = False
    how = ["Ctrl+C"]                         # or the signal's name (a KeyboardInterrupt with .how)
    pool = cf.ThreadPoolExecutor(max_workers=par)
    futs = []

    def finish():
        rep = report.build(out)
        if interrupted:
            done = sorted(results)
            rep["interrupted"] = True
            rep["stopped_by"] = how[0]
            if len(done) == len(plan.seeds):
                rep["warnings"].insert(0, f"stopped with {how[0]} after every seed had ended")
            else:
                rep["warnings"].insert(0, f"stopped with {how[0]}: " + (f"seeds {', '.join(str(x) for x in done)} ran; " if done else "")
                                       + "the others did not run or were stopped, and are left out")
        report.write(rep, out)
        return rep

    # One try from the first seed handed to the pool until the report is written: a stop anywhere
    # in it (while seeds are being started, while they run, while the report is built or written)
    # takes the same path below.
    try:
        for s in plan.seeds:
            futs.append(pool.submit(one, s))
        todo = set(futs)
        while todo:
            # polled, so Ctrl+C is seen at once on Windows too (a plain wait there is not interrupted)
            done, todo = cf.wait(todo, timeout=0.5, return_when=cf.FIRST_COMPLETED)
            for f in done:
                seed, r = f.result()
                if r is None:
                    continue
                results[seed] = r
                if r.get("error"):
                    log(f"seed {seed}: did not run ({r['error']})")
                else:
                    log(f"seed {seed}: exit {r['exit_code']}{' (killed at the time limit)' if r['timed_out'] else ''}, "
                        f"{r['seconds']:.0f} s")
        pool.shutdown(wait=True)
        return finish()
    except KeyboardInterrupt as exc:
        interrupted = True
        how[0] = getattr(exc, "how", "Ctrl+C")
        # From the first stop on, further stops are absorbed until every run this call started
        # has ended and the report is written; the first stop is the one reported.
        stop.set()
        _absorbing(stop, lambda: [f.cancel() for f in futs])
        _absorbing(stop, lambda: log(f"{how[0]}: stopping the runs; seeds not started are not started"), retry=False)
        _absorbing(stop, lambda: _wait_all(futs))
        # also a seed handed to the pool just as the stop came (not yet in futs): it sees stop set
        _absorbing(stop, lambda: pool.shutdown(wait=True))
        _absorbing(stop, lambda: _collect(futs, results))
        return _absorbing(stop, finish)
    except BaseException:
        pool.shutdown(wait=True)             # an error in one seed's result: the others end first
        raise


def _collect(futs, results):
    """The seeds that ended by themselves before a stop reached them and were not yet read."""
    for f in futs:
        if f.cancelled() or f.exception() is not None:
            continue
        seed, r = f.result()
        if r is not None and not r.get("interrupted"):
            results.setdefault(seed, r)


def _wait_all(futs):
    """Until every seed's worker has returned (its run killed with everything it started): polled,
    not pool.shutdown, whose join an interrupt can cut short."""
    while not all(f.done() for f in futs):
        time.sleep(0.05)


def _absorbing(stop, fn, retry=True):
    """fn(), again until it ends without a further Ctrl+C or stop signal (each one only sets stop);
    retry=False: once, a further stop only cutting it short (a log line)."""
    while True:
        try:
            return fn()
        except KeyboardInterrupt:
            stop.set()
            if not retry:
                return None


def run_card(path: str, exe: str, out: str | None = None, *, library: str | None = None,
             parallel: int | None = None, log=print, allow_outside: bool = False) -> dict:
    plan = plan_card(read_card(path, library, allow_outside))
    return run_plan(plan, out, exe, parallel=parallel, log=log, card_path=path)
