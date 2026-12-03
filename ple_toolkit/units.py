"""Dimensional analysis with SI base dimensions, for unit-safe engineering math.

`Q(value, unit)` builds a quantity; arithmetic tracks dimensions, `.to(unit)`
converts, and adding or comparing incompatible dimensions raises
`DimensionError`. Unit strings use `*`, `/`, `^` (or `**`) and parentheses-free
products, e.g. "kN*m", "W/(m^2*K)" is written "W/m^2/K", "lbf/in^2", "ft^3/min".

Temperatures: absolute scales are `K` and `degR`; `degC`/`degF` are accepted
only as temperature *differences* by `Q`. Use `to_kelvin`/`from_kelvin` for
absolute readings.
"""

from __future__ import annotations

import math
import re

# Base dimensions: mass, length, time, current, temperature, amount, luminosity
_DIMS = ("M", "L", "T", "I", "K", "N", "J")


class DimensionError(ValueError):
  """Raised when an operation mixes incompatible physical dimensions."""


def _d(**kw):
  return tuple(kw.get(k, 0) for k in _DIMS)


_ONE = _d()
_UNITS = {}


def _def(names, factor, dims):
  for n in names.split():
    _UNITS[n] = (float(factor), dims)


# SI base and derived
_def("m meter metre", 1, _d(L=1))
_def("g gram", 1e-3, _d(M=1))
_def("kg", 1, _d(M=1))
_def("s sec second", 1, _d(T=1))
_def("A amp ampere", 1, _d(I=1))
_def("K kelvin", 1, _d(K=1))
_def("degR rankine", 5.0 / 9.0, _d(K=1))
_def("delta_degC degC_diff", 1, _d(K=1))
_def("delta_degF degF_diff", 5.0 / 9.0, _d(K=1))
_def("mol", 1, _d(N=1))
_def("cd", 1, _d(J=1))
_def("N newton", 1, _d(M=1, L=1, T=-2))
_def("Pa pascal", 1, _d(M=1, L=-1, T=-2))
_def("J joule", 1, _d(M=1, L=2, T=-2))
_def("W watt", 1, _d(M=1, L=2, T=-3))
_def("VA var VAR", 1, _d(M=1, L=2, T=-3))
_def("C coulomb", 1, _d(I=1, T=1))
_def("V volt", 1, _d(M=1, L=2, T=-3, I=-1))
_def("ohm Ohm", 1, _d(M=1, L=2, T=-3, I=-2))
_def("S siemens", 1, _d(M=-1, L=-2, T=3, I=2))
_def("F farad", 1, _d(M=-1, L=-2, T=4, I=2))
_def("H henry", 1, _d(M=1, L=2, T=-2, I=-2))
_def("Wb weber", 1, _d(M=1, L=2, T=-2, I=-1))
_def("T tesla", 1, _d(M=1, T=-2, I=-1))
_def("Hz hertz", 1, _d(T=-1))
_def("rad sr", 1, _ONE)
_def("deg degree", math.pi / 180, _ONE)
_def("percent pct %", 0.01, _ONE)
_def("rpm", 2 * math.pi / 60, _d(T=-1))
# time
_def("min minute", 60, _d(T=1))
_def("h hr hour", 3600, _d(T=1))
_def("day d", 86400, _d(T=1))
_def("yr year", 365.25 * 86400, _d(T=1))
# length / area / volume
_def("in inch", 0.0254, _d(L=1))
_def("ft foot feet", 0.3048, _d(L=1))
_def("yd yard", 0.9144, _d(L=1))
_def("mi mile", 1609.344, _d(L=1))
_def("mil", 2.54e-5, _d(L=1))
_def("L l liter litre", 1e-3, _d(L=3))
_def("gal gallon", 3.785411784e-3, _d(L=3))
_def("acre", 4046.8564224, _d(L=2))
_def("ha hectare", 1e4, _d(L=2))
_def("kcmil MCM", 0.5067074790975e-6, _d(L=2))
# mass / force / pressure
_def("lb lbm", 0.45359237, _d(M=1))
_def("ton_short", 907.18474, _d(M=1))
_def("tonne t", 1000, _d(M=1))
_def("lbf", 4.4482216152605, _d(M=1, L=1, T=-2))
_def("kip", 4448.2216152605, _d(M=1, L=1, T=-2))
_def("kgf", 9.80665, _d(M=1, L=1, T=-2))
_def("psi", 6894.757293168, _d(M=1, L=-1, T=-2))
_def("ksi", 6894757.293168, _d(M=1, L=-1, T=-2))
_def("psf", 47.88025898, _d(M=1, L=-1, T=-2))
_def("ksf", 47880.25898, _d(M=1, L=-1, T=-2))
_def("plf", 14.5939029, _d(M=1, T=-2))
_def("klf", 14593.9029, _d(M=1, T=-2))
_def("bar", 1e5, _d(M=1, L=-1, T=-2))
_def("atm", 101325, _d(M=1, L=-1, T=-2))
_def("inH2O", 249.08891, _d(M=1, L=-1, T=-2))
_def("ftH2O", 2989.0669, _d(M=1, L=-1, T=-2))
_def("inHg", 3386.389, _d(M=1, L=-1, T=-2))
_def("mmHg", 133.322387415, _d(M=1, L=-1, T=-2))
# energy / power
_def("Wh", 3600, _d(M=1, L=2, T=-2))
_def("cal", 4.184, _d(M=1, L=2, T=-2))
_def("BTU Btu btu", 1055.05585262, _d(M=1, L=2, T=-2))
_def("therm", 1.05505585262e8, _d(M=1, L=2, T=-2))
_def("hp", 745.69987158227, _d(M=1, L=2, T=-3))
_def("ton_ref TR", 3516.8528420667, _d(M=1, L=2, T=-3))
_def("gpm", 3.785411784e-3 / 60, _d(L=3, T=-1))
_def("cfm", 0.3048 ** 3 / 60, _d(L=3, T=-1))

