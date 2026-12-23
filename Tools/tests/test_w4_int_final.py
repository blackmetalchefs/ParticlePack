"""Final pre-release fixes (docs/FANG_LAB_SPEC.md sections 2, 3, 5, 9.1 to 9.3): the collider, volume
and friction of Sphere groups with a Scale, Realistic and DeformedCube Parameters checked at start,
the new start-up refusals, the spawn search above a pack that stands above the rim, Max Run Time while
the shapes are built, shape-file checks, the inner radius of polyhedra with coplanar points, control
characters in ERROR lines, and grains hidden by Disappear At Bottom.

Every grain here has PSD diameter 1 (the Mono PSD), Density 4500 (the template's) unless a test sets
another, Fixed Delta Time 0.01 and Cohesion Range 0.02 (the defaults).
"""
import json
import math
import os
import time

import numpy as np
import pytest

from particula import density
from particula import results
from particula.params import Params
from particula.runner import run

MONO = {"Mono": [(1.0, 1.0)]}
SPHERE_VOLUME = math.pi / 6          # volume of the sphere of diameter 1


def small(kv, specs=None):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Container Scale": [6, 10, 6], "Settle Max Time": 0, **kv})
    return groups(p, specs) if specs else p


def groups(p, specs, bed=1):
    """Bed `bed` gets one grain group per spec, each a copy of Bed 1 Grain 1 with the spec's keys,
    equal proportions unless a spec sets its own."""
    base = [(key[len("Bed 1 Grain 1 "):], value) for _, key, value in list(p.items()) if key.startswith("Bed 1 Grain 1 ")]
    for k, spec in enumerate(specs, start=1):
        for name, value in base:
            p.set(f"Bed {bed} Grain {k} {name}", value)
        p.set(f"Bed {bed} Grain {k} Proportion", 1.0 / len(specs))
        for name, value in spec.items():
            p.set(f"Bed {bed} Grain {k} {name}", value)
    return p.update({f"Bed {bed} Number of Grains": len(specs)})


def write(folder, files):
    for name, text in (files or {}).items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(text if isinstance(text, bytes) else text.encode())


def refused(exe, folder, p, files=None, code=2):
    """Run p in `folder` with a file already in the save folder; the run must end with `code` and leave
    that file alone (every check is made before the save folder is touched). Returns the message."""
    write(folder, {"Output1/keep.txt": "keep", **(files or {})})
    r = run(exe, p, folder, psd=MONO, timeout=300, seed=1)
    assert r.exit_code == code, r.log_text()[-1500:]
    assert os.path.exists(os.path.join(folder, "Output1", "keep.txt")), "the save folder was emptied"
    err = r.events("ERROR")
    assert err and "msg" in err[0], r.log_text()[-1500:]
    refused.log = r.log_text()
    return err[0]["msg"]


def rows_by_group(r):
    df = results.read_results(r.results_path)
    return {g: df[df["Name"].str.startswith(g + "-")] for g in ("B1-G1", "B1-G2")}


# --------------------------------------------------------------------------- Sphere groups with a Scale

@pytest.mark.parametrize("order", ["stretched_first", "round_first"])
def test_each_sphere_group_collides_with_its_own_scale(exe, tmp_path, order):
    """Every Sphere group shares one prefab, which holds a SphereCollider and a MeshCollider; each grain
    now gets the colliders of its own group's Scale (Grain.createGrain). Results.dat Volume is the volume
    of what the engine collides (GrainOperations.TrueVolume), so it shows which collider a grain has:
    - the round group (Scale 1 1 1): the exact sphere, 4/3 pi 0.5^3 = pi/6 = 0.5235988;
    - the stretched group (Scale 1 1 1.6): the mesh, 1.6 x the drawn sphere mesh's volume, which is
      2.2 % below the sphere's (spec 9.3): between 0.97 x 1.6 pi/6 = 0.8126 and 1.6 pi/6 = 0.8378.
    Before, the last group built set the prefab for all: stretched first, then round, made the
    stretched grains exact spheres of the largest axis, 1.6^3 pi/6 = 2.145 (the reviewer's 2.145);
    round first, then stretched, gave the round grains the mesh, 0.512."""
    stretched, round_ = {"Scale": [1, 1, 1.6]}, {"Scale": [1, 1, 1]}
    specs = [stretched, round_] if order == "stretched_first" else [round_, stretched]
    r = run(exe, small({"Grain Count Goal": 12}, specs), str(tmp_path), psd=MONO, timeout=300, seed=2)
    assert r.exit_code == 0, r.log_text()[-1500:]
    by = rows_by_group(r)
    s_name, r_name = ("B1-G1", "B1-G2") if order == "stretched_first" else ("B1-G2", "B1-G1")
    assert len(by[s_name]) == 6 and len(by[r_name]) == 6
    assert np.allclose(by[r_name]["Volume"], SPHERE_VOLUME, rtol=1e-5)
    vs = by[s_name]["Volume"].to_numpy(float)
    assert np.all(vs > 0.97 * 1.6 * SPHERE_VOLUME) and np.all(vs < 1.6 * SPHERE_VOLUME)
    assert np.allclose(by[s_name]["Mass"], 4500 * vs, rtol=1e-5)


