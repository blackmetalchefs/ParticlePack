"""Tests for particula.results with made-up packs."""
import json

import numpy as np
import pytest

from particula import density as dn
from particula.results import Container, Pack, container_from_run_info, infer_container, load_pack, parse_name

HEADER = ("Name PositionX PositionY PositionZ RotationEu1 RotationEu2 RotationEu3 "
          "ScaleX ScaleY ScaleZ Mass Density Volume SurfaceArea\n")


def write_results(folder, rows):
    path = folder / "Results.dat"
    with open(path, "w", newline="\n") as fh:
        fh.write(HEADER)
        for i, (x, y, z, d) in enumerate(rows, 1):
            fh.write(f"B1-G1-I{i} {x} {y} {z} 10 20 30 {d} {d} {d} 1 2650 0.1 0\n")
    return path


def ring_pack(R=2.0, d=0.5, n=40, layers=4):
    # Spheres touching the wall of a cylinder of radius R: centre at R - d/2, so
    # rho + d/2 = R exactly; plus a few interior spheres.
    rows = []
    for k in range(layers):
        for i in range(n):
            t = 2 * np.pi * (i + 0.5 * k) / n
            rows.append(((R - d / 2) * np.cos(t), (R - d / 2) * np.sin(t), d / 2 + k * d, d))
    rows += [(0.0, 0.0, d / 2, d), (0.3, -0.2, 3 * d / 2, d)]
    return rows


def test_columns_map_position_z_up_and_scalex_as_diameter(tmp_path):
    write_results(tmp_path, [(1.0, 2.0, 3.0, 0.4), (-1.0, 0.0, 0.2, 0.25)])
    p = load_pack(str(tmp_path), diameter=5.0)
    assert list(p.z) == [3.0, 0.2]
    assert list(p.d) == [0.4, 0.25]
    assert list(p.names) == ["B1-G1-I1", "B1-G1-I2"]


