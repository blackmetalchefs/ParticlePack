"""The tap-density report of a powder-card run (docs/FANG_LAB_SPEC.md, 9.4).

    python -m particula report runs/mix1-20261222-101500           # text, and writes the files
    python -m particula report runs/mix1-20261222-101500 --json    # JSON

`build(folder)` reads the run folder that `card.run_plan` wrote (choices.json and one `seed_<n>`
folder per seed) and returns a dict; `write` puts report.txt, report.json and seeds.csv (one row
per seed) beside it. The command line does both.

Per seed and state (poured = Results_poured.dat, or Results.dat in a pour-only run; tapped =
Results.dat after taps), from density.py:
- the packing fraction of the CORE, the coaxial cylinder kept 1.5 coarse diameters from the wall,
  the floor and the free surface (validation: read the core with a fixed wall margin of 1 to 2
  coarse diameters), and of the WHOLE pack, floor to free surface, full width;
- the pack's solid density, the grain-volume-weighted mean of the `Density` column (sum rho d^3 /
  sum d^3, so a blend of two materials uses what was actually poured).

One measure for the whole run. The core is used only when it exists, and density.py gives it no
warning (radius under 2 volume-weighted diameters: it reads high), in every seed that saved and in
both states; otherwise the whole pack is used for every seed and state. The report names the
measure and the reason beside every density. So the poured value, the tapped value and the
Hausner ratio always compare the same region.
- density in g/cm3 = fraction (of the chosen measure) x the pack's solid density;
- Hausner ratio = tapped density / poured density, per seed;
- from RunInfo.json: grains requested, saved and lost, grains hidden by Disappear At Bottom
  (disappeared_grains, 0 when absent), settled, overfilled, and when the build
  writes them (spec 9.1, 9.2) poured_fraction, final_fraction, taps_done, tap_plateau_reached,
  cohesion_step_ratio and cohesion_step_limit (both of the binding group, the one with the largest
  ratio / limit; older builds leave the limit out) and poured_settled; TapCurve.csv when present.
Per seed and overall the report says whether the poured state settled (`poured_settled`, or
`settled` in a pour-only run; "not reported" by a build without the field) and whether the final
state settled (`settled`), whether tapping reached the plateau or hit the tap limit (then the tapped
density is a lower bound, and the report says so), the contact settings run beside the ones asked
(choices.json; the program's own cohesion_step_ratio per seed) and the grain shapes. Packs with
Polyhedron or Clump grains are measured with their true shapes: load_pack reads Shapes.json beside
Results.dat and density.py uses it, and a pack whose Shapes.json is missing is left out with a
warning. Their grains have the volume of the sphere of their equal-volume diameter d, so the
solid density's weights d^3 are their true volumes. The tap curve in report.txt is the mean over
the seeds of TapCurve.csv's fraction, the program's whole-container value (spec 9.2), which is
not the report's measure; it shows the shape of the curve.
The summary gives mean, sample standard deviation (n - 1), minimum and maximum over the seeds that
saved; seeds that did not save are listed and left out.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys

import numpy as np

from . import density as dn
from .results import load_pack, parse_name
from .runner import parse_events

VALIDATION_NOTE = ("Absolute values are not validated: the predicted values have not been validated "
                   "against measured tap densities, so treat them as comparisons between runs set up "
                   "the same way, not as predictions of a measured value.")
CORE_MARGIN_COARSE = 1.5


def _stats(values):
    v = np.array([x for x in values if x is not None and math.isfinite(x)], float)
    if len(v) == 0:
        return {"n": 0, "mean": None, "sd": None, "min": None, "max": None}
    return {"n": int(len(v)), "mean": float(v.mean()), "sd": float(v.std(ddof=1)) if len(v) > 1 else None,
            "min": float(v.min()), "max": float(v.max())}


def solid_density(pack):
    """sum(rho d^3) / sum(d^3) / 1000: g/cm3 of the grains in the pack (None without a Density column)."""
    t = pack.table
    if t is None or "Density" not in t:
        return None
    rho = np.asarray(t["Density"], float)
    w = pack.d ** 3
    if not np.all(np.isfinite(rho)):
        return None
    return float((rho * w).sum() / w.sum() / 1000.0)


def weight_by_group(pack) -> dict:
    """{group number: wt %} of a saved pack: density x volume (pi/6 d^3, the true volume of every
    grain type) summed by the G<k> part of the grain names."""
    t = pack.table
    if t is None or "Density" not in t:
        return {}
    rho = np.asarray(t["Density"], float)
    m = rho * pack.d ** 3
    try:
        grp = np.array([parse_name(str(n))[1] for n in pack.names])
    except ValueError:
        return {}
    tot = float(m.sum())
    return {int(k): float(m[grp == k].sum() / tot * 100.0) for k in sorted(set(grp.tolist()))} if tot > 0 else {}


def measure_pack(path, margin):
    """Core and whole-pack fractions and the solid density of one saved pack; margin in units."""
    pack = load_pack(path, allow_nonspheres=True, quiet=True)
    out = {"grains": len(pack), "notes": list(pack.notes), "core_warning": None}
    whole = dn.whole_pack(pack)
    out["whole_fraction"] = whole.fraction
    out["surface_height"] = whole.z1
    try:
        core = dn.core_region(pack, wall=margin, floor=margin, surface=margin)
        out["core_fraction"] = core.fraction
        out["core_radius"] = core.radius
        out["core_height"] = core.z1 - core.z0
        out["core_warning"] = core.warning
    except ValueError as exc:
        out["core_fraction"] = None
        out["core_warning"] = f"core region empty with margins of {margin:.3g} units ({exc})"
    out["solid_density_g_cm3"] = solid_density(pack)
    # grains whose centre stands above the rim: the program's own `overfilled` rule (Containment.cs,
    # a grain at rest with its centre above the rim), without its at-rest test, for this state
    rim = pack.container.height
    out["above_rim"] = (int(np.sum(pack.z > pack.container.floor_z + rim)) if rim is not None else None)
    out["weight_percent_by_group"] = weight_by_group(pack)
    shp = getattr(pack, "shapes", None)
    ids = getattr(pack, "shape_id", None)
    out["shape_types"] = (sorted({shp.shapes[i].type for i in set(ids.tolist()) if i >= 0})
                          if shp is not None and ids is not None else ["Sphere"])
    out["true_shapes"] = any(t in ("Polyhedron", "Clump") for t in out["shape_types"])
    return out


def choose_measure(seeds, states):
    """("core" or "whole", reason): the core only if every saved seed has a core without a
    warning in every state."""
    ok = [r for r in seeds if r["saved"]]
    if not ok:
        return "whole", "no seed saved a pack"
    for r in ok:
        for st in states:
            m = r.get(st)
            if not m:
                return "whole", f"seed {r['seed']} has no {st} pack"
            if m["core_fraction"] is None:
                return "whole", f"seed {r['seed']}, {st}: {m['core_warning']}"
            if m["core_warning"]:
                return "whole", f"seed {r['seed']}, {st}: the core is too small to trust ({m['core_warning']})"
    return "core", (f"every seed has a core {CORE_MARGIN_COARSE} coarse diameters from wall, floor and "
                    "surface, wide enough to trust, in every state")


def _exit_info(seed_dir):
    rr = os.path.join(seed_dir, "run_result.json")
    if os.path.isfile(rr):
        try:
            with open(rr, encoding="utf-8") as fh:
                got = json.load(fh)
            if isinstance(got, dict):
                return got
        except (ValueError, UnicodeDecodeError, OSError):
            pass
        return {"exit_code": None, "timed_out": None, "seconds": None, "error": "run_result.json is unreadable"}
    log = os.path.join(seed_dir, "run.log")
    code = None
    if os.path.isfile(log):
        with open(log, encoding="utf-8", errors="replace") as fh:
            for kind, f in parse_events(fh.read()):
                if kind in ("DONE", "ERROR") and "code" in f:
                    code = int(f["code"])
    return {"exit_code": code, "timed_out": None, "seconds": None}


def _error_message(seed_dir):
    log = os.path.join(seed_dir, "run.log")
    if not os.path.isfile(log):
        return None
    with open(log, encoding="utf-8", errors="replace") as fh:
        for kind, f in parse_events(fh.read()):
            if kind == "ERROR":
                return f.get("msg")
    return None


def _shapes_outer(seed_dir):
    """{group: outer_radius_max} from the program's `SHAPES group=... outer_radius_max=...` lines."""
    log = os.path.join(seed_dir, "run.log")
    out = {}
    if os.path.isfile(log):
        with open(log, encoding="utf-8", errors="replace") as fh:
            for m in re.finditer(r"SHAPES group=(\S+) type=\S+ shapes=\d+ outer_radius_max=([0-9.eE+-]+)", fh.read()):
                try:
                    out[m.group(1)] = float(m.group(2))
                except ValueError:
                    pass
    return out


