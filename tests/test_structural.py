"""Structural and geotechnical benchmarks with closed-form answers."""

import math

import pytest

from ple_toolkit import structural as st


def test_simple_beam_udl_steel_example():
  # W-shape: w = 2 kip/ft, L = 30 ft, E = 29000 ksi, I = 1830 in^4
  w_kin = 2 / 12.0
  length = 30 * 12.0
  r = st.simple_udl(w_kin, length, 29000, 1830)
  assert r["M"] / 12 == pytest.approx(225.0)  # kip-ft
  assert r["R"] == pytest.approx(30.0)
  assert r["delta"] == pytest.approx(0.6868, rel=1e-3)  # in, 5wL^4/384EI by hand
  assert r["delta"] < length / 360  # L/360 live-load limit check holds


def test_point_loads_and_equilibrium():
  r = st.simple_point(10, 20, 5)
  assert r["R1"] == pytest.approx(7.5) and r["R2"] == pytest.approx(2.5)
  assert r["M"] == pytest.approx(37.5)
  assert st.equilibrium_residual([10], [r["R1"], r["R2"]]) == pytest.approx(0)
  c = st.simple_point_center(10, 20, 200e3, 1e8)
  assert c["M"] == pytest.approx(50)
  assert c["delta"] == pytest.approx(10 * 20 ** 3 / (48 * 200e3 * 1e8))


def test_cantilevers():
  assert st.cantilever_udl(2, 3)["M"] == pytest.approx(9)
  assert st.cantilever_point(5, 4, 1, 1)["delta"] == pytest.approx(5 * 64 / 3)


def test_sections_and_stress():
  s = st.rect_section(300, 600)  # mm
  assert s["I"] == pytest.approx(5.4e9)
  assert s["S"] == pytest.approx(1.8e7)
  assert st.bending_stress(270e6, s["S"]) == pytest.approx(15.0)  # N-mm / mm^3 = MPa
  c = st.circle_section(100)
  assert c["r"] == pytest.approx(25)


def test_euler_buckling():
  # pinned steel column, E=200 GPa, I=8.0e6 mm^4, L=4 m
  p = st.euler_buckling(200e3, 8.0e6, 4000)
  assert p / 1e3 == pytest.approx(986.96, rel=1e-4)  # kN
  assert st.euler_buckling(200e3, 8.0e6, 4000, k=2.0) == pytest.approx(p / 4)


def test_asce7_wind_pressure():
  # Exposure C at 30 ft: Kz = 0.98; V = 115 mph, Kd = 0.85
  kz = st.asce7_kz(30, "C")
  assert kz == pytest.approx(0.98, abs=0.005)
  q = st.asce7_qz(115, kz)
  assert q == pytest.approx(0.00256 * kz * 0.85 * 115 ** 2)
  assert q == pytest.approx(28.2, abs=0.2)
  assert st.asce7_kz(0, "B") == pytest.approx(st.asce7_kz(15, "B"))  # 15 ft floor


def test_seismic_cs_limits():
  cs = st.seismic_cs(sds=1.0, r=6.5, ie=1.0, sd1=0.6, t=0.5, tl=8)
  assert cs == pytest.approx(min(1.0 / 6.5, 0.6 / (0.5 * 6.5)))
  low = st.seismic_cs(sds=0.1, r=8, ie=1.0)
  assert low == pytest.approx(max(0.1 / 8, 0.044 * 0.1, 0.01))


def test_lrfd_governing_combination():
  r = st.lrfd_combinations(d=20, l=50, s=10)
  assert r["governing"] == "1.2D+1.6L+0.5(Lr/S/R)"
  assert r["value"] == pytest.approx(1.2 * 20 + 1.6 * 50 + 0.5 * 10)
  r2 = st.lrfd_combinations(d=100)
  assert r2["governing"] == "1.4D"


def test_diaphragm_shear_and_chord():
  # 300 plf over 120 ft span, 60 ft deep
  assert st.diaphragm_unit_shear(300, 120, 60) == pytest.approx(300.0)
  assert st.diaphragm_chord_force(300, 120, 60) == pytest.approx(9000.0)


def test_consolidation_settlement():
  # NC clay: H=3 m, e0=0.9, Cc=0.3, sigma0=60 kPa, dsigma=40 kPa
  s = st.consolidation_settlement(3.0, 0.9, 0.3, 60, 40)
  assert s == pytest.approx(0.3 * 3 / 1.9 * math.log10(100 / 60))
  assert s * 1000 == pytest.approx(105.1, abs=0.2)  # mm
  oc = st.consolidation_settlement(3.0, 0.9, 0.3, 60, 40, cr=0.05, sigma_p=80)
  assert oc == pytest.approx(3 / 1.9 * (0.05 * math.log10(80 / 60) + 0.3 * math.log10(100 / 80)))
  assert oc < s


def test_footing_pressure_kern():
  r = st.bearing_pressure(600, 2.0, 3.0, m_b=100)
  assert r["q_max"] == pytest.approx(100 * (1 + 6 * (1 / 6) / 2))
  big = st.bearing_pressure(600, 2.0, 3.0, m_b=300)  # e = 0.5 > B/6
  assert big["q_min"] == 0 and big["q_max"] == pytest.approx(2 * 600 / (3 * 3 * 0.5))
  assert st.boussinesq_point(100, 2) == pytest.approx(3 * 100 / (2 * math.pi * 4))
