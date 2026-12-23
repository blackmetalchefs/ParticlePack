"""Physical values to simulation units and back (docs/FANG_LAB_SPEC.md, sections 6 and 9.1).

The scaling
-----------
The program's physics engine treats one simulation length unit as if it were one metre. The tools
choose `unit_um`, the size of one unit in microns, so a grain of d microns is d / unit_um units.
The parameter file keeps the NUMBERS of the material density in kg/m3 (`Bed x Grain y Density`,
e.g. 4430 for Ti-6Al-4V) and of gravity, 9.81. So the simulated pack is a geometrically enlarged
copy of the real one, by the factor 1 / L with L = unit_um x 1e-6 (metres per unit), in which
density and g keep their values. Masses, forces and times then differ from the real ones, and a
physical value can be carried over only through a dimensionless number that must be the same in
both systems.

Force per length (Cohesion, spec 9.1). For cohesion that number is the Bond number of a grain,
its pull-off force over its weight. With pull-off force F = C R* (C: force per length, R*: reduced
radius; for a grain of diameter d against a flat wall R* = d/2),

    Bo = C (d/2) / (rho g pi d^3 / 6) = 3 C / (rho g pi d^2).

Same Bo, same rho and g numbers, and d_sim = d_phys / L give

    C_sim / d_sim^2 = C_phys / d_phys^2   =>   C_sim = C_phys (d_sim / d_phys)^2 = C_phys / L^2,

with C_phys in N/m and L in metres per unit. Example: C_phys = 0.1 N/m at unit_um = 45 gives
C_sim = 0.1 / (45e-6)^2 = 4.94e7 simulation force per simulation length. The same holds for any
grain size, because the ratio of the two sides does not depend on d (`bond_number` in both systems
is tested to agree). A force per length is not a material constant that carries over unchanged: it
scales with 1 / L^2 because weight scales with d^3 and the attraction with d.

Physical pull-off force per reduced radius, C:
- van der Waals between smooth spheres (Hamaker): F = A R* / (6 z0^2), so C = A / (6 z0^2),
  A the Hamaker constant (J, about 1e-19 to 5e-19 for metals and oxides), z0 the contact separation
  (about 0.4 nm).
- From a surface energy gamma (J/m2), work of adhesion W = 2 gamma:
  JKR (soft, strongly adhering): F = 1.5 pi W R*, C = 3 pi gamma;
  DMT (stiff, small grains): F = 2 pi W R*, C = 4 pi gamma.
Both describe ideally smooth spheres. Real powder grains touch on asperities, which lowers the
attraction by one to two orders of magnitude, so a physical C is an upper bound to be calibrated
(for example against an angle of repose or the apparent density).

Lengths: microns <-> units by unit_um. Densities: g/cm3 x 1000 = kg/m3, the number written.
Times: a fall over a height h takes sqrt(2 h / g); with h_sim = h_phys / L the simulated time is
t_phys / sqrt(L) (`time_to_sim`). Tap height: in the program it is in units; the tools give it in
coarse-grain diameters (`tap_height_units`). A laboratory tapper's 3 mm lift (ASTM B527) is about
70 diameters of a 45 um grain; the validation found the tap height hardly matters, so the tools use
one coarse diameter.
"""
from __future__ import annotations

import math

import numpy as np

G = 9.81


def _pos(x, what):
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x <= 0:
        raise ValueError(f"{what} must be a positive number, not {x!r}")
    return float(x)


def _length(x, what):
    """A finite, non-negative length (number or array), else ValueError."""
    a = np.asarray(x, dtype=float) if not isinstance(x, bool) else np.array(np.nan)
    if a.size == 0 or not np.all(np.isfinite(a)) or np.any(a < 0):
        raise ValueError(f"{what} must be finite and not negative, not {x!r}")
    return x


def metres_per_unit(unit_um: float) -> float:
    return _pos(unit_um, "unit_um") * 1e-6


