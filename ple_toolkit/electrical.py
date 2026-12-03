"""Electrical engineering calculations (SI unless noted; angles in degrees)."""

from __future__ import annotations

import cmath
import math

from . import linalg

SQRT3 = math.sqrt(3.0)
# inferred zero-resistance temperature constants (IEEE / NEC Chapter 9 note)
T_COPPER = 234.5
T_ALUMINUM = 228.1


def series(*r):
  return sum(r)


def parallel(*r):
  if any(x == 0 for x in r):
    return 0.0
  return 1.0 / sum(1.0 / x for x in r)


def voltage_divider(vin, r1, r2):
  """Voltage across r2 in a two-resistor divider."""
  return vin * r2 / (r1 + r2)


def power_3ph(v_ll, i_line, pf=1.0):
  """Real power (W) of a balanced three-phase load."""
  return SQRT3 * v_ll * i_line * pf


def current_3ph(p_w, v_ll, pf=1.0, eff=1.0):
  """Line current (A) for real power `p_w` drawn by a balanced 3-phase load."""
  return p_w / (SQRT3 * v_ll * pf * eff)


def current_1ph(p_w, v, pf=1.0, eff=1.0):
  return p_w / (v * pf * eff)


def apparent_power(p, q):
  return math.hypot(p, q)


def voltage_drop(i, length_one_way, r_per_len, x_per_len=0.0, pf=1.0,
                 phases=3, parallel_sets=1):
  """Approximate voltage drop (V) of a feeder, IEEE/NEC effective-Z method.

  VD = k * I * L * (R cos(theta) + X sin(theta)) / sets, with k = sqrt(3) for
  three-phase line-to-line and 2 for single-phase two-wire.

  Args:
    i: Load current per phase (A).
    length_one_way: One-way circuit length (same length unit as r_per_len).
    r_per_len: AC resistance per unit length (ohm/length).
    x_per_len: Reactance per unit length (ohm/length).
    pf: Load power factor (lagging).
    phases: 3 or 1.
    parallel_sets: Number of parallel conductor sets.
  """
  k = SQRT3 if phases == 3 else 2.0
  theta = math.acos(max(-1.0, min(1.0, pf)))
  z_eff = r_per_len * math.cos(theta) + x_per_len * math.sin(theta)
  return k * i * length_one_way * z_eff / parallel_sets


def percent(vd, v_nominal):
  return 100.0 * vd / v_nominal


def resistance_at_temp(r1, t1_c, t2_c, material="cu"):
  """Corrects conductor resistance from t1 to t2 (deg C)."""
  t0 = T_COPPER if material.lower().startswith("c") else T_ALUMINUM
  return r1 * (t0 + t2_c) / (t0 + t1_c)


def ampacity_temp_correction(t_conductor_c, t_ambient_c, t_table_ambient_c=30):
  """NEC 310.15(B)(1) formula: sqrt((Tc - Ta') / (Tc - Ta))."""
  return math.sqrt(
      (t_conductor_c - t_ambient_c) / (t_conductor_c - t_table_ambient_c)
  )


def nec_adjustment_factor(current_carrying_conductors):
  """NEC Table 310.15(C)(1) adjustment for more than 3 conductors in a raceway."""
  n = current_carrying_conductors
  if n <= 3:
    return 1.0
  for hi, f in ((6, 0.80), (9, 0.70), (20, 0.50), (30, 0.45), (40, 0.40)):
    if n <= hi:
      return f
  return 0.35


def derated_ampacity(table_ampacity, temp_factor=1.0, adj_factor=1.0):
  return table_ampacity * temp_factor * adj_factor


def continuous_sizing_current(continuous_a, noncontinuous_a=0.0):
  """NEC 210.19/215.2: 125% of continuous plus 100% of non-continuous load."""
  return 1.25 * continuous_a + noncontinuous_a


def transformer_fla(kva, v_ll, phases=3):
  return kva * 1000 / ((SQRT3 if phases == 3 else 1.0) * v_ll)