def test_a_sphere_with_three_equal_axes_is_round(exe, tmp_path):
    """Scale 2 2 2 is a sphere of diameter 2: the SphereCollider, Volume 4/3 pi 1^3 = 4.18879, and
    rolling resistance (no start-up line saying the group gets none). Before, any Scale other than
    1 1 1 got the mesh (Volume 2^3 x the mesh's 0.5123 = 4.0987) and the line 'acts on Sphere grains of
    uniform scale only ... Scale [2 2 2] gets none'."""
    r = run(exe, small({"Grain Count Goal": 5, "Rolling Resistance": 0.1, "Bed 1 Grain 1 Scale": [2, 2, 2],
                        "Container Scale": [10, 10, 10]}), str(tmp_path), psd=MONO, timeout=300, seed=2)
    assert r.exit_code == 0, r.log_text()[-1500:]
    df = results.read_results(r.results_path)
    assert np.allclose(df["Volume"], 4 / 3 * math.pi, rtol=1e-5)
    assert "gets none" not in r.log_text()


def test_friction_reaches_a_stretched_sphere(exe, tmp_path):
    """A stretched Sphere collides with its MeshCollider; the group's friction was set only on the
    first collider, the disabled SphereCollider, so friction 0 and 0.9 gave byte-identical packs. Now
    every collider gets the material: the same seed with grain friction 0 and 0.9 (the container's
    kept at the template's 0.5) gives different packs, and the frictionless one is the denser (grains that cannot resist sliding
    pack closer; a random pack of frictionless spheres reaches about 0.64, frictional ones about
    0.55 to 0.6)."""
    frac = {}
    for mu in (0.0, 0.9):
        kv = {"Grain Count Goal": 80, "Container Scale": [5, 14, 5], "Settle Max Time": 15, "Tap Count": 1,
              "Bed 1 Grain 1 Scale": [1, 1, 1.6], "Bed 1 Grain 1 Dynamic Friction": mu, "Bed 1 Grain 1 Static Friction": mu}
        r = run(exe, small(kv), str(tmp_path / f"mu{mu}"), psd=MONO, timeout=600, seed=4)
        assert r.exit_code == 0, r.log_text()[-1500:]
        frac[mu] = (open(r.results_path).read(), json.load(open(r.run_info_path))["final_fraction"])
    assert frac[0.0][0] != frac[0.9][0]
    assert frac[0.0][1] > frac[0.9][1]


# --------------------------------------------------------------------------- Realistic and DeformedCube Parameters

GOOD = "Amplitude = .05, Frequency = 1, Lacunarity = 2, OctaveCount = 6, Persistence = .5, ResizeType = ByVolume"


