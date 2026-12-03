# Copyright 2026 Chukwudifu Okoroafor
# Licensed under the Apache License, Version 2.0 (see LICENSE).
"""Entrypoint: serves `harness.solve` over the competition protocol on $PORT."""

import harness
import taskbridge

if __name__ == "__main__":
  taskbridge.run(harness.solve)