def transformer_fault_current(kva, v_ll, z_percent, phases=3):
  """Bolted secondary fault current (A), infinite primary source."""
  return transformer_fla(kva, v_ll, phases) * 100.0 / z_percent


def pf_correction_kvar(p_kw, pf_old, pf_new):
  """Capacitor kvar to raise power factor from pf_old to pf_new."""
  return p_kw * (math.tan(math.acos(pf_old)) - math.tan(math.acos(pf_new)))


def impedance(r=0.0, l=0.0, c=None, f=60.0):
  """Series RLC impedance (complex ohms) at frequency f (Hz)."""
  w = 2 * math.pi * f
  z = complex(r, w * l)
  if c:
    z += complex(0, -1 / (w * c))
  return z


def resonant_frequency(l, c):
  return 1.0 / (2 * math.pi * math.sqrt(l * c))


def time_constant_rc(r, c):
  return r * c


def rc_charge(v_source, r, c, t):
  return v_source * (1 - math.exp(-t / (r * c)))


def polar(z):
  """(magnitude, angle in degrees) of a complex number."""
  return abs(z), math.degrees(cmath.phase(z))


def solve_dc_circuit(elements, ground="0"):
  """Modified nodal analysis of a linear DC circuit.

  Args:
    elements: List of tuples:
      ("R", n1, n2, ohms), ("V", n_plus, n_minus, volts),
      ("I", n_from, n_to, amps)  (current flows from n_from through the source
      to n_to, i.e. it is injected into n_to).
    ground: Reference node name.

  Returns:
    dict with "v" (node voltages), "i_v" (current each voltage source delivers
    out of its + terminal into the circuit, keyed by element index; positive
    when the source supplies power), and "i_r" (current in each resistor from
    n1 to n2, keyed by element index).
  """
  nodes = sorted({n for e in elements for n in e[1:3]} - {ground}, key=str)
  idx = {n: k for k, n in enumerate(nodes)}
  vsrc = [k for k, e in enumerate(elements) if e[0].upper() == "V"]
  size = len(nodes) + len(vsrc)
  a = [[0.0] * size for _ in range(size)]
  b = [0.0] * size

  def node(n):
    return idx.get(n)

  for k, (kind, n1, n2, val) in enumerate(elements):
    kind = kind.upper()
    p, q = node(n1), node(n2)
    if kind == "R":
      g = 1.0 / val
      for x, y, s in ((p, p, g), (q, q, g), (p, q, -g), (q, p, -g)):
        if x is not None and y is not None:
          a[x][y] += s
    elif kind == "I":
      if p is not None:
        b[p] -= val
      if q is not None:
        b[q] += val
    elif kind == "V":
      j = len(nodes) + vsrc.index(k)
      if p is not None:
        a[p][j] += 1
        a[j][p] += 1
      if q is not None:
        a[q][j] -= 1
        a[j][q] -= 1
      b[j] = val
  x = linalg.solve(a, b) if size else []
  v = {n: x[idx[n]] for n in nodes}
  v[ground] = 0.0
  i_v = {k: -x[len(nodes) + vsrc.index(k)] for k in vsrc}
  i_r = {
      k: (v[e[1]] - v[e[2]]) / e[3]
      for k, e in enumerate(elements)
      if e[0].upper() == "R"
  }
  return {"v": v, "i_v": i_v, "i_r": i_r}


def kcl_residuals(elements, solution, ground="0"):
  """Net current leaving each node (should be ~0): a conservation check."""
  res = {}
  for k, (kind, n1, n2, val) in enumerate(elements):
    kind = kind.upper()
    if kind == "R":
      i = solution["i_r"][k]
    elif kind == "I":
      i = val
    else:  # V: current leaves n_plus into the external circuit
      i = -solution["i_v"][k]
    res[n1] = res.get(n1, 0.0) + i
    res[n2] = res.get(n2, 0.0) - i
  res.pop(ground, None)
  return res