def _tap_curve(path):
    """(rows, problem): the rows of TapCurve.csv up to the first unreadable one (a missing field or a
    value that is not a finite number), and a note on that row, or None when every row reads."""
    if not os.path.isfile(path):
        return None, None
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for k, r in enumerate(rows, 2):            # line 1 is the header
        try:
            row = {"tap": int(float(r["tap"])), "height": float(r["height"]), "fraction": float(r["fraction"])}
            if not all(math.isfinite(v) for v in row.values()):
                raise ValueError("not a finite number")
        except (KeyError, ValueError, TypeError) as exc:
            why = "a field is missing" if isinstance(exc, (KeyError, TypeError)) else "a value is not a finite number"
            return out, (f"TapCurve.csv line {k} is unreadable ({why}); the tap curve keeps the {len(out)} "
                         "rows before it")
        out.append(row)
    return out, None


def build(folder: str) -> dict:
    folder = os.path.abspath(folder)
    cj = os.path.join(folder, "choices.json")
    if not os.path.isfile(cj):
        raise ValueError(f"{folder}: no choices.json; this is not a powder-card run folder")
    try:
        with open(cj, encoding="utf-8") as fh:
            plan = json.load(fh)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{cj}: not readable JSON ({type(exc).__name__}); the run folder is damaged") from None
    need = ("mode", "groups", "seeds", "coarse_um", "unit_um", "container", "grains", "taps", "tap_height",
            "friction", "solid_density_g_cm3", "card", "title")
    missing = [k for k in need if not isinstance(plan, dict) or k not in plan]
    if missing:
        raise ValueError(f"{cj}: incomplete, {', '.join(missing)} missing; the run folder is damaged (write it "
                         "again with card run)")
    tapped = plan["mode"] == "pour+tap"
    rho_v = sum(g["volume_share"] * g["density_g_cm3"] for g in plan["groups"]) or 1.0
    for g in plan["groups"]:            # folders written before the weight split was stored
        g.setdefault("weight_percent_actual", g["volume_share"] * g["density_g_cm3"] / rho_v * 100.0)
    states = ["poured", "tapped"] if tapped else ["poured"]
    margin = CORE_MARGIN_COARSE * plan["coarse_um"] / plan["unit_um"]
    seeds, warnings = [], list(plan.get("warnings", []))
    for s in plan["seeds"]:
        sd = os.path.join(folder, f"seed_{s}")
        row = {"seed": s, **_exit_info(sd)}
        save = os.path.join(sd, "Output1")
        info_path = os.path.join(save, "RunInfo.json")
        info = None
        if os.path.isfile(info_path):
            try:
                with open(info_path, encoding="utf-8-sig") as fh:
                    info = json.load(fh)
                if not isinstance(info, dict):
                    raise ValueError("not a JSON object")
            except (ValueError, UnicodeDecodeError, OSError) as exc:
                info = None
                row["run_info_unreadable"] = True
                warnings.append(f"seed {s}: RunInfo.json is unreadable ({type(exc).__name__}); this seed's "
                                "run information is left out")
        for k in ("requested_grains", "saved_grains", "lost_grains", "settled", "overfilled",
                  "taps_done", "tap_plateau_reached", "poured_fraction", "final_fraction",
                  "cohesion_step_ratio", "cohesion_step_limit", "poured_settled"):
            row[k] = None if info is None else info.get(k)   # absent in older builds: None
        # grains hidden by Disappear At Bottom (written only when a group has it on): absent = 0;
        # no RunInfo.json: unknown (None)
        gone = None if info is None else info.get("disappeared_grains", 0)
        row["disappeared_grains"] = gone if isinstance(gone, int) and not isinstance(gone, bool) and gone >= 0 else None
        # poured and final state settled: in a pour-only run the final state is the poured one
        row["final_settled"] = row["settled"]
        if not tapped:
            row["poured_settled"] = row["settled"]
        row["saved"] = (row.get("exit_code") == 0 and os.path.isfile(os.path.join(save, "Results.dat"))
                        and not row.get("run_info_unreadable"))
        row["poured"] = row["tapped"] = None
        if not row["saved"]:
            msg = row.get("error") or _error_message(sd)
            why = "killed at the time limit" if row.get("timed_out") else f"exit {row.get('exit_code')}"
            warnings.append(f"seed {s}: no final pack ({why}" + (f": {msg}" if msg else "") + "); left out")
            if msg and "does not fit in the container" in msg:
                warnings.append(f"seed {s}: the program refused this seed because one of the grains it drew is longer "
                                "than the container is wide (its fit rule, spec 9.3); the tool's estimate of the "
                                "longest grain was too short. Leave [run] width_coarse out so the tool widens the "
                                "container, or give a larger width_coarse")
            if msg and "unknown" in msg.lower():
                warnings.append("this build does not know a key the card asked for (spec 9.1/9.2 keys need the "
                                "tap-density physics build)")
        else:
            poured_file = os.path.join(save, "Results_poured.dat" if tapped else "Results.dat")
            try:
                row["poured"] = measure_pack(poured_file, margin)
                if tapped:
                    row["tapped"] = measure_pack(os.path.join(save, "Results.dat"), margin)
            except (ValueError, OSError) as exc:
                row["saved"] = False
                warnings.append(f"seed {s}: pack unreadable ({exc}); left out")
        row["outer_radius_max"] = _shapes_outer(sd)
        row["tap_curve"], bad_curve = _tap_curve(os.path.join(save, "TapCurve.csv"))
        if bad_curve:
            warnings.append(f"seed {s}: {bad_curve}")
        if not row["saved"]:
            # the RunInfo.json of a seed without a final pack describes its poured save: no final state
            row["final_settled"] = row["settled"] = row["overfilled"] = None
            row["tap_plateau_reached"] = None
            if tapped:
                row["taps_done"] = max((t["tap"] for t in row["tap_curve"] or []), default=None)
        if row["settled"] is False:
            warnings.append(f"seed {s}: the pack had not settled when it was saved (settled: false)")
        if tapped and row["poured_settled"] is False:
            warnings.append(f"seed {s}: the poured pack had not settled when it was saved (poured_settled: false)")
        # a seed without a final pack has no tapped state: no "lower bound" for it
        row["tap_state"] = _tap_state(row, plan) if tapped and row["saved"] else None
        if row["tap_state"] == "limit":
            warnings.append(f"seed {s}: the tap limit ({row['taps_done']} taps) was reached before the plateau: its "
                            "tapped density is a lower bound")
        if row["overfilled"] is True:
            warnings.append(f"seed {s}: overfilled: grains at rest above the rim")
        for st in states:
            m = row.get(st)
            if m and m.get("above_rim"):
                warnings.append(f"seed {s}, {st} state: {m['above_rim']} grains have their centre above the rim "
                                "(the program's overfilled rule, counted on the saved pack without its at-rest "
                                "test); treat the top of this pack with care")
        if row["disappeared_grains"]:
            warnings.append(f"seed {s}: {row['disappeared_grains']} grains were hidden by Disappear At Bottom and "
                            "are not in the saved pack")
        if isinstance(row["lost_grains"], int) and row["lost_grains"] > 0:
            warnings.append(f"seed {s}: {row['lost_grains']} grains lost")
        if tapped and row["saved"] and isinstance(row["taps_done"], int) and row["taps_done"] < plan["taps"] \
                and row["tap_plateau_reached"] is not True:
            warnings.append(f"seed {s}: only {row['taps_done']} of {plan['taps']} taps done")
        seeds.append(row)
    measure, reason = choose_measure(seeds, states)
    for r in seeds:
        for st in states:
            m = r.get(st)
            if m:
                m["measure"] = measure
                m["fraction"] = m["core_fraction"] if measure == "core" else m["whole_fraction"]
                rho = m["solid_density_g_cm3"]
                m["density_g_cm3"] = m["fraction"] * rho if rho else None
        r["hausner"] = None
        if tapped and r.get("poured") and r.get("tapped") and r["poured"]["density_g_cm3"] and r["tapped"]["density_g_cm3"]:
            r["hausner"] = r["tapped"]["density_g_cm3"] / r["poured"]["density_g_cm3"]
    if measure == "whole":
        warnings.append(f"whole-pack values used (not the core): {reason}")
    ok = [r for r in seeds if r["saved"]]
    if len(ok) < 3:
        warnings.append(f"too few seeds: {len(ok)} saved a pack; the spread needs at least 3")
    width_c = plan["container"]["width_coarse_diameters"]
    if width_c < 5 * 0.99:
        warnings.append(f"narrow container: {width_c:.3g} coarse diameters wide (under 5)")
    if plan.get("fines_cut"):
        fc = plan["fines_cut"]
        warnings.append(f"fines truncated below {fc['below_um']:.3g} um ({fc['volume_percent']:.3g} % of the volume)")

    def col(state, key):
        return [r[state][key] if r.get(state) else None for r in ok]

    summary = {"measure": measure, "measure_reason": reason}
    for st in states:
        summary[st] = {k: _stats(col(st, k)) for k in ("fraction", "density_g_cm3", "core_fraction",
                                                       "whole_fraction")}
    if tapped:
        summary["hausner"] = _stats([r["hausner"] for r in ok])
        summary["taps_done"] = [r["taps_done"] for r in ok]
        summary["tap_plateau_reached"] = [r["tap_plateau_reached"] for r in ok]
        summary["tap_states"] = [r["tap_state"] for r in ok]
        summary["tapped_lower_bound"] = any(t == "limit" for t in summary["tap_states"])
        summary["tap_curve"] = mean_tap_curve([r["tap_curve"] for r in ok])
    summary["poured_settled"] = [r["poured_settled"] for r in ok]
    summary["final_settled"] = [r["final_settled"] for r in ok]
    summary["cohesion_step_ratio"] = [r["cohesion_step_ratio"] for r in ok]
    summary["cohesion_step_limit"] = [r.get("cohesion_step_limit") for r in ok]
    shapes_run = sorted({t for r in ok for st in states if r.get(st) for t in r[st]["shape_types"]})
    summary["shape_types"] = shapes_run
    # each powder's weight share per seed, from the saved final packs (grain group k = powder k)
    final = "tapped" if tapped else "poured"
    for k, g in enumerate(plan["groups"], 1):
        per = [r[final]["weight_percent_by_group"].get(k, 0.0) if r.get(final) and r[final].get("weight_percent_by_group")
               else None for r in ok]
        g["weight_percent_seeds"] = per
        g["weight_percent_run"] = _stats(per)
    summary["true_shapes"] = any(r[st]["true_shapes"] for r in ok for st in states if r.get(st))
    rep = {"folder": folder, "card": plan["card"], "title": plan["title"], "mode": plan["mode"],
           "validation_note": VALIDATION_NOTE, "summary": summary, "seeds": seeds,
           "warnings": list(dict.fromkeys(warnings)),
           "settings": {"unit_um": plan["unit_um"], "coarse_um": plan["coarse_um"],
                        "container": plan["container"], "grains_requested": plan["grains"],
                        "seeds": plan["seeds"], "taps": plan["taps"], "tap_height": plan["tap_height"],
                        "friction": plan["friction"], "frictions": plan.get("frictions") or {},
                        "tap_rate": plan.get("tap_rate"),
                        "parameters_from_card": plan.get("parameters_from_card") or {},
                        "parameters_written": plan.get("parameters_written") or {},
                        "solid_density_g_cm3": plan["solid_density_g_cm3"],
                        "core_margin_units": margin, "fines_cut": plan.get("fines_cut"),
                        "cohesion": plan.get("cohesion"), "contact": plan.get("contact") or {},
                        "plateau": plan.get("plateau"), "time_step": plan.get("time_step"),
                        "parameters_file": os.path.join(folder, "Parameters.txt"),
                        "groups": plan["groups"]}}
    return rep


