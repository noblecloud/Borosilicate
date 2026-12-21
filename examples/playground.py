#!/usr/bin/env python3
"""Run the interactive glass playground from a checkout: python examples/playground.py [--engine gpu|rust|c|numpy|native]"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
	sys.path.insert(0, str(ROOT / 'src'))

import borosilicate as pyrex
import borosilicate.playground  # noqa: E402,F401 - not imported by the package itself

if __name__ == '__main__':
	pyrex.playground.main()
