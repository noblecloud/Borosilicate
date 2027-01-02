#!/usr/bin/env python3
"""Run the Borosilicate demo from a checkout: python examples/demo.py [--dark] [--cpu] [--style NAME] [--section NAME] [--shot PATH]"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / 'src') not in sys.path:
	sys.path.insert(0, str(ROOT / 'src'))

from borosilicate.demo import main  # noqa: E402

if __name__ == '__main__':
	sys.exit(main())