def _tap_state(row, plan):
    """"plateau", "limit" (tap limit hit without the plateau), "fixed" (a fixed tap count, no
    plateau asked) or None (not known)."""
    if not plan.get("plateau"):
        return "fixed"
    if row.get("tap_plateau_reached") is True:
        return "plateau"
    if row.get("tap_plateau_reached") is False:
        return "limit"
    return None


def mean_tap_curve(curves):
    """[(tap, mean fraction, number of seeds)] over the seeds' tap curves; a tap counts the seeds
    whose curve reaches it (a plateau run stops at its own tap)."""
    acc = {}
    for c in curves:
        for r in c or []:
            if math.isfinite(r["fraction"]):
                acc.setdefault(r["tap"], []).append(r["fraction"])
    return [(t, float(np.mean(v)), len(v)) for t, v in sorted(acc.items())]


def tap_curve_text(curve, rows=21, width=40):
    """A plain-text plot of the mean tap curve: at most `rows` lines (every k-th tap and the last),
    a bar from the lowest to the highest mean fraction."""
    if not curve:
        return []
    k = max(1, math.ceil((len(curve) - 1) / (rows - 1)))
    pick = curve[::k]
    if pick[-1][0] != curve[-1][0]:
        pick.append(curve[-1])
    lo = min(f for _, f, _ in curve)
    hi = max(f for _, f, _ in curve)
    span = hi - lo if hi > lo else 1.0
    out = [f"  {'tap':>5} {'fraction %':>10} {'seeds':>5}  {lo * 100:.2f} % to {hi * 100:.2f} %"]
    for t, f, n in pick:
        out.append(f"  {t:>5} {f * 100:>10.2f} {n:>5}  " + "#" * (1 + int(round((f - lo) / span * (width - 1)))))
    return out


