"""Tests for particula.report on small synthetic run folders (made-up Results.dat and RunInfo.json,
no program needed). Expected values are worked out by hand in the comments."""
import csv
import json
import math
import os

import numpy as np
import pytest

from particula import card as C
from particula import report as R

TOL = 1e-12
HEAD = ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 ScaleX ScaleY ScaleZ "
        "Mass Density Volume SurfaceArea\n")


def write_pack(path, d, spacing, radius, height, rho):
    """A simple cubic lattice of spheres of diameter d, `spacing` apart, centres inside a cylinder
    of `radius` (keeping d/2 from the wall) and below `height`."""
    rows = []
    n = int(radius / spacing) + 1
    zs = np.arange(d / 2, height, spacing)
    k = 0
    for z in (float(v) for v in zs):       # plain floats: a numpy 2 scalar repr is np.float64(...)
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                x, y = i * spacing, j * spacing
                if math.hypot(x, y) + d / 2 <= radius:
                    k += 1
                    v = math.pi / 6 * d ** 3
                    rows.append(f"B1-G1-I{k} {x!r} {y!r} {z!r} 0 0 0 {d} {d} {d} {rho * v!r} {rho} {v!r} 1\n")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(HEAD + "".join(rows))
    return k


def run_info(path, *, settled=True, overfilled=False, n=0, taps_done=None, diameter=8.0):
    info = {"container": {"type": "Cylinder", "inner_diameter": diameter, "height": 12.0, "floor_z": 0.0},
            "requested_grains": n, "saved_grains": n, "lost_grains": 0, "settled": settled,
            "overfilled": overfilled}
    if taps_done is not None:
        info["taps_done"] = taps_done
        info["tap_plateau_reached"] = False
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(info, fh)


def powder_file(folder, name, diameters, density):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".toml"), "w", encoding="utf-8") as fh:
        fh.write(f'name = "{name}"\nmaterial = "made up"\ndensity_g_cm3 = {density}\ndensity_source = "made up"\n'
                 f'size_source = "made up"\ndate = "2025-01-01"\n[size]\ndiameters_um = {list(diameters)}\n')


@pytest.fixture
def folder(tmp_path):
    """A planned run (3 seeds, pour+tap, unit 20 um so a grain of 20 um is 1 unit, coarse diameter
    1 unit, core margin 1.5) with synthetic packs: grains d = 0.5 units in a cylinder 8 wide.
    Poured: lattice spacing 0.55, tapped: 0.5. Seed 1 grains at 8000 kg/m3, seed 2 at 6000;
    seed 3 failed (exit 5). Seed 1 did not settle, seed 2 is overfilled."""
    powder_file(str(tmp_path / "lib"), "p", [20.0], 8.0)
    card = tmp_path / "c.toml"
    card.write_text('library = "lib"\n[[powder]]\nname = "p"\nweight_percent = 100\n'
                    '[run]\nmode = "pour+tap"\nwidth_coarse = 8\nseeds = 3\ntaps = 20\n', encoding="utf-8")
    plan = C.plan_card(C.read_card(str(card)))
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    for s, rho in ((1, 8000), (2, 6000)):
        o = out / f"seed_{s}" / "Output1"
        n = write_pack(str(o / "Results.dat"), 0.5, 0.5, 4.0, 5.5, rho)
        write_pack(str(o / "Results_poured.dat"), 0.5, 0.55, 4.0, 5.5, rho)
        run_info(str(o / "RunInfo.json"), settled=(s != 1), overfilled=(s == 2), n=n, taps_done=20)
        (out / f"seed_{s}" / "run_result.json").write_text('{"exit_code": 0, "timed_out": false, "seconds": 1}')
    (out / "seed_3").mkdir()
    (out / "seed_3" / "run_result.json").write_text('{"exit_code": 5, "timed_out": false, "seconds": 9}')
    return str(out)


