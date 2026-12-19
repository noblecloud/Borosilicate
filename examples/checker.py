#!/usr/bin/env python3
"""Render the glass checker grid to a PNG: python examples/checker.py [--out out.png] [--scale 2] [--bench]"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
	sys.path.insert(0, str(ROOT / 'src'))

from qtliquidglass.checker import main  # noqa: E402

if __name__ == '__main__':
	main()
