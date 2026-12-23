"""Rolling resistance (docs/FANG_LAB_SPEC.md 9.1, ContactPhysics.cs): one sphere on the floor.

Hand derivation, solid sphere (I = 2/5 m R^2) rolling without slip on a floor, rolling-resistance
torque M = mu_r R N about the contact point, N = m g cos(theta) on a floor tilted by theta:
    (I + m R^2) dw/dt = m g R sin(theta) - mu_r R m g cos(theta)
    a = (5/7) g (sin(theta) - mu_r cos(theta))           (0 while tan(theta) <= mu_r: it stays put)
On a level floor a sphere rolling at v0 stops after s = v0^2 / (2 (5/7) mu_r g) = 7 v0^2 / (10 mu_r g).
The tilted floor is made with the test option -gravity (gravity tilted by theta in the x-y plane),
the rolling sphere with -placeGrains (position, velocity and spin w = v0 / R).
The grain's Rigidbody has no drag and no angular drag (logged in the CONTACT placed line, checked
below), so with mu_r = 0 nothing else slows it. Most cases use Sleep Threshold = 0 (the engine would
otherwise put a slow sphere to sleep, which holds it on a slope whatever the resistance); the hold
on a slope is checked at the template's 0.5 too, where the resistance must act on a slow grain.

Two grains (R* = R1 R2 / (R1 + R2) of the pair, each pair counted once):
- On a cemented grain (kinematic, Bed 1 Cement After Deposition): a sphere of R = 0.5 rolling over
  the top of a cemented sphere of R = 10. Its centre moves on a circle of radius L = 10.5 about the
  big centre; rolling without slip on a fixed sphere, with the torque mu_r R* N against the rolling
  and N = m g cos(phi) (phi from the top; the centripetal term m v^2 / L is below 1 % of m g here):
      (7/5) m L phi'' = m g sin(phi) - mu_r (R* / R) m g cos(phi),   R* / R = 10 / 10.5
  integrated here (RK4, 1e-4 s) from the measured start; the speed after 0.4 s within 3 % of it.
  (Counted twice, or with R* = R, the deceleration is about 2.1 or 1.05 times the hand value.)
- Two free grains in zero gravity held together by cohesion alone, spinning in opposite senses
  (w = +2 and -2 about z), so they roll on each other without slip. The engine's normal force is
  the cohesive pull N = C R* (R* = 0.25), equal grains need no tangential impulse, and each grain's
  spin falls at mu_r R* N / I (I from the CONTACT placed line) until it stops; fitted within 3 %.
"""
import json
import math

import numpy as np
import pytest

from particula.params import Params
from particula.runner import run

G = 9.81
R = 0.5                     # d = 1
DT = 0.01                   # Fixed Delta Time of the template


def go(exe, tmp_path, kv, extra, settle=4.0):
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False,
                                  "Grain Count Goal": 1, "Container Scale": [20, 4, 20], "Sleep Threshold": 0,
                                  "Settle Max Time": settle}).update(kv)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions"] + extra)
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    return r


def track(r):
    """(t, x, y, vx) of the grain from the CONTACTGRAIN lines (container frame, x from the axis)."""
    rows = []
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            rows.append((float(f["t"]), float(f["x"]), float(f["y"]), float(f["vx"])))
    assert rows, "no CONTACTGRAIN lines: test option -contactDiag not in force"
    return np.array(rows)


