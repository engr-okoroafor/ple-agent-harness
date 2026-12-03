"""Dimensional analysis: conversions, dimension safety, temperature scales."""

import math

import pytest

from ple_toolkit.units import DimensionError, Q, convert, from_kelvin, parse_unit, rel_close, same_dims, to_kelvin


@pytest.mark.parametrize("value,src,dst,expected", [
    (1, "psi", "kPa", 6.894757),
    (1, "ksi", "MPa", 6.894757),
    (1, "kip", "kN", 4.448222),
    (1, "ft", "m", 0.3048),
    (100, "kW", "hp", 134.1022),
    (1, "ton_ref", "kW", 3.516853),
    (12000, "BTU/h", "W", 3516.853),
    (500, "kcmil", "mm^2", 253.3537),
    (1, "W/m^2/K", "BTU/h/ft^2/delta_degF", 0.176110),
    (1, "gpm", "L/s", 0.0630902),
    (1000, "cfm", "m^3/s", 0.4719474),
    (1, "kip*ft", "kN*m", 1.355818),
    (50, "psf", "kPa", 2.394013),
    (1, "kWh", "MJ", 3.6),
    (1800, "rpm", "rad/s", 188.4956),
    (1, "atm", "inHg", 29.92126),
])
def test_conversions(value, src, dst, expected):
  assert convert(value, src, dst) == pytest.approx(expected, rel=1e-5)


def test_derived_dimensions_match():
  assert same_dims("N*m", "J")
  assert same_dims("V*A", "W")
  assert same_dims("ohm", "V/A")
  assert same_dims("Pa", "N/m^2")
  assert same_dims("H", "V*s/A")
  assert not same_dims("N*m", "W")


def test_arithmetic_tracks_dimensions():
  force = Q(10, "kN")
  arm = Q(2.5, "m")
  m = force * arm
  assert m.check("kN*m").to("kN*m") == pytest.approx(25)
  stress = Q(100, "kip") / Q(20, "in^2")
  assert stress.to("ksi") == pytest.approx(5)
  power = Q(480, "V") * Q(100, "A") * math.sqrt(3) * 0.9
  assert power.to("kW") == pytest.approx(74.8246, rel=1e-5)


def test_dimension_errors_are_caught():
  with pytest.raises(DimensionError):
    Q(1, "m") + Q(1, "s")
  with pytest.raises(DimensionError):
    Q(1, "kN").to("kN*m")
  with pytest.raises(DimensionError):
    float(Q(3, "m"))
  with pytest.raises(DimensionError):
    Q(1, "kW") < Q(1, "kWh")


def test_dimensionless_ratio():
  ratio = Q(3, "ft") / Q(1, "yd")
  assert float(ratio) == pytest.approx(1.0)


def test_temperature_scales():
  assert to_kelvin(25, "C") == pytest.approx(298.15)
  assert to_kelvin(32, "F") == pytest.approx(273.15)
  assert from_kelvin(373.15, "F") == pytest.approx(212)
  assert from_kelvin(to_kelvin(100, "degF"), "degC") == pytest.approx(37.7778, rel=1e-5)
  with pytest.raises(DimensionError):
    Q(20, "degC")
  assert Q(10, "delta_degC").to("delta_degF") == pytest.approx(18)


def test_parse_unit_errors():
  with pytest.raises(KeyError):
    parse_unit("furlongs_per_fortnight")
  assert parse_unit("")[0] == 1.0
  assert rel_close(100, 100.5, rel=0.01)
  assert not rel_close(100, 103, rel=0.01)
