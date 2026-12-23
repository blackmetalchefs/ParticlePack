"""Tests for particula.physical: unit conversions and the cohesion scaling, checked by the Bond
number of one grain in SI and in simulation units. Values worked out by hand in the comments."""
import math

import pytest

from particula import physical as ph

TOL = 1e-12


def test_lengths_and_densities():
    assert ph.um_to_units(90.0, 45.0) == 2.0
    assert ph.units_to_um(0.5, 45.0) == 22.5
    assert ph.nm_to_units(450.0, 45.0) == pytest.approx(0.01, rel=TOL)      # 0.45 um / 45 um
    assert ph.g_cm3_to_kg_m3(4.43) == pytest.approx(4430.0, rel=TOL)
    assert ph.kg_m3_to_g_cm3(7900.0) == pytest.approx(7.9, rel=TOL)
    with pytest.raises(ValueError):
        ph.um_to_units(1.0, 0)


def test_pulloff_formulas():
    # Hamaker: A / (6 z0^2) = 4e-19 / (6 x 0.16e-18) = 0.41666... N/m
    assert ph.pulloff_per_radius_hamaker(4e-19, 0.4) == pytest.approx(4e-19 / (6 * 0.16e-18), rel=TOL)
    # JKR 3 pi gamma, DMT 4 pi gamma
    assert ph.pulloff_per_radius_surface_energy(0.1) == pytest.approx(0.3 * math.pi, rel=TOL)
    assert ph.pulloff_per_radius_surface_energy(0.1, "dmt") == pytest.approx(0.4 * math.pi, rel=TOL)


def test_cohesion_scales_as_one_over_L_squared():
    # 0.1 N/m at 45 um per unit: 0.1 / (45e-6)^2 = 4.938271604938e7
    assert ph.cohesion_to_sim(0.1, 45.0) == pytest.approx(0.1 / 2.025e-9, rel=TOL)
    assert ph.cohesion_from_sim(ph.cohesion_to_sim(0.1, 45.0), 45.0) == pytest.approx(0.1, rel=TOL)


@pytest.mark.parametrize("d_um", [5.0, 45.0, 150.0])
def test_bond_number_is_the_same_in_both_systems(d_um):
    # A 45 um Ti-6Al-4V grain (4430 kg/m3), C = 0.4167 N/m:
    # SI: F = C d/2 = 0.4167 x 22.5e-6 = 9.375e-6 N; W = 4430 x 9.81 x pi/6 x (45e-6)^3 = 2.0735e-9 N, Bo = 4521.3
    unit_um, rho, C = 45.0, 4430.0, 4e-19 / (6 * 0.16e-18)
    bo_si = ph.bond_number(C, d_um * 1e-6, rho)
    bo_sim = ph.bond_number(ph.cohesion_to_sim(C, unit_um), d_um / unit_um, rho)
    assert bo_sim == pytest.approx(bo_si, rel=1e-10)
    if d_um == 45.0:
        F = C * 22.5e-6
        W = rho * 9.81 * math.pi / 6 * (45e-6) ** 3
        assert bo_si == pytest.approx(F / W, rel=1e-12)
        assert bo_si == pytest.approx(4521.29, rel=1e-5)   # 3 C / (rho g pi d^2)


def test_bond_number_of_a_grain_falls_with_size_squared():
    c = ph.cohesion_to_sim(0.1, 45.0)
    assert ph.bond_number(c, 0.5, 4430) / ph.bond_number(c, 1.0, 4430) == pytest.approx(4.0, rel=TOL)


def test_cohesion_for_bond_number_inverts_bond_number():
    c = ph.cohesion_for_bond_number(10.0, 1.0, 4430.0)
    assert ph.bond_number(c, 1.0, 4430.0) == pytest.approx(10.0, rel=TOL)


def test_time_and_tap_height():
    # t_sim = t / sqrt(L): 1 s at L = 1e-4 m (100 um per unit) -> 100 s
    assert ph.time_to_sim(1.0, 100.0) == pytest.approx(100.0, rel=TOL)
    assert ph.tap_height_units(1.0, 41.4, 41.4) == 1.0
    assert ph.tap_height_units(2.0, 45.0, 30.0) == pytest.approx(3.0, rel=TOL)
    assert ph.lift_mm_in_diameters(3.0, 45.0) == pytest.approx(200.0 / 3.0, rel=TOL)


@pytest.mark.parametrize("bad", [float("nan"), -5.0, float("inf")])
def test_lengths_must_be_finite_and_not_negative(bad):
    for f in (ph.um_to_units, ph.units_to_um, ph.nm_to_units):
        with pytest.raises(ValueError):
            f(bad, 45.0)
    with pytest.raises(ValueError):
        ph.time_to_sim(bad, 45.0)


def test_nm_factor():
    # 2000 nm = 2 um = 0.1 units at 20 um per unit
    assert ph.nm_to_units(2000.0, 20.0) == pytest.approx(0.1, rel=TOL)
