"""Tests for particula.library, particula.card and particula.report. All powders are made up.
Expected values are worked out by hand in the comments."""
import json
import math
import re
import os

import pytest

from particula import card as C
from particula.library import Library, LibraryError
from particula.params import Params

TOL = 1e-12


def powder_file(folder, name, diameters, density, material="made-up metal"):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, name + ".toml"), "w", encoding="utf-8") as fh:
        fh.write(f'# made-up powder\nname = "{name}"\nmaterial = "{material}"\ndensity_g_cm3 = {density}\n'
                 'density_source = "made up"\nsize_source = "made up"\ndate = "2026-01-01"\n\n'
                 f"[size]\ndiameters_um = {list(diameters)}\n")


def card_file(tmp_path, body, name="c.toml"):
    p = tmp_path / name
    p.write_text(body, encoding="utf-8")
    return str(p)


@pytest.fixture
def lib(tmp_path):
    d = str(tmp_path / "lib")
    powder_file(d, "coarse", [40.0], 8.0)
    powder_file(d, "fine", [20.0], 4.0)
    powder_file(d, "dust", [4.0], 8.0)
    return d


TWO = """
library = "lib"
[[powder]]
name = "coarse"
weight_percent = 50
[[powder]]
name = "fine"
weight_percent = 50
[run]
mode = "pour+tap"
"""


# --- library ------------------------------------------------------------------------------------
def test_library_lookup_list_and_check(lib):
    L = Library(lib)
    assert L.names() == ["coarse", "dust", "fine"]
    assert L.get("COARSE").density_g_cm3 == 8.0              # lookup ignores letter case
    assert L.check() == []
    with pytest.raises(LibraryError, match="did you mean 'coarse'"):
        L.get("corse")


def test_library_add_from_a_file_copies_and_records_sha(tmp_path):
    src = tmp_path / "d.csv"
    src.write_text("diameter (um)\n10\n20\n", encoding="utf-8")
    L = Library(str(tmp_path / "L"))
    p = L.add("p1", str(src), material="made up", density_g_cm3=4.5, density_source="made up",
              date="2026-01-02")
    assert p.size.diameters_um.tolist() == [10, 20]
    assert os.path.isfile(tmp_path / "L" / "p1.csv")
    with pytest.raises(LibraryError, match="already"):
        L.add("p1", str(src), material="x", density_g_cm3=4.5, density_source="x", date="2026-01-02")
    (tmp_path / "L" / "p1.csv").write_text("diameter (um)\n10\n30\n", encoding="utf-8")
    assert any("changed" in x for x in L.check())


def test_library_entry_errors(tmp_path):
    d = str(tmp_path / "bad")
    powder_file(d, "p", [10.0], 4500)              # kg/m3 by mistake
    with pytest.raises(LibraryError, match="g/cm3"):
        Library(d).get("p")
    os.makedirs(tmp_path / "bad2")
    (tmp_path / "bad2" / "q.toml").write_text('name = "q"\nmaterial = "x"\ndensity_g_cm3 = 4\n'
                                             'density_source = "x"\nsize_source = "x"\ndate = "2026-01-01"\n'
                                             'densty = 3\n[size]\ndiameters_um = [1.0]\n', encoding="utf-8")
    with pytest.raises(LibraryError, match="did you mean 'density_g_cm3'"):
        Library(str(tmp_path / "bad2")).get("q")


# --- blend arithmetic ---------------------------------------------------------------------------
def test_two_powder_blend_with_different_densities(tmp_path, lib):
    # coarse 40 um at 8 g/cm3 and fine 20 um at 4 g/cm3, 50 : 50 by weight.
    # volumes 0.5/8 : 0.5/4 = 1 : 2; grain volumes 40^3 : 20^3 = 8 : 1, so counts 1/8 : 2 = 1 : 16.
    # number shares 1/17 and 16/17; volume shares 1/3, 2/3; solid density 1/3 x 8 + 2/3 x 4 = 16/3.
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    g = {x["label"]: x for x in plan.groups}
    assert g["coarse"]["number_share"] == pytest.approx(1 / 17, rel=TOL)
    assert g["fine"]["number_share"] == pytest.approx(16 / 17, rel=TOL)
    assert g["coarse"]["volume_share"] == pytest.approx(1 / 3, rel=TOL)
    assert plan.solid_density_g_cm3 == pytest.approx(16 / 3, rel=TOL)
    # parameter file: one group per powder with its own density (kg/m3) and number share
    p = plan.params
    assert p.get("Bed 1 Number of Grains") == "2"
    assert float(p.get("Bed 1 Grain 1 Density")) == pytest.approx(8000.0, rel=TOL)
    assert float(p.get("Bed 1 Grain 2 Density")) == pytest.approx(4000.0, rel=TOL)
    assert float(p.get("Bed 1 Grain 1 Proportion")) == pytest.approx(1 / 17, rel=TOL)
    assert p.get("Bed 1 Grain 2 PDF") == "fine"
    assert p.duplicates() == {}


def test_automatic_choices_on_the_two_powder_blend(tmp_path, lib):
    # Volume D90: volume shares 2/3 at 20 um, 1/3 at 40 um -> D90 = 40 um -> unit 40 um,
    # grains at 0.5 and 1 unit. Mean grain volume (pi/6)(16/17 x 0.125 + 1/17 x 1) = pi/34.
    # N = 0.6 (pi/4) 8^2 6 / (pi/34) = 0.6 x 16 x 6 x 34 = 1958.4 -> 1959.
    # Expected poured height N (pi/34) / (0.55 (pi/4) 64) = 1959 / (34 x 0.55 x 16) = 6.5475;
    # container height ceil_0.5(1.5 x 6.5475 + 2) = ceil_0.5(11.82) = 12.
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    assert plan.coarse_um == 40.0 and plan.unit_um == 40.0
    assert plan.width_units == 8.0
    assert plan.grains == 1959
    assert plan.expected_pack_height == pytest.approx(1959 / (34 * 0.55 * 16), rel=1e-12)
    assert plan.container_height == 12.0
    assert plan.seeds == [1, 2, 3] and plan.taps == 50 and plan.tap_height == 1.0 and plan.friction == 0.5
    assert plan.params.get("Container Scale") == "[8.0 12.0 8.0]"
    assert plan.params.get("Tap Count") == "50" and plan.params.get("Save Poured State") == "True"
    assert plan.params.get("Modify Scale Automatically") == "False"
    assert plan.warnings == []
    topics = [t for t, _ in plan.choices]
    for t in ("Unit size", "Container width", "Grains", "Container height", "Seeds", "Taps", "Friction"):
        assert t in topics


FINES = """
library = "lib"
[[powder]]
name = "coarse"
weight_percent = 97
[[powder]]
name = "dust"
weight_percent = 3
[run]
mode = "pour"
"""


def test_fines_narrow_the_container(tmp_path, lib):
    # coarse 40 um and dust 4 um, same density, 97 : 3. Units: 1 and 0.1. Counts 0.97/1 : 0.03/0.001
    # = 0.97 : 30, so vbar = (pi/6)(0.97 + 30 x 0.001)/30.97 = (pi/6)/30.97.
    # N(8 wide, 6 tall) = 0.6 (pi/4) 384 x 6 x 30.97 / pi = 57.6 x 6 x 30.97 = 10703.2 > 8000.
    # Width for 8000: sqrt(8000 x (pi/6)/30.97 / (0.6 (pi/4) 6)) = sqrt(8000 / (0.9 x 6 x 30.97))
    # = 6.916 -> 6.9 coarse diameters; N there 10703.2 x 6.9^2 / 64 = 7962.2 -> 7963.
    plan = C.plan_card(C.read_card(card_file(tmp_path, FINES.replace('mode = "pour"', 'mode = "pour"\nmax_grains = 8000'))))
    assert plan.width_units == pytest.approx(6.9, rel=TOL)
    assert plan.grains == 7963
    assert plan.fines_cut is None
    assert any("narrowed to 6.9" in w for w in plan.warnings)
    assert plan.taps == 0 and plan.params.get("Tap Count") == "0"


def test_fines_are_cut_when_narrowing_is_not_enough(tmp_path, lib):
    # Same blend, max_grains 1000: at 5 wide N = 10703.2 x 25/64 = 4180.9 > 1000, so the dust row
    # (3 % of the volume, under the 5 % limit) is cut. Coarse alone: vbar = pi/6, and the width
    # goes back to 8: N = 0.6 (pi/4) 64 x 6 / (pi/6) = 0.6 x 576 = 345.6 -> 346.
    body = FINES.replace('mode = "pour"', 'mode = "pour"\nmax_grains = 1000')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.fines_cut["below_um"] == pytest.approx(40.0, rel=TOL)
    assert plan.fines_cut["volume_percent"] == pytest.approx(3.0, rel=1e-12)
    assert plan.fines_cut["grain_percent"] == pytest.approx(3000 / 30.97, rel=1e-12)
    assert plan.width_units == 8.0 and plan.grains == 346
    assert [g["label"] for g in plan.groups] == ["coarse"]
    assert any("fines truncated" in w for w in plan.warnings)
    assert any("every row was cut" in w for w in plan.warnings)


def test_fines_cut_stops_at_the_volume_limit(tmp_path, lib):
    # 92 : 8: the dust is 8 % of the volume, over the 5 % limit, so it is not cut; vbar =
    # (pi/6)/80.92 and the width for 1000 grains, sqrt(1000 / (0.9 x 6 x 80.92)) = 1.5 coarse
    # diameters, is under the floor of 3: refused.
    body = FINES.replace("97", "92").replace("= 3\n", "= 8\n").replace('mode = "pour"', 'mode = "pour"\nmax_grains = 1000')
    with pytest.raises(C.CardError, match="5 % of the volume cut"):
        C.plan_card(C.read_card(card_file(tmp_path, body)))
    # allowing 10 % cuts it
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace("max_grains = 1000", "max_grains = 1000\nmax_fines_cut_percent = 10"))))
    assert plan.fines_cut["volume_percent"] == pytest.approx(8.0, rel=1e-12)


def test_blend_too_fine_for_any_container_is_refused(tmp_path, lib):
    # 50 : 50 coarse and dust: the dust is 50 % of the volume, too much to cut, and even 3 coarse
    # diameters wide needs far more than 8000 grains.
    body = FINES.replace("97", "50").replace("= 3\n", "= 50\n")
    with pytest.raises(C.CardError, match="raise \\[run\\] max_grains"):
        C.plan_card(C.read_card(card_file(tmp_path, body)))


def test_few_coarse_grains_take_five_seeds(tmp_path, lib):
    # 300 grains of the 50 : 50 blend: all grains are at least the volume D50 (20 um) -> 3 seeds
    body = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\ngrains = 300')
    assert C.plan_card(C.read_card(card_file(tmp_path, body))).seeds == [1, 2, 3]
    # 70 : 30: volumes 70/8 = 8.75 and 30/4 = 7.5, so the volume D50 is 40 um; counts 8.75/1 : 7.5/0.125
    # = 8.75 : 60, coarse share 8.75/68.75. vbar = (pi/6)(8.75 + 60/8)/68.75; at 3 x 3 coarse
    # diameters N = 0.6 (pi/4) 9 x 3 / vbar = 102.8 -> the minimum, 200 grains; coarse grains
    # 200 x 8.75/68.75 = 25.5 < 50 -> 5 seeds
    body = TWO.replace("weight_percent = 50\n[[powder]]", "weight_percent = 70\n[[powder]]") \
              .replace('name = "fine"\nweight_percent = 50', 'name = "fine"\nweight_percent = 30') \
              .replace('mode = "pour+tap"', 'mode = "pour+tap"\nwidth_coarse = 3\nheight_coarse = 3')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.grains == 200
    assert plan.seeds == [1, 2, 3, 4, 5] and any("coarse share" in w for w in plan.warnings)
    assert any("narrow container" in w for w in plan.warnings)