# -- lengths and densities ----------------------------------------------------------------------
def um_to_units(x_um, unit_um):
    return _length(x_um, "length (um)") / _pos(unit_um, "unit_um")


def units_to_um(x_units, unit_um):
    return _length(x_units, "length (units)") * _pos(unit_um, "unit_um")


def nm_to_units(x_nm, unit_um):
    return _length(x_nm, "length (nm)") * 1e-3 / _pos(unit_um, "unit_um")


def g_cm3_to_kg_m3(rho):
    return _pos(rho, "density (g/cm3)") * 1000.0


def kg_m3_to_g_cm3(rho):
    return _pos(rho, "density (kg/m3)") / 1000.0


# -- cohesion -----------------------------------------------------------------------------------
def pulloff_per_radius_hamaker(hamaker_J, separation_nm=0.4):
    """C = A / (6 z0^2), N/m: van der Waals pull-off force per reduced radius, smooth spheres."""
    A = _pos(hamaker_J, "Hamaker constant (J)")
    z0 = _pos(separation_nm, "separation (nm)") * 1e-9
    return A / (6.0 * z0 * z0)


def pulloff_per_radius_surface_energy(gamma_J_m2, model="jkr"):
    """C, N/m, from a surface energy: JKR 3 pi gamma, DMT 4 pi gamma (work of adhesion 2 gamma)."""
    g = _pos(gamma_J_m2, "surface energy (J/m2)")
    if model == "jkr":
        return 3.0 * math.pi * g
    if model == "dmt":
        return 4.0 * math.pi * g
    raise ValueError(f"model must be 'jkr' or 'dmt', not {model!r}")


def cohesion_to_sim(C_N_per_m, unit_um):
    """The `Cohesion` parameter (simulation force per simulation length) for a physical pull-off
    force per reduced radius C (N/m): C / L^2, L = metres per unit (see module docstring)."""
    L = metres_per_unit(unit_um)
    if isinstance(C_N_per_m, bool) or not isinstance(C_N_per_m, (int, float)) or not math.isfinite(C_N_per_m) or C_N_per_m < 0:
        raise ValueError(f"cohesion must be a non-negative number, not {C_N_per_m!r}")
    return C_N_per_m / (L * L)


def cohesion_from_sim(C_sim, unit_um):
    L = metres_per_unit(unit_um)
    return C_sim * L * L


def bond_number(C, d, rho, g=G):
    """Pull-off force of one grain on a flat wall, C d/2, over its weight rho g pi d^3 / 6.
    Same formula in SI (C N/m, d m, rho kg/m3) and in simulation units (C_sim, d units, rho kg/m3)."""
    return C * (d / 2.0) / (rho * g * math.pi * d ** 3 / 6.0)


def cohesion_for_bond_number(bo, d_units, rho_kg_m3, g=G):
    """The simulation `Cohesion` that gives a grain of d_units the Bond number bo."""
    return bo * rho_kg_m3 * g * math.pi * d_units ** 2 / 3.0


# -- time and taps ------------------------------------------------------------------------------
def time_to_sim(t_phys_s, unit_um):
    """Simulated seconds for a physical duration governed by gravity: t / sqrt(L)."""
    return _length(t_phys_s, "time (s)") / math.sqrt(metres_per_unit(unit_um))


def tap_height_units(diameters, coarse_um, unit_um):
    """Tap height in simulation units for a lift of `diameters` coarse-grain diameters."""
    return _pos(diameters, "tap height (diameters)") * _pos(coarse_um, "coarse diameter (um)") / _pos(unit_um, "unit_um")


def lift_mm_in_diameters(lift_mm, coarse_um):
    """A tapper's lift (mm) expressed in grain diameters (3 mm / 45 um = 66.7)."""
    return _pos(lift_mm, "lift (mm)") * 1000.0 / _pos(coarse_um, "coarse diameter (um)")