_PREFIX = {
    "Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "G": 1e9, "M": 1e6,
    "k": 1e3, "h": 1e2, "da": 1e1, "d": 1e-1, "c": 1e-2, "m": 1e-3,
    "u": 1e-6, "µ": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15,
}
# units that take SI prefixes
_PREFIXABLE = set(
    "m g s A K mol N Pa J W VA var V ohm S F H Wb T Hz Wh L C".split()
)


def _lookup(sym):
  if sym in _UNITS:
    return _UNITS[sym]
  for p in sorted(_PREFIX, key=len, reverse=True):
    if sym.startswith(p) and sym[len(p):] in _PREFIXABLE:
      f, dims = _UNITS[sym[len(p):]]
      return _PREFIX[p] * f, dims
  raise KeyError(f"unknown unit {sym!r}")


_TOKEN = re.compile(r"\s*([*/])?\s*([A-Za-zµ%_][A-Za-zµ%_0-9]*?)(?:\s*(?:\^|\*\*)\s*(-?\d+(?:\.\d+)?))?\s*(?=[*/]|$)")


def parse_unit(text):
  """Parses a unit string into `(factor_to_SI, dims)`.

  Args:
    text: e.g. "kN*m", "W/m^2/K", "ft^3/min", "1" or "" for dimensionless.

  Returns:
    Tuple `(factor, dims)` where dims is a 7-tuple of base exponents.
  """
  text = (text or "").strip().replace("·", "*").replace(" ", "*")
  text = re.sub(r"\*+", "*", text)
  if text in ("", "1", "-"):
    return 1.0, _ONE
  factor, dims, pos = 1.0, [0.0] * 7, 0
  while pos < len(text):
    m = _TOKEN.match(text, pos)
    if not m or m.end() == pos:
      raise KeyError(f"cannot parse unit {text!r} at {text[pos:]!r}")
    op, sym, exp = m.group(1), m.group(2), m.group(3)
    e = float(exp) if exp else 1.0
    if op == "/":
      e = -e
    f, d = _lookup(sym)
    factor *= f ** e
    for i in range(7):
      dims[i] += d[i] * e
    pos = m.end()
  return factor, tuple(int(x) if float(x).is_integer() else x for x in dims)


def dims_str(dims):
  parts = [f"{n}^{e}" if e != 1 else n for n, e in zip(_DIMS, dims) if e]
  return "*".join(parts) or "dimensionless"