@pytest.mark.parametrize("typ", ["Realistic", "DeformedCube"])
@pytest.mark.parametrize("name,parameters,expect", [
    ("unknown", GOOD + ", Corners = 7", "unknown setting 'Corners'"),
    ("missing", GOOD.replace(", ResizeType = ByVolume", ""), "missing setting 'ResizeType'"),
    ("blank", GOOD + ",", "a blank setting"),
    ("twice", GOOD + ", Amplitude = 0.1", "'Amplitude' is given twice"),
    ("badvalue", GOOD.replace("ByVolume", "ByMass"), "ResizeType"),
    ("badseed", GOOD + ", Seed = x", "Seed"),
])
def test_bad_realistic_parameters_are_refused_at_start(exe, tmp_path, typ, name, parameters, expect):
    """A Realistic or DeformedCube Parameters string is checked when the group is built, before the save
    folder is touched: exit 2 naming the group and the setting, the save folder left alone. Before, it
    was read when the first grain was made, after the folder was emptied, and 'Corners = 7' (a seventh
    part) gave "missing key 'Seed'"."""
    msg = refused(exe, str(tmp_path), small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": typ, "Bed 1 Grain 1 Parameters": parameters}))
    assert msg.startswith("Bed 1 Grain 1 Parameters: ")
    assert expect in msg


def test_a_bad_realistic_group_in_bed_2_stops_before_bed_1(exe, tmp_path):
    """The same check for a group of bed 2: before, bed 1 was deposited first and the run failed when
    bed 2's first grain was made, with the save folder already emptied."""
    p = small({"Grain Count Goal": 6, "Number of Beds": 2, "Bed 1 Proportion": 0.5})
    for _, key, value in list(p.items()):
        if key.startswith("Bed 1 ") and not key.startswith("Bed 1 Grain"):
            p.set("Bed 2 " + key[len("Bed 1 "):], value)
        elif key.startswith("Bed 1 Grain 1 "):
            p.set("Bed 2 Grain 1 " + key[len("Bed 1 Grain 1 "):], value)
    p.update({"Bed 2 Grain 1 Type": "Realistic", "Bed 2 Grain 1 Parameters": GOOD + ", Corners = 7"})
    msg = refused(exe, str(tmp_path), p)
    assert msg.startswith("Bed 2 Grain 1 Parameters: unknown setting 'Corners'")
    assert "PARTICULA PHASE name=deposit" not in refused.log


# --------------------------------------------------------------------------- Scale and Density

@pytest.mark.parametrize("typ,scale", [("Polyhedron", [0, 1, 1]), ("Clump", [0, 0, 0]), ("Sphere", [-1, 1, 1]),
                                       ("Cube", [1, 1, 0]), ("Realistic", [1, -2, 1])])
def test_a_scale_axis_of_zero_or_less_is_refused(exe, tmp_path, typ, scale):
    """A grain needs a size: every Scale axis must be above 0, for every type (exit 2 at start). Before,
    Polyhedron 0 1 1, Clump 0 0 0 and negative axes were accepted."""
    kv = {"Grain Count Goal": 3, "Bed 1 Grain 1 Type": typ, "Bed 1 Grain 1 Scale": scale}
    if typ in ("Polyhedron", "Clump"):
        kv["Bed 1 Grain 1 Parameters"] = ""              # the template's string is a Realistic one
    msg = refused(exe, str(tmp_path), small(kv))
    assert "Bed 1 Grain 1 Scale" in msg and "every axis must be above 0" in msg


@pytest.mark.parametrize("value", [0, -5])
def test_a_density_of_zero_or_less_is_refused(exe, tmp_path, value):
    """Density 0 or less gives grains of no or negative mass; before, it skipped the cohesion check and
    ran (heights of 57,616, Mass 0). Now exit 2 at start."""
    msg = refused(exe, str(tmp_path), small({"Grain Count Goal": 3, "Bed 1 Grain 1 Density": value}))
    assert "Bed 1 Grain 1 Density" in msg and "must be above 0" in msg


# --------------------------------------------------------------------------- cohesion limits

def ratio(cohesion, volume, rho=4500.0, dt=0.01, rng=0.02):
    """(C R*/m) dt^2 / delta with R* = R / 2, R the equal-volume radius, m = rho V (spec 9.1)."""
    radius = (3 * volume / (4 * math.pi)) ** (1 / 3)
    return cohesion * (radius / 2) / (rho * volume) * dt * dt / rng


def test_a_group_with_no_grains_does_not_bring_in_the_bounce_limit(exe, tmp_path):
    """Group 2 at Proportion 0 with Bounciness 0.3 makes no grain, so the limit stays 0.5 (spheres, no
    bounce). Cohesion 1e5 on spheres of d = 1: ratio = 1e5 x 0.25 / (4500 pi/6) x 1e-4 / 0.02 = 0.05305,
    above the bouncy limit 0.005 (before: refused, the reviewer's 0.053 against 0.005) and below 0.5."""
    p = small({"Grain Count Goal": 6, "Cohesion": 1e5},
              [{"Proportion": 1}, {"Proportion": 0, "Bounciness": 0.3}])
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    assert ratio(1e5, SPHERE_VOLUME) == pytest.approx(0.053052, rel=1e-4)
    assert info["cohesion_step_ratio"] == pytest.approx(ratio(1e5, SPHERE_VOLUME), rel=1e-4)
    assert info["cohesion_step_limit"] == 0.5


@pytest.mark.parametrize("typ", ["Realistic", "DeformedCube"])
def test_cohesion_with_a_grain_resized_by_radius_is_refused(exe, tmp_path, typ):
    """ResizeType ByRadiusIn or ByRadiusOut gives a volume known only once the grain is made, so the
    cohesion step ratio cannot be held to its limit: exit 2 with Cohesion above 0. Before, the ratio
    used the prefab mesh's volume and passed (RunInfo 0.486 where the grains' true ratio was 0.75 to
    1.09)."""
    par = GOOD.replace("ByVolume", "ByRadiusIn")
    msg = refused(exe, str(tmp_path), small({"Grain Count Goal": 3, "Cohesion": 100, "Bed 1 Grain 1 Type": typ,
                                             "Bed 1 Grain 1 Parameters": par}))
    assert "ResizeType = ByRadiusIn" in msg and "Cohesion" in msg


def test_a_deformed_cube_resized_by_volume_has_the_ratio_of_its_true_volume(exe, tmp_path):
    """A DeformedCube with ResizeType = ByVolume is resized to the sphere of diameter 1 when made
    (Results.dat Volume pi/6, checked here to 0.5 %), so its cohesion step ratio is that of volume pi/6:
    0.05305 at Cohesion 1e5, as for a sphere. Before, the ratio took the prefab cube mesh's volume, 1:
    1e5 x 0.6204 / 2 / 4500 x 0.005 = 0.0345, 1.54 x too low. Settle Max Time 1: a grain made in the
    step of the save has not been reshaped yet (its Start has not run) and has the prefab's volume."""
    r = run(exe, small({"Grain Count Goal": 6, "Cohesion": 1e5, "Settle Max Time": 1, "Bed 1 Grain 1 Type": "DeformedCube",
                        "Bed 1 Grain 1 Parameters": GOOD}), str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    df = results.read_results(r.results_path)
    assert np.allclose(df["Volume"], SPHERE_VOLUME, rtol=5e-3)
    info = json.load(open(r.run_info_path))
    assert info["cohesion_step_ratio"] == pytest.approx(ratio(1e5, SPHERE_VOLUME), rel=1e-4)


@pytest.mark.parametrize("contact,agitation", [
    ({"Rolling Resistance": 0.1}, {"Tap Count": 2}),
    ({"Cohesion": 100}, {"Shake Transversely": True}),
    ({"Rolling Resistance": 0.1}, {"Shake After Deposition": True, "Shake Duration": 1}),
])
def test_contact_physics_with_a_cemented_bed_and_agitation_is_refused(exe, tmp_path, contact, agitation):
    """A cemented bed is moved with the container by its pose; the contact physics sees it at rest, so
    rolling resistance and cohesion against it act on the wrong relative motion (the reviewer's wz
    -0.713 where 0 is right). Rolling Resistance or Cohesion above 0 with a cemented bed (any but the
    last, which never cements) and any tapping or shaking is exit 2."""
    p = small({"Grain Count Goal": 6, "Number of Beds": 2, "Bed 1 Proportion": 0.5, "Bed 1 Cement After Deposition": True,
               **contact, **agitation})
    for _, key, value in list(p.items()):
        if key.startswith("Bed 1 ") and not key.startswith("Bed 1 Grain"):
            p.set("Bed 2 " + key[len("Bed 1 "):], value)
        elif key.startswith("Bed 1 Grain 1 "):
            p.set("Bed 2 Grain 1 " + key[len("Bed 1 Grain 1 "):], value)
    p.set("Bed 2 Cement After Deposition", False)
    msg = refused(exe, str(tmp_path), p)
    assert msg.startswith("Bed 1 Cement After Deposition = True with ")


# --------------------------------------------------------------------------- spawn search above a tall pack

def clump_overlaps(folder):
    """Deepest overlap between member spheres of different clumps, from Results.dat and Shapes.json."""
    from scipy.spatial import cKDTree
    doc = json.load(open(os.path.join(folder, "Shapes.json")))
    lines = open(os.path.join(folder, "Results.dat")).read().split("\n")
    head = lines[0].split()
    table = [dict(zip(head, ln.split())) for ln in lines[1:] if ln.strip()]
    shape = {s["id"]: s for s in doc["shapes"]}
    which = dict((n, i) for n, i in doc["grains"])

    def euler(a):
        cx, sx, cy, sy, cz, sz = [f(math.radians(v)) for v in a for f in (math.cos, math.sin)]
        rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
        ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
        rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
        return ry @ rx @ rz
    pts, rad, grain = [], [], []
    for i, t in enumerate(table):
        g = lambda k: float(t[k])
        p0 = np.array([g("PositionX"), g("PositionZ"), g("PositionY")])          # Unity axes
        m = euler((g("RotationEu1"), g("RotationEu3"), g("RotationEu2")))
        for q in shape[which[t["Name"]]]["spheres"]:
            pts.append(p0 + m @ (np.array(q[:3]) * g("ScaleX")))
            rad.append(q[3] * g("ScaleX"))
            grain.append(i)
    pts, rad, grain = np.array(pts), np.array(rad), np.array(grain)
    deepest = 0.0
    for a, b in cKDTree(pts).query_pairs(2 * rad.max()):
        if grain[a] != grain[b]:
            deepest = max(deepest, rad[a] + rad[b] - float(np.linalg.norm(pts[a] - pts[b])))
    return deepest


def test_clumps_are_made_above_a_pack_that_stands_above_the_rim(exe, tmp_path):
    """300 three-sphere clumps (d = 1) in a cylinder 3 wide and 2 high: the pack soon stands far above
    the rim (kept by the wall continued above it). The spawn search for a Polyhedron or Clump grain was
    capped at 4 x 5 + 2 x the search width above the rim, so once the pack stood about 20 above it every
    place tried was inside the pack and after 1,001 tries the last one was used: grains made inside
    other grains (the reviewer's 419 pairs, final_fraction 0.68 against 0.34 in a tall container; on
    the build before the fix, members of different clumps overlapped by up to 0.58 here). Now the
    band tried is measured from the top of the pack, so no grain is made inside another: what is left
    is contact overlap in a pack still being rained on, below 0.2 (0.096 measured; member spheres have
    radius 0.3 to 0.5)."""
    kv = {"Container Scale": [3, 2, 3], "Grain Count Goal": 300, "Buffer Length": 0, "Settle Max Time": 20,
          "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": "Spheres = 3"}
    r = run(exe, small(kv), str(tmp_path), psd=MONO, timeout=600, seed=3)
    assert r.exit_code == 0, r.log_text()[-1500:]
    assert clump_overlaps(r.save_folder) < 0.2


@pytest.mark.parametrize("height,count", [(2, 40), (120, 300)])
def test_a_narrow_container_rained_on_fast_still_runs(exe, tmp_path, height, count):
    """A guard, not a fix (the build before passes it too): in a cylinder 1.9 wide the place a clump may
    be made is 0.4 across, and grains made 20 a second fill it as they fall, so the search often fails
    1,001 times with only falling grains near the last place. That place is still used, as in 1.3 (the
    grains move apart as they fall), not refused with exit 4, which is kept for a last place inside the
    pack. 40 clumps in a cylinder 2 high, and 300 in one 120 high (where clumps wedge across the column
    and the pack stands far above the rim)."""
    kv = {"Container Scale": [1.9, height, 1.9], "Grain Count Goal": count, "Buffer Length": 0, "Settle Max Time": 10,
          "Bed 1 Grain 1 Type": "Clump", "Bed 1 Grain 1 Parameters": "Spheres = 3"}
    r = run(exe, small(kv), str(tmp_path), psd=MONO, timeout=600, seed=3)
    assert r.exit_code == 0, r.log_text()[-1500:]
    assert json.load(open(r.run_info_path))["saved_grains"] == count


# --------------------------------------------------------------------------- Max Run Time and shape counts

def test_max_run_time_stops_a_slow_shape_library(exe, tmp_path):
    """200 clumps of 64 spheres with SizeRatio 0.05 take about 0.6 s each to integrate (129 s in all).
    The clock is now read before each shape: Max Run Time = 5 ends the run with exit 5 a shape after
    5 s of wall time (here well within 30 s, start-up included). Before, exit 5 came after 129.5 s."""
    p = small({"Grain Count Goal": 3, "Max Run Time": 5, "Bed 1 Grain 1 Type": "Clump",
               "Bed 1 Grain 1 Parameters": "Spheres = 64, SizeRatio = 0.05, Shapes = 200"})
    t0 = time.time()
    msg = refused(exe, str(tmp_path), p, code=5)
    assert time.time() - t0 < 30
    assert "Max Run Time" in msg and "while building the shapes" in msg


TETRA = "0,0,0\n1,0,0\n0,1,0\n0,0,1\n"


def test_at_most_200_shape_files(exe, tmp_path):
    """File = ... takes at most 200 names, as Shapes does (exit 2 at start); before, there was no cap."""
    p = small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": "Polyhedron",
               "Bed 1 Grain 1 Parameters": "File = " + ";".join(["s/a.txt"] * 201)})
    msg = refused(exe, str(tmp_path), p, files={"s/a.txt": TETRA})
    assert "201 files" in msg and "at most 200" in msg