def _fmt(st, k=4, pct=False):
    if not st or st["n"] == 0:
        return "n/a"
    f = (lambda x: f"{x * 100:.{k - 2}f} %") if pct else (lambda x: f"{x:.{k}g}")
    sd = f" +/- {st['sd'] * 100:.2f}" if (pct and st["sd"] is not None) else (
        f" +/- {st['sd']:.3g}" if st["sd"] is not None else "")
    return f"{f(st['mean'])}{sd} (min {f(st['min'])}, max {f(st['max'])}, {st['n']} seeds)"


def text(rep: dict) -> str:
    s = rep["summary"]
    st = rep["settings"]
    me = s["measure"]
    name = {"core": "core", "whole": "whole pack"}[me]
    L = [f"Tap-density report: {rep['title']}", f"Card: {rep['card']}", f"Run folder: {rep['folder']}", "",
         rep["validation_note"], "",
         f"Measure: {name} ({s['measure_reason']}). Values are mean +/- sample standard deviation (n - 1) "
         "over the seeds that saved.", ""]
    L.append("Poured state" + (" (before taps)" if rep["mode"] == "pour+tap" else ""))
    L.append(f"  packing fraction ({name}): {_fmt(s['poured']['fraction'], pct=True)}")
    L.append(f"  density ({name}): {_fmt(s['poured']['density_g_cm3'])} g/cm3")
    other = "whole_fraction" if me == "core" else "core_fraction"
    L.append(f"  for comparison, {'whole pack' if me == 'core' else 'core'}: {_fmt(s['poured'][other], pct=True)}")
    if "tapped" in s:
        done = ", ".join("-" if t is None else str(t) for t in s["taps_done"]) or "none (no seed saved a pack)"
        plat = ", ".join("-" if t is None else str(t) for t in s["tap_plateau_reached"]) or "none"
        L.append(f"Tapped state ({st['taps']} taps asked; taps done per seed: {done}; plateau reached: {plat})")
        L.append(f"  packing fraction ({name}): {_fmt(s['tapped']['fraction'], pct=True)}")
        L.append(f"  density ({name}): {_fmt(s['tapped']['density_g_cm3'])} g/cm3")
        L.append(f"  for comparison, {'whole pack' if me == 'core' else 'core'}: {_fmt(s['tapped'][other], pct=True)}")
        L.append(f"Hausner ratio ({name}, tapped / poured density): {_fmt(s['hausner'])}")
        states = s.get("tap_states") or []
        if any(t == "limit" for t in states):
            L.append(f"  The tap limit was hit before the plateau in {sum(t == 'limit' for t in states)} of {len(states)} "
                     "seeds: their tapped density and Hausner ratio are lower bounds (raise [run] taps)")
        elif states and all(t == "plateau" for t in states):
            L.append("  Every seed reached the tap plateau (spec 9.2)")
    L.append("")
    L.append("States settled (per seed that saved): poured " + _flags(s.get("poured_settled"))
             + "; final " + _flags(s.get("final_settled")))
    if "tapped" in s:
        L.append("Tapping per seed: " + (", ".join({"plateau": "plateau reached", "limit": "tap limit hit (lower bound)",
                                                   "fixed": "fixed tap count"}.get(t, "not reported")
                                                  for t in s.get("tap_states") or []) or "none (no seed saved a pack)"))
    L.append("")
    L.append(f"Seeds (fractions: {name}, %)")
    L.append(f"  {'seed':>4} {'exit':>4} {'requested':>9} {'saved':>6} {'lost':>5} {'hidden':>6} {'poured settled':>14} "
             f"{'final settled':>13} {'overfilled':>10} {'taps':>5} {'tapping':>9} {'poured':>8} {'tapped':>8} "
             f"{'hausner':>7}")
    for r in rep["seeds"]:
        def f(x, k):
            return "-" if x is None else (f"{x * 100:.2f}" if k == "pct" else f"{x:.4g}" if k == "g" else str(x))
        L.append(f"  {r['seed']:>4} {f(r.get('exit_code'), ''):>4} {f(r['requested_grains'], ''):>9} "
                 f"{f(r['saved_grains'], ''):>6} {f(r['lost_grains'], ''):>5} {f(r.get('disappeared_grains'), ''):>6} "
                 f"{f(r.get('poured_settled'), ''):>14} "
                 f"{f(r.get('final_settled'), ''):>13} {f(r['overfilled'], ''):>10} {f(r['taps_done'], ''):>5} "
                 f"{f(r.get('tap_state'), ''):>9} "
                 f"{f(r['poured']['fraction'] if r.get('poured') else None, 'pct'):>8} "
                 f"{f(r['tapped']['fraction'] if r.get('tapped') else None, 'pct'):>8} {f(r['hausner'], 'g'):>7}")
    L.append("")
    c = st["container"]
    L.append("Settings")
    L.append(f"  1 unit = {st['unit_um']:g} um; coarse diameter (volume D90) {st['coarse_um']:.4g} um")
    L.append(f"  cylinder {c['inner_diameter']:.4g} units wide ({c['width_coarse_diameters']:.3g} coarse "
             f"diameters), {c['height']:.4g} tall; {st['grains_requested']} grains requested")
    pw = st.get("parameters_written") or {}
    fr = st.get("frictions") or {}
    fr_vals = set(fr.values())
    fr_text = (f"{st['friction']:g}" if not fr else f"{next(iter(fr_vals)):g}" if len(fr_vals) == 1
               else "; ".join(f"{k} {v:g}" for k, v in fr.items()))
    rate = pw.get("Tap Rate", st.get("tap_rate"))
    L.append(f"  taps {st['taps']} of {st['tap_height']:.3g} units"
             + (f" at {float(rate):g} a simulated second" if rate is not None and st['taps'] else "")
             + f"; friction {fr_text}; seeds {', '.join(str(x) for x in st['seeds'])}")
    if st.get("parameters_from_card"):
        L.append("  [parameters] from the card, as written to the parameter file: "
                 + ", ".join(f"{k} = {v}" for k, v in st["parameters_from_card"].items()))
    L.append(f"  core: {st['core_margin_units']:.3g} units ({CORE_MARGIN_COARSE} coarse diameters) from wall, "
             "floor and surface; density = fraction x the pack's solid density")
    for g in st["groups"]:
        act = g.get("weight_percent_actual", g["weight_percent"])
        wr = g.get("weight_percent_run") or {}
        got = (f"{wr['mean']:.4g} wt % in the packs (mean over {wr['n']} seeds"
               + (f", +/- {wr['sd']:.2g}, {wr['min']:.4g} to {wr['max']:.4g}" if wr.get("sd") is not None else "")
               + f"; {act:.4g} planned)") if wr.get("n") else f"{act:.4g} wt % planned (no pack saved)"
        L.append(f"  powder {g['label']}: {g['weight_percent']:g} wt % in the card, {got}, "
                 f"{g['density_g_cm3']:g} g/cm3, {g['number_share'] * 100:.3g} % of the grains ({g['source']})")
        if g.get("as_read"):
            from .card import as_read_text
            L.append(f"    size data {as_read_text(g['as_read'])}")
    for g in st["groups"]:
        line = f"  grains of {g['label']}: {_shape_text(g)}"
        k = rep["settings"]["groups"].index(g) + 1
        got = [r.get("outer_radius_max", {}).get(f"B1-G{k}") for r in rep["seeds"]]
        if g.get("shape") and any(x is not None for x in got):
            est = g["shape"].get("outer_radius_bound")
            line += ("; largest outer radius the program drew, per seed: "
                     + ", ".join("-" if x is None else f"{x:.3g}" for x in got)
                     + (f" (the tool's estimate {est:.3g})" if est else ""))
        L.append(line)
    if s.get("true_shapes"):
        L.append("  packing fractions of the Polyhedron and Clump grains are from their true shapes (Shapes.json); "
                 "every grain has the volume of the sphere of its PSD diameter")
    L += _contact_text(st.get("contact") or {}, s.get("cohesion_step_ratio") or [], st, s.get("cohesion_step_limit") or [])
    L.append(f"  parameters: {st['parameters_file']}")
    curve = s.get("tap_curve")
    if curve:
        L.append("")
        L.append("Tap curve (mean over the seeds of TapCurve.csv: the program's whole-container fraction, not the "
                 "measure above)")
        L += tap_curve_text(curve)
        if len({n for _, _, n in curve}) > 1:
            L.append("  (each tap is the mean over the seeds still tapping, the 'seeds' column: when a seed stops, "
                     "at its plateau or limit, the mean shifts to the others)")
    if rep["warnings"]:
        L.append("")
        L.append("Warnings")
        L += [f"  - {w}" for w in rep["warnings"]]
    return "\n".join(L) + "\n"


