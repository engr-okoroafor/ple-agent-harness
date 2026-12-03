"""Engineering economics: present worth, annuities, life-cycle cost."""

from __future__ import annotations


def pv(amount, rate, year):
  """Present value of a single amount at end of `year`."""
  return amount / (1 + rate) ** year


def pwf_uniform(rate, years):
  """Uniform series present-worth factor (P/A, i, n)."""
  if rate == 0:
    return float(years)
  return (1 - (1 + rate) ** -years) / rate


def crf(rate, years):
  """Capital recovery factor (A/P, i, n)."""
  return 1.0 / pwf_uniform(rate, years)


def pwf_escalating(rate, escalation, years):
  """Present worth of a series starting at 1 in year 1, escalating at `escalation`."""
  if abs(rate - escalation) < 1e-12:
    return years / (1 + rate)
  return (1 - ((1 + escalation) / (1 + rate)) ** years) / (rate - escalation)


def npv(rate, cashflows, t0=0):
  """NPV of cashflows where cashflows[k] occurs at year t0 + k."""
  return sum(c / (1 + rate) ** (t0 + k) for k, c in enumerate(cashflows))


def irr(cashflows, lo=-0.99, hi=10.0, tol=1e-10):
  """Internal rate of return by bisection (cashflows[0] at year 0)."""
  f_lo, f_hi = npv(lo, cashflows), npv(hi, cashflows)
  if f_lo * f_hi > 0:
    raise ValueError("IRR not bracketed")
  for _ in range(300):
    mid = (lo + hi) / 2
    f_mid = npv(mid, cashflows)
    if abs(f_mid) < tol:
      return mid
    if f_lo * f_mid < 0:
      hi = mid
    else:
      lo, f_lo = mid, f_mid
  return (lo + hi) / 2


def life_cycle_cost(capital, annual_cost, rate, years, escalation=0.0,
                    replacements=(), salvage=0.0):
  """Present-value life-cycle cost.

  Args:
    capital: Year-0 first cost.
    annual_cost: Year-1 recurring cost (energy, maintenance, ...).
    rate: Discount rate (real or nominal, consistent with escalation).
    years: Study period.
    escalation: Annual escalation of the recurring cost.
    replacements: Iterable of (year, cost) one-time costs in today's money.
    salvage: Residual value at the end of the study period (subtracted).
  """
  total = capital + annual_cost * pwf_escalating(rate, escalation, years)
  total += sum(pv(c, rate, y) for y, c in replacements)
  total -= pv(salvage, rate, years)
  return total


def simple_payback(extra_first_cost, annual_savings):
  return float("inf") if annual_savings <= 0 else extra_first_cost / annual_savings
