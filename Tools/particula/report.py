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
- from RunInfo.json: grains requested, saved and lost, settled, overfilled, and when the build
  writes them (spec 9.2) taps_done and tap_plateau_reached; TapCurve.csv when present.
The summary gives mean, sample standard deviation (n - 1), minimum and maximum over the seeds that
saved; seeds that did not save are listed and left out.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import sys

import numpy as np

from . import density as dn
from .results import load_pack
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
        with open(rr, encoding="utf-8") as fh:
            return json.load(fh)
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


def _tap_curve(path):
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        try:
            out.append({"tap": int(float(r["tap"])), "height": float(r["height"]),
                        "fraction": float(r["fraction"])})
        except (KeyError, ValueError):
            return None
    return out


def build(folder: str) -> dict:
    folder = os.path.abspath(folder)
    cj = os.path.join(folder, "choices.json")
    if not os.path.isfile(cj):
        raise ValueError(f"{folder}: no choices.json; this is not a powder-card run folder")
    with open(cj, encoding="utf-8") as fh:
        plan = json.load(fh)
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
            with open(info_path, encoding="utf-8-sig") as fh:
                info = json.load(fh)
        for k in ("requested_grains", "saved_grains", "lost_grains", "settled", "overfilled",
                  "taps_done", "tap_plateau_reached", "poured_fraction", "final_fraction"):
            row[k] = None if info is None else info.get(k)
        row["saved"] = row.get("exit_code") == 0 and os.path.isfile(os.path.join(save, "Results.dat"))
        row["poured"] = row["tapped"] = None
        if not row["saved"]:
            msg = row.get("error") or _error_message(sd)
            why = "killed at the time limit" if row.get("timed_out") else f"exit {row.get('exit_code')}"
            warnings.append(f"seed {s}: no final pack ({why}" + (f": {msg}" if msg else "") + "); left out")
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
        row["tap_curve"] = _tap_curve(os.path.join(save, "TapCurve.csv"))
        if row["settled"] is False:
            warnings.append(f"seed {s}: the pack had not settled when it was saved (settled: false)")
        if row["overfilled"] is True:
            warnings.append(f"seed {s}: overfilled: grains at rest above the rim")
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
    rep = {"folder": folder, "card": plan["card"], "title": plan["title"], "mode": plan["mode"],
           "validation_note": VALIDATION_NOTE, "summary": summary, "seeds": seeds,
           "warnings": list(dict.fromkeys(warnings)),
           "settings": {"unit_um": plan["unit_um"], "coarse_um": plan["coarse_um"],
                        "container": plan["container"], "grains_requested": plan["grains"],
                        "seeds": plan["seeds"], "taps": plan["taps"], "tap_height": plan["tap_height"],
                        "friction": plan["friction"], "solid_density_g_cm3": plan["solid_density_g_cm3"],
                        "core_margin_units": margin, "fines_cut": plan.get("fines_cut"),
                        "cohesion": plan.get("cohesion"),
                        "parameters_file": os.path.join(folder, "Parameters.txt"),
                        "groups": plan["groups"]}}
    return rep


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
        done = ", ".join("-" if t is None else str(t) for t in s["taps_done"])
        plat = ", ".join("-" if t is None else str(t) for t in s["tap_plateau_reached"])
        L.append(f"Tapped state ({st['taps']} taps asked; taps done per seed: {done}; plateau reached: {plat})")
        L.append(f"  packing fraction ({name}): {_fmt(s['tapped']['fraction'], pct=True)}")
        L.append(f"  density ({name}): {_fmt(s['tapped']['density_g_cm3'])} g/cm3")
        L.append(f"  for comparison, {'whole pack' if me == 'core' else 'core'}: {_fmt(s['tapped'][other], pct=True)}")
        L.append(f"Hausner ratio ({name}, tapped / poured density): {_fmt(s['hausner'])}")
    L.append("")
    L.append(f"Seeds (fractions: {name}, %)")
    L.append(f"  {'seed':>4} {'exit':>4} {'requested':>9} {'saved':>6} {'lost':>5} {'settled':>7} "
             f"{'overfilled':>10} {'taps':>5} {'poured':>8} {'tapped':>8} {'hausner':>7}")
    for r in rep["seeds"]:
        def f(x, k):
            return "-" if x is None else (f"{x * 100:.2f}" if k == "pct" else f"{x:.4g}" if k == "g" else str(x))
        L.append(f"  {r['seed']:>4} {f(r.get('exit_code'), ''):>4} {f(r['requested_grains'], ''):>9} "
                 f"{f(r['saved_grains'], ''):>6} {f(r['lost_grains'], ''):>5} {f(r['settled'], ''):>7} "
                 f"{f(r['overfilled'], ''):>10} {f(r['taps_done'], ''):>5} "
                 f"{f(r['poured']['fraction'] if r.get('poured') else None, 'pct'):>8} "
                 f"{f(r['tapped']['fraction'] if r.get('tapped') else None, 'pct'):>8} {f(r['hausner'], 'g'):>7}")
    L.append("")
    c = st["container"]
    L.append("Settings")
    L.append(f"  1 unit = {st['unit_um']:g} um; coarse diameter (volume D90) {st['coarse_um']:.4g} um")
    L.append(f"  cylinder {c['inner_diameter']:.4g} units wide ({c['width_coarse_diameters']:.3g} coarse "
             f"diameters), {c['height']:.4g} tall; {st['grains_requested']} grains requested")
    L.append(f"  taps {st['taps']} of {st['tap_height']:.3g} units; friction {st['friction']:g}; seeds "
             f"{', '.join(str(x) for x in st['seeds'])}")
    L.append(f"  core: {st['core_margin_units']:.3g} units ({CORE_MARGIN_COARSE} coarse diameters) from wall, "
             "floor and surface; density = fraction x the pack's solid density")
    for g in st["groups"]:
        act = g.get("weight_percent_actual", g["weight_percent"])
        L.append(f"  powder {g['label']}: {g['weight_percent']:g} wt % in the card, {act:.4g} wt % in the run, "
                 f"{g['density_g_cm3']:g} g/cm3, {g['number_share'] * 100:.3g} % of the grains ({g['source']})")
    L.append(f"  parameters: {st['parameters_file']}")
    if rep["warnings"]:
        L.append("")
        L.append("Warnings")
        L += [f"  - {w}" for w in rep["warnings"]]
    return "\n".join(L) + "\n"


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
            "solid_density_g_cm3", "taps_done", "tap_plateau_reached"]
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
                        (ta or po).get("solid_density_g_cm3"), r["taps_done"], r["tap_plateau_reached"]])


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
    return 0