def test_overrides_and_contact_keys(tmp_path, lib):
    body = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\nunit_um = 20\nseeds = 2\ntaps = 10\nfriction = 0.3\n'
                       '[contact]\nsurface_energy_J_m2 = 0.01\nrolling_resistance = 0.1\n'
                       '[parameters]\n"Settle Max Time" = 40\n"Grain Bounciness" = 0.2\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    p = plan.params
    # unit 20 um: coarse diameter 2 units, tap height 2 units, width 16 units
    assert plan.unit_um == 20 and plan.tap_height == 2.0 and plan.width_units == 16.0
    assert p.get("Tap Count") == "10" and p.get("Bed 1 Grain 2 Static Friction") == "0.3"
    assert p.get("Settle Max Time") == "40" and p.get("Bed 1 Grain 2 Bounciness") == "0.2"
    # JKR: 3 pi 0.01 N/m, / (20e-6)^2 = 2.356e8 asked. With a Bounciness of 0.2 the limit is 0.005, the
    # target 0.9 x 0.005 = 0.0045; the smallest grain is 'fine', 1 unit at 4000 kg/m3, m = 4000 pi/6.
    # Even at the floor dt = 0.0025 the most that passes is 0.0045 m 0.02 / (0.25 x 0.0025^2)
    # = 120637.2, to 3 figures down 1.21e5 -> 1.20e5 (floor): the cohesion is capped
    assert plan.contact["cohesion_asked"] == pytest.approx(3 * math.pi * 0.01 / 4e-10, rel=1e-12)
    m = 4000 * math.pi / 6
    assert 0.0045 * m * 0.02 / (0.25 * 0.0025 ** 2) == pytest.approx(120637.2, rel=1e-6)
    assert float(p.get("Cohesion")) == 120000.0 and plan.contact["capped"]
    assert plan.contact["step_ratio_limit"] == 0.005
    assert p.get("Fixed Delta Time") == "0.0025"
    assert p.get("Rolling Resistance") == "0.1"
    assert any("too few seeds" in w for w in plan.warnings)
    assert any("spec 9.1" in w for w in plan.warnings)


# --- card errors --------------------------------------------------------------------------------
@pytest.mark.parametrize("change, msg", [
    (("weight_percent = 50\n[[powder]]", "weigth_percent = 50\n[[powder]]"), "did you mean 'weight_percent'"),
    (("[run]", "[runs]"), "did you mean 'run'"),
    (('mode = "pour+tap"', 'mode = "pour+tap"\nseed = 3'), "did you mean 'seeds'"),
    (('mode = "pour+tap"', 'mode = "pour and tap"'), "did you mean 'pour\\+tap'"),
    (('name = "fine"\nweight_percent = 50', 'name = "fine"\nweight_percent = 40'), "sums to 90, not 100"),
    (('name = "fine"', 'name = "fines"'), "not in the library.*did you mean 'fine'"),
    (('mode = "pour+tap"', 'mode = "pour+tap"\n[parameters]\n"Grain Count Goal" = 5'), "set by the tool.*grains"),
    (('mode = "pour+tap"', 'mode = "pour+tap"\n[parameters]\n"Settle Max Tme" = 5'), "did you mean 'Settle Max Time'"),
    (('mode = "pour+tap"', 'mode = "pour+tap"\nseeds = 2.5'), "whole number"),
    (('mode = "pour+tap"', ''), "mode is missing"),
])
def test_card_errors_name_the_key(tmp_path, lib, change, msg):
    body = TWO.replace(*change)
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, body))


def test_file_powder_needs_a_density_and_reads_the_file(tmp_path, lib):
    (tmp_path / "f.csv").write_text("Size (um),Volume %\n20,100\n30,0\n", encoding="utf-8")
    body = TWO.replace('name = "fine"', 'file = "f.csv"')
    with pytest.raises(C.CardError, match="needs density_g_cm3"):
        C.read_card(card_file(tmp_path, body))
    card = C.read_card(card_file(tmp_path, body.replace('file = "f.csv"', 'file = "f.csv"\ndensity_g_cm3 = 4')))
    plan = C.plan_card(card)
    # a 20 um channel at 4 g/cm3 behaves as the 'fine' powder: number shares 1/17 and 16/17
    assert {g["label"]: round(g["number_share"], 12) for g in plan.groups} == {"coarse": round(1 / 17, 12),
                                                                              "f": round(16 / 17, 12)}


def test_write_plan_refuses_a_used_folder(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    for f in ("card.toml", "choices.txt", "choices.json", "blend.csv", "Parameters.txt",
              os.path.join("PDFs", "coarse.txt"), os.path.join("PDFs", "fine.txt")):
        assert os.path.isfile(out / f), f
    info = json.load(open(out / "choices.json", encoding="utf-8"))
    assert info["grains"] == 1959 and info["container"]["inner_diameter"] == 8.0
    assert "Container width" in (out / "choices.txt").read_text(encoding="utf-8")
    assert Params.load(str(out / "Parameters.txt")).get("Grain Count Goal") == "1959"
    with pytest.raises(C.CardError, match="not an empty folder"):
        C.write_plan(plan, str(out))


# --- end to end through the built program ------------------------------------------------------
def test_card_runs_through_the_program_and_reports(exe, legacy, tmp_path, lib):
    from particula import report
    if legacy:
        pytest.skip("the 1.3 build has no -params, taps or RunInfo.json")
    body = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\ngrains = 150\nseeds = 2\ntaps = 5\n'
                       'width_coarse = 5\nparallel = 2\ntimeout_minutes = 8')
    out = tmp_path / "run"
    rep = C.run_card(card_file(tmp_path, body), exe, str(out), log=lambda *a: None)
    assert [r["seed"] for r in rep["seeds"]] == [1, 2]
    for r in rep["seeds"]:
        assert r["exit_code"] == 0 and r["saved"], r
        assert r["requested_grains"] == 150 and r["saved_grains"] + r["lost_grains"] == 150
        assert isinstance(r["settled"], bool) and isinstance(r["overfilled"], bool)
        for st in ("poured", "tapped"):
            m = r[st]
            assert 0.3 < m["whole_fraction"] < 0.75
            # solid density: number shares 1/17 coarse at 8, 16/17 fine at 4; by grain volume ~16/3
            assert 4.0 < m["solid_density_g_cm3"] < 8.0
            assert m["density_g_cm3"] == pytest.approx(m["fraction"] * m["solid_density_g_cm3"], rel=1e-12)
        assert r["hausner"] == pytest.approx(r["tapped"]["density_g_cm3"] / r["poured"]["density_g_cm3"], rel=1e-12)
    s = rep["summary"]
    assert s["tapped"]["fraction"]["n"] == 2 and s["hausner"]["n"] == 2
    assert rep["validation_note"] == report.VALIDATION_NOTE
    assert any("too few seeds" in w for w in rep["warnings"])
    for f in ("report.txt", "report.json", "seeds.csv"):
        assert os.path.isfile(out / f)
    rows = (out / "seeds.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 3 and rows[0].startswith("seed,exit_code")
    txt = (out / "report.txt").read_text(encoding="utf-8")
    assert "Hausner" in txt and "not validated" in txt
    # the report can be rebuilt from the folder alone
    assert report.build(str(out))["summary"]["tapped"]["fraction"]["mean"] == pytest.approx(
        s["tapped"]["fraction"]["mean"], rel=1e-12)


def test_command_line(tmp_path, lib, capsys):
    from particula.__main__ import main
    (tmp_path / "d.txt").write_text("10\n20\n", encoding="utf-8")
    assert main(["import", str(tmp_path / "d.txt")]) == 0
    assert "2 measured diameters" in capsys.readouterr().out
    assert main(["library", "list", "--library", lib]) == 0
    assert "coarse" in capsys.readouterr().out
    assert main(["library", "check", "--library", lib]) == 0
    capsys.readouterr()
    assert main(["card", "check", card_file(tmp_path, TWO)]) == 0
    out = capsys.readouterr().out
    assert "Container width" in out and "Grain Count Goal = 1959" in out
    assert main(["card", "check", card_file(tmp_path, TWO.replace("weight_percent = 50\n[[powder]]", "wt = 50\n[[powder]]"), "bad.toml")]) == 2
    assert "unknown key 'wt'" in capsys.readouterr().err
    assert main(["card", "run", card_file(tmp_path, TWO), "--exe", str(tmp_path / "none.exe")]) == 2


# --- review fixes ------------------------------------------------------------------------------
def test_fines_cut_changes_the_weight_split_and_says_so(tmp_path, lib):
    # coarse 40 um (90 wt %) and a powder of 4 and 8 um grains in equal numbers (10 wt %), one
    # density. In that powder the 4 um grains are 64 / (64 + 512) = 1/9 of the volume, so 1.111 %
    # of the blend. max_grains 2000: at 5 coarse diameters the blend needs 3121 grains, cutting the
    # 4 um row brings it to 1640, and the width widens to 5.5. The run then holds the fine powder
    # at (10 x 8/9) / (90 + 10 x 8/9) = 8.98876 wt %, more than 0.5 from the card's 10.
    powder_file(lib, "mixed", [4.0, 8.0], 8.0)
    body = TWO.replace('name = "fine"\nweight_percent = 50', 'name = "mixed"\nweight_percent = 10') \
              .replace("weight_percent = 50\n[[powder]]", "weight_percent = 90\n[[powder]]") \
              .replace('mode = "pour+tap"', 'mode = "pour+tap"\nmax_grains = 2000')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.fines_cut["volume_percent"] == pytest.approx(100 / 90, rel=1e-9)
    assert plan.width_units == pytest.approx(5.5, rel=TOL)
    g = {x["label"]: x for x in plan.groups}
    assert g["mixed"]["weight_percent_actual"] == pytest.approx(100 * (80 / 9) / (90 + 80 / 9), rel=1e-9)
    assert g["mixed"]["weight_percent_card"] == pytest.approx(10, rel=TOL)
    assert any("weight split in the run differs" in w for w in plan.warnings)
    assert "in the run" in plan.choices_text()


def test_blend_csv_holds_plain_numbers(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    C.write_plan(plan, str(tmp_path / "run"))
    rows = (tmp_path / "run" / "blend.csv").read_text(encoding="utf-8").splitlines()
    assert rows[0] == "diameter_um,diameter_units,number_share,volume_share,powder"
    for r in rows[1:]:
        f = r.split(",")
        [float(x) for x in f[:4]]
    assert {r.split(",")[0] for r in rows[1:]} == {"20.0", "40.0"}


@pytest.mark.parametrize("key, value, msg", [('"Grain Type"', '"Cube"', "shape = .*on each \\[\\[powder\\]\\]"),
                                             ('"Grain Parameters"', '"Corners = 5"', "shape_settings"),
                                             ('"Grain Scale"', "[1 1 1]", "Grain Scale.*Elongation")])
def test_grain_type_and_shape_keys_go_on_the_powder(tmp_path, lib, key, value, msg):
    body = TWO.replace('mode = "pour+tap"', f'mode = "pour+tap"\n[parameters]\n{key} = {value}'.replace("[1 1 1]", "[1, 1, 1]"))
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, body))


def test_hamaker_cohesion_in_the_card(tmp_path, lib):
    # A / (6 z0^2) = 4e-19 / (6 x 0.16e-18) = 0.41667 N/m; unit 40 um: / (40e-6)^2 = 2.6042e8 asked
    # (far above the step limit, so the run gets less: see the ladder tests)
    body = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\n[contact]\nhamaker_J = 4e-19\nseparation_nm = 0.4')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.contact["cohesion_asked"] == pytest.approx(4e-19 / (6 * 0.16e-18) / 1.6e-9, rel=1e-12)
    assert float(plan.params.get("Cohesion")) < plan.contact["cohesion_asked"] and plan.contact["capped"]


