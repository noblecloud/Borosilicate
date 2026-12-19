#!/usr/bin/env python3
"""Run the interactive glass playground from a checkout: python examples/playground.py [--engine gpu|rust|c|numpy|native]"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
	sys.path.insert(0, str(ROOT / 'src'))

from qtliquidglass.playground import main  # noqa: E402

if __name__ == '__main__':
	main()
