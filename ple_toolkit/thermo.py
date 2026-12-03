"""Thermal-fluid calculations (SI unless the name says otherwise)."""

from __future__ import annotations

import math

R_UNIVERSAL = 8.314462618  # J/(mol K)
G = 9.80665  # m/s^2


def conduction(k, area, dt, thickness):
  """Steady 1-D conduction heat rate (W)."""
  return k * area * dt / thickness


def convection(h, area, dt):
  return h * area * dt


def series_resistance_heat(dt, *resistances):
  """Heat rate through thermal resistances in series (K/W)."""
  return dt / sum(resistances)


def lmtd(t_hot_in, t_hot_out, t_cold_in, t_cold_out, flow="counter"):
  """Log-mean temperature difference."""
  if flow == "counter":
    d1, d2 = t_hot_in - t_cold_out, t_hot_out - t_cold_in
  else:
    d1, d2 = t_hot_in - t_cold_in, t_hot_out - t_cold_out
  if d1 <= 0 or d2 <= 0:
    raise ValueError("temperature cross: LMTD undefined")
  if math.isclose(d1, d2):
    return d1
  return (d1 - d2) / math.log(d1 / d2)


def ntu_effectiveness_counter(ntu, cr):
  """Counter-flow heat exchanger effectiveness."""
  if math.isclose(cr, 1.0):
    return ntu / (1 + ntu)
  x = math.exp(-ntu * (1 - cr))
  return (1 - x) / (1 - cr * x)


def sensible_heat(m_dot, cp, dt):
  """Q = m cp dT (W with kg/s, J/kg/K, K)."""
  return m_dot * cp * dt


def water_btuh(gpm, dt_f):
  """Water-side load Q = 500 * gpm * dT (Btu/h)."""
  return 500.0 * gpm * dt_f


def air_sensible_btuh(cfm, dt_f):
  """Standard-air sensible load Q = 1.08 * cfm * dT (Btu/h)."""
  return 1.08 * cfm * dt_f


def ideal_gas_density(p_pa, t_k, molar_mass_kg_mol=0.0289647):
  return p_pa * molar_mass_kg_mol / (R_UNIVERSAL * t_k)


def carnot_efficiency(t_hot_k, t_cold_k):
  return 1.0 - t_cold_k / t_hot_k


def carnot_cop_cooling(t_hot_k, t_cold_k):
  return t_cold_k / (t_hot_k - t_cold_k)


def kw_per_ton(cop):
  """Chiller efficiency conversion: kW/ton = 3.51685 / COP."""
  return 3.5168528420667 / cop


def reynolds(rho, v, d, mu):
  return rho * v * d / mu


def friction_factor(re, rel_roughness=0.0):
  """Darcy friction factor: laminar 64/Re, else Swamee-Jain."""
  if re < 2300:
    return 64.0 / re
  return 0.25 / math.log10(rel_roughness / 3.7 + 5.74 / re ** 0.9) ** 2


def darcy_head_loss(f, length, d, v):
  """Head loss (m) = f (L/D) v^2 / (2 g)."""
  return f * length / d * v ** 2 / (2 * G)


def pump_power(rho, q_m3s, head_m, efficiency=1.0):
  """Shaft power (W) = rho g Q H / eta."""
  return rho * G * q_m3s * head_m / efficiency


def energy_balance_residual(q_in, q_out, stored=0.0):
  """First-law residual: in - out - stored (should be ~0)."""
  return q_in - q_out - stored