def test_time_limit_and_clean_stop_margin(tmp_path, lib):
    # 10 minutes: limit 600 s, Max Run Time 600 - min(max(120, 30), 150) = 480 s
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\ntimeout_minutes = 10'))))
    assert plan.timeout_s == 600.0 and float(plan.params.get("Max Run Time")) == pytest.approx(480.0)
    # 2 minutes: 120 - min(max(120, 6), 30) = 90 s
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\ntimeout_minutes = 2'), "b.toml")))
    assert float(plan.params.get("Max Run Time")) == pytest.approx(90.0)
    with pytest.raises(C.CardError, match="at least 2"):
        C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\ntimeout_minutes = 1'), "c.toml"))


def test_run_time_estimate_is_in_the_choices(tmp_path, lib):
    """1959 grains, 50 taps, spheres, no contact physics, dt 0.01, rain min(100, 1 / (0.01 x 5)) = 20
    per s, taps at 0.8 per s: 1959 / 20 + 18 + 50 / 0.8 = 178.45 simulated s = 17 845 steps; a step
    costs 7.9 ms x 1.959^0.75 = 7.9 x 1.65587 = 13.0814 ms: 17 845 x 0.0130814 + 3 = 236.44 s."""
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    est = C.STARTUP_S + 17845 * C.STEP_S_1000 * 1.959 ** C.STEP_EXP
    assert est == pytest.approx(236.44, rel=1e-4)
    text = dict(plan.choices)["Run time (rough)"]
    assert plan.estimate["seconds"] == pytest.approx(est, rel=1e-9)
    assert f"about {est / 60:.2g} minutes per run" in text and "rough" in plan.choices_text()
    assert "1.78e+04 physics steps x 13 ms a step for 1959 grains" in text
    # every seed at once by default (3 seeds here)
    # and the limit max(600 + 1959, 4 x 236.44) = 2559 s = 42.65 min is written out
    assert plan.parallel == 3 and "every seed at once" in dict(plan.choices)["Runs"]
    assert "time limit 42.6" in dict(plan.choices)["Runs"] or "time limit 42.7" in dict(plan.choices)["Runs"]


@pytest.mark.parametrize("total, ok", [(95, False), (99.6, True), (100.4, True), (100.6, False)])
def test_weight_sum_tolerance(tmp_path, lib, total, ok):
    body = TWO.replace('name = "fine"\nweight_percent = 50', f'name = "fine"\nweight_percent = {total - 50}')
    if ok:
        C.read_card(card_file(tmp_path, body))
    else:
        with pytest.raises(C.CardError, match="not 100"):
            C.read_card(card_file(tmp_path, body))


@pytest.mark.parametrize("change, msg", [
    (('name = "fine"', 'name = 5'), "name must be text"),
    (('name = "fine"', 'name = "fine"\nlabel = 5'), "label must be text"),
    (('name = "fine"', 'file = 5\ndensity_g_cm3 = 4'), "file must be text"),
    (('name = "fine"', 'file = "f.csv"\ndensity_g_cm3 = 4\ncolumns = "x"'), "columns must be a table"),
    (('mode = "pour+tap"', 'mode = "pour+tap"\nmax_grains = 10'), "at least 50"),
])
def test_wrong_types_are_card_errors(tmp_path, lib, change, msg):
    (tmp_path / "f.csv").write_text("Size (um),Volume %\n20,100\n30,0\n", encoding="utf-8")
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, TWO.replace(*change)))


def test_library_paths(tmp_path, lib, monkeypatch):
    # the card's own key is relative to the card; --library and the environment to the current folder
    sub = tmp_path / "cards"
    sub.mkdir()
    card = card_file(sub, TWO.replace('library = "lib"', 'library = "../lib"'))
    # a library outside the card's folder is refused unless --allow-outside is given
    with pytest.raises(C.CardError, match="outside the card's folder.*--allow-outside"):
        C.read_card(card)
    assert os.path.samefile(C.read_card(card, allow_outside=True).library, lib)
    nolib = card_file(sub, TWO.replace('library = "lib"\n', ""), "n.toml")
    monkeypatch.chdir(tmp_path)
    assert os.path.samefile(C.read_card(nolib, "lib").library, lib)
    monkeypatch.setenv("PARTICULA_LIBRARY", "lib")
    assert os.path.samefile(C.read_card(nolib).library, lib)


def test_small_grain_limits_are_followed_and_reported(tmp_path, lib):
    # one size, 1 unit: N = 0.6 (pi/4) 64 x 6 / (pi/6) = 345.6 at 8 x 6 coarse diameters; with
    # max_grains 100 the width that holds 6 coarse diameters is sqrt(100 / (0.9 x 6)) = 4.3, N = 100
    mono = 'library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 100\n[run]\nmode = "pour"\nmax_grains = 100\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, mono)))
    assert plan.grains == 100 and plan.width_units == pytest.approx(4.3, rel=TOL)
    assert any("max_grains = 100 is under the usual minimum" in w for w in plan.warnings)
    assert any("346 grains would be needed" in w and "[run] max_grains = 100" in w for w in plan.warnings)
    # grains = 5000 of the same powder: the pack is 6 x 5000 / 345.6 = 86.8 coarse diameters tall
    plan = C.plan_card(C.read_card(card_file(tmp_path, mono.replace("max_grains = 100", "grains = 5000"), "m.toml")))
    assert any("86.8 coarse diameters tall" in w and "[run] grains" in w for w in plan.warnings)


def test_a_seed_that_cannot_start_does_not_lose_the_report(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\nseeds = 2'))))
    rep = C.run_plan(plan, str(tmp_path / "run"), str(tmp_path / "no-such-program.exe"), log=lambda *a: None)
    assert [r["saved"] for r in rep["seeds"]] == [False, False]
    assert any("FileNotFoundError" in w or "OSError" in w for w in rep["warnings"])
    assert os.path.isfile(tmp_path / "run" / "report.txt")


def test_library_add_refuses_bad_dates_and_multiline_text(tmp_path):
    src = tmp_path / "d.csv"
    src.write_text("diameter (um)\n10\n20\n", encoding="utf-8")
    L = Library(str(tmp_path / "L"))
    with pytest.raises(LibraryError, match="real date"):
        L.add("p1", str(src), material="x", density_g_cm3=4.5, density_source="x", date="2026-99-99")
    with pytest.raises(LibraryError, match="one line"):
        L.add("p1", str(src), material="x", density_g_cm3=4.5, density_source="x", date="2026-01-02",
              notes="first\rsecond")
    assert not os.path.exists(tmp_path / "L" / "p1.csv")


# --- grain shapes per powder (spec 9.3, 9.4) ---------------------------------------------------
def shaped(body, powder, keys):
    """TWO with `keys` (TOML lines) added to the [[powder]] named `powder`."""
    return body.replace(f'name = "{powder}"\n', f'name = "{powder}"\n{keys}\n', 1)


def test_polyhedron_powder_sets_type_and_every_setting(tmp_path, lib):
    # lower-case and snake-case setting names are the spec's names; the defaults are written out
    body = shaped(TWO, "fine", 'shape = "Polyhedron"\nshape_settings = { corners = 12, ELONGATION = 1.4 }')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    p = plan.params
    assert p.get("Bed 1 Grain 2 Type") == "Polyhedron"
    assert p.get("Bed 1 Grain 2 Parameters") == "Corners = 12, Elongation = 1.4, Flatness = 1, Variation = 0, Shapes = 50"
    assert p.get("Bed 1 Grain 1 Type") == "Sphere"
    # equal-volume rule: the grain count and number shares are those of the all-sphere card (1959, 16/17)
    assert plan.grains == 1959
    assert {g["label"]: g["number_share"] for g in plan.groups}["fine"] == pytest.approx(16 / 17, rel=TOL)
    assert "same as for spheres" in dict(plan.choices)["Grain shapes"]
    assert "Polyhedron (Corners = 12" in plan.choices_text()


def test_clump_settings_with_snake_case(tmp_path, lib):
    body = shaped(TWO, "coarse", 'shape = "clump"\nshape_settings = { spheres = 3, size_ratio = 0.4, spread = 1.2 }')
    p = C.plan_card(C.read_card(card_file(tmp_path, body))).params
    assert p.get("Bed 1 Grain 1 Type") == "Clump"
    assert p.get("Bed 1 Grain 1 Parameters") == "Spheres = 3, SizeRatio = 0.4, Spread = 1.2, Variation = 0, Shapes = 20"


@pytest.mark.parametrize("keys, msg", [
    ('shape = "polyhedron"\nshape_settings = { corner = 12 }', "did you mean 'Corners'"),
    ('shape = "polyhedron"\nshape_settings = { Corners = 3 }', "Corners = 3 is outside 4 to 129"),
    ('shape = "polyhedron"\nshape_settings = { Shapes = 201 }', "Shapes = 201 is outside 1 to 200"),
    ('shape = "polyhedron"\nshape_settings = { Corners = 12.5 }', "whole number"),
    ('shape = "clump"\nshape_settings = { SizeRatio = 0.4, Spread = 1.4 }', "below 1 \\+ SizeRatio = 1.4"),
    ('shape = "clump"\nshape_settings = { Spheres = 65 }', "outside 1 to 64"),
    ('shape = "clump"\nshape_settings = { Corners = 6 }', "unknown Clump setting 'Corners'"),
    ('shape = "cube"', "did you mean 'clump'|not one of"),
    ('shape_settings = { Corners = 6 }', "needs shape"),
    ('shape = "sphere"\nshape_settings = { Corners = 6 }', "takes no shape_settings"),
    ('shape = "polyhedron"\nshape_settings = { File = "a.csv" }', "shape_file"),
    ('shape = "polyhedron"\nshape_file = "none.csv"', "not found"),
    ('shape_file = "p.csv"', "needs shape"),
    ('shape = "polyhedron"\nshape_from = { circularity = 0.8 }', "needs aspect"),
    ('shape = "polyhedron"\nshape_from = { aspect = 1.4, roundness = 0.8 }', "unknown key 'roundness'"),
    ('shape_form = "polyhedron"', "did you mean 'shape_from'"),
])
def test_shape_errors_name_the_key(tmp_path, lib, keys, msg):
    (tmp_path / "p.csv").write_text("0,0,0\n1,0,0\n0,1,0\n0,0,1\n", encoding="utf-8")
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, shaped(TWO, "fine", keys)))


def test_shape_file_is_checked_copied_and_named_in_the_parameters(tmp_path, lib):
    # two spheres of radius 1, centres 1 apart: union 2 (4/3) pi - lens, lens = pi (2 - 1)^2 (1 + 4) / 12,
    # so V = 8 pi / 3 - 5 pi / 12 = 9 pi / 4; centroid midway; outer radius at unit volume
    # (0.5 + 1) x (pi/6 / (9 pi / 4))^(1/3) = 1.5 x (2/27)^(1/3) = 0.62996
    (tmp_path / "pair.csv").write_text("x,y,z,r\n0,0,0,1\n1,0,0,1\n", encoding="utf-8")
    body = shaped(TWO, "fine", 'shape = "clump"\nshape_file = "pair.csv"')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.params.get("Bed 1 Grain 2 Type") == "Clump"
    assert plan.params.get("Bed 1 Grain 2 Parameters") == "File = shapes/fine-1.csv"
    g = {x["label"]: x for x in plan.groups}["fine"]
    assert g["shape"]["outer_radius_bound"] == pytest.approx(1.5 * (2 / 27) ** (1 / 3), rel=3e-3)
    out = tmp_path / "run"
    C.write_plan(plan, str(out))
    assert (out / "shapes" / "fine-1.csv").read_text(encoding="utf-8") == "x,y,z,r\n0,0,0,1\n1,0,0,1\n"
    # each seed folder (the program's project folder) gets its copy before the run, outside Output1
    C.run_plan(plan, str(tmp_path / "run2"), str(tmp_path / "no-such-program.exe"), log=lambda *a: None)
    for s in plan.seeds:
        assert os.path.isfile(tmp_path / "run2" / f"seed_{s}" / "shapes" / "fine-1.csv")