def test_runinfo_geometry_wins_over_diameter_argument(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    (tmp_path / "RunInfo.json").write_text(json.dumps({
        "version": "1.4-fl", "container": {"type": "Cylinder", "inner_diameter": 2.5,
                                           "height": 10.0, "floor_z": 0.0}}))
    p = load_pack(str(tmp_path / "Results.dat"), diameter=9.0)
    assert (p.container.radius, p.container.height, p.container.source) == (1.25, 10.0, "runinfo")


def test_box_runinfo_gives_box_size(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    (tmp_path / "RunInfo.json").write_text(json.dumps(
        {"container": {"type": "Box", "size": [3, 4, 5], "floor_z": 0.0}}))
    p = load_pack(str(tmp_path))
    assert (p.container.type, p.container.size) == ("Box", (3.0, 4.0, 5.0))


def test_explicit_diameter_is_halved_to_radius(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    p = load_pack(str(tmp_path), diameter=2.5)
    assert (p.container.radius, p.container.source) == (1.25, "given")


def test_inferred_radius_is_the_wall_reach_not_the_centre_radius(tmp_path):
    # Ring spheres reach exactly R = 2 (centre at 1.75, d = 0.5); centre radius would give 1.75.
    write_results(tmp_path, ring_pack())
    p = load_pack(str(tmp_path))
    assert p.container.source == "inferred"
    assert p.container.radius == pytest.approx(2.0, abs=1e-9)


def test_inference_ignores_an_escaped_grain():
    # One grain far outside and below the floor must not move the radius.
    rows = ring_pack() + [(25.0, 3.0, -15.0, 0.5)]
    x, y, z, d = (np.array(c, float) for c in zip(*rows))
    assert infer_container(x, y, z, d).radius == pytest.approx(2.0, abs=1e-9)


def test_drop_outside_removes_escaped_grain_only(tmp_path):
    rows = ring_pack() + [(25.0, 3.0, -15.0, 0.5)]
    write_results(tmp_path, rows)
    p = load_pack(str(tmp_path), diameter=4.0, drop_outside=True)
    assert len(p) == len(rows) - 1
    assert p.z.min() > 0


def test_bom_and_crlf_results_file_reads(tmp_path):
    path = tmp_path / "Results.dat"
    path.write_bytes(b"\xef\xbb\xbf" + HEADER.replace("\n", "\r\n").encode()
                     + b"B2-G3-I4 0 0 1 0 0 0 0.5 0.5 0.5 1 1 1 0\r\n")
    p = load_pack(str(path), diameter=2.0)
    assert (p.names[0], p.d[0]) == ("B2-G3-I4", 0.5)


@pytest.mark.parametrize("name, parts", [("B1-G1-I1", (1, 1, 1)), ("B2-G13-I456", (2, 13, 456))])
def test_parse_name_splits_bed_group_index(name, parts):
    assert parse_name(name) == parts


def test_parse_name_rejects_other_names():
    with pytest.raises(ValueError):
        parse_name("Grain1")


# --- containers: explicit routes, parameter file, inference refuses a box (item 1) -------
def box_lattice():
    # Simple cubic, d = 1, in a 4 x 4 box centred on the origin: centres at +-0.5, +-1.5,
    # layers at z = 0.5 .. 3.5. Spheres touch the walls and the floor; slab 0..4 holds four
    # whole lattice periods, so the fraction is pi/6 exactly.
    g = np.array([-1.5, -0.5, 0.5, 1.5])
    return [(x, y, z, 1.0) for x in g for y in g for z in (0.5, 1.5, 2.5, 3.5)]


PI6 = 0.5235987755982988


def write_params(folder, kind, scale, auto):
    path = folder / "Parameters.txt"
    path.write_text(f"- Container Parameters\nContainer Type = {kind}\n"
                    f"Container Scale = [{scale[0]} {scale[1]} {scale[2]}]\n"
                    f"Modify Scale Automatically = {auto}\n")
    return str(path)


def test_box_given_explicitly_gives_pi_over_6(tmp_path):
    write_results(tmp_path, box_lattice())
    p = load_pack(str(tmp_path), container="box", size=(4, 4))
    assert dn.packing_fraction(p, 0.0, 4.0) == pytest.approx(PI6, abs=1e-12)


def test_box_from_parameter_file_gives_pi_over_6(tmp_path):
    # Unity scale is (x, up, z): [4 6 4] is a 4 x 4 footprint.
    write_results(tmp_path, box_lattice())
    p = load_pack(str(tmp_path), params=write_params(tmp_path, "Box", (4, 6, 4), "False"))
    assert (p.container.type, p.container.source) == ("Box", "params")
    assert dn.packing_fraction(p, 0.0, 4.0) == pytest.approx(PI6, abs=1e-12)


def test_box_from_cli_gives_pi_over_6(tmp_path, capsys):
    write_results(tmp_path, box_lattice())
    assert dn.main([str(tmp_path), "--container", "box", "--size", "4", "4", "--top", "4",
                    "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["whole"]["fraction"] == pytest.approx(PI6, abs=1e-12)


def test_box_from_runinfo_gives_pi_over_6(tmp_path):
    write_results(tmp_path, box_lattice())
    (tmp_path / "RunInfo.json").write_text(json.dumps(
        {"container": {"type": "Box", "size": [4, 4, 6], "floor_z": 0.0}}))
    p = load_pack(str(tmp_path))
    assert dn.packing_fraction(p, 0.0, 4.0) == pytest.approx(PI6, abs=1e-12)


def test_inference_refuses_a_square_footprint(tmp_path):
    write_results(tmp_path, box_lattice())
    with pytest.raises(ValueError, match="square"):
        load_pack(str(tmp_path))


def test_auto_scaled_parameter_file_falls_back_to_inference_and_says_so(tmp_path):
    # Modify Scale Automatically = True: the scale is not final -> not used -> inference,
    # which refuses the square footprint.
    write_results(tmp_path, box_lattice())
    with pytest.raises(ValueError, match="square"):
        load_pack(str(tmp_path), params=write_params(tmp_path, "Box", (4, 6, 4), "True"))
    write_results(tmp_path, ring_pack())
    p = load_pack(str(tmp_path), params=write_params(tmp_path, "Cylinder", (9, 6, 9), "True"),
                  quiet=True)
    assert p.container.source == "inferred"
    assert any("Modify Scale Automatically" in n for n in p.notes)


def test_cylinder_from_parameter_file_uses_scale_x_as_diameter(tmp_path):
    write_results(tmp_path, ring_pack())
    p = load_pack(str(tmp_path), params=write_params(tmp_path, "Cylinder", (4, 6, 4), "False"))
    assert (p.container.radius, p.container.source) == (2.0, "params")


def test_inferred_container_is_announced_in_one_line(tmp_path, capsys):
    write_results(tmp_path, ring_pack())
    load_pack(str(tmp_path))
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "inferred as a cylinder of radius 2" in err[0]


# --- bad input (items 4 and 5) ------------------------------------------------------------
def test_nan_diameter_is_rejected_with_its_line(tmp_path):
    path = tmp_path / "Results.dat"
    path.write_text(HEADER + "B1-G1-I1 0 0 1 0 0 0 0.5 0.5 0.5 1 1 1 0\n"
                    "B1-G1-I2 0 0 2 0 0 0 NaN 0.5 0.5 1 1 1 0\n")
    with pytest.raises(ValueError, match="line 3.*ScaleX"):
        load_pack(str(path), diameter=2.0)


def test_truncated_last_line_is_rejected(tmp_path):
    path = tmp_path / "Results.dat"
    path.write_text(HEADER + "B1-G1-I1 0 0 1 0 0 0 0.5 0.5 0.5 1 1 1 0\nB1-G1-I2 0 0\n")
    with pytest.raises(ValueError, match="line 3"):
        load_pack(str(path), diameter=2.0)


def test_header_only_file_is_rejected(tmp_path):
    path = tmp_path / "Results.dat"
    path.write_text(HEADER)
    with pytest.raises(ValueError, match="no grains"):
        load_pack(str(path))


def test_non_spheres_are_refused_unless_allowed(tmp_path):
    path = tmp_path / "Results.dat"
    path.write_text(HEADER + "B1-G1-I1 0 0 1 0 0 0 1 2 4 1 1 1 0\n")
    with pytest.raises(ValueError, match="not spheres"):
        load_pack(str(path), diameter=10.0)
    p = load_pack(str(path), diameter=10.0, allow_nonspheres=True)
    # equal-volume sphere of a 1 x 2 x 4 ellipsoid: d = (1 * 2 * 4)^(1/3) = 2
    assert p.d[0] == pytest.approx(2.0, abs=1e-12)
    assert any("non-spherical" in n for n in p.notes)


# --- inference and escape details (item 8) ------------------------------------------------
def test_inference_drops_a_cluster_of_escaped_grains():
    # Three grains reaching 3.0 near the floor (more than 25 % past the outer grains at 2.0)
    # are escapees; with them kept the median of the top 5 reaches would be 3.0.
    rows = ring_pack() + [(2.75 * np.cos(a), 2.75 * np.sin(a), 0.25, 0.5) for a in (0.3, 2.3, 4.3)]
    x, y, z, d = (np.array(c, float) for c in zip(*rows))
    assert infer_container(x, y, z, d).radius == pytest.approx(2.0, abs=1e-9)


def test_inference_uses_the_lowest_quarter_where_grains_do_not_flare():
    # Eight ring layers, d = 0.5, top 4: layers 0 and 1 (z < 1) reach 2.0, layer k >= 2 reaches
    # 2.0 + 0.03 k (as in 1.3 packs, which flare upward). Lowest quarter -> 2.0; all heights
    # -> 2.21.
    rows = []
    for k in range(8):
        reach = 2.0 if k < 2 else 2.0 + 0.03 * k
        for i in range(40):
            t = 2 * np.pi * (i + 0.5 * k) / 40
            rows.append(((reach - 0.25) * np.cos(t), (reach - 0.25) * np.sin(t), 0.25 + 0.5 * k, 0.5))
    x, y, z, d = (np.array(c, float) for c in zip(*rows))
    assert infer_container(x, y, z, d).radius == pytest.approx(2.0, abs=1e-9)


def test_outside_allows_five_percent_of_the_radius_past_the_wall():
    # Radius 2: allowance = grain radius 0.1 + 0.05 * 2 = 0.2, so a centre at 2.16 is inside,
    # one at 2.25 is outside.
    x = np.array([2.16, 2.25])
    pack = Pack(np.array(["B1-G1-I1", "B1-G1-I2"]), x, np.zeros(2), np.ones(2), np.full(2, 0.2),
                Container("Cylinder", 2.0))
    assert list(pack.outside()) == [False, True]


def test_elliptical_cylinder_in_run_info_is_refused():
    # the program writes inner_diameter null when the container's two widths differ
    info = {"container": {"type": "Cylinder", "inner_diameter": None, "inner_diameters": [8.0, 4.0],
                          "height": 20.0, "floor_z": 0.0}}
    with pytest.raises(ValueError, match="elliptical"):
        container_from_run_info(info)


# --- RunInfo.json warnings and nulls (release review A3, A5, A8) ------------------------------
CYL = {"type": "Cylinder", "inner_diameter": 4.0, "inner_diameters": [4.0, 4.0], "height": 10.0,
       "floor_z": 0.0}


def write_info(folder, **fields):
    info = {"version": "1.4-fl", "container": dict(CYL), "requested_grains": 10, "saved_grains": 10,
            "lost_grains": 0, "lost": {"wall": 0, "floor": 0, "top": 0, "unknown": 0},
            "overfilled": False, "settled": True}
    info.update(fields)
    (folder / "RunInfo.json").write_text(json.dumps(info))


def test_clean_run_info_adds_no_note(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    write_info(tmp_path)
    assert load_pack(str(tmp_path)).notes == []


def test_overfilled_unsettled_and_lost_grains_are_noted(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    write_info(tmp_path, overfilled=True, settled=False, requested_grains=13, lost_grains=3,
               lost={"wall": 0, "floor": 2, "top": 1, "unknown": 0})
    notes = load_pack(str(tmp_path)).notes
    assert len(notes) == 3
    assert any("overfilled" in n and "top of the pack" in n for n in notes)
    assert any("settled is false" in n for n in notes)
    assert any("3 grains of 13 requested were lost" in n and "floor 2, top 1" in n for n in notes)


def test_density_cli_prints_the_notes_and_puts_them_in_json(tmp_path, capsys):
    write_results(tmp_path, [(0, 0, 0.5, 1.0), (0, 0, 1.5, 1.0)])
    write_info(tmp_path, overfilled=True, settled=False, lost_grains=2)
    assert dn.main([str(tmp_path), "--top", "2"]) == 0
    out = capsys.readouterr().out
    assert "note: RunInfo.json: overfilled" in out and "note: RunInfo.json: settled is false" in out
    assert dn.main([str(tmp_path), "--top", "2", "--json"]) == 0
    notes = json.loads(capsys.readouterr().out)["notes"]
    assert sum(n.startswith("RunInfo.json: ") for n in notes) == 3


def test_poured_pack_says_its_run_info_describes_the_final_save(tmp_path):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    (tmp_path / "Results.dat").rename(tmp_path / "Results_poured.dat")
    write_info(tmp_path)
    notes = load_pack(str(tmp_path / "Results_poured.dat")).notes
    assert len(notes) == 1 and "poured pack" in notes[0] and "final save" in notes[0]


@pytest.mark.parametrize("container, field", [
    ({**CYL, "floor_z": None}, "floor_z"),
    ({"type": "Box", "size": [3, None, 5], "floor_z": 0.0}, "size[1]"),
    ({"type": "Box", "size": [3, 4, 5], "floor_z": None}, "floor_z"),
    ({**CYL, "inner_diameter": None, "inner_diameters": [None, None]}, "inner_diameter"),
])
def test_null_in_run_info_is_a_value_error_naming_the_field(tmp_path, container, field):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    write_info(tmp_path, container=container)
    with pytest.raises(ValueError, match=field.replace("[", r"\[").replace("]", r"\]")):
        load_pack(str(tmp_path))


def test_null_in_run_info_is_an_error_line_from_the_density_cli(tmp_path, capsys):
    write_results(tmp_path, [(0, 0, 0.5, 1.0)])
    write_info(tmp_path, container={**CYL, "floor_z": None})
    with pytest.raises(SystemExit) as exc:
        dn.main([str(tmp_path)])
    assert exc.value.code == 2
    err = capsys.readouterr().err
    assert "floor_z is null" in err and "Traceback" not in err
