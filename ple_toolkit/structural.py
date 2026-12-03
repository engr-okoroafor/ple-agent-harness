"""Structural and geotechnical calculations (consistent units throughout).

Beam formulas take any consistent unit set (e.g. N, mm, MPa or kip, in, ksi).
ASCE 7 helpers use the US customary units the standard is written in.
"""

from __future__ import annotations

import math


# --- sections --------------------------------------------------------------
def rect_section(b, h):
  """Area, I (strong axis), S, r of a solid rectangle b wide by h deep."""
  a = b * h
  i = b * h ** 3 / 12.0
  return {"A": a, "I": i, "S": i / (h / 2.0), "r": math.sqrt(i / a)}


def circle_section(d):
  a = math.pi * d ** 2 / 4.0
  i = math.pi * d ** 4 / 64.0
  return {"A": a, "I": i, "S": i / (d / 2.0), "r": d / 4.0}


# --- beams -----------------------------------------------------------------
def simple_udl(w, length, e=None, i=None):
  """Simply supported beam, uniform load w: reactions, Mmax, Vmax, deflection."""
  out = {"R": w * length / 2.0, "V": w * length / 2.0, "M": w * length ** 2 / 8.0}
  if e and i:
    out["delta"] = 5.0 * w * length ** 4 / (384.0 * e * i)
  return out


def simple_point_center(p, length, e=None, i=None):
  out = {"R": p / 2.0, "V": p / 2.0, "M": p * length / 4.0}
  if e and i:
    out["delta"] = p * length ** 3 / (48.0 * e * i)
  return out


def simple_point(p, length, a):
  """Simply supported beam, point load p at distance a from the left support."""
  b = length - a
  return {"R1": p * b / length, "R2": p * a / length, "M": p * a * b / length}


def cantilever_udl(w, length, e=None, i=None):
  out = {"R": w * length, "V": w * length, "M": w * length ** 2 / 2.0}
  if e and i:
    out["delta"] = w * length ** 4 / (8.0 * e * i)
  return out


def cantilever_point(p, length, e=None, i=None):
  out = {"R": p, "V": p, "M": p * length}
  if e and i:
    out["delta"] = p * length ** 3 / (3.0 * e * i)
  return out


def bending_stress(m, s):
  return m / s


def euler_buckling(e, i, length, k=1.0):
  """Elastic critical load pi^2 E I / (K L)^2."""
  return math.pi ** 2 * e * i / (k * length) ** 2


def equilibrium_residual(loads, reactions):
  """Sum of vertical loads minus reactions (should be ~0)."""
  return sum(loads) - sum(reactions)


# --- loads (ASCE 7) --------------------------------------------------------
def asce7_qz(v_mph, kz, kzt=1.0, kd=0.85, ke=1.0):
  """Velocity pressure qz = 0.00256 Kz Kzt Kd Ke V^2 (psf), ASCE 7-22 Eq 26.10-1."""
  return 0.00256 * kz * kzt * kd * ke * v_mph ** 2


def asce7_kz(z_ft, exposure="C"):
  """Velocity pressure exposure coefficient Kz (ASCE 7-16/22 Table 26.10-1)."""
  alpha, zg = {"B": (7.0, 1200.0), "C": (9.5, 900.0), "D": (11.5, 700.0)}[
      exposure.upper()
  ]
  z = max(z_ft, 15.0)
  return 2.01 * (z / zg) ** (2.0 / alpha)


def seismic_cs(sds, r, ie=1.0, sd1=None, t=None, tl=None, s1=None):
  """ELF seismic response coefficient Cs per ASCE 7 12.8.1.1 with limits."""
  cs = sds / (r / ie)
  if sd1 is not None and t:
    if tl is None or t <= tl:
      cs = min(cs, sd1 / (t * r / ie))
    else:
      cs = min(cs, sd1 * tl / (t ** 2 * r / ie))
  cs = max(cs, 0.044 * sds * ie, 0.01)
  if s1 is not None and s1 >= 0.6:
    cs = max(cs, 0.5 * s1 / (r / ie))
  return cs


def lrfd_combinations(d=0.0, l=0.0, lr=0.0, s=0.0, r=0.0, w=0.0, e=0.0):
  """ASCE 7 basic LRFD strength combinations (2.3.1); returns dict and governing."""
  roof = max(lr, s, r)
  combos = {
      "1.4D": 1.4 * d,
      "1.2D+1.6L+0.5(Lr/S/R)": 1.2 * d + 1.6 * l + 0.5 * roof,
      "1.2D+1.6(Lr/S/R)+(L/0.5W)": 1.2 * d + 1.6 * roof + max(l, 0.5 * w),
      "1.2D+1.0W+L+0.5(Lr/S/R)": 1.2 * d + 1.0 * w + l + 0.5 * roof,
      "0.9D+1.0W": 0.9 * d + 1.0 * w,
      "1.2D+1.0E+L+0.2S": 1.2 * d + 1.0 * e + l + 0.2 * s,
      "0.9D+1.0E": 0.9 * d + 1.0 * e,
  }
  gov = max(combos, key=lambda k: abs(combos[k]))
  return {"combos": combos, "governing": gov, "value": combos[gov]}


def diaphragm_unit_shear(w_plf, span_ft, depth_ft):
  """Simple-span diaphragm: chord-to-chord unit shear (plf) at supports."""
  return w_plf * span_ft / 2.0 / depth_ft


def diaphragm_chord_force(w_plf, span_ft, depth_ft):
  return w_plf * span_ft ** 2 / 8.0 / depth_ft


# --- geotechnical ----------------------------------------------------------
def consolidation_settlement(h, e0, cc, sigma0, dsigma, cr=None, sigma_p=None):
  """1-D primary consolidation settlement of a clay layer of thickness h.

  Normally consolidated when sigma_p is None or sigma_p <= sigma0; otherwise
  uses the recompression index `cr` up to sigma_p, then `cc`.
  """
  s1 = sigma0 + dsigma
  if sigma_p is None or sigma_p <= sigma0:
    return cc * h / (1 + e0) * math.log10(s1 / sigma0)
  if cr is None:
    raise ValueError("overconsolidated clay needs cr")
  if s1 <= sigma_p:
    return cr * h / (1 + e0) * math.log10(s1 / sigma0)
  return h / (1 + e0) * (
      cr * math.log10(sigma_p / sigma0) + cc * math.log10(s1 / sigma_p)
  )


def bearing_pressure(p, b, l, m_b=0.0):
  """Footing soil pressure (max, min) for axial p and moment about the B side."""
  a = b * l
  ecc = m_b / p if p else 0.0
  if ecc <= b / 6.0:
    return {"q_max": p / a * (1 + 6 * ecc / b), "q_min": p / a * (1 - 6 * ecc / b)}
  return {"q_max": 2 * p / (3 * l * (b / 2.0 - ecc)), "q_min": 0.0}


def boussinesq_point(p, z, r=0.0):
  """Vertical stress increase below a surface point load."""
  return 3 * p / (2 * math.pi * z ** 2) * (1 / (1 + (r / z) ** 2)) ** 2.5