def test_bad_shape_files_are_refused_before_running(tmp_path, lib):
    (tmp_path / "flat.csv").write_text("0,0,0\n1,0,0\n0,1,0\n1,1,0\n", encoding="utf-8")
    (tmp_path / "apart.csv").write_text("0,0,0,1\n5,0,0,1\n", encoding="utf-8")
    with pytest.raises(C.CardError, match="enclose no volume"):
        C.read_card(card_file(tmp_path, shaped(TWO, "fine", 'shape = "polyhedron"\nshape_file = "flat.csv"')))
    with pytest.raises(C.CardError, match="do not overlap"):
        C.read_card(card_file(tmp_path, shaped(TWO, "fine", 'shape = "clump"\nshape_file = "apart.csv"'), "b.toml"))


def test_library_shape_is_the_default_and_the_card_replaces_it(tmp_path, lib):
    with open(os.path.join(lib, "fine.toml"), "a", encoding="utf-8") as fh:
        pass
    text = open(os.path.join(lib, "fine.toml"), encoding="utf-8").read()
    text = text.replace("\n[size]", '\nshape = "clump"\nshape_settings = { Spheres = 3, SizeRatio = 0.5 }\n[size]')
    open(os.path.join(lib, "fine.toml"), "w", encoding="utf-8").write(text)
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    assert plan.params.get("Bed 1 Grain 2 Type") == "Clump"
    assert "from the library" in plan.choices_text()
    plan = C.plan_card(C.read_card(card_file(tmp_path, shaped(TWO, "fine", 'shape = "sphere"'), "s.toml")))
    assert plan.params.get("Bed 1 Grain 2 Type") == "Sphere"
    # a bad library shape is the library's error, naming its file
    open(os.path.join(lib, "fine.toml"), "w", encoding="utf-8").write(text.replace("SizeRatio = 0.5", "SizeRatio = 5"))
    with pytest.raises(C.CardError, match="fine.toml.*SizeRatio = 5 is outside"):
        C.read_card(card_file(tmp_path, TWO, "t.toml"))


def test_shape_from_outline_statistics(tmp_path, lib):
    # solidity 0.95 >= 0.93 -> Polyhedron (shapes.suggest_settings); Variation from shape_settings
    keys = 'shape_from = { aspect = 1.45, circularity = 0.74, solidity = 0.95, outlines = 250 }\nshape_settings = { Variation = 0.3 }'
    plan = C.plan_card(C.read_card(card_file(tmp_path, shaped(TWO, "fine", keys))))
    from particula import shapes as sh
    sug = sh.suggest_settings([1.45], [0.74], [0.95])
    assert plan.params.get("Bed 1 Grain 2 Type") == "Polyhedron" == sug["type"]
    want = dict(sug["settings"], Variation=0.3)
    assert plan.params.get("Bed 1 Grain 2 Parameters") == sh.parameters_text("Polyhedron", sh.check_settings("Polyhedron", want))
    text = dict(plan.choices)["Shape of fine from outline statistics"]
    assert "aspect 1.45, circularity 0.74, solidity 0.95, 250 outlines" in text
    assert "medians given of 250 outlines" in text and "rough" in text and "Variation from shape_settings" in text
    assert any("suggested from outline statistics" in w for w in plan.warnings)
    with pytest.raises(C.CardError, match="suggest a Polyhedron"):
        C.read_card(card_file(tmp_path, shaped(TWO, "fine", 'shape = "clump"\n' + keys), "b.toml"))


def test_long_grains_widen_the_container(tmp_path, lib):
    # Elongation 10, Flatness 3: corners on semi-axes 30, 3, 1; at unit volume the hull reaches about
    # 3.6 to 4 diameters from its centre (the estimate is the largest of 1500 drawn shapes x 1.05, never
    # below the one shape drawn here). The coarse grains are 1 unit, so the longest is 7 to 9 units and
    # the 8-unit container is less than twice that: the tool widens it to at least 2 x longest and
    # recomputes the grain count for the same pack height.
    body = shaped(TWO, "coarse", 'shape = "polyhedron"\nshape_settings = { Elongation = 10, Flatness = 3 }')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    f = plan.fit
    from particula import shapes as sh
    exact = sh.hull_outer_radius(sh.make_polyhedron(20, 10, 3, rng=1))
    assert f["outer_radius"] >= exact * 0.99 and f["longest"] == pytest.approx(2 * f["outer_radius"] * 1.0, rel=TOL)
    assert 6 < f["longest"] < 9
    assert plan.width_units >= 2 * f["longest"] and plan.width_units > 8
    # N = 1958.4 x (width / 8)^2 for the same 6-diameter pack, at most max_grains (default 12000);
    # above it the pack is shorter, and a warning says so
    need = 1958.4 * (plan.width_units / 8) ** 2
    cap = C.DEFAULTS["max_grains"]
    assert cap == 12000 and plan.grains == min(cap, math.ceil(need - 1e-9))
    assert any("container widened" in w for w in plan.warnings)
    if need > cap:
        assert any("coarse diameters tall" in w for w in plan.warnings)
    assert "Container fit for irregular grains" in dict(plan.choices)
    # a width the card fixes is kept with a warning, or refused when the grain cannot fit at all
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace('mode = "pour+tap"', 'mode = "pour+tap"\nwidth_coarse = 12'), "w12.toml")))
    assert plan.width_units == 12.0 and any("bridge the container" in w for w in plan.warnings)
    with pytest.raises(C.CardError, match="Raise width_coarse to at least"):
        C.plan_card(C.read_card(card_file(tmp_path, body.replace('mode = "pour+tap"', 'mode = "pour+tap"\nwidth_coarse = 5'), "w5.toml")))


def test_compact_shapes_leave_the_container_alone(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, shaped(TWO, "coarse", 'shape = "clump"\nshape_settings = { Spheres = 2 }'))))
    assert plan.width_units == 8.0 and plan.grains == 1959 and plan.fit["longest"] < 2


def test_fines_cut_keeps_working_with_mixed_shapes(tmp_path, lib):
    # the fines-cut test's blend with the coarse powder as clumps: same cut, same width, same count
    body = FINES.replace('mode = "pour"', 'mode = "pour"\nmax_grains = 1000').replace(
        'name = "coarse"\n', 'name = "coarse"\nshape = "clump"\nshape_settings = { Spheres = 3, SizeRatio = 0.5 }\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.fines_cut["volume_percent"] == pytest.approx(3.0, rel=1e-12)
    assert plan.width_units == 8.0 and plan.grains == 346
    assert plan.params.get("Bed 1 Grain 1 Type") == "Clump"


# --- contact physics: the step-ratio ladder (spec 9.1) -----------------------------------------
# TWO at 40 um per unit: the smallest grain is 'fine', d = 0.5 units at 4000 kg/m3, m = 4000 pi 0.125 / 6
# = 261.80. s = 3 C dt^2 / (2 pi rho d^2 delta) = C dt^2 / 41.888 at delta 0.02, i.e. C / 418879 at
# dt = 0.01 (the coarse grains, d = 1 at 8000, have an eighth of that). Target 0.9 x 0.5 = 0.45.
def contact(body, lines):
    return body.replace('mode = "pour+tap"', 'mode = "pour+tap"\n[contact]\n' + lines, 1)


def test_cohesion_below_the_limit_is_run_as_asked(tmp_path, lib):
    # C = 1e5: s = 1e5 / 418879 = 0.23873 < 0.45: nothing changes but Max Angular Velocity
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 1e5"))))
    assert plan.contact["step_ratio"] == pytest.approx(1e5 / 418879.02, rel=1e-6)
    assert float(plan.params.get("Cohesion")) == 1e5 and plan.params.get("Fixed Delta Time") == "0.01"
    assert not plan.contact["capped"] and "Cohesion step ratio" in dict(plan.choices)


def test_time_step_is_lowered_first(tmp_path, lib):
    # C = 7.5e5: s0 = 1.79049 at dt 0.01; dt for 0.45: 0.01 sqrt(0.45 / 1.79049) = 0.0050133, to 3
    # figures down 0.00501, where s = 1.79049 x 0.501^2 = 0.44942. Cohesion as asked; rain held at
    # 1 / (0.01 x 5) = 20 grains per simulated second.
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 7.5e5"))))
    ct = plan.contact
    assert ct["step_ratio_asked"] == pytest.approx(7.5e5 / 418879.02, rel=1e-6)
    assert plan.params.get("Fixed Delta Time") == "0.00501" and plan.time_step == 0.00501
    assert ct["step_ratio"] == pytest.approx(7.5e5 / 418879.02 * 0.501 ** 2, rel=1e-6)
    assert float(plan.params.get("Cohesion")) == 7.5e5 and not ct["capped"]
    assert float(plan.params.get("Deposition Rate Per Sec")) == pytest.approx(20.0, rel=TOL)
    assert "time_step_floor" in dict(plan.choices)["Time step"]
    # the run-time estimate pays for the shorter step: x 0.01 / 0.00501
    assert plan.estimate["factors"]["time_step"] == pytest.approx(0.01 / 0.00501, rel=TOL)


def test_cohesion_is_capped_below_the_floor_and_says_so(tmp_path, lib):
    # C = 7.5e6: s0 = 17.905, needs dt 0.001585 < floor 0.0025; at 0.0025, s = 17.905 / 16 = 1.1191.
    # Cap: 0.45 m delta / (d/4 dt^2) = 0.45 x 261.80 x 0.02 / (0.125 x 6.25e-6) = 3.0159e6 -> 3.01e6.
    # Bond numbers 3 C / (rho g pi d^2): finest (20 um, 4000) 7.5e6 -> 730.07, 3.01e6 -> 293.0;
    # coarsest (40 um, 8000) 91.26 -> 36.62.
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 7.5e6"))))
    ct = plan.contact
    assert plan.time_step == 0.0025 and ct["capped"]
    assert float(plan.params.get("Cohesion")) == 3.01e6
    bo = ct["bond"]
    assert bo["finest"]["d_um"] == pytest.approx(20.0) and bo["finest"]["asked"] == pytest.approx(730.07, rel=1e-4)
    assert bo["finest"]["run"] == pytest.approx(730.07 * 3.01e6 / 7.5e6, rel=1e-4)
    assert bo["coarsest"]["asked"] == pytest.approx(91.26, rel=1e-3)
    text = dict(plan.choices)["Cohesion capped"]
    assert "40.1 % of the 7.5e+06 asked" in text and "cohesion_over_limit" in text and "Cohesion Range is not changed" in text
    # the step it would need, 0.01 sqrt(0.45 / 17.905) = 0.0015853, is printed rounded down
    assert "(the floor; at most 0.00158 would be needed)" in dict(plan.choices)["Time step"]
    assert any("cohesion capped" in w for w in plan.warnings)
    assert plan.params.get("Cohesion Range") is None          # never raised
    with pytest.raises(C.CardError, match="refuse.*at most 3.01e\\+06"):
        C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, 'cohesion = 7.5e6\ncohesion_over_limit = "refuse"'), "r.toml")))


def test_a_fixed_time_step_or_floor_is_kept(tmp_path, lib):
    # dt fixed at 0.01: cap at 0.45 x 418879 = 188496 -> 1.88e5
    body = contact(TWO, "cohesion = 7.5e5") + '[parameters]\n"Fixed Delta Time" = 0.01\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.time_step == 0.01 and float(plan.params.get("Cohesion")) == 1.88e5
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 7.5e5\ntime_step_floor = 0.01"), "f.toml")))
    assert plan.time_step == 0.01 and float(plan.params.get("Cohesion")) == 1.88e5
    with pytest.raises(C.CardError, match="time_step_floor"):
        C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 1\ntime_step_floor = 0.02"), "g.toml"))


