"""Read Particula output: Results.dat and RunInfo.json (docs/FANG_LAB_SPEC.md, section 5).

    from particula.results import load_pack
    pack = load_pack("Output1")                 # folder or path of Results.dat
    pack.x, pack.y, pack.z, pack.d              # numpy arrays, z is up, d = ScaleX
    pack.container                              # Container(type, radius, floor_z, height, source)

Container geometry comes from, in order:
1. RunInfo.json next to Results.dat (lab build, `source="runinfo"`);
2. explicit arguments: `container="cylinder", diameter=D` or `container="box", size=(X, Y)`
   (`source="given"`);
3. a parameter file, `params=path`: `Container Type` and `Container Scale`
   (`source="params"`). When `Modify Scale Automatically = True` the program rescales the
   container at run time, so the file's scale is not the final size: that is noted and the
   next route is used;
4. the grain positions (`source="inferred"`), cylinder only, see `infer_container`. The
   program's default container is a Box, so for 1.3 output give the container whenever
   you know it.

Notes (`pack.notes`) also report what RunInfo.json says about the run: an overfilled pack (grains
at rest above the rim: treat its top with care), a run that did not settle before saving, and
grains lost during the run. A poured pack (Results_poured.dat) is noted as such, with whether the
RunInfo.json beside it describes the final save (its phases hold a "save" phase) or, after a run
that stopped before its final save, the poured save itself.

Grains must be spheres (ScaleX = ScaleY = ScaleZ within 1e-6 relative). Pass
`allow_nonspheres=True` to treat other grains as spheres of equal volume.

Polyhedron and Clump grains (docs/FANG_LAB_SPEC.md, section 9.3): when Shapes.json lies beside
Results.dat it is read into `pack.shapes` (particula.shapes.ShapeSet), and `pack.shape_id` gives each
grain's shape (-1: none listed). Their `d` is the diameter of the sphere of equal volume and
`pack.volume` (the Volume column) their true volume; density.py uses their true shapes. Such grains
may have any scale; they are never refused as non-spheres.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

COLUMNS = ["Name", "PositionX", "PositionY", "PositionZ", "RotationEu1", "RotationEu2",
           "RotationEu3", "ScaleX", "ScaleY", "ScaleZ", "Mass", "Density", "Volume", "SurfaceArea"]


@dataclass
class Container:
    type: str = "Cylinder"            # "Cylinder" or "Box"
    radius: float | None = None       # inner radius (Cylinder)
    floor_z: float = 0.0
    height: float | None = None       # container height above the floor, if known
    size: tuple | None = None         # (x, y, z) for a Box
    center: tuple = (0.0, 0.0)        # axis position in x, y
    source: str = "given"             # "runinfo", "given", "params" or "inferred"

    @property
    def diameter(self) -> float | None:
        return None if self.radius is None else 2.0 * self.radius


@dataclass
class Pack:
    names: np.ndarray
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    d: np.ndarray                      # sphere diameter (ScaleX)
    container: Container
    table: pd.DataFrame = field(repr=False, default=None)
    run_info: dict | None = field(repr=False, default=None)
    path: str | None = None
    notes: list = field(default_factory=list)   # what was assumed while loading
    shapes: object = field(repr=False, default=None)      # particula.shapes.ShapeSet or None
    shape_id: np.ndarray | None = field(repr=False, default=None)   # per grain, -1 = no shape
    volume: np.ndarray | None = field(repr=False, default=None)     # Volume column (true volume)

    def __len__(self) -> int:
        return len(self.d)

    @property
    def r(self) -> np.ndarray:
        return self.d / 2.0

    def outside(self, tol: float | None = None) -> np.ndarray:
        """Grains whose centre is outside the container (escaped or lost grains).

        tol: allowed overshoot of the centre past a wall or the floor. Default: one radius of
        that grain, plus 5 % of the container radius (or half-width) at the side walls,
        because in 1.3 packs the upper grains reach a few % of the radius past the nominal
        wall. Escaped grains are usually many radii away.
        """
        c = self.container
        t = self.r if tol is None else np.full(len(self), float(tol))
        side = 0.0
        if tol is None:
            if c.type == "Cylinder" and c.radius is not None:
                side = 0.05 * c.radius
            elif c.type == "Box" and c.size is not None:
                side = 0.05 * min(c.size[0], c.size[1]) / 2
        bad = self.z < c.floor_z - t
        if c.type == "Cylinder" and c.radius is not None:
            rho = np.hypot(self.x - c.center[0], self.y - c.center[1])
            bad |= rho > c.radius + t + side
        elif c.type == "Box" and c.size is not None:
            bad |= np.abs(self.x - c.center[0]) > c.size[0] / 2 + t + side
            bad |= np.abs(self.y - c.center[1]) > c.size[1] / 2 + t + side
        return bad

    def subset(self, mask) -> "Pack":
        m = np.asarray(mask, bool)
        return Pack(self.names[m], self.x[m], self.y[m], self.z[m], self.d[m], self.container,
                    None if self.table is None else self.table[m].reset_index(drop=True),
                    self.run_info, self.path, list(self.notes), self.shapes,
                    None if self.shape_id is None else self.shape_id[m],
                    None if self.volume is None else self.volume[m])

    @property
    def shaped(self) -> np.ndarray:
        """Grains whose true shape is a Polyhedron or a Clump (from Shapes.json)."""
        if self.shapes is None or self.shape_id is None:
            return np.zeros(len(self), bool)
        kinds = {k: s.type in ("Polyhedron", "Clump") for k, s in self.shapes.shapes.items()}
        return np.array([sid >= 0 and kinds[sid] for sid in self.shape_id], bool)

    def inside(self) -> "Pack":
        """The pack without grains that escaped the container."""
        return self.subset(~self.outside())


def read_results(path: str) -> pd.DataFrame:
    """Results.dat as a DataFrame (one header line, whitespace separated).

    Raises ValueError for a missing column, a file with no grains, or a position or ScaleX
    value that is missing or not finite (a truncated line, NaN, inf), naming the line.
    """
    df = pd.read_csv(path, sep=r"\s+", encoding="utf-8-sig")
    missing = [c for c in ("Name", "PositionX", "PositionY", "PositionZ", "ScaleX") if c not in df]
    if missing:
        raise ValueError(f"{path}: missing columns {missing}")
    if len(df) == 0:
        raise ValueError(f"{path}: no grains (header only)")
    for col in ("PositionX", "PositionY", "PositionZ", "ScaleX"):
        vals = pd.to_numeric(df[col], errors="coerce").to_numpy(float)
        bad = ~np.isfinite(vals)
        if bad.any():
            i = int(np.argmax(bad))
            raise ValueError(f"{path}: line {i + 2} ({df['Name'].iloc[i]}): {col} is missing "
                             f"or not a finite number")
        df[col] = vals
    if (df["ScaleX"] <= 0).any():
        i = int(np.argmax((df["ScaleX"] <= 0).to_numpy()))
        raise ValueError(f"{path}: line {i + 2}: ScaleX must be positive")
    return df


def sphere_diameters(df: pd.DataFrame, path: str = "", allow_nonspheres: bool = False,
                     shaped=None):
    """(diameters, number of non-spheres). A grain is a sphere when ScaleX, ScaleY, ScaleZ
    agree within 1e-6 relative. Non-spheres raise unless allow_nonspheres, which uses the
    diameter of the sphere of equal volume, (ScaleX ScaleY ScaleZ)^(1/3). `shaped` marks grains
    whose true shape is known (Shapes.json): never refused, and their diameter is the equal-volume
    one, (ScaleX ScaleY ScaleZ)^(1/3) as well."""
    sx = df["ScaleX"].to_numpy(float)
    if "ScaleY" not in df or "ScaleZ" not in df:
        return sx, 0
    sy = pd.to_numeric(df["ScaleY"], errors="coerce").to_numpy(float)
    sz = pd.to_numeric(df["ScaleZ"], errors="coerce").to_numpy(float)
    if not (np.isfinite(sy).all() and np.isfinite(sz).all()):
        raise ValueError(f"{path}: ScaleY or ScaleZ is missing or not finite")
    lo = np.minimum(np.minimum(sx, sy), sz)
    hi = np.maximum(np.maximum(sx, sy), sz)
    odd = (hi - lo) > 1e-6 * hi
    if shaped is not None:
        known = np.asarray(shaped, bool) & odd
        odd = odd & ~known
        if known.any():
            sx = np.where(known, np.cbrt(sx * sy * sz), sx)
    n = int(odd.sum())
    if n and not allow_nonspheres:
        i = int(np.argmax(odd))
        raise ValueError(f"{path}: {n} grains are not spheres (first: line {i + 2}, "
                         f"{df['Name'].iloc[i]}, scale {sx[i]:g} {sy[i]:g} {sz[i]:g}); this "
                         "analysis is for spheres. allow_nonspheres / --allow-nonspheres treats "
                         "them as spheres of equal volume")
    if n:
        return np.cbrt(sx * sy * sz), n
    return sx, 0


def read_run_info(path: str) -> dict | None:
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8-sig") as fh:
        return json.load(fh)


def _info_number(value, field: str, *, required: bool = True) -> float | None:
    """A finite number from RunInfo.json, else ValueError naming the field (the program writes
    null for a value it could not compute)."""
    if value is None:
        if not required:
            return None
        raise ValueError(f"RunInfo.json: {field} is null (the program could not compute it); "
                         "pass the container instead (container= and diameter= or size=)")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"RunInfo.json: {field} must be a number, not {value!r}")
    v = float(value)
    if not np.isfinite(v):
        raise ValueError(f"RunInfo.json: {field} is not finite")
    return v


def container_from_run_info(info: dict) -> Container:
    c = info.get("container")
    if not isinstance(c, dict):
        raise ValueError(f"RunInfo.json: container must be an object, not {c!r}")
    kind = c.get("type", "Cylinder")
    floor = _info_number(c.get("floor_z", 0.0), "container.floor_z")
    if kind == "Box":
        raw = c.get("size")
        if not isinstance(raw, list) or len(raw) != 3:
            raise ValueError(f"RunInfo.json: container.size must be a list of 3 numbers, not {raw!r}")
        size = tuple(_info_number(v, f"container.size[{i}]") for i, v in enumerate(raw))
        return Container("Box", None, floor, size[2], size, source="runinfo")
    if kind != "Cylinder":
        raise ValueError(f"RunInfo.json: unknown container.type {kind!r}")
    if c.get("inner_diameter") is None:
        # the program writes null for an elliptical cylinder (x and z scale differ)
        raise ValueError("RunInfo.json: container.inner_diameter is null: the cylinder is "
                         f"elliptical (inner_diameters {c.get('inner_diameters')}) or its size "
                         "could not be computed; this analysis needs a round cylinder or a box")
    return Container("Cylinder", _info_number(c["inner_diameter"], "container.inner_diameter") / 2.0,
                     floor, _info_number(c.get("height"), "container.height", required=False),
                     source="runinfo")


def run_info_notes(info: dict | None, poured: bool = False) -> list[str]:
    """Warnings about the run from RunInfo.json: overfilled, not settled, lost grains, and for a
    poured pack which save the file describes. Missing or null fields add nothing."""
    if not info:
        return []
    out = []
    if poured:
        # The program adds a "save" phase only for the final save; RunInfo.json written at the
        # poured save (left alone when the run stopped before its final save, e.g. exit 5) ends
        # with the "settle" phase.
        phases = info.get("phases")
        names = [ph.get("name") for ph in phases if isinstance(ph, dict)] if isinstance(phases, list) else []
        if "save" in names:
            out.append("this is the poured pack (Results_poured.dat); RunInfo.json describes the final "
                       "save, so its settled, lost and phases entries are not about this pack")
        elif names and names[-1] == "settle":
            out.append("this is the poured pack (Results_poured.dat); the run stopped before its final "
                       "save, and RunInfo.json was written at the poured save, so it describes this pack")
        else:
            out.append("this is the poured pack (Results_poured.dat); RunInfo.json has no final save "
                       "phase, so it may not describe this pack")
    if info.get("overfilled") is True:
        out.append("RunInfo.json: overfilled: grains at rest have their centres above the rim; "
                   "treat the top of the pack with care (use a lower top or the core region)")
    if info.get("settled") is False:
        out.append("RunInfo.json: settled is false: grains were still moving when the pack was "
                   "saved (Settle Max Time ran out, or was 0)")
    gone = info.get("disappeared_grains")
    if isinstance(gone, int) and not isinstance(gone, bool) and gone > 0:
        out.append(f"RunInfo.json: {gone} grains were hidden by Disappear At Bottom and are not in the "
                   "saved pack (accounted for, not lost)")
    lost = info.get("lost_grains")
    if isinstance(lost, (int, float)) and not isinstance(lost, bool) and lost > 0:
        req = info.get("requested_grains")
        of = f" of {req} requested" if isinstance(req, int) and not isinstance(req, bool) else ""
        by = info.get("lost")
        route = ""
        if isinstance(by, dict):
            parts = [f"{k} {v}" for k, v in by.items() if isinstance(v, int) and v > 0]
            route = f" ({', '.join(parts)})" if parts else ""
        out.append(f"RunInfo.json: {int(lost)} grains{of} were lost during the run{route} and "
                   "are not in the pack")
    return out


def container_from_params(path: str) -> tuple[Container | None, str]:
    """Container from a parameter file: (container or None, note).

    Unity's `Container Scale` is (x, up, z) applied to a unit container: a Cylinder has
    inner diameter scale.x (scale.x must equal scale.z), a Box has inner size
    (scale.x, scale.z) across and scale.up high. Results.dat's y is Unity's z.
    Returns None when `Modify Scale Automatically = True` (the size is set at run time).
    """
    from .params import Params
    p = Params.load(path)
    kind = (p.get("Container Type") or "Box").strip()
    raw = p.get("Container Scale")
    if raw is None:
        return None, f"{path}: no Container Scale"
    vals = [float(v) for v in raw.strip().strip("[]").split()]
    if len(vals) != 3:
        raise ValueError(f"{path}: Container Scale must have three numbers, got {raw!r}")
    sx, sup, sz = vals
    if (p.get("Modify Scale Automatically") or "False").strip().lower() == "true":
        return None, (f"{path}: Modify Scale Automatically = True, so Container Scale is not "
                      "the final size; not used")
    if kind.lower() == "cylinder":
        if abs(sx - sz) > 1e-9 * max(abs(sx), abs(sz)):
            raise ValueError(f"{path}: cylinder with scale x {sx} != z {sz} is elliptical; "
                             "not supported")
        return Container("Cylinder", sx / 2.0, 0.0, sup, source="params"), \
            f"container from {path}: cylinder, inner diameter {sx:g}"
    if kind.lower() == "box":
        return Container("Box", None, 0.0, sup, (sx, sz, sup), source="params"), \
            f"container from {path}: box {sx:g} x {sz:g}"
    raise ValueError(f"{path}: unknown Container Type {kind!r}")


def infer_container(x, y, z, d) -> Container:
    """Cylinder geometry from grain positions alone (for 1.3 output). Cylinder only.

    Axis: x = y = 0 (Particula builds the container on the origin).
    Floor: 0 (the 1.3 container floor is at z = 0).
    Escaped grains are dropped first: centre below the floor by more than the largest
    diameter, or reach (`rho + d/2`) more than 25 % beyond the median reach of the outer
    10 % of grains.
    Radius: the median of the 5 largest reaches among grains in the lowest quarter of the
    pack. Only the lowest quarter is used because in 1.3 packs the outermost grains reach
    further out the higher they sit (by up to a few % of the radius near the top). Grains on
    the wall clip into it, so the estimate is above the true radius (by up to about 2 % in
    the packs tried, which lowers a full-width fraction by up to about 4 %).
    Shape check: the same grains are split into 8 azimuth sectors centred on the x, y axes
    and the diagonals. For a circle the largest reach is about the same in every sector; for
    an axis-aligned square of half-width a the diagonal sectors reach up to sqrt(2) a. When
    the diagonal sectors reach more than 10 % further than the axis sectors the footprint is
    a square and this raises ValueError: pass the container instead.
    """
    x, y, z, d = (np.asarray(a, float) for a in (x, y, z, d))
    if len(d) == 0:
        raise ValueError("no grains to infer a container from")
    reach = np.hypot(x, y) + d / 2
    ok = z > -np.max(d)
    if not ok.any():
        raise ValueError("every grain is below the floor; cannot infer a container")
    rs = np.sort(reach[ok])
    outer = rs[-max(5, len(rs) // 10):]
    ok &= reach < 1.25 * np.median(outer)
    top = np.max((z + d / 2)[ok])
    low = ok & (z < 0.25 * top)
    if low.sum() < 5:
        low = ok
    sector = np.round(np.arctan2(y[low], x[low]) / (np.pi / 4)).astype(int) % 8
    peaks = np.full(8, np.nan)
    for k in range(8):
        sel = sector == k
        if sel.any():
            peaks[k] = reach[low][sel].max()
    if np.isnan(peaks).any():
        raise ValueError("too few grains near the wall to infer the container; pass it "
                         "(container= and diameter= or size=)")
    ratio = np.mean(peaks[1::2]) / np.mean(peaks[0::2])
    if ratio > 1.10:
        raise ValueError(f"the grains' footprint looks square, not circular (diagonal reach "
                         f"{ratio:.2f} x axis reach); the container is probably a Box: pass "
                         "container='box' and size=, or the parameter file")
    r = np.sort(reach[low])[-5:]
    return Container("Cylinder", float(np.median(r)), 0.0, None, source="inferred")


def load_pack(path: str, diameter: float | None = None, run_info: str | None = None,
              drop_outside: bool = False, container: str | None = None,
              size: tuple | None = None, params: str | None = None,
              allow_nonspheres: bool = False, quiet: bool = False,
              shapes_as_spheres: bool = False) -> Pack:
    """Read a pack.

    path: Results.dat (or Results_poured.dat), or the folder holding it.
    container: "cylinder" (with diameter=) or "box" (with size=(X, Y)); used when there is
        no RunInfo.json. diameter= alone means a cylinder.
    params: parameter file to read the container from (see container_from_params).
    run_info: path of RunInfo.json; default is the one next to the results file.
    drop_outside: remove grains whose centres are outside the container.
    allow_nonspheres: treat non-spherical grains as spheres of equal volume.
    quiet: do not print the one-line note when the container is inferred.
    shapes_as_spheres: RunInfo.json names a Polyhedron or Clump grain group but Shapes.json is
        missing: load the grains as spheres of equal volume anyway (with a note) instead of raising.
    """
    if os.path.isdir(path):
        path = os.path.join(path, "Results.dat")
    df = read_results(path)
    shape_set, shape_id, shaped = _read_shapes_beside(path, df)
    d, n_odd = sphere_diameters(df, path, allow_nonspheres, shaped)
    notes = []
    if shape_set is not None:
        n_shaped = int(shaped.sum())
        missing = int((shape_id < 0).sum())
        kinds = sorted({shape_set.shapes[i].type for i in set(shape_id.tolist()) if i >= 0})
        notes.append(f"Shapes.json: {n_shaped} grains are Polyhedron or Clump (d is their equal-volume "
                     f"diameter; density.py uses their true shapes); types {', '.join(kinds)}"
                     + (f"; {missing} grains not listed, taken as spheres" if missing else ""))
        undescribed = [k for k in kinds if k not in ("Sphere", "Polyhedron", "Clump")]
        if undescribed:
            notes.append(f"Shapes.json does not describe {', '.join(undescribed)} grains: they are "
                         "taken as spheres of diameter ScaleX")
    if n_odd:
        notes.append(f"{n_odd} non-spherical grains treated as spheres of equal volume")
    info_path = run_info or os.path.join(os.path.dirname(os.path.abspath(path)), "RunInfo.json")
    info = read_run_info(info_path)
    if info is not None and not isinstance(info, dict):
        raise ValueError(f"{info_path}: not a JSON object")
    poured = os.path.basename(path).lower() == "results_poured.dat"
    notes.extend(run_info_notes(info, poured))
    if shape_set is None and info is not None:
        named = shaped_groups(info)
        if named and not shapes_as_spheres:
            raise ValueError(f"{path}: RunInfo.json names {', '.join(named)} but Shapes.json is not beside "
                             "the results, so the grains' shapes are unknown; copy Shapes.json with "
                             "Results.dat, or pass shapes_as_spheres=True to take them as spheres of equal volume")
        if named:
            notes.append(f"Shapes.json missing: {', '.join(named)} taken as spheres of equal volume "
                         "(shapes_as_spheres=True); fractions near walls and surfaces are those of spheres")
    x = df["PositionX"].to_numpy(float)
    y = df["PositionY"].to_numpy(float)
    z = df["PositionZ"].to_numpy(float)
    kind = None if container is None else container.strip().lower()
    if kind not in (None, "cylinder", "box"):
        raise ValueError(f"container must be 'cylinder' or 'box', not {container!r}")
    if kind == "box" and size is None:
        raise ValueError("container='box' needs size=(X, Y)")
    if kind == "cylinder" and diameter is None:
        raise ValueError("container='cylinder' needs diameter=")
    cont = None
    if info is not None and "container" in info:
        cont = container_from_run_info(info)
    elif kind == "box":
        sx, sy = float(size[0]), float(size[1])
        cont = Container("Box", None, 0.0, None, (sx, sy, None), source="given")
    elif diameter is not None:
        cont = Container("Cylinder", float(diameter) / 2.0, 0.0, None, source="given")
    elif params is not None:
        cont, note = container_from_params(params)
        notes.append(note)
    if cont is None:
        cont = infer_container(x, y, z, d)
        msg = f"container inferred as a cylinder of radius {cont.radius:.4g} (no RunInfo.json; pass the container if known)"
        notes.append(msg)
        if not quiet:
            print(msg, file=sys.stderr)
    vol = pd.to_numeric(df["Volume"], errors="coerce").to_numpy(float) if "Volume" in df else None
    pack = Pack(df["Name"].astype(str).to_numpy(), x, y, z, d, cont, df, info, path, notes,
                shape_set, shape_id, vol)
    if shape_set is not None and vol is not None:
        bad = shaped & ~(np.isfinite(vol) & (vol > 0))
        if bad.any():
            i = int(np.argmax(bad))
            raise ValueError(f"{path}: line {i + 2}: a Polyhedron or Clump grain needs a positive Volume")
    return pack.inside() if drop_outside else pack


def shaped_groups(info: dict) -> list:
    """The grain groups that RunInfo.json's parameters give a Polyhedron or Clump type, as
    'Bed 1 Grain 2 (Clump)'."""
    params = info.get("parameters") if isinstance(info, dict) else None
    if not isinstance(params, dict):
        return []
    out = []
    for k, v in params.items():
        if k.startswith("Bed ") and k.endswith(" Type") and " Grain " in k and str(v).strip() in ("Polyhedron", "Clump"):
            out.append(f"{k[:-5]} ({str(v).strip()})")
    return sorted(out)


def _read_shapes_beside(path: str, df: pd.DataFrame):
    """(ShapeSet or None, shape id per grain, shaped mask) from the Shapes.json beside the results."""
    n = len(df)
    sp = os.path.join(os.path.dirname(os.path.abspath(path)), "Shapes.json")
    if not os.path.isfile(sp):
        return None, None, np.zeros(n, bool)
    from .shapes import read_shapes
    shape_set = read_shapes(sp)
    names = df["Name"].astype(str).to_numpy()
    sid = np.array([shape_set.grains.get(nm, -1) for nm in names], int)
    shaped = np.array([i >= 0 and shape_set.shapes[i].type in ("Polyhedron", "Clump") for i in sid], bool)
    return shape_set, sid, shaped


def parse_name(name: str) -> tuple[int, int, int]:
    """`B<bed>-G<group>-I<index>` -> (bed, group, index)."""
    parts = name.split("-")
    if len(parts) != 3 or parts[0][:1] != "B" or parts[1][:1] != "G" or parts[2][:1] != "I":
        raise ValueError(f"not a grain name: {name!r}")
    return int(parts[0][1:]), int(parts[1][1:]), int(parts[2][1:])