def test_report_on_a_synthetic_run(folder):
    rep = R.build(folder)
    s = rep["summary"]
    # core radius 4 - 1.5 = 2.5 units >= 2 D43 = 1: the core is trusted in every seed and state
    assert rep["settings"]["core_margin_units"] == pytest.approx(1.5, rel=TOL)
    assert s["measure"] == "core"
    r1 = rep["seeds"][0]
    assert r1["tapped"]["core_radius"] == pytest.approx(2.5, rel=TOL)
    # the failed seed is left out: two seeds
    assert s["tapped"]["fraction"]["n"] == 2 and not rep["seeds"][2]["saved"]
    # simple cubic lattice, spacing a: fraction (pi/6)(d/a)^3 in the bulk, here 0.5236 and 0.3934;
    # the core is cut through spheres and its bounds fall between lattice planes, so allow 3 % and 6 %
    f_t = r1["tapped"]["fraction"]
    f_p = r1["poured"]["fraction"]
    assert f_t == pytest.approx(math.pi / 6, rel=0.03)
    assert f_p == pytest.approx(math.pi / 6 * (0.5 / 0.55) ** 3, rel=0.06)
    # density = fraction x solid density: 8 g/cm3 for seed 1, 6 for seed 2
    assert r1["tapped"]["solid_density_g_cm3"] == pytest.approx(8.0, rel=TOL)
    assert r1["tapped"]["density_g_cm3"] == pytest.approx(f_t * 8.0, rel=TOL)
    # Hausner = tapped density / poured density = f_t / f_p (about (0.55/0.5)^3 = 1.331)
    assert r1["hausner"] == pytest.approx(f_t / f_p, rel=TOL)
    assert r1["hausner"] > 1.2
    # same lattice in both seeds, densities f_t x 8 and f_t x 6: mean 7 f_t, sample sd
    # sqrt(((8-7)^2 + (6-7)^2) / (2 - 1)) f_t = sqrt(2) f_t
    st = s["tapped"]["density_g_cm3"]
    assert st["mean"] == pytest.approx(7 * f_t, rel=1e-9)
    assert st["sd"] == pytest.approx(math.sqrt(2) * f_t, rel=1e-9)
    w = " ".join(rep["warnings"])
    assert "seed 1: the pack had not settled" in w and "seed 2: overfilled" in w
    assert "seed 3: no final pack (exit 5)" in w and "too few seeds: 2 saved" in w
    txt = R.text(rep)
    assert "Measure: core" in txt and "sample standard deviation (n - 1)" in txt
    assert "density (core)" in txt and "taps done per seed: 20, 20" in txt


def test_one_unreliable_core_switches_every_value_to_the_whole_pack(folder):
    # make seed 2's tapped pack a narrow column: in a cylinder 4 wide the core radius is
    # 2 - 1.5 = 0.5 < 2 D43 = 1, which density.py warns about
    o = os.path.join(folder, "seed_2", "Output1")
    write_pack(os.path.join(o, "Results.dat"), 0.5, 0.5, 2.0, 5.5, 6000)
    write_pack(os.path.join(o, "Results_poured.dat"), 0.5, 0.55, 2.0, 5.5, 6000)
    run_info(os.path.join(o, "RunInfo.json"), n=10, taps_done=20, diameter=4.0)
    rep = R.build(folder)
    s = rep["summary"]
    assert s["measure"] == "whole" and "seed 2" in s["measure_reason"]
    for r in rep["seeds"][:2]:
        for st in ("poured", "tapped"):
            assert r[st]["fraction"] == r[st]["whole_fraction"]
        assert r["hausner"] == pytest.approx(r["tapped"]["whole_fraction"] / r["poured"]["whole_fraction"], rel=TOL)
    assert any("whole-pack values used" in x for x in rep["warnings"])
    assert "Measure: whole pack" in R.text(rep)


def test_choose_measure_needs_a_core_in_every_state():
    ok = {"core_fraction": 0.6, "core_warning": None, "whole_fraction": 0.55}
    empty = {"core_fraction": None, "core_warning": "core region empty", "whole_fraction": 0.5}
    seeds = [{"seed": 1, "saved": True, "poured": ok, "tapped": empty},
             {"seed": 2, "saved": True, "poured": ok, "tapped": ok}]
    assert R.choose_measure(seeds, ["poured", "tapped"])[0] == "whole"
    assert R.choose_measure(seeds[1:], ["poured", "tapped"])[0] == "core"
    # a failed seed does not count either way
    assert R.choose_measure(seeds[1:] + [{"seed": 3, "saved": False}], ["poured", "tapped"])[0] == "core"