def test_step_ratio_uses_the_smallest_grain_actually_run(tmp_path, lib):
    # FINES with max_grains 1000 cuts the 4 um dust: the smallest grain run is coarse, 1 unit at 8000:
    # s = 3 C dt^2 / (2 pi 8000 x 1 x 0.02) = 1e6 x 3e-4 / 1005.31 = 0.29842: no change. Without the
    # cut (max_grains 20000) the dust, 0.1 unit, has 100 times that and the step is lowered.
    body = FINES.replace('mode = "pour"', 'mode = "pour"\nmax_grains = 1000\n[contact]\ncohesion = 1e6')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.fines_cut and plan.contact["step_ratio"] == pytest.approx(1e6 * 3e-4 / (2 * math.pi * 8000 * 0.02), rel=1e-9)
    assert plan.time_step == 0.01
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace("max_grains = 1000", "max_grains = 20000"), "n.toml")))
    assert plan.fines_cut is None and plan.time_step < 0.01


def test_max_angular_velocity(tmp_path, lib):
    # with contact physics: 2 sqrt(2 g H) / d_min = 2 sqrt(2 x 9.81 x 12) / 0.5 = 61.38 -> 62 rad/s
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "rolling_resistance = 0.1"))))
    assert plan.container_height == 12.0
    assert float(plan.params.get("Max Angular Velocity")) == 62.0
    assert "free fall" in dict(plan.choices)["Max Angular Velocity"]
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "rolling_resistance = 0.1\nmax_angular_velocity = 30"), "b.toml")))
    assert float(plan.params.get("Max Angular Velocity")) == 30.0
    # without contact physics the prefabs' 7 stays and the key is not written (the run is the old run)
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO, "c.toml")))
    assert plan.params.get("Max Angular Velocity") is None


# --- tapping to a plateau (spec 9.2) -----------------------------------------------------------
def test_plateau_chooses_taps_and_writes_the_rule(tmp_path, lib):
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\nplateau = true'))))
    p = plan.params
    assert plan.taps == C.PLATEAU_TAPS == 200 and p.get("Tap Count") == "200"
    assert p.get("Tap Until Plateau") == "True" and p.get("Tap Plateau Window") == "10" and p.get("Tap Plateau Change") == "0.002"
    t = dict(plan.choices)["Taps"]
    assert "ASTM B527" in t and "ISO 3953" in t and "lower bound" in t
    # the estimate assumes 60 taps: 1959 / 20 + 18 + 60 / 0.8 = 190.95 s = 19 095 steps (see the
    # estimate test); the time limit covers all 200 at 1.5 x
    assert plan.estimate["seconds"] == pytest.approx(3 + 19095 * C.STEP_S_1000 * 1.959 ** C.STEP_EXP, rel=1e-9)
    assert plan.timeout_s >= 2 * plan.estimate["worst_seconds"]
    # a wide window: taps = 2 x window
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\nplateau = true\nplateau_window = 150\nplateau_change = 0.001'), "w.toml")))
    assert plan.taps == 300 and plan.params.get("Tap Plateau Change") == "0.001"


@pytest.mark.parametrize("lines, msg", [
    ("plateau = true\nplateau_window = 15\ntaps = 25", "at least 2 x plateau_window = 30"),
    ("plateau_change = 0.001", "go with plateau = true"),
    ("plateau = true\nplateau_window = 0", "plateau_window must be positive"),
])
def test_plateau_errors(tmp_path, lib, lines, msg):
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\n' + lines)))
    with pytest.raises(C.CardError, match="needs mode"):
        C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour"\nplateau = true'), "p.toml"))


@pytest.mark.parametrize("factor, kw", [("shape", dict(types=["Polyhedron"])), ("physics", dict(physics_on=True))])
def test_estimate_factors(factor, kw):
    """1000 grains, 50 taps, dt 0.01, rain 20: 50 + 18 + 62.5 = 130.5 s = 13 050 steps at 7.9 ms =
    103.095 s + 3. The factor multiplies the steps' cost, not the start-up. dt 0.0025 rains
    min(100, 80) = 80: 12.5 + 18 + 62.5 = 93 s = 37 200 steps, 293.88 s + 3."""
    base = dict(n=1000, taps=50, types=["Sphere"], shares=[1.0], physics_on=False, dt=0.01)
    t0 = C.estimate_seconds(**base)["seconds"]
    assert t0 == pytest.approx(3 + 13050 * 7.9e-3, rel=1e-9)
    e = C.estimate_seconds(**{**base, **kw})
    want = C.RUNTIME_SHAPE["Polyhedron"] if factor == "shape" else C.RUNTIME_PHYSICS
    assert e["seconds"] == pytest.approx(3 + 13050 * 7.9e-3 * want, rel=1e-9)
    assert C.estimate_seconds(**{**base, "dt": 0.0025})["seconds"] == pytest.approx(3 + 37200 * 7.9e-3, rel=1e-9)


def test_card_check_prints_choices_warnings_and_the_estimate(tmp_path, lib, capsys):
    from particula.__main__ import main
    body = contact(TWO, "cohesion = 7.5e6").replace('mode = "pour+tap"', 'mode = "pour+tap"\nplateau = true')
    assert main(["card", "check", card_file(tmp_path, body)]) == 0
    out = capsys.readouterr().out
    for want in ("Cohesion capped", "Time step", "Max Angular Velocity", "Run time (rough)", "Warnings:",
                 "Summary: 1959 grains", "estimated run time about", "Nothing has been run"):
        assert want in out, want


# --- review fixes ---------------------------------------------------------------------------------
def test_contact_cost_factors_by_grain_type():
    """Half polyhedra, half spheres by number: cohesion only (1 + 1.6) / 2 = 1.3 (polyhedra get no
    contact physics: rolling skips them and cohesion with them is refused); rolling resistance
    (1 + 4.8) / 2 = 2.9 with or without cohesion. Clumps: cohesion 3.1, rolling resistance only 1."""
    base = dict(n=1000, taps=50, types=["Polyhedron", "Sphere"], shares=[0.5, 0.5], physics_on=True, dt=0.01)
    assert C.estimate_seconds(**base, cohesion=True)["factors"]["physics"] == pytest.approx(1.3, rel=1e-12)
    assert C.estimate_seconds(**base, cohesion=True, rolling=True)["factors"]["physics"] == pytest.approx(2.9, rel=1e-12)
    assert C.estimate_seconds(**base, cohesion=False, rolling=True)["factors"]["physics"] == pytest.approx(2.9, rel=1e-12)
    clump = dict(base, types=["Clump"], shares=[1.0])
    assert C.estimate_seconds(**clump, cohesion=True)["factors"]["physics"] == 3.1
    assert C.estimate_seconds(**clump, cohesion=False, rolling=True)["factors"]["physics"] == 1.0


def test_small_pack_run_time_has_a_least_step_cost():
    """100 grains, 200 taps at Fixed Delta Time 0.0025 (rain min(100, 1 / (0.0025 x 5)) = 80 per s,
    taps at 0.8 per s): 100 / 80 + 18 + 200 / 0.8 = 269.25 simulated s = 107 700 steps. A step costs
    7.9 ms x 0.1^0.75 = 1.40484 ms: 151.30 + 3 = 154.30 s; the least cost, 1 ms a step, gives 110.7 s.
    At 40 grains 7.9 x 0.04^0.75 = 0.71 ms is below the least, so 1 ms counts: 0.5 + 18 + 250 =
    268.5 s = 107 400 steps, 110.4 s. There is no frame-rate ceiling: Target Frame Rate and Time
    Scale do not change it."""
    e = C.estimate_seconds(100, 200, ["Sphere"], [1.0], False, 0.0025)
    assert e["seconds"] == pytest.approx(3 + 107700 * 7.9e-3 * 0.1 ** 0.75, rel=1e-9) == pytest.approx(154.30, rel=1e-4)
    assert e["floor_seconds"] == pytest.approx(110.7, rel=1e-9)
    e = C.estimate_seconds(40, 200, ["Sphere"], [1.0], False, 0.0025)
    assert e["seconds"] == e["floor_seconds"] == pytest.approx(3 + 107400 * 1e-3, rel=1e-9)
    e2 = C.estimate_seconds(40, 200, ["Sphere"], [1.0], False, 0.0025, {"rain": 80.0, "time_scale": 2.5, "frame_rate": 60.0})
    assert e2["seconds"] == e["seconds"]
    # the least cost is per step, before the shape factor: 40 clumps, 3 + 107 400 x 1 ms x 1.4 = 153.36 s
    e = C.estimate_seconds(40, 200, ["Clump"], [1.0], False, 0.0025)
    assert e["seconds"] == pytest.approx(3 + 107400 * 1e-3 * C.RUNTIME_SHAPE["Clump"], rel=1e-9)


def test_small_pack_gets_a_time_limit_from_the_step_count(tmp_path, lib):
    """Coarse only, 100 grains, 200 taps, Fixed Delta Time 0.0025 given: estimate 154.30 s (above);
    limit = max(600 + 100, 4 x 154.30, 2 x 154.30) = 700 s; Max Run Time 700 - max(120, 5 %) = 580.
    With plateau = true and taps = 1000 the estimate takes 60 taps but every tap counts for the
    limit: 1.25 + 18 + 1250 = 1269.25 s = 507 700 steps at 1.40484 ms + 3 = 716.24 s, 2 x that =
    1432.5 s, above 4 x the 60-tap estimate (3 + 37 700 x 1.40484 ms = 55.96 s; 223.8) and 700."""
    body = ('library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 100\n[run]\nmode = "pour+tap"\n'
            'grains = 100\ntaps = 200\nwidth_coarse = 5\n[parameters]\n"Fixed Delta Time" = 0.0025\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.estimate["seconds"] == pytest.approx(154.30, rel=1e-4)
    assert plan.timeout_s == pytest.approx(700.0, rel=1e-12)
    assert plan.params.get("Max Run Time") == "580"
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace("taps = 200", "taps = 1000\nplateau = true"), "p.toml")))
    step = 7.9e-3 * 0.1 ** 0.75
    assert plan.estimate["seconds"] == pytest.approx(3 + 37700 * step, rel=1e-9)
    assert plan.timeout_s == pytest.approx(2 * (3 + 507700 * step), rel=1e-9) == pytest.approx(1432.5, rel=1e-4)
    # the user's step changes the rain rate, and choices.txt says so: 80 per s against 20 at 0.01
    assert "= 80 grains per simulated second, where the default step rains 20" in dict(plan.choices)["Deposition rate"]


@pytest.mark.parametrize("line", ['"Fixed Delta Time" = 0', '"Fixed Delta Time" = -0.01', '"Fixed Delta Time" = true',
                                  '"Time Scale" = 0', '"Tap Rate" = "fast"'])
def test_time_parameters_must_be_positive_numbers(tmp_path, lib, line):
    with pytest.raises(C.CardError, match="must be a positive number"):
        C.read_card(card_file(tmp_path, TWO + "[parameters]\n" + line + "\n"))


def test_deposition_rate_follows_the_time_scale_and_shakes_are_warned(tmp_path, lib):
    # Time Scale 0.5: the default run rains min(100, 1 / (0.01 x 0.5) = 200) = 100 per s, so the lowered
    # step keeps 100 (not 200)
    body = contact(TWO, "cohesion = 7.5e5") + '[parameters]\n"Time Scale" = 0.5\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.time_step == 0.00501 and float(plan.params.get("Deposition Rate Per Sec")) == 100.0
    # a shake is refused by the card now (cards model a pour and taps only), so it is not warned about
    with pytest.raises(C.CardError, match="Shake Transversely.*pour and taps only"):
        C.read_card(card_file(tmp_path, body + '"Shake Transversely" = true\n', "s.toml"))


