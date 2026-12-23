"""Tests for particula.report on small synthetic run folders (made-up Results.dat and RunInfo.json,
no program needed). Expected values are worked out by hand in the comments."""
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
    for z in zs:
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
    assert main(["report", folder]) == 0
    assert "Measure: core" in capsys.readouterr().out
    for f in ("report.txt", "report.json", "seeds.csv"):
        assert os.path.isfile(os.path.join(folder, f))
    rows = open(os.path.join(folder, "seeds.csv"), encoding="utf-8").read().splitlines()
    assert len(rows) == 4 and ",core," in rows[1]
