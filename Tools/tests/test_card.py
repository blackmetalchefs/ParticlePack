"""Tests for particula.library, particula.card and particula.report. All powders are made up.
Expected values are worked out by hand in the comments."""
import json
import math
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
    # JKR: 3 pi 0.01 N/m, / (20e-6)^2
    assert float(p.get("Cohesion")) == pytest.approx(3 * math.pi * 0.01 / 4e-10, rel=1e-12)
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


@pytest.mark.parametrize("key, value, msg", [('"Grain Type"', '"Cube"', "spheres only"),
                                             ('"Grain Scale"', "[1 1 1]", "Grain Scale")])
def test_irregular_grains_are_refused_in_cards_for_now(tmp_path, lib, key, value, msg):
    body = TWO.replace('mode = "pour+tap"', f'mode = "pour+tap"\n[parameters]\n{key} = {value}'.replace("[1 1 1]", "[1, 1, 1]"))
    with pytest.raises(C.CardError, match=msg):
        C.read_card(card_file(tmp_path, body))
    ok = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\n[parameters]\n"Grain Type" = "Sphere"')
    assert C.read_card(card_file(tmp_path, ok, "ok.toml"))


def test_hamaker_cohesion_in_the_card(tmp_path, lib):
    # A / (6 z0^2) = 4e-19 / (6 x 0.16e-18) = 0.41667 N/m; unit 40 um: / (40e-6)^2 = 2.6042e8
    body = TWO.replace('mode = "pour+tap"', 'mode = "pour+tap"\n[contact]\nhamaker_J = 4e-19\nseparation_nm = 0.4')
    plan = C.plan_card(C.read_card(card_file(tmp_path, body)))
    assert float(plan.params.get("Cohesion")) == pytest.approx(4e-19 / (6 * 0.16e-18) / 1.6e-9, rel=1e-12)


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
    # 1959 grains: 120 x (1959 / 900)^1.75 = 466 s = 7.8 minutes per run
    plan = C.plan_card(C.read_card(card_file(tmp_path, TWO)))
    text = dict(plan.choices)["Run time (rough)"]
    assert f"about {120 * (1959 / 900) ** 1.75 / 60:.2g} minutes per run" in text and "rough" in plan.choices_text()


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
    assert C.read_card(card).library == os.path.join(str(sub), "../lib")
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