class Quantity:
  """A value in SI base units with its dimension vector."""

  __slots__ = ("si", "dims")

  def __init__(self, si, dims):
    self.si = si
    self.dims = tuple(dims)

  # construction / conversion
  def to(self, unit):
    """Returns the magnitude expressed in `unit` (raises if incompatible)."""
    f, d = parse_unit(unit)
    if d != self.dims:
      raise DimensionError(
          f"cannot convert {dims_str(self.dims)} to {unit} ({dims_str(d)})"
      )
    return self.si / f

  def check(self, unit):
    """Asserts this quantity has the dimensions of `unit`; returns self."""
    _, d = parse_unit(unit)
    if d != self.dims:
      raise DimensionError(
          f"expected {unit} ({dims_str(d)}), got {dims_str(self.dims)}"
      )
    return self

  @property
  def dimensionless(self):
    return self.dims == _ONE

  # arithmetic
  def _coerce(self, other):
    if isinstance(other, Quantity):
      return other
    return Quantity(float(other), _ONE)

  def __add__(self, other):
    o = self._coerce(other)
    if o.dims != self.dims:
      raise DimensionError(
          f"cannot add {dims_str(self.dims)} and {dims_str(o.dims)}"
      )
    return Quantity(self.si + o.si, self.dims)

  __radd__ = __add__

  def __sub__(self, other):
    return self + (-self._coerce(other))

  def __rsub__(self, other):
    return self._coerce(other) - self

  def __neg__(self):
    return Quantity(-self.si, self.dims)

  def __abs__(self):
    return Quantity(abs(self.si), self.dims)

  def __mul__(self, other):
    o = self._coerce(other)
    return Quantity(
        self.si * o.si, tuple(a + b for a, b in zip(self.dims, o.dims))
    )

  __rmul__ = __mul__

  def __truediv__(self, other):
    o = self._coerce(other)
    return Quantity(
        self.si / o.si, tuple(a - b for a, b in zip(self.dims, o.dims))
    )

  def __rtruediv__(self, other):
    return self._coerce(other) / self

  def __pow__(self, p):
    return Quantity(self.si ** p, tuple(a * p for a in self.dims))

  def sqrt(self):
    return self ** 0.5

  def _cmp(self, other):
    o = self._coerce(other)
    if o.dims != self.dims:
      raise DimensionError(
          f"cannot compare {dims_str(self.dims)} and {dims_str(o.dims)}"
      )
    return o.si

  def __lt__(self, o):
    return self.si < self._cmp(o)

  def __le__(self, o):
    return self.si <= self._cmp(o)

  def __gt__(self, o):
    return self.si > self._cmp(o)

  def __ge__(self, o):
    return self.si >= self._cmp(o)

  def __eq__(self, o):
    try:
      return math.isclose(self.si, self._cmp(o), rel_tol=1e-12, abs_tol=0.0)
    except DimensionError:
      return False

  def __hash__(self):
    return hash((round(self.si, 12), self.dims))

  def __float__(self):
    if not self.dimensionless:
      raise DimensionError(
          f"{dims_str(self.dims)} is not dimensionless; use .to(unit)"
      )
    return float(self.si)

  def __repr__(self):
    return f"Quantity({self.si:.6g} SI, {dims_str(self.dims)})"


def Q(value, unit=""):  # pylint: disable=invalid-name
  """Creates a `Quantity` from a magnitude and unit string."""
  if unit in ("degC", "degF", "°C", "°F"):
    raise DimensionError(
        "degC/degF are offset scales: use to_kelvin() for a reading or"
        " 'delta_degC'/'delta_degF' for a difference"
    )
  f, d = parse_unit(unit)
  return Quantity(float(value) * f, d)


def to_kelvin(value, scale):
  """Converts an absolute temperature reading on `scale` (C, F, K, R) to K."""
  s = scale.upper().lstrip("°").replace("DEG", "")
  return {
      "K": lambda v: v,
      "C": lambda v: v + 273.15,
      "F": lambda v: (v - 32) * 5 / 9 + 273.15,
      "R": lambda v: v * 5 / 9,
  }[s](float(value))


def from_kelvin(kelvin, scale):
  """Converts an absolute temperature in K to `scale` (C, F, K, R)."""
  s = scale.upper().lstrip("°").replace("DEG", "")
  return {
      "K": lambda v: v,
      "C": lambda v: v - 273.15,
      "F": lambda v: (v - 273.15) * 9 / 5 + 32,
      "R": lambda v: v * 9 / 5,
  }[s](float(kelvin))


def convert(value, from_unit, to_unit):
  """Converts a magnitude between compatible units."""
  return Q(value, from_unit).to(to_unit)


def same_dims(a, b):
  """True when unit strings `a` and `b` share dimensions."""
  return parse_unit(a)[1] == parse_unit(b)[1]


def rel_close(a, b, rel=0.01):
  """True when `a` and `b` agree within relative tolerance `rel`."""
  a, b = float(a), float(b)
  return math.isclose(a, b, rel_tol=rel, abs_tol=1e-12)
