"""Polyhedron shapes drawn from settings are bounded (ShapeLibrary.Build, Gauss2, MinHullShare).

The corners are spread on the unit sphere, so every corner is within 1 of the origin and the hull's
centroid is inside the sphere: no corner is farther than 2 from the centroid. A hull whose volume V is
at least 0.05 of the sphere's (4/3 pi; the rule the program applies, redrawing the point set otherwise)
is scaled to unit volume pi/6 by k = (pi/6 / V)^(1/3) <= (pi/6 / (0.05 x 4/3 pi))^(1/3) = 2.5^(1/3),
so the outer radius at unit size is at most 2 x 2.5^(1/3) = 2.714. Without the rule, slivers at
Corners = 4 reach 4.26, 4.56 and 6.15 for seeds 11, 18 and 6 (measured on the build before it, which
these seeds were picked from). The start-up line names the
library's longest shape (outer_radius_max), the same number Shapes.json gives.
"""
import json
import os

import pytest

from particula.params import Params
from particula.runner import run

BOUND = 2 * 2.5 ** (1 / 3)


@pytest.mark.parametrize("seed", [6, 11, 18])
def test_corners_4_shapes_are_bounded(exe, tmp_path, seed):
    p = Params.template().update({"Grain Count Goal": 3, "Modify Scale Automatically": False, "Container Scale": [60, 10, 60],
                                  "Save Rock File": False, "Settle Max Time": 0, "Bed 1 Grain 1 Type": "Polyhedron",
                                  "Bed 1 Grain 1 Parameters": "Corners = 4"})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(0.1, 1.0)]}, timeout=300, seed=seed)
    assert r.exit_code == 0, r.log_text()[-1500:]
    shapes = json.load(open(os.path.join(r.save_folder, "Shapes.json")))["shapes"]
    outer = max(s["outer_radius"] for s in shapes if s["type"] == "Polyhedron")
    assert outer <= BOUND, outer
    line = [ln for ln in r.log_text().splitlines() if ln.startswith("SHAPES group=B1-G1 type=Polyhedron shapes=50 ")]
    assert len(line) == 1, line
    logged = float(dict(kv.split("=", 1) for kv in line[0].split()[1:] if "=" in kv)["outer_radius_max"])
    assert logged == pytest.approx(outer, rel=1e-6)
