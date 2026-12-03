"""Electrical benchmarks: circuits (MNA + KCL), power, feeders, faults."""

import math

import pytest

from ple_toolkit import electrical as el


def test_series_parallel_divider():
  assert el.parallel(10, 10) == pytest.approx(5)
  assert el.parallel(6, 3, 2) == pytest.approx(1)
  assert el.voltage_divider(12, 1000, 2000) == pytest.approx(8)


def test_wheatstone_bridge_mna_and_kcl():
  # Balanced bridge: no current through the detector resistor.
  elements = [
      ("V", "a", "0", 10.0),
      ("R", "a", "b", 100.0), ("R", "b", "0", 200.0),
      ("R", "a", "c", 300.0), ("R", "c", "0", 600.0),
      ("R", "b", "c", 50.0),
  ]
  sol = el.solve_dc_circuit(elements)
  assert sol["v"]["b"] == pytest.approx(20 / 3)
  assert sol["v"]["c"] == pytest.approx(20 / 3)
  assert sol["i_r"][5] == pytest.approx(0.0, abs=1e-12)
  # source supplies 10 V / (300 || 900 ohm) = 10/225 A
  assert sol["i_v"][0] == pytest.approx(10 / 225)
  for node, res in el.kcl_residuals(elements, sol).items():
    assert res == pytest.approx(0.0, abs=1e-12), node


def test_mna_with_current_source_superposition():
  # 2 A injected into node 1 with 5 ohm to ground and 10 V source via 5 ohm.
  elements = [("I", "0", "1", 2.0), ("R", "1", "0", 5.0), ("R", "1", "2", 5.0), ("V", "2", "0", 10.0)]
  sol = el.solve_dc_circuit(elements)
  # superposition: 2 A * (5||5) + 10 V * 5/(5+5) = 5 + 5
  assert sol["v"]["1"] == pytest.approx(10.0)
  assert all(abs(r) < 1e-12 for r in el.kcl_residuals(elements, sol).values())


def test_three_phase_power_and_current():
  assert el.power_3ph(480, 100, 0.9) == pytest.approx(74_824.6, rel=1e-5)
  # 100 hp motor, 460 V, pf 0.88, eff 0.94
  i = el.current_3ph(100 * 745.7, 460, 0.88, 0.94)
  assert i == pytest.approx(113.15, rel=1e-3)


def test_feeder_voltage_drop_textbook():
  # 3-phase 480 V, 200 A, 300 ft one way, R=0.0490 ohm/kft, X=0.0470 ohm/kft, pf 0.85
  vd = el.voltage_drop(200, 0.300, 0.0490, 0.0470, pf=0.85, phases=3)
  expected = math.sqrt(3) * 200 * 0.3 * (0.049 * 0.85 + 0.047 * math.sin(math.acos(0.85)))
  assert vd == pytest.approx(expected)
  assert vd == pytest.approx(6.901, abs=0.005)
  assert el.percent(vd, 480) == pytest.approx(1.438, abs=0.002)
  # single-phase uses factor 2; parallel sets divide the drop
  assert el.voltage_drop(20, 100, 0.002, phases=1) == pytest.approx(8.0)
  assert el.voltage_drop(200, 0.3, 0.049, 0.047, 0.85, 3, parallel_sets=2) == pytest.approx(vd / 2)


def test_resistance_temperature_correction():
  # copper 75 C resistance from 20 C value
  assert el.resistance_at_temp(1.0, 20, 75) == pytest.approx((234.5 + 75) / (234.5 + 20))
  assert el.resistance_at_temp(1.0, 20, 75, "al") == pytest.approx((228.1 + 75) / (228.1 + 20))


def test_ampacity_derating():
  # 90 C conductor in 40 C ambient: NEC table factor 0.91
  f = el.ampacity_temp_correction(90, 40)
  assert f == pytest.approx(0.9129, abs=1e-3)
  assert el.nec_adjustment_factor(3) == 1.0
  assert el.nec_adjustment_factor(6) == 0.8
  assert el.nec_adjustment_factor(9) == 0.7
  assert el.nec_adjustment_factor(12) == 0.5
  assert el.derated_ampacity(100, f, 0.8) == pytest.approx(73.03, abs=0.01)
  assert el.continuous_sizing_current(80, 10) == pytest.approx(110)


def test_transformer_fault_current():
  # 1500 kVA, 480 V, 5.75 %Z
  fla = el.transformer_fla(1500, 480)
  assert fla == pytest.approx(1804.2, rel=1e-4)
  assert el.transformer_fault_current(1500, 480, 5.75) == pytest.approx(31_377, rel=1e-3)


def test_power_factor_correction():
  # 500 kW from pf 0.75 to 0.95
  assert el.pf_correction_kvar(500, 0.75, 0.95) == pytest.approx(276.6, abs=0.2)


def test_ac_impedance_and_resonance():
  z = el.impedance(r=10, l=0.1, c=100e-6, f=60)
  assert z.real == pytest.approx(10)
  assert z.imag == pytest.approx(2 * math.pi * 60 * 0.1 - 1 / (2 * math.pi * 60 * 100e-6))
  f0 = el.resonant_frequency(0.1, 100e-6)
  assert abs(el.impedance(10, 0.1, 100e-6, f0).imag) < 1e-9
  mag, ang = el.polar(complex(3, 4))
  assert (mag, ang) == (pytest.approx(5), pytest.approx(53.1301, rel=1e-5))
  assert el.rc_charge(10, 1000, 1e-3, 1.0) == pytest.approx(10 * (1 - math.exp(-1)))