# --------------------------------------------------------------------------- volume proportions with a Scale

def test_volume_proportions_use_the_volume_of_the_scaled_grain(exe, tmp_path):
    """Use Volume Proportion = True, two Polyhedron groups at 50 / 50 of volume, the second at Scale
    2 2 2 (8 x the volume per grain). Equal volumes take 8 x as many grains of the first group: of 90,
    90 x 8 / 9 = 80 and 90 / 9 = 10. Before, the group's volume per grain ignored its Scale: 45 and 45
    (the reviewer's 150 and 150)."""
    p = small({"Grain Count Goal": 90, "Use Volume Proportion": True, "Container Scale": [14, 14, 14],
               "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "Corners = 12"},
              [{"Proportion": 0.5}, {"Proportion": 0.5, "Scale": [2, 2, 2]}])
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=600, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    by = rows_by_group(r)
    assert (len(by["B1-G1"]), len(by["B1-G2"])) == (80, 10)


# --------------------------------------------------------------------------- shape files

def test_an_empty_field_in_a_shape_file_is_refused(exe, tmp_path):
    """'1,,2,3' has an empty field: before, the separators were merged and the line read as the point
    (1, 2, 3); now exit 2 naming the file and line 1."""
    p = small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "File = s/dec.txt"})
    msg = refused(exe, str(tmp_path), p, files={"s/dec.txt": "1,,2,3\n" + TETRA})
    assert "dec.txt line 1" in msg and "empty field" in msg