def test_solid_density_weights_grains_by_volume(tmp_path):
    # d = 1 at 8000 and d = 0.5 at 4000 kg/m3: (8 x 1 + 4 x 0.125) / (1 + 0.125) = 7.5556 g/cm3
    d = tmp_path / "Output1"
    d.mkdir()
    (d / "Results.dat").write_text(HEAD + "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 8000 0.5236 3\n"
                                          "B1-G2-I1 1.2 0 0.25 0 0 0 0.5 0.5 0.5 1 4000 0.0654 1\n", encoding="utf-8")
    run_info(str(d / "RunInfo.json"), diameter=4.0)
    m = R.measure_pack(str(d / "Results.dat"), 0.25)
    assert m["solid_density_g_cm3"] == pytest.approx(8.5 / 1.125, rel=TOL)


def test_report_command_writes_the_files(folder, capsys):
    from particula.__main__ import main
    # seed 3 of the fixture has no final pack (exit 5): the command says so and exits 1
    assert main(["report", folder]) == 1
    out = capsys.readouterr()
    assert "Measure: core" in out.out and "no final pack from seed 3 (1 of the 3 seeds" in out.err
    for f in ("report.txt", "report.json", "seeds.csv"):
        assert os.path.isfile(os.path.join(folder, f))
    rows = open(os.path.join(folder, "seeds.csv"), encoding="utf-8").read().splitlines()
    assert len(rows) == 4 and ",core," in rows[1]


# --- settled states, the plateau, the tap curve, contact and shapes ------------------------------
def planned_folder(tmp_path, card_extra, seeds=2):
    """A planned run of the one-powder card with `card_extra` lines in [run] (and after), and the
    lattice packs of `folder` in every seed; returns (folder, plan)."""
    powder_file(str(tmp_path / "lib"), "p", [20.0], 8.0)
    card = tmp_path / "c.toml"
    card.write_text('library = "lib"\n[[powder]]\nname = "p"\nweight_percent = 100\n'
                    f'[run]\nmode = "pour+tap"\nwidth_coarse = 8\nseeds = {seeds}\n' + card_extra, encoding="utf-8")
    plan = C.plan_card(C.read_card(str(card)))
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    for s in plan.seeds:
        o = out / f"seed_{s}" / "Output1"
        write_pack(str(o / "Results.dat"), 0.5, 0.5, 4.0, 5.5, 8000)
        write_pack(str(o / "Results_poured.dat"), 0.5, 0.55, 4.0, 5.5, 8000)
        (out / f"seed_{s}" / "run_result.json").write_text('{"exit_code": 0, "timed_out": false, "seconds": 1}')
    return str(out), plan