def _flags(v):
    if not v:
        return "-"
    return ", ".join("yes" if x is True else "NO" if x is False else "not reported" for x in v)


def _shape_text(g):
    sh = g.get("shape")
    if not sh:
        return "Sphere"
    if sh.get("files"):
        return f"{sh['type']} from {len(sh['files'])} shape file(s)"
    return f"{sh['type']} ({sh.get('parameters', '')})" + (" suggested from outline statistics" if sh.get("suggested") else "")


def _contact_text(ct, ratios, st, limits=()):
    if not ct:
        return []
    out = []
    asked, run = ct.get("cohesion_asked"), ct.get("cohesion")
    if asked:
        out.append(f"  cohesion: asked {asked:.4g}, run {run:.4g} simulation units"
                   + (f" (CAPPED at {run / asked * 100:.3g} % of the value asked: see choices.txt)" if ct.get("capped") else "")
                   + f"; cohesion range {ct.get('cohesion_range', 0.02):g}")
        planned = ct.get("step_ratio")
        limits = list(limits) + [None] * (len(ratios) - len(limits))
        got = ", ".join("-" if x is None else f"{x:.3g}" + ("" if lim is None else f" of {lim:g}")
                        for x, lim in zip(ratios, limits))
        bind = (f", {ct['binding_group']}, the group nearest its own limit" if ct.get("binding_group") else "")
        out.append(f"  cohesion step ratio: planned {planned:.3g} (limit {ct.get('step_ratio_limit', 0.5):g}{bind}); "
                   f"the program's per seed: {got}")
        if ct.get("bond"):
            b = ct["bond"]
            out.append(f"  Bond number (grain on a flat wall) asked -> run: finest {b['finest']['d_um']:.3g} um {b['finest']['asked']:.3g} -> "
                       f"{b['finest']['run']:.3g}; coarsest {b['coarsest']['d_um']:.3g} um {b['coarsest']['asked']:.3g} -> "
                       f"{b['coarsest']['run']:.3g}")
    else:
        out.append("  cohesion: none")
    rr = ct.get("rolling_resistance")
    none = ct.get("rolling_none") or []
    if rr and none:
        out.append(f"  rolling resistance: {rr:g}, on Sphere grains only (spec 9.1): " + ", ".join(none)
                   + (" gets" if len(none) == 1 else " get") + " none"
                   + ("" if ct.get("rolling_acts", True) else "; no powder is spheres, so it acted on nothing"))
    else:
        out.append(f"  rolling resistance: {rr:g}" if rr else "  rolling resistance: none")
    dt = ct.get("time_step", st.get("time_step") or 0.01)
    out.append(f"  Fixed Delta Time {dt:g}" + (f" (lowered from {ct.get('time_step_default', 0.01):g} for the cohesion)"
                                              if dt < ct.get("time_step_default", 0.01) and not ct.get("time_step_given") else "")
               + ("; results at different time steps are not comparable to better than about 1 point of packing "
                  "(halving the step moved a tapped fraction by 1.2 points at the same Bond number)"
                  if dt != ct.get("time_step_default", 0.01) else ""))
    w = ct.get("max_angular_velocity")
    out.append(f"  Max Angular Velocity {w:g} rad/s" if w else "  Max Angular Velocity: the prefabs' 7 rad/s")
    return out