@pytest.mark.parametrize("name", ["NUL", "s/nul.txt", "s/COM1"])
def test_a_device_name_is_not_a_shape_file(exe, tmp_path, name):
    """NUL, CON, PRN, AUX, COM0 to COM9 and LPT0 to LPT9 (any case, any extension) are Windows devices:
    exit 2. Before, File = NUL opened the null device and failed with exit 4 (IOException)."""
    p = small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "File = " + name})
    msg = refused(exe, str(tmp_path), p)
    assert "device name" in msg


def test_a_binary_shape_file_gives_a_readable_error_line(exe, tmp_path):
    """A binary file's bytes 0 to 255 reach the message; every character below a space is now written
    as a space, so the ERROR line stays one line and parse_events finds code and msg (before, the line
    broke and the event had neither)."""
    p = small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "File = s/bin.txt"})
    msg = refused(exe, str(tmp_path), p, files={"s/bin.txt": bytes(range(256)) * 50})
    assert "bin.txt line" in msg
    assert all(ord(ch) >= 32 for ch in msg)


def rotated_cube(n, seed):
    """The surface points of an n x n x n grid on the unit cube, turned by a random rotation: each face
    holds n^2 coplanar points, so its hull triangles include slivers."""
    g = np.linspace(0, 1, n)
    pts = np.array([(x, y, z) for x in g for y in g for z in g if x in (0, 1) or y in (0, 1) or z in (0, 1)])
    q, _ = np.linalg.qr(np.random.default_rng(seed).normal(size=(3, 3)))
    return pts @ q.T


