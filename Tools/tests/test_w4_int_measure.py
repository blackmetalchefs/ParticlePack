"""The program's packing fraction (PackMeasure: RunInfo poured_fraction and final_fraction, TapCurve.csv)
is the Python one (density.whole_pack over density.surface_height) for Sphere, Polyhedron and Clump packs
(docs/FANG_LAB_SPEC.md 9.2).

Both sides use one definition: the solid below the surface height (median over cells of side 2 x D43 of
each cell's highest true top: the highest corner, or member sphere top), inside the container; a grain
wholly inside counts its whole true volume; a polyhedron cut by the top only is clipped exactly by the
plane; any other cut grain is sampled (Python: a point lattice of 0.025 d; the program: 40 x 40
vertical columns through the grain). The volumes are the same ones (grainVolume, which the Volume column
writes). Measured on these packs (250 grains of d = 1, 4 taps, seed 3): agreement to 2e-6 on every type,
in a cylinder and a box (Sphere packs too; their definition did not change and test_density covers
them, so they are not repeated here). The sampled share is a small part of the fraction (grains cut by the wall of a
cylinder, a few at the top), so the tolerance is 5e-4. The definitions these replace (the equal-volume
sphere of each grain, and for clumps the core sphere's volume) are off by 1e-3 to 1e-1 on these packs
(out/snap: Polyhedron 1e-3 poured and 6e-3 final in the cylinder, 2e-2 and 4e-2 in the box; Clump about
0.1), so each case fails there.
"""
import csv
import json
import os

import pytest

from particula import density
from particula import results
from particula.params import Params
from particula.runner import run

CASES = {
    "poly": ("Polyhedron", "Corners = 10, Elongation = 1.5", "Cylinder"),
    "clump": ("Clump", "Spheres = 3, SizeRatio = 0.6, Spread = 1", "Cylinder"),
    "poly_box": ("Polyhedron", "Corners = 10, Elongation = 1.5", "Box"),
    "clump_box": ("Clump", "Spheres = 3, SizeRatio = 0.6, Spread = 1", "Box"),
}
TOL = 5e-4


@pytest.mark.parametrize("case", list(CASES))
def test_program_fraction_is_the_python_fraction(exe, tmp_path, case):
    typ, par, container = CASES[case]
    kv = {"Grain Count Goal": 250, "Modify Scale Automatically": False, "Container Type": container,
          "Container Scale": [6, 14, 6], "Save Rock File": False, "Bed 1 Grain 1 Type": typ,
          "Tap Count": 4, "Save Poured State": True}
    if par:
        kv["Bed 1 Grain 1 Parameters"] = par
    r = run(exe, Params.template().update(kv), str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=1200, seed=3)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    poured = results.load_pack(os.path.join(r.save_folder, "Results_poured.dat"))
    final = results.load_pack(r.results_path)
    py_poured = density.whole_pack(poured).fraction
    assert info["poured_fraction"] == pytest.approx(py_poured, abs=TOL)
    assert info["final_fraction"] == pytest.approx(density.whole_pack(final).fraction, abs=TOL)
    with open(os.path.join(r.save_folder, "TapCurve.csv")) as fh:
        rows = list(csv.DictReader(fh))
    assert float(rows[0]["fraction"]) == pytest.approx(py_poured, abs=TOL)
    # the surface height, both from the floor (measured: equal to 1e-6; out/snap: 0.03 to 0.5 low/high)
    assert float(rows[0]["height"]) == pytest.approx(density.surface_height(poured), abs=1e-3)