def info_file(folder, seed, **kw):
    info = {"container": {"type": "Cylinder", "inner_diameter": 8.0, "height": 12.0, "floor_z": 0.0},
            "requested_grains": 10, "saved_grains": 10, "lost_grains": 0, "settled": True, "overfilled": False}
    info.update(kw)
    with open(os.path.join(folder, f"seed_{seed}", "Output1", "RunInfo.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh)


def test_plateau_reached_or_tap_limit_hit(tmp_path):
    folder, plan = planned_folder(tmp_path, "plateau = true\ntaps = 20\nplateau_window = 5\n")
    info_file(folder, 1, taps_done=12, tap_plateau_reached=True)
    info_file(folder, 2, taps_done=20, tap_plateau_reached=False)
    rep = R.build(folder)
    assert [r["tap_state"] for r in rep["seeds"]] == ["plateau", "limit"]
    assert rep["summary"]["tapped_lower_bound"] is True
    assert any("seed 2: the tap limit (20 taps) was reached before the plateau" in w and "lower bound" in w
               for w in rep["warnings"])
    assert not any("only 12 of 20 taps" in w for w in rep["warnings"])    # a plateau is not a short run
    txt = R.text(rep)
    assert "lower bounds" in txt and "plateau reached, tap limit hit (lower bound)" in txt
    # both reached: no lower bound
    info_file(folder, 2, taps_done=15, tap_plateau_reached=True)
    rep = R.build(folder)
    assert rep["summary"]["tapped_lower_bound"] is False and "Every seed reached the tap plateau" in R.text(rep)
    # a seed stopped by Max Run Time (exit 5; the runner's own kill is timed_out with no exit code)
    # has no tapped state, so no lower-bound warning; its RunInfo.json is the poured save's, so the
    # final-state fields are blank and the taps done come from its tap curve (taps 0 to 7: 7)
    (tmp_path / "run" / "seed_2" / "run_result.json").write_text('{"exit_code": 5, "timed_out": false}')
    info_file(folder, 2, taps_done=0, tap_plateau_reached=False, settled=True)
    with open(os.path.join(folder, "seed_2", "Output1", "TapCurve.csv"), "w", encoding="utf-8") as fh:
        fh.write("tap,height,fraction\n" + "".join(f"{t},5.0,0.5\n" for t in range(8)))
    rep = R.build(folder)
    assert [r["tap_state"] for r in rep["seeds"]] == ["plateau", None]
    assert not any("tap limit" in w for w in rep["warnings"])
    assert any("seed 2: no final pack (exit 5" in w for w in rep["warnings"])
    r2 = rep["seeds"][1]
    assert r2["final_settled"] is None and r2["tap_plateau_reached"] is None and r2["taps_done"] == 7
    # the runner's kill
    (tmp_path / "run" / "seed_2" / "run_result.json").write_text('{"exit_code": null, "timed_out": true}')
    assert any("seed 2: no final pack (killed at the time limit" in w for w in R.build(folder)["warnings"])


def test_bad_tap_curve_rows_keep_the_good_ones(tmp_path):
    # seed 1: a nan fraction on line 4 (tap 2): rows taps 0 and 1 kept; seed 2: a truncated row
    # "1,5.1" on line 3: tap 0 kept. Mean: tap 0 (0.55 + 0.53) / 2 = 0.54 (2 seeds), tap 1 0.57 (1).
    folder, _ = planned_folder(tmp_path, "taps = 2\n")
    for s, body in ((1, "0,5.0,0.55\n1,5.0,0.57\n2,5.0,nan\n3,5.0,0.6\n"), (2, "0,5.0,0.53\n1,5.1\n")):
        info_file(folder, s, taps_done=2)
        with open(os.path.join(folder, f"seed_{s}", "Output1", "TapCurve.csv"), "w", encoding="utf-8") as fh:
            fh.write("tap,height,fraction\n" + body)
    rep = R.build(folder)
    curve = rep["summary"]["tap_curve"]
    assert [(t, n) for t, _, n in curve] == [(0, 2), (1, 1)]
    assert [f for _, f, _ in curve] == pytest.approx([0.54, 0.57], rel=1e-12)
    w = " ".join(rep["warnings"])
    assert "seed 1: TapCurve.csv line 4 is unreadable (a value is not a finite number)" in w
    assert "seed 2: TapCurve.csv line 3 is unreadable (a field is missing)" in w
    txt = R.text(rep)                                   # the text report is still written
    assert "Tap curve" in txt and "mean shifts to the others" in txt
    # a non-finite fraction handed to the mean is skipped
    assert R.mean_tap_curve([[{"tap": 0, "fraction": float("nan")}, {"tap": 1, "fraction": 0.5}]]) == [(1, 0.5, 1)]


def test_fit_rule_refusal_is_said_in_plain_words(tmp_path):
    folder, _ = planned_folder(tmp_path, "taps = 2\n")
    sd = os.path.join(folder, "seed_2")
    (tmp_path / "run" / "seed_2" / "run_result.json").write_text('{"exit_code": 2, "timed_out": false}')
    with open(os.path.join(sd, "run.log"), "w", encoding="utf-8") as fh:
        fh.write('PARTICULA ERROR code=2 msg="B1-G1 (Polyhedron): longest 9.1, width 8: the grain does not fit in '
                 'the container; make the container wider"\n')
    w = " ".join(R.build(folder)["warnings"])
    assert "seed 2: the program refused this seed because one of the grains it drew is longer than the container" in w


def test_poured_and_final_settled(tmp_path):
    folder, _ = planned_folder(tmp_path, "taps = 5\n")
    info_file(folder, 1, taps_done=5)                                   # a build without poured_settled
    info_file(folder, 2, taps_done=5, poured_settled=False, settled=False)
    rep = R.build(folder)
    s = rep["summary"]
    assert s["poured_settled"] == [None, False] and s["final_settled"] == [True, False]
    w = " ".join(rep["warnings"])
    assert "seed 2: the poured pack had not settled" in w and "seed 2: the pack had not settled" in w
    assert "States settled (per seed that saved): poured not reported, NO; final yes, NO" in R.text(rep)


def test_pour_only_run_takes_settled_for_the_poured_state(tmp_path):
    powder_file(str(tmp_path / "lib"), "p", [20.0], 8.0)
    card = tmp_path / "c.toml"
    card.write_text('library = "lib"\n[[powder]]\nname = "p"\nweight_percent = 100\n[run]\nmode = "pour"\nseeds = 1\n',
                    encoding="utf-8")
    plan = C.plan_card(C.read_card(str(card)))
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    write_pack(str(out / "seed_1" / "Output1" / "Results.dat"), 0.5, 0.5, 4.0, 5.5, 8000)
    (out / "seed_1" / "run_result.json").write_text('{"exit_code": 0}')
    info_file(str(out), 1, settled=False)
    rep = R.build(str(out))
    assert rep["seeds"][0]["poured_settled"] is False and rep["seeds"][0]["final_settled"] is False


def test_mean_tap_curve_and_its_plot(tmp_path):
    # seed 1: taps 0, 1, 2 at 0.55, 0.57, 0.58; seed 2 stopped after tap 1: 0.53, 0.55.
    # mean: tap 0 (0.55 + 0.53) / 2 = 0.54 (2 seeds), tap 1 0.56 (2), tap 2 0.58 (1)
    folder, _ = planned_folder(tmp_path, "taps = 2\n")
    for s, rows in ((1, [(0, 0.55), (1, 0.57), (2, 0.58)]), (2, [(0, 0.53), (1, 0.55)])):
        info_file(folder, s, taps_done=len(rows) - 1)
        with open(os.path.join(folder, f"seed_{s}", "Output1", "TapCurve.csv"), "w", encoding="utf-8") as fh:
            fh.write("tap,height,fraction\n" + "".join(f"{t},5.0,{f}\n" for t, f in rows))
    rep = R.build(folder)
    curve = rep["summary"]["tap_curve"]
    assert [t for t, _, _ in curve] == [0, 1, 2] and [n for _, _, n in curve] == [2, 2, 1]
    assert [f for _, f, _ in curve] == pytest.approx([0.54, 0.56, 0.58], rel=1e-12)
    txt = R.text(rep)
    assert "Tap curve (mean over the seeds of TapCurve.csv" in txt
    lines = R.tap_curve_text(curve)
    # bar from the lowest (one '#') to the highest (40)
    assert lines[1].endswith(" #") and lines[-1].endswith("#" * 40) and "54.00" in lines[1]
    # a long curve is thinned to at most 21 rows plus the header, and keeps the last tap
    long = [(t, 0.5 + t * 1e-3, 3) for t in range(101)]
    out = R.tap_curve_text(long)
    assert len(out) <= 22 and out[-1].split()[0] == "100"


def test_contact_settings_run_against_asked(tmp_path):
    # the one-powder card: d = 1 unit at 8000 kg/m3; cohesion 1e8 is far above the limit and capped
    folder, plan = planned_folder(tmp_path, "taps = 5\n[contact]\ncohesion = 1e8\nrolling_resistance = 0.1\n")
    for s in (1, 2):
        info_file(folder, s, taps_done=5, cohesion_step_ratio=0.46)
    rep = R.build(folder)
    assert rep["summary"]["cohesion_step_ratio"] == [0.46, 0.46]
    txt = R.text(rep)
    run = plan.contact["cohesion"]
    assert f"cohesion: asked 1e+08, run {run:.4g} simulation units (CAPPED" in txt
    assert "the program's per seed: 0.46, 0.46" in txt and "rolling resistance: 0.1" in txt
    assert f"Fixed Delta Time {plan.time_step:g} (lowered from 0.01" in txt
    assert "not comparable to better than about 1 point" in txt
    assert "Max Angular Velocity" in txt and "Bond number (grain on a flat wall) asked -> run" in txt


def test_cohesion_step_limit_is_shown_beside_the_ratio(tmp_path):
    """A build that writes cohesion_step_limit (the binding group's limit, 0.5 for spheres)
    has it beside each seed's ratio, "0.46 of 0.5", in report.txt, report.json and seeds.csv; a seed
    whose RunInfo.json has no such field (an older build) still loads and shows the ratio alone."""
    folder, plan = planned_folder(tmp_path, "taps = 5\n[contact]\ncohesion = 1e8\n")
    info_file(folder, 1, taps_done=5, cohesion_step_ratio=0.46, cohesion_step_limit=0.5)
    info_file(folder, 2, taps_done=5, cohesion_step_ratio=0.46)
    rep = R.build(folder)
    assert rep["summary"]["cohesion_step_limit"] == [0.5, None]
    txt = R.text(rep)
    assert "the program's per seed: 0.46 of 0.5, 0.46" in txt
    # the plan's ratio and limit are the binding group's, the one the program reports, and it is named
    ct = plan.contact
    assert f"planned {ct['step_ratio']:.3g} (limit 0.5, p, the group nearest its own limit)" in txt
    R.write(rep, folder)
    rows = list(csv.DictReader(open(os.path.join(folder, "seeds.csv"), encoding="utf-8")))
    assert [r["cohesion_step_limit"] for r in rows] == ["0.5", ""]


def test_polyhedron_and_clump_packs_are_measured_by_their_true_shapes(tmp_path):
    """The report's measure loads Shapes.json beside the pack (density.py's true shapes), and the
    solid density weights grains by their true volumes: polyhedra at 8000 and clumps at 4000 kg/m3,
    Volume column pi d^3 / 6, so the expected value is sum(rho V) / sum(V) of that column."""
    import shutil
    from test_w4_shapes_density import make_pack
    from particula import density as dn
    from particula.results import load_pack
    folder, _ = planned_folder(tmp_path, "taps = 5\n", seeds=1)
    o = os.path.join(folder, "seed_1", "Output1")
    for f in os.listdir(o):
        os.remove(os.path.join(o, f))
    make_pack(o)
    rows = open(os.path.join(o, "Results.dat"), encoding="utf-8").read().splitlines()
    out, rv = [rows[0]], []
    for r in rows[1:]:
        f = r.split()
        rho = 8000 if "-G1-" in f[0] else 4000
        f[12 - 1] = str(rho)
        rv.append((rho, float(f[12])))
        out.append(" ".join(f))
    open(os.path.join(o, "Results.dat"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    shutil.copyfile(os.path.join(o, "Results.dat"), os.path.join(o, "Results_poured.dat"))
    info_file(folder, 1, taps_done=5)
    with open(os.path.join(o, "RunInfo.json"), encoding="utf-8") as fh:
        info = json.load(fh)
    info["container"] = {"type": "Cylinder", "inner_diameter": 6.6, "height": 6.0, "floor_z": 0.0}
    with open(os.path.join(o, "RunInfo.json"), "w", encoding="utf-8") as fh:
        json.dump(info, fh)
    rep = R.build(folder)
    m = rep["seeds"][0]["poured"]
    assert m["true_shapes"] and m["shape_types"] == ["Clump", "Polyhedron"]
    assert m["whole_fraction"] == pytest.approx(dn.whole_pack(load_pack(o, quiet=True)).fraction, rel=1e-12)
    want = sum(r * v for r, v in rv) / sum(v for _, v in rv) / 1000
    assert m["solid_density_g_cm3"] == pytest.approx(want, rel=1e-6)
    assert "true shapes (Shapes.json)" in R.text(rep)
    # without Shapes.json the pack is not measured as spheres by mistake: it is left out
    os.remove(os.path.join(o, "Shapes.json"))
    with open(os.path.join(o, "RunInfo.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(info, parameters={"Bed 1 Grain 1 Type": "Polyhedron"}), fh)
    rep = R.build(folder)
    assert not rep["seeds"][0]["saved"] and any("unreadable" in w for w in rep["warnings"])


def test_program_outer_radius_is_quoted_per_seed(tmp_path):
    folder, _ = planned_folder(tmp_path, "taps = 2\n")
    for s, v in ((1, "1.71"), (2, "1.5")):
        info_file(folder, s, taps_done=2)
        with open(os.path.join(folder, f"seed_{s}", "run.log"), "w", encoding="utf-8") as fh:
            fh.write(f"SHAPES group=B1-G1 type=Polyhedron shapes=200 outer_radius_max={v} source=settings seconds=0.4\n")
    rep = R.build(folder)
    assert [r["outer_radius_max"] for r in rep["seeds"]] == [{"B1-G1": 1.71}, {"B1-G1": 1.5}]
    rep["settings"]["groups"][0]["shape"] = {"type": "Polyhedron", "parameters": "Corners = 4", "outer_radius_bound": 1.84}
    assert "largest outer radius the program drew, per seed: 1.71, 1.5 (the tool's estimate 1.84)" in R.text(rep)


# --- final review: unreadable files, weight per seed, the rim per state, values as written -------
def test_one_truncated_run_info_does_not_stop_the_report(folder):
    with open(os.path.join(folder, "seed_2", "Output1", "RunInfo.json"), "w") as fh:
        fh.write('{"container": {"type": "Cyl')
    rep = R.build(folder)
    assert [r["saved"] for r in rep["seeds"]] == [True, False, False]
    assert any("seed 2: RunInfo.json is unreadable" in w for w in rep["warnings"])
    assert rep["summary"]["tapped"]["fraction"]["n"] == 1


def test_an_incomplete_choices_json_is_exit_2_with_one_line(folder, capsys):
    from particula.__main__ import main
    p = os.path.join(folder, "choices.json")
    d = json.load(open(p))
    del d["groups"]
    json.dump(d, open(p, "w"))
    assert main(["report", folder]) == 2
    err = capsys.readouterr().err
    assert "incomplete, groups missing" in err and err.count("\n") == 1


def test_weight_per_powder_and_grains_above_the_rim_per_state(tmp_path):
    # grain 1 d = 1 at 8000, grain 2 (group 2) d = 0.5 at 4000: masses 8000 and 500, so 94.118 and
    # 5.882 wt %. Container 12 tall: grain 3 at z = 12.4 has its centre above the rim.
    d = tmp_path / "Output1"
    d.mkdir()
    (d / "Results.dat").write_text(HEAD + "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 8000 0.5236 3\n"
                                          "B1-G2-I1 1.2 0 0.25 0 0 0 0.5 0.5 0.5 1 4000 0.0654 1\n", encoding="utf-8")
    run_info(str(d / "RunInfo.json"), diameter=4.0)
    m = R.measure_pack(str(d / "Results.dat"), 0.25)
    assert m["weight_percent_by_group"] == pytest.approx({1: 8000 / 85, 2: 500 / 85}, rel=1e-12)
    assert m["above_rim"] == 0
    (d / "Results.dat").write_text(HEAD + "B1-G1-I1 0 0 0.5 0 0 0 1 1 1 1 8000 0.5236 3\n"
                                          "B1-G1-I2 0 0 12.4 0 0 0 1 1 1 1 8000 0.5236 3\n", encoding="utf-8")
    assert R.measure_pack(str(d / "Results.dat"), 0.25)["above_rim"] == 1


def test_a_poured_pack_above_the_rim_is_flagged_although_tapping_brings_it_down(folder):
    o = os.path.join(folder, "seed_1", "Output1", "Results_poured.dat")
    with open(o, "a", encoding="utf-8") as fh:
        fh.write("B1-G1-I99999 0 0 12.3 0 0 0 0.5 0.5 0.5 1 8000 0.0654 1\n")
    w = R.build(folder)["warnings"]
    assert any(x.startswith("seed 1, poured state: 1 grains have their centre above the rim") for x in w)
    assert not any(x.startswith("seed 1, tapped state") for x in w)


def test_the_report_gives_each_powders_weight_per_seed(folder):
    rep = R.build(folder)
    g = rep["settings"]["groups"][0]
    assert g["weight_percent_seeds"] == [100.0, 100.0] and g["weight_percent_run"]["mean"] == 100.0
    assert "100 wt % in the packs (mean over 2 seeds" in R.text(rep)


def test_a_core_thinner_than_two_grains_falls_back_to_the_whole_pack(folder):
    # d = 0.5, so D43 = 0.5 and 2 D43 = 1. Lattice centres 0.25 ... 3.25 (height 3.7): the top is
    # about 3.5, the core with margins of 1.5 runs from 1.5 to about 2.0, under 1 tall
    from particula import density as dn
    from particula.results import load_pack
    for s in (1, 2):
        o = os.path.join(folder, f"seed_{s}", "Output1")
        for f, a in (("Results.dat", 0.5), ("Results_poured.dat", 0.55)):
            write_pack(os.path.join(o, f), 0.5, a, 4.0, 3.7, 8000)
    core = dn.core_region(load_pack(os.path.join(folder, "seed_1", "Output1", "Results.dat"), quiet=True),
                          wall=1.5, floor=1.5, surface=1.5)
    assert core.z1 - core.z0 < 1 and core.warning.startswith("core height")
    rep = R.build(folder)
    assert rep["summary"]["measure"] == "whole" and "core height" in rep["summary"]["measure_reason"]


def test_parameter_overrides_are_reported_as_run(tmp_path):
    powder_file(str(tmp_path / "lib"), "p", [20.0], 8.0)
    card = tmp_path / "c.toml"
    card.write_text('library = "lib"\n[[powder]]\nname = "p"\nweight_percent = 100\n[run]\nmode = "pour+tap"\n'
                    'seeds = 1\ntaps = 20\n[parameters]\n"Grain Dynamic Friction" = 0.1\n"Grain Static Friction" = 0.1\n'
                    '"Container Dynamic Friction" = 0.1\n"Container Static Friction" = 0.1\n"Tap Rate" = 0.4\n',
                    encoding="utf-8")
    plan = C.plan_card(C.read_card(str(card)))
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    txt = R.text(R.build(str(out)))
    assert "at 0.4 a simulated second; friction 0.1;" in txt
    assert '[parameters] from the card, as written to the parameter file: Grain Dynamic Friction = 0.1' in txt


def test_an_unreadable_run_result_json_leaves_the_seed_out_with_a_warning(folder):
    with open(os.path.join(folder, "seed_2", "run_result.json"), "w") as fh:
        fh.write('{"exit_code": 0, "timed')
    rep = R.build(folder)
    row = rep["seeds"][1]
    assert row["exit_code"] is None and row["saved"] is False and row["error"] == "run_result.json is unreadable"
    assert any(w.startswith("seed 2: no final pack (exit None: run_result.json is unreadable)") for w in rep["warnings"])
    assert [r["saved"] for r in rep["seeds"]] == [True, False, False]


def test_grains_hidden_by_disappear_at_bottom_are_reported_not_lost(folder):
    p = os.path.join(folder, "seed_1", "Output1", "RunInfo.json")
    info = json.load(open(p, encoding="utf-8"))
    info["disappeared_grains"] = 25
    json.dump(info, open(p, "w", encoding="utf-8"))
    rep = R.build(folder)
    assert [r["disappeared_grains"] for r in rep["seeds"]] == [25, 0, None]    # absent = 0; no RunInfo: None
    assert "seed 1: 25 grains were hidden by Disappear At Bottom and are not in the saved pack" in rep["warnings"]
    assert not any("seed 2:" in w and "Disappear" in w for w in rep["warnings"])
    R.write(rep, folder)
    import csv as _csv
    rows = list(_csv.DictReader(open(os.path.join(folder, "seeds.csv"), encoding="utf-8")))
    assert [r["disappeared_grains"] for r in rows] == ["25", "0", ""]
    assert " hidden " in R.text(rep)
    from particula.results import run_info_notes
    assert any("25 grains were hidden by Disappear At Bottom" in n for n in run_info_notes(info))