def test_sticky_text_judges_each_powder_with_its_density(tmp_path):
    """fine 20 um at 4 g/cm3 and dense 16 um at 20 g/cm3; 1 unit = 20 um (the D90). Fixed Delta Time
    0.04 given, so the cohesion is capped. Largest C for s = 0.45: 0.45 m delta / (d/4 dt^2) with
    m = rho pi d^3 / 6: fine 0.45 x 2094.4 x 0.02 / (0.25 x 0.0016) = 47 124 -> 4.71e4; dense
    0.45 x 5361.7 x 0.02 / (0.2 x 0.0016) = 150 797. The limit is the fine powder, not the smallest
    diameter. Bond numbers (grain on a flat wall) 3 C / (rho g pi d^2) at 4.71e4: fine 1.146 (sticky),
    dense 0.358 (not)."""
    lib = str(tmp_path / "lib")
    powder_file(lib, "fine", [20.0], 4.0)
    powder_file(lib, "dense", [16.0], 20.0)
    body = ('library = "lib"\n[[powder]]\nname = "fine"\nweight_percent = 50\n[[powder]]\nname = "dense"\n'
            'weight_percent = 50\n[run]\nmode = "pour"\n[contact]\ncohesion = 1e6\n[parameters]\n'
            '"Fixed Delta Time" = 0.04\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.contact["cohesion"] == 4.71e4 and plan.contact["limiting_group"] == "fine"
    text = dict(plan.choices)["Cohesion capped"]
    assert "the most the smallest fine grain (20 um, Sphere grains, limit 0.5, the tool's target 0.45) allows" in text
    # Fixed Delta Time is given, so the advice names it and not time_step_floor; no fines are cut
    # (the grain count is under max_grains), so a larger cut is not offered:
    # dt for s = 0.45 at C = 1e6: 0.04 x sqrt(47 124 / 1e6) = 0.0086832 -> 0.00868 (rounded down)
    assert 'set [parameters] "Fixed Delta Time" to at most 0.00868' in text
    assert "time_step_floor" not in text and "max_fines_cut_percent" not in text
    assert "Fine (4 g/cm3): every size still has a Bond number (grain on a flat wall) above 1" in text
    assert "dense (20 g/cm3): as asked, grains below 16 um would be sticky" in text and "in the run none is" in text
    assert "coarsest class 20 um 24.3 -> 1.15" in text and "finest class 16 um 7.6 -> 0.358" in text


def test_rolling_resistance_acts_on_spheres_only(tmp_path, lib):
    both = shaped(shaped(TWO, "coarse", 'shape = "polyhedron"'), "fine", 'shape = "clump"')
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(both, "rolling_resistance = 0.1"))))
    ct = plan.contact
    assert not ct["physics_on"] and not ct["rolling_acts"] and ct["rolling_none"] == ["coarse", "fine"]
    assert any("acts on Sphere grains only" in w and "coarse, fine get none" in w and "acts on nothing" in w
               for w in plan.warnings)
    assert plan.params.get("Max Angular Velocity") is None and plan.estimate["factors"]["physics"] == 1.0
    # one powder of spheres: it acts there; the polyhedra are named
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(shaped(TWO, "coarse", 'shape = "polyhedron"'),
                                                               "rolling_resistance = 0.1"), "b.toml")))
    assert plan.contact["physics_on"] and plan.contact["rolling_none"] == ["coarse"]
    assert any("coarse gets none" in w for w in plan.warnings)
    assert "rolling resistance on the Sphere grains" in dict(plan.choices)["Max Angular Velocity"]
    from particula import report as R
    txt = "\n".join(R._contact_text(plan.contact, [], {}))
    assert "rolling resistance: 0.1, on Sphere grains only (spec 9.1): coarse gets none" in txt


@pytest.mark.parametrize("stats, msg", [("aspect = 0.8", "aspect 0.8 is below 1"),
                                        ("aspect = 1.4, solidity = 95", "solidity 95 is above 1"),
                                        ("aspect = 1.4, circularity = 78", "circularity 78 is above 1.1")])
def test_shape_from_values_out_of_range_are_refused(tmp_path, lib, stats, msg):
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, shaped(TWO, "fine", "shape_from = { " + stats + " }")))


def test_shape_from_outside_the_table_is_warned(tmp_path, lib):
    # aspect 8: the table's polyhedra reach about 3 (Elongation 3), so the nearest is used and the match is poor
    plan = C.plan_card(C.read_card(card_file(tmp_path, shaped(TWO, "fine", "shape_from = { aspect = 8 }"))))
    w = " ".join(plan.warnings)
    assert "median aspect 8 is outside the Polyhedron table" in w and "matches poorly" in w


def test_widening_after_narrowing_rewrites_the_width_entries(tmp_path, lib):
    # max_grains 600 narrows the 8-wide container to about 4.4 (a narrow-container warning); the long
    # polyhedra then widen it past 5: the narrow warning goes and the width entry says widened
    body = shaped(TWO, "coarse", 'shape = "polyhedron"\nshape_settings = { Elongation = 10, Flatness = 3 }')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace('mode = "pour+tap"', 'mode = "pour+tap"\nmax_grains = 600'))))
    assert plan.width_units > 8
    assert not any(w.startswith("narrow container") for w in plan.warnings)
    assert "widened for the coarse grains" in dict(plan.choices)["Container width"]
    assert any("it was then widened to" in w for w in plan.warnings)


def test_width_coarse_given_warns_that_a_drawn_grain_can_still_be_refused(tmp_path, lib):
    body = shaped(TWO, "coarse", 'shape = "clump"\nshape_settings = { Spheres = 2 }')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace('mode = "pour+tap"', 'mode = "pour+tap"\nwidth_coarse = 8'))))
    assert any("a seed that draws a grain longer than the width is refused (exit 2)" in w for w in plan.warnings)
    fit = dict(plan.choices)["Container fit for irregular grains"]
    assert "an estimate, not a bound" in fit and "400" not in fit and "neither refuses" not in fit


def test_cohesion_sets_a_taller_container(tmp_path, lib):
    # TWO: 1959 grains, mean volume 0.2945 (as test_automatic_choices), width 8: expected poured height
    # N vbar / (phi pi/4 64) at phi 0.55 -> 5.71, so 1.5 x 5.71 + 2 = 10.57 -> 11; at 0.30 (cohesion on)
    # 10.47 -> 1.5 x 10.47 + 2 = 17.7 -> 18 (half units up)
    dry = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    wet = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 1e5"), "w.toml")))
    assert wet.expected_pack_height == pytest.approx(dry.expected_pack_height * 0.55 / 0.30, rel=1e-12)
    assert wet.container_height == C._ceil_half(1.5 * wet.expected_pack_height + 2)
    t = dict(wet.choices)["Container height"]
    assert "packing of 0.3 (rule: 0.3 with cohesion on" in t and "flags it overfilled" in t
    given = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 1e5").replace("[run]\n", "[run]\npoured_packing = 0.55\n"), "g.toml")))
    assert given.container_height == dry.container_height
    with pytest.raises(C.CardError, match="poured_packing"):
        C.read_card(card_file(tmp_path, TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\npoured_packing = 0.9'), "x.toml"))


def test_outer_radius_sampler_follows_the_programs_rules():
    """The program draws a polyhedron's points again while its hull holds less than 0.05 of its
    ellipsoid's volume (a regular tetrahedron in the unit sphere holds 8 / (9 sqrt 3) = 0.513 of
    4.189, 0.1225), and clamps each Variation draw to 2 standard deviations:
    exp(0.5 x 1 x 2) = e, so with Variation = 1, Corners 20 stays within round(20 exp(+/- 1)) = 7 to
    54 and E F within 2 e x e."""
    import numpy as np
    from particula import shapes as sh
    from scipy.spatial import ConvexHull
    r = np.random.default_rng(5)
    s4 = sh.check_settings("Polyhedron", {"Corners": 4})
    for _ in range(50):
        p = sh.draw_polyhedron(s4, r)
        assert ConvexHull(p).volume >= 0.05 * 4 / 3 * np.pi * (1 - 1e-12)
    s = sh.check_settings("Polyhedron", {"Corners": 20, "Elongation": 2, "Variation": 1})
    for _ in range(200):
        p = sh.draw_polyhedron(s, r)
        assert 7 <= len(p) <= 55
        assert p[:, 0].max() <= 2 * math.e * math.e + 1e-9           # x <= E F <= 2 e x e
    z = [sh._clamped_normal(r) for _ in range(20000)]                # 20000 draws pass 2 sigma ~900 times
    assert max(z) == 2.0 and min(z) == -2.0
    # the sample size: 10 x Shapes x seeds within 1000 to 6000, and 6000 at 8 corners or fewer
    assert sh.bound_samples({"Shapes": 50}, 3) == 1500 and sh.bound_samples({"Shapes": 10}, 3) == 1000
    assert sh.bound_samples({"Shapes": 200}, 5) == 6000 and sh.bound_samples({"Shapes": 1, "Corners": 6}, 1) == 6000
    # the hard cap 2 (0.125 / 0.05)^(1/3) e^(2/3) f^(1/3): Corners 4, E = F = 1, Variation 0: 2 x 2.5^(1/3) = 2.714
    assert sh.outer_radius_cap(s4) == pytest.approx(2 * 2.5 ** (1 / 3), rel=1e-12)
    # every Variation draws the full sample (Variation 0 used to draw only 40)
    calls = []
    real = sh.draw_polyhedron
    def counting(*a, **k):
        calls.append(1)
        return real(*a, **k)
    sh._BOUND_MEMO.clear()
    try:
        sh.draw_polyhedron = counting
        sh.outer_radius_bound("Polyhedron", {"Corners": 12, "Shapes": 10}, seeds=3)
    finally:
        sh.draw_polyhedron = real
    assert len(calls) == 1000


# --- round 3: cohesion and grain type --------------------------------------------------------------
CLUMP = 'shape = "clump"\nshape_settings = { spheres = 3, size_ratio = 0.4, spread = 1 }'
POLY = 'shape = "polyhedron"\nshape_settings = { corners = 12 }'


def test_cohesion_with_a_polyhedron_powder_is_refused(tmp_path, lib):
    """The program refuses Cohesion > 0 with any Polyhedron group (exit 2), so the card refuses it
    first, names the powder(s) and gives both ways out; nothing is dropped silently. Rolling
    resistance with polyhedra keeps its warning and runs."""
    body = contact(shaped(TWO, "fine", POLY), "cohesion = 1e5")
    with pytest.raises(C.CardError, match="Polyhedron powder fine: the program refuses cohesion") as e:
        C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert 'shape = "clump"' in str(e.value) and "run without cohesion" in str(e.value)
    assert "c.toml [contact]" in str(e.value)
    both = contact(shaped(shaped(TWO, "fine", POLY), "coarse", POLY), "surface_energy_J_m2 = 0.0005")
    with pytest.raises(C.CardError, match="Polyhedron powders coarse, fine"):
        C.plan_card(C.read_card(card_file(tmp_path, both, "b.toml")))
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(shaped(TWO, "fine", POLY), "rolling_resistance = 0.1"), "r.toml")))
    assert any("acts on Sphere grains only" in w and "fine gets none" in w for w in plan.warnings)
    # a clump with cohesion is run
    C.plan_card(C.read_card(card_file(tmp_path, contact(shaped(TWO, "fine", CLUMP), "cohesion = 1e4"), "k.toml")))


