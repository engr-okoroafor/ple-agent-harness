"""Small dense linear algebra in pure Python (numpy used when available)."""

from __future__ import annotations


def solve(a, b):
  """Solves `a x = b` by Gaussian elimination with partial pivoting.

  Args:
    a: Square matrix as a list of row lists.
    b: Right-hand side list.

  Returns:
    Solution list `x`.

  Raises:
    ValueError: If the matrix is singular.
  """
  n = len(a)
  m = [list(map(float, row)) + [float(b[i])] for i, row in enumerate(a)]
  for col in range(n):
    piv = max(range(col, n), key=lambda r: abs(m[r][col]))
    if abs(m[piv][col]) < 1e-15:
      raise ValueError("singular matrix")
    m[col], m[piv] = m[piv], m[col]
    for r in range(col + 1, n):
      f = m[r][col] / m[col][col]
      if f:
        for c in range(col, n + 1):
          m[r][c] -= f * m[col][c]
  x = [0.0] * n
  for r in range(n - 1, -1, -1):
    x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
  return x


def poly_roots(coeffs, iters=500):
  """Returns complex roots of a polynomial (highest power first).

  Uses numpy.roots when available, otherwise Durand-Kerner iteration.
  """
  coeffs = [complex(c) for c in coeffs]
  while coeffs and coeffs[0] == 0:
    coeffs.pop(0)
  n = len(coeffs) - 1
  if n < 1:
    return []
  try:
    import numpy as np  # pylint: disable=import-outside-toplevel
    return [complex(r) for r in np.roots(coeffs)]
  except ImportError:
    pass
  lead = coeffs[0]
  c = [x / lead for x in coeffs]
  roots = [(0.4 + 0.9j) ** k for k in range(n)]
  for _ in range(iters):
    new = []
    for i, r in enumerate(roots):
      num = sum(ci * r ** (n - k) for k, ci in enumerate(c))
      den = 1
      for j, s in enumerate(roots):
        if j != i:
          den *= (r - s)
      new.append(r - num / den if den else r)
    if max(abs(a - b) for a, b in zip(new, roots)) < 1e-14:
      roots = new
      break
    roots = new
  return roots
