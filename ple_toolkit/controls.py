"""Control-systems analysis: second-order metrics, Routh-Hurwitz, LTI step."""

from __future__ import annotations

import math

from . import linalg


def second_order_metrics(zeta, wn):
  """Underdamped standard 2nd-order step metrics.

  Returns overshoot (%), peak time, 2% settling time (4/(zeta wn)), damped
  frequency, and 0-100% rise time.
  """
  if not 0 < zeta < 1:
    raise ValueError("metrics formulas need 0 < zeta < 1")
  wd = wn * math.sqrt(1 - zeta ** 2)
  return {
      "overshoot_pct": 100 * math.exp(-zeta * math.pi / math.sqrt(1 - zeta ** 2)),
      "peak_time": math.pi / wd,
      "settling_time_2pct": 4.0 / (zeta * wn),
      "wd": wd,
      "rise_time_0_100": (math.pi - math.acos(zeta)) / wd,
  }


def zeta_from_overshoot(os_pct):
  x = math.log(os_pct / 100.0)
  return -x / math.sqrt(math.pi ** 2 + x ** 2)


def routh_array(coeffs, eps=1e-9):
  """Routh array for a characteristic polynomial (highest power first)."""
  n = len(coeffs)
  width = (n + 1) // 2
  rows = [
      [float(c) for c in coeffs[0::2]] + [0.0] * (width - len(coeffs[0::2])),
      [float(c) for c in coeffs[1::2]] + [0.0] * (width - len(coeffs[1::2])),
  ]
  for _ in range(n - 2):
    a, b = rows[-2], rows[-1]
    if all(abs(x) < eps for x in b):  # row of zeros: auxiliary polynomial
      order = n + 1 - len(rows)  # power of row a
      b = [a[k] * (order - 2 * k) for k in range(width)]
      rows[-1] = b
    pivot = b[0] if abs(b[0]) > eps else eps
    new = [
        (pivot * a[k + 1] - a[0] * b[k + 1]) / pivot if k + 1 < width else 0.0
        for k in range(width)
    ]
    rows.append(new)
  return rows


def rhp_poles(coeffs):
  """Number of right-half-plane roots from Routh first-column sign changes."""
  col = [r[0] for r in routh_array(coeffs)]
  col = [c if abs(c) > 1e-12 else 1e-12 for c in col]
  return sum(1 for a, b in zip(col, col[1:]) if (a > 0) != (b > 0))


def is_stable(coeffs):
  return all(r.real < 0 for r in linalg.poly_roots(coeffs))


def closed_loop_char_poly(num, den, k=1.0):
  """Unity-feedback characteristic polynomial den + K num."""
  n = max(len(num), len(den))
  num = [0.0] * (n - len(num)) + list(num)
  den = [0.0] * (n - len(den)) + list(den)
  return [d + k * a for d, a in zip(den, num)]


def step_response(num, den, t_end, dt=1e-3):
  """Unit-step response of a proper transfer function via RK4 state space.

  Returns (times, outputs).
  """
  den = [float(x) for x in den]
  num = [float(x) for x in num]
  a0 = den[0]
  den = [x / a0 for x in den]
  num = [x / a0 for x in num]
  n = len(den) - 1
  num = [0.0] * (n + 1 - len(num)) + num
  d = num[0]  # direct feed-through
  b = [num[k + 1] - d * den[k + 1] for k in range(n)]  # strictly proper part

  def f(x):  # controllable canonical form, u = 1
    dx = x[1:] + [-sum(den[n - k] * x[k] for k in range(n)) + 1.0]
    return dx

  def out(x):
    return sum(b[n - 1 - k] * x[k] for k in range(n)) + d

  x = [0.0] * n
  ts, ys = [0.0], [out(x)]
  steps = int(round(t_end / dt))
  for s in range(steps):
    k1 = f(x)
    k2 = f([xi + dt / 2 * ki for xi, ki in zip(x, k1)])
    k3 = f([xi + dt / 2 * ki for xi, ki in zip(x, k2)])
    k4 = f([xi + dt * ki for xi, ki in zip(x, k3)])
    x = [
        xi + dt / 6 * (a + 2 * b_ + 2 * c + e)
        for xi, a, b_, c, e in zip(x, k1, k2, k3, k4)
    ]
    ts.append((s + 1) * dt)
    ys.append(out(x))
  return ts, ys


def dc_gain(num, den):
  return num[-1] / den[-1]


def steady_state_error_step(num, den):
  """Unity-feedback step error 1/(1+Kp) for a type-0 open loop."""
  if den[-1] == 0:
    return 0.0
  return 1.0 / (1.0 + dc_gain(num, den))