def test_each_group_is_held_to_the_limit_of_its_grain_type(tmp_path, lib):
    """coarse (40 um = 1 unit, 8000 kg/m3) as clumps, fine (0.5 unit, 4000) as spheres, C = 7.5e5.
    s = 3 C dt^2 / (2 pi rho d^2 delta): fine 7.5e5 / 418 879 = 1.79049 and coarse 7.5e5 / 3 351 032 =
    0.223812 at dt 0.01. Targets 0.9 x 0.5 = 0.45 (fine) and 0.9 x 0.05 = 0.045 (coarse): shares 3.98
    and 4.97, so the clumps set the step: 0.01 sqrt(0.045 / 0.223812) = 0.0044840 -> 0.00448 (a single
    0.5 limit would give the fine powder's 0.00501). At 0.00448 coarse s = 0.223812 x 0.448^2 = 0.044920
    (under 0.045) and fine 1.79049 x 0.448^2 = 0.35936, the largest ratio; the binding group by s /
    limit is coarse (0.898 against 0.719), and its ratio and limit are the plan's (and the program's
    cohesion_step_ratio and cohesion_step_limit after the review's change). Cohesion is run as asked."""
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(shaped(TWO, "coarse", CLUMP), "cohesion = 7.5e5"))))
    ct = plan.contact
    assert plan.time_step == 0.00448 and not ct["capped"] and ct["cohesion"] == 7.5e5
    assert ct["group_limits"] == {"coarse": 0.05, "fine": 0.5} and ct["step_ratio_limit"] == 0.05
    assert ct["step_ratio_largest"] == pytest.approx(7.5e5 / 418879.02 * 0.448 ** 2, rel=1e-6)
    assert ct["binding_group"] == "coarse" and ct["binding_limit"] == 0.05
    assert ct["step_ratio"] == ct["step_ratio_binding"] == pytest.approx(7.5e5 / 3351032.16 * 0.448 ** 2, rel=1e-6)
    assert ct["step_ratio"] <= ct["step_ratio_limit"]
    ch = dict(plan.choices)
    assert "for coarse (Clump grains, limit 0.05, target 0.045)" in ch["Time step"]
    assert "a tenth of the sphere's 0.5" in ch["Clump cohesion limit"]
    assert "coarse (Clump, 40 um): 0.224, limit 0.05; fine (Sphere, 20 um): 1.79, limit 0.5" in ch["Cohesion step ratio"]
    assert any("for the cohesion of coarse (Clump grains, limit 0.05" in w for w in plan.warnings)


def test_a_sticky_clump_caps_the_cohesion_and_the_bond_numbers_say_which_grain(tmp_path, lib):
    """As above with C = 7.5e6: the clumps need dt 0.01 sqrt(0.045 / 2.23812) = 0.001418, below the
    floor 0.0025, where coarse s = 2.23812 x 0.0625 = 0.13988 > 0.045. Largest C per group at 0.0025:
    coarse 0.045 x 3 351 032 / 0.0625 = 2 412 743, fine 0.45 x 418 879 / 0.0625 = 3 015 929: the clumps
    cap it, to 2.41e6 (3 figures down), 32.1 % of 7.5e6. Bond numbers (grain on a flat wall) 3 C /
    (rho g pi d^2), g = 9.81: finest (fine, 0.5 unit, 4000) 7.5e6 -> 729.9 asked, 234.6 run; the
    coarsest (coarse, 1 unit, 8000) 91.26 -> 29.33. The text says that the coarsest class, the clumps,
    sets the cap, not the finest. A middle powder that caps gets its own Bond numbers: dust (4 um,
    0.1 unit, 8000 kg/m3) as spheres beside it, with fine as clumps... see the next test."""
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(shaped(TWO, "coarse", CLUMP), "cohesion = 7.5e6"))))
    ct = plan.contact
    assert plan.time_step == 0.0025 and ct["capped"] and ct["cohesion"] == 2.41e6
    assert ct["limiting_group"] == "coarse"
    text = dict(plan.choices)["Cohesion capped"]
    assert "32.1 % of the 7.5e+06 asked, the most the smallest coarse grain (40 um, Clump grains, limit 0.05, the tool's target 0.045)" in text
    # 0.001418 rounded down: setting the floor to it passes
    assert "lower [contact] time_step_floor to at most 0.00141" in text
    assert "finest class 20 um 730 -> 235, coarsest class 40 um 91.3 -> 29.3" in text
    assert "; the coarsest class (coarse, Clump grains) sets the cap." in text
    assert any("limited by coarse, Clump grains, limit 0.05" in w for w in plan.warnings)
    assert ct["bond"]["limiting"]["run"] == pytest.approx(3 * 2.41e6 / (8000 * 9.81 * math.pi), rel=1e-9)


def test_a_middle_clump_powder_that_caps_gets_its_own_bond_numbers(tmp_path, lib):
    """coarse spheres 40 um at 8000, mid clumps 30 um at 8000, fine spheres 20 um at 4000. The largest
    cohesion of a group goes as target x rho x d^2 (s = 3 C dt^2 / (2 pi rho d^2 delta)): coarse
    0.45 x 8000 x 40^2, mid 0.045 x 8000 x 30^2, fine 0.45 x 4000 x 20^2 = 5.76e6 : 3.24e5 : 7.2e5
    (um^2 kg/m3): the mid clumps cap it, though neither the finest nor the coarsest class. Their Bond
    numbers (grain on a flat wall) asked and run are written, and the run one is the asked one x the
    cap's share (the Bond number is linear in C)."""
    powder_file(lib, "mid", [30.0], 8.0)
    body = ('library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 34\n[[powder]]\nname = "mid"\n'
            + CLUMP + '\nweight_percent = 33\n[[powder]]\nname = "fine"\nweight_percent = 33\n[run]\nmode = "pour"\n'
            '[contact]\ncohesion = 7.5e7\n')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    ct = plan.contact
    assert ct["capped"] and ct["limiting_group"] == "mid" and ct["binding_group"] == "mid"
    b = ct["bond"]["limiting"]
    assert b["d_um"] == pytest.approx(30.0, rel=1e-9)
    assert b["run"] == pytest.approx(b["asked"] * ct["cohesion"] / ct["cohesion_asked"], rel=1e-12)
    text = dict(plan.choices)["Cohesion capped"]
    assert (f"; the cap is set by the smallest mid grain (30 um, Clump grains), {b['asked']:.3g} -> "
            f"{b['run']:.3g}.") in text


def test_the_planned_ratio_is_the_binding_groups_not_the_lowest_limit(tmp_path, lib):
    """coarse clumps (40 um = 1 unit, 8000) and dust spheres (4 um = 0.1 unit, 8000), C = 1000: s goes
    as 1 / (rho d^2), so dust s = 100 x coarse s; dust 3 x 1000 x 1e-4 / (2 pi 8000 0.01 0.02) = 0.029842,
    coarse 0.00029842. Ratio / limit: dust 0.0597, coarse 0.00597: the spheres bind, so the plan's
    ratio and limit (the program's cohesion_step_ratio and cohesion_step_limit) are dust's 0.0298 and
    0.5, although the lowest limit present is the clumps' 0.05. Rolling resistance on the dust spheres
    costs RUNTIME_ROLLING in the estimate, number-weighted with the clumps' cohesion factor: clumps
    3.1, spheres 4.8."""
    body = TWO.replace('name = "fine"', 'name = "dust"')
    body = contact(shaped(body, "coarse", CLUMP), "cohesion = 1000\nrolling_resistance = 0.1")
    body = body.replace("[run]\n", "[run]\ngrains = 1000\nwidth_coarse = 5\n")   # 400 gave the clumps 0 grains
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    ct = plan.contact
    assert ct["binding_group"] == "dust" and ct["step_ratio_limit"] == 0.5 and ct["step_ratio_limit_lowest"] == 0.05
    assert ct["step_ratio_target"] == 0.45          # the binding group's target, not 0.9 x the lowest limit
    assert ct["step_ratio"] == pytest.approx(0.3 / (2 * math.pi * 8000 * 0.01 * 0.02), rel=1e-6)
    shares = {g["label"]: g["number_share"] for g in plan.groups}
    want = (shares["coarse"] * 3.1 + shares["dust"] * 4.8) / (shares["coarse"] + shares["dust"])
    assert plan.estimate["factors"]["physics"] == pytest.approx(want, rel=1e-9)


def test_contact_physics_time_limit_and_settle_time(tmp_path, lib):
    """TWO (spheres) with cohesion 1e5 (s = 0.239, under 0.45: dt stays 0.01) and rolling resistance
    0.1: 17 845 steps (the estimate test) x 13.0814 ms x RUNTIME_ROLLING 4.8 + 3 = 1123.50 s; limit
    max(600 + 1959, 4 x 1123.50, 2 x 1123.50) = 4494.0 s (4 x the estimate: a healthy contact-physics
    seed was once killed at 25 minutes); Max Run Time 4494.0 - min(max(120, 224.7), 1123.5) = 4269.
    Settle Max Time is raised to 60 with cohesion on, kept as given, and left alone without it."""
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 1e5\nrolling_resistance = 0.1"))))
    est = 3 + 17845 * 7.9e-3 * 1.959 ** 0.75 * 4.8
    assert plan.estimate["seconds"] == pytest.approx(est, rel=1e-9) == pytest.approx(1123.50, rel=1e-5)
    assert plan.timeout_s == pytest.approx(4 * est, rel=1e-9) and plan.params.get("Max Run Time") == "4269"
    assert "4 x the estimate below" in dict(plan.choices)["Runs"]
    assert float(plan.params.get("Settle Max Time")) == 60.0 and "1 seed in 3" in dict(plan.choices)["Settle Max Time"]
    given = contact(TWO, "cohesion = 1e5") + '[parameters]\n"Settle Max Time" = 45\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, given, "g.toml")))
    assert float(plan.params.get("Settle Max Time")) == 45.0 and "Settle Max Time" not in dict(plan.choices)
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "rolling_resistance = 0.1"), "r.toml")))
    assert plan.params.get("Settle Max Time") in (None, "30", "30.0") and "Settle Max Time" not in dict(plan.choices)


MONO = ('library = "lib"\n[[powder]]\nname = "coarse"\nweight_percent = 100\n[run]\nmode = "pour+tap"\n'
        'grains = 500\ntaps = 20\nwidth_coarse = 5\n')


def test_time_limit_covers_every_settle_phase_at_settle_max_time(tmp_path, lib):
    """500 coarse spheres, 20 taps, dt 0.01, rain 20, Settle Max Time 1000 given. A step costs 7.9 ms x
    0.5^0.75 = 4.6974 ms. Estimate: 25 + 18 + 25 = 68 s = 6800 steps, 34.94 s. With both settle phases
    at 1000 s: 25 + 2000 + 25 = 2050 s = 205 000 steps, 3 + 962.96 = 965.96 s; limit max(600 + 500,
    4 x 34.94, 2 x 34.94, 1.5 x 965.96) = 1448.94 s. Without the settle term it would be 1100 s and
    the run would be stopped in its second settle."""
    step = 7.9e-3 * 0.5 ** 0.75
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO + '[parameters]\n"Settle Max Time" = 1000\n')))
    assert plan.estimate["seconds"] == pytest.approx(3 + 6800 * step, rel=1e-9)
    assert plan.estimate["slow_seconds"] == pytest.approx(3 + 205000 * step, rel=1e-9)
    assert plan.timeout_s == pytest.approx(1.5 * (3 + 205000 * step), rel=1e-9) == pytest.approx(1448.94, rel=1e-5)
    assert "every settle phase at Settle Max Time 1000 s" in dict(plan.choices)["Runs"]
    # pour only: one settle phase: 25 + 1000 = 1025 s = 102 500 steps, 1.5 x (3 + 481.48) = 726.7 < 1100
    plan = C.plan_card(C.read_card(card_file(tmp_path, MONO.replace('"pour+tap"', '"pour"').replace("taps = 20\n", "")
                                             + '[parameters]\n"Settle Max Time" = 1000\n', "p.toml")))
    assert plan.estimate["slow_seconds"] == pytest.approx(3 + 102500 * step, rel=1e-9) and plan.timeout_s == 1100.0