def _finite(o):
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_finite(v) for v in o]
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, np.generic):
        return _finite(o.item())
    return o


def write(rep: dict, folder: str):
    with open(os.path.join(folder, "report.txt"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text(rep))
    with open(os.path.join(folder, "report.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(_finite(rep), fh, indent=2, allow_nan=False)
    cols = ["seed", "exit_code", "timed_out", "seconds", "saved", "requested_grains", "saved_grains",
            "lost_grains", "settled", "overfilled", "measure", "poured_fraction", "poured_density_g_cm3",
            "tapped_fraction", "tapped_density_g_cm3", "hausner", "poured_core_fraction",
            "poured_whole_fraction", "tapped_core_fraction", "tapped_whole_fraction",
            "solid_density_g_cm3", "taps_done", "tap_plateau_reached", "tap_state", "poured_settled",
            "final_settled", "cohesion_step_ratio", "cohesion_step_limit", "program_poured_fraction", "program_final_fraction",
            "disappeared_grains"]
    with open(os.path.join(folder, "seeds.csv"), "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(cols)
        for r in rep["seeds"]:
            po, ta = r.get("poured") or {}, r.get("tapped") or {}
            w.writerow([r["seed"], r.get("exit_code"), r.get("timed_out"), r.get("seconds"), r["saved"],
                        r["requested_grains"], r["saved_grains"], r["lost_grains"], r["settled"],
                        r["overfilled"], rep["summary"]["measure"], po.get("fraction"), po.get("density_g_cm3"),
                        ta.get("fraction"), ta.get("density_g_cm3"), r["hausner"], po.get("core_fraction"),
                        po.get("whole_fraction"), ta.get("core_fraction"), ta.get("whole_fraction"),
                        (ta or po).get("solid_density_g_cm3"), r["taps_done"], r["tap_plateau_reached"],
                        r.get("tap_state"), r.get("poured_settled"), r.get("final_settled"),
                        r.get("cohesion_step_ratio"), r.get("cohesion_step_limit"), r.get("poured_fraction"), r.get("final_fraction"),
                        r.get("disappeared_grains")])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m particula report",
                                 description="Build the report of a card run, print it and write "
                                             "report.txt, report.json and seeds.csv into the folder.")
    ap.add_argument("folder")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--no-write", action="store_true", help="print only; do not write the files")
    a = ap.parse_args(argv)
    try:
        rep = build(a.folder)
        if not a.no_write:
            write(rep, a.folder)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(_finite(rep), indent=2, allow_nan=False) if a.json else text(rep), end="" if not a.json else "\n")
    missing = [r["seed"] for r in rep["seeds"] if not r["saved"]]
    if missing:
        print(f"no final pack from seed {', '.join(str(x) for x in missing)} ({len(missing)} of the "
              f"{len(rep['seeds'])} seeds; see the warnings)", file=sys.stderr)
        return 1
    return 0