def test_the_inner_radius_of_a_cube_with_coplanar_points(exe, tmp_path):
    """A cube at unit size (volume pi/6) has edge (pi/6)^(1/3) = 0.80600 and inner radius (distance from
    its centre to the nearest face) half of it, 0.40300. Cubes whose faces hold a grid of coplanar
    points, turned to a general angle, gave inner_radius from -0.02 to -0.56 in Shapes.json: the hull
    of coplanar points has sliver triangles whose normals are noise. Faces of negligible area or
    angle are now skipped."""
    names = [f"s/c{n}_{k}.txt" for n in (3, 4, 5) for k in range(3)]
    files = {}
    for n in (3, 4, 5):
        for k in range(3):
            files[f"s/c{n}_{k}.txt"] = "\n".join(",".join(repr(float(c)) for c in pt) for pt in rotated_cube(n, 10 * n + k)) + "\n"
    write(str(tmp_path), files)
    p = small({"Grain Count Goal": len(names), "Container Scale": [10, 10, 10], "Bed 1 Grain 1 Type": "Polyhedron",
               "Bed 1 Grain 1 Parameters": "File = " + ";".join(names)})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    doc = json.load(open(os.path.join(r.save_folder, "Shapes.json")))
    inner = [s["inner_radius"] for s in doc["shapes"]]
    assert len(inner) == len(names)
    edge = (math.pi / 6) ** (1 / 3)
    assert edge / 2 == pytest.approx(0.40300, abs=5e-6)
    assert np.allclose(inner, edge / 2, atol=2e-3), inner