@pytest.mark.parametrize("grains, want", [(3000, None), (3001, 60.0)])
def test_a_large_pack_gets_a_longer_settle_time(tmp_path, lib, grains, want):
    """Above 3000 grains the card sets Settle Max Time 60 (large packs settle slowly after tapping);
    a value in [parameters] wins."""
    body = MONO.replace("grains = 500", f"grains = {grains}").replace("width_coarse = 5", "width_coarse = 12")
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    got = plan.params.get("Settle Max Time")
    if want is None:
        assert got in (None, "30", "30.0") and "Settle Max Time" not in dict(plan.choices)
    else:
        assert float(got) == want and f"the pack's {grains} grains" in dict(plan.choices)["Settle Max Time"]
        plan = C.plan_card(C.read_card(card_file(tmp_path, body + '[parameters]\n"Settle Max Time" = 45\n', "g.toml")))
        assert float(plan.params.get("Settle Max Time")) == 45.0


def test_a_day_long_run_is_warned_in_hours(tmp_path, lib):
    """12000 coarse spheres, 50 taps, rolling resistance 0.1: 600 + 18 + 62.5 = 680.5 s = 68 050 steps at
    7.9 ms x 12^0.75 = 50.934 ms, x 4.8 = 16 637 s + 3 = 4.62 hours, above 2 hours: a warning names the
    grain count, the contact factor and the keys that shorten it; the summary is in hours."""
    body = MONO.replace("grains = 500", "grains = 12000").replace("taps = 20\n", "").replace(
        "width_coarse = 5", "width_coarse = 30") + "[contact]\nrolling_resistance = 0.1\n"
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    est = 3 + 68050 * 7.9e-3 * 12 ** 0.75 * 4.8
    assert plan.estimate["seconds"] == pytest.approx(est, rel=1e-9) and est / 3600 == pytest.approx(4.622, rel=1e-3)
    w = [x for x in plan.warnings if x.startswith("long run")]
    assert len(w) == 1 and "about 4.6 hours per seed" in w[0] and "12000 grains (51 ms a physics step)" in w[0]
    assert "the contact physics (x 4.8)" in w[0] and "max_grains" in w[0] and "time_step_floor" in w[0] and "[run] taps" in w[0]
    assert "estimated run time about 4.6 hours per seed" in C.summary_line(plan)
    # 3000 grains: 150 + 18 + 62.5 = 230.5 s = 23 050 steps x 7.9 x 3^0.75 x 4.8 = 1.2 hours: no warning
    plan = C.plan_card(C.read_card(card_file(tmp_path, body.replace("grains = 12000", "grains = 3000"), "s.toml")))
    assert not any(x.startswith("long run") for x in plan.warnings)


def test_container_bounciness_alone_puts_every_group_at_0_005(tmp_path, lib):
    """Only "Container Bounciness" = 0.1: the program counts it, so the card must too (limit 0.005)."""
    body = contact(TWO, "cohesion = 1e4") + '[parameters]\n"Container Bounciness" = 0.1\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert plan.contact["group_limits"] == {"coarse": 0.005, "fine": 0.005} and plan.contact["bouncy"]


def test_every_seed_runs_at_once_up_to_8_and_the_cores(tmp_path, lib, monkeypatch):
    for seeds, cores, want in ((5, 32, 5), (10, 32, 8), (5, 2, 2)):
        monkeypatch.setattr(C.os, "cpu_count", lambda: cores)
        body = TWO.replace('mode = "pour+tap"', f'mode = "pour+tap"\nseeds = {seeds}')
        plan = C.plan_card(C.read_card(card_file(tmp_path, body, f"s{seeds}{cores}.toml")))
        assert plan.parallel == want, (seeds, cores)


def test_the_time_step_is_rounded_down(tmp_path, lib):
    """C = 7e5: s = 1.67113 at dt 0.01 for fine; dt for 0.45 is 0.01 sqrt(0.45 / 1.67113) = 0.0051892:
    rounded down 0.00518 (to nearest it would be 0.00519, over the target): s = 1.67113 x 0.518^2 =
    0.44841."""
    plan = C.plan_card(C.read_card(card_file(tmp_path, contact(TWO, "cohesion = 7e5"))))
    assert plan.time_step == 0.00518 and plan.contact["step_ratio"] <= 0.45


def test_refuse_advice_works_when_followed(tmp_path, lib):
    """A refused card names the group and the tool's target, and the printed time_step_floor (rounded
    down) passes when set; with Fixed Delta Time given the advice names that key. No fines are cut in
    TWO, so a larger cut is not offered."""
    body = contact(TWO, 'cohesion = 7.5e6\ncohesion_over_limit = "refuse"')
    with pytest.raises(C.CardError) as e:
        C.plan_card(C.read_card(card_file(tmp_path, body)))
    msg = str(e.value)
    assert "for fine (Sphere grains, limit 0.5, target 0.45)" in msg and "above the tool's target of 0.45" in msg
    assert "max_fines_cut_percent" not in msg
    m = re.search(r"lower \[contact\] time_step_floor to at most ([0-9.e-]+)", msg)
    plan = C.plan_card(C.read_card(card_file(tmp_path, body + f"time_step_floor = {m.group(1)}\n", "f.toml")))
    assert plan.time_step == float(m.group(1)) and not plan.contact["capped"]
    given = body + '[parameters]\n"Fixed Delta Time" = 0.01\n'
    with pytest.raises(C.CardError, match='set \\[parameters\\] "Fixed Delta Time" to at most'):
        C.plan_card(C.read_card(card_file(tmp_path, given, "g.toml")))


def test_more_fines_cut_is_offered_only_when_it_removes_the_binding_class(tmp_path, lib):
    """FINES at max_grains 1000 cuts the dust, leaving only coarse: cutting coarse is not a fines cut
    (100 % of the volume), so no such advice. With a third powder 'fine' (20 um) left after the cut
    and binding, cutting it (a few % of the volume) is offered."""
    body = FINES.replace('mode = "pour"', 'mode = "pour"\nmax_grains = 1000\n[contact]\ncohesion = 1e8\n'
                         'cohesion_over_limit = "refuse"')
    with pytest.raises(C.CardError) as e:
        C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert "max_fines_cut_percent" not in str(e.value)
    three = body.replace('name = "dust"\nweight_percent = 3', 'name = "dust"\nweight_percent = 2\n[[powder]]\n'
                         'name = "fine"\nweight_percent = 2').replace("weight_percent = 97", "weight_percent = 96")
    with pytest.raises(C.CardError) as e:
        C.plan_card(C.read_card(card_file(tmp_path, three, "t.toml")))
    assert "cut more fines ([run] max_fines_cut_percent" in str(e.value)


def test_a_bounciness_puts_every_group_at_0_005(tmp_path, lib):
    """Grain Bounciness 0.1: every group's limit is 0.005, clumps too, target 0.0045. C = 1e4 at dt
    0.01: fine s = 1e4 / 418 879 = 0.023873 (share 5.31), coarse clumps 1e4 / 3 351 032 = 0.0029842
    (share 0.66): now the fine spheres set the step, 0.01 sqrt(0.0045 / 0.023873) = 0.0043417 ->
    0.00434."""
    body = contact(shaped(TWO, "coarse", CLUMP), "cohesion = 1e4") + '[parameters]\n"Grain Bounciness" = 0.1\n'
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    ct = plan.contact
    assert ct["group_limits"] == {"coarse": 0.005, "fine": 0.005} and ct["step_ratio_limit"] == 0.005
    assert plan.time_step == 0.00434 and "for fine (Sphere grains, limit 0.005" in dict(plan.choices)["Time step"]
    assert "Clump cohesion limit" not in dict(plan.choices)


def test_outer_radius_cap_is_the_spec_sentence():
    """Spec 9.3: at most 2 x 2.5^(1/3) x Elongation^(2/3) x Flatness^(1/3) for the elongation and
    flatness drawn; the largest drawn are Elongation x exp(Variation) and Flatness x exp(Variation)
    (each draw clamped to 2 standard deviations of 0.5 Variation). Elongation 2, Flatness 1.5,
    Variation 0: 2 x 1.357209 x 1.587401 x 1.144714 = 4.932424. Variation 0.3: e and f each x e^0.3,
    so the cap x e^(0.3 x (2/3 + 1/3)) = x 1.349859."""
    from particula import shapes as S
    s = {"Corners": 12, "Elongation": 2.0, "Flatness": 1.5, "Variation": 0.0}
    want = 2 * 2.5 ** (1 / 3) * 2.0 ** (2 / 3) * 1.5 ** (1 / 3)
    assert S.outer_radius_cap(s) == pytest.approx(want, rel=1e-12) == pytest.approx(4.932424, rel=1e-6)
    assert S.outer_radius_cap(dict(s, Variation=0.3)) == pytest.approx(want * math.exp(0.3), rel=1e-12)


# --- end to end: shapes, contact ladder and plateau through the program ------------------------
def test_shaped_sticky_plateau_card_runs(exe, legacy, tmp_path, lib):
    """A clump-file powder and a sphere powder, cohesion that needs a shorter step, tapping to a
    plateau: every seed saves, the program's own step ratio is the tool's (the program now weighs
    every grain by its true volume; 0.5 % for the rounding of the logged value), the poured state's
    settled verdict is reported, the shape file reached the program from the seed folder, and the
    report reads the true shapes."""
    from particula import report
    if legacy:
        pytest.skip("the 1.3 build has none of this")
    (tmp_path / "pair.csv").write_text("0,0,0,1\n1,0,0,0.6\n", encoding="utf-8")
    body = TWO.replace('name = "coarse"\n', 'name = "coarse"\nshape = "clump"\nshape_file = "pair.csv"\n') \
              .replace('mode = "pour+tap"', 'mode = "pour+tap"\ngrains = 250\nseeds = 2\nplateau = true\ntaps = 30\n'
                       'plateau_window = 5\nwidth_coarse = 5\nparallel = 2\ntimeout_minutes = 20\n'
                       '[contact]\ncohesion = 7.5e5\nrolling_resistance = 0.1')
    out = tmp_path / "run"
    rep = C.run_card(card_file(tmp_path, body), exe, str(out), log=lambda *a: None)
    plan = json.load(open(out / "choices.json", encoding="utf-8"))
    # the clump powder (limit 0.05, target 0.045) sets the step: 0.00448 (see the per-group test)
    assert plan["time_step"] == 0.00448 and plan["contact"]["binding_group"] == "coarse"
    for r in rep["seeds"]:
        assert r["exit_code"] == 0 and r["saved"], r
        # the program reports the binding group's ratio and limit
        assert r["cohesion_step_ratio"] == pytest.approx(plan["contact"]["step_ratio"], rel=0.005)
        assert r["cohesion_step_ratio"] <= r["cohesion_step_limit"]
        assert r["cohesion_step_limit"] == pytest.approx(0.05, rel=1e-6)
        assert r["poured_settled"] in (True, False)
        assert r["cohesion_step_ratio"] <= 0.5
        assert r["tap_state"] in ("plateau", "limit") and r["taps_done"] <= 30
        assert r["poured"]["true_shapes"] and "Clump" in r["poured"]["shape_types"]
        sj = json.load(open(out / f"seed_{r['seed']}" / "Output1" / "Shapes.json", encoding="utf-8"))
        assert any(x.get("type") == "Clump" and len(x.get("spheres", [])) == 2 for x in sj["shapes"])
    txt = (out / "report.txt").read_text(encoding="utf-8")
    assert "Tap curve" in txt and "cohesion: asked 7.5e+05, run 7.5e+05" in txt and "true shapes" in txt
    assert rep["summary"]["tap_curve"][0][0] == 0