# -- the cohesion step limit (spec 9.1) ---------------------------------------------------------
# The program applies cohesion once per physics step, so it refuses a run whose cohesion step ratio
#     s = (C R* / m) dt^2 / Cohesion Range
# for an equal pair of the smallest grain of a group (R* = R / 2 with R = d / 2 the equal-volume radius,
# m the grain's mass) is above the limit of the group's grain type: 0.05 for Clump grains (a pull
# on a member sphere off the line of centres turns the clump, and that turn over the explicit step
# gains energy: stable to 0.1 by the program's tests, half of it in the code),
# 0.5 for every other type, and 0.005 for every type when anything has a Bounciness above 0.
# Cohesion with Polyhedron grains is refused outright (exit 2). With the true sphere mass
# m = rho pi d^3 / 6:
#     s = (C d / 4) dt^2 / (m delta) = 3 C dt^2 / (2 pi rho d^2 delta).
# The pair's Bond number C R* / (m g) is s delta / (g dt^2): at dt = 0.01 and delta = 0.02 that is
# 20.4 s, so the limit 0.5 is a pair Bond number of 10.2 (a grain-on-wall Bond number, `bond_number`,
# of 20.4) and the Clump limit 0.05 a grain-on-wall Bond number of 2.04. s falls as dt^2, so halving
# the time step allows four times the cohesion.
# The program's ContactPhysics.MaxStepRatio, MaxStepRatioClump and MaxStepRatioBouncy: each number
# lives only here, so a change in the program is one edit.
STEP_RATIO_LIMIT = 0.5
STEP_RATIO_LIMIT_CLUMP = 0.05
STEP_RATIO_LIMIT_BOUNCY = 0.005


def step_ratio_limit(bouncy: bool, grain_type: str = "Sphere") -> float:
    """The largest cohesion step ratio the program runs for a group of `grain_type`: 0.05 for Clump,
    0.5 for any other type, and 0.005 for every type with any Bounciness above 0."""
    if bouncy:
        return STEP_RATIO_LIMIT_BOUNCY
    return STEP_RATIO_LIMIT_CLUMP if grain_type == "Clump" else STEP_RATIO_LIMIT


def sphere_mass(d, rho):
    """rho pi d^3 / 6: the mass of a grain of equal-volume diameter d (every Sphere, Polyhedron and
    Clump grain has the volume of the sphere of its PSD diameter)."""
    return rho * math.pi * d ** 3 / 6.0


def bond_number_pair(C, d, rho, g=G):
    """Bond number of an equal pair: pull-off force C R* (R* = d / 4) over one grain's weight."""
    return C * (d / 4.0) / (sphere_mass(d, rho) * g)


def cohesion_step_ratio(C, d, rho, dt, cohesion_range):
    """(C R* / m) dt^2 / Cohesion Range for an equal pair of grains of diameter d (R* = d / 4)."""
    return C * (d / 4.0) / sphere_mass(d, rho) * dt * dt / cohesion_range


def max_cohesion_for_step(limit, d, rho, dt, cohesion_range):
    """The largest Cohesion whose step ratio for grains of diameter d is `limit`."""
    return limit * sphere_mass(d, rho) * cohesion_range / ((d / 4.0) * dt * dt)


def max_time_step_for_cohesion(limit, C, d, rho, cohesion_range):
    """The largest Fixed Delta Time at which Cohesion C has the step ratio `limit` for diameter d."""
    return math.sqrt(limit * cohesion_range * sphere_mass(d, rho) / (C * d / 4.0))


def free_fall_speed(height, g=G):
    """sqrt(2 g h): the speed after a free fall from `height` (units per simulated second)."""
    return math.sqrt(2.0 * g * height)


def rolling_spin(speed, d):
    """2 v / d: the spin (rad/s) of a grain of diameter d rolling without slipping at speed v."""
    return 2.0 * speed / d