# --------------------------------------------------------------------------- Disappear At Bottom

def test_grains_hidden_at_the_bottom_are_not_saved_or_measured(exe, tmp_path):
    """Two groups of 30 spheres, the second with Disappear At Bottom = True: its grains that touch the
    floor are hidden. They have left the pack: Results.dat and Results_poured.dat hold only the other
    grains, saved_grains counts those, RunInfo.json has disappeared_grains, requested = saved + lost +
    disappeared, and the program's fraction is the Python whole-pack fraction of Results.dat (within
    3e-3, PackMeasure's header). Before, hidden grains were saved where they disappeared, piled through
    each other on the floor, and counted in the fraction (the reviewer's 1.569 for 120 clumps).
    Grains hidden while tapping leave after the poured save, so Results_poured.dat holds as many rows as
    its SAVED line's grains, and at least saved_grains (seed 1 with 8 taps: 46 against 45)."""
    p = small({"Grain Count Goal": 60, "Container Scale": [5, 10, 5], "Settle Max Time": 10, "Save Poured State": True,
               "Tap Count": 8}, [{}, {"Disappear At Bottom": True}])
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=600, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    gone = info["disappeared_grains"]
    assert gone >= 1
    assert info["requested_grains"] == info["saved_grains"] + info["lost_grains"] + gone
    df = results.read_results(r.results_path)
    assert len(df) == info["saved_grains"]
    poured_rows = len(results.read_results(r.poured_path))
    poured_line = [e for e in r.events("SAVED") if e.get("state") == "poured"][0]
    assert poured_rows == int(poured_line["grains"])
    assert poured_rows >= info["saved_grains"]
    saved = r.events("SAVED")[-1]
    assert int(saved["disappeared"]) == gone
    expect = density.whole_pack(results.load_pack(r.results_path)).fraction
    assert info["final_fraction"] == pytest.approx(expect, abs=3e-3)


# --------------------------------------------------------------------------- last minor round

def test_every_grain_disappearing_is_said_in_the_log(exe, tmp_path):
    """Every grain of the only group has Disappear At Bottom = True, so all of them disappear: exit 0,
    a header-only Results.dat, no MeshData.stl although Save Rock File = True, null fractions, nan in
    TapCurve.csv (spec 5), and one log line saying every grain disappeared. Before, nothing said so."""
    p = small({"Grain Count Goal": 10, "Container Scale": [4, 10, 4], "Settle Max Time": 3, "Tap Count": 1,
               "Save Rock File": True, "Bed 1 Grain 1 Disappear At Bottom": True})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    info = json.load(open(r.run_info_path))
    assert info["saved_grains"] == 0 and info["disappeared_grains"] == 10
    assert info["final_fraction"] is None
    assert not os.path.exists(os.path.join(r.save_folder, "MeshData.stl"))
    rows = open(os.path.join(r.save_folder, "TapCurve.csv")).read().split()
    assert rows[0] == "tap,height,fraction" and all(row.endswith(",nan,nan") for row in rows[1:])
    assert "Every grain disappeared at the bottom" in r.log_text()


def test_near_duplicate_corners_keep_the_inner_radius(exe, tmp_path):
    """The 8 corners of a cube and a copy of each moved by a Gauss of 1e-7 per axis, turned to a
    general angle (seed 1): the hull has faces with two corners about 1e-7 apart, whose angle at the
    first corner can be large while the face is a sliver. The inner radius
    is half the unit-size edge, 0.40300 (see the coplanar test); before, the sliver test looked at one
    corner's angle only and gave 0.0482. Now a face counts only when its doubled area is above 1e-4 x
    its longest edge squared."""
    rng = np.random.default_rng(1)
    corners = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    pts = np.vstack([corners, corners + rng.normal(size=corners.shape) * 1e-7]) @ q.T
    write(str(tmp_path), {"s/dup.txt": "\n".join(",".join(repr(float(c)) for c in pt) for pt in pts) + "\n"})
    p = small({"Grain Count Goal": 1, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "File = s/dup.txt"})
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    inner = json.load(open(os.path.join(r.save_folder, "Shapes.json")))["shapes"][0]["inner_radius"]
    assert inner == pytest.approx((math.pi / 6) ** (1 / 3) / 2, abs=2e-3)