def body_line(r):
    line = [ln for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed")]
    assert line, "the grain was not placed (-placeGrains)"
    f = dict(kv.split("=", 1) for kv in line[0].split()[3:])
    assert float(f["drag"]) == 0 and float(f["angular_drag"]) == 0, line[0]
    return f


def final_x(r):
    with open(r.results_path) as fh:
        row = fh.read().splitlines()[1].split()
    return float(row[1])


def tilted(theta_deg):
    t = math.radians(theta_deg)
    return f"{G * math.sin(t):.6f},{-G * math.cos(t):.6f},0"


def test_rolling_sphere_stops_at_hand_distance(exe, tmp_path):
    """mu_r = 0.1, v0 = 1: s = 7 / (10 x 0.1 x 9.81) = 0.7136. Tolerance 2 %: the resistance acts from
    the grain's second step (the first has no contact reported yet), 1 step of 143 to the stop: 0.7 %."""
    v0, mu = 1.0, 0.1
    r = go(exe, tmp_path, {"Rolling Resistance": mu}, ["-placeGrains", f"-5,{R},0,{v0},0,0,0,0,{-v0 / R}", "-contactDiag", "0.1"])
    body_line(r)
    s = final_x(r) - (-5)
    assert s == pytest.approx(7 * v0 ** 2 / (10 * mu * G), rel=0.02)
    info = json.load(open(r.run_info_path))
    assert info["settled"] is True
    assert "-placeGrains" in " ".join(info["test_options"])


def test_rolling_resistance_zero_changes_nothing(exe, tmp_path):
    """mu_r = 0 written in the file: the sphere rolls on at v0 (no drag, no resistance): after 2 s
    it has moved v0 x 2 s to within 1 % (placement happens in the first step, 0.01 s)."""
    v0 = 1.0
    r = go(exe, tmp_path, {"Rolling Resistance": 0}, ["-placeGrains", f"-5,{R},0,{v0},0,0,0,0,{-v0 / R}", "-contactDiag", "0.1"], settle=2.0)
    body_line(r)
    tr = track(r)
    late = tr[tr[:, 0] > 1.0]
    assert np.allclose(late[:, 3], v0, rtol=0.005), late[:, 3]
    assert final_x(r) - (-5) == pytest.approx(v0 * 2.0, rel=0.01)


@pytest.mark.parametrize("theta,mu,sleep", [(9, 0.2, 0), (9, 0.2, 0.5), (14, 0.2, 0), (9, 0.0, 0), (9, 0.0, 0.5)])
def test_rolling_on_slope(exe, tmp_path, theta, mu, sleep):
    """A sphere at rest on a floor tilted by theta. tan 9 deg = 0.158 < 0.2: it stays put (it moves less
    than 0.005 in 2 s; without the drive compensation in ContactPhysics it creeps at (5/7) g sin(theta)
    dt = 0.011 units/s, 0.022 in 2 s), also at the template's Sleep Threshold of 0.5. Otherwise its
    acceleration, fitted to x(t), is (5/7) g (sin - mu_r cos) to within 2 % (14 deg, 0.2: 0.335;
    9 deg, 0: 1.096). Fit tolerance: the resistance uses the normal impulse of the step before, which
    on a steady slope is the same."""
    r = go(exe, tmp_path, {"Rolling Resistance": mu, "Sleep Threshold": sleep},
           ["-gravity", tilted(theta), "-placeGrains", f"-5,{R},0,0,0,0", "-contactDiag", "0.1"], settle=2.0)
    body_line(r)
    t = math.radians(theta)
    a = 5 / 7 * G * (math.sin(t) - mu * math.cos(t))
    tr = track(r)
    if a <= 0:
        assert abs(final_x(r) - (-5)) < 0.005
        assert np.all(np.abs(tr[:, 1] + 5) < 0.005)
        return
    moving = tr[tr[:, 0] > 0.2]
    coeff = np.polyfit(moving[:, 0], moving[:, 1], 2)
    assert 2 * coeff[0] == pytest.approx(a, rel=0.02)


def grain_rows(r, prefix):
    """(t, x, y, vx, vy, wz) of the grains whose name starts with prefix (CONTACTGRAIN lines)."""
    rows = []
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            if f["name"].startswith(prefix):
                rows.append((float(f["t"]), float(f["x"]), float(f["y"]), float(f["vx"]), float(f["vy"]), float(f["wz"])))
    return np.array(rows)


def test_rolling_on_a_cemented_grain(exe, tmp_path):
    """Bed 1: one grain of d = 20, cemented when bed 2 starts; bed 2: one grain of d = 1 put on its top
    rolling at v = 1 (w = -2 about z). Hand ODE in the module text; mu_r = 0.1."""
    import os
    tpl = open(os.path.join(os.path.dirname(__file__), "..", "particula", "templates", "base.txt"), encoding="utf-8-sig").read().splitlines()
    bed1 = {ln.split("=", 1)[0].strip()[6:]: ln.split("=", 1)[1].strip() for ln in tpl if ln.startswith("Bed 1 ") and "=" in ln}
    mu, big = 0.1, 10.0
    kv = {"Rolling Resistance": mu, "Grain Count Goal": 2, "Container Scale": [60, 40, 60], "Settle Max Time": 1.0, "Settle Hold Time": 5,
          "Number of Beds": 2, "Bed 1 Proportion": 0.5, "Bed 1 Wait After Deposition": 1, "Bed 1 Cement After Deposition": True,
          "Bed 1 Grain 1 PDF": "Big"}
    for k, v in bed1.items():
        kv["Bed 2 " + k] = v
    kv.update({"Bed 2 Proportion": 0.5, "Bed 2 Grain 1 PDF": "Mono", "Bed 2 Cement After Deposition": False})
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Sleep Threshold": 0}).update(kv)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)], "Big": [(2 * big, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-placeGrains", f"0,{big},0,0,0,0;0,{2 * big + R},0,1,0,0,0,0,-2", "-contactDiag", "0.02"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    tr = grain_rows(r, "B2")
    assert len(tr) > 20, "the small grain was not tracked"
    L, ratio = big + R, big / (big + R)              # R* / R
    t0, x0, y0, vx0, vy0 = tr[0, :5]
    phi = math.atan2(x0, y0 - big)
    om = (vx0 * math.cos(phi) - vy0 * math.sin(phi)) / L

    def acc(ph, w):
        normal = G * math.cos(ph) - L * w * w     # N / m
        return 5.0 / 7.0 * (G * math.sin(ph) - mu * ratio * normal) / L

    h, t = 1e-4, t0
    target = t0 + 0.4
    while t < target - 1e-12:
        k1p, k1w = om, acc(phi, om)
        k2p, k2w = om + h / 2 * k1w, acc(phi + h / 2 * k1p, om + h / 2 * k1w)
        k3p, k3w = om + h / 2 * k2w, acc(phi + h / 2 * k2p, om + h / 2 * k2w)
        k4p, k4w = om + h * k3w, acc(phi + h * k3p, om + h * k3w)
        phi += h / 6 * (k1p + 2 * k2p + 2 * k3p + k4p)
        om += h / 6 * (k1w + 2 * k2w + 2 * k3w + k4w)
        t += h
    row = tr[np.argmin(np.abs(tr[:, 0] - target))]
    assert abs(row[0] - target) < 0.011
    speed = math.hypot(row[3], row[4])
    assert speed == pytest.approx(L * om, rel=0.03), (speed, L * om, vx0)
    assert speed < 0.9 * math.hypot(vx0, vy0)        # it did slow down


def test_rolling_resistance_loosens_a_pack_at_template_sleep_threshold(exe, tmp_path):
    """300 grains of d = 1 poured at the template's Sleep Threshold of 0.5: with mu_r = 0.4 the pack
    settles, loses nothing, and is looser than with mu_r = 0 (same seed). Measured on seeds 1 to 4:
    0.0164 to 0.0339 looser (whole-pack fraction 0.524-0.529 against 0.490-0.507); asserted: at least
    0.008, half the smallest."""
    fractions = []
    for mu in (0.0, 0.4):
        p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 300,
                                      "Container Scale": [6, 20, 6], "Rolling Resistance": mu, "Sleep Threshold": 0.5})
        r = run(exe, p, str(tmp_path / f"mu{mu}"), psd={"Mono": [(1.0, 1.0)]}, timeout=900, seed=3)
        assert r.exit_code == 0, r.log_text()[-1500:]
        info = json.load(open(r.run_info_path))
        assert info["settled"] is True and info["lost_grains"] == 0
        fractions.append(info["final_fraction"])
    assert fractions[0] - fractions[1] >= 0.008, fractions


