"""Thermal-fluid, control-system and engineering-economics benchmarks."""

import math

import pytest

from ple_toolkit import controls as ct
from ple_toolkit import econ
from ple_toolkit import thermo as th
from ple_toolkit.units import Q


def test_conduction_wall_and_series_resistance():
  # brick wall k=0.72 W/mK, 0.25 m, 10 m2, dT = 20 K
  q = th.conduction(0.72, 10, 20, 0.25)
  assert q == pytest.approx(576)
  r_wall = 0.25 / (0.72 * 10)
  r_in, r_out = 1 / (10 * 10), 1 / (25 * 10)
  assert th.series_resistance_heat(20, r_in, r_wall, r_out) < q  # films reduce heat flow


def test_lmtd_and_heat_exchanger_energy_balance():
  # Counterflow: hot 150->90 C, cold 30->70 C
  d = th.lmtd(150, 90, 30, 70)
  assert d == pytest.approx((80 - 60) / math.log(80 / 60))
  # energy balance: m_h cp_h dT_h == m_c cp_c dT_c
  q_hot = th.sensible_heat(2.0, 2000, 60)
  m_cold = q_hot / (4180 * 40)
  assert th.energy_balance_residual(q_hot, th.sensible_heat(m_cold, 4180, 40)) == pytest.approx(0, abs=1e-6)
  with pytest.raises(ValueError):
    th.lmtd(50, 40, 45, 60)


def test_ntu_effectiveness():
  assert th.ntu_effectiveness_counter(1.0, 1.0) == pytest.approx(0.5)
  e = th.ntu_effectiveness_counter(2.0, 0.5)
  assert e == pytest.approx((1 - math.exp(-1)) / (1 - 0.5 * math.exp(-1)))


def test_hvac_rules_of_thumb_vs_si():
  # 500 gpm at 10 F dT = 2.5 MBH = 208 tons
  btuh = th.water_btuh(500, 10)
  assert Q(btuh, "BTU/h").to("ton_ref") == pytest.approx(208.3, abs=0.1)
  # SI check of the same: 500 gpm water, 10 F
  m = Q(500, "gpm").to("m^3/s") * 998
  q_si = th.sensible_heat(m, 4186, Q(10, "delta_degF").to("K"))
  assert q_si == pytest.approx(Q(btuh, "BTU/h").to("W"), rel=0.01)
  assert th.air_sensible_btuh(1000, 20) == pytest.approx(21600)


def test_pipe_flow_and_pump():
  re = th.reynolds(998, 2.0, 0.1, 1.0e-3)
  assert re == pytest.approx(199_600)
  f = th.friction_factor(re, 0.000045 / 0.1)
  assert 0.017 < f < 0.020
  assert th.friction_factor(1000) == pytest.approx(0.064)
  hl = th.darcy_head_loss(f, 100, 0.1, 2.0)
  assert hl == pytest.approx(f * 1000 * 4 / (2 * 9.80665))
  p = th.pump_power(998, 0.05, 30, 0.75)
  assert p == pytest.approx(998 * 9.80665 * 0.05 * 30 / 0.75)


def test_cycles_and_chiller_efficiency():
  assert th.carnot_efficiency(600, 300) == pytest.approx(0.5)
  assert th.carnot_cop_cooling(308.15, 278.15) == pytest.approx(9.27, abs=0.01)
  assert th.kw_per_ton(6.0) == pytest.approx(0.586, abs=0.001)
  assert th.ideal_gas_density(101325, 288.15) == pytest.approx(1.225, abs=0.001)


def test_second_order_metrics():
  m = ct.second_order_metrics(0.5, 4.0)
  assert m["overshoot_pct"] == pytest.approx(16.30, abs=0.01)
  assert m["settling_time_2pct"] == pytest.approx(2.0)
  assert m["peak_time"] == pytest.approx(math.pi / (4 * math.sqrt(0.75)))
  assert ct.zeta_from_overshoot(16.3034) == pytest.approx(0.5, abs=1e-4)


def test_step_response_matches_analytic_metrics():
  zeta, wn = 0.5, 4.0
  t, y = ct.step_response([wn ** 2], [1, 2 * zeta * wn, wn ** 2], 5.0, 1e-3)
  peak = max(y)
  assert (peak - 1) * 100 == pytest.approx(16.30, abs=0.05)
  assert t[y.index(peak)] == pytest.approx(math.pi / (wn * math.sqrt(1 - zeta ** 2)), abs=0.01)
  assert y[-1] == pytest.approx(1.0, abs=0.005)  # unity DC gain
  # first order: tau = 2 s -> 63.2 % at t = tau
  t1, y1 = ct.step_response([1], [2, 1], 2.0, 1e-3)
  assert y1[-1] == pytest.approx(1 - math.exp(-1), abs=1e-4)


def test_routh_hurwitz():
  assert ct.rhp_poles([1, 6, 11, 6]) == 0  # (s+1)(s+2)(s+3)
  assert ct.is_stable([1, 6, 11, 6])
  assert ct.rhp_poles([1, 1, 2, 8]) == 2
  assert not ct.is_stable([1, 1, 2, 8])
  # K/(s(s+1)(s+2)) unity feedback is stable for 0 < K < 6
  for k, stable in ((5.0, True), (7.0, False)):
    poly = ct.closed_loop_char_poly([k], [1, 3, 2, 0])
    assert ct.is_stable(poly) is stable
    assert (ct.rhp_poles(poly) == 0) is stable


def test_routh_row_of_zeros_marginal():
  # s^4 + s^3 + 3s^2 + 2s + 2 = (s^2+2)(s^2+s+1): poles on the jw axis, none in RHP
  assert ct.rhp_poles([1, 1, 3, 2, 2]) == 0


def test_steady_state_error():
  assert ct.steady_state_error_step([10], [1, 3, 2]) == pytest.approx(1 / 6)
  assert ct.steady_state_error_step([10], [1, 3, 0]) == 0.0


def test_present_worth_and_lcc():
  assert econ.pwf_uniform(0.05, 20) == pytest.approx(12.4622, rel=1e-5)
  assert econ.crf(0.08, 10) == pytest.approx(0.149029, rel=1e-5)
  assert econ.pwf_uniform(0.0, 7) == 7
  assert econ.pwf_escalating(0.06, 0.06, 10) == pytest.approx(10 / 1.06)
  # geometric series check by brute force
  brute = sum(1.03 ** (k - 1) / 1.07 ** k for k in range(1, 26))
  assert econ.pwf_escalating(0.07, 0.03, 25) == pytest.approx(brute)
  lcc = econ.life_cycle_cost(1_000_000, 50_000, 0.07, 25, 0.03, replacements=[(12, 200_000)], salvage=100_000)
  expected = 1_000_000 + 50_000 * brute + 200_000 / 1.07 ** 12 - 100_000 / 1.07 ** 25
  assert lcc == pytest.approx(expected)


def test_npv_irr_payback():
  flows = [-1000, 300, 400, 500]
  r = econ.irr(flows)
  assert econ.npv(r, flows) == pytest.approx(0, abs=1e-6)
  assert r == pytest.approx(0.0890, abs=1e-3)
  assert econ.simple_payback(1000, 250) == 4
  assert econ.simple_payback(1000, 0) == float("inf")