def test_a_scale_equal_within_1e_6_is_round(exe, tmp_path):
    """Scale 1 1 1.0000005 (as a float, 1.00000048: 4.8e-7 of the largest axis) counts as three equal
    axes, as for a Clump and in results.sphere_diameters: the exact sphere, Volume pi/6 x 1.00000048,
    and rolling resistance (no 'gets none' line). Before, exact equality gave it the mesh (0.5123)."""
    r = run(exe, small({"Grain Count Goal": 5, "Rolling Resistance": 0.1, "Bed 1 Grain 1 Scale": [1, 1, 1.0000005]}),
            str(tmp_path), psd=MONO, timeout=300, seed=2)
    assert r.exit_code == 0, r.log_text()[-1500:]
    assert np.allclose(results.read_results(r.results_path)["Volume"], SPHERE_VOLUME, rtol=1e-5)
    assert "gets none" not in r.log_text()


def two_beds(kv):
    p = small({"Grain Count Goal": 6, "Number of Beds": 2, "Bed 1 Proportion": 0.5, "Bed 1 Cement After Deposition": True, **kv})
    for _, key, value in list(p.items()):
        if key.startswith("Bed 1 ") and not key.startswith("Bed 1 Grain"):
            p.set("Bed 2 " + key[len("Bed 1 "):], value)
        elif key.startswith("Bed 1 Grain 1 "):
            p.set("Bed 2 Grain 1 " + key[len("Bed 1 Grain 1 "):], value)
    p.set("Bed 2 Cement After Deposition", False)
    p.set("Bed 2 Disappear After Deposition", False)
    return p


@pytest.mark.parametrize("kv", [
    {"Rolling Resistance": 0.1, "Tap Count": 1, "Bed 1 Disappear After Deposition": True},
    {"Rolling Resistance": 0.1, "Shake Transversely": True, "Shaking Fraction": 0},
    {"Cohesion": 100, "Shake After Deposition": True, "Shake Duration": 1, "Shaking Fraction": 0},
])
def test_a_cemented_bed_that_cannot_be_moved_against_runs(exe, tmp_path, kv):
    """The cemented-bed refusal applies only where the fault can occur: a cemented bed hidden by
    Disappear After Deposition has no contacts, and a shake with Shaking Fraction 0 does not move the
    container. These ran on the build before the refusal and must run now (that build refused them)."""
    r = run(exe, two_beds(kv), str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]


@pytest.mark.parametrize("use_volume", [False, True])
def test_a_group_at_proportion_0_is_not_checked(exe, tmp_path, use_volume):
    """Group 2 at Proportion 0 makes no grains, so its Realistic Parameters (blank here), Scale 0 0 0 and
    Density 0 are not checked: exit 0 with the 6 grains of group 1, as on the build before this round's
    checks (which refused it). With Use Volume Proportion its zero volume does not turn the shares into
    NaN."""
    p = small({"Grain Count Goal": 6, "Use Volume Proportion": use_volume},
              [{"Proportion": 1}, {"Proportion": 0, "Type": "Realistic", "Parameters": "", "Scale": [0, 0, 0], "Density": 0}])
    r = run(exe, p, str(tmp_path), psd=MONO, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    by = rows_by_group(r)
    assert (len(by["B1-G1"]), len(by["B1-G2"])) == (6, 0)


def test_unicode_line_breaks_do_not_break_the_error_line(exe, tmp_path):
    """U+0085 (next line) and U+2028 (line separator) from a shape file reach the message; Python's
    splitlines() breaks a line at them. They and the other C1 characters and U+2029 are now written as
    spaces, so parse_events finds code and msg."""
    p = small({"Grain Count Goal": 3, "Bed 1 Grain 1 Type": "Polyhedron", "Bed 1 Grain 1 Parameters": "File = s/u.txt"})
    msg = refused(exe, str(tmp_path), p, files={"s/u.txt": "1,2,abc\u0085def\u2028\n" + TETRA})
    assert "u.txt line 1" in msg
    assert not any(ch in msg for ch in "\u0085\u2028\u2029")
