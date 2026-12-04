"""Punto de entrada ``python -m mpmonitor``."""

from __future__ import annotations

import sys

from mpmonitor.cli import main

if __name__ == "__main__":
    sys.exit(main())