@pytest.mark.parametrize("kv,named", [({"Bed 1 Grain 1 Type": "Cube"}, True), ({"Bed 1 Grain 1 Scale": [1, 1, 2]}, True), ({}, False)])
def test_rolling_resistance_spheres_only(exe, tmp_path, kv, named):
    """Rolling resistance acts on Sphere grains of uniform scale only; a group of another type or a
    stretched sphere is named in one start-up line, and its grains get no contact listener."""
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 10,
                                  "Container Scale": [4, 10, 4], "Settle Max Time": 2, "Rolling Resistance": 0.2}).update(kv)
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1)
    assert r.exit_code == 0, r.log_text()[-1500:]
    lines = [ln for ln in r.log_text().splitlines() if ln.startswith("Rolling Resistance = 0.2 acts on Sphere grains of uniform scale only")]
    assert len(lines) == (1 if named else 0), lines
    if named:
        assert "Bed 1 Grain 1" in lines[0]
    cost = [ln for ln in r.log_text().splitlines() if ln.startswith("CONTACT cost")]
    contacts = float(dict(kv.split("=", 1) for kv in cost[-1].split()[2:])["contacts_per_step"])
    assert (contacts == 0) is named, cost


def test_rolling_between_two_free_grains(exe, tmp_path):
    """Two touching grains of d = 1 in zero gravity, Cohesion C (R* = 0.25, N = C R*), spinning at +2 and
    -2 rad/s about z: each spin falls at mu_r R* N / I."""
    mu, c = 0.1, 61480.0
    p = Params.template().update({"Modify Scale Automatically": False, "Save Rock File": False, "Grain Count Goal": 2,
                                  "Container Type": "Box", "Container Scale": [6, 6, 6], "Sleep Threshold": 0,
                                  "Settle Max Time": 2.0, "Settle Hold Time": 5, "Rolling Resistance": mu, "Cohesion": c})
    r = run(exe, p, str(tmp_path), psd={"Mono": [(1.0, 1.0)]}, timeout=300, seed=1,
            extra_args=["-testOptions", "-gravity", "0,0,0", "-placeGrains", "-0.5,3,0,0,0,0,0,0,2;0.5,3,0,0,0,0,0,0,-2", "-contactDiag", "0.02"])
    assert not r.timed_out and r.exit_code == 0, r.log_text()[-2000:]
    placed = [dict(kv.split("=", 1) for kv in ln.split()[3:]) for ln in r.log_text().splitlines() if ln.startswith("CONTACT placed")]
    inertia = float(placed[0]["inertia"])
    rate = mu * 0.25 * (c * 0.25) / inertia
    rows = {}
    for ln in r.log_text().splitlines():
        if ln.startswith("CONTACTGRAIN"):
            f = dict(kv.split("=", 1) for kv in ln.split()[1:])
            rows.setdefault(float(f["t"]), []).append((float(f["x"]), float(f["wz"])))
    both = sorted((t, v) for t, v in rows.items() if len(v) == 2)
    start = both[0][0] + 0.1
    # while both still spin (well before the stop at about 2 / rate)
    span = [(t, sorted(v)) for t, v in both if start <= t <= start + 0.6 * 2 / rate]
    ts = np.array([t for t, _ in span])
    left = np.array([v[0][1] for _, v in span])    # the grain at x < 0, spinning +
    right = np.array([v[1][1] for _, v in span])
    assert len(ts) > 10
    assert np.polyfit(ts, left, 1)[0] == pytest.approx(-rate, rel=0.03)
    assert np.polyfit(ts, right, 1)[0] == pytest.approx(rate, rel=0.03)
